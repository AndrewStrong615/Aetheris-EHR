"""What a visit will cost, told before it, and a balance paid in parts (migration 079). What nobody knows is said, and nobody is called late who is not. Synthetic patients, real PostgreSQL."""
import datetime as dt
import os
import random
import uuid
from decimal import Decimal as D

import psycopg
import pytest

from app import db, estimates, payment_plans as pp
from tests.test_integrity import clean_claim, h, new_visit, owner_rows, queue  # noqa: F401
from tests.test_patient_payments import account, listed, owing, pay  # noqa: F401
from tests.test_claim_corrections import body_of, correct, send
from tests.test_phase1 import env, login, pytestmark  # noqa: F401
from tests.test_statements import due, one, page
from tests.test_unanswered_claims import put as put_claim, remit
from tests.test_writeoffs_self_pay import forgive, void

TODAY = dt.date(2027, 1, 31)


# ---------- the rules, without a database ----------

def facts(**more):
    f = {"patient": {"first_name": "Nora", "last_name": "Testperson", "dob": dt.date(1950, 2, 3), "insurance_payer_id": "DEMO", "insurance_member_id": "M1", "second_payer_id": None}, "clinic": {"name": "Eye Clinic"}, "provider": None, "day": None,
         "prices": {"92004": D(210), "92014": D(165), "67028": D(110), "J0178": D("925.50"), "99024": D(0)}, "names": {"92014": "Comprehensive exam"}, "last": None, "discount": 0, "today": TODAY,
         "check": {"active": True, "plan_name": "P", "copay": D(40), "deductible_remaining": D(250), "coinsurance": 20, "day": TODAY}}
    return {**f, **more}


def test_the_patients_part_is_copay_deductible_and_the_percentage_and_never_more_than_everything():
    s = estimates.sheet(facts(), "follow-up")
    assert (s["total"], s["part"], s["at_least"], s["missing"]) == ("165.00", "165.00", False, [])      # 40 and the rest goes into the deductible
    s = estimates.sheet(facts(), "injection", [{"code": "67028", "units": 1}, {"code": "J0178", "units": 2}])
    assert s["total"] == "1961.00" and [x["amount"] for x in s["steps"]] == ["40.00", "250.00", "334.20"] and s["part"] == "624.20"
    rng = random.Random(4)
    for _ in range(400):
        f = facts(check={**facts()["check"], "copay": rng.choice([None, D(0), D(30), D(900)]), "deductible_remaining": rng.choice([None, D(0), D("99.99"), D(5000)]), "coinsurance": rng.choice([None, 0, 20, 100])})
        s = estimates.sheet(f, "new", [{"code": rng.choice(list(f["prices"])), "units": rng.randint(1, 4)} for _ in range(rng.randint(0, 4))])
        if s["part"] is not None:
            assert 0 <= D(s["part"]) <= D(s["total"]) and sum(D(x["amount"]) for x in s["steps"]) == D(s["part"])
        assert len(s["unknown"]) == [f["check"][k] for k in ("copay", "deductible_remaining", "coinsurance")].count(None) and s["at_least"] >= bool(s["unknown"])


def test_what_nobody_knows_is_said():
    s = estimates.sheet(facts(), "injection")
    assert s["at_least"] and "drug" in s["missing"][0]                                             # an injection without its drug
    s = estimates.sheet(facts(last={"day": "2026-12-01", "lines": [{"code": "67028", "modifiers": ["50"]}, {"code": "J0178", "units": 4}]}), "injection")
    assert s["like"] == "2026-12-01" and s["total"] == "3922.00" and not s["missing"]              # both eyes, as it was billed the last time
    s = estimates.sheet(facts(), "new", [{"code": "92015", "units": 1}])
    assert s["lines"][0]["charge"] is None and s["at_least"] and "price" in s["missing"][0]
    s = estimates.sheet(facts(check=None), "follow-up")
    assert s["part"] is None and s["cover"]["state"] == "unasked"
    none = {**facts()["patient"], "insurance_payer_id": " "}
    s = estimates.sheet(facts(patient=none, check=None, discount=20), "follow-up")
    assert s["cover"]["state"] == "none" and s["part"] == "132.00"
    s = estimates.sheet(facts(check={**facts()["check"], "active": False}), "follow-up")
    assert s["cover"]["state"] == "inactive" and s["part"] == "165.00"
    assert estimates.sheet(facts(), "laser")["part"] is None                                       # nothing on it yet: no "$0"


def test_an_old_answer_about_the_deductible_is_no_answer():
    old = {**facts()["check"], "day": dt.date(2026, 12, 20)}
    for f in (facts(check=old, today=dt.date(2027, 1, 4)), facts(check=old, day=dt.date(2027, 1, 8), today=dt.date(2026, 12, 30)), facts(check={**old, "day": dt.date(2027, 1, 2)}, today=dt.date(2027, 3, 4))):
        s = estimates.sheet(f, "follow-up")
        assert s["at_least"] and "deductible" in s["unknown"][0]                                   # it begins anew in January, and is used up elsewhere, too
    s = estimates.sheet(facts(), "new", [{"code": "99999", "units": 1}])
    assert s["part"] is None and s["steps"] == []                                                  # never "about $0.00" for what has no price


def plan(**more):
    return {"plan_id": "p", "total": D(300), "monthly": D(100), "first_on": dt.date(2027, 1, 31), "visits": ["a", "b"], "agreed_at": "2027-01-15T10:00:00+00:00", "look_again_on": None, "ended_at": None, **more}


def money(amount, day, kind="payment", voids=None, i=[0]):
    i[0] += 1
    return {"payment_id": f"y{i[0]}", "kind": kind, "method": "card", "amount": str(amount), "taken_at": f"{day}T12:00:00+00:00", "voids": voids}


A = [{"encounter_id": "a", "share": "250", "written_off": "0"}, {"encounter_id": "b", "share": "50", "written_off": "0"}]


def test_a_plan_follows_the_account():
    at = lambda day, *ys, visits=A, **more: pp.stand([plan(**more)], visits, list(ys), dt.date.fromisoformat(day))      # noqa: E731
    [x] = at("2027-01-20")
    assert (x["left"], x["late"], x["next"], x["last_day"]) == ("300.00", "0.00", {"day": "2027-01-31", "amount": "100.00"}, "2027-03-31")
    [x] = at("2027-02-28")                                                                         # the 31st of a short month is its last day
    assert (x["late"], x["late_since"], x["next"]["day"]) == ("200.00", "2027-01-31", "2027-03-31") and pp.overdue(x, dt.date(2027, 2, 28))
    [x] = at("2027-02-03")
    assert x["late"] == "100.00" and not pp.overdue(x, dt.date(2027, 2, 3)) and pp.overdue(x, dt.date(2027, 2, 6)) and not pp.overdue({**x, "look_again_on": "2027-02-10"}, dt.date(2027, 2, 6))
    [x] = at("2027-02-03", money(150, "2027-01-31"))
    assert (x["left"], x["late"], x["next"]) == ("150.00", "0.00", {"day": "2027-02-28", "amount": "50.00"})      # paid ahead
    bad = money(100, "2027-01-31")
    [x] = at("2027-02-03", bad, money(-100, "2027-02-02", "void", bad["payment_id"]))
    assert x["late"] == "100.00"
    old = money(40, "2027-01-10")      # a payment of before the plan is taken back: more is left, but nobody is later for it
    [x] = at("2027-02-03", old, money(100, "2027-01-31"), money(-40, "2027-02-02", "void", old["payment_id"]))
    assert (x["left"], x["late"]) == ("200.00", "0.00")
    assert at("2027-09-01", money(300, "2027-01-31")) == [] and at("2027-09-01", visits=[{**A[0], "written_off": "250"}, {**A[1], "written_off": "50"}]) == []      # paid, or forgiven
    given = money(-60, "2027-02-10", "refund")                                                     # money the clinic gives back was not late on the days that are over
    [x] = at("2027-02-12", money(100, "2027-01-31"), given)
    assert (x["left"], x["late"], x["next"]) == ("260.00", "0.00", {"day": "2027-02-28", "amount": "100.00"})
    [x] = at("2027-03-10", money(100, "2027-01-31"), given)
    assert x["late"] == "100.00" and x["late_since"] == "2027-02-28"
    [x] = at("2027-04-10", money(100, "2027-01-31"), visits=[A[0], {**A[1], "sure": False}])         # an insurer decides again: nobody asks for that bill meanwhile
    assert x["waits"] and D(x["left"]) == max(D(A[0]["share"]) - 100, 0) and x["late"] == x["left"]
    [x] = at("2027-04-10", money(100, "2027-01-31"), visits=[A[0], {**A[1], "changed": "2027-04-05T10:00:00+00:00"}])      # decided after the days of the plan: due from the next one on
    assert (x["left"], x["late"], x["next"]) == ("200.00", "0.00", {"day": "2027-04-30", "amount": "100.00"})
    two = pp.stand([plan(visits=["a"], total="200"), plan(visits=["b"], total="100", agreed_at="2027-01-20T10:00:00+00:00")], A, [money(100, "2027-01-31")], dt.date(2027, 2, 10))      # one payment after two charts were joined
    assert sum(D(x["late"]) for x in two) == 50                                                # 100 and 50 were due, 100 came
    later = [*A, {"encounter_id": "c", "share": "80", "written_off": "0"}]
    [x] = at("2027-01-20", visits=later)
    assert x["left"] == "300.00"                                                                   # a later visit is no part of it
    [x] = at("2027-04-01", money(100, "2027-01-31"), money(100, "2027-02-28"), money(100, "2027-03-30"), visits=[A[0], {**A[1], "share": "150"}])
    assert (x["left"], x["late"], x["next"]["day"]) == ("100.00", "0.00", "2027-04-30")            # a bill that grew makes it longer, not late


def test_random_plans_against_a_second_count():
    """The second count walks through the days one after the other, as a person with a calendar would."""
    for seed in range(int(os.environ.get("SEED", 1)), int(os.environ.get("SEED", 1)) + int(os.environ.get("PLANS_N", 400))):
        rng = random.Random(seed)
        start = dt.date(2027, 1, 1) + dt.timedelta(rng.randint(0, 200))
        shares = [D(rng.randint(1, 30000)) / 100 for _ in range(rng.randint(1, 3))]
        total = sum(shares)
        monthly = max(min(D(rng.randint(500, 20000)) / 100, total), D("0.01"), (total / 30).quantize(D("0.01")))
        first = start + dt.timedelta(rng.randint(0, 62))
        p = plan(total=total, monthly=monthly, first_on=first, visits=[str(i) for i in range(len(shares))], agreed_at=f"{start}T10:00:00+00:00")
        days = [(start + dt.timedelta(rng.randint(0, 400)), D(rng.randint(100, 15000)) / 100) for _ in range(rng.randint(0, 6))]
        today = start + dt.timedelta(rng.randint(0, 400))
        ys = [money(x, d) for d, x in days if d <= today]
        got = pp.stand([p], [{"encounter_id": str(i), "share": str(s), "written_off": "0"} for i, s in enumerate(shares)], ys, today)
        paid, asked, d = sum(x for day, x in days if day <= today), D(0), start
        while d <= today:
            last = (d + dt.timedelta(1)).day == 1
            if d >= first and (d.day == first.day or last and d.day < first.day) :
                asked = min(asked + monthly, total)
            d += dt.timedelta(1)
        left = max(total - paid, D(0))
        if not left:
            assert got == [], seed
            continue
        [x] = got
        assert (D(x["left"]), D(x["late"])) == (left, max(asked - paid, D(0))), (seed, x)
        rest = left - D(x["late"])
        assert (x["next"] is None) == (rest == 0) and (not x["next"] or D(x["next"]["amount"]) <= min(monthly, rest) and dt.date.fromisoformat(x["next"]["day"]) > today), (seed, x)
        days_left = pp.schedule(total, monthly, first)
        assert sum(D(y["amount"]) for y in days_left) == total and all(D(y["amount"]) <= monthly for y in days_left)
        now = pp.due_now(got, left)
        assert (now is None and rest == (D(x["next"]["amount"]) if x["next"] else 0)) or D(now["now"]) + D(now["rest"]) == left


# ---------- on the real account ----------

def agree(env, h, pid, monthly="10.00", first=None, who="frontdesk", number=None, balance=None, instead=None):
    return env["client"].post(f"/patients/{pid}/payment-plans", headers=h[who], json={"plan_id": number or str(uuid.uuid4()), "balance": balance or str(account(env, h, pid)["balance"]), "monthly": monthly, "first_on": str(first or dt.date.today()), "instead": [x["plan_id"] for x in account(env, h, pid)["plans"]] if instead is None else instead})


def put(env, pid, sets):
    with psycopg.connect(env["owner"], autocommit=True) as o:
        o.execute(f"UPDATE payment_plans SET {sets} WHERE patient_id = %s AND ended_at IS NULL", (pid,))


def test_a_balance_is_paid_in_parts(env, h, owing):
    pid, _, _ = owing
    c, n = env["client"], str(uuid.uuid4())
    assert agree(env, h, pid, "50.00").status_code == 422 and agree(env, h, pid, "1.00").status_code == 422 and agree(env, h, pid, balance="39.00").status_code == 409 and agree(env, h, pid, first=dt.date.today() - dt.timedelta(1)).status_code == 422
    r = agree(env, h, pid, number=n)
    assert r.status_code == 201 and agree(env, h, pid, number=n).json() == r.json()                # pressed twice: one plan
    [x] = account(env, h, pid)["plans"]
    assert (x["left"], x["late"], x["monthly"]) == ("40.00", "10.00", "10.00") and x["agreed_by"]   # the first one is due today
    assert listed(env, h, pid)["plans"][0]["plan_id"] == n
    late = lambda: [r for r in c.get("/payment-plans/late", headers=h["frontdesk"]).json() if r["patient_id"] == pid]      # noqa: E731
    assert late() == []
    put(env, pid, "first_on = first_on - 20")
    assert late()[0]["late"] == "10.00" and "phone" in late()[0]
    assert c.post(f"/payment-plans/{n}/spoke", headers=h["frontdesk"]).status_code == 200 and late() == []
    put(env, pid, "look_again_on = NULL")
    assert pay(env, h, pid, 10).status_code == 201 and late() == [] and account(env, h, pid)["plans"][0]["left"] == "30.00"
    sheet = c.get(f"/payment-plans/{n}/paper", headers=h["biller"]).json()
    assert [y["amount"] for y in sheet["payments"]] == ["10.00"] * 4 and sheet["total"] == "40.00"
    assert agree(env, h, pid, "15.00", instead=[]).status_code == 409 and agree(env, h, pid, "15.00", number=n).status_code == 409      # another desk's plan, and another wish under an old press
    m = agree(env, h, pid, "15.00").json()["plans"]                                                # another one takes its place
    assert len(m) == 1 and m[0]["total"] == "30.00" and owner_rows(env, "SELECT end_reason FROM payment_plans WHERE plan_id = %s", n)[0]["end_reason"]
    assert c.post(f"/payment-plans/{m[0]['plan_id']}/end", headers=h["biller"], json={"reason": "pays all of it next week"}).status_code == 200 and account(env, h, pid)["plans"] == []
    assert c.post(f"/payment-plans/{m[0]['plan_id']}/end", headers=h["biller"], json={"reason": "again"}).status_code == 409
    agree(env, h, pid, "15.00")
    assert pay(env, h, pid, 30).status_code == 201 and account(env, h, pid)["plans"] == [] and agree(env, h, pid, balance="0").status_code == 422      # paid: over by itself


def test_the_statement_asks_for_the_part_that_is_due(env, h, owing):
    pid, _, _ = owing
    agree(env, h, pid, "10.00", dt.date.today() + dt.timedelta(20))
    s = page(env, h, pid)["page"]
    assert s["ask"] == "40.00" and s["plan"] == {"now": "10.00", "rest": "30.00", "monthly": "10.00", "by": str(dt.date.today() + dt.timedelta(20))}
    assert one(env, h, pid).status_code == 200 and not due(env, h, pid)["due"]
    pay(env, h, pid, 10)
    got = page(env, h, pid)
    assert got["page"]["ask"] == "30.00" and got["page"]["plan"]["rest"] == "20.00" and not got["last"]["too_much"] and got["page"]["replaces"] == []
    pay(env, h, pid, 20)
    assert "plan" not in page(env, h, pid)["page"]                                                 # the last part: all of it


def test_a_bill_under_correction_is_asked_for_by_nobody(env, h, owing, tmp_path):
    """Not by the page, not by the patient list; and nobody agrees on a plan for it. Decided again, it is due from the next day of the plan on."""
    pid, _, claim = owing
    agree(env, h, pid, "20.00")
    put(env, pid, "first_on = first_on - 40, agreed_at = agreed_at - interval '41 days'")
    late = lambda: [x for x in env["client"].get("/payment-plans/late", headers=h["frontdesk"]).json() if x["patient_id"] == pid]      # noqa: E731
    new = correct(env, h, claim["claim_id"], **body_of(claim)).json()
    [x] = account(env, h, pid)["plans"]
    assert late() == [] and x["waits"] and (x["left"], x["late"]) == ("0.00", "0.00")
    got = due(env, h, pid)
    assert got["ask"] == "0.00" and got["on_hold"] == "40.00" and not (page(env, h, pid)["page"] or {}).get("plan")
    r = agree(env, h, pid, "10.00")
    assert r.status_code == 422 and "checked again" in r.json()["detail"]
    send(env, h, new, tmp_path)
    assert remit(env, h, new["claim_id"]).status_code == 200
    put_claim(env, new["claim_id"], "patient_responsibility = 40")
    [x] = account(env, h, pid)["plans"]
    assert late() == [] and not x["waits"] and x["late"] == "0.00" and x["next"]


def test_a_plan_that_ends_makes_a_new_page_due(env, h, owing):
    pid, _, _ = owing
    agree(env, h, pid, "10.00", dt.date.today() + dt.timedelta(20))
    assert one(env, h, pid).status_code == 200 and not due(env, h, pid)["due"]
    n = account(env, h, pid)["plans"][0]["plan_id"]
    assert env["client"].post(f"/payment-plans/{n}/end", headers=h["biller"], json={"reason": "pays all of it"}).status_code == 200
    now = page(env, h, pid)["page"]
    assert due(env, h, pid)["due"] and "plan" not in now and now["ask"] == "40.00"              # the page they hold says that 30 dollars can wait
    assert one(env, h, pid).status_code == 200 and not due(env, h, pid)["due"]


def booked(env, h, pid, **more):
    r = env["client"].post("/appointments?confirm_second=true", headers=h["frontdesk"], json={"patient_id": pid, "starts_at": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(9)).isoformat(), "provider_id": owner_rows(env, "SELECT user_id::text FROM users WHERE role = 'provider' AND clinic_id = (SELECT clinic_id FROM patients WHERE patient_id = %s) AND disabled_at IS NULL LIMIT 1", pid)[0]["user_id"], **more})
    assert r.status_code == 201, r.text
    return r.json()


def test_an_estimate_is_printed_once_and_as_it_stood_on_the_screen(env, h):
    c = env["client"]
    _, pid, _, _ = new_visit(c, h)
    a = booked(env, h, pid, visit_type="follow-up", reason="check")
    look = lambda **b: c.post(f"/patients/{pid}/estimate/look", headers=h["frontdesk"], json={"appointment_id": a["appointment_id"], **b})      # noqa: E731
    c.post(f"/patients/{pid}/eligibility", headers=h["frontdesk"])
    got = look().json()
    s = got["page"]
    assert s["kind"] == "follow-up" and s["on"] and s["cover"]["state"] == "active" and s["part"] and got["given"] == [] and got["choices"]
    n = {"estimate_id": str(uuid.uuid4()), "appointment_id": a["appointment_id"], "version": s["version"]}
    give = lambda b: c.post(f"/patients/{pid}/estimates", headers=h["frontdesk"], json=b)           # noqa: E731
    assert give({**n, "version": "x"}).status_code == 409
    assert give(n).json()["total"] == s["total"] and give(n).status_code == 201 and len(look().json()["given"]) == 1
    # no insurance: the row of the booking says that they have a right to one, until it is printed
    c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_payer_id": "", "insurance_member_id": ""})
    b = booked(env, h, pid, visit_type="new")
    row = lambda: next(x for x in c.get(f"/appointments?day={b['starts_at'][:10]}", headers=h["frontdesk"]).json() if x["appointment_id"] == b["appointment_id"])      # noqa: E731
    assert row()["estimate_due"]
    s = look(appointment_id=b["appointment_id"]).json()["page"]
    assert s["cover"]["state"] == "none" and give({"estimate_id": str(uuid.uuid4()), "appointment_id": b["appointment_id"], "version": s["version"]}).status_code == 201 and not row()["estimate_due"]
    assert look(lines=[]).json()["page"]["part"] is None and look(appointment_id=str(uuid.uuid4())).status_code == 404
    with psycopg.connect(env["owner"], autocommit=True) as o:                                      # moved to another day: the paper they have is not right any more
        o.execute("UPDATE appointments SET starts_at = starts_at + interval '1 day' WHERE appointment_id = %s", (b["appointment_id"],))
    b["starts_at"] = (dt.datetime.fromisoformat(b["starts_at"]) + dt.timedelta(1)).isoformat()
    assert row()["estimate_due"]
    with db.scoped(*login_ids(env, h)) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE cost_estimates SET total = 1")


def login_ids(env, h):
    u = owner_rows(env, "SELECT clinic_id::text, user_id::text FROM users WHERE role = 'frontdesk' LIMIT 1")[0]
    return u["clinic_id"], u["user_id"]
