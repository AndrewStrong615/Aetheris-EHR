"""Contact lenses of a patient (app/contact_lenses.py): written by the physician of the visit, printed by everybody at the front."""
import datetime as dt
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import audit, auth, contact_lenses as cl, db, join_charts, refraction
from .main import _task, app, conn_for
from .textcheck import required_text, trim

ROLES = ("provider", "technician", "frontdesk", "admin")
CHANGED = "Contact lens prescription changed: tell the patient"


def rows_of(conn, patient_id) -> list[dict]:
    """The rows that count, newest visit first, each with its standing."""
    rows = cl.counts(conn.execute("SELECT r.*, e.date_of_service, e.signed_at, e.provider_id, u.full_name AS by FROM prescriptions r JOIN encounters e USING (encounter_id, clinic_id) LEFT JOIN users u ON u.user_id = e.provider_id "
                                  "WHERE e.patient_id = %s AND e.status <> 'cancelled' AND r.kind = 'contacts' ORDER BY r.created_at DESC, r.rx_id", (patient_id,)).fetchall())
    later = {(n["encounter_id"], n["version"]) for n in conn.execute("SELECT n.encounter_id, n.version FROM notes n JOIN encounters e USING (encounter_id, clinic_id) WHERE e.patient_id = %s AND n.kind = 'amendment' "
                                                                     "AND NOT n.content ?| ARRAY['billing_codes', 'glasses']", (patient_id,)).fetchall()} if rows else set()
    today = db.today(conn)
    for r in rows:
        r["standing"] = cl.standing(r, rows, later, today)
    return sorted(rows, key=lambda r: (r["date_of_service"], r["created_at"]), reverse=True)


def _out(r: dict) -> dict:
    return {**{k: r[k] for k in ("rx_id", "encounter_id", "final", "withdrawn", "replacement", "notes", "expires_on", "created_at", "reason", "by", "standing")}, "on": r["date_of_service"], "signed": bool(r["signed_at"]),
            "od": cl.typed(r["od"]), "os": cl.typed(r["os"]), "powers": [cl.none(x) and "no lens" or cl.numbers(x) for x in (r["od"], r["os"])]}


def _visit(conn, encounter_id, lock=False):
    e = conn.execute("SELECT e.encounter_id, e.patient_id, e.provider_id, e.status, e.date_of_service, e.signed_at FROM encounters e WHERE e.encounter_id = %s" + (" FOR NO KEY UPDATE" if lock else ""), (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "encounter not found")
    return e


@app.get("/patients/{patient_id}/contact-lenses")
def get_lenses(patient_id: UUID, visit: UUID | None = None, user=Depends(auth.require_role(*ROLES)), conn=conn_for):
    """Everything on file, and what this person may do with it on this visit. Without anything on file the page shows nothing."""
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s", (patient_id,)).fetchone():
        raise HTTPException(404, "patient not found")
    rows = audit.read(conn, "prescriptions", rows_of(conn, patient_id), "rx_id")
    return {"rows": [{**_out(r), "mine": user["role"] == "provider" and str(r["provider_id"]) == user["sub"]} for r in rows],
            "lenses": {k: {"bc": list(b), "dia": list(d), "replacement": r} for k, (b, d, r, _) in cl.LENSES.items()} if user["role"] == "provider" else {},
            "mixed": bool(rows) and bool(join_charts.mixed_up(conn, patient_id, user["role"]))}


class LensesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    was: UUID | None                                   # the row of this visit that stood on the screen
    act: Literal["write", "withdraw", "still right"] = "write"
    od: cl.Eye | None = None                           # None: no lens for this eye
    os: cl.Eye | None = None
    final: bool | None = None                          # never answered in advance
    replacement: Literal["day", "2 weeks", "month", "quarter", "year"] | None = None
    notes: str | None = Field(None, max_length=300)
    reason: required_text(3, 300) | None = None        # needed once the visit is signed
    seen: list[str] = Field([], max_length=20)         # the lines of look_again that the physician was shown

    @model_validator(mode="after")
    def _all_of_it(self):
        if self.act == "write":
            if not self.od and not self.os:
                raise ValueError("write the lens of at least one eye")
            if self.final is None:
                raise ValueError("say whether these are trial lenses or the prescription")
        return self


@app.post("/encounters/{encounter_id}/contact-lenses", status_code=201)
def set_lenses(encounter_id: UUID, body: LensesIn, user=Depends(auth.require_role("provider")), conn=conn_for):
    e = _visit(conn, encounter_id, lock=True)      # one after the other, and never beside the signature
    if e["status"] == "cancelled":
        raise HTTPException(409, "this visit was cancelled")
    if str(e["provider_id"]) != user["sub"]:
        raise HTTPException(409, "only the physician of this visit can prescribe contact lenses on it")
    signed = bool(e["signed_at"])
    rows = rows_of(conn, e["patient_id"])
    now = next((r for r in rows if r["encounter_id"] == encounter_id), None)
    if (now and now["rx_id"]) != body.was:
        raise HTTPException(409, {"code": "changed", "message": "The contact lenses of this visit were changed meanwhile, in another window. Look at them as they are now."})
    if signed and not body.reason and body.act != "still right":
        raise HTTPException(422, "The visit is signed: say why the contact lenses change.")
    today = db.today(conn)
    had = now if now and now["final"] and not now["withdrawn"] else None      # a prescription that counts, or would once the visit is signed
    if body.act != "write":
        if not now or now["withdrawn"] or body.act == "still right" and now["standing"]["state"] not in ("held", "again"):
            raise HTTPException(409, "there is nothing to withdraw or to confirm")
        od, os, final, replacement, notes, until = now["od"], now["os"], bool(now["final"]), now["replacement"], now["notes"], now["expires_on"]
        reason = " ".join(x for x in (cl.STILL, body.reason) if x) if body.act == "still right" else body.reason
    else:
        wrong, eyes = [], {}
        for side, eye in (("od", body.od), ("os", body.os)):
            try:
                eyes[side] = cl.read(eye, side) if eye else {"none": True}
            except ValueError as exc:
                wrong.append(str(exc))
        if wrong:
            raise HTTPException(422, " ".join(wrong))
        od, os, final, replacement, notes, reason = eyes["od"], eyes["os"], body.final, body.replacement, trim(body.notes or "") or None, body.reason
        if final and signed and not had and e["date_of_service"] + dt.timedelta(days=cl.FINAL_WITHIN) < today:
            raise HTTPException(409, f"This visit is more than {cl.FINAL_WITHIN} days ago: look at the eyes again and prescribe at a new visit.")
        if final and signed and now and now["stood"] and now["stood"] < today:
            raise HTTPException(409, "This prescription has expired: a new one needs a new visit.")
        until = min(cl.a_year_from(today), now["stood"]) if now and now["stood"] and final and signed else cl.a_year_from(today)      # corrected, or withdrawn and written again: never longer than the first one
        lines = cl.look_again(od, os, _glasses(conn, e), _before(rows, encounter_id), replacement)
        if set(lines) - set(body.seen):
            raise HTTPException(409, {"code": "look", "message": "Please read this again before it is saved.", "lines": lines})
    conn.execute("INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, notes, expires_on, written_by, reason, withdrawn, final, replacement) VALUES (current_clinic(), %s, 'contacts', %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                 (encounter_id, Jsonb(od), Jsonb(os), notes, until, user["sub"], reason, body.act == "withdraw", final, replacement))
    if signed and had and had["standing"]["state"] in (None, "held", "again") and body.act != "still right":
        _tell(conn, e, "was withdrawn: they must not buy lenses with it any more" if body.act == "withdraw" else "is trial lenses again and no prescription any more: they must not buy lenses with the old one" if not final
              else "was corrected: print the new one and give it to them; the old one does not count any more")
    elif signed and final and body.act != "withdraw" and (body.act == "write" or now["standing"]["state"] == "again"):      # what the desk was told before is not true any more
        _tell(conn, e, "is the one that counts now: print it and give it to them; any other one they have does not count", only_open=True)
    return get_lenses(e["patient_id"], encounter_id, user, conn)


def _glasses(conn, e) -> dict | None:
    """Today's glasses numbers as far as they are on file, else the last signed ones."""
    f = conn.execute("SELECT refraction_od, refraction_os FROM clinical_findings WHERE encounter_id = %s", (e["encounter_id"],)).fetchone()
    if f and (f["refraction_od"] or f["refraction_os"]):
        return {"od": f["refraction_od"], "os": f["refraction_os"], "on": e["date_of_service"]}
    return refraction.last(conn, e)


def _before(rows, encounter_id) -> dict | None:
    """The newest signed contact lenses of another visit."""
    x = next((r for r in rows if r["encounter_id"] != encounter_id and r["signed_at"] and not r["withdrawn"]), None)
    return x and {"od": x["od"], "os": x["os"], "on": x["date_of_service"]}


def _tell(conn, e, what: str, only_open=False) -> None:
    """The patient may have the old one in their hands: one open task of the front desk per patient, always with the newest state."""
    detail = f"The contact lens prescription of the visit on {e['date_of_service']:%b} {e['date_of_service'].day}, {e['date_of_service'].year} {what}. Close this with how they were told."
    if not conn.execute("UPDATE tasks SET detail = %s, encounter_id = %s WHERE patient_id = %s AND title = %s AND status = 'open' RETURNING 1", (detail, e["encounter_id"], e["patient_id"], CHANGED)).fetchone() and not only_open:
        _task(conn, e["patient_id"], e["encounter_id"], "clinical", CHANGED, None, "frontdesk", detail=detail)


def sheet(conn, encounter_id, patient_id, day) -> tuple[dict | None, list[str]]:
    """The prescription of a signed visit as it prints, and what the person who prints it has to know. Numbers that do not count stand nowhere on it."""
    rows = rows_of(conn, patient_id)
    r = next((r for r in rows if r["encounter_id"] == encounter_id), None)
    if not r:
        return None, []
    if r["standing"]["state"] == "back":      # nothing of it ever counted
        return None, []
    state, on = "mixed" if join_charts.mixed_up(conn, patient_id, "provider") else r["standing"]["state"], r["standing"]["on"] and day(r["standing"]["on"])
    tried = next((x for x in rows if x["signed_at"] and x["final"] is False and (x["date_of_service"], x["signed_at"]) > (r["date_of_service"], r["signed_at"])), None) if not state else None
    tell = {"trial": "The contact lenses of this visit are trial lenses: there is no prescription to give out yet.",
            "withdrawn": "The contact lens prescription of this visit was withdrawn by the doctor: do not give it out. If the patient has a copy, tell them not to use it.",
            "newer": f"There is a newer contact lens prescription, of the visit on {on}: give the patient that one.",
            "mixed": "Two people shared this chart, and nobody has gone through it yet: no contact lens prescription is printed. Ask the physician whose lenses these are.",
            "expired": f"The contact lens prescription of this visit expired on {day(r['expires_on'])} and is not printed any more.",
            "again": f"The contact lens prescription of the later visit on {on} was withdrawn, so this older one is not printed. Ask the physician which one is right.",
            "held": "The note was corrected after the contact lens prescription was written, so it is not printed. Ask the physician to open the signed visit and press \u201cStill right\u201d or correct it.",
            "unsigned": "Contact lenses were typed at this visit and never confirmed as a prescription: they are not printed. Ask the physician.",
            "open": "The visit is not signed yet: the contact lens prescription counts once it is."}.get(state)
    if tried:
        tell = f"Other contact lenses were tried at the later visit on {day(tried['date_of_service'])}: ask the physician whether this prescription is still the right one before you give it out."
    return {"rx": str(r["rx_id"]), "state": state, "od": None if state else cl.typed(r["od"]), "os": None if state else cl.typed(r["os"]), "replacement": None if state else cl.REPLACED.get(r["replacement"]),
            "notes": None if state else r["notes"], "until": day(r["expires_on"]), "written": day(r["wrote"].date())}, [tell] if tell else []


def at_signing(conn, encounter_id) -> dict | None:
    """What the signature makes valid (or only trial lenses), for the signing window; /sign compares `rx`."""
    r = conn.execute("SELECT * FROM prescriptions WHERE encounter_id = %s AND kind = 'contacts' AND final IS NOT NULL ORDER BY created_at DESC, rx_id LIMIT 1", (encounter_id,)).fetchone()
    return None if not r or r["withdrawn"] else {"rx": str(r["rx_id"]), "final": r["final"], "od": cl.line(r["od"]), "os": cl.line(r["os"])}


@app.get("/encounters/{encounter_id}/contact-lenses")
def get_sheet(encounter_id: UUID, user=Depends(auth.require_role(*ROLES)), conn=conn_for):
    """The page that prints, with the clinic's address: everything a seller needs."""
    e = _visit(conn, encounter_id)
    day = lambda d: f"{d:%B} {d.day}, {d.year}"      # noqa: E731
    page, tell = sheet(conn, encounter_id, e["patient_id"], day)
    if not page:
        raise HTTPException(404, "no contact lenses were prescribed at this visit")
    who = conn.execute("SELECT patient_id, first_name, last_name, dob FROM patients WHERE patient_id = %s", (e["patient_id"],)).fetchone()
    audit.read(conn, "patients", [who], "patient_id")
    audit.read(conn, "prescriptions", [{"rx_id": page["rx"]}], "rx_id")
    clinic = conn.execute("SELECT name, address_line, city, state, zip, phone FROM clinics WHERE clinic_id = current_clinic()").fetchone()
    clinic = {"name": clinic["name"], "phone": clinic["phone"], "address": ", ".join(x for x in (clinic["address_line"], clinic["city"], " ".join(y for y in (clinic["state"], clinic["zip"]) if y)) if x)}
    return {**page, "tell": tell, "clinic": clinic, "patient": {"id": who["patient_id"], "first_name": who["first_name"], "last_name": who["last_name"], "name": f"{who['first_name']} {who['last_name']}", "dob": day(who["dob"]), "born": who["dob"]}, "exam": day(e["date_of_service"]),
            "physician": conn.execute("SELECT full_name FROM users WHERE user_id = %s", (e["provider_id"],)).fetchone()["full_name"]}
