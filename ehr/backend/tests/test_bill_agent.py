"""The billing agent (app/bill_agent.py, migration 069): what it does by itself, what it must leave to a person, its record and its switch. Synthetic patients, stub clearinghouse, real PostgreSQL."""
import datetime as dt
import os
import random
import uuid

import psycopg
import pytest

from app import bill_agent, clearinghouse, config, db, worker
from tests.test_claim_corrections import approve, body_of, correct, finish
from tests.test_claim_insurer import insure
from tests.test_claim_outbox import claim_row
from tests.test_integrity import CountingHouse, clean_claim, h, owner_rows, queue  # noqa: F401
from tests.test_patient_payments import account
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_second_insurer import seconds, visit, work  # noqa: F401
from tests.test_unanswered_claims import count, listed, remit


def owner_do(env, q, *args):
    with psycopg.connect(env["owner"]) as c:
        c.execute("SET session_replication_role = replica")      # the tests turn back the clock
        c.execute(q, args)


@pytest.fixture(autouse=True)
def clean(env, h):
    """Each test has the clinic's claims for itself: older ones are answered, and long ago."""
    owner_do(env, "DELETE FROM bill_actions")
    owner_do(env, "UPDATE billing_claims SET clearinghouse_status = 'paid', paid_amount = 0, posted_at = now() - interval '9 days', submitted_at = now() - interval '9 days', lease_until = NULL WHERE clearinghouse_status <> 'paid' OR posted_at::date >= current_date")
    owner_do(env, "UPDATE second_claims SET superseded_at = coalesce(superseded_at, now()), posted_at = coalesce(posted_at, now() - interval '9 days')")
    owner_do(env, "UPDATE clinics SET bill_agent = true, bill_agent_ran = NULL, bill_agent_trouble = NULL")


def db_today(env):
    return owner_rows(env, "SELECT current_date AS d")[0]["d"]


def clinic(env):
    return owner_rows(env, "SELECT clinic_id FROM users WHERE email = 'biller@demo.example'")[0]["clinic_id"]


def run(env):
    return bill_agent.run(clinic(env))


def out(env, h, tmp_path, to="accepted", member="M1", days=0):
    """A claim that went out `days` ago, sent with this member number."""
    eid, claim = clean_claim(env, h)
    pid = owner_rows(env, "SELECT patient_id FROM encounters WHERE encounter_id = %s", eid)[0]["patient_id"]
    insure(env, h, pid, "PLAN-A", member)
    finish(env, h, claim, tmp_path, to=to)
    if days:
        owner_do(env, "UPDATE billing_claims SET submitted_at = now() - make_interval(days => %s), last_attempt_at = now() - make_interval(days => %s), created_at = now() - make_interval(days => %s) WHERE claim_id = %s", days, days, days, claim["claim_id"])
        owner_do(env, "UPDATE encounters SET date_of_service = current_date - %s WHERE encounter_id = %s", days, eid)
    return claim["claim_id"], str(pid), eid


def did(env, cid):
    return [(r["kind"], r["result"]) for r in owner_rows(env, "SELECT kind, result FROM bill_actions WHERE claim_id = %s ORDER BY done_at", cid)]


def done(env, h, role="biller"):
    r = env["client"].get("/billing/done", headers=h[role])
    assert r.status_code == 200, r.text
    return r.json()


def answers(monkeypatch, **by):
    """The insurers' answers by claim number; every other claim is not answered."""
    monkeypatch.setattr(clearinghouse.StubClearinghouse, "remit", lambda self, c: by["all"] if "all" in by else by.get(str(c["claim_id"]).replace("-", "_")))


def key(cid):
    return str(cid).replace("-", "_")


paid, denied = (lambda *a, **k: clearinghouse.Remittance("paid", *a, **k)), (lambda code="CO-16", **k: clearinghouse.Remittance("denied", denial_code=code, **k))


# ---------- answers

def test_an_answer_is_recorded_as_the_button_would(env, h, tmp_path):
    """Two equal claims, one read by hand, one by the agent: the same claim, the same account, the same tasks."""
    (a, pa, ea), (b, pb, eb) = out(env, h, tmp_path), out(env, h, tmp_path)
    assert remit(env, h, a).status_code == 200
    assert run(env) == {"answers": 1, "asked": 0, "resent": 0}
    same = ("clearinghouse_status", "paid_amount", "patient_responsibility", "adjustment", "denial_code", "status_detail")
    x, y = claim_row(env, a), claim_row(env, b)
    assert [x[k] for k in same] == [y[k] for k in same] and y["clearinghouse_status"] == "paid"
    assert account(env, h, pa)["balance"] == account(env, h, pb)["balance"]
    tasks = [[(t["kind"], t["title"]) for t in owner_rows(env, "SELECT kind, title FROM tasks WHERE encounter_id = %s ORDER BY 1, 2", e)] for e in (ea, eb)]
    assert tasks[0] == tasks[1]
    assert did(env, a) == [] and did(env, b) == [("answer", "paid")]
    row = done(env, h)["rows"][0]
    assert (row["claim_id"], row["result"], row["amount"], row["today"]) == (b, "paid", str(y["paid_amount"]), True) or float(row["amount"]) == float(y["paid_amount"])
    assert run(env)["answers"] == 0                      # once
    log = owner_rows(env, "SELECT user_id FROM audit_logs WHERE table_name = 'billing_claims' AND record_id = %s AND action = 'UPDATE' ORDER BY log_id DESC LIMIT 1", str(b))
    assert log and log[0]["user_id"] is None             # nobody's name stands on what nobody pressed


def test_no_answer_yet_changes_nothing(env, h, tmp_path):
    cid, _, _ = out(env, h, tmp_path, member="SLOW1")
    before = claim_row(env, cid)
    assert run(env)["answers"] == 0 and claim_row(env, cid) == before and did(env, cid) == []
    assert remit(env, h, cid).status_code == 409          # the button says so as well


def test_a_denial_is_recorded_and_stays_with_a_person(env, h, tmp_path, monkeypatch):
    cid, _, _ = out(env, h, tmp_path)
    answers(monkeypatch, all=denied())
    n = count(env, h)
    assert run(env) == {"answers": 1, "asked": 0, "resent": 0}
    assert claim_row(env, cid)["clearinghouse_status"] == "denied" and listed(env, h, cid)["attention"] and count(env, h) == n + 1
    assert run(env) == {"answers": 0, "asked": 0, "resent": 0} and did(env, cid) == [("answer", "denied")]


@pytest.mark.parametrize("wrong", [(10, 0, 0), (99999, 0, 0), (-5, 0, 0), (0, 0, None), (0, 99999, 0)])
def test_an_answer_whose_sums_are_wrong_is_shown_and_not_recorded(env, h, tmp_path, monkeypatch, wrong):
    cid, _, _ = out(env, h, tmp_path)
    total = float(claim_row(env, cid)["total_charges"])
    answers(monkeypatch, all=paid(wrong[0], wrong[1], total if wrong[2] is None else wrong[2]))
    before = claim_row(env, cid)
    assert run(env)["answers"] == 0 and claim_row(env, cid) == before
    row = listed(env, h, cid)
    assert row["found"].startswith("sum: it ") and row["attention"]
    run(env)
    assert did(env, cid) == [("odd", "sum")]              # said once, and not asked again every ten minutes
    assert remit(env, h, cid).status_code == 200          # a person may record it as it is
    assert listed(env, h, cid)["found"] is None


def test_denied_and_paid_at_once_is_for_a_person(env, h, tmp_path, monkeypatch):
    cid, _, _ = out(env, h, tmp_path)
    answers(monkeypatch, all=clearinghouse.Remittance("denied", 20, denial_code="CO-16"))
    run(env)
    assert did(env, cid) == [("odd", "sum")] and claim_row(env, cid)["clearinghouse_status"] == "accepted"


def test_a_late_answer_to_a_replaced_claim_is_told_as_before(env, h, tmp_path, monkeypatch):
    cid, _, eid = out(env, h, tmp_path, days=40)
    row = claim_row(env, cid)
    new = correct(env, h, cid, **body_of(row, reason="the insurer has no such claim", not_on_file=True))
    assert new.status_code == 201, new.text
    total = float(row["total_charges"])
    answers(monkeypatch, **{key(cid): paid(total / 2, 0, total / 2)})
    assert run(env)["answers"] == 1
    assert [t["title"] for t in owner_rows(env, "SELECT title FROM tasks WHERE encounter_id = %s AND status = 'open' AND role = 'biller' AND title <> 'Approve corrected claim'", eid)] == ["Late answer to a replaced claim: paid"]
    assert approve(env, h, new.json()["claim_id"]).status_code == 409      # it would be a duplicate now


def test_a_wrong_answer_to_a_replaced_claim_becomes_a_task(env, h, tmp_path, monkeypatch):
    cid, _, eid = out(env, h, tmp_path, days=40)
    assert correct(env, h, cid, **body_of(claim_row(env, cid), reason="the insurer has no such claim", not_on_file=True)).status_code == 201
    answers(monkeypatch, **{key(cid): paid(1, 0, 0)})
    run(env), run(env)
    t = owner_rows(env, "SELECT title, detail FROM tasks WHERE encounter_id = %s AND status = 'open' AND role = 'biller' AND title <> 'Approve corrected claim'", eid)
    assert [x["title"] for x in t] == ["Look at an insurer's answer to an older claim"] and "paid $1.00" in t[0]["detail"]


def test_the_second_insurer_is_read_too(env, h, tmp_path, visit, monkeypatch):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="accepted")
    assert run(env)["answers"] == 1
    s = seconds(env, h, eid)[0]
    assert work(claim, s, CountingHouse(tmp_path)) == "accepted"
    left = float(s["first_left"])
    with monkeypatch.context() as m:
        answers(m, all=paid(left + 1))
        run(env)
    s = seconds(env, h, eid)[0]
    assert s["status"] == "accepted" and s["found"].startswith("sum:") and s["attention"]
    owner_do(env, "DELETE FROM bill_actions WHERE kind = 'odd'")
    assert run(env)["answers"] == 1
    s = seconds(env, h, eid)[0]
    assert s["status"] == "paid" and float(s["paid_amount"]) == round(left * 0.8, 2) and [r["second"] for r in done(env, h)["rows"] if r["claim_id"] == claim["claim_id"]] == [True, False]


# ---------- claims without an answer

def test_a_late_claim_is_asked_about_and_looked_at_again_in_two_weeks(env, h, tmp_path):
    cid, _, _ = out(env, h, tmp_path, member="SLOW1", days=31)
    young, _, _ = out(env, h, tmp_path, member="SLOW2", days=29)
    assert listed(env, h, cid)["attention"]
    assert run(env) == {"answers": 0, "asked": 1, "resent": 0}
    row = listed(env, h, cid)
    assert not row["attention"] and "asked by itself: received" in row["status_detail"] and owner_rows(env, "SELECT check_on - current_date AS d FROM billing_claims WHERE claim_id = %s", cid)[0]["d"] == 14
    assert did(env, young) == [] and run(env)["asked"] == 0
    owner_do(env, "UPDATE billing_claims SET check_on = current_date WHERE claim_id = %s", cid)
    owner_do(env, "UPDATE bill_actions SET done_at = done_at - interval '14 days'")
    assert run(env)["asked"] == 1


def test_a_claim_the_insurer_does_not_know_waits_for_a_person(env, h, tmp_path):
    cid, _, _ = out(env, h, tmp_path, member="LOST1", days=31)
    assert run(env)["asked"] == 1 and run(env)["asked"] == 0
    row = listed(env, h, cid)
    assert row["found"] == "unknown" and row["attention"] and row["check_on"] is None
    assert correct(env, h, cid, **body_of(claim_row(env, cid), reason="the insurer has no such claim", not_on_file=True)).status_code == 201


@pytest.mark.parametrize("days, on", [(80, 10), (89, 1)])
def test_near_the_insurers_deadline_it_is_looked_at_in_time(env, h, tmp_path, days, on):
    cid, _, _ = out(env, h, tmp_path, member="SLOW1", days=days)
    run(env)
    assert owner_rows(env, "SELECT check_on - current_date AS d FROM billing_claims WHERE claim_id = %s", cid)[0]["d"] == on


def test_after_ninety_days_a_person_decides(env, h, tmp_path):
    cid, _, _ = out(env, h, tmp_path, member="SLOW1", days=90)
    assert run(env)["asked"] == 0 and listed(env, h, cid)["attention"]


# ---------- refused claims

def refuse(env, cid, why="A7:164"):
    owner_do(env, "UPDATE billing_claims SET clearinghouse_status = 'rejected', ack_277ca = %s, status_detail = 'refused' WHERE claim_id = %s", why, cid)


def again(env, h, cid):
    """Did the agent send it again?"""
    run(env)
    return claim_row(env, cid)["clearinghouse_status"] == "pending"


def test_a_corrected_member_number_sends_the_claim_again_once(env, h, tmp_path):
    cid, pid, _ = out(env, h, tmp_path, to="rejected", member="M1")
    refuse(env, cid)
    assert not again(env, h, cid)                          # the chart still has the number that was refused
    insure(env, h, pid, "PLAN-A", "M2")
    assert again(env, h, cid) and did(env, cid) == [("resent", "sent")]
    assert worker.process(clinic(env), cid, CountingHouse(tmp_path, clearinghouse.Result("rejected", "R2", "no", ack_277ca="A7:164"))) == "rejected"
    insure(env, h, pid, "PLAN-A", "M3")
    assert not again(env, h, cid)                          # a second time is for a person


@pytest.mark.parametrize("what", ["other reason", "other insurer", "inactive", "closed", "only spelled differently"])
def test_other_refusals_stay_with_a_person(env, h, tmp_path, what):
    cid, pid, _ = out(env, h, tmp_path, to="rejected", member="M1")
    refuse(env, cid, "A7:453" if what == "other reason" else "A7:164")
    insure(env, h, pid, "PLAN-B" if what == "other insurer" else "PLAN-A", {"inactive": "X9", "only spelled differently": " m1 "}.get(what, "M2"))
    if what == "closed":
        assert env["client"].post(f"/claims/{cid}/close", headers=h["biller"], json={"reason": "not worth it"}).status_code == 200
    assert not again(env, h, cid) and did(env, cid) == []


def test_one_reason_behind_most_of_a_day_stops_sending_and_says_so(env, h, tmp_path):
    cids = [out(env, h, tmp_path, to="rejected", member="M1") for _ in range(5)]
    for cid, pid, _ in cids:
        refuse(env, cid)
        insure(env, h, pid, "PLAN-A", "M2")
    assert run(env)["resent"] == 0
    d = done(env, h)
    assert d["trouble"].startswith("5 of today's 5 answers say no for the same reason (refused A7:164).")
    owner_do(env, "UPDATE billing_claims SET submitted_at = now() - interval '1 day' WHERE claim_id = ANY(%s)", [c for c, _, _ in cids])
    assert run(env)["resent"] == 5 and done(env, h)["trouble"] is None


# ---------- the line, the switch, the record

def test_no_line_to_the_insurers_is_said_and_forgotten(env, h, tmp_path, monkeypatch):
    cids = [out(env, h, tmp_path)[0] for _ in range(6)]
    with monkeypatch.context() as m:
        m.setattr(clearinghouse.StubClearinghouse, "remit", lambda *a: 1 / 0)
        assert run(env)["answers"] == 0
        assert done(env, h)["trouble"].startswith("The insurers could not be reached") and all(claim_row(env, c)["clearinghouse_status"] == "accepted" for c in cids)
    assert run(env)["answers"] == 6 and done(env, h)["trouble"] is None


def test_one_bad_claim_does_not_stop_the_others(env, h, tmp_path, monkeypatch):
    cids = [out(env, h, tmp_path)[0] for _ in range(4)]
    real = clearinghouse.StubClearinghouse.remit
    monkeypatch.setattr(clearinghouse.StubClearinghouse, "remit", lambda self, c: 1 / 0 if str(c["claim_id"]) == str(cids[0]) else real(self, c))
    assert run(env)["answers"] == 3 and done(env, h)["trouble"] is None


def test_the_switch_and_who_may_press_it(env, h, tmp_path):
    cid, _, _ = out(env, h, tmp_path)
    c = env["client"]
    assert c.put("/billing/agent", headers=h["biller"], json={"on": False}).status_code == 403
    assert c.put("/billing/agent", headers=h["admin"], json={"on": False}).json()["on"] is False
    assert run(env)["answers"] == 0 and claim_row(env, cid)["clearinghouse_status"] == "accepted" and done(env, h)["on"] is False
    assert remit(env, h, cid).status_code == 200          # by hand as before
    assert c.put("/billing/agent", headers=h["admin"], json={"on": True}).json()["on"] is True


def test_standing_still_is_said(env, h):
    run(env)
    assert done(env, h)["trouble"] is None
    owner_do(env, "UPDATE clinics SET bill_agent_ran = now() - interval '2 hours'")
    assert done(env, h)["trouble"].startswith("The agent has not run since ")


def test_two_workers_run_it_once(env, h, tmp_path):
    cid, _, _ = out(env, h, tmp_path)
    assert bill_agent.run(clinic(env), every=bill_agent.EVERY)["answers"] == 1
    b, _, _ = out(env, h, tmp_path)
    assert bill_agent.run(clinic(env), every=bill_agent.EVERY)["answers"] == 0 and run(env)["answers"] == 1


def test_only_the_worker_asks_which_clinics_are_due(env, h):
    with db.connect(config.DATABASE_URL) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("SELECT * FROM bill_agent_due('1 minute')")


def test_run_due_is_what_the_worker_calls(env, h, tmp_path):
    cid, _, _ = out(env, h, tmp_path)
    assert bill_agent.run_due() >= 1 and claim_row(env, cid)["clearinghouse_status"] == "paid"
    assert bill_agent.run_due() == 0


# ---------- what the reviewer of 2027-01-01 found

def titles(env, eid):
    return [t["title"] for t in owner_rows(env, "SELECT title FROM tasks WHERE encounter_id = %s AND status = 'open' ORDER BY created_at", eid)]


@pytest.mark.parametrize("why", ["A3:54 duplicate of a claim for this member already on file", "A7:562 billing NPI not valid for insured's plan", "A7:116 visit before the member's coverage began", "A7:187 subscriber ok; date of service wrong", "A7:1640"])
def test_only_the_code_for_the_member_number_sends_again(env, h, tmp_path, why):
    cid, pid, _ = out(env, h, tmp_path, to="rejected", member="M1")
    refuse(env, cid, why)
    insure(env, h, pid, "PLAN-A", "M2")
    assert not again(env, h, cid)


@pytest.mark.parametrize("what", ["every claim is looked at", "another question is open", "a visit of last year"])
def test_sending_again_waits_for_a_person(env, h, tmp_path, what):
    cid, pid, eid = out(env, h, tmp_path, to="rejected", member="M1")
    refuse(env, cid)
    insure(env, h, pid, "PLAN-A", "M2")
    if what == "every claim is looked at":
        owner_do(env, "UPDATE clinics SET auto_submit_clean_claims = false")
    elif what == "another question is open":
        owner_do(env, "INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, role) SELECT clinic_id, patient_id, encounter_id, 'claim-rejected', 'Whose visit is this claim for?', 'biller' FROM encounters WHERE encounter_id = %s", eid)
    else:
        owner_do(env, "UPDATE encounters SET date_of_service = date_trunc('year', current_date)::date - 1 WHERE encounter_id = %s", eid)
    try:
        assert not again(env, h, cid) and listed(env, h, cid)["attention"]
    finally:
        owner_do(env, "UPDATE clinics SET auto_submit_clean_claims = true")
    if what == "another question is open":
        assert "Whose visit is this claim for?" in titles(env, eid)


def test_no_such_claim_is_over_once_somebody_has_asked_them(env, h, tmp_path):
    cid, _, _ = out(env, h, tmp_path, member="LOST1", days=31)
    run(env)
    on = (db_today(env) + dt.timedelta(days=10)).isoformat()
    assert env["client"].post(f"/claims/{cid}/still-waiting", headers=h["biller"], json={"note": "phoned, they have it: number 4711", "check_on": on}).status_code == 200
    assert listed(env, h, cid)["found"] is None and not listed(env, h, cid)["attention"]
    owner_do(env, "UPDATE bill_actions SET done_at = done_at - interval '10 days'")      # the day has come
    owner_do(env, "UPDATE billing_claims SET check_on = current_date, last_attempt_at = last_attempt_at - interval '10 days', submitted_at = submitted_at - interval '10 days' WHERE claim_id = %s", cid)
    assert listed(env, h, cid)["found"] is None and run(env)["asked"] == 1      # it is asked anew, and only that answer counts
    assert listed(env, h, cid)["found"] == "unknown"


def test_an_answer_that_cannot_be_stored_is_not_put_off(env, h, tmp_path, monkeypatch):
    cid, _, _ = out(env, h, tmp_path, days=31)
    out(env, h, tmp_path)
    real = clearinghouse.StubClearinghouse.remit
    monkeypatch.setattr(clearinghouse.StubClearinghouse, "remit", lambda self, c: 1 / 0 if str(c["claim_id"]) == str(cid) else real(self, c))
    assert run(env) == {"answers": 1, "asked": 0, "resent": 0}
    assert listed(env, h, cid)["attention"] and claim_row(env, cid)["check_on"] is None


def test_a_small_clinic_hears_that_the_line_is_down(env, h, tmp_path, monkeypatch):
    out(env, h, tmp_path), out(env, h, tmp_path)
    with monkeypatch.context() as m:
        m.setattr(clearinghouse.StubClearinghouse, "remit", lambda *a: 1 / 0)
        run(env)
        assert done(env, h)["trouble"].startswith("The insurers could not be reached")
    run(env)
    assert done(env, h)["trouble"] is None


def test_the_second_insurer_pays_after_the_patient_was_billed(env, h, tmp_path, visit):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    s = seconds(env, h, eid)[0]
    work(claim, s, CountingHouse(tmp_path))
    owner_do(env, "UPDATE second_claims SET sent_at = now() - interval '31 days' WHERE second_id = %s", s["second_id"])
    assert env["client"].post(f"/second-claims/{s['second_id']}/close", headers=h["biller"], json={"reason": "they never answer", "patient_owes": str(s["first_left"])}).status_code == 200
    assert run(env)["answers"] == 1
    assert "The second insurer paid after the patient was billed" in titles(env, eid)


def test_a_wrong_answer_about_an_outdated_second_claim_becomes_a_task(env, h, tmp_path, visit, monkeypatch):
    pid, eid, claim = visit
    finish(env, h, claim, tmp_path, to="paid")
    work(claim, seconds(env, h, eid)[0], CountingHouse(tmp_path))
    v = env["client"].post(f"/claims/{claim['claim_id']}/void", headers=h["biller"], json={"reason": "wrong patient"})
    assert v.status_code == 201, v.text
    assert approve(env, h, v.json()["claim_id"]).status_code == 200
    finish(env, h, v.json(), tmp_path, to="accepted")
    assert remit(env, h, v.json()["claim_id"]).status_code == 200
    answers(monkeypatch, all=paid(1000))
    run(env), run(env)
    assert titles(env, eid).count("Look at an insurer's answer to an older claim") == 1


def test_ninety_days_count_from_the_visit(env, h, tmp_path):
    cid, _, eid = out(env, h, tmp_path, member="SLOW1", days=31)
    owner_do(env, "UPDATE encounters SET date_of_service = current_date - 200 WHERE encounter_id = %s", eid)
    assert run(env)["asked"] == 0 and listed(env, h, cid)["attention"]


def test_a_claim_taken_back_with_money_in_it_is_shown(env, h, tmp_path, monkeypatch):
    cid, _, _ = out(env, h, tmp_path)
    remit(env, h, cid)
    v = env["client"].post(f"/claims/{cid}/void", headers=h["biller"], json={"reason": "wrong patient"}).json()
    assert approve(env, h, v["claim_id"]).status_code == 200
    finish(env, h, v, tmp_path, to="accepted")
    with monkeypatch.context() as m:
        answers(m, all=paid(50, 20, 0))
        run(env)
    assert listed(env, h, v["claim_id"])["found"].startswith("sum: it should take the payment back") and did(env, v["claim_id"]) == [("odd", "sum")]


def test_switched_off_in_the_middle_it_stops(env, h, tmp_path, monkeypatch):
    for _ in range(4):
        out(env, h, tmp_path)
    real, n = clearinghouse.StubClearinghouse.remit, []

    def first_then_off(self, c):
        if not n:
            assert env["client"].put("/billing/agent", headers=h["admin"], json={"on": False}).status_code == 200
        n.append(1)
        return real(self, c)
    monkeypatch.setattr(clearinghouse.StubClearinghouse, "remit", first_then_off)
    assert run(env)["answers"] == 1


def test_the_record_follows_the_visit_when_charts_are_separated(env, h, tmp_path):
    cid, pid, eid = out(env, h, tmp_path)
    run(env)
    other = env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Zoe", "last_name": "Elsewhere" + uuid.uuid4().hex[:6], "dob": "1971-02-03"}).json()["patient_id"]
    owner_do(env, "UPDATE bill_actions SET patient_id = %s WHERE claim_id = %s", other, cid)
    assert [r["patient_id"] for r in done(env, h)["rows"] if r["claim_id"] == cid] == [pid]


# ---------- any order of steps

@pytest.mark.parametrize("round_", range(int(os.environ.get("ROUNDS", 6))))
def test_random_days_give_what_a_person_would_have_got(env, h, tmp_path, monkeypatch, round_):
    """Random claims and random answers; a second account says what must stand in each claim afterwards. The agent runs at random moments, several times."""
    rnd = random.Random(int(os.environ.get("SEED", 1)) * 1000 + round_)
    want, say, cids = {}, {}, []
    for _ in range(7):
        kind, days = rnd.choice(["paid", "denied", "silent", "lost", "odd", "refused", "fixed"]), rnd.choice([0, 5, 29, 30, 45, 89, 90, 120])
        cid, pid, _ = out(env, h, tmp_path, to="rejected" if kind in ("refused", "fixed") else "accepted", member={"lost": "LOST", "silent": "SLOW"}.get(kind, "M1"), days=days)
        total = float(claim_row(env, cid)["total_charges"])
        late = 30 <= days
        if kind == "paid":
            p = round(rnd.uniform(1, total), 2)
            left = round(rnd.uniform(0, total - p), 2)
            say[key(cid)], want[cid] = paid(p, left, round(total - p - left, 2)), ("paid", p, False)
        elif kind == "denied":
            say[key(cid)], want[cid] = denied(rnd.choice(["CO-16", "CO-197", "CO-29", "CO-97"])), ("denied", 0, True)
        elif kind == "odd":
            say[key(cid)], want[cid] = paid(round(total / 2, 2), 0, round(total / 2 - rnd.choice([1, 0.5, 7]), 2)), ("accepted", None, True)
        elif kind in ("silent", "lost"):
            want[cid] = ("accepted", None, late and (kind == "lost" or days >= 90))
        else:
            refuse(env, cid)
            if kind == "fixed":
                insure(env, h, pid, "PLAN-A", "M2")
            want[cid] = ("pending", None, False) if kind == "fixed" and (db_today(env) - dt.timedelta(days=days)).year == db_today(env).year else ("rejected", None, True)
        cids.append(cid)
        if rnd.random() < .3:
            answers(monkeypatch, **say)
            run(env)
    answers(monkeypatch, **say)
    for _ in range(rnd.choice([1, 2, 4])):
        run(env)
    for cid in cids:
        row = listed(env, h, cid)
        status, amount, needs = want[cid]
        assert (row["clearinghouse_status"], row["attention"]) == (status, needs), (round_, row)
        assert amount is None or float(row["paid_amount"] or 0) == amount
    each = [k for cid in cids for k in [did(env, cid)]]
    assert all(len(x) <= 1 for x in each), each           # nothing twice
