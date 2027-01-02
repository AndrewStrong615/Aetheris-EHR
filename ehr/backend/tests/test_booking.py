"""Kinds of visits and their length, the week, and the waiting list (app/hours.py, app/waiting.py, migration 075). Who is offered which time: web/e2e/waiting_unit.mjs."""
import datetime as dt
import json
import os
import random
import re
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import hours
from tests.test_hours import clinic, close, doctor, patient, put  # noqa: F401
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401


@pytest.fixture(autouse=True)
def nobody(env, clinic):
    owner_rows(env, "DELETE FROM freed_times RETURNING 1")
    owner_rows(env, "UPDATE appointments SET sooner_since = NULL WHERE sooner_since IS NOT NULL RETURNING 1")


def holiday(day):
    return day in {d for y in (day.year, day.year + 1) for d, _ in hours.holidays(y)}


def monday(weeks=2):
    """The first Monday at least so many weeks ahead whose week and the next ones a test looks at have no holiday (a time on one is offered to nobody)."""
    d = dt.datetime.now(dt.timezone.utc).date()
    d += dt.timedelta(days=-d.weekday(), weeks=weeks)
    while any(holiday(d + dt.timedelta(days=n)) for n in (*range(5), *range(14, 19), *range(21, 26))):
        d += dt.timedelta(weeks=1)
    return d


def book(c, h, pid, doc, day, t="09:00", **more):
    r = c.post("/appointments?confirm_second=true", headers=h["frontdesk"], json={"patient_id": pid, "provider_id": doc, "starts_at": f"{day}T{t}:00Z", **more})
    assert r.status_code == 201, r.text
    return r.json()


def waiting(c, h, who="frontdesk"):
    r = c.get("/waiting", headers=h[who])
    assert r.status_code == 200, r.text
    return r.json()


def move(c, h, a, **body):
    r = c.post(f"/appointments/{a['appointment_id']}/move", headers=h["frontdesk"], json=body)
    assert r.status_code == 200, r.text
    return r.json()


def status(c, h, a, s="cancelled"):
    r = c.post(f"/appointments/{a['appointment_id']}/status", headers=h["frontdesk"], json={"status": s})
    assert r.status_code == 200, r.text


def second_doctor(env):
    return str(owner_rows(env, "INSERT INTO users (clinic_id, email, full_name, role, password_hash) SELECT clinic_id, 'booking2@demo.example', 'Dr. Second Example', 'provider', password_hash "
                               "FROM users WHERE email = 'provider@demo.example' ON CONFLICT (email) DO UPDATE SET disabled_at = NULL RETURNING user_id")[0]["user_id"])


def test_a_kind_of_visit_has_its_length(env, h, clinic):
    c, doc, day = clinic, doctor(env), monday()
    assert c.get("/clinic/hours", headers=h["technician"]).json()["types"] == hours.TYPES
    a = book(c, h, patient(c, h, "Kind"), doc, day, visit_type="injection")
    assert (a["visit_type"], a["minutes"]) == ("injection", 15)
    assert book(c, h, patient(c, h, "Plain"), doc, day, "10:00")["minutes"] is None                                # as before: any visit with this doctor
    assert book(c, h, patient(c, h, "Follow"), doc, day, "10:20", visit_type="follow-up")["minutes"] == 20
    # the clinic's own lengths: what is booked already stays as it is, a moved booking gets the new one
    r = put(c, h, minutes={doc: 30}, types={"injection": 10})
    assert r.status_code == 200 and r.json()["types"]["injection"] == 10 and r.json()["types"]["laser"] == 30, r.text
    assert owner_rows(env, "SELECT minutes FROM appointments WHERE appointment_id = %s", a["appointment_id"])[0]["minutes"] == 15
    assert move(c, h, a, starts_at=f"{day}T11:00:00Z")["minutes"] == 10
    assert move(c, h, a, starts_at=f"{day}T11:00:00Z", visit_type="follow-up")["minutes"] == 30
    assert book(c, h, patient(c, h, "Kind2"), doc, day, "14:00", visit_type="follow-up")["minutes"] == 30
    for bad in ({"types": {"injection": 4}}, {"types": {"surgery": 30}}, {"types": {"laser": 600}}):
        assert put(c, h, was=r.json()["hours"], **bad).status_code == 422
    assert c.post("/appointments", headers=h["frontdesk"], json={"patient_id": a["patient_id"], "starts_at": f"{day}T09:00:00Z", "provider_id": doc, "visit_type": "surgery"}).status_code == 422


def test_who_has_this_time_counts_the_real_lengths(env, h, clinic):
    c, doc, day = clinic, doctor(env), monday()
    new = book(c, h, patient(c, h, "Long"), doc, day, "09:00", visit_type="new")                                    # until 9:40
    assert [x["last_name"] for x in book(c, h, patient(c, h, "Inside"), doc, day, "09:30", visit_type="injection")["also_then"]] == ["Long"]
    assert book(c, h, patient(c, h, "Behind"), doc, day, "09:45", visit_type="injection")["also_then"] == []          # until 10:00
    assert [x["last_name"] for x in book(c, h, patient(c, h, "Before"), doc, day, "08:30", visit_type="new")["also_then"]] == ["Long"]
    assert book(c, h, patient(c, h, "Usual"), doc, day, "10:00")["also_then"] == []
    assert [x["last_name"] for x in book(c, h, patient(c, h, "Usual2"), doc, day, "10:15")["also_then"]] == ["Usual"]
    assert new["also_then"] == []
    put(c, h)
    assert "after the clinic closes" in book(c, h, patient(c, h, "Evening"), doc, day, "16:30", visit_type="new")["unusual"]
    assert book(c, h, patient(c, h, "Evening2"), doc, day, "16:30", visit_type="laser")["unusual"] is None


def test_the_week(env, h, clinic):
    c, doc, day = clinic, doctor(env), monday()
    pid = patient(c, h, "Week")
    ids = [book(c, h, pid, doc, day + dt.timedelta(days=n), visit_type="testing")["appointment_id"] for n in (-2, -1, 5, 6)]      # the Saturday before, Sunday to Saturday, the Sunday after
    for n in (-1, 2, 5):
        r = c.get(f"/appointments/week?day={day + dt.timedelta(days=n)}", headers=h["provider"])
        assert r.status_code == 200, r.text
        rows = [x for x in r.json() if x["patient_id"] == pid]
        assert [x["appointment_id"] for x in rows] == ids[1:3]
        assert rows[0]["minutes"] == 30 and rows[0]["last_name"] == "Week" and "dob" not in rows[0]
        assert {"sooner_since", "sooner_note", "due_on", "late_after"} <= set(rows[0])      # a row that is dragged opens the form, which must know them
    assert owner_rows(env, "SELECT count(*) AS n FROM audit_logs WHERE record_id = %s AND action = 'READ' AND detail->>'route' = '/appointments/week'", pid)[0]["n"] > 0


def test_a_freed_time_and_who_waits(env, h, clinic):
    c, doc, day = clinic, doctor(env), monday()
    gone = book(c, h, patient(c, h, "Gone"), doc, day, "10:00", visit_type="new")
    book(c, h, patient(c, h, "Next"), doc, day, "10:30", visit_type="injection")
    late = day + dt.timedelta(days=14)
    w = book(c, h, patient(c, h, "Waits"), doc, late, "09:00", visit_type="injection", sooner=" mornings only ")
    assert w["sooner_note"] == "mornings only" and w["sooner_since"]
    got = waiting(c, h)
    assert got["free"] == [] and [x["last_name"] for x in got["waiting"]] == ["Waits"] and got["waiting"][0]["not_before"] is None
    status(c, h, gone)
    [f] = waiting(c, h)["free"]
    assert f["room"] == 30 and f["starts_at"].startswith(f"{day}T10:00") and "patient_id" not in f
    give = lambda a, who=f: c.post(f"/freed-times/{who['freed_id']}/give", headers=h["frontdesk"], json={"appointment_id": a["appointment_id"], "starts_at": a["starts_at"]})
    # not with a booking that has changed meanwhile, not with somebody who does not wait
    assert give({**w, "starts_at": f"{late}T09:20:00Z"}).status_code == 409
    assert give(book(c, h, patient(c, h, "Never"), doc, late, "11:00")).status_code == 409
    big = book(c, h, patient(c, h, "Big"), doc, late, "13:00", visit_type="new", sooner="")
    assert big["sooner_note"] is None and "taken" in give(big).json()["detail"]                                     # 40 minutes do not fit into 30
    r = give(w)
    assert r.status_code == 200 and r.json()["starts_at"].startswith(f"{day}T10:00") and r.json()["sooner_since"] is None and r.json()["also_then"] == [], r.text
    got = waiting(c, h)
    assert [x["starts_at"][:16] for x in got["free"]] == [f"{late}T09:00"] and [x["last_name"] for x in got["waiting"]] == ["Big"]    # the old time is free in turn
    assert give(big).status_code == 409
    # given back once more: the same time, and who said no stays known for it
    move(c, h, w, starts_at=f"{day}T15:00:00Z")
    f = next(x for x in waiting(c, h)["free"] if x["starts_at"].startswith(f"{day}T10:00"))
    assert c.post(f"/freed-times/{f['freed_id']}/no", headers=h["frontdesk"], json={"appointment_id": big["appointment_id"], "starts_at": big["starts_at"]}).status_code == 200
    assert waiting(c, h)["waiting"][0]["sooner_no"] == [f["freed_id"]]
    # off the list, and on it again at the end of the line; the "no" is forgotten
    sooner = lambda v: c.post(f"/appointments/{big['appointment_id']}/sooner", headers=h["frontdesk"], json={"sooner": v}).json()
    assert sooner(None)["sooner_since"] is None and waiting(c, h) == {"free": [], "waiting": []}
    assert sooner("")["sooner_no"] == []
    since = sooner("only Tuesdays")["sooner_since"]
    assert move(c, h, big, starts_at=f"{late}T14:00:00Z")["sooner_since"] == since                                   # moved by hand: still waiting, same place
    assert move(c, h, big, starts_at=f"{late}T15:00:00Z", sooner=None)["sooner_since"] is None


def test_what_is_no_free_time(env, h, clinic):
    c, doc, day = clinic, doctor(env), monday()
    book(c, h, patient(c, h, "Waiting"), doc, day + dt.timedelta(days=30), sooner="")
    a = {t: book(c, h, patient(c, h, f"T{t[:2]}{t[3:]}"), doc, day, t) for t in ("09:00", "11:50", "14:00", "16:40")}
    free = lambda: {x["starts_at"][11:16]: x["room"] for x in waiting(c, h)["free"]}
    status(c, h, a["09:00"]), status(c, h, a["14:00"]), status(c, h, a["16:40"])
    assert free() == {"09:00": 170, "14:00": 180, "16:40": 20}
    book(c, h, patient(c, h, "Over"), doc, day, "13:50")
    assert free() == {"09:00": 170, "16:40": 20}                                                                     # somebody is there until 2:10
    r = put(c, h, lunch=["12:00", "13:00"])
    assert r.status_code == 200 and move(c, h, a["11:50"], starts_at=f"{day}T10:00:00Z")
    assert free() == {"09:00": 60, "11:50": 10, "16:40": 20}
    assert close(c, h, {"from_day": day, "provider_id": doc}).status_code == 201 and free() == {}
    # a visit that is over, or one nobody came to, gives no time back
    owner_rows(env, "DELETE FROM freed_times RETURNING 1")
    past = book(c, h, patient(c, h, "Past"), doc, dt.date.today() - dt.timedelta(days=1))
    status(c, h, past, "no-show")
    assert owner_rows(env, "SELECT 1 FROM freed_times") == []
    # another doctor: this one's time is free
    other = second_doctor(env)
    b = book(c, h, patient(c, h, "Other"), doc, day + dt.timedelta(days=1))
    move(c, h, b, starts_at=b["starts_at"], provider_id=other)
    assert [(x["provider_id"], x["starts_at"][:10]) for x in waiting(c, h)["free"]] == [(doc, str(day + dt.timedelta(days=1)))]
    owner_rows(env, "UPDATE users SET disabled_at = now() WHERE user_id = %s RETURNING 1", other)


def test_never_before_the_day_the_doctor_wanted(env, h, clinic):
    c, doc, day = clinic, doctor(env), monday(1)
    pid = patient(c, h, "Return")
    eid = new_visit(c, h, pid=pid)[0]
    due = dt.date.today() + dt.timedelta(days=60)
    rid = owner_rows(env, "INSERT INTO recalls (clinic_id, patient_id, encounter_id, due_on, reason) SELECT clinic_id, patient_id, encounter_id, %s, 'pressure check' FROM encounters WHERE encounter_id = %s RETURNING recall_id", due, eid)[0]["recall_id"]
    at = due + dt.timedelta(days=40)
    r = c.post(f"/recalls/{rid}/schedule", headers=h["frontdesk"], json={"starts_at": f"{at}T10:00:00Z", "provider_id": doc, "visit_type": "follow-up", "sooner": ""})
    assert r.status_code == 201 and r.json()["minutes"] == 20, r.text
    a = r.json()
    [w] = waiting(c, h)["waiting"]
    assert w["not_before"] == str(due) and w["late"] is True
    status(c, h, book(c, h, patient(c, h, "Early"), doc, day, "10:00"))
    [f] = waiting(c, h)["free"]
    r = c.post(f"/freed-times/{f['freed_id']}/give", headers=h["frontdesk"], json={"appointment_id": a["appointment_id"], "starts_at": a["starts_at"]})
    assert r.status_code == 409 and "not wanted before" in r.json()["detail"]
    # an injection that was booked without a follow-up: four weeks after the last one. The front desk hears the day only
    eye = patient(c, h, "Needle")
    given = dt.date.today() - dt.timedelta(days=10)
    owner_rows(env, "INSERT INTO treatments (clinic_id, patient_id, name, eye, drug, done_on, source, recorded_by) SELECT clinic_id, patient_id, 'Intravitreal injection', 'OD', 'aflibercept', %s, 'technician', "
                    "(SELECT user_id FROM users WHERE email = 'provider@demo.example') FROM patients WHERE patient_id = %s RETURNING 1", given, eye)
    b = book(c, h, eye, doc, at, "11:00", visit_type="injection", sooner="")
    w = next(x for x in waiting(c, h)["waiting"] if x["appointment_id"] == b["appointment_id"])
    assert w["not_before"] == str(given + dt.timedelta(days=28)) and "injected_on" not in w


def treated(env, pid, on, name="Intravitreal injection", drug="aflibercept"):
    owner_rows(env, "INSERT INTO treatments (clinic_id, patient_id, name, eye, drug, done_on, source, recorded_by) SELECT clinic_id, patient_id, %s, 'OD', %s, %s, 'technician', "
                    "(SELECT user_id FROM users WHERE email = 'provider@demo.example') FROM patients WHERE patient_id = %s RETURNING 1", name, drug, on, pid)


def test_never_an_injection_within_four_weeks_of_another(env, h, clinic):
    """Also when the other one is only booked, and whatever the booking calls itself."""
    c, doc, day, today = clinic, doctor(env), monday(), dt.date.today()
    status(c, h, book(c, h, patient(c, h, "Before"), doc, day, "10:00"))
    [f] = owner_rows(env, "SELECT freed_id FROM freed_times")
    give = lambda a: c.post(f"/freed-times/{f['freed_id']}/give", headers=h["frontdesk"], json={"appointment_id": a["appointment_id"], "starts_at": a["starts_at"]})
    row = lambda a: next(x for x in waiting(c, h)["waiting"] if x["appointment_id"] == a["appointment_id"])
    # another one is booked on the day after
    pid = patient(c, h, "Twice")
    other = book(c, h, pid, doc, day + dt.timedelta(days=1), "11:00", visit_type=None, reason="Vabysmo OD")
    a = book(c, h, pid, doc, day + dt.timedelta(days=35), "11:00", visit_type="injection", sooner="")
    assert len(row(a)["other_days"]) == 55 and str(day) in row(a)["other_days"] and str(day + dt.timedelta(days=29)) not in row(a)["other_days"]
    assert give(a).status_code == 409 and "does not suit" in give(a).json()["detail"]
    status(c, h, other)
    assert row(a)["other_days"] == []
    # one was given ten days ago: only a complaint, or a visit that is surely none, comes sooner
    eye = patient(c, h, "Given")
    treated(env, eye, today - dt.timedelta(days=10), "Eylea")      # typed in by hand
    limit = str(today + dt.timedelta(days=18))
    for n, (kind, reason, held) in enumerate([(None, "", True), ("follow-up", "eylea OS", True), ("glasses", "glasses", False), ("testing", "OCT, then Eylea", True), ("follow-up", "severe pain since Eylea", False),
                                              ("injection", "pain last time, Eylea", True), ("post-op", "after the injection", True)]):
        b = book(c, h, eye, doc, day + dt.timedelta(days=60 + n), "12:00", visit_type=kind, reason=reason, sooner="")
        assert row(b)["not_before"] == (limit if held else None), (kind, reason)
        status(c, h, b)


def test_give_looks_at_everything_once_more(env, h, clinic):
    """The list on the screen may be half a minute old."""
    c, doc, day = clinic, doctor(env), monday()
    status(c, h, book(c, h, patient(c, h, "Before"), doc, day, "10:00"))
    f = owner_rows(env, "SELECT freed_id FROM freed_times")[0]
    give = lambda a: c.post(f"/freed-times/{f['freed_id']}/give", headers=h["frontdesk"], json={"appointment_id": a["appointment_id"], "starts_at": a["starts_at"]})
    pid = patient(c, h, "Here")
    a = book(c, h, pid, doc, day + dt.timedelta(days=9), sooner="")
    same = book(c, h, pid, doc, day, "15:00")
    assert give(a).status_code == 409                                   # is here on that day anyway
    status(c, h, same)
    assert c.post(f"/freed-times/{f['freed_id']}/no", headers=h["frontdesk"], json={"appointment_id": a["appointment_id"], "starts_at": a["starts_at"]}).status_code == 200
    assert give(a).status_code == 409                                   # said no
    b = book(c, h, patient(c, h, "Earlier"), doc, day, "09:00", sooner="")
    assert give(b).status_code == 409                                   # would be later than their booking
    # a visit takes as long as the settings say now, not as long as when it was booked
    w = book(c, h, patient(c, h, "Long"), doc, day + dt.timedelta(days=9), "11:00", visit_type="laser", sooner="")
    book(c, h, patient(c, h, "Next"), doc, day, "10:30")
    assert next(x for x in waiting(c, h)["waiting"] if x["appointment_id"] == w["appointment_id"])["minutes"] == 30
    put(c, h, types={"laser": 45})
    assert next(x for x in waiting(c, h)["waiting"] if x["appointment_id"] == w["appointment_id"])["minutes"] == 45 and give(w).status_code == 409
    assert put(c, h, c.get("/clinic/hours", headers=h["admin"]).json()["hours"], types={"laser": 30}).status_code == 200
    r = give(w)
    assert r.status_code == 200, r.text


def test_a_return_visit_booked_without_its_follow_up(env, h, clinic):
    c, doc, day = clinic, doctor(env), monday(1)
    pid = patient(c, h, "Loose")
    eid, due = new_visit(c, h, pid=pid)[0], dt.date.today() + dt.timedelta(days=60)
    owner_rows(env, "INSERT INTO recalls (clinic_id, patient_id, encounter_id, due_on, reason) SELECT clinic_id, patient_id, encounter_id, %s, 'pressure check' FROM encounters WHERE encounter_id = %s RETURNING 1", due, eid)
    a = book(c, h, pid, doc, due + dt.timedelta(days=3), "10:00", sooner="")
    assert waiting(c, h)["waiting"][0]["not_before"] == str(due)
    move(c, h, a, starts_at=f"{due - dt.timedelta(days=20)}T10:00:00Z")      # booked before that day already: it is another visit
    assert waiting(c, h)["waiting"][0]["not_before"] is None


def test_two_freed_times_that_overlap(env, h, clinic):
    """10:00 and 10:20 were both given back: two desks give them to two people who need 40 minutes."""
    c, doc, day = clinic, doctor(env), monday()
    for n in range(4):
        d = day + dt.timedelta(days=n)
        gone = [book(c, h, patient(c, h, f"G{n}{t[3:]}"), doc, d, t, visit_type="injection") for t in ("10:00", "10:20")]
        two = [book(c, h, patient(c, h, f"V{n}{k}"), doc, day + dt.timedelta(days=21), f"1{k}:00", visit_type="new", sooner="") for k in range(2)]
        [status(c, h, x) for x in gone]
        fs = sorted((x for x in waiting(c, h)["free"] if x["starts_at"].startswith(str(d))), key=lambda x: x["starts_at"])
        assert len(fs) == 2
        with ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(lambda fa: c.post(f"/freed-times/{fa[0]['freed_id']}/give", headers=h["frontdesk"], json={"appointment_id": fa[1]["appointment_id"], "starts_at": fa[1]["starts_at"]}).status_code, zip(fs, two)))
        assert sorted(codes) == [200, 409], codes


def test_a_week_that_is_none(h, clinic):
    assert clinic.get("/appointments/week?day=9999-12-31", headers=h["frontdesk"]).status_code == 422


def test_the_demo_has_the_same_lengths():
    text = open(os.path.join(os.path.dirname(__file__), "../../web/lib/demo_booking.ts")).read()
    got = json.loads(re.search(r"LENGTHS[^=]*= (\{.*?\});", text)[1])
    assert got == hours.TYPES


def test_two_desks_give_one_time_to_two_patients(env, h, clinic):
    c, doc, day = clinic, doctor(env), monday()
    for n in range(4):
        status(c, h, book(c, h, patient(c, h, f"Was{n}"), doc, day + dt.timedelta(days=n), "10:00"))
        two = [book(c, h, patient(c, h, f"W{n}{k}"), doc, day + dt.timedelta(days=21), f"1{k}:00", sooner="") for k in range(2)]
        f = next(x for x in waiting(c, h)["free"] if x["starts_at"].startswith(str(day + dt.timedelta(days=n))))
        with ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(lambda a: c.post(f"/freed-times/{f['freed_id']}/give", headers=h["frontdesk"], json={"appointment_id": a["appointment_id"], "starts_at": a["starts_at"]}).status_code, two))
        assert sorted(codes) == [200, 409], codes


def test_free_times_against_a_second_count(env, h, clinic):
    """Random days of booking, cancelling and moving: a time is listed exactly when somebody gave it back and every minute of its room is empty."""
    c, doc, rnd = clinic, doctor(env), random.Random(int(os.environ.get("SEED", "3")))
    pids = [patient(c, h, f"R{n}") for n in range(12)]
    put(c, h, lunch=["12:00", "13:00"])
    wait = book(c, h, pids[0], doc, monday(12), sooner="")
    for day in rnd.sample([d for n in range(60) if (d := monday() + dt.timedelta(days=n)).weekday() < 5 and not holiday(d)], int(os.environ.get("BOOKING_N", "3"))):      # each day once
        open_, gave = [], set()
        t = lambda: f"{rnd.randint(9, 16):02d}:{rnd.choice((0, 15, 20, 30, 40, 45)):02d}"
        for _ in range(25):
            if open_ and rnd.random() < 0.5:
                a, at = open_.pop(rnd.randrange(len(open_))), t()
                if rnd.random() < 0.5:
                    status(c, h, a)
                elif at == a["starts_at"][11:16]:      # not moved at all: nothing is given back
                    open_.append(a)
                    continue
                else:
                    open_.append(move(c, h, a, starts_at=f"{day}T{at}:00Z"))
                gave.add(a["starts_at"][11:16])
            else:
                open_.append(book(c, h, rnd.choice(pids[1:]), doc, day, t(), **({"visit_type": k} if (k := rnd.choice([None, "new", "injection", "laser"])) else {})))
        busy = set()      # every minute of the day on which somebody is there, lunch, or the clinic is closed
        for a in open_:
            m = int(a["starts_at"][11:13]) * 60 + int(a["starts_at"][14:16])
            busy |= set(range(m, m + (a["minutes"] or 20)))
        busy |= set(range(0, 540)) | set(range(720, 780)) | set(range(1020, 1441))
        want = {}
        for x in gave:
            m = int(x[:2]) * 60 + int(x[3:])
            n = next(k for k in range(m, 1441) if k in busy) - m
            if n >= 5:
                want[x] = n
        got = {x["starts_at"][11:16]: x["room"] for x in waiting(c, h)["free"] if x["starts_at"].startswith(str(day))}
        assert {k: v for k, v in got.items() if v >= 5} == want
        for a in open_:
            status(c, h, a)
    assert wait
