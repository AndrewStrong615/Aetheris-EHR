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


def _read(conn, surgery_id) -> tuple[dict, list[dict]]:
    """The operation with `day`, the day its record stands under, and everything that was ever written."""
    s, rows = _operation(conn, surgery_id), _entries(conn, [surgery_id])
    return {**s, "day": day_of.record_day(s, rows)}, rows


def _elsewhere(conn, s: dict, ops: list[dict]) -> list[str]:
    """The other eye's operation on the same day has a record of its own: what was given there is in the same patient."""
    others, out = [o for o in ops if o["surgery_id"] != s["surgery_id"] and o["planned_on"] and o["planned_on"] == s["planned_on"]], []
    rows = _entries(conn, [o["surgery_id"] for o in others])
    for o in others:
        now = day_of.live([x for x in rows if x["surgery_id"] == o["surgery_id"]], day_of.record_day(o, [x for x in rows if x["surgery_id"] == o["surgery_id"]]))
        n, given = day_of.one(now, "anesthesia"), [day_of.lines("drug", x["content"], o)[0][1] for x in now if x["part"] == "drug"]
        odd = [x for m in day_of.latest(now) for x in day_of.unusual(m)]
        if n or given or odd:
            out.append(f"Written down at {surgery.called(o)}, the same day: " + "; ".join(([f"anesthesia {surgery.ANESTHESIA[n['kind']]}"] if n else []) + given + odd) + ".")
    return out


def _facts(conn, s: dict, now: list[dict]) -> dict:
    """What the rules need beside the entries (surgery_day.watch, to_read)."""
    pid, today = s["patient_id"], db.today(conn)
    ops = conn.execute(surgery_routes.SHOWN + "WHERE s.patient_id = %s", (pid,)).fetchall()
    d = {**surgery_routes._holds(conn, pid), "surgeries": ops}
    lens, gone = d["lens"][s["eye"]], (asked(conn, pid).get("allergies") or {})
    if lens.get("check"):
        lens["check"]["today"] = lens["check"]["on"] == s["day"]
    visit = next(iter(sorted((v for v in surgery_routes._visits(conn, [s["surgery_id"]]) if v["status"] != "closed"), key=lambda v: v["after_days"])), None)
    return {"before": surgery.before(s, d) if s["status"] == "planned" else [], "lens": lens, "lists": chart_lists(conn, pid, True), "clock": _clock(conn) if s["day"] == today else None, "over": bool(s["day"] and s["day"] < today), "other": _elsewhere(conn, s, ops),
            "asked": bool(gone.get("holds") and not gone.get("mentioned") and gone["asked_on"] == s["day"]), "no_allergies": bool(gone.get("known_none")), "said_allergies": d["said_allergies"],
            "mixed": bool(join_charts.mixed_up(conn, pid, "provider")), "consent": surgery_routes._consents(conn, pid, [s], today).get(s["surgery_id"]), "medicines": [*(m["name"] for m in d["medications"]), *(x if isinstance(x, str) else x[1] for x in d["said_medicines"])],
            "namesake": bool(s["planned_on"] and conn.execute("SELECT 1 FROM surgeries o JOIN patients p ON p.patient_id = o.patient_id JOIN patients me ON me.patient_id = %s WHERE o.planned_on = %s AND o.status <> 'off' AND p.patient_id <> me.patient_id "
                                                               "AND (lower(p.last_name) = lower(me.last_name) OR p.dob = me.dob) LIMIT 1", (pid, s["planned_on"])).fetchone()),
            "first_visit": None if not visit else "booked" if visit["booked"] or visit["status"] == "done" else "missing", "visit": visit and {"name": surgery.visit_name(visit["after_days"]), "due_on": visit["due_on"], "starts_at": visit["starts_at"]},
            "noted": s["status"] == "done"}


def _clock(conn) -> str:
    return f"{dt.datetime.now(conn.info.timezone):%H:%M}"


def _page(conn, surgery_id) -> dict:
    s, rows = _read(conn, surgery_id)
    who = conn.execute("SELECT patient_id, first_name, last_name, dob, phone, language, needs_interpreter FROM patients WHERE patient_id = %s", (s["patient_id"],)).fetchone()
    audit.read(conn, "patients", [who], "patient_id")
    diseases.DAY.set(s["day"] or db.today(conn))
    now = day_of.live(rows, s["day"])
    d, mine, zone = _facts(conn, s, now), {r["entry_id"] for r in now}, conn.info.timezone
    shown = lambda r: {**{k: r[k] for k in ("entry_id", "part", "content", "by", "recorded_at", "reason", "withdrawn", "day")}, "lines": day_of.lines(r["part"], r["content"], s),      # noqa: E731
                       "late": r["recorded_at"].astimezone(zone).date() if r["recorded_at"].astimezone(zone).date() != r["day"] else None}
    over = {r["replaces"]: r for r in rows if r["replaces"]}
    here, kind = bool(day_of.one(now, "arrival") and not day_of.one(now, "home")), day_of.kind_of(s, now)
    return {"patient": who, "on": here or on(conn), "day": s["day"], "released": bool(day_of.released(now)), "again": bool(day_of.one(now, "arrival") and day_of.one(now, "home")) and s["status"] == "planned", "today": db.today(conn), "clock": _clock(conn), "charts_ok": s["charts"] == lens_plan.charts(conn, s["patient_id"]),
            "operation": {**{k: s[k] for k in ("surgery_id", "eye", "kind", "name", "planned_on", "place", "anesthesia", "surgeon", "surgeon_name", "anesthetist", "anesthetist_name", "status", "off_reason", "rev")}, "called": surgery.called(s), "has_lens": surgery.has_lens(s)},
            "allergies": [{"substance": a["substance"], "reaction": a["reaction"]} for a in d["lists"]["allergies"]], "said_allergies": d["said_allergies"], "no_allergies": d["no_allergies"], "asked": d["asked"],
            "lens": {k: d["lens"].get(k) for k in ("state", "label", "aim", "check")} if surgery.has_lens(s) else None, "visit": d["visit"], "kind": "sedation" if kind == "topical" and day_of.more_than_drops(s, now) else kind,
            "watch": day_of.watch(s, now, d) if s["status"] != "off" else [], "steps": day_of.steps(s, now, d["noted"]), "waits": day_of.waits_for(s, now, d["noted"])[1], "entries": [shown(r) for r in now],
            "past": [{**shown(r), "why": over[r["entry_id"]]["reason"] if r["entry_id"] in over else None, "gone": bool(over.get(r["entry_id"]) and over[r["entry_id"]]["withdrawn"])} for r in rows if r["entry_id"] not in mine and not r["withdrawn"]],
            "physicians": conn.execute("SELECT user_id, full_name FROM users WHERE role = 'provider' AND disabled_at IS NULL ORDER BY full_name").fetchall()}


@app.get("/surgeries/{surgery_id}/day")
def get_day(surgery_id: UUID, user=Depends(auth.require_role(*TEAM)), conn=conn_for):
    return _page(conn, surgery_id)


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


def _open(conn, surgery_id, rev) -> tuple[dict, list[dict]]:
    """The operation, locked, if this page may write on its day, and its entries."""
    surgery_routes._mine_or_409(conn, surgery_id, rev)
    s, rows = _read(conn, surgery_id)
    if not on(conn) and not _here(s, rows):                 # switched off while somebody is still in it: their record is finished
        raise HTTPException(409, "The surgery center is switched off in Settings.")
    if s["charts"] != lens_plan.charts(conn, s["patient_id"]):
        raise HTTPException(409, "Two charts were joined or separated after this was planned. The surgeon has to say first whose operation it is (page Surgery).")
    if not s["planned_on"]:
        raise HTTPException(409, "This operation has no day yet. Give it one first (page Surgery).")
    if s["planned_on"] > db.today(conn):
        raise HTTPException(409, f"This operation is planned for {surgery.day_words(s['planned_on'])}. If it is done today, change its day first (page Surgery).")
    return s, rows


@app.post("/surgeries/{surgery_id}/day", status_code=201)
def write(surgery_id: UUID, body: Annotated[EntryIn, Body()], user=Depends(auth.require_role(*TEAM)), conn=conn_for):
    if body.part in ("anesthesia", "release") and user["role"] != "provider":
        raise HTTPException(403, "Only a physician writes this.")
    s, rows = _open(conn, surgery_id, body.rev)
    today = db.today(conn)
    diseases.DAY.set(s["day"])
    now = day_of.live(rows, s["day"])
    again = body.part == "arrival" and not body.corrects and s["status"] == "planned" and day_of.one(now, "arrival") and day_of.one(now, "home")
    if again:
        now = []                                            # gone home, and here again: a new record begins (surgery_day.live)
    old = next((r for r in now if r["entry_id"] == body.corrects), None) if body.corrects else None
    same = next((r for r in now if r["part"] == body.part and (body.part in day_of.ONCE or body.part == "moment" and r["content"]["what"] == body.what) and not (body.part == "release" and not day_of.released(now))), None)
    if body.corrects and (not old or old["part"] != body.part) or same and same is not old:
        raise HTTPException(409, {"code": "changed", "message": "Somebody has written or corrected this meanwhile. Look at it again."})
    if bool(old) != bool(body.reason):
        raise HTTPException(422, "Say what is corrected." if old else "A reason belongs to a correction.")
    if s["status"] == "off" and body.part not in ("vitals", "drug", "release", "home"):
        raise HTTPException(409, "This operation was called off.")
    c = _placed(conn, s, body, now, old, today)
    _whose(conn, s, body, old)
    if "sys" in c:
        if (c["sys"] is None) != (c["dia"] is None) or c["sys"] is not None and c["sys"] <= c["dia"]:
            raise HTTPException(422, "Blood pressure: write both numbers, the upper one first.")
        if body.part == "vitals" and all(c[k] is None for k in day_of.LIMITS):
            raise HTTPException(422, "Write at least one number.")
    if again:
        c["again"] = True
    after = sorted([r for r in now if r is not old] + [{"part": body.part, "content": c, "entry_id": None, "recorded_at": None}], key=lambda r: day_of.when(r["content"]))
    d = _facts(conn, s, after)
    found = day_of.to_read(body.part, c, s, after, day_of.watch(s, after, d), d)
    texts = [x["text"] for x in found]
    stops = [x["text"] for x in found if x["level"] == "stop"]
    if set(texts) - set(body.seen) or body.part == "timeout" and stops and not body.despite:
        raise HTTPException(409, {"code": "look", "message": "Read this out loud, then go on." if body.part == "timeout" else "Please read this before it is saved.", "lines": found, "stops": bool(stops)})
    # what stood there when they went on. A correction keeps what was read before it: a chart that was tidied up since does not change what was known then
    was = old["content"] if old and (body.part != "drug" or old["content"]["name"].lower() == c["name"].lower()) else {}
    if kept := [*(was.get("read") or []), *(x for x in texts if x not in (was.get("read") or []))]:
        c["read"] = kept
    if body.part == "timeout":
        c["despite"] = (c["despite"] if stops else None) or was.get("despite")
    _insert(conn, s, body.part, c, old and old["entry_id"], body.reason)
    return _page(conn, surgery_id)


def _placed(conn, s, body, now, old, today) -> dict:
    """The entry as it is kept, with what its time and its words mean: after midnight, eaten after arriving, the eye that somebody named beside a drop."""
    c = body.model_dump(exclude={"rev", "part", "corrects", "reason", "seen", "birthday"})
    minutes, until = lambda t: int(t[:2]) * 60 + int(t[3:]), _later(_clock(conn), 2)      # noqa: E731
    came = day_of.one(now, "arrival") or min((r["content"] for r in now if not r["content"].get("next") and r is not old), key=lambda x: x["at"], default=None)
    # three hours before the patient came nobody could write anything here: it was the night after
    if s["day"] < today and body.part != "arrival" and came and minutes(body.at) + 180 < minutes(came["at"]):
        c["next"] = True
    if body.at > until and (s["day"] == today or c.get("next") and s["day"] == today - dt.timedelta(days=1)):
        raise HTTPException(422, "That time is still to come.")
    if body.part == "arrival":
        was = old["content"] if old else {}
        # 7:30 for somebody who came at 7:00 is a meal in the waiting room as soon as the clock has shown that time
        if here := [k for k in ("ate", "drank") if c[k] and c[k] > c["at"] and (k in was.get("here", ()) if c[k] == was.get(k) and c["at"] == was.get("at") else s["day"] == today and c[k] <= until)]:
            c["here"] = here
    if body.part == "drug" and body.route in ("drops", "eye"):
        c["eye"] = day_of.named_eye(f"{body.name} {body.dose}") or s["eye"]
    return c


def _later(at: str, minutes: int) -> str:
    """A few minutes on, for clocks that differ; never past midnight."""
    m = min(int(at[:2]) * 60 + int(at[3:]) + minutes, 1439)
    return f"{m // 60:02d}:{m % 60:02d}"


def _whose(conn, s, body, old) -> None:
    """The birthday from the wristband, and at the time-out the marked eye. The answer does not say which eye is planned: the second press would only repeat it. What is not this patient's or not this operation's is not written down here at all."""
    if body.part not in ("arrival", "timeout"):
        return
    if body.birthday is None and not old:
        raise HTTPException(422, "Type the birthday from the wristband.")
    born = conn.execute("SELECT dob FROM patients WHERE patient_id = %s", (s["patient_id"],)).fetchone()["dob"]
    if body.birthday is not None and body.birthday != born:
        raise HTTPException(409, {"code": "stop", "message": f"STOP. The birthday from the wristband is not the one of this chart. This may be another patient. {NOT_WRITTEN}"})
    if body.part == "timeout" and body.eye != s["eye"]:
        raise HTTPException(409, {"code": "stop", "message": f"STOP. That is not the eye this operation is planned for. {NOT_WRITTEN} Nobody goes on before the surgeon has looked at the mark and the plan with the patient."})


def _insert(conn, s, part, content, replaces=None, reason=None, withdrawn=False) -> None:
    conn.execute("INSERT INTO surgery_entries (patient_id, encounter_id, surgery_id, day, part, content, replaces, reason, withdrawn) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                 (s["patient_id"], s["encounter_id"], s["surgery_id"], s["day"], part, Jsonb(content), replaces, reason, withdrawn))


class BackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rev: int
    entry_id: UUID
    reason: required_text(3, 300)


@app.post("/surgeries/{surgery_id}/day/take-back")
def take_back_entry(surgery_id: UUID, body: BackIn, user=Depends(auth.require_role(*TEAM)), conn=conn_for):
    """Written by mistake. It stays on file as taken back."""
    s, rows = _open(conn, surgery_id, body.rev)
    old = next((r for r in day_of.live(rows, s["day"]) if r["entry_id"] == body.entry_id), None)
    if not old:
        raise HTTPException(409, {"code": "changed", "message": "Somebody has corrected this meanwhile. Look at it again."})
    if old["part"] in ("anesthesia", "release") and user["role"] != "provider":
        raise HTTPException(403, "Only a physician takes this back.")
    _insert(conn, s, old["part"], old["content"], old["entry_id"], body.reason, True)
    return _page(conn, surgery_id)


# ---------- for the other pages ----------

def _here(s: dict, rows: list[dict]) -> bool:
    now = day_of.live(rows, day_of.record_day(s, rows))
    return bool(day_of.one(now, "arrival") and not day_of.one(now, "home"))


def still_here(conn, s: dict) -> bool:
    """surgery_routes.change_surgery: the patient came for it and has not gone home."""
    return _here(s, _entries(conn, [s["surgery_id"]]))


def _short(s: dict, now: list[dict]) -> dict:
    noted = s["status"] == "done"
    at, waits = day_of.waits_for(s, now, noted)
    a, h = day_of.one(now, "arrival"), day_of.one(now, "home")
    return {"next": at, "waits": waits, "arrived": a and a["at"], "home": h and h["at"], "operated": noted or any(day_of.moment(now, x) for x in ("surgery_start", "surgery_end")), "anesthesia": (day_of.one(now, "anesthesia") or {}).get("kind"), "stops": [x["text"] for x in day_of.of_entries(s, now)] if s["status"] != "off" else [],
            "words": " · ".join(f"{x['name'].lower() if i else x['name']} {x['line']}" for i, x in enumerate(x for x in day_of.steps(s, now, noted) if x["line"] and x["state"] == "done"))}


def of_page(conn, ops: list[dict]) -> dict:
    """surgery_routes._page: {surgery_id: one line about its day}, for operations that have one, or whose day has come in a clinic with a surgery center."""
    rows, active, today = _entries(conn, [s["surgery_id"] for s in ops]), bool(ops) and on(conn), db.today(conn)
    out = {}
    for s in ops:
        mine = [r for r in rows if r["surgery_id"] == s["surgery_id"]]
        if mine or active and s["status"] == "planned" and s["planned_on"] and s["planned_on"] <= today:
            out[s["surgery_id"]] = _short(s, day_of.live(mine, day_of.record_day(s, mine)))
    return out


def on_the_list(conn) -> list[dict]:
    """GET /surgeries/open: who is operated on today, and everybody who arrived and was never written down as gone home, whatever day that was and also when the surgery center has been switched off meanwhile."""
    ops = conn.execute(surgery_routes.SHOWN.replace("SELECT s.*,", "SELECT s.*, p.first_name, p.last_name, p.dob, p.phone, p.language, p.needs_interpreter,") + "JOIN patients p ON p.patient_id = s.patient_id "
                       "WHERE %s AND s.planned_on = current_date AND s.status <> 'off' OR EXISTS (SELECT 1 FROM surgery_entries x WHERE x.surgery_id = s.surgery_id AND x.day BETWEEN s.planned_on - 1 AND s.planned_on AND x.part = 'arrival' AND x.replaces IS NULL "
                       "AND NOT EXISTS (SELECT 1 FROM surgery_entries h WHERE h.surgery_id = s.surgery_id AND h.day = x.day AND h.part = 'home' AND h.recorded_at > x.recorded_at AND NOT h.withdrawn AND NOT EXISTS (SELECT 1 FROM surgery_entries w WHERE w.replaces = h.entry_id))) "
                       "ORDER BY s.planned_on, s.created_at, s.eye, s.surgery_id", (on(conn),)).fetchall()
    rows, out, today = _entries(conn, [s["surgery_id"] for s in ops]), [], db.today(conn)
    for s in ops:
        mine = [r for r in rows if r["surgery_id"] == s["surgery_id"]]
        day = day_of.record_day(s, mine)
        x = _short(s, day_of.live(mine, day))
        # over: gone home after the operation, or after it was called off. Gone home without one, it stays there for the day: somebody gives it another day or calls it off
        if x["home"] and not x["stops"] and (x["operated"] or s["status"] == "off") or not x["arrived"] and day != today:
            continue
        out.append({**{k: s[k] for k in ("surgery_id", "patient_id", "first_name", "last_name", "dob", "phone", "language", "needs_interpreter", "eye", "name", "planned_on", "place", "surgeon", "surgeon_name", "anesthetist", "status")}, "day": day, "called": surgery.called(s), **x})
    audit.read(conn, "patients", out, "patient_id")
    audit.read(conn, "surgeries", out, "surgery_id")
    return out


def wrong_day(conn, s: dict, day: dt.date) -> list[str]:
    """surgery_routes.sign_note, first version: the patient came on a day, so the operation was on that day or, past midnight, on the next. Another one would take the whole record of the day away, with everything that speaks against it."""
    rows = _entries(conn, [s["surgery_id"]])
    came = day_of.record_day(s, rows)
    if not day_of.one(day_of.live(rows, came), "arrival") or came <= day <= came + dt.timedelta(days=1):
        return []
    return [f"The patient came to the surgery center for this on {surgery.day_words(came)}, and the note says {surgery.day_words(day)}. Correct the day of the note, or take the arrival back first if it was written by mistake."]


def for_the_note(conn, s: dict) -> list[str]:
    """surgery_routes.sign_note: what the record of the day says against the operative note, whatever day the note names. Nothing for an operation that has no such record (it was done somewhere else)."""
    rows = _entries(conn, [s["surgery_id"]])
    now = day_of.live(rows, day_of.record_day(s, rows))
    if not now:
        return []
    out = [f"Day of surgery: {x['text']}" for x in day_of.of_entries(s, now)]
    return out + (["Day of surgery: no time-out is written down."] if not day_of.one(now, "timeout") and not out else [])


def told(conn, pid, ops: list[dict]) -> list[dict]:
    """surgery_routes.told: the record of each day, in words."""
    rows, out, zone = audit.read(conn, "surgery_entries", conn.execute(ENTRIES + "x.patient_id = %s ORDER BY x.recorded_at, x.entry_id", (pid,)).fetchall(), "entry_id"), [], conn.info.timezone
    for s in ops:
        mine = [r for r in rows if r["surgery_id"] == s["surgery_id"]]
        for day in sorted({r["day"] for r in mine}, reverse=True):
            now = day_of.live(mine, day, every=True)
            if now:
                out.append({"eye": s["eye"], "what": "Day of surgery", "on": day, "written": max(r["recorded_at"] for r in now).astimezone(zone).date(), "by": ", ".join(dict.fromkeys(r["by"] for r in now)), "done": True, "how": "Written by",
                            "lines": [("Operation", surgery.called(s)), *([("Called off", s["off_reason"])] if s["status"] == "off" else []), *(x for r in now for x in day_of.lines(r["part"], r["content"], s))]})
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

