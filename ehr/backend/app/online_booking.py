"""A patient books, moves or cancels their own visit on their own page (migration 084). Built on portal.py: the key in the cookie says whose page it is.

  GET  /portal/booking               what this patient may do here       GET /portal/times?what=...&start=...   free times, a few days at once
  POST /portal/book                  {"what", "at", "provider", "words", "worse": false}
  POST /portal/visits/{id}/move      {"was", "at", "provider", "worse": false}      POST /portal/visits/{id}/cancel   {"was"}
  POST /portal/book/worse            "something is new or worse with my eyes": no booking, but the doctors' call list, at once
  GET, PUT /clinic/online-booking    the switch (off; needs the portal and the opening hours)       GET /appointments/online   what patients changed today

TWO FAULTS THAT HARM: a complaint that becomes a booking weeks away, and a visit a doctor wanted soon that wanders off.
So the page asks "is something new or worse with your eyes?" before any time is shown, and a yes, or known bad words in what they type, books NOTHING: it is a call for the doctors, and the page says "call us now".
A return visit stays between the day the doctor wanted it and the day it is too late (main.LATE_AFTER); injections stay 28 days apart; whatever belongs to an operation, a laser, a treatment of the last two weeks, a
complaint or an urgent call is changed by phone only (`held`). In doubt the answer is "please call us", never a later day.

ONLY TIMES THAT ARE REALLY FREE: inside the opening hours, nothing unusual (hours.odd), nobody booked, no operation of that doctor that day, and not a time that was given back today while somebody waits for an earlier one.
The rules below (`offer`, `times`, `slot`) are plain functions over `f`, the facts: the public demo runs them too (demo_engine/bridge.py). Every booking works them out once more behind the doctor's lock.

It is an ordinary booking, made by the same functions as the front desk's. They see "booked online" on it and today's changes in their one line; nobody has to press anything. Our limits, to be confirmed by the clinic: every number below."""
import datetime as dt
import re
from typing import Annotated, Literal
from uuid import UUID

from fastapi import BackgroundTasks, Depends, HTTPException, Query
from pydantic import StringConstraints

from . import audit, auth, calls, db, hours, join_charts, portal, tablet, waiting
from .call_words import ordinary, worrying
from .main import (FRONT, INJECTED, LATE_AFTER, AppointmentIn, AppointmentStatus, MoveIn, ScheduleRecall, app, appointment_status, conn_for, create_appointment,
                   move_appointment, schedule_recall)
from .portal import PAGE, _fence, _In, _Scope, _who
from .portal_messages import EYE, _held, _to_the_doctors, weigh
from .reminders import _AFTER_SURGERY, NOBODY

AHEAD = {"return": 30, "checkup": 90, "glasses": 90}      # days from the first possible one within which a visit can be booked here
OVERDUE = 14                       # a return visit that is too late already: within so many days, or by phone
LATER = {"injection": 7}           # a visit without a follow-up can be moved so many days beyond the day it stood on
LATER_ELSE = 30
MOVES = 3                          # then a person looks at it
A_DAY = 6                          # changes of one patient within a day
NOTICE = dt.timedelta(hours=2)     # a visit that begins sooner is changed by phone
CALLED = 14                        # days: an urgent call since which nobody has seen them
TREATED = 14
HELD_BACK = dt.timedelta(hours=24) # a time that was given back is first offered to whoever waits for it
DAYS = 5                           # days with free times in one answer
CHECKUP, GLASSES = "Eye exam, booked online", "Glasses or contact lenses, booked online"
OWN = re.compile(r"^(?:Eye exam|Glasses or contact lenses), booked online(?:: “(.*)”)?$", re.S)
OFF = "Visits cannot be booked on this page. Please call us."
CALL = "Please call us to change this visit."
GONE = "That time was just taken. Please choose another one."
CHANGED = "This visit was changed meanwhile. Nothing was done. Please look at it again."
SAID = "I wanted to book a visit online. Something is new or worse with my eyes."

# the same rules as web/lib/visitTypes.ts `kindOf` for a patient who has been here (tests/visit_kinds.json holds both to them)
_DRUGS = "eylea|avastin|lucentis|vabysmo|beovu|byooviz|cimerli|pavblu|susvimo|syfovre|izervay|ozurdex|iluvien|triesence|aflibercept|bevacizumab|ranibizumab|faricimab|brolucizumab|pegcetacoplan|avacincaptad|ivt|shots?"
_TEST = r"visual fields?|fields?|[hv]vf|hvf 24-2|24-2|10-2|oct|scans?|macula|optic|nerves?|disc|fundus|photos?|photographs?|pictures?|topography|biometry|a-?scan|b-?scan|ultrasound|pachymetry|gonioscopy|angiography|fa|icg|tests?|testing|only"
_SMALL = r"and|of|the|for|with|both|right|left|eyes?|o[dsu]|repeat|visit|,|\+|&|/|-|\."
_TROUBLE = re.compile(r"\b(?:pain\w*|hurt\w*|sore|ache\w*|aching|red|redness|worse\w*|blurr?\w*|sudden\w*|loss|lost|can'?t see|cannot see|flash\w*|floaters?|curtain|shadow|discharge|pus|swollen|swelling|burn\w*|splash\w*|chemical\w*|trauma|injur\w*|hit|scratch\w*|ulcers?|infect\w*|bleed\w*|double vision|conjunctival injection)\b", re.A)
_ALL_TESTS = re.compile(rf"^(?=.*\b(?:{_TEST})\b)(?:\s*(?:{_TEST}|{_SMALL})(?![\w]))+\s*$", re.A)


def kind_of(reason: str | None) -> str:
    """What kind of visit a reason is, as the booking form guesses it."""
    r = (reason or "").lower()
    has = lambda p: re.search(p, r, re.A) is not None
    fresh = has(r"^referr(?:ed by|al)\b")
    if not fresh and not has(r"\bnew (?:patient|pt)\b") and _TROUBLE.search(r):
        return "follow-up"
    shot = has(rf"\binjections?\b|\bintravitreal\b|\banti-?vegf\b|\b(?:{_DRUGS})\b") and not has(r"\b(?:no|after|since|without)\b[^,;.]*\binjections?\b")
    if not shot and has(r"\bpost[- ]?op(?:erative)?\b|\bafter (?:the |her |his |their )?(?:\w+ )?(?:surgery|operation)\b"):
        return "post-op"
    if fresh or has(r"\bnew (?:patient|pt)\b"):
        return "new"
    if shot:
        return "injection"
    if has(r"\blaser\b|\b(?:slt|lpi|prp|yag)\b|\biridotomy\b|\btrabeculoplasty\b|\bcapsulotomy\b") and not has(r"\b(?:after|since|post|s/p|status post)\b[^,;.]*\b(?:laser|slt|lpi|prp|yag|iridotomy|trabeculoplasty|capsulotomy)\b"):
        return "laser"
    if _ALL_TESTS.match(r):
        return "testing"
    return "glasses" if has(r"\bglasses\b|\brefraction\b|\bcontact lens(?:es)? (?:fitting|fit|check|exam|prescription)\b|\bcontacts\b") else "follow-up"


# ---------- the rules, without a database. f = the facts of one patient (`facts`); every time is the clinic's own clock
#
# now, known (hours.load), doctors [{id, name}] who can sign in, regular (the doctor of the last signed visit, or None), seen (ever), treated_on, injected_on, called (an urgent call nobody has seen them for), mixed, changes (of today)
# visits [{id, at, provider, kind, reason, recall, was, moves, status}] scheduled or here now; recalls [{id, due_on, late_after, provider, reason, surgery, ordered, injected, kind, status}] due or scheduled
# busy [(provider, at, minutes)], operations [(provider, day)], freed [(provider, at)] = held back for whoever waits

def _plain(reason: str | None) -> str:
    """The reason without what this page wrote itself."""
    m = OWN.match(reason or "")
    return (m[1] or "") if m else (reason or "")


_WISH = re.compile(r"^(?:i (?:just )?(?:need|want|would like)|i'd like|need|(?:it'?s |it is )?time for) (?:an? |my |some )?", re.I)
_PAPER = re.compile(r"\b(glasses|contacts|contact lens) (?:prescription|rx)\b", re.I)

def _errand(said: str, lately=False) -> bool:
    """Surely nothing a doctor must hear of before the visit: every word is known (call_words.ordinary), also behind "I need a new ... prescription"."""
    return ordinary(said, lately) or ordinary(_PAPER.sub(r"\1", _WISH.sub("", said.strip().rstrip(".!"))), lately)


def _by_phone(reason, kind, ordered=False) -> bool:
    """A visit for a complaint, an operation or a laser. And one whose reason nobody can be sure about, unless a doctor ordered it: then the doctor's day holds it."""
    said = _plain(reason)
    return kind in ("post-op", "laser") or kind_of(said) in ("post-op", "laser") or bool(_AFTER_SURGERY.search(said)) or bool(worrying(said, booked=True)) or not ordered and not _errand(said)


def _shot(kind, reason, recall=None) -> bool:
    return kind == "injection" or bool(waiting._SHOT.search(reason or "")) or bool(recall and recall["injected"])


def _recall(f, rid):
    return next((r for r in f["recalls"] if r["id"] == rid), None) if rid else None


def nothing_here(f) -> str | None:
    """Why this patient does everything by phone; None when they need not."""
    if not f["known"]["hours"]:
        return OFF
    if f["mixed"] or f["called"] or f["changes"] >= A_DAY:
        return "Please call us to book or change a visit."
    return None


def held(f, v) -> bool:
    """This visit is changed by phone."""
    r = _recall(f, v["recall"])
    return bool(v["status"] != "scheduled" or v["at"] < f["now"] + NOTICE or v["moves"] >= MOVES or f["treated_on"] and (f["now"].date() - f["treated_on"]).days <= TREATED
                or r and r["surgery"] or _by_phone(v["reason"], v["kind"], bool(r and r["ordered"])))


def _bookable(r) -> bool:
    return r["status"] == "due" and not r["surgery"] and not _by_phone(r["reason"], r["kind"], r["ordered"])


def _who_for(f, provider) -> list:
    """This doctor; only when they are not here any more, everybody."""
    mine = [d for d in f["doctors"] if d["id"] == provider]
    return mine or sorted(f["doctors"], key=lambda d: (d["name"], str(d["id"])))


def plan(f, what: str) -> dict | None:
    """What is asked for: a follow-up or a visit (by number), or "checkup" / "glasses". {kind, doctors, first, last, shot, visit, recall}; None: not here."""
    if nothing_here(f):
        return None
    today = f["now"].date()
    tomorrow = today + dt.timedelta(days=1)
    day = dt.timedelta(days=1)
    if v := next((v for v in f["visits"] if str(v["id"]) == what), None):
        if held(f, v):
            return None
        r, on, base = _recall(f, v["recall"]), v["at"].date(), (v["was"] or v["at"]).date()
        kind = v["kind"] or kind_of(_plain(v["reason"]))
        shot = _shot(kind, v["reason"], r)
        if r and r["ordered"]:
            first, last = min(r["due_on"], base), max(r["late_after"], on)
        else:      # the doctor's day counts also when it was booked without the follow-up it is for
            first = max((x["due_on"] for x in f["recalls"] if x["ordered"] and x["status"] == "due" and x["due_on"] <= on), default=tomorrow)
            last = base + day * (LATER["injection"] if shot else LATER_ELSE)
        return {"kind": kind, "doctors": _who_for(f, v["provider"]), "first": max(tomorrow, first), "last": last, "shot": shot, "visit": v, "recall": r}
    if r := next((r for r in f["recalls"] if str(r["id"]) == what), None):
        if not _bookable(r):
            return None
        kind = r["kind"] or kind_of(_plain(r["reason"]))
        kind = "follow-up" if kind == "new" else kind
        first = max(tomorrow, r["due_on"])
        last = r["late_after"] if r["ordered"] else max(r["due_on"], today) + day * AHEAD["return"]
        if last < first:      # too late already: soon, and the doctors are told
            last = first + day * OVERDUE
        doctors = _who_for(f, r["provider"])
        # the day it is due, and all days until it is too late, are closed: up to three days before, as the front desk does
        if not any(_open(f, doctor["id"], first + day * n) for doctor in doctors for n in range((last - first).days + 1)):
            first = max(tomorrow, first - day * 3)
        return {"kind": kind, "doctors": doctors, "first": first, "last": last, "shot": _shot(kind, r["reason"], r), "visit": None, "recall": r}
    ahead = [v for v in f["visits"] if v["status"] == "scheduled"]
    if what == "checkup" and not ahead and not any(r["status"] == "due" for r in f["recalls"]) or what == "glasses" and not any(v["kind"] == "glasses" for v in ahead):
        kind = "glasses" if what == "glasses" else "follow-up" if f["seen"] else "new"
        return {"kind": kind, "doctors": _who_for(f, f["regular"]), "first": tomorrow, "last": today + day * AHEAD[what], "shot": False, "visit": None, "recall": None}
    return None


def _open(f, provider, day) -> bool:
    """Somebody is here that day, by the opening hours and closed days."""
    span = f["known"]["hours"]["days"][day.isoweekday() % 7]
    return bool(span) and not hours.odd(f["known"], dt.datetime.combine(day, dt.time.fromisoformat(span[0])), provider, 5)[1] and (provider, day) not in f["operations"]


def _free(f, p, provider, day) -> list[dt.datetime]:
    """Every time of this day at which the whole visit fits."""
    span = f["known"]["hours"]["days"][day.isoweekday() % 7]
    others = [v for v in f["visits"] if v is not p["visit"]]
    near = [v["at"].date() for v in others if _shot(v["kind"], v["reason"], _recall(f, v["recall"]))] + [f["injected_on"]] * bool(f["injected_on"]) if p["shot"] else []
    if not p["first"] <= day <= p["last"] or not _open(f, provider, day) or any(v["at"].date() == day for v in others) or any(abs((day - d).days) < waiting.INJECTIONS_APART for d in near):
        return []
    takes = dt.timedelta(minutes=hours.length(f["known"], provider, p["kind"]) or hours.minutes(f["known"], provider))
    mine = p["visit"]["at"] if p["visit"] else None
    busy = [(a, a + dt.timedelta(minutes=n or hours.minutes(f["known"], provider))) for who, a, n in f["busy"] if who == provider and a.date() == day and not (a == mine and p["visit"]["provider"] == provider)]
    busy += [(a, a + dt.timedelta(minutes=5)) for who, a in f["freed"] if who == provider and a.date() == day]
    at, end, lunch, out = dt.datetime.combine(day, dt.time.fromisoformat(span[0])), dt.datetime.combine(day, dt.time.fromisoformat(span[1])), f["known"]["hours"].get("lunch"), []
    while at + takes <= end:
        if lunch and at < (back := dt.datetime.combine(day, dt.time.fromisoformat(lunch[1]))) and at + takes > dt.datetime.combine(day, dt.time.fromisoformat(lunch[0])):
            at = back
            continue
        if at != mine and not any(a < at + takes and at < b for a, b in busy) and not hours.odd(f["known"], at, provider, int(takes.total_seconds() // 60))[1]:
            out.append(at)
        at += takes
    return out


def _on_day(f, p, day) -> list[dict]:
    """The free times of a day, each with the first doctor who has it."""
    at = {}
    for doctor in p["doctors"]:
        for t in _free(f, p, doctor["id"], day):
            at.setdefault(t, doctor)
    return [{"at": f"{t:%Y-%m-%dT%H:%M}", "time": f"{t:%-I:%M %p}", "provider": at[t]["id"], "doctor": at[t]["name"]} for t in sorted(at)]


def times(f, what: str, start: dt.date | None = None) -> dict:
    """The next days with free times. later: where to go on; None when there is nothing behind them. No days at all: by phone."""
    p, out = plan(f, what), []
    if p:
        day = max(p["first"], start or p["first"])
        while day <= p["last"]:
            if free := _on_day(f, p, day):
                if len(out) == DAYS:
                    return {"days": out, "later": day}
                out.append({"day": day, "times": free})
            day += dt.timedelta(days=1)
    return {"days": out, "later": None}


def slot(f, what: str, at: dt.datetime, provider) -> dict | None:
    """The plan, when this very time is free for it now."""
    p = plan(f, what)
    return p if p and any(d["id"] == provider for d in p["doctors"]) and at in _free(f, p, provider, at.date()) else None


def offer(f) -> dict:
    """What the page shows: which visits can be changed here (`may`: number and time as it stands), what can be booked (`choices`), and whether a follow-up waits that is booked by phone (`phone`)."""
    may = {str(v["id"]): f"{v['at']:%Y-%m-%dT%H:%M}" for v in f["visits"] if plan(f, str(v["id"]))}
    choices = [{"what": str(r["id"]), "kind": "return", "due": r["due_on"], "doctor": p["doctors"][0]["name"] if len(p["doctors"]) == 1 else None} for r in sorted(f["recalls"], key=lambda r: (r["due_on"], str(r["id"]))) if (p := plan(f, str(r["id"])))]
    choices += [{"what": w, "kind": w, "due": None, "doctor": p["doctors"][0]["name"] if len(p["doctors"]) == 1 else None} for w in ("checkup", "glasses") if (p := plan(f, w))]
    return {"on": True, "may": may, "choices": choices, "phone": nothing_here(f) is not None or any(r["status"] == "due" and not _bookable(r) for r in f["recalls"])}


# ---------- the patient

def _on(conn) -> bool:
    return conn.execute("SELECT online_booking AND portal AS on FROM clinics WHERE clinic_id = current_clinic()").fetchone()["on"]


_NEWEST_SEEN = "coalesce((SELECT max(signed_at) FROM encounters e WHERE e.patient_id = c.patient_id AND e.status IN ('signed', 'billed') AND e.created_at > c.taken_at - interval '12 hours'), '-infinity')"


def facts(conn, pid) -> dict:
    """Whose visits and follow-ups these are is decided in the fence; what they hold that the patient does not see is then read by those numbers."""
    with _fence(conn, pid):
        mine = [a["appointment_id"] for a in conn.execute("SELECT appointment_id FROM appointments WHERE status IN ('scheduled', 'checked-in')").fetchall()]
        due = [r["recall_id"] for r in conn.execute("SELECT recall_id FROM recalls WHERE status IN ('due', 'scheduled')").fetchall()]
    one = lambda sql, *a: conn.execute(sql, a).fetchone()
    now = one("SELECT now()::timestamp AS t")["t"]
    active = "(SELECT user_id FROM users WHERE user_id = {} AND role = 'provider' AND disabled_at IS NULL)"
    visits = conn.execute("SELECT appointment_id AS id, starts_at::timestamp AS at, provider_id AS provider, visit_type AS kind, reason, recall_id AS recall, patient_was::timestamp AS was, patient_moves AS moves, status FROM appointments "
                          "WHERE patient_id = %s AND appointment_id = ANY(%s) AND starts_at::date >= current_date ORDER BY starts_at, appointment_id", (pid, mine)).fetchall()
    recalls = conn.execute(f"SELECT r.recall_id AS id, r.due_on, CASE WHEN r.encounter_id IS NOT NULL OR r.surgery_id IS NOT NULL THEN {LATE_AFTER} END AS late_after, r.reason, r.status, r.surgery_id IS NOT NULL AS surgery, r.encounter_id IS NOT NULL AS ordered, {INJECTED} AS injected, "
                           f"coalesce({active.format('last.provider_id')}, {active.format('e.provider_id')}) AS provider, last.visit_type AS kind FROM recalls r LEFT JOIN encounters e ON e.encounter_id = r.encounter_id "
                           "LEFT JOIN LATERAL (SELECT provider_id, visit_type FROM appointments a WHERE a.recall_id = r.recall_id ORDER BY a.starts_at DESC LIMIT 1) last ON true "
                           "WHERE r.patient_id = %s AND r.recall_id = ANY(%s) ORDER BY r.due_on, r.recall_id", (pid, due)).fetchall()
    seen = one("SELECT provider_id FROM encounters WHERE patient_id = %s AND status IN ('signed', 'billed') ORDER BY date_of_service DESC, signed_at DESC LIMIT 1", pid)
    last = one("SELECT max(done_on) AS any, max(done_on) FILTER (WHERE code = '67028' OR concat_ws(' ', name, drug) ~* %s) AS shot FROM treatments WHERE patient_id = %s AND removed_at IS NULL", waiting.SHOT, pid)
    rows = lambda sql, *a: [tuple(r.values()) for r in conn.execute(sql, a).fetchall()]
    return {
        "now": now, "known": hours.load(conn), "doctors": conn.execute("SELECT user_id AS id, full_name AS name FROM users WHERE role = 'provider' AND disabled_at IS NULL ORDER BY full_name, user_id").fetchall(),
        "regular": seen and seen["provider_id"], "seen": bool(seen), "treated_on": last["any"], "injected_on": last["shot"],
        "called": bool(one(f"SELECT 1 FROM patient_calls c WHERE c.patient_id = %s AND c.urgent AND c.taken_at > now() - make_interval(days => %s) AND c.taken_at > {_NEWEST_SEEN} LIMIT 1", pid, CALLED)),
        "mixed": bool(join_charts.mixed_up(conn, pid, "frontdesk")),
        "changes": one("SELECT coalesce(sum(greatest(1, patient_moves)), 0) AS n FROM appointments WHERE patient_id = %s AND by_patient_at > now() - interval '1 day'", pid)["n"],
        "visits": visits, "recalls": recalls,
        "busy": rows("SELECT provider_id, starts_at::timestamp AS at, minutes FROM appointments WHERE status IN ('scheduled', 'checked-in') AND starts_at::date > current_date"),
        "operations": set(rows("SELECT surgeon, planned_on FROM surgeries WHERE status = 'planned' AND planned_on > current_date")),
        "freed": rows("SELECT f.provider_id, f.starts_at::timestamp AS at FROM freed_times f WHERE f.starts_at::date > current_date AND f.freed_at > now() - %s AND EXISTS (SELECT 1 FROM appointments a WHERE a.provider_id = f.provider_id AND a.status = 'scheduled' "
                      "AND a.sooner_since IS NOT NULL AND a.starts_at::date > f.starts_at::date AND NOT f.freed_id = ANY(a.sooner_no) AND a.patient_id <> %s)", HELD_BACK, pid),
    }


At = dt.datetime                   # the clinic's own clock, without a zone
Words = Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)]
What = Annotated[str, StringConstraints(pattern=r"^(checkup|glasses|[0-9a-f-]{36})$")]


class BookIn(_In):
    what: What
    at: At
    provider: UUID
    words: Words = ""
    worse: Literal[False]              # the page has asked


class OnlineMoveIn(_In):
    was: At
    at: At
    provider: UUID
    worse: Literal[False]


class OnlineCancelIn(_In):
    was: At


class WorseIn(_In):
    message_id: UUID


def _zoned(conn, at: dt.datetime) -> dt.datetime:
    if at.tzinfo:
        raise HTTPException(422, "the time of the clinic's own clock, without a zone")
    return conn.execute("SELECT %s::timestamp AT TIME ZONE current_setting('TimeZone') AS t", (at,)).fetchone()["t"]


def _ready(conn, pid) -> None:
    if not _on(conn):
        raise HTTPException(409, OFF)
    _held(conn, pid)


def _notice(conn, pid, background, text) -> None:
    """To the number the page is opened with. It names no reason. Whoever did not do this hears of it."""
    a, clinic = portal._account(conn, pid), conn.execute("SELECT name FROM clinics WHERE clinic_id = current_clinic()").fetchone()["name"]
    if a and a["alive"]:
        background.add_task(portal.send, a["contact"], f"{clinic}: {text} Was this not you? Please call us.")


def _day(conn, at) -> str:
    return f"{hours.local(conn, at):%a, %b %-d, %-I:%M %p}"


def _mark(conn, appointment_id, how, was=None, moves=0) -> None:
    conn.execute("UPDATE appointments SET by_patient = %s, by_patient_at = now(), patient_was = %s, patient_moves = %s WHERE appointment_id = %s", (how, was, moves, appointment_id))


@app.get("/portal/booking", dependencies=[Depends(portal._quiet)])
def booking(scope: _Scope = Depends(_who)):
    with auth.db_required("portal"), scope as (conn, pid):
        return offer(facts(conn, pid)) if _on(conn) else {"on": False, "may": {}, "choices": [], "phone": False}


@app.get("/portal/times", dependencies=[Depends(portal._quiet)])
def free_times(what: What = Query(), start: dt.date | None = Query(None, ge=dt.date(2000, 1, 1), le=dt.date(2100, 1, 1)), scope: _Scope = Depends(_who)):
    with auth.db_required("portal"), scope as (conn, pid):
        if not _on(conn):
            raise HTTPException(409, OFF)
        return times(facts(conn, pid), what, start)


def _tell(conn, pid, message_id, words, why, lately) -> None:
    """Their words on the doctors' call list and in the messages, where they see that the doctors have them. Sent again after a lost answer it is the same one."""
    if conn.execute("SELECT 1 FROM portal_messages WHERE message_id = %s", (message_id,)).fetchone():
        return
    call = _to_the_doctors(conn, pid, words, why, lately)
    conn.execute("INSERT INTO portal_messages (message_id, patient_id, about, words, call_id) VALUES (%s, %s, '', %s, %s)", (message_id, pid, words, call))
    conn.execute("UPDATE portal_messages SET eye = true, settled = 'doctors', settled_at = now() WHERE message_id = %s", (message_id,))


@app.post("/portal/book/worse", dependencies=PAGE)
def worse(body: WorseIn, scope: _Scope = Depends(_who)):
    """Something is new or worse: nothing is booked, the doctors have it at once. It does not matter whether online booking is on, or whether the page may book for them."""
    with auth.db_required("portal"), scope as (conn, pid):
        _held(conn, pid)
        # going back and answering "yes" once more is the same yes
        if not conn.execute("SELECT 1 FROM portal_messages WHERE patient_id = %s AND words = %s AND sent_by IS NULL AND sent_at > now() - interval '1 hour'", (pid, SAID)).fetchone():
            _tell(conn, pid, body.message_id, SAID, [EYE], calls._treated(conn, pid))
        return {"call": "now"}


@app.post("/portal/book", dependencies=PAGE)
def book(body: BookIn, background: BackgroundTasks, scope: _Scope = Depends(_who)):
    with auth.db_required("portal"), scope as (conn, pid):
        _ready(conn, pid)
        at = _zoned(conn, body.at)
        if conn.execute("SELECT 1 FROM appointments WHERE patient_id = %s AND starts_at = %s AND provider_id = %s AND status = 'scheduled' AND by_patient = 'booked' AND by_patient_at > now() - interval '1 hour'", (pid, at, body.provider)).fetchone():
            return {"booked": True, "call": ""}      # the answer was lost
        said, lately = " ".join(body.words.split()) if body.what in ("checkup", "glasses") else "", calls._treated(conn, pid)
        u = weigh(said, "", lately) if said else {"why": [], "call": "", "ask": False}
        if u["why"]:      # not a booking some day: the doctors, now
            _tell(conn, pid, conn.execute("SELECT md5(%s)::uuid AS id", (f"online booking {pid} {db.today(conn)} {said}",)).fetchone()["id"], said, u["why"], lately)
            return {"booked": False, "call": u["call"]}
        hours.one_by_one(conn, body.provider)
        f = facts(conn, pid)
        if not (p := slot(f, body.what, body.at, body.provider)):
            raise HTTPException(409, GONE if plan(f, body.what) else "This cannot be booked here any more. Please call us.")
        if p["recall"]:
            a = schedule_recall(p["recall"]["id"], ScheduleRecall(starts_at=at, provider_id=body.provider, visit_type=p["kind"]), NOBODY, conn)
        else:
            reason = (GLASSES if body.what == "glasses" else CHECKUP) + (f": “{said}”" if said else "")
            a = create_appointment(AppointmentIn(patient_id=pid, starts_at=at, provider_id=body.provider, reason=reason, visit_type=p["kind"]), False, NOBODY, conn)
        _mark(conn, a["appointment_id"], "booked")
        if u["ask"] and not _errand(said, bool(lately)):      # no known bad word, but no errand either: somebody reads it before the day
            conn.execute("INSERT INTO portal_messages (message_id, patient_id, about, words) VALUES (gen_random_uuid(), %s, '', %s)", (pid, f"Written with the visit I booked online for {_day(conn, at)}: {said}"))
        _notice(conn, pid, background, f"your visit is booked for {_day(conn, at)}.")
        return {"booked": True, "call": ""}


def _visit(conn, pid, appointment_id) -> dict:
    with _fence(conn, pid):
        mine = conn.execute("SELECT 1 FROM appointments WHERE appointment_id = %s", (appointment_id,)).fetchone()
    a = mine and conn.execute("SELECT appointment_id, starts_at, starts_at::timestamp AS at, status, provider_id, by_patient, by_patient_at > now() - interval '1 hour' AS just, patient_was, patient_moves FROM appointments WHERE appointment_id = %s AND patient_id = %s FOR UPDATE", (appointment_id, pid)).fetchone()
    if not a:
        raise HTTPException(404, "This visit is not here any more. Please call us.")
    return a


@app.post("/portal/visits/{appointment_id}/move", dependencies=PAGE)
def move(appointment_id: UUID, body: OnlineMoveIn, background: BackgroundTasks, scope: _Scope = Depends(_who)):
    with auth.db_required("portal"), scope as (conn, pid):
        _ready(conn, pid)
        at, a = _zoned(conn, body.at), _visit(conn, pid, appointment_id)
        if a["status"] == "scheduled" and (a["starts_at"], a["provider_id"]) == (at, body.provider) and a["by_patient"] == "moved" and a["just"]:
            return {"ok": True}
        if a["status"] != "scheduled" or a["at"] != body.was:
            raise HTTPException(409, CHANGED)
        hours.one_by_one(conn, body.provider)
        f = facts(conn, pid)
        if not (p := slot(f, str(appointment_id), body.at, body.provider)):
            raise HTTPException(409, GONE if plan(f, str(appointment_id)) else CALL)
        move_appointment(appointment_id, MoveIn(starts_at=at, provider_id=body.provider, visit_type=p["kind"]), NOBODY, conn)
        _mark(conn, appointment_id, "moved", a["patient_was"] or a["starts_at"], a["patient_moves"] + 1)
        _notice(conn, pid, background, f"your visit was moved to {_day(conn, at)}.")
        return {"ok": True}


@app.post("/portal/visits/{appointment_id}/cancel", dependencies=PAGE)
def cancel(appointment_id: UUID, body: OnlineCancelIn, background: BackgroundTasks, scope: _Scope = Depends(_who)):
    """Like a clear NO to a reminder: the follow-up goes back on the front desk's list to be booked."""
    with auth.db_required("portal"), scope as (conn, pid):
        _ready(conn, pid)
        a = _visit(conn, pid, appointment_id)
        if a["status"] == "cancelled" and a["by_patient"] == "cancelled" and a["at"] == body.was:
            return {"ok": True}
        if a["status"] != "scheduled" or a["at"] != body.was:
            raise HTTPException(409, CHANGED)
        if not plan(facts(conn, pid), str(appointment_id)):
            raise HTTPException(409, CALL)
        appointment_status(appointment_id, AppointmentStatus(status="cancelled"), NOBODY, conn)
        _mark(conn, appointment_id, "cancelled", a["patient_was"], a["patient_moves"])
        _notice(conn, pid, background, f"your visit on {_day(conn, a['starts_at'])} is cancelled.")
        return {"ok": True}


# ---------- the clinic

def _state(conn) -> dict:
    c = conn.execute("SELECT online_booking AS on, portal, hours IS NOT NULL AS hours FROM clinics WHERE clinic_id = current_clinic()").fetchone()
    return {"on": c["on"] and c["portal"], "missing": "Switch on the patient portal first." if not c["portal"] else "Enter the opening hours first: only free times inside them are offered." if not c["hours"] else None}


@app.get("/clinic/online-booking", dependencies=[Depends(auth.require_role(*FRONT, "admin"))])
def online_switch(conn=conn_for):
    return _state(conn)


@app.put("/clinic/online-booking", dependencies=[Depends(auth.require_role("admin"))])
def set_online_switch(body: tablet.SwitchIn, conn=conn_for):
    if body.on and (why := _state(conn)["missing"]):
        raise HTTPException(409, why)
    c = conn.execute("UPDATE clinics SET online_booking = %s WHERE clinic_id = current_clinic() RETURNING clinic_id", (body.on,)).fetchone()
    audit.event(conn, "ADMIN", "clinics", c["clinic_id"], {"online_booking": body.on})
    return _state(conn)


@app.get("/appointments/online", dependencies=[Depends(auth.require_role(*FRONT))])
def changed_online(conn=conn_for):
    """What patients did themselves today: booked, moved, cancelled. To read, nothing to press."""
    rows = conn.execute("SELECT a.appointment_id, a.patient_id, a.by_patient, a.by_patient_at, a.starts_at, a.patient_was, a.status, p.first_name, p.last_name, u.full_name AS provider FROM appointments a JOIN patients p USING (patient_id, clinic_id) "
                        "JOIN users u ON u.user_id = a.provider_id WHERE a.by_patient IS NOT NULL AND a.by_patient_at >= current_date ORDER BY a.by_patient_at DESC LIMIT 200").fetchall()
    audit.read(conn, "patients", rows, "patient_id")
    return audit.read(conn, "appointments", rows, "appointment_id")
