"""The record of the day of an operation (app/surgery_day.py, migration 087): a nurse (technician) and a physician write it on one page, the surgeon's own part is the operative note (surgery_routes.py).
Switched on per clinic in Settings. Every entry stays as it was written: a correction or taking back is a new row."""
import datetime as dt
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Body, Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, db, diseases, join_charts, lens_plan, surgery, surgery_routes
from . import surgery_day as day_of
from .main import FRONT, app, asked, chart_lists, conn_for
from .textcheck import required_text

TEAM = ("provider", "technician")
ENTRIES = "SELECT x.*, u.full_name AS by FROM surgery_entries x JOIN users u ON u.user_id = x.recorded_by WHERE "


def on(conn) -> bool:
    return conn.execute("SELECT surgery_center FROM clinics WHERE clinic_id = current_clinic()").fetchone()["surgery_center"]


def _entries(conn, ids) -> list[dict]:
    return audit.read(conn, "surgery_entries", conn.execute(ENTRIES + "x.surgery_id = ANY(%s) ORDER BY x.recorded_at, x.entry_id", (list(ids),)).fetchall(), "entry_id") if ids else []


def _operation(conn, surgery_id) -> dict:
    s = conn.execute(surgery_routes.SHOWN.replace("SELECT s.*,", "SELECT s.*, (SELECT full_name FROM users a WHERE a.user_id = s.anesthetist) AS anesthetist_name,") + "WHERE s.surgery_id = %s", (surgery_id,)).fetchone()
    if not s:
        raise HTTPException(404, "operation not found")
    return audit.read(conn, "surgeries", [s], "surgery_id")[0]


def _facts(conn, s: dict, now: list[dict]) -> dict:
    """What the rules need beside the entries (surgery_day.watch, to_read)."""
    pid, today = s["patient_id"], db.today(conn)
    ops = conn.execute(surgery_routes.SHOWN + "WHERE s.patient_id = %s", (pid,)).fetchall()
    d = {**surgery_routes._holds(conn, pid), "surgeries": ops}
    lens, gone = d["lens"][s["eye"]], (asked(conn, pid).get("allergies") or {})
    if lens.get("check"):
        lens["check"]["today"] = lens["check"]["on"] == s["planned_on"]
    visit = next(iter(sorted((v for v in surgery_routes._visits(conn, [s["surgery_id"]]) if v["status"] != "closed"), key=lambda v: v["after_days"])), None)
    return {"before": surgery.before(s, d) if s["status"] == "planned" else [], "lens": lens, "lists": chart_lists(conn, pid, True), "clock": _clock(conn) if s["planned_on"] == today else None,
            "asked": bool(gone.get("holds") and not gone.get("mentioned") and gone["asked_on"] == s["planned_on"]), "no_allergies": bool(gone.get("known_none")), "said_allergies": d["said_allergies"],
            "mixed": bool(join_charts.mixed_up(conn, pid, "provider")), "consent": surgery_routes._consents(conn, pid, [s], today).get(s["surgery_id"]), "medicines": [m["name"] for m in d["medications"]],
            "namesake": bool(s["planned_on"] and conn.execute("SELECT 1 FROM surgeries o JOIN patients p ON p.patient_id = o.patient_id JOIN patients me ON me.patient_id = %s WHERE o.planned_on = %s AND o.status <> 'off' AND p.patient_id <> me.patient_id "
                                                               "AND (lower(p.last_name) = lower(me.last_name) OR p.dob = me.dob) LIMIT 1", (pid, s["planned_on"])).fetchone()),
            "first_visit": None if not visit else "booked" if visit["booked"] or visit["status"] == "done" else "missing", "visit": visit and {"name": surgery.visit_name(visit["after_days"]), "due_on": visit["due_on"], "starts_at": visit["starts_at"]},
            "noted": s["status"] == "done"}


def _clock(conn) -> str:
    return f"{dt.datetime.now(conn.info.timezone):%H:%M}"


def _page(conn, s: dict) -> dict:
    who = conn.execute("SELECT patient_id, first_name, last_name, dob, phone, language, needs_interpreter FROM patients WHERE patient_id = %s", (s["patient_id"],)).fetchone()
    audit.read(conn, "patients", [who], "patient_id")
    diseases.DAY.set(s["planned_on"] or db.today(conn))
    rows = _entries(conn, [s["surgery_id"]])
    now = day_of.live(rows, s["planned_on"])
    d, mine, zone = _facts(conn, s, now), {r["entry_id"] for r in now}, conn.info.timezone
    shown = lambda r: {**{k: r[k] for k in ("entry_id", "part", "content", "by", "recorded_at", "reason", "withdrawn", "day")}, "lines": day_of.lines(r["part"], r["content"], s),      # noqa: E731
                       "late": r["recorded_at"].astimezone(zone).date() if r["recorded_at"].astimezone(zone).date() != r["day"] else None}
    over = {r["replaces"]: r for r in rows if r["replaces"]}
    return {"patient": who, "on": on(conn), "today": db.today(conn), "clock": _clock(conn), "charts_ok": s["charts"] == lens_plan.charts(conn, s["patient_id"]),
            "operation": {**{k: s[k] for k in ("surgery_id", "eye", "kind", "name", "planned_on", "place", "anesthesia", "surgeon", "surgeon_name", "anesthetist", "anesthetist_name", "status", "off_reason", "rev")}, "called": surgery.called(s), "has_lens": surgery.has_lens(s)},
            "allergies": [{"substance": a["substance"], "reaction": a["reaction"]} for a in d["lists"]["allergies"]], "said_allergies": d["said_allergies"], "no_allergies": d["no_allergies"], "asked": d["asked"],
            "lens": {k: d["lens"].get(k) for k in ("state", "label", "aim", "check")} if surgery.has_lens(s) else None, "visit": d["visit"], "kind": day_of.kind_of(s, now),
            "watch": day_of.watch(s, now, d) if s["status"] != "off" else [], "steps": day_of.steps(s, now, d["noted"]), "waits": day_of.waits_for(s, now, d["noted"])[1], "entries": [shown(r) for r in now],
            "past": [{**shown(r), "why": over[r["entry_id"]]["reason"] if r["entry_id"] in over else None, "gone": bool(over.get(r["entry_id"]) and over[r["entry_id"]]["withdrawn"])} for r in rows if r["entry_id"] not in mine and not r["withdrawn"]],
            "physicians": conn.execute("SELECT user_id, full_name FROM users WHERE role = 'provider' AND disabled_at IS NULL ORDER BY full_name").fetchall()}


@app.get("/surgeries/{surgery_id}/day")
def get_day(surgery_id: UUID, user=Depends(auth.require_role(*TEAM)), conn=conn_for):
    return _page(conn, _operation(conn, surgery_id))


# ---------- writing ----------

Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Eye = Literal["OD", "OS"]


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rev: int                                                # of the operation: another surgeon, another day, and the page is read again first
    at: Clock
    note: required_text(1, 1000) | None = None
    corrects: UUID | None = None                            # the entry that stood in the form
    reason: required_text(3, 300) | None = None
    seen: list[str] = Field([], max_length=60)              # the lines this person was shown


def _whole(lo, hi):
    return Annotated[int, Field(strict=True, ge=lo, le=hi)] | None


class _Measured(_Entry):
    sys: _whole(30, 300) = None
    dia: _whole(10, 200) = None
    pulse: _whole(15, 300) = None
    spo2: _whole(30, 100) = None
    sugar: _whole(10, 1500) = None


class Arrival(_Measured):
    part: Literal["arrival"]
    birthday: dt.date | None = None                         # from the wristband; left out only in a correction
    says: Eye                                               # the eye the patient names
    marked: Eye | None = None                               # None: not marked yet
    ate: Clock | None = None
    drank: Clock | None = None
    escort: required_text(2, 120) | None = None


class Anesthesia(_Entry):
    part: Literal["anesthesia"]
    kind: Literal["topical", "block", "sedation", "general"]
    asa: Annotated[int, Field(strict=True, ge=1, le=5)]
    airway: _whole(1, 4) = None
    exam: required_text(2, 1000) | None = None
    earlier: required_text(2, 1000) | None = None
    agreed: bool = False


class TimeOut(_Entry):
    part: Literal["timeout"]
    birthday: dt.date                                       # from the wristband, once more
    eye: Eye                                                # the marked one, looked at once more
    present: required_text(2, 300)
    despite: required_text(3, 500) | None = None            # why it goes on beside a stop


class Vitals(_Measured):
    part: Literal["vitals"]


class Drug(_Entry):
    part: Literal["drug"]
    name: required_text(2, 120)
    dose: required_text(1, 80)
    route: Literal["drops", "eye", "iv", "mouth", "other"]


class Moment(_Entry):
    part: Literal["moment"]
    what: Literal["in_room", "anesthesia_start", "surgery_start", "surgery_end", "out_of_room"]


class Release(_Entry):
    part: Literal["release"]


class Home(_Entry):
    part: Literal["home"]
    escort: required_text(2, 120) | None = None
    pain: _whole(0, 10) = None
    told: bool = False


EntryIn = Annotated[Arrival | Anesthesia | TimeOut | Vitals | Drug | Moment | Release | Home, Field(discriminator="part")]
NOT_WRITTEN = "Nothing was written down."


def _open(conn, surgery_id, rev) -> dict:
    """The operation, locked, if this page may write on its day."""
    if not on(conn):
        raise HTTPException(409, "The surgery center is switched off in Settings.")
    surgery_routes._mine_or_409(conn, surgery_id, rev)
    s = _operation(conn, surgery_id)
    if s["charts"] != lens_plan.charts(conn, s["patient_id"]):
        raise HTTPException(409, "Two charts were joined or separated after this was planned. The surgeon has to say first whose operation it is (page Surgery).")
    if not s["planned_on"]:
        raise HTTPException(409, "This operation has no day yet. Give it one first (page Surgery).")
    if s["planned_on"] > db.today(conn):
        raise HTTPException(409, f"This operation is planned for {surgery.day_words(s['planned_on'])}. If it is done today, change its day first (page Surgery).")
    return s


@app.post("/surgeries/{surgery_id}/day", status_code=201)
def write(surgery_id: UUID, body: Annotated[EntryIn, Body()], user=Depends(auth.require_role(*TEAM)), conn=conn_for):
    if body.part in ("anesthesia", "release") and user["role"] != "provider":
        raise HTTPException(403, "Only a physician writes this.")
    s = _open(conn, surgery_id, body.rev)
    diseases.DAY.set(s["planned_on"])
    rows = _entries(conn, [surgery_id])
    now = day_of.live(rows, s["planned_on"])
    old = next((r for r in now if r["entry_id"] == body.corrects), None) if body.corrects else None
    same = next((r for r in now if r["part"] == body.part and (body.part in day_of.ONCE or body.part == "moment" and r["content"]["what"] == body.what)), None)
    if body.corrects and (not old or old["part"] != body.part) or same and same is not old:
        raise HTTPException(409, {"code": "changed", "message": "Somebody has written or corrected this meanwhile. Look at it again."})
    if bool(old) != bool(body.reason):
        raise HTTPException(422, "Say what is corrected." if old else "A reason belongs to a correction.")
    if s["status"] == "off" and body.part not in ("vitals", "drug", "release", "home"):
        raise HTTPException(409, "This operation was called off.")
    if s["planned_on"] == db.today(conn) and body.at > _later(_clock(conn), 2):
        raise HTTPException(422, "That time is still to come.")
    c = body.model_dump(exclude={"rev", "part", "corrects", "reason", "seen", "birthday"})
    _whose(conn, s, body, old)
    if "sys" in c:
        if (c["sys"] is None) != (c["dia"] is None) or c["sys"] is not None and c["sys"] <= c["dia"]:
            raise HTTPException(422, "Blood pressure: write both numbers, the upper one first.")
        if body.part == "vitals" and all(c[k] is None for k in day_of.LIMITS):
            raise HTTPException(422, "Write at least one number.")
    after = sorted([r for r in now if r is not old] + [{"part": body.part, "content": c, "entry_id": None, "recorded_at": None}], key=lambda r: r["content"]["at"])
    d = _facts(conn, s, after)
    found = day_of.to_read(body.part, c, s, after, day_of.watch(s, after, d), d)
    texts = [x["text"] for x in found]
    stops = [x["text"] for x in found if x["level"] == "stop"]
    if set(texts) - set(body.seen) or body.part == "timeout" and stops and not body.despite:
        raise HTTPException(409, {"code": "look", "message": "Read this out loud, then go on." if body.part == "timeout" else "Please read this before it is saved.", "lines": found, "stops": bool(stops)})
    if body.part in ("timeout", "drug"):
        c["read"] = texts      # what stood there when they went on
    if body.part == "timeout" and not stops:
        c["despite"] = None
    _insert(conn, s, body.part, c, old and old["entry_id"], body.reason)
    return _page(conn, _operation(conn, surgery_id))


def _later(at: str, minutes: int) -> str:
    """A few minutes on, for clocks that differ; never past midnight."""
    m = min(int(at[:2]) * 60 + int(at[3:]) + minutes, 1439)
    return f"{m // 60:02d}:{m % 60:02d}"


def _whose(conn, s, body, old) -> None:
    """The birthday from the wristband, and at the time-out the marked eye. What is not this patient's or not this operation's is not written down here at all."""
    if body.part not in ("arrival", "timeout"):
        return
    if body.birthday is None and not old:
        raise HTTPException(422, "Type the birthday from the wristband.")
    born = conn.execute("SELECT dob FROM patients WHERE patient_id = %s", (s["patient_id"],)).fetchone()["dob"]
    if body.birthday is not None and body.birthday != born:
        raise HTTPException(409, {"code": "stop", "message": f"STOP. The birthday from the wristband is not the one of this chart. This may be another patient. {NOT_WRITTEN}"})
    if body.part == "timeout" and body.eye != s["eye"]:
        raise HTTPException(409, {"code": "stop", "message": f"STOP. The {surgery.EYES[body.eye].upper()} is marked, and this operation is planned for the {surgery.EYES[s['eye']].upper()}. {NOT_WRITTEN} Ask the surgeon."})


def _insert(conn, s, part, content, replaces=None, reason=None, withdrawn=False) -> None:
    conn.execute("INSERT INTO surgery_entries (patient_id, encounter_id, surgery_id, day, part, content, replaces, reason, withdrawn) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                 (s["patient_id"], s["encounter_id"], s["surgery_id"], s["planned_on"], part, Jsonb(content), replaces, reason, withdrawn))


class BackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rev: int
    entry_id: UUID
    reason: required_text(3, 300)


@app.post("/surgeries/{surgery_id}/day/take-back")
def take_back_entry(surgery_id: UUID, body: BackIn, user=Depends(auth.require_role(*TEAM)), conn=conn_for):
    """Written by mistake. It stays on file as taken back."""
    s = _open(conn, surgery_id, body.rev)
    old = next((r for r in day_of.live(_entries(conn, [surgery_id]), s["planned_on"]) if r["entry_id"] == body.entry_id), None)
    if not old:
        raise HTTPException(409, {"code": "changed", "message": "Somebody has corrected this meanwhile. Look at it again."})
    if old["part"] in ("anesthesia", "release") and user["role"] != "provider":
        raise HTTPException(403, "Only a physician takes this back.")
    _insert(conn, s, old["part"], old["content"], old["entry_id"], body.reason, True)
    return _page(conn, _operation(conn, surgery_id))


# ---------- for the other pages ----------

def still_here(conn, s: dict) -> bool:
    """surgery_routes.change_surgery: the patient came for it and has not gone home."""
    now = day_of.live(_entries(conn, [s["surgery_id"]]), s["planned_on"])
    return bool(day_of.one(now, "arrival") and not day_of.one(now, "home"))


def _short(s: dict, now: list[dict]) -> dict:
    noted = s["status"] == "done"
    at, waits = day_of.waits_for(s, now, noted)
    a, h = day_of.one(now, "arrival"), day_of.one(now, "home")
    return {"next": at, "waits": waits, "arrived": a and a["at"], "home": h and h["at"], "anesthesia": (day_of.one(now, "anesthesia") or {}).get("kind"), "stops": [x["text"] for x in day_of.of_entries(s, now)] if s["status"] != "off" else [],
            "words": " · ".join(f"{x['name'].lower() if i else x['name']} {x['line']}" for i, x in enumerate(x for x in day_of.steps(s, now, noted) if x["line"] and x["state"] == "done"))}


def of_page(conn, ops: list[dict]) -> dict:
    """surgery_routes._page: {surgery_id: one line about its day}, for operations that have one, or whose day has come in a clinic with a surgery center."""
    rows, active, today = _entries(conn, [s["surgery_id"] for s in ops]), bool(ops) and on(conn), db.today(conn)
    out = {}
    for s in ops:
        mine = [r for r in rows if r["surgery_id"] == s["surgery_id"]]
        if mine or active and s["status"] == "planned" and s["planned_on"] and s["planned_on"] <= today:
            out[s["surgery_id"]] = _short(s, day_of.live(mine, s["planned_on"]))
    return out


def on_the_list(conn) -> list[dict]:
    """GET /surgeries/open: who is operated on today, and everybody of another day who arrived and was never written down as gone home."""
    if not on(conn):
        return []
    ops = conn.execute(surgery_routes.SHOWN.replace("SELECT s.*,", "SELECT s.*, p.first_name, p.last_name, p.dob, p.phone, p.language, p.needs_interpreter,") + "JOIN patients p ON p.patient_id = s.patient_id "
                       "WHERE s.planned_on = current_date AND s.status <> 'off' OR EXISTS (SELECT 1 FROM surgery_entries x WHERE x.surgery_id = s.surgery_id AND x.day = s.planned_on AND x.part = 'arrival') "
                       "AND NOT EXISTS (SELECT 1 FROM surgery_entries h WHERE h.surgery_id = s.surgery_id AND h.day = s.planned_on AND h.part = 'home' AND NOT h.withdrawn AND NOT EXISTS (SELECT 1 FROM surgery_entries w WHERE w.replaces = h.entry_id AND w.withdrawn)) "
                       "ORDER BY s.planned_on, s.created_at, s.eye, s.surgery_id").fetchall()
    rows, out = _entries(conn, [s["surgery_id"] for s in ops]), []
    for s in ops:
        x = _short(s, day_of.live([r for r in rows if r["surgery_id"] == s["surgery_id"]], s["planned_on"]))
        if x["home"] and not x["stops"] or not x["arrived"] and s["planned_on"] != db.today(conn):      # gone home, or the arrival was taken back
            continue
        out.append({**{k: s[k] for k in ("surgery_id", "patient_id", "first_name", "last_name", "dob", "phone", "language", "needs_interpreter", "eye", "name", "planned_on", "place", "surgeon", "surgeon_name", "anesthetist", "status")}, "called": surgery.called(s), **x})
    audit.read(conn, "patients", out, "patient_id")
    audit.read(conn, "surgeries", out, "surgery_id")
    return out


def for_the_note(conn, s: dict, day: dt.date) -> list[str]:
    """surgery_routes.sign_note: what the record of the day says against the operative note. Nothing for an operation that has no such record (it was done somewhere else)."""
    now = day_of.live(_entries(conn, [s["surgery_id"]]), day)
    if not now:
        return []
    out = [f"Day of surgery: {x['text']}" for x in day_of.of_entries(s, now)]
    return out + (["Day of surgery: no time-out is written down."] if not day_of.one(now, "timeout") and not day_of.moment(now, "surgery_start") else [])


def told(conn, pid, ops: list[dict]) -> list[dict]:
    """surgery_routes.told: the record of each day, in words."""
    rows, out, zone = audit.read(conn, "surgery_entries", conn.execute(ENTRIES + "x.patient_id = %s ORDER BY x.recorded_at, x.entry_id", (pid,)).fetchall(), "entry_id"), [], conn.info.timezone
    for s in ops:
        mine = [r for r in rows if r["surgery_id"] == s["surgery_id"]]
        for day in sorted({r["day"] for r in mine}, reverse=True):
            now = day_of.live(mine, day)
            if now:
                out.append({"eye": s["eye"], "what": "Day of surgery", "on": day, "written": max(r["recorded_at"] for r in now).astimezone(zone).date(), "by": ", ".join(dict.fromkeys(r["by"] for r in now)), "done": True,
                            "lines": [("Operation", surgery.called(s)), *(x for r in now for x in day_of.lines(r["part"], r["content"], s))]})
    return out


# ---------- Settings ----------

class SwitchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool


@app.get("/clinic/surgery-center", dependencies=[Depends(auth.require_role(*FRONT))])
def center(conn=conn_for):
    return {"on": on(conn)}


@app.put("/clinic/surgery-center", dependencies=[Depends(auth.require_role("admin"))])
def set_center(body: SwitchIn, conn=conn_for):
    c = conn.execute("UPDATE clinics SET surgery_center = %s WHERE clinic_id = current_clinic() RETURNING clinic_id", (body.on,)).fetchone()
    audit.event(conn, "ADMIN", "clinics", c["clinic_id"], {"surgery_center": body.on})
    return center(conn)

