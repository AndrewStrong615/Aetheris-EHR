"""The clinic's numbers (app/owner.py): random clinics whose truth is written down while their story is made up here, step by step, against what the page is told; and every number against its own
list. CLINICS=n and SEED=n run others. Synthetic patients, real PostgreSQL."""
import collections
import datetime as dt
import os
import random
import uuid
from decimal import Decimal

import psycopg
import pytest

from tests.test_integrity import h, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

OUT = ["pending", "queued", "submitted", "accepted"]
STUCK = {"review": "Claim not sent", "rejected": "Claim not accepted", "error": "Not sure the claim arrived", "denied": "Claim refused"}


def story(r, today, cid, me):
    """Rows of one clinic, and what is true of it: a list per kind of (month or age, doctor, payer, why, since, amount)."""
    rows, truth = collections.defaultdict(list), collections.defaultdict(list)
    day = lambda back: today - dt.timedelta(days=back)      # noqa: E731
    at = lambda d, hour=12: dt.datetime.combine(d, dt.time(hour, r.randrange(60)), dt.UTC)      # noqa: E731
    month, age = (lambda d: f"{d:%Y-%m}"), (lambda d: min(3, max(0, ((today - d).days - 1) // 30)))
    doctors = [uuid.uuid4(), uuid.uuid4()]
    for n, u in enumerate(doctors):
        rows["users"].append(dict(user_id=u, clinic_id=cid, email=f"{u.hex}@x.example", full_name=f"Dr. {n}", role="provider"))
    answered, came = collections.Counter(), collections.Counter()
    for n in range(r.randrange(3, 14)):
        pid = uuid.uuid4()
        rows["patients"].append(dict(patient_id=pid, clinic_id=cid, first_name="Ann", last_name=f"Gray{n}", dob=dt.date(1950, 1, 1), insurance_payer_id="CHART-PAYER"))
        visits = sorted({r.choice([0, 1, 29, 30, 31, 45, 60, 61, 89, 90, 91, 200, 360, 395, 500]) for _ in range(r.randrange(1, 4))}, reverse=True)
        for k, back in enumerate(visits):
            d, doc, eid, state = day(back), r.choice(doctors), uuid.uuid4(), r.choice(["signed"] * 7 + ["queued", "cancelled"])
            rows["encounters"].append(dict(encounter_id=eid, clinic_id=cid, patient_id=pid, provider_id=doc, date_of_service=d, status=state, created_at=at(d, 9), intake_done_at=at(d, 10), signed_at=at(d) if state == "signed" else None,
                                           physician_seconds=r.choice([None, 30, 59, 60, 90]) if state == "signed" else None, uncertain_count=r.choice([0, 2]), **(dict(cancelled_at=at(d), cancelled_by=me, cancel_reason="by mistake") if state == "cancelled" else dict(cancelled_at=None, cancelled_by=None, cancel_reason=None))))
            if state != "cancelled":
                before = any(e["patient_id"] == pid and e["status"] != "cancelled" and e["date_of_service"] < d for e in rows["encounters"])
                truth["visits"].append((month(d), str(doc), None, "Seen here before" if before else "First visit here", None, 0))
            if state == "queued" and d < today:
                truth["unbilled"].append((age(d), str(doc), None, "Visit not signed", None, 0))
            if state != "signed":
                continue
            # the claim's story: each step is a new version that replaces the one before
            when, stood, numbers, refused, versions, free, cancelled = d, {}, [], [], [], "1", set()
            while True:
                family = len(stood) if free == "1" else numbers[-1][1]      # an original claim brings money of its own; 7 and 8 change what their family has brought
                stood.setdefault(family, Decimal(0))
                later = when + dt.timedelta(days=r.choice([1, 20, 40]))
                answer = r.choice(["paid", "paid", "denied", "review"]) if later <= today else "open"
                payer = r.choice(["ACME", "BLUE", None])
                v = dict(claim_id=uuid.uuid4(), clinic_id=cid, encounter_id=eid, total_charges=Decimal(r.randrange(50, 900)), clearinghouse_status=answer, created_at=at(when, 13), payer_id=payer, member_id="1" if payer else None, frequency_code=free,
                         original_ref=numbers[-1][0] if free != "1" else None, superseded_at=None, closed_at=None, closed_by=None, closed_reason=None, self_pay_amount=None, posted_at=None, paid_amount=None, patient_responsibility=None, denial_code=None,
                         payer_claim_number=None, lease_until=None, review_reasons="[]", to_do="[]", approved_by=None,
                         **(dict(replaces_claim_id=versions[-1]["claim_id"], correction_reason="wrong code", corrected_by=me) if versions else dict(replaces_claim_id=None, correction_reason=None, corrected_by=None)))
                if versions:
                    versions[-1]["superseded_at"] = at(when, 13)
                versions.append(v)
                name = payer or "CHART-PAYER"
                if answer == "paid":
                    v.update(posted_at=at(later), paid_amount=Decimal(0) if free == "8" else Decimal(r.randrange(0, 500)), patient_responsibility=Decimal(0) if free == "8" else Decimal(r.choice([0, 40])), payer_claim_number=uuid.uuid4().hex)
                    if v["paid_amount"] != stood[family]:
                        truth["money"].append((month(later), str(doc), name, None, None, v["paid_amount"] - stood[family]))
                    stood[family] = v["paid_amount"]
                    if free == "8":
                        cancelled.add(family)
                    else:
                        numbers.append((v["payer_claim_number"], family))
                        answered[month(later)] += 1
                elif answer == "denied":
                    v.update(posted_at=at(later), denial_code=r.choice(["CO-197", "CO-50", None]))
                    if free != "8":
                        refused.append((len(versions), month(later), str(doc), name, v["denial_code"] or "", v["total_charges"]))
                        answered[month(later)] += 1
                v["family"] = family
                if answer in ("paid", "denied") and len(versions) < 6 and r.random() < .6:
                    # the insurer's newest number that still stands is named, or the claim goes out as a new one (taken back before, or another insurer)
                    open_ = [x for x in numbers if x[1] not in cancelled]
                    when, free = later, ("8" if r.random() < .4 else "7") if open_ and r.random() < .8 else "1"
                    numbers = [x for x in numbers if x not in open_] + open_
                    continue
                break
            live = versions[-1]
            counts = [n for n, v in enumerate(versions, 1) if v["clearinghouse_status"] == "paid" and v["frequency_code"] != "8" and v["family"] not in cancelled]
            decided, named = bool(counts), live["payer_id"] or "CHART-PAYER"
            since = {"open": "Sent again", "denied": "Still refused", "review": "Being corrected", "paid": "Taken back" if live["frequency_code"] == "8" else "Paid since"}[live["clearinghouse_status"]]
            if live["clearinghouse_status"] == "open":
                live["clearinghouse_status"] = r.choice(OUT)
                if not decided and live["frequency_code"] != "8":
                    truth["waiting"].append((age(d), str(doc), named, None, None, live["total_charges"]))
            elif live["clearinghouse_status"] in ("review", "denied"):
                if live["clearinghouse_status"] == "review":
                    live["clearinghouse_status"] = r.choice(["review", "rejected", "error"])
                if r.random() < .3:      # ended by a person
                    live.update(closed_at=at(today, 0), closed_by=me, closed_reason="not worth it")
                    since = "Given up"
                elif decided or live["frequency_code"] == "8":
                    truth["unbilled"].append((age(d), str(doc), named, "Correction not finished", None, 0))
                else:
                    truth["unbilled"].append((age(d), str(doc), named, STUCK[live["clearinghouse_status"]], None, live["total_charges"]))
            for v in versions:
                v.pop("family")
            truth["refused"] += [(m, a, b, c, "Paid since" if counts and counts[-1] > n else since, x) for n, m, a, b, c, x in refused]
            rows["billing_claims"] += versions
            # the second insurer, behind a claim that was paid and never touched again
            if decided and len(versions) == 1 and live["patient_responsibility"] and r.random() < .5:
                first, tries, had, number, mine, brought = live["posted_at"].date(), r.choice([1, 1, 2]), Decimal(0), None, [], []
                for t in range(tries):
                    then, names = first + dt.timedelta(days=3 * (t + 1)), number if r.random() < .5 else None      # named: the first answer is changed by the difference; else both payments came in
                    s = r.choice(["paid", "denied", "submitted", "forwarded", "review", "error"]) if t == tries - 1 else r.choice(["paid", "denied"])
                    if then > today:
                        s = "submitted"
                    row = dict(second_id=uuid.uuid4(), clinic_id=cid, encounter_id=eid, claim_id=live["claim_id"], payer_id="SECOND", status=s, sent_at=at(first), created_at=at(first + dt.timedelta(days=3 * t), 14), superseded_at=at(then, 15) if t < tries - 1 and then <= today else None,
                               posted_at=at(then) if s in ("paid", "denied") else None, paid_amount=Decimal(t * 5 + 10) if s == "paid" else None, patient_responsibility=Decimal(0) if s == "paid" else None, denial_code="CO-97" if s == "denied" else None, closed_at=None,
                               original_ref=names, payer_claim_number=uuid.uuid4().hex if s == "paid" else None)
                    mine.append(row)
                    if s == "paid":
                        brought.append((month(then), str(doc), "SECOND", "as the second insurer", row["paid_amount"] - (had if names else 0)))
                        had, number = row["paid_amount"], row["payer_claim_number"]
                    if s not in ("paid", "denied"):
                        break
                last, by_hand = mine[-1], False
                if last["status"] in ("paid", "denied") and r.random() < .4:      # settled by a person, as second_claims.close
                    by_hand = True
                    if last["status"] == "paid":
                        last["superseded_at"] = at(today, 0)
                        mine.append({**last, "second_id": uuid.uuid4(), "status": "closed", "created_at": at(today, 23), "superseded_at": None, "closed_at": at(today, 23), "posted_at": None, "paid_amount": None, "payer_claim_number": None, "patient_responsibility": Decimal(40)})
                    else:
                        last.update(status="closed", closed_at=at(today, 23), patient_responsibility=Decimal(40))
                end = {"paid": "Paid since", "denied": "Still refused", "closed": "Settled by hand", "review": "Being corrected", "error": "Being corrected"}.get(mine[-1]["status"], "Sent again")
                truth["money"] += [(m, a, b, c, "settled by hand since" if by_hand else None, x) for m, a, b, c, x in brought]
                for row in mine:
                    if row["posted_at"]:
                        answered[month(row["posted_at"])] += 1
                        if row["denial_code"]:
                            truth["refused"].append((month(row["posted_at"]), str(doc), "SECOND", "CO-97", end, 40))
                if mine[-1]["status"] in STUCK:
                    truth["unbilled"].append((age(d), str(doc), "SECOND", STUCK[mine[-1]["status"]], "as the second insurer", 40))
                elif mine[-1]["status"] in ("submitted", "forwarded"):
                    truth["waiting"].append((age(d), str(doc), "SECOND", "as the second insurer", None, 40))
                rows["second_claims"] += mine
        for _ in range(r.randrange(3)):
            d, m = day(r.choice([0, 1, 31, 100, 500])), r.choice(["cash", "card", "check"])
            one, x = uuid.uuid4(), Decimal(r.randrange(5, 80))
            rows["patient_payments"].append(dict(payment_id=one, clinic_id=cid, patient_id=pid, kind="payment", amount=x, method=m, taken_by=me, taken_at=at(d), note=None, voids=None))
            truth["money"].append((month(d), None, "Patients", m, None, x))
            back = r.random()
            if back < .3:
                kind = "void" if back < .15 else "refund"
                rows["patient_payments"].append(dict(payment_id=uuid.uuid4(), clinic_id=cid, patient_id=pid, kind=kind, amount=-x, method=m, taken_by=me, taken_at=at(d), note="paid twice", voids=one if kind == "void" else None))
                truth["money"].append((month(d), None, "Patients", m, "entered by mistake" if kind == "void" else "given back", -x))
        booked = [(at(day(r.choice([1, 2, 30, 33, 95, 300, -3, -20])), 11), r.choice(["no-show", "left", "checked-in", "cancelled", "scheduled"]), r.choice(doctors)) for _ in range(r.randrange(4))]
        for starts, s, doc in booked:
            d = starts.date()
            rows["appointments"].append(dict(appointment_id=uuid.uuid4(), clinic_id=cid, patient_id=pid, provider_id=doc, starts_at=starts, status=s))
            if s in ("no-show", "left"):
                mine = [e for e in rows["encounters"] if e["patient_id"] == pid and e["status"] == "signed" and e["date_of_service"] >= d]
                again = mine or [1 for o, t, _ in booked if o > starts and (t == "checked-in" or t == "scheduled" and o.date() >= today)]
                truth["missed"].append((month(d), str(doc), None, "Booked or seen again" if again else "Not booked again", "did not come" if s == "no-show" else "left before being seen", 0))
            if s in ("no-show", "left", "checked-in"):
                came[month(d)] += 1
    return rows, truth, answered, came


def insert(env, rows):
    with psycopg.connect(env["owner"]) as c:
        c.execute("SET session_replication_role = replica")
        for t in ("users", "patients", "encounters", "billing_claims", "second_claims", "patient_payments", "appointments"):
            for row in rows[t]:
                c.execute(f"INSERT INTO {t} ({', '.join(row)}) VALUES ({', '.join('%s' for _ in row)})", list(row.values()))


WHAT = ("doctor", "payer", "why", "since")


def test_random_clinics_against_their_own_story(env, h):  # noqa: F811
    c, [[cid, me]] = env["client"], [list(r.values()) if isinstance(r, dict) else list(r) for r in owner_rows(env, "SELECT clinic_id, user_id FROM users WHERE email = 'admin@demo.example'")]
    seed = int(os.environ.get("SEED", random.randrange(10**6)))
    for n in range(int(os.environ.get("CLINICS", 25))):
        r = random.Random(seed + n)
        with psycopg.connect(env["owner"]) as x:
            x.execute("SET session_replication_role = replica")
            for t in ("billing_claims", "second_claims", "patient_payments", "appointments", "encounters", "patients"):
                x.execute(f"DELETE FROM {t}")
            today = x.execute("SELECT current_date").fetchone()[0]
        rows, truth, answered, came = story(r, today, cid, me)
        insert(env, rows)
        got = c.get("/reports/owner", headers=h["admin"])
        assert got.status_code == 200, got.text
        got, tell = got.json(), f"SEED={seed + n} CLINICS=1"
        assert len(got["months"]) == 13 and got["months"][-1] == f"{today:%Y-%m}" and got["months"][0] == f"{today.year - 1}-{today:%m}"
        for kind in ("money", "refused", "visits", "missed", "waiting", "unbilled"):
            want = collections.defaultdict(lambda: [0, Decimal(0)])
            for when, *what, amount in truth[kind]:
                if isinstance(when, int) or when >= got["months"][0]:
                    want[(when, *what)][0] += 1
                    want[(when, *what)][1] += Decimal(amount)
            have = {(g["month"] if g["age"] is None else g["age"], *(g[w] for w in WHAT)): [g["n"], Decimal(str(g["amount"]))] for g in got["groups"] if g["kind"] == kind}
            assert have == dict(want), (kind, tell)
        assert got["of"]["answered"] == {m: k for m, k in answered.items() if m >= got["months"][0]}, tell
        assert got["of"]["booked"] == {m: k for m, k in came.items() if m >= got["months"][0]}, tell
        owing = [b for b in c.get("/balances", headers=h["admin"]).json() if float(b["balance"]) > 0]      # what the Balances page says
        mine = [g for g in got["groups"] if g["kind"] == "owed"]
        assert sum(g["n"] for g in mine) == len(owing) and sum(Decimal(str(g["amount"])) for g in mine) == sum((Decimal(str(b["balance"])) for b in owing), Decimal(0)), tell
        # every number and its own list: a few groups, each asked for by one of its words
        for g in r.sample(got["groups"], min(6, len(got["groups"]))):
            when = {"month": g["month"]} if g["month"] else {"age": g["age"]}
            by = r.choice([w for w in WHAT if g[w] is not None] or [None])
            listed = c.get("/reports/owner/rows", params={"kind": g["kind"], **when, **({by: g[by]} if by else {})}, headers=h["admin"])
            assert listed.status_code == 200, listed.text
            same = [x for x in got["groups"] if x["kind"] == g["kind"] and x["month"] == g["month"] and x["age"] == g["age"] and (not by or x[by] == g[by])]
            assert len(listed.json()) == sum(x["n"] for x in same) and sum((Decimal(str(x["amount"] or 0)) for x in listed.json()), Decimal(0)) == sum((Decimal(str(x["amount"])) for x in same), Decimal(0)), tell


def test_only_an_administrator_and_only_the_own_clinic(env, h):  # noqa: F811
    c = env["client"]
    for role in ("provider", "technician", "frontdesk", "biller"):
        assert c.get("/reports/owner", headers=h[role]).status_code == 403 and c.get("/reports/owner/rows?kind=owed", headers=h[role]).status_code == 403
    other, pid = uuid.uuid4(), uuid.uuid4()      # another clinic's patient, visit and payment count for nothing here
    before = c.get("/reports/owner", headers=h["admin"]).json()
    with psycopg.connect(env["owner"]) as x:
        x.execute("SET session_replication_role = replica")
        me = x.execute("SELECT user_id FROM users WHERE email = 'admin@demo.example'").fetchone()[0]
        x.execute("INSERT INTO clinics (clinic_id, name, time_zone) VALUES (%s, 'Other', 'UTC')", (other,))
        x.execute("INSERT INTO patients (patient_id, clinic_id, first_name, last_name, dob) VALUES (%s, %s, 'Zoe', 'Elsewhere', '1950-01-01')", (pid, other))
        x.execute("INSERT INTO encounters (clinic_id, patient_id, provider_id, status) VALUES (%s, %s, %s, 'queued')", (other, pid, me))
        x.execute("INSERT INTO patient_payments (payment_id, clinic_id, patient_id, kind, amount, method, taken_by) VALUES (%s, %s, %s, 'payment', 99, 'cash', %s)", (uuid.uuid4(), other, pid, me))
    assert c.get("/reports/owner", headers=h["admin"]).json() == before
    assert c.get("/reports/owner/rows?kind=money", headers=h["admin"]).status_code == 422 and c.get("/reports/owner/rows?kind=owed&month=2026-12", headers=h["admin"]).status_code == 422


def test_who_looked_at_the_list_is_on_file(env, h):  # noqa: F811
    c = env["client"]
    pid = str(uuid.uuid4())
    with psycopg.connect(env["owner"]) as x:
        x.execute("INSERT INTO patients (patient_id, clinic_id, first_name, last_name, dob) SELECT %s, clinic_id, 'Ida', 'Seenby', '1950-01-01' FROM users WHERE email = 'admin@demo.example'", (pid,))
    assert c.post(f"/patients/{pid}/payments", headers=h["admin"], json={"payment_id": str(uuid.uuid4()), "amount": 12, "method": "cash"}).status_code == 201
    month = c.get("/reports/owner", headers=h["admin"]).json()["months"][-1]
    assert not owner_rows(env, "SELECT 1 FROM audit_logs WHERE table_name = 'patients' AND record_id = %s AND detail->>'route' LIKE '/reports/owner%%'", pid)      # the numbers name nobody
    [row] = [x for x in c.get(f"/reports/owner/rows?kind=money&month={month}", headers=h["admin"]).json() if x["patient_id"] == pid]
    assert float(row["amount"]) == 12
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE table_name = 'patients' AND record_id = %s AND detail->>'route' = '/reports/owner/rows'", pid)


@pytest.mark.parametrize("n", [20000])
def test_a_large_clinic_is_counted_in_a_moment(env, h, n):  # noqa: F811
    with psycopg.connect(env["owner"]) as x:
        x.execute("SET session_replication_role = replica")
        x.execute("""WITH who AS (SELECT clinic_id, user_id FROM users WHERE email = 'provider@demo.example'), pt AS (INSERT INTO patients (clinic_id, first_name, last_name, dob)
            SELECT clinic_id, 'P', 'N' || g, '1950-01-01' FROM who, generate_series(1, %s / 4) g RETURNING patient_id, clinic_id),
          v AS (INSERT INTO encounters (clinic_id, patient_id, provider_id, date_of_service, status, signed_at, created_at) SELECT pt.clinic_id, patient_id, user_id, current_date - g * 90, 'signed', now() - g * interval '90 days', now() - g * interval '90 days'
            FROM pt, who, generate_series(0, 3) g RETURNING encounter_id, clinic_id, signed_at)
          INSERT INTO billing_claims (clinic_id, encounter_id, clearinghouse_status, posted_at, paid_amount, patient_responsibility, total_charges, created_at) SELECT clinic_id, encounter_id, 'paid', signed_at, 100, 20, 150, signed_at FROM v""", (n,))
        x.commit()
        x.autocommit = True
        x.execute("ANALYZE")
    import time
    at = time.time()
    got = env["client"].get("/reports/owner", headers=h["admin"]).json()
    assert sum(g["n"] for g in got["groups"] if g["kind"] == "money") >= n and time.time() - at < 8
