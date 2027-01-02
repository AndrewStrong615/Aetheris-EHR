"""A patient books, moves and cancels their own visit on the portal (app/online_booking.py, migration 086). What would harm: a complaint that becomes a booking weeks away, a return visit that wanders off, a time that is
not free, somebody else's visit. Real PostgreSQL, made-up patients. SEED=, ONLINE_N= for more random clinics."""
import datetime as dt
import json
import os
import pathlib
import random
import shutil
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import hours, online_booking as ob
from tests.test_join_charts import joined, separate
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_portal import OURS, h, invite, on, outbox, patient_in, register, sent, enter, signed  # noqa: F401
from tests.test_portal_messages import waiting_calls
from tests.test_imaging import owner, store  # noqa: F401
from tests.test_statements import force

WEEK = {"days": [None, *[["09:00", "17:00"]] * 5, None], "lunch": ["12:00", "13:00"], "minutes": {}, "types": {}}
DAY = dt.timedelta(days=1)


@pytest.fixture(autouse=True)
def open_clinic(env, h, on):
    """Open Monday to Friday 9 to 5, holidays entered as open days of their own kind: nothing but what the test books."""
    force(env, "UPDATE clinics SET hours = %s, online_booking = true", json.dumps(WEEK))
    force(env, "DELETE FROM closures")
    force(env, "UPDATE appointments SET status = 'cancelled' WHERE status = 'scheduled'")
    force(env, "DELETE FROM freed_times")


def today(env):
    return owner(env, "SELECT (now() AT TIME ZONE 'UTC')::date")[0][0]


def doctor(env):
    return str(owner(env, "SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0][0])


def may(c):
    r = c.get("/portal/booking")
    assert r.status_code == 200, r.text
    return r.json()


def times(c, what, start=None):
    r = c.get("/portal/times", params={"what": what, **({"start": str(start)} if start else {})})
    assert r.status_code == 200, r.text
    return r.json()


def every(c, what):
    """Every time that is offered, page after page."""
    out, t = [], times(c, what)
    while True:
        out += [x for d in t["days"] for x in d["times"]]
        if not t["later"]:
            return out
        t = times(c, what, t["later"])


def book(c, what, t, words="", want=200):
    r = c.post("/portal/book", headers=OURS, json={"what": what, "at": t["at"], "provider": t["provider"], "words": words, "worse": False})
    assert r.status_code == want, r.text
    return r.json()


def move(c, vid, was, t, want=200):
    r = c.post(f"/portal/visits/{vid}/move", headers=OURS, json={"was": was, "at": t["at"], "provider": t["provider"], "worse": False})
    assert r.status_code == want, r.text
    return r.json()


def cancel(c, vid, was, want=200):
    r = c.post(f"/portal/visits/{vid}/cancel", headers=OURS, json={"was": was})
    assert r.status_code == want, r.text
    return r.json()


def rows(env, p, what="status, starts_at, reason, visit_type, minutes, by_patient, recall_id, appointment_id, patient_was, patient_moves"):
    got = owner(env, f"SELECT {what} FROM appointments WHERE patient_id = %s ORDER BY created_at", (p["id"],))
    return [dict(zip(what.split(", "), r)) for r in got]


def workday(d):
    while d.weekday() > 4 or any(d == x for y in (d.year, d.year + 1) for x, _ in hours.holidays(y)):
        d += DAY
    return d


def desk_books(env, h, p, day, t="10:00", reason="glaucoma follow-up", **kw):
    r = env["client"].post("/appointments?confirm_second=true", headers=h["frontdesk"], json={"patient_id": p["id"], "provider_id": doctor(env), "starts_at": f"{day}T{t}:00Z", "reason": reason, **kw})
    assert r.status_code == 201, r.text
    return r.json()["appointment_id"], f"{day}T{t}"


def due(env, p, on, ordered=True, reason="glaucoma follow-up", days_ago=60):
    """A return visit the doctor wanted on this day."""
    eid = None
    if ordered:
        eid = owner(env, "SELECT encounter_id FROM encounters WHERE patient_id = %s AND status = 'signed' ORDER BY created_at DESC LIMIT 1", (p["id"],))[0][0]
        force(env, "UPDATE encounters SET date_of_service = current_date - %s, signed_at = now() - make_interval(days => %s) WHERE encounter_id = %s", days_ago, days_ago, eid)
    return str(owner(env, "INSERT INTO recalls (clinic_id, patient_id, encounter_id, due_on, reason, status) SELECT clinic_id, patient_id, %s, %s, %s, 'due' FROM patients WHERE patient_id = %s RETURNING recall_id", (eid, on, reason, p["id"]))[0][0])


def seen_patient(env, h, outbox):
    """Signed in, seen here before, and nothing left to book."""
    p = register(env, h)
    signed(env, h, p, print_it=False)
    force(env, "DELETE FROM recalls WHERE patient_id = %s", p["id"])
    assert invite(env, h, p).status_code == 201
    return p, enter(outbox, p)


# ---------- what is offered ----------

def test_the_switch(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    a = env["client"]
    assert may(c)["on"] and [x["what"] for x in may(c)["choices"]] == ["checkup", "glasses"]
    t = every(c, "checkup")[0]
    assert a.put("/clinic/online-booking", headers=h["frontdesk"], json={"on": False}).status_code == 403
    assert a.put("/clinic/online-booking", headers=h["admin"], json={"on": False}).json() == {"on": False, "missing": None}
    assert may(c) == {"on": False, "may": {}, "keep": [], "choices": [], "wanted": False, "phone": False}
    assert c.get("/portal/times", params={"what": "checkup"}).status_code == 409
    book(c, "checkup", t, want=409)
    force(env, "UPDATE clinics SET hours = NULL")
    r = a.put("/clinic/online-booking", headers=h["admin"], json={"on": True})
    assert r.status_code == 409 and "opening hours" in r.json()["detail"]
    force(env, "UPDATE clinics SET online_booking = true")
    assert may(c)["choices"] == [] and may(c)["phone"], "the hours were taken away again: nobody knows when the clinic is open"
    assert rows(env, p) == []


def test_a_checkup_is_booked_like_any_other_visit(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    t = times(c, "checkup")
    assert len(t["days"]) == ob.DAYS and t["later"]
    first = t["days"][0]
    assert dt.date.fromisoformat(first["day"]) > today(env) and first["times"][0]["time"] == "9:00 AM"
    before = len(sent(outbox))
    for _ in range(2):      # the answer was lost, and it is pressed again
        assert book(c, "checkup", first["times"][0]) == {"booked": True, "call": ""}
    [a] = rows(env, p)
    assert (a["status"], a["reason"], a["visit_type"], a["minutes"], a["by_patient"]) == ("scheduled", ob.CHECKUP, "new", 40, "booked")
    note = [x["text"] for x in sent(outbox)[before:]]
    assert len(note) == 1 and "9:00 AM" in note[0] and "not you" in note[0] and p["last_name"] not in note[0] and "exam" not in note[0].lower()
    assert [v["id"] for v in c.get("/portal/me").json()["visits"]] == [str(a["appointment_id"])]
    b = may(c)
    assert b["may"] == {str(a["appointment_id"]): first["times"][0]["at"]} and [x["what"] for x in b["choices"]] == ["glasses"]
    assert first["day"] not in {x["at"][:10] for x in every(c, "glasses")}, "they are here that day anyway"
    desk = env["client"].get("/appointments/online", headers=h["frontdesk"]).json()
    assert [(x["patient_id"], x["by_patient"]) for x in desk if x["patient_id"] == p["id"]] == [(p["id"], "booked")]
    assert waiting_calls(env, h, p) == []


def test_a_return_visit_stays_where_the_doctor_wanted_it(env, h, outbox):
    p, c = seen_patient(env, h, outbox)
    on = workday(today(env) + 20 * DAY)
    rid = due(env, p, on)
    late = on + dt.timedelta(days=min(30, ((on - today(env)).days + 60) // 4))
    [choice] = [x for x in may(c)["choices"] if x["kind"] == "return"]
    assert choice["what"] == rid and choice["due"] == str(on) and "checkup" not in [x["what"] for x in may(c)["choices"]]
    at = every(c, rid)
    assert at and min(x["at"][:10] for x in at) == str(on) and max(x["at"][:10] for x in at) <= str(late)
    for day in (on - DAY, late + DAY, today(env)):
        book(c, rid, {**at[0], "at": f"{day}T10:00"}, want=409)
    book(c, rid, at[0])
    [a] = rows(env, p)
    assert str(a["recall_id"]) == rid and a["reason"] == "glaucoma follow-up" and a["by_patient"] == "booked"
    assert owner(env, "SELECT status FROM recalls WHERE recall_id = %s", (rid,))[0][0] == "scheduled"
    # moved step by step it still ends where the doctor's limit is
    vid, was = str(a["appointment_id"]), at[0]["at"]
    for _ in range(ob.MOVES):
        t = every(c, vid)
        assert t and max(x["at"][:10] for x in t) <= str(late) and min(x["at"][:10] for x in t) >= str(on)
        move(c, vid, was, t[-1])
        was = t[-1]["at"]
    assert vid not in may(c)["may"], "moved often enough: a person looks at it"
    move(c, vid, was, t[0], want=409)
    cancel(c, vid, was, want=409)


def test_a_late_return_visit_is_soon_and_the_doctors_hear_of_it(env, h, outbox):
    p, c = seen_patient(env, h, outbox)
    rid = due(env, p, today(env) - 40 * DAY)
    at = every(c, rid)
    assert at and max(x["at"][:10] for x in at) <= str(today(env) + (1 + ob.OVERDUE) * DAY)
    book(c, rid, at[0])
    assert owner(env, "SELECT count(*) FROM tasks WHERE patient_id = %s AND role = 'provider' AND title LIKE 'Return visit booked late%%'", (p["id"],))[0][0] == 1


@pytest.mark.parametrize("reason", ["laser iridotomy OD", "1 week post-op", "check after cataract surgery", "sudden floaters right eye", "eye pain"])
def test_what_is_booked_by_phone(env, h, outbox, reason):
    p, c = seen_patient(env, h, outbox)
    rid = due(env, p, today(env) + 5 * DAY, reason=reason)
    b = may(c)
    assert b["phone"] and b["wanted"] and b["choices"] == [] and reason not in json.dumps(b), "a doctor waits for them: nothing else is offered in its place, and not even what it is for"
    assert times(c, rid) == {"days": [], "later": None}
    vid, was = desk_books(env, h, p, workday(today(env) + 9 * DAY), reason=reason)
    force(env, "UPDATE patient_calls SET urgent = false WHERE patient_id = %s", p["id"])
    assert may(c)["may"] == {}
    t = {"at": f"{workday(today(env) + 12 * DAY)}T11:00", "provider": doctor(env)}
    move(c, vid, was, t, want=409)
    cancel(c, vid, was, want=409)
    assert rows(env, p)[-1]["status"] == "scheduled"


def test_injections_stay_four_weeks_apart(env, h, outbox):
    p, c = seen_patient(env, h, outbox)
    rid = due(env, p, today(env) + 3 * DAY, reason="Eylea injection OD", days_ago=90)
    force(env, "INSERT INTO treatments (clinic_id, patient_id, name, drug, eye, done_on, source, recorded_by) SELECT clinic_id, patient_id, 'Intravitreal injection', 'Eylea', 'OD', current_date - 16, 'technician', (SELECT user_id FROM users WHERE email = 'provider@demo.example') FROM patients WHERE patient_id = %s", p["id"])
    at = every(c, rid)
    assert at and min(x["at"][:10] for x in at) >= str(today(env) + 12 * DAY)
    vid, _ = desk_books(env, h, p, workday(today(env) + 30 * DAY), reason="Avastin OS")
    assert every(c, rid) == []
    assert vid in may(c)["may"]
    force(env, "UPDATE treatments SET done_on = current_date - 3 WHERE patient_id = %s", p["id"])
    assert may(c)["may"] == {}, "treated lately: a person looks at it"


# ---------- a complaint is no booking ----------

def test_yes_something_is_worse(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    mid = str(uuid.uuid4())
    for m in (mid, mid, str(uuid.uuid4())):
        r = c.post("/portal/book/worse", headers=OURS, json={"message_id": m})
        assert r.status_code == 200 and r.json() == {"call": "now"}
    [w] = waiting_calls(env, h, p)
    assert w["urgent"] and w["said"] == ob.SAID
    assert rows(env, p) == [] and may(c)["choices"] == [] and may(c)["phone"], "until somebody has seen them"
    assert [m["words"] for m in c.get("/portal/messages").json()["messages"]] == [ob.SAID]
    assert times(c, "checkup")["days"] == []


def test_the_question_cannot_be_left_out(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    t = every(c, "checkup")[0]
    for worse in ({}, {"worse": True}, {"worse": None}):
        assert c.post("/portal/book", headers=OURS, json={"what": "checkup", "at": t["at"], "provider": t["provider"], "words": "", **worse}).status_code == 422
    assert rows(env, p) == []


@pytest.mark.parametrize("words", ["I see flashes and a curtain in my left eye", "my right eye hurts", "sudden blurry vision", "got bleach in my eye"])
def test_known_bad_words_book_nothing(env, h, outbox, words):
    p, c = patient_in(env, h, outbox)
    t = every(c, "checkup")[0]
    for _ in range(2):
        r = book(c, "checkup", t, words)
        assert r["booked"] is False and r["call"] in ("now", "today")
    assert rows(env, p) == [] and [w["said"] for w in waiting_calls(env, h, p)] == [words]


def test_words_nobody_knows_are_read_before_the_day(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    t = every(c, "checkup")[0]
    assert book(c, "checkup", t, "my lid keeps twitching funny")["booked"]
    [a] = rows(env, p)
    assert a["reason"] == f"{ob.CHECKUP}: “my lid keeps twitching funny”"
    [m] = [x for x in env["client"].get("/messages", headers=h["frontdesk"]).json() if x["patient_id"] == p["id"]]
    assert m["unsure"] and "twitching" in m["waits"][0]["words"]
    assert str(a["appointment_id"]) not in may(c)["may"]


def test_ordinary_wishes_and_others():
    for w in ("new glasses", "I need a new glasses prescription", "need new glasses", "Time for my yearly exam.", "I would like new contacts"):
        assert ob._errand(w), w
    for w in ("I need a doctor", "need help", "I need my eye looked at", "I want it out", "time for my eye to stop hurting", "my glasses are fine but it is blurry", "I need a new glasses prescription, I see double"):
        assert not ob._errand(w), w


def test_an_errand_waits_for_nobody(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    t = every(c, "glasses")[0]
    assert book(c, "glasses", t, "new glasses")["booked"]
    assert not [x for x in env["client"].get("/messages", headers=h["frontdesk"]).json() if x["patient_id"] == p["id"]]
    [a] = rows(env, p)
    assert a["visit_type"] == "glasses" and str(a["appointment_id"]) in may(c)["may"]


def test_after_an_urgent_call_everything_goes_by_phone(env, h, outbox):
    p, c = seen_patient(env, h, outbox)
    vid, was = desk_books(env, h, p, workday(today(env) + 3 * DAY))
    assert vid in may(c)["may"]
    assert env["client"].post(f"/patients/{p['id']}/calls", headers=h["frontdesk"], json={"call_id": str(uuid.uuid4()), "said": "flashes in the left eye since today"}).status_code == 201
    assert may(c)["may"] == {} and may(c)["choices"] == []
    cancel(c, vid, was, want=409)
    signed(env, h, p, print_it=False)
    assert vid in may(c)["may"], "seen since"


# ---------- moving and cancelling ----------

def test_moving_and_cancelling(env, h, outbox):
    p, c = seen_patient(env, h, outbox)
    day = workday(today(env) + 8 * DAY)
    vid, was = desk_books(env, h, p, day, reason="annual eye exam")
    at = every(c, vid)
    assert max(x["at"][:10] for x in at) <= str(day + ob.LATER_ELSE * DAY) and was not in [x["at"] for x in at]
    before = len(sent(outbox))
    for _ in range(2):
        move(c, vid, was, at[-1])
    move(c, vid, was, at[0], want=409)
    [a] = rows(env, p)
    assert a["by_patient"] == "moved" and a["patient_moves"] == 1 and f"{a['patient_was']:%Y-%m-%dT%H:%M}" == was
    assert max(x["at"][:10] for x in every(c, vid)) <= str(day + ob.LATER_ELSE * DAY), "counted from where it stood, not from where the patient put it"
    for _ in range(2):
        cancel(c, vid, at[-1]["at"])
    [a] = rows(env, p)
    assert (a["status"], a["by_patient"]) == ("cancelled", "cancelled")
    assert len(sent(outbox)) == before + 2
    todo = env["client"].get(f"/recalls?patient_id={p['id']}", headers=h["frontdesk"]).json()
    assert [r["reason"] for r in todo] == ["annual eye exam"], "on the front desk's list to be booked again"
    assert [x["kind"] for x in may(c)["choices"]] == ["return", "glasses"]


def test_the_front_desk_looked_at_it(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    at = every(c, "glasses")
    book(c, "glasses", at[0])
    [a] = rows(env, p)
    r = env["client"].post(f"/appointments/{a['appointment_id']}/move", headers=h["frontdesk"], json={"starts_at": at[30]["at"] + ":00Z"})
    assert r.status_code == 200 and r.json()["by_patient"] is None and r.json()["patient_moves"] == 0
    move(c, str(a["appointment_id"]), at[0]["at"], at[3], want=409)


def test_too_soon_and_today(env, h, outbox):
    p, c = seen_patient(env, h, outbox)
    vid, was = desk_books(env, h, p, workday(today(env) + 2 * DAY))
    force(env, "UPDATE appointments SET starts_at = now() + interval '1 hour' WHERE appointment_id = %s", vid)
    was = f"{owner(env, 'SELECT starts_at::timestamp FROM appointments WHERE appointment_id = %s', (vid,))[0][0].isoformat()}"
    assert may(c)["may"] == {}
    cancel(c, vid, was, want=409)
    assert all(x["at"][:10] > str(today(env)) for x in every(c, "glasses"))


# ---------- nobody else's ----------

def test_nobody_elses_visit_or_follow_up(env, h, outbox):
    p, c = seen_patient(env, h, outbox)
    other, d = seen_patient(env, h, outbox)
    vid, was = desk_books(env, h, p, workday(today(env) + 8 * DAY))
    rid = due(env, p, today(env) + 25 * DAY)
    t = every(d, "checkup")[0]
    move(d, vid, was, t, want=404)
    cancel(d, vid, was, want=404)
    book(d, rid, t, want=409)
    assert times(d, rid)["days"] == times(d, vid)["days"] == [] and may(d)["may"] == {} and [x["kind"] for x in may(d)["choices"]] == ["checkup", "glasses"]
    shown = json.dumps([times(d, "checkup"), may(d)])
    assert p["last_name"] not in shown and vid not in shown
    assert [r["status"] for r in rows(env, p)] == ["scheduled"] and rows(env, other) == []
    for path in ("/portal/booking", "/portal/times?what=checkup"):
        assert env["client"].get(path, headers=h["admin"]).status_code == 401


def test_charts_of_two_people(env, h, outbox):
    """Joined by mistake and separated: the page is gone, and where two people may share a chart everything goes by phone."""
    p, c = seen_patient(env, h, outbox)
    q = register(env, h)
    desk_books(env, h, p, workday(today(env) + 8 * DAY))
    j = joined(env, h, p["id"], q["id"])
    assert separate(env, h, j).status_code == 200
    assert c.get("/portal/booking").status_code == 401
    assert invite(env, h, p).status_code == 409, "nobody is let in again before somebody has gone through both charts"


def test_two_patients_want_the_same_time(env, h, outbox):
    people = [patient_in(env, h, outbox) for _ in range(4)]
    t = every(people[0][1], "checkup")[0]
    go = lambda c: c.post("/portal/book", headers=OURS, json={"what": "checkup", "at": t["at"], "provider": t["provider"], "words": "", "worse": False}).status_code
    with ThreadPoolExecutor(4) as x:
        got = sorted(x.map(go, [c for _, c in people]))
    assert got == [200, 409, 409, 409]
    assert t["at"] not in [x["at"] for x in every(people[1][1], "glasses")]


def test_a_time_given_back_is_first_for_whoever_waits(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    waits, leaves = register(env, h), register(env, h)
    near, far = workday(today(env) + 3 * DAY), workday(today(env) + 20 * DAY)
    w, _ = desk_books(env, h, waits, far, sooner="")
    a, _ = desk_books(env, h, leaves, near, "09:00", reason="glasses check")
    env["client"].post(f"/appointments/{a}/status", headers=h["frontdesk"], json={"status": "cancelled"})
    there = lambda: f"{near}T09:00" in [x["at"] for x in every(c, "checkup")]
    assert not there()
    force(env, "UPDATE freed_times SET freed_at = now() - interval '25 hours'")
    assert there()


def test_many_changes_a_day_go_by_phone(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    for _ in range(ob.A_DAY):
        if not (at := every(c, "glasses")):
            break
        book(c, "glasses", at[0])
        a = rows(env, p)[-1]
        if str(a["appointment_id"]) not in may(c)["may"]:
            break
        cancel(c, str(a["appointment_id"]), at[0]["at"])
    assert may(c)["phone"] and may(c)["choices"] == [] and len(rows(env, p)) <= ob.A_DAY


# ---------- the kind of a visit: one rule in two languages ----------

@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_kinds_are_the_same_as_in_the_booking_form():
    web = pathlib.Path(__file__).parents[2] / "web"
    said = json.loads((pathlib.Path(__file__).parent / "visit_kinds.json").read_text())
    out = subprocess.run(["node", "--no-warnings", "--input-type=module", "-e", f"import {{ readFileSync }} from 'node:fs'; import {{ stripTypeScriptTypes }} from 'node:module'; const s = stripTypeScriptTypes(readFileSync('lib/visitTypes.ts', 'utf8')); const m = await import('data:text/javascript,' + encodeURIComponent(s)); console.log(JSON.stringify({json.dumps(said)}.map((r) => m.kindOf(r))))"], cwd=web, capture_output=True, text=True, check=True).stdout
    assert dict(zip(said, json.loads(out))) == {r: ob.kind_of(r) for r in said}


# ---------- what the separate review found ----------

def last_in(c, what):
    return max(x["at"][:10] for x in every(c, what))


@pytest.mark.parametrize("reason, days", [("Avastin OS", ob.LATER["injection"]), ("glaucoma follow-up", ob.LATER_ELSE)])
def test_cancelling_and_booking_again_is_a_move_too(env, h, outbox, reason, days):
    """An injection wandered 44 days that way, a glaucoma check three months."""
    p, c = seen_patient(env, h, outbox)
    day = workday(today(env) + 4 * DAY)
    vid, was = desk_books(env, h, p, day, reason=reason)
    for n in range(ob.MOVES + 1):
        if vid not in may(c)["may"]:
            break
        t = every(c, vid)
        assert max(x["at"][:10] for x in t) <= str(day + days * DAY)
        move(c, vid, was, t[-1])
        if str(vid) not in may(c)["may"]:
            break
        cancel(c, vid, t[-1]["at"])
        back = [x for x in may(c)["choices"] if x["kind"] == "return"]
        if not back:
            break
        t = every(c, back[0]["what"])
        assert t and max(x["at"][:10] for x in t) <= str(day + days * DAY)
        book(c, back[0]["what"], t[-1])
        a = rows(env, p)[-1]
        vid, was = str(a["appointment_id"]), f"{a['starts_at']:%Y-%m-%dT%H:%M}"
    assert n <= ob.MOVES and may(c)["may"] == {}, "a few changes, then a person looks at it"


def test_a_missed_return_visit_is_not_replaced(env, h, outbox):
    p, c = seen_patient(env, h, outbox)
    rid = due(env, p, today(env) - DAY)
    force(env, "UPDATE recalls SET status = 'scheduled' WHERE recall_id = %s", rid)
    force(env, "INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason, recall_id) SELECT clinic_id, patient_id, %s, now() - interval '1 day', 'glaucoma follow-up', %s FROM patients WHERE patient_id = %s", doctor(env), rid, p["id"])
    b = may(c)
    assert b["wanted"] and b["phone"] and b["choices"] == []
    book(c, "checkup", {"at": f"{workday(today(env) + 5 * DAY)}T10:00", "provider": doctor(env)}, want=409)


def test_booked_by_the_desk_without_its_follow_up(env, h, outbox):
    p, c = seen_patient(env, h, outbox)
    on = workday(today(env) + 3 * DAY)
    due(env, p, on, days_ago=4)
    vid, _ = desk_books(env, h, p, on, reason="pressure check")
    late = owner(env, f"SELECT {ob.LATE_AFTER} FROM recalls r JOIN encounters e USING (encounter_id) WHERE r.patient_id = %s", (p["id"],))[0][0]
    at = every(c, vid)
    assert max([str(on), *(x["at"][:10] for x in at)]) <= str(late)


@pytest.mark.parametrize("reason", ["corneal ulcer follow-up", "iritis follow-up", "uveitis f/u", "optic neuritis follow-up", "CRVO follow-up", "recheck", "2 day follow-up", "steroid follow-up", None])
def test_watched_closely_or_nobody_knows(env, h, outbox, reason):
    p, c = seen_patient(env, h, outbox)
    vid, was = desk_books(env, h, p, workday(today(env) + 3 * DAY), reason=reason)
    assert may(c)["may"] == {} or not reason and owner(env, "SELECT 1")
    cancel(c, vid, was, want=409)


def test_ordinary_reasons_of_the_desk_stay_open():
    for w in ("glaucoma follow-up, 6 months", "annual eye exam", "cataract evaluation", "diabetic eye exam", "dry eye follow-up", "pressure check", "wet AMD follow-up", "Eylea injection OD", "new glasses", "contact lens check", "3 month follow-up", "plaquenil exam"):
        assert not ob._by_phone(w, None), w


def test_a_visit_the_doctor_wanted_soon_is_cancelled_by_phone(env, h, outbox):
    p, c = seen_patient(env, h, outbox)
    rid = due(env, p, workday(today(env) + 10 * DAY), days_ago=1)
    t = every(c, rid)
    book(c, rid, t[0])
    vid = str(rows(env, p)[0]["appointment_id"])
    assert may(c)["keep"] == [vid] and vid in may(c)["may"], "moved within the doctor's limit it may be"
    cancel(c, vid, t[0]["at"], want=409)
    assert rows(env, p)[0]["status"] == "scheduled"


def test_any_visit_of_somebody_with_injections_keeps_the_four_weeks(env, h, outbox):
    p, c = seen_patient(env, h, outbox)
    force(env, "INSERT INTO treatments (clinic_id, patient_id, name, drug, eye, done_on, source, recorded_by) SELECT clinic_id, patient_id, 'Intravitreal injection', 'Eylea', 'OD', current_date - 16, 'technician', (SELECT user_id FROM users WHERE email = 'provider@demo.example') FROM patients WHERE patient_id = %s", p["id"])
    day = workday(today(env) + 13 * DAY)
    vid, _ = desk_books(env, h, p, day, reason="wet AMD follow-up")
    at = every(c, vid)
    assert at and min(x["at"][:10] for x in at) >= str(today(env) + 12 * DAY) and max(x["at"][:10] for x in at) <= str(day + 7 * DAY)


def test_worse_again_after_the_doctors_answer(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    yes = lambda: c.post("/portal/book/worse", headers=OURS, json={"message_id": str(uuid.uuid4())}).json()
    for _ in range(2):
        assert yes() == {"call": "now"}
    [w] = waiting_calls(env, h, p)
    assert env["client"].post(f"/calls/{w['call_id']}/answer", headers=h["provider"], json={"answer_id": str(uuid.uuid4()), "answer": "week"}).status_code < 300
    assert waiting_calls(env, h, p) == [] and yes() == {"call": "now"}
    assert len(waiting_calls(env, h, p)) == 1, "after an answer it is news again"


def test_many_complaints_do_not_bury_the_others(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    for n in range(12):
        assert c.post("/portal/book", headers=OURS, json={"what": "checkup", "at": f"{today(env) + 5 * DAY}T10:00", "provider": doctor(env), "words": f"eye pain {n}", "worse": False}).json()["call"]
    assert len(waiting_calls(env, h, p)) == ob.WORSE_A_DAY
    assert c.post("/portal/messages", headers=OURS, json={"message_id": str(uuid.uuid4()), "words": "sudden loss of vision", "about": ""}).status_code < 300


def test_an_own_operation_and_a_treatment_are_for_the_phone(env, h, outbox):
    p, c = seen_patient(env, h, outbox)
    vid, _ = desk_books(env, h, p, workday(today(env) + 3 * DAY), reason="biometry")
    assert vid in may(c)["may"]
    force(env, "INSERT INTO surgeries (clinic_id, patient_id, eye, kind, name, planned_on, surgeon, created_by, changed_by) SELECT clinic_id, patient_id, 'OD', 'cataract', 'Cataract surgery', current_date + 20, %s::uuid, %s::uuid, %s::uuid FROM patients WHERE patient_id = %s", doctor(env), doctor(env), doctor(env), p["id"])
    assert may(c)["may"] == {} and may(c)["choices"] == [] and may(c)["phone"]
    q, d = seen_patient(env, h, outbox)
    force(env, "INSERT INTO treatments (clinic_id, patient_id, name, drug, eye, done_on, source, recorded_by) SELECT clinic_id, patient_id, 'Intravitreal injection', 'Eylea', 'OD', current_date - 2, 'technician', (SELECT user_id FROM users WHERE email = 'provider@demo.example') FROM patients WHERE patient_id = %s", q["id"])
    assert may(d)["choices"] == [] and may(d)["phone"]


def test_what_was_done_after_closing_time_is_seen_the_next_day(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    book(c, "glasses", every(c, "glasses")[0])
    seen = lambda: p["id"] in [x["patient_id"] for x in env["client"].get("/appointments/online", headers=h["frontdesk"]).json()]
    d = today(env) - DAY
    while d.weekday() > 4 or any(d == x for x, _ in hours.holidays(d.year)):
        d -= DAY
    force(env, "UPDATE appointments SET by_patient_at = %s::timestamptz WHERE patient_id = %s", f"{d}T20:00Z", p["id"])
    assert seen()
    force(env, "UPDATE appointments SET by_patient_at = %s::timestamptz WHERE patient_id = %s", f"{d}T11:00Z", p["id"])
    assert not seen()


def test_an_injection_typed_as_a_checkup_is_read(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    assert book(c, "checkup", every(c, "checkup")[0], "Eylea injection")["booked"]
    assert [x for x in env["client"].get("/messages", headers=h["frontdesk"]).json() if x["patient_id"] == p["id"]]


def test_desk_and_patient_book_the_same_follow_up(env, h, outbox):
    """They waited for each other for good: now one has it, the other is told."""
    for _ in range(8):
        p, c = seen_patient(env, h, outbox)
        rid = due(env, p, workday(today(env) + 30 * DAY))
        t = every(c, rid)
        with ThreadPoolExecutor(2) as two:
            a = two.submit(lambda: env["client"].post(f"/recalls/{rid}/schedule", headers=h["frontdesk"], json={"starts_at": t[3]["at"] + ":00Z", "provider_id": t[3]["provider"]}).status_code)
            b = two.submit(lambda: c.post("/portal/book", headers=OURS, json={"what": rid, "at": t[3]["at"], "provider": t[3]["provider"], "words": "", "worse": False}).status_code)
            got = sorted([a.result(), b.result()])
        assert got[1] == 409 and got[0] in (200, 201) and len(rows(env, p)) == 1, got


# ---------- random clinics, counted a second time ----------

def _clinic(r):
    now = dt.datetime(2027, 3, r.randint(1, 20), r.randint(0, 23), r.choice((0, 30)))
    docs = [{"id": f"d{i}", "name": f"Dr. {i}"} for i in range(r.randint(1, 3))]
    span = lambda: [f"{r.randint(7, 10):02d}:{r.choice(('00', '30'))}", f"{r.randint(13, 18):02d}:00"]
    h = {"days": [span() if r.random() < (.1 if i in (0, 6) else .9) else None for i in range(7)], "lunch": r.choice((None, ["12:00", "13:00"], ["11:45", "12:30"])), "minutes": {d["id"]: r.choice((10, 20, 30)) for d in docs if r.random() < .5}}
    today = now.date()
    shut = [{"closure_id": str(i), "provider_id": r.choice((None, *(d["id"] for d in docs))), "provider": "x", "label": None, "from_day": (a := today + DAY * r.randint(0, 40)), "to_day": a + DAY * r.randint(0, 6)} for i in range(r.randint(0, 4))]
    some = lambda: dt.datetime.combine(today + DAY * r.randint(0, 60), dt.time(r.randint(8, 16), r.choice((0, 10, 20, 40))))
    recalls = [{"id": f"r{i}", "due_on": today + DAY * r.randint(-60, 60), "late_after": None, "provider": r.choice((None, *(d["id"] for d in docs))), "reason": r.choice(("glaucoma follow-up", "Eylea injection OD", "laser OD", "post-op", None, "eye pain")), "surgery": r.random() < .1, "ordered": r.random() < .7,
                "injected": r.random() < .2, "kind": r.choice((None, "follow-up", "injection")), "status": r.choice(("due", "scheduled"))} for i in range(r.randint(0, 3))]
    for x in recalls:
        x.update(soon=r.random() < .2, last=(l := r.choice((None, some() - DAY * 20))), was=l and r.choice((None, l - DAY * r.randint(0, 20))), moves=r.choice((0, 0, 1, 3)))
        x["late_after"] = x["due_on"] + DAY * r.randint(0, 30) if x["ordered"] else None
    visits = [{"id": f"v{i}", "at": some(), "provider": r.choice(docs)["id"], "kind": r.choice((None, "follow-up", "injection", "glasses", "laser")), "reason": r.choice(("glasses check", "Avastin OS", "glaucoma follow-up", "check red eye", "zorp")), "recall": r.choice((None, *(x["id"] for x in recalls))), "was": None, "moves": r.choice((0, 0, 1, 3)), "status": r.choice(("scheduled",) * 5 + ("checked-in",))} for i in range(r.randint(0, 3))]
    for v in visits:
        v["was"] = v["at"] - DAY * r.randint(0, 20) if v["moves"] else None
    busy = [(r.choice(docs)["id"], some(), r.choice((None, 15, 30, 60))) for _ in range(r.randint(0, 120))] + [(v["provider"], v["at"], 20) for v in visits]
    known = {"hours": h, "closures": shut, "holidays": [{"day": today + DAY * r.randint(1, 40), "name": "a holiday"}] * r.randint(0, 1), "types": {**hours.TYPES}, "time_zone": "UTC"}
    return {"now": now, "known": known, "doctors": docs, "regular": r.choice((None, docs[0]["id"])), "seen": r.random() < .7, "treated_on": r.choice((None, None, today - DAY * r.randint(0, 40))), "injected_on": r.choice((None, today - DAY * r.randint(0, 40))), "called": r.random() < .05, "mixed": r.random() < .05,
            "operation": r.random() < .05, "changes": r.choice((0, 0, 1, 6)), "visits": visits, "recalls": recalls, "busy": busy, "operations": {(r.choice(docs)["id"], today + DAY * r.randint(1, 30)) for _ in range(r.randint(0, 3))}, "freed": [(r.choice(docs)["id"], some()) for _ in range(r.randint(0, 3))]}


def test_every_time_that_is_offered_is_free_and_in_time():
    """Written down a second time, minute by minute, from what must never happen."""
    seed = int(os.environ.get("SEED", 0)) or random.randrange(10**6)
    offered = 0
    for n in range(int(os.environ.get("ONLINE_N", 300))):
        f = _clinic(r := random.Random(f"{seed} {n}"))
        today, lab = f["now"].date(), f"SEED={seed} n={n}"
        for what in ("checkup", "glasses", *(x["id"] for x in f["recalls"]), *(v["id"] for v in f["visits"])):
            p, t = ob.plan(f, what), ob.times(f, what)
            days = list(t["days"])
            while t["later"]:
                t = ob.times(f, what, t["later"])
                days += t["days"]
            v, rc = next((v for v in f["visits"] if v["id"] == what), None), next((x for x in f["recalls"] if x["id"] == what), None)
            if f["called"] or f["mixed"] or f["operation"] or f["changes"] >= ob.A_DAY or v and (v["status"] != "scheduled" or v["moves"] >= 3 or v["kind"] == "laser" or v["reason"] == "check red eye") or rc and (rc["surgery"] or rc["status"] != "due" or rc["reason"] in ("laser OD", "post-op", "eye pain")):
                assert not days and not p, lab
            mine = rc or v and next((x for x in f["recalls"] if x["id"] == v["recall"]), None)
            shot = (v or rc) and ((v or rc)["kind"] == "injection" or "Eylea" in ((v or rc)["reason"] or "") or "Avastin" in ((v or rc)["reason"] or "") or mine and mine["injected"])
            for x in (x for d in days for x in d["times"]):
                offered += 1
                at, who = dt.datetime.fromisoformat(x["at"]), x["provider"]
                day, takes = at.date(), hours.TYPES[p["kind"]] or f["known"]["hours"]["minutes"].get(who, 20)
                end = at + dt.timedelta(minutes=takes)
                span, lunch = f["known"]["hours"]["days"][day.isoweekday() % 7], f["known"]["hours"]["lunch"]
                assert day > today and span and span[0] <= f"{at:%H:%M}" and f"{end:%H:%M}" <= span[1], lab
                assert not lunch or f"{end:%H:%M}" <= lunch[0] or f"{at:%H:%M}" >= lunch[1], lab
                assert not any(c["from_day"] <= day <= c["to_day"] and c["provider_id"] in (None, who) for c in f["known"]["closures"]) and not any(y["day"] == day for y in f["known"]["holidays"]), lab
                assert (who, day) not in f["operations"] and not any(w == who and at <= a < end for w, a in f["freed"]), lab
                assert not any(w == who and a < end and at < a + dt.timedelta(minutes=m or f["known"]["hours"]["minutes"].get(w, 20)) for w, a, m in f["busy"] if not (v and w == v["provider"] and a == v["at"])), lab
                assert not any(y["at"].date() == day for y in f["visits"] if y is not v), lab
                if shot:
                    near = [y["at"].date() for y in f["visits"] if y is not v and (y["kind"] == "injection" or "Avastin" in y["reason"])] + [f["injected_on"]] * bool(f["injected_on"])
                    assert not any(abs((day - d).days) < 28 for d in near), lab
                if rc:
                    assert day >= min(rc["due_on"], (rc["was"] or rc["last"] or dt.datetime.combine(rc["due_on"], dt.time())).date() if not rc["ordered"] else rc["due_on"]) - 3 * DAY and day <= max(rc["late_after"] or (rc["was"] or rc["last"] or dt.datetime.combine(rc["due_on"], dt.time())).date() + 30 * DAY, max(rc["due_on"], today + DAY) + 14 * DAY), lab
                    assert rc["moves"] < 3, lab
                elif v:
                    assert day <= (max(mine["late_after"], v["at"].date()) if mine and mine["ordered"] else (v["was"] or v["at"]).date() + 30 * DAY), lab
                    assert not (mine and mine["ordered"]) or day >= min(mine["due_on"], (v["was"] or v["at"]).date()), lab
                    assert mine and mine["ordered"] or not any(x["ordered"] and x["status"] == "due" and x["due_on"] <= v["at"].date() and day > max(x["late_after"], v["at"].date()) for x in f["recalls"]), lab
                else:
                    assert not (f["treated_on"] and (today - f["treated_on"]).days <= 14), lab
                    assert what == "glasses" or all(x["status"] == "scheduled" and any(y["recall"] == x["id"] for y in f["visits"]) for x in f["recalls"]), lab
                    assert day <= today + 90 * DAY and not (what == "checkup" and any(y["status"] == "scheduled" for y in f["visits"])), lab
                assert ob.slot(f, what, at, who), lab
    assert offered > 1000


def test_nothing_online_on_a_day_on_which_the_doctor_is_booked_at_another_office(env, h, outbox, request):
    from tests.test_offices import call, two, wipe
    request.addfinalizer(lambda: wipe(env))
    _, page = patient_in(env, h, outbox)
    c, doc = env["client"], doctor(env)
    plano, frisco = two(c, h)
    call(c, h, "admin", "PUT", f"/clinic/offices/plan/{doc}", {"days": [None, *[plano] * 5, None], "was": None})
    day = workday(today(env) + DAY * 3)
    offered = lambda: [t for t in every(page, "checkup") if t["at"].startswith(str(day)) and t["provider"] == doc]  # noqa: E731
    assert (t := offered()) and t[1]["office_id"] == plano
    desk_books(env, h, register(env, h), day, "10:00", office_id=frisco)
    assert not offered()
    r = page.post("/portal/book", headers=OURS, json={"what": "checkup", "at": t[1]["at"], "provider": doc, "office": plano, "words": "", "worse": False})
    assert r.status_code == 409      # the page was open before
