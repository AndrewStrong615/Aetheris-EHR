"""One patient's record in small pieces with an address each, for the assistant's conversation (converse.py): what it says about a patient comes from here, and the page shows from which piece.

  POST /patients/{id}/record  {"words": "timolol"}  ->  {"patient", "notes": [what to keep in mind], "sources": [{"source", "title", "on", "lines"}]}

The entries are the search's own (look_up.py): each list of the chart, each signed visit whole, a correction always beside the visit it corrects. Every role gets what its chart page shows it and no more
(main.CHART_SECTIONS); what was left out for that, or for its length, is said in `notes`, so that nobody takes a part for the whole. Reads only, and every record that was read is in the access log."""
import datetime as dt
from uuid import UUID

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, db, join_charts, lens_plan, look_up, main, surgery_routes
from .main import CHART_SECTIONS, _patient_exists, app, conn_for

ROOM = 24_000                 # characters of visits in one answer: about 6,000 tokens
FIRST = ("Allergy", "Medication list", "Problem list", "Treatment")      # these stand first, whatever was asked
NAMES = {"Allergy": "Allergies", "Treatment": "Treatments", "Phone call": "Phone calls", "Booked visit": "Booked visits", "Target pressure": "Target pressures", "Order": "Orders that were closed", "Referral": "Referrals that were closed"}
CALLED = {"notes": "signed visits", "problems": "problem list", "allergies": "allergies", "medications": "medication list", "treatments": "treatments", "imaging": "scans", "calls": "phone calls", "appointments": "bookings", "recalls": "return visits that are due", "prescriptions": "glasses and contact lens prescriptions", "next_time": "notes for the next visit", "tasks": "other roles' tasks", "claims": "claims"}


class Look(BaseModel):
    model_config = ConfigDict(extra="forbid")
    words: str = Field("", max_length=200)


def _line(e: look_up.Entry, dated: bool) -> str:
    eye = look_up.EYES.get(e.eye, "")
    return f"{look_up._on(e.on) + ': ' if dated and e.on else ''}{e.text}{f' ({eye})' if eye and eye not in e.text.lower() else ''}"


def _bills(rows) -> list[str]:
    out = []
    for c in rows:
        state = "replaced by a corrected claim" if c["superseded_at"] else "closed" if c["closed_at"] else c["clearinghouse_status"]
        codes = ", ".join(x.get("code", "") if isinstance(x, dict) else str(x) for x in c["cpt_codes"] or [])
        out.append(f"Claim of {look_up._on(look_up._day(c['created_at']))}: {state}, codes {codes}, charged ${c['total_charges']}" + (f", paid ${c['paid_amount']}" if c["paid_amount"] is not None else "") + (f", denied: {c['denial_code']}" if c["denial_code"] else "")
                   + (f", billed to the patient: ${c['self_pay_amount']}" if c["self_pay_amount"] is not None else ""))
    return out


def _some(rows: list, most: int, what: str, notes: list[str]) -> list:
    """The first `most` of them, and a word about the rest."""
    if len(rows) > most:
        notes.append(f"{what}: only {most} of {len(rows)} are here.")
    return rows[:most]


def _insurers(p) -> list[str]:
    all_ = [f"{which}: {p[f'{k}_payer_id']}, member {p[f'{k}_member_id'] or 'number not on file'}" for k, which in (("insurance", "First insurer on file"), ("second", "Second insurer on file")) if p[f"{k}_payer_id"]]
    return all_ or ["No insurer is on file."]


def sources(chart: dict, today: dt.date, words: str = "", reads: bool = True) -> tuple[list[dict], list[str]]:
    """The pieces, and what has to be said about them. reads: this person may read the notes."""
    by: dict = {}
    for n in chart["notes"]:
        by.setdefault(n["encounter_id"], []).append(n)
    signed = sorted((v for v in chart["encounters"] if v["status"] in ("signed", "billed") and v["encounter_id"] in by), key=lambda v: v["date_of_service"], reverse=True)
    visits = [(v, *look_up._of_visit({"chief_complaint": None, **v}, by[v["encounter_id"]], chart)) for v in signed]
    lists: dict[str, list] = {}
    for e in look_up._of_chart(chart, today):
        lists.setdefault(e.title, []).append(e)
    out, notes = [], []
    for title in sorted(lists, key=lambda t: (FIRST.index(t) if t in FIRST else len(FIRST), t)):
        rows = sorted(lists[title], key=lambda e: (e.on or dt.date.min), reverse=True)
        dated = title not in ("Medication list", "Medication list, not taken any more", "Problem list", "Problem list, over", "Allergy")      # those name their days themselves
        out.append({"source": f"list/{title}", "title": NAMES.get(title, title), "on": None, "lines": [_line(e, dated) for e in rows[:60]]})
        if len(rows) > 60:
            notes.append(f"{NAMES.get(title, title)}: only the newest 60 of {len(rows)} are here.")
    chosen = visits
    if words.strip():
        flat = [e for es in lists.values() for e in es] + [e for _, es, _ in visits for e in es]
        q = look_up.understand(words, today, {w for e in flat for w in look_up.re.findall(r"[a-z]{4,}", f"{e.title} {e.text}".lower())}, signed[0]["date_of_service"] if signed else None)
        found = [(len(set().union(*(look_up._hits(q, e) for e in es), *(look_up._hits(q, look_up.Entry("Correction", f["text"])) for f in fx))), (v, es, fx)) for v, es, fx in visits]
        held = set().union(*(look_up._hits(q, e) for e in flat)) if q.groups else set()
        if missing := [g.said for k, g in enumerate(q.groups) if k not in held]:
            notes.append("No entry of this record holds these words: " + ", ".join(missing) + ". It may still stand there in other words.")
        best = [x for n, x in sorted(found, key=lambda f: -f[0]) if n]      # sorted() keeps the newest first among equals
        chosen = best + [x for x in visits if all(x is not y for y in best)][:1]      # and always the last visit
    room, shown = ROOM, set()
    for v, es, fixes in chosen:
        lines = [f"{e.title}{f' ({look_up.EYES[e.eye]})' if look_up.EYES.get(e.eye) else ''}: {e.text}" for e in es] + [f"CORRECTED LATER, on {look_up._on(f['on'])}: {f['text']}" for f in fixes if f["text"].strip()]
        if shown and sum(map(len, lines)) > room:
            continue
        room -= sum(map(len, lines))
        shown.add(v["encounter_id"])
        out.append({"source": f"visit/{v['encounter_id']}", "title": f"Visit of {look_up._on(v['date_of_service'])}{' (corrected later)' if fixes else ''}", "on": str(v["date_of_service"]), "lines": lines or ["Nothing is written in this note."]})
    if left := [v for v in signed if v["encounter_id"] not in shown]:
        notes.append(f"{len(left)} more signed visit{'s are' if len(left) > 1 else ' is'} not in this answer, of {', '.join(look_up._on(v['date_of_service']) for v in left[:25])}{' and older' if len(left) > 25 else ''}. Ask with other words to read them.")
    lost = [v for v in chart["encounters"] if reads and v["status"] in ("signed", "billed") and v["encounter_id"] not in by]
    if lost:
        notes.append(f"Signed, but its note could not be read here: the visit of {', '.join(look_up._on(v['date_of_service']) for v in lost)}.")
    if reads and not signed and not lost:
        notes.append("There is no signed visit.")
    if waits := sorted(v["date_of_service"] for v in chart["encounters"] if v["status"] in ("queued", "in-progress")):
        notes.append(f"Not signed yet, and not in this answer: the visit of {', '.join(map(look_up._on, waits))}.")
    other = [(sum(v["status"] == "cancelled" for v in chart["encounters"]), "cancelled visits"), (sum(r["status"] == "scheduled" for r in chart["recalls"]), "return visits that are booked already (see the bookings)"),
             (sum(a["status"] not in ("cancelled", "no-show", "left") and not (a["status"] == "scheduled" and look_up._day(a["starts_at"]) >= today) for a in chart["appointments"]), "bookings of earlier days or already checked in")]
    if any(n for n, _ in other):
        notes.append("On file, but not in this answer: " + ", ".join(f"{n} {what}" for n, what in other if n) + ".")
    return [{**s, "lines": [x for x in s["lines"] if x.strip()]} for s in out if any(x.strip() for x in s["lines"])], notes


@app.post("/patients/{patient_id}/record")
def record(patient_id: UUID, b: Look, user=Depends(auth.require_role("provider", "technician", "frontdesk", "biller", "admin")), conn=conn_for):
    _patient_exists(conn, patient_id)
    p = audit.read(conn, "patients", [conn.execute("SELECT patient_id, first_name, last_name, dob, insurance_payer_id, insurance_member_id, second_payer_id, second_member_id FROM patients WHERE patient_id = %s", (patient_id,)).fetchone()], "patient_id")[0]
    allowed = CHART_SECTIONS.get(user["role"])
    sections = main._chart(conn, patient_id, user["role"] if allowed is not None else None)
    may = lambda k: allowed is None or k in allowed      # noqa: E731
    chart = {k: sections[k]() if may(k) else [] for k in (*look_up.SECTIONS, "claims") if k != "asked"}
    for v in chart["encounters"] if allowed is not None else []:
        v["chief_complaint"] = None      # as on their chart page
    if allowed is None:
        chart["targets"] = audit.read(conn, "iop_targets", conn.execute("SELECT * FROM iop_targets WHERE patient_id = %s ORDER BY set_at DESC, eye", (patient_id,)).fetchall(), "target_id")
        chart["lens_plans"] = lens_plan.told(conn, patient_id)
        chart["surgeries"] = surgery_routes.told(conn, patient_id)
    out, notes = sources(chart, db.today(conn), b.words, may("notes"))
    if not may("notes") and chart["encounters"]:
        out.append({"source": "list/Visits", "title": "Visits", "on": None, "lines": [f"{look_up._on(v['date_of_service'])}: {v['status']}" for v in _some(sorted(chart["encounters"], key=lambda v: v["date_of_service"], reverse=True), 60, "Visits", notes)]})
    if chart["claims"]:
        out.append({"source": "list/Claims", "title": "Claims", "on": None, "lines": _bills(_some(chart["claims"], 40, "Claims", notes))})
    if user["role"] != "technician":
        out.append({"source": "list/Insurance", "title": "Insurance", "on": None, "lines": _insurers(p)})
    open_ = [t for t in (chart["tasks"] or []) if t["status"] == "open"]
    if open_:
        out.append({"source": "list/Open tasks", "title": "Open tasks", "on": None, "lines": [f"{t['title']} (for the {t['role']}{', due ' + look_up._on(t['due_on']) if t['due_on'] else ''}{', URGENT' if t.get('urgent') else ''})" for t in _some(sorted(open_, key=lambda t: not t.get("urgent")), 40, "Open tasks", notes)]})
    if may("asked"):
        asked = sections["asked"]()
        for name, rows in (("allergies", chart["allergies"]), ("medications", [m for m in chart["medications"] if m["status"] == "active"])):
            if not rows:
                notes.append(f"The list of {name} is empty: " + ("the patient was asked and said there are none." if (asked.get(name) or {}).get("known_none") else "nobody has written down that the patient was asked, so this does not mean there are none."))
    if hidden := [CALLED[k] for k in CALLED if not may(k) or k == "tasks" and allowed is not None]:
        notes.append("This person's role may not see here: " + ", ".join(hidden) + ".")
    notes.append("Never in this answer, whoever asks: the insurers' approvals, the result of the insurance check, what the patient owes, letters, pictures themselves, and dictated words that are not in a signed note. Say so if it was asked for, and where it stands: the patient's chart page.")
    if user["role"] != "biller":
        if join_charts.mixed_up(conn, patient_id, user["role"]):
            notes.append("CAREFUL: two people shared this chart once, and nobody has checked its lists since. An entry may belong to the other person.")
        if join_charts.others(conn, p, user["role"]):
            notes.append("CAREFUL: another chart may belong to the same person. What stands there is not in this answer.")
    return {"patient": {k: p[k] for k in ("patient_id", "first_name", "last_name", "dob")}, "notes": notes, "sources": out}
