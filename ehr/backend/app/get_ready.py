"""The visit assistant before the clinic day: "Get me ready for today". GET /get-ready

One row per patient of this doctor on one day, in the order of the day, also for those who are only booked and have no visit yet. Beside the name what the chart holds, in up to five groups:
  Urgent or waiting     today's urgent measurements, calls that wait for a doctor, a doctor's "come today". This group is never cut short, whatever else the chart holds
  New                   since the last signed visit: notes for this visit, answered calls, scans and results nobody has read, missed appointments, what came on or off a list, corrected and late signed visits
  Still open            earlier visits that are not signed, referrals and other open work
  Ordered, still open   orders nobody has closed
  Tests on file         watching.py: a drug or disease on the list for long, and the newest test of its kind here
The rules are those of the visit's own box (recap.py), whose code this is: dated facts in the chart's own words, never a reason or advice, never that something is due or late, and never "nothing has
changed": an empty row says only that none of these entries was found. A part that could not be read is named as such, a chart that two people may share shows no entry at all.
It reads only, no AI. Doctors only, their own patients; every row that is shown is logged as seen on a list.
"""
import datetime as dt
import logging
import re
from collections import Counter
from uuid import UUID

from fastapi import Depends, HTTPException

from . import ask_all, audit, auth, before_leaving, calls, db, join_charts, logsafe, main, next_time, recap, told_meds, urgent, watching
from .call_words import strongest, worrying
from .main import app, conn_for

log = logging.getLogger(__name__)
NO_VISIT = UUID(int=0)          # as in ask_chart.py: the patient is booked, nobody has opened a visit
AHEAD = 31                      # days; "get me ready for Monday" is asked on Friday
SHOWN = 4                       # entries of one group; how many more there are is said
_AND_EYE = before_leaving._AND_EYE
_NAMES = {"OD": re.compile(r"right eye|\bOD\b", re.I), "OS": re.compile(r"left eye|\bOS\b", re.I), "OU": re.compile(r"both eyes|\bOU\b", re.I)}
_BESIDE = {"OD": "Right eye: ", "OS": "Left eye: ", "OU": "Both eyes: "}
_EPOCH = dt.datetime(1900, 1, 1, tzinfo=dt.timezone.utc)

PEOPLE = "p.patient_id, p.first_name, p.last_name, p.dob"
VISITS = (f"SELECT e.*, {PEOPLE}, (SELECT min(a.starts_at) FROM appointments a WHERE a.encounter_id = e.encounter_id AND a.status IN ('checked-in', 'left')) AS starts_at, {main.LEFT_UNSEEN} AS left_unseen, EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind <> 'moved') AS note_started FROM encounters e JOIN patients p USING (patient_id, clinic_id) "
          f"WHERE e.provider_id = %(me)s AND e.date_of_service = %(day)s AND e.status <> 'cancelled' AND NOT {main.PATIENT_LEFT} ORDER BY e.created_at, e.encounter_id")
# a visit the doctor began without the front desk belongs to its booking (rows); once it is signed, the booking is over
BOOKED = (f"SELECT a.appointment_id, a.starts_at, a.reason, {PEOPLE} FROM appointments a JOIN patients p USING (patient_id, clinic_id) "
          f"WHERE a.provider_id = %(me)s AND a.starts_at::date = %(day)s AND a.status = 'scheduled' AND NOT EXISTS (SELECT 1 FROM encounters e WHERE {main.SEEN_WITHOUT_DESK} AND e.status IN ('signed', 'billed'))")


def _with_eye(title: str, eye: str | None) -> str:
    return title + ("" if eye in _NAMES and _NAMES[eye].search(title) else _AND_EYE.get(eye, ""))      # "dry eye workup" names no side


def _said(line: dict) -> str:
    return _BESIDE.get(line["eye"], "") + line["text"] + (f" \u201c{line['quote']}\u201d" if line["quote"] else "")


def _first(conn, e, today) -> tuple[list[str], set]:
    """(what is urgent or waits for a doctor, the numbers of these calls). Looked for by themselves, so that nothing else can hide them."""
    on = lambda day: recap._on(day, today)      # noqa: E731
    out = [f"Today: {r['text']}" for r in urgent.typed(conn, e["encounter_id"], {})] if e["encounter_id"] != NO_VISIT else []      # measured today
    told = conn.execute("SELECT c.call_id, c.said, c.taken_at::date AS on, w.answer_id, w.words, w.answered_at::date AS day, u.full_name AS doctor FROM patient_calls c "      # and nobody has seen them since
                        "JOIN LATERAL (SELECT x.answer_id, x.answer, x.words, x.answered_at, x.answered_by FROM call_answers x WHERE x.call_id = c.call_id ORDER BY x.answer = 'refill', x.answered_at DESC LIMIT 1) w ON w.answer = 'today' JOIN users u ON u.user_id = w.answered_by "
                        "WHERE c.patient_id = %s AND w.answered_at::date >= current_date - %s AND NOT EXISTS (SELECT 1 FROM encounters s WHERE s.patient_id = c.patient_id AND s.status IN ('signed', 'billed') AND s.signed_at > w.answered_at AND s.date_of_service >= w.answered_at::date) "
                        "ORDER BY w.answered_at DESC, c.call_id", (e["patient_id"], urgent.COME_TODAY)).fetchall()
    out += [f"{c['doctor']} said \u201ccome today\u201d, {on(c['day'])}{': ' + c['words'] if c['words'] else ''}. The call, {on(c['on'])}: \u201c{recap.bare(c['said'])}\u201d" for c in told]
    waits = conn.execute(f"SELECT c.call_id, c.said, c.appointment_id, c.taken_at::date AS on FROM patient_calls c LEFT JOIN appointments a ON a.appointment_id = c.appointment_id {calls._NEWEST} WHERE c.patient_id = %s AND {calls._WAITS} ORDER BY c.taken_at, c.call_id", (e["patient_id"],)).fetchall()
    waits.sort(key=lambda c: 0 if strongest(c["said"]) else 1 if worrying(c["said"]) else 2)
    out += [f"{'The reason of a booking' if c['appointment_id'] else 'A call'} waits for a doctor, {on(c['on'])}: \u201c{recap.bare(c['said'])}\u201d" for c in waits]
    audit.read(conn, "patient_calls", [*told, *waits], "call_id")
    audit.read(conn, "call_answers", told, "answer_id")
    return out, {str(c["call_id"]) for c in (*told, *waits)}


def _new(conn, e, last, named, today) -> list[str]:
    """named: the calls that stand under "Urgent or waiting"."""
    on = lambda day: recap._on(day, today)      # noqa: E731
    out = [f"Note for this visit, {on(n['said_on'])}: \u201c{n['words']}\u201d" for n in next_time.shown(conn, e) if n["place"] == "now"]
    f = conn.execute("SELECT iop_od, iop_os FROM clinical_findings WHERE encounter_id = %s", (e["encounter_id"],)).fetchone() or {}
    # without a signed visit here every call counts, but not every entry of the lists: they were typed in when the patient registered
    begin = last or {"encounter_id": NO_VISIT, "date_of_service": dt.date(1900, 1, 1), "created_at": _EPOCH, "signed_at": _EPOCH}
    lines = [x for x in recap.since(conn, e, begin, f, today, listed=named) if last or x["kind"] != "added"]
    out += [_said(x) for x in lines if x["kind"] != "added"]
    for s in before_leaving._unread(conn, e["patient_id"], open_too=True):
        what = f"Report: {s['title']}" if s["title"] else _with_eye(s["description"] or before_leaving.KINDS.get(s["kind"], "Scan"), s["eye"])
        out.append(f"{what} ({on(s['on'])}): {'changed since a doctor read it' if s['outdated'] else 'not read by a doctor yet'}")
    out += [_said(x) for x in lines if x["kind"] == "added"]
    if last:
        # "since the last visit" counts from its day as well: it may have been signed much later
        for v in audit.read(conn, "encounters", conn.execute("SELECT encounter_id, date_of_service AS on, signed_at::date AS signed FROM encounters WHERE patient_id = %s AND status IN ('signed', 'billed') AND date_of_service < %s AND signed_at > %s ORDER BY signed_at DESC, encounter_id",
                                                             (e["patient_id"], last["date_of_service"], last["signed_at"])).fetchall(), "encounter_id"):
            out.append(f"Visit of {on(v['on'])} was signed {on(v['signed'])}, after the last visit")
        fixed = conn.execute("SELECT n.note_id, n.content, n.created_at::date AS day, v.date_of_service AS on FROM notes n JOIN encounters v ON v.encounter_id = n.encounter_id WHERE v.patient_id = %s AND n.kind = 'amendment' AND n.created_at > %s ORDER BY n.created_at DESC, n.note_id",
                             (e["patient_id"], last["signed_at"])).fetchall()
        fixed = [n for n in fixed if n["content"].get("text") and not n["content"].get("billing_codes")]      # an answer to the biller corrects no note
        out += [f"Visit of {on(n['on'])} was corrected {on(n['day'])}: \u201c{n['content']['text']}\u201d" for n in audit.read(conn, "notes", fixed, "note_id")]
        used = conn.execute("SELECT med_id, name, eye, use_kind, use_words, use_on FROM medications WHERE patient_id = %s AND status = 'active' AND use_kind IS NOT NULL AND use_on > %s ORDER BY use_on DESC, med_id", (e["patient_id"], last["date_of_service"])).fetchall()
        out += [f"{_with_eye(m['name'], m['eye'])}: {told_meds.used(m)}" for m in audit.read(conn, "medications", used, "med_id")]
        # what the chart lacks now, and warns of no more
        off = conn.execute("SELECT x.allergy_id, x.substance, x.removed_at::date AS day, x.removed_reason FROM allergies x WHERE x.patient_id = %s AND (x.removed_at > %s OR x.removed_at::date > %s) "
                           "AND NOT EXISTS (SELECT 1 FROM allergies y WHERE y.patient_id = x.patient_id AND y.removed_at IS NULL AND lower(y.substance) = lower(x.substance)) ORDER BY x.removed_at DESC, x.allergy_id", (e["patient_id"], last["signed_at"], last["date_of_service"])).fetchall()
        out += [f"Taken off the allergies: {a['substance']} ({on(a['day'])})" + (f": \u201c{a['removed_reason']}\u201d" if a["removed_reason"] else "") for a in audit.read(conn, "allergies", off, "allergy_id")]
        ended = conn.execute("SELECT problem_id, description, eye, ended_at::date AS day, ended_reason FROM problems WHERE patient_id = %s AND status IN ('resolved', 'mistake') AND replaced_by IS NULL AND (ended_at > %s OR ended_at::date > %s) ORDER BY ended_at DESC, problem_id",
                             (e["patient_id"], last["signed_at"], last["date_of_service"])).fetchall()
        out += [f"Taken off the problem list: {_with_eye(p['description'], p['eye'])} ({on(p['day'])})" + (f": \u201c{p['ended_reason']}\u201d" if p["ended_reason"] else "") for p in audit.read(conn, "problems", ended, "problem_id")]
        gone = conn.execute("SELECT med_id, name, eye, stopped_at::date AS day, stopped_reason FROM medications WHERE patient_id = %s AND status = 'stopped' AND NOT mistake AND replaced_by IS NULL AND stopped_encounter IS NULL "
                            "AND (stopped_at > %s OR stopped_at::date > %s) ORDER BY stopped_at DESC, med_id", (e["patient_id"], last["signed_at"], last["date_of_service"])).fetchall()
        out += [f"Taken off the medication list: {_with_eye(m['name'], m['eye'])} ({on(m['day'])})" + (f": \u201c{m['stopped_reason']}\u201d" if m["stopped_reason"] else "") for m in audit.read(conn, "medications", gone, "med_id")]
    return out


def _open(conn, e, today) -> tuple[list[str], list[str]]:
    """(what is open, orders that are open)"""
    on, pid = lambda day: recap._on(day, today), e["patient_id"]      # noqa: E731
    out = [f"Visit of {on(v['on'])} not signed ({v['doctor']})" for v in audit.read(conn, "encounters", conn.execute(
        "SELECT e.encounter_id, e.date_of_service AS on, u.full_name AS doctor FROM encounters e JOIN users u ON u.user_id = e.provider_id WHERE e.patient_id = %s AND e.encounter_id <> %s AND e.status IN ('queued', 'in-progress') "
        f"AND NOT {main.PATIENT_LEFT} ORDER BY e.date_of_service, e.encounter_id", (pid, e["encounter_id"])).fetchall(), "encounter_id")]
    tasks = audit.read(conn, "tasks", conn.execute(
        "SELECT t.task_id, t.kind, t.title, t.eye, t.role, t.urgent, t.detail, least(t.created_at::date, v.date_of_service) AS made FROM tasks t LEFT JOIN encounters v ON v.encounter_id = t.encounter_id "
        "WHERE t.patient_id = %s AND t.status = 'open' AND (t.kind IN ('order', 'referral', 'rx', 'clinical') OR t.role = 'provider') ORDER BY t.urgent DESC, t.role <> 'provider', t.created_at, t.task_id", (pid,)).fetchall(), "task_id")
    text = lambda t: f"{'Urgent: ' if t['urgent'] else ''}{_with_eye(t['title'], t['eye'])} ({on(ask_all.ordered_on(t['made'], t['detail']))})"      # noqa: E731
    return out + [text(t) for t in tasks if t["kind"] != "order"], [text(t) for t in tasks if t["kind"] == "order"]


def of_patient(conn, e, user, today: dt.date) -> dict:
    """What stands beside the name. e: the visit, or a visit nobody has opened yet."""
    if join_charts.mixed_up(conn, e["patient_id"], "provider"):      # whose entries these are, nobody has sorted out yet
        return {"last": None, "parts": [{"label": "Please look", "items": ["Two people may share this chart, so nothing of it is shown here."], "more": 0}]}
    last = conn.execute("SELECT encounter_id, date_of_service, created_at, signed_at, provider_id FROM encounters WHERE patient_id = %s AND encounter_id <> %s AND status IN ('signed', 'billed') "
                        "AND date_of_service <= %s ORDER BY date_of_service DESC, signed_at DESC LIMIT 1", (e["patient_id"], e["encounter_id"], e["date_of_service"])).fetchone()
    parts, failed = [], []

    def part(label, find):
        """A fault in one part must not take the day away from the doctor, and must not look like "none"."""
        try:
            with audit.apart(conn):
                return find()
        except Exception as exc:
            log.error("get ready: %s", logsafe.error(exc))
            failed.append(label)
            return None

    first, named = part("Urgent or waiting", lambda: _first(conn, e, today)) or ([], set())
    new = part("New", lambda: _new(conn, e, last, named, today)) or []
    still, ordered = part("Still open", lambda: _open(conn, e, today)) or ([], [])
    second = part("Second chart", lambda: bool(join_charts.others(conn, e, "provider")))
    tests = None if second else part("Tests on file", lambda: [x["text"] for x in watching.of(conn, e, today)])
    look = ["There may be a second chart of this patient. Its entries are not in here"] if second else []      # nor its calls, scans and tests
    if failed:
        look.append("A part of this chart could not be read: " + ", ".join(failed))
    for label, items in (("Please look", look), ("Urgent or waiting", first), ("New", new), ("Still open", still), ("Ordered, still open", ordered), ("Tests on file", tests or [])):
        items = [x if k == 1 else f"{x} ({k} of these)" for x, k in Counter(items).items()]
        shown = len(items) if label in ("Please look", "Urgent or waiting") else SHOWN
        if items:
            parts.append({"label": label, "items": items[:shown], "more": max(0, len(items) - shown)})
    if last:
        audit.read(conn, "encounters", [last], "encounter_id")
        by = conn.execute("SELECT full_name FROM users WHERE user_id = %s", (last["provider_id"],)).fetchone()["full_name"]
    return {"last": {"on": str(last["date_of_service"]), "by": None if str(last["provider_id"]) == str(user["sub"]) else by} if last else None, "parts": parts}


def rows(conn, visits: list[dict], booked: list[dict], user, day: dt.date, now: dt.datetime, today: dt.date, of=of_patient) -> list[dict]:
    """One row per patient in the order of the day. Somebody with two bookings, or a visit and a booking, is one patient. A visit that was begun without the front desk has the time of the booking."""
    people: dict = {}
    due = {a["patient_id"]: a["starts_at"] for a in reversed(booked)}      # the first one
    for v in visits:
        people.setdefault(v["patient_id"], []).append((v["starts_at"] or due.get(v["patient_id"]) or v["created_at"], "" if v["patient_id"] in due and not v["starts_at"] else str(v["encounter_id"]), v))
    for a in booked:
        e = {**{k: a[k] for k in ("patient_id", "first_name", "last_name", "dob")}, "encounter_id": NO_VISIT, "provider_id": user["sub"], "date_of_service": day, "status": "queued", "chief_complaint": a["reason"], "created_at": now,
             "signed_at": None, "urgent_noted": None, "urgent_noted_at": None, "starts_at": a["starts_at"], "note_started": False, "left_unseen": False}
        people.setdefault(a["patient_id"], []).append((a["starts_at"], str(a["appointment_id"]), e))
    out, names = [], [f"{x[0][2]['last_name']}, {x[0][2]['first_name']}".casefold() for x in people.values()]
    for times in sorted((sorted(x, key=lambda t: t[:2]) for x in people.values()), key=lambda x: x[0][:2]):
        # who is here has a visit to open; of two open ones the first begun, the other is named under "Still open"
        e = min((x for _, _, x in times if x["encounter_id"] != NO_VISIT), key=lambda x: (x["created_at"], str(x["encounter_id"])), default=times[0][2])
        name = f"{e['last_name']}, {e['first_name']}"
        out.append({"patient_id": str(e["patient_id"]), "encounter_id": None if e["encounter_id"] == NO_VISIT else str(e["encounter_id"]), "times": list(dict.fromkeys(t.isoformat() for t, _, _ in times)), "came": e["encounter_id"] != NO_VISIT and not e["starts_at"] and e["patient_id"] not in due,
                    "name": name + (f" (born {recap._on(e['dob'], today)})" if names.count(name.casefold()) > 1 else ""), "reason": "; ".join(dict.fromkeys(x["chief_complaint"].strip() for _, _, x in times if (x["chief_complaint"] or "").strip())) or None,
                    "note_started": e["note_started"], "left": e["left_unseen"] and e["patient_id"] not in due, **of(conn, e, user, today)})
    return out


@app.get("/get-ready")
def get_ready(day: dt.date | None = None, user=Depends(auth.require_role("provider")), conn=conn_for):
    today = db.today(conn)
    day = day or today
    if not 0 <= (day - today).days <= AHEAD:
        raise HTTPException(422, f"day must be from today to {AHEAD} days ahead")
    p = {"me": user["sub"], "day": day}
    conn.execute("SET LOCAL jit = off")
    seen = conn.execute(VISITS, p).fetchall()
    visits = [v for v in seen if v["status"] in ("queued", "in-progress")]
    booked = audit.read(conn, "appointments", conn.execute(BOOKED + " ORDER BY a.starts_at, a.appointment_id", p).fetchall(), "appointment_id")
    audit.read(conn, "encounters", visits, "encounter_id")
    audit.read(conn, "patients", [*visits, *booked], "patient_id")
    now = conn.execute("SELECT now() AS t").fetchone()["t"]
    return {"day": str(day), "signed": len(seen) - len(visits), "rows": rows(conn, visits, booked, user, day, now, today)}
