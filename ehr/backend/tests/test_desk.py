"""The front desk agent (app/desk.py, migration 067): what it does by itself, what it must leave to a person, its record, taking back, the switch; and the copay and the return visits at check out."""
import datetime as dt
import os
import random
import uuid

import pytest

from app import desk, worker
from tests.test_follow_ups import desk_list, signed_plan
from tests.test_integrity import h, new_visit, owner_rows, queue, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

NAMES = str.maketrans("0123456789-", "ghijklmnopq")


@pytest.fixture(autouse=True)
def clean(env, h):
    """Each test has the clinic's calendar for itself."""
    owner_rows_do(env, "DELETE FROM desk_actions")
    owner_rows_do(env, "UPDATE appointments SET recall_id = NULL, starts_at = starts_at - interval '400 days' WHERE starts_at > now() - interval '100 days'")
    owner_rows_do(env, "UPDATE clinics SET desk_agent = true, desk_agent_ran = NULL, desk_agent_trouble = NULL, hours = NULL")


def owner_rows_do(env, q, *args):
    import psycopg
    with psycopg.connect(env["owner"]) as c:
        c.execute("SET session_replication_role = replica")      # the tests turn back the clock
        c.execute(q, args)


def patient(env, h, member="M123", payer="DEMO1"):
    r = env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Desk", "last_name": "Synth" + str(uuid.uuid4()).translate(NAMES), "dob": "1961-02-03", "phone": "555-0100",
                                                                                      **({"insurance_payer_id": payer, "insurance_member_id": member} if payer else {})})
    assert r.status_code == 201, r.text
    return r.json()["patient_id"]


def booking(env, h, days, pid=None, hour=10, **more):
    """An appointment `days` from today (negative: it was made in the past)."""
    pid = pid or patient(env, h)
    at = dt.datetime.combine(dt.date.today() + dt.timedelta(days=days), dt.time(hour), dt.timezone.utc)
    r = env["client"].post("/appointments", headers=h["provider"], json={"patient_id": pid, "starts_at": (at if days >= 0 else dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=30)).isoformat(), "reason": "pressure check", **more})
    assert r.status_code == 201, r.text
    a = r.json()
    if days < 0:
        owner_rows_do(env, "UPDATE appointments SET starts_at = %s, created_at = %s - interval '9 days' WHERE appointment_id = %s", at, at, a["appointment_id"])
    return {**a, "patient_id": pid}


def came(env, h, days, n=1):
    """A day on which the clinic worked: n patients were checked in."""
    for _ in range(n):
        a = booking(env, h, days)
        owner_rows_do(env, "UPDATE appointments SET status = 'checked-in' WHERE appointment_id = %s", a["appointment_id"])


def clinic(env):
    return owner_rows(env, "SELECT clinic_id FROM users WHERE email = 'frontdesk@demo.example'")[0]["clinic_id"]


def run(env):
    return desk.run(clinic(env))


def state(env, a):
    return owner_rows(env, "SELECT status FROM appointments WHERE appointment_id = %s", a["appointment_id"])[0]["status"]


def get(env, h, path, role="frontdesk"):
    r = env["client"].get(path, headers=h[role])
    assert r.status_code == 200, r.text
    return r.json()


# ---------- missed visits

def test_a_missed_visit_goes_back_on_the_list_and_can_be_taken_back(env, h):
    came(env, h, -1)
    a = booking(env, h, -1)
    assert run(env)["missed"] == 1 and state(env, a) == "no-show"
    [r] = desk_list(env, h, a["patient_id"])
    assert r["last_status"] == "no-show"
    [x] = get(env, h, "/desk/done")["rows"]
    assert (x["kind"], x["can_undo"], x["patient_id"]) == ("missed", True, a["patient_id"])
    assert env["client"].post(f"/desk/actions/{x['action_id']}/undo", headers=h["frontdesk"]).status_code == 200
    assert state(env, a) == "scheduled" and not desk_list(env, h, a["patient_id"])
    assert a["appointment_id"] in [y["appointment_id"] for y in get(env, h, "/appointments?unresolved=true")]      # a person says what became of it
    assert run(env)["missed"] == 0 and state(env, a) == "scheduled"      # never marked a second time
    assert env["client"].post(f"/desk/actions/{x['action_id']}/undo", headers=h["frontdesk"]).status_code == 409


def test_the_doctors_return_visit_is_the_same_one_before_and_after(env, h):
    pid, _, r = signed_plan(env, h)
    assert env["client"].post(f"/recalls/{r['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=9)).isoformat()}).status_code == 201
    a = owner_rows(env, "SELECT * FROM appointments WHERE recall_id = %s", r["recall_id"])[0]
    owner_rows_do(env, "UPDATE appointments SET starts_at = now() - interval '2 days' WHERE appointment_id = %s", a["appointment_id"])
    owner_rows_do(env, "UPDATE encounters SET date_of_service = current_date - 30 WHERE patient_id = %s", pid)
    came(env, h, -2)
    assert run(env)["missed"] == 1
    assert [x["recall_id"] for x in desk_list(env, h, pid)] == [r["recall_id"]]
    [x] = get(env, h, "/desk/done")["rows"]
    assert env["client"].post(f"/desk/actions/{x['action_id']}/undo", headers=h["frontdesk"]).status_code == 200
    assert owner_rows(env, "SELECT status FROM recalls WHERE recall_id = %s", r["recall_id"]) == [{"status": "scheduled"}]


def test_booked_again_it_cannot_be_taken_back(env, h):
    came(env, h, -1)
    a = booking(env, h, -1)
    run(env)
    [r] = desk_list(env, h, a["patient_id"])
    env["client"].post(f"/recalls/{r['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=9)).isoformat()})
    [x] = get(env, h, "/desk/done")["rows"]
    assert not x["can_undo"] and env["client"].post(f"/desk/actions/{x['action_id']}/undo", headers=h["frontdesk"]).status_code == 409
    assert state(env, a) == "no-show"


@pytest.mark.parametrize("why", ["today", "nobody came", "half the day", "long ago", "seen without the desk", "here since", "another booking that day", "a phone call", "doctor away", "moved", "off"])
def test_left_to_a_person(env, h, why):
    c, days = env["client"], -1
    if why == "today":
        days = 0
    elif why == "long ago":
        days = -9
    a = booking(env, h, days, hour=0 if why == "today" else 10)
    if why != "nobody came":
        came(env, h, days, 1)
    if why == "half the day":
        booking(env, h, days)
    if why in ("seen without the desk", "here since"):
        eid = c.post("/encounters", headers=h["provider"], json={"patient_id": a["patient_id"]}).json()["encounter_id"]
        owner_rows_do(env, "UPDATE encounters SET date_of_service = current_date - %s WHERE encounter_id = %s", 1 if why == "seen without the desk" else 0, eid)
    if why == "another booking that day":
        b = booking(env, h, days, pid=a["patient_id"], hour=15)
        owner_rows_do(env, "UPDATE appointments SET status = 'checked-in' WHERE appointment_id = %s", b["appointment_id"])
    if why == "a phone call":
        assert c.post(f"/patients/{a['patient_id']}/calls", headers=h["frontdesk"], json={"call_id": str(uuid.uuid4()), "said": "eye pain"}).status_code == 201
    if why == "doctor away":
        owner_rows_do(env, "INSERT INTO closures (created_by, clinic_id, from_day, to_day, provider_id) SELECT provider_id, clinic_id, current_date - 1, current_date - 1, provider_id FROM appointments WHERE appointment_id = %s", a["appointment_id"])
    if why == "moved":
        owner_rows_do(env, "UPDATE appointments SET starts_at = now() + interval '5 days' WHERE appointment_id = %s", a["appointment_id"])
    if why == "off":
        assert c.put("/desk/agent", headers=h["admin"], json={"on": False}).json()["on"] is False
    try:
        assert run(env)["missed"] == 0 and state(env, a) == "scheduled"
    finally:
        owner_rows_do(env, "DELETE FROM closures")


# ---------- insurance before the visit

def test_insurance_is_asked_once_before_the_visit(env, h):
    good, bad, none, far = (booking(env, h, 2), booking(env, h, 2, pid=patient(env, h, member="X9")), booking(env, h, 1, pid=patient(env, h, payer=None)), booking(env, h, 9))
    assert run(env)["checked"] == 2 and run(env)["checked"] == 0
    [r] = get(env, h, "/desk/insurance")
    assert r["appointment_id"] == bad["appointment_id"] and r["phone"] == "555-0100"
    done = {x["patient_id"]: x["result"] for x in get(env, h, "/desk/done")["rows"]}
    assert done == {good["patient_id"]: "active", bad["patient_id"]: "inactive"}
    assert none["patient_id"] not in done and far["patient_id"] not in done
    day = {x["appointment_id"]: x for x in get(env, h, f"/appointments?day={dt.date.today() + dt.timedelta(days=2)}")}
    assert day[bad["appointment_id"]]["insurance_active"] is False and day[bad["appointment_id"]]["copay_due"] is None
    # a new card takes the row away at once, and is asked about by itself
    p = get(env, h, f"/patients/{bad['patient_id']}")
    owner_rows_do(env, "UPDATE patients SET insurance_member_id = 'M777' WHERE patient_id = %s", p["patient_id"])
    assert get(env, h, "/desk/insurance") == [] and run(env)["checked"] == 1 and get(env, h, "/desk/insurance") == []


def test_the_patient_knows(env, h):
    a = booking(env, h, 1, pid=patient(env, h, member="X1"))
    run(env)
    assert len(get(env, h, "/desk/insurance")) == 1
    assert env["client"].post(f"/desk/insurance/{a['appointment_id']}/known", headers=h["frontdesk"]).status_code == 200
    assert get(env, h, "/desk/insurance") == [] and run(env)["checked"] == 0
    assert env["client"].post(f"/desk/insurance/{uuid.uuid4()}/known", headers=h["frontdesk"]).status_code == 404


def test_it_stops_when_most_plans_are_not_active(env, h):
    for _ in range(8):
        booking(env, h, 1, pid=patient(env, h, member="X1"))
    assert run(env)["checked"] == desk.ODD
    assert "5 of 5" in get(env, h, "/desk/done")["trouble"] and run(env)["checked"] == 0


def test_the_insurer_does_not_answer(env, h, monkeypatch):
    booking(env, h, 1)
    came(env, h, -1)
    booking(env, h, -1)

    def down(*a):
        raise OSError("no line")
    monkeypatch.setattr(desk, "check_eligibility", down)
    assert run(env) == {"missed": 1, "checked": 0}      # the other work goes on
    d = get(env, h, "/desk/done")
    assert "could not be reached" in d["trouble"] and get(env, h, "/desk/insurance") == []
    monkeypatch.undo()
    assert run(env)["checked"] == 1 and get(env, h, "/desk/done")["trouble"] is None


def test_the_worker_runs_it_and_another_clinic_sees_nothing(env, h):
    booking(env, h, 1)
    assert desk.run_due() == 1 and desk.run_due() == 0      # due again in ten minutes
    others = owner_rows(env, "SELECT count(*) AS n FROM desk_actions WHERE clinic_id <> %s", clinic(env))
    assert others == [{"n": 0}]
    import psycopg
    from app import config, db
    with db.connect(config.DATABASE_URL) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("SELECT * FROM desk_agent_due('1 minute')")


def test_two_workers_at_once_do_everything_once(env, h):
    import threading
    for i in range(6):
        booking(env, h, 1 + i % 3)
    came(env, h, -1, 3)
    missed = [booking(env, h, -1) for _ in range(3)]
    out = []
    ts = [threading.Thread(target=lambda: out.append(run(env))) for _ in range(3)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert sum(x["checked"] for x in out) == 6 and sum(x["missed"] for x in out) == 3
    assert all(len(desk_list(env, h, a["patient_id"])) == 1 for a in missed)


# ---------- what the separate reviewer found

def test_checked_in_and_cancelled_by_the_doctor_did_come(env, h):
    a = booking(env, h, 0, hour=23)
    eid = check_in(env, h, a)
    r = env["client"].post(f"/encounters/{eid}/cancel", headers=h["provider"], json={"reason": "sent to the emergency room"})
    assert r.status_code == 200, r.text
    assert state(env, a) == "scheduled"
    owner_rows_do(env, "UPDATE appointments SET starts_at = starts_at - interval '1 day', created_at = created_at - interval '9 days' WHERE appointment_id = %s", a["appointment_id"])
    owner_rows_do(env, "UPDATE encounters SET date_of_service = date_of_service - 1 WHERE encounter_id = %s", eid)
    came(env, h, -1, 3)
    assert run(env)["missed"] == 0


def other_doctor(env):
    pid = str(uuid.uuid4())
    owner_rows_do(env, "INSERT INTO users (user_id, clinic_id, email, full_name, role, password_hash) SELECT %s, clinic_id, %s, 'Second Doctor', 'provider', password_hash FROM users WHERE email = 'provider@demo.example'", pid, pid + "@demo.example")
    return pid


def test_each_doctors_day_counts_for_itself(env, h):
    ill = other_doctor(env)
    came(env, h, -1, 6)
    theirs = [booking(env, h, -1) for _ in range(5)]
    for a in theirs:
        owner_rows_do(env, "UPDATE appointments SET provider_id = %s WHERE appointment_id = %s", ill, a["appointment_id"])
    assert run(env)["missed"] == 0
    # that doctor saw most of them, but their account is closed now: nobody could have checked the last one in
    for a in theirs[1:]:
        owner_rows_do(env, "UPDATE appointments SET status = 'checked-in' WHERE appointment_id = %s", a["appointment_id"])
    owner_rows_do(env, "UPDATE users SET disabled_at = now() WHERE user_id = %s", ill)
    assert run(env)["missed"] == 0
    owner_rows_do(env, "UPDATE users SET disabled_at = NULL WHERE user_id = %s", ill)
    assert run(env)["missed"] == 1


def test_work_on_an_odd_day_does_not_turn_the_rule_off(env, h):
    came(env, h, -1, 3)
    open_ = [booking(env, h, -1) for _ in range(5)]
    assert run(env)["missed"] == 0
    for a, s in zip(open_, ("no-show", "no-show", "cancelled")):
        assert env["client"].post(f"/appointments/{a['appointment_id']}/status", headers=h["frontdesk"], json={"status": s}).status_code == 200
        assert run(env)["missed"] == 0


def test_a_missed_friday_can_be_taken_back_on_monday(env, h):
    came(env, h, -1)
    a = booking(env, h, -1)
    assert run(env)["missed"] == 1
    owner_rows_do(env, "UPDATE desk_actions SET done_at = done_at - interval '3 days'")
    [x] = get(env, h, "/desk/done")["rows"]
    assert x["can_undo"] and not x["today"]
    assert env["client"].post(f"/desk/actions/{x['action_id']}/undo", headers=h["frontdesk"]).status_code == 200
    assert state(env, a) == "scheduled" and get(env, h, "/desk/done")["rows"] == []


@pytest.mark.parametrize("why", ["came early", "follow-up over", "second chart"])
def test_seen_in_another_way_is_left_to_a_person(env, h, why):
    came(env, h, -1, 3)
    a = booking(env, h, -1)
    if why == "came early":
        eid = env["client"].post("/encounters", headers=h["provider"], json={"patient_id": a["patient_id"]}).json()["encounter_id"]
        owner_rows_do(env, "UPDATE encounters SET date_of_service = current_date - 3 WHERE encounter_id = %s", eid)
    if why == "follow-up over":
        pid, eid, r = signed_plan(env, h)
        owner_rows_do(env, "UPDATE recalls SET status = 'closed', closed_reason = 'seen elsewhere', done_at = now(), done_by = (SELECT user_id FROM users LIMIT 1) WHERE recall_id = %s", r["recall_id"])
        owner_rows_do(env, "UPDATE appointments SET recall_id = %s WHERE appointment_id = %s", r["recall_id"], a["appointment_id"])
    if why == "second chart":
        name = owner_rows(env, "SELECT last_name FROM patients WHERE patient_id = %s", a["patient_id"])[0]["last_name"]
        twin = patient(env, h)
        eid = env["client"].post("/encounters", headers=h["provider"], json={"patient_id": twin}).json()["encounter_id"]
        owner_rows_do(env, "UPDATE patients SET last_name = upper(%s) WHERE patient_id = %s", name, twin)
        owner_rows_do(env, "UPDATE encounters SET date_of_service = current_date - 1 WHERE encounter_id = %s", eid)
    assert run(env)["missed"] == 0 and state(env, a) == "scheduled"


def test_an_inactive_plan_stays_on_the_list_when_the_booking_changes(env, h):
    pid = patient(env, h, member="X1")
    a = booking(env, h, 2, pid=pid)
    assert run(env)["checked"] == 1
    assert env["client"].post(f"/appointments/{a['appointment_id']}/status", headers=h["frontdesk"], json={"status": "cancelled"}).status_code == 200
    b = booking(env, h, 3, pid=pid)
    run(env)
    assert [x["appointment_id"] for x in get(env, h, "/desk/insurance")] == [b["appointment_id"]]
    assert env["client"].post(f"/desk/insurance/{b['appointment_id']}/known", headers=h["frontdesk"]).status_code == 200
    assert get(env, h, "/desk/insurance") == []


def test_one_patient_who_cannot_be_asked_about_holds_up_nobody(env, h, monkeypatch):
    bad, all_ = patient(env, h), [patient(env, h) for _ in range(6)]
    for p in [bad, *all_]:
        booking(env, h, 1, pid=p)
    real = desk.check_eligibility

    def ask(conn, pid):
        if str(pid) == bad:
            raise RuntimeError("no answer")
        return real(conn, pid)
    monkeypatch.setattr(desk, "check_eligibility", ask)
    assert run(env)["checked"] == 6
    assert "1 patient could not be checked" in get(env, h, "/desk/done")["trouble"]


def test_standing_still_is_said(env, h):
    assert get(env, h, "/desk/done")["trouble"] is None and get(env, h, "/desk/done")["ran"] is None
    owner_rows_do(env, "UPDATE clinics SET desk_agent_ran = now() - interval '9 days'")
    assert "has not run since" in get(env, h, "/desk/done")["trouble"]
    assert run(env) is not None and get(env, h, "/desk/done")["trouble"] is None


def test_two_desks_take_one_copay_once(env, h):
    import threading
    a = booking(env, h, 0, hour=23)
    eid = check_in(env, h, a)
    i, out = str(uuid.uuid4()), []
    take = lambda n: out.append(env["client"].post(f"/patients/{a['patient_id']}/payments", headers=h["frontdesk"], json={"payment_id": n, "amount": 40, "method": "cash", "copay_of": eid}).status_code)
    ts = [threading.Thread(target=take, args=(n,)) for n in (i, str(uuid.uuid4()), str(uuid.uuid4()))]
    [t.start() for t in ts], [t.join() for t in ts]
    assert sorted(out) == [201, 409, 409]
    assert owner_rows(env, "SELECT count(*) AS n FROM patient_payments WHERE patient_id = %s", a["patient_id"]) == [{"n": 1}]
    if owner_rows(env, "SELECT 1 FROM patient_payments WHERE payment_id = %s", i):
        take(i)
        assert out[-1] == 201      # the same press again after a lost answer
    other = booking(env, h, 0, hour=22)
    assert env["client"].post(f"/patients/{other['patient_id']}/payments", headers=h["frontdesk"], json={"payment_id": str(uuid.uuid4()), "amount": 40, "method": "cash", "copay_of": eid}).status_code == 409


# ---------- the copay, and check out

def check_in(env, h, a):
    r = env["client"].post(f"/appointments/{a['appointment_id']}/check-in", headers=h["frontdesk"])
    assert r.status_code == 200, r.text
    return r.json()["encounter"]["encounter_id"]


def due(env, h, a, eid):
    row = next(x for x in get(env, h, "/appointments") if x["appointment_id"] == a["appointment_id"])["copay_due"]
    assert row == get(env, h, f"/encounters/{eid}/checkout")["copay_due"]
    return row and float(row)


def pay(env, h, pid, amount, **more):
    i = str(uuid.uuid4())
    assert env["client"].post(f"/patients/{pid}/payments", headers=h["frontdesk"], json={"payment_id": i, "amount": amount, "method": "card", **more}).status_code == 201
    return i


def test_the_copay_is_asked_for_once(env, h):
    a = booking(env, h, 0, hour=23)
    assert next(x for x in get(env, h, "/appointments") if x["appointment_id"] == a["appointment_id"])["copay_due"] is None
    eid = check_in(env, h, a)
    assert due(env, h, a, eid) == 40
    i = pay(env, h, a["patient_id"], 40)
    assert due(env, h, a, eid) is None
    assert env["client"].post(f"/payments/{i}/void", headers=h["frontdesk"], json={"payment_id": str(uuid.uuid4()), "reason": "card declined"}).status_code == 201
    assert due(env, h, a, eid) == 40


@pytest.mark.parametrize("why", ["not active", "second insurer", "paid ahead", "new card", "free visit"])
def test_no_copay_when_nobody_can_be_sure(env, h, why):
    a = booking(env, h, 0, pid=patient(env, h, member="X1" if why == "not active" else "M1"), hour=23)
    if why == "paid ahead":
        i = pay(env, h, a["patient_id"], 15)
        owner_rows_do(env, "UPDATE patient_payments SET taken_at = taken_at - interval '9 days' WHERE payment_id = %s", i)
    eid = check_in(env, h, a)
    if why == "second insurer":
        owner_rows_do(env, "UPDATE patients SET second_payer_id = 'DEMO2', second_member_id = 'S1' WHERE patient_id = %s", a["patient_id"])
    if why == "new card":
        owner_rows_do(env, "UPDATE patients SET insurance_member_id = 'M2' WHERE patient_id = %s", a["patient_id"])
    if why == "free visit":
        owner_rows_do(env, "INSERT INTO billing_claims (clinic_id, encounter_id, total_charges, cpt_codes, icd10_codes) SELECT clinic_id, encounter_id, 0, '[\"99024\"]', '[\"H25.13\"]' FROM encounters WHERE encounter_id = %s", eid)
    assert due(env, h, a, eid) is None


def test_a_copay_beside_an_open_account_is_said_and_not_taken_by_itself(env, h):
    a = booking(env, h, 0, hour=23)
    i = pay(env, h, a["patient_id"], 40)
    owner_rows_do(env, "UPDATE patient_payments SET taken_at = taken_at - interval '30 days' WHERE payment_id = %s", i)
    eid = check_in(env, h, a)
    x = get(env, h, f"/encounters/{eid}/checkout")
    assert x["copay_due"] is None and float(x["copay_open"]) == 40 and float(x["balance"]) == -40
    assert float(next(y for y in get(env, h, "/appointments") if y["appointment_id"] == a["appointment_id"])["copay_open"]) == 40


def test_check_out_names_the_return_visits(env, h):
    pid, eid, r = signed_plan(env, h)
    x = get(env, h, f"/encounters/{eid}/checkout")
    assert [y["recall_id"] for y in x["returns"]] == [r["recall_id"]] and x["returns"][0]["due_on"] == r["due_on"] and x["returns"][0]["provider_id"]
    assert env["client"].post(f"/recalls/{r['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=300)).isoformat()}).status_code == 201
    assert get(env, h, f"/encounters/{eid}/checkout")["returns"] == []


# ---------- random clinics against a second account of what has to happen

def test_random_days(env, h):
    rng = random.Random(int(os.environ.get("SEED", "1")))
    for _ in range(int(os.environ.get("DAYS", "6"))):
        owner_rows_do(env, "DELETE FROM desk_actions"), owner_rows_do(env, "UPDATE appointments SET starts_at = starts_at - interval '400 days' WHERE starts_at > now() - interval '100 days'")
        want, all_ = set(), []
        for d in (-1, -2):
            day = []
            for _ in range(rng.randint(1, 5)):
                a = booking(env, h, d)
                s = rng.choice(["scheduled", "scheduled", "checked-in", "checked-in", "cancelled", "no-show", "left"])
                owner_rows_do(env, "UPDATE appointments SET status = %s WHERE appointment_id = %s", s, a["appointment_id"])
                day.append((a["appointment_id"], s))
            open_ = [i for i, s in day if s == "scheduled"]
            rest = [s for _, s in day if s in ("checked-in", "left")]
            if "checked-in" in rest and 2 * len(rest) >= len(day):
                want |= set(open_)
            all_ += day
        run(env)
        now = {str(r["appointment_id"]): r["status"] for r in owner_rows(env, "SELECT appointment_id, status FROM appointments WHERE appointment_id = ANY(%s::uuid[])", [i for i, _ in all_])}
        assert now == {i: "no-show" if i in want else s for i, s in all_}
