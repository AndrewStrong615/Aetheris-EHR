"""Injection drug stock (app/stock.py, migration 072): what is left, which box went into which eye, and what the claim makes of it."""
import datetime as dt
import os
import random
import uuid

import psycopg
import pytest

from app import stock
from tests.test_clean_claims import AMD as INJECTED, approve, clean, clinic, drug_lines, one, say, visit  # noqa: F401
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_treatments import AMD, ask, rows, signed
from tests.review_util import sign_confirming

EYLEA, VABYSMO = "aflibercept (Eylea)", "faricimab (Vabysmo)"
TODAY = dt.date.today()
OLD = set()
LATER = str(TODAY + dt.timedelta(days=300))


def number():
    """Digits only: a lot number that reads like a word is asked about."""
    return str(uuid.uuid4().int)[:7]


@pytest.fixture(autouse=True)
def empty_shelf(env):
    """All tests share one clinic: every test starts without a stock."""
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("DELETE FROM drug_draws")
        conn.execute("DELETE FROM drug_counts")
        conn.execute("DELETE FROM drug_lots")
        OLD.update(str(r[0]) for r in conn.execute("SELECT treatment_id FROM treatments"))         # injections of other tests: nobody asks about their box here
    yield


def receive(c, h, product=EYLEA, lot=None, count=5, source="bought", until=LATER, who="technician", code=201, **more):
    r = c.post("/stock/receive", headers=h[who], json={"product": product, "lot": lot or "L" + number(), "expires_on": str(until), "count": count, "source": source, **more})
    assert r.status_code == code, r.text
    return r.json()


def left(c, h, lot):
    return next(x["left"] for p in c.get("/stock", headers=h["biller"]).json()["products"] for x in p["lots"] if x["lot_id"] == lot["lot_id"])


def start(c, h, text=AMD, **kw):
    eid, pid, note, body = new_visit(c, h, text, tech={"va_sc_od": "20/60", "iop_od": 17}, **kw)
    return eid, pid, body


def out(c, h, eid, lot, eye="OD", code=201):
    r = c.post(f"/encounters/{eid}/draws", headers=h["technician"], json={"lot_id": lot["lot_id"], "eye": eye})
    assert r.status_code == code, r.text
    return r.json()


def finish(c, h, eid, body, drug, eye="OD", **detail):
    body["treatments"] = [{"code": "67028", "eye": eye, "drug": drug, **detail}]
    r = sign_confirming(c, h["provider"], eid, body)
    assert r.status_code == 200, r.text
    return r.json()


def opened(c, h):
    r = c.get("/stock/open", headers=h["technician"]).json()
    return [x["treatment_id"] for x in r["boxes"] if x["treatment_id"] not in OLD], [x["draw_id"] for x in r["unused"]]


def expire(env, lot, on=TODAY - dt.timedelta(days=3)):
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("UPDATE drug_lots SET expires_on = %s WHERE lot_id = %s", (on, lot["lot_id"]))


def test_one_press_of_the_physician_carries_the_lot_and_the_count(env, h):
    c = env["client"]
    lot = receive(c, h, lot="AB-123")
    eid, pid, body = start(c, h)
    out(c, h, eid, lot)
    assert left(c, h, lot) == 4                                                            # out of the refrigerator: nobody else can take it
    shown = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["drawn"]
    assert [(d["drug"], d["lot"], d["eye"], d["source"], d["warn"]) for d in shown] == [(EYLEA, "AB-123", "OD", "bought", [])]
    finish(c, h, eid, body, EYLEA)
    (t,) = rows(env, pid)
    assert (t["drug"], t["lot"]) == (EYLEA, "AB-123") and left(c, h, lot) == 4
    assert opened(c, h) == ([], [])
    (g,) = c.get(f"/stock/given?lot_id={lot['lot_id']}", headers=h["technician"]).json()
    assert (g["patient_id"], g["eye"], g["lot"]) == (str(pid), "OD", "AB-123")


def test_the_stock_never_says_which_drug_it_was(env, h):
    """Nobody pressed the drug, or the physician pressed another one: the dose that lies there changes nothing, and somebody is asked."""
    c = env["client"]
    lot = receive(c, h)
    eid, pid, body = start(c, h)
    out(c, h, eid, lot)
    finish(c, h, eid, body, None)
    (t,) = rows(env, pid)
    assert (t["drug"], t["lot"]) == (None, None) and len(ask(env, pid)) == 1 and len(opened(c, h)[1]) == 1
    assert c.post(f"/treatments/{t['treatment_id']}/fill", headers=h["technician"], json={"drug": EYLEA}).json()["lot"] == lot["lot"]      # the technician names it: its box is known
    assert opened(c, h) == ([], [])

    eid, pid, body = start(c, h)
    d = out(c, h, eid, lot)
    finish(c, h, eid, body, VABYSMO)
    assert rows(env, pid)[0]["lot"] is None and opened(c, h) == ([], [d["draw_id"]])
    assert c.post(f"/draws/{d['draw_id']}/end", headers=h["technician"], json={"how": "back"}).status_code == 200
    assert left(c, h, lot) == 4 and opened(c, h) == ([], [])


@pytest.mark.parametrize("said, fits", [(EYLEA, True), ("Eylea", True), ("aflibercept", False), ("aflibercept 8 mg (Eylea HD)", False), (VABYSMO, False), ("aflibercept (Pavblu)", False), (None, False)])
def test_only_surely_the_same_product_takes_the_lot(said, fits):
    assert stock.same(said, EYLEA) is fits


def test_no_two_buttons_are_one_product():
    """Except where a substance is sold under one name only: "faricimab" is Vabysmo."""
    from app.treatments import DRUGS
    names = [label for _, label in DRUGS]
    assert {(a, b) for i, a in enumerate(names) for b in names[i + 1:] if stock.same(a, b)} == {(f"{x} ({y})", x) for x, y in (("faricimab", "Vabysmo"), ("brolucizumab", "Beovu"), ("pegcetacoplan", "Syfovre"), ("avacincaptad pegol", "Izervay"))}


def test_the_other_eye_is_noticed(env, h):
    """Taken out for the left eye, signed for the right one: no lot, and the dose is asked about. "It was given" goes to the physician at once."""
    c = env["client"]
    lot = receive(c, h)
    eid, pid, body = start(c, h)
    d = out(c, h, eid, lot, "OS")
    finish(c, h, eid, body, EYLEA)
    (t,) = rows(env, pid)
    assert t["lot"] is None and opened(c, h) == ([str(t["treatment_id"])], [d["draw_id"]])
    assert c.post(f"/draws/{d['draw_id']}/end", headers=h["technician"], json={"how": "given"}).status_code == 200
    (task,) = owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND title LIKE 'Check the note%%'", pid)
    assert task["urgent"] and task["role"] == "provider" and "left eye" in task["detail"]
    assert c.post(f"/draws/{d['draw_id']}/end", headers=h["technician"], json={"how": "back"}).status_code == 409


def test_a_dose_is_only_given_once_the_visit_is_signed(env, h):
    c = env["client"]
    lot = receive(c, h)
    eid, pid, body = start(c, h)
    d = out(c, h, eid, lot)
    assert c.post(f"/draws/{d['draw_id']}/end", headers=h["technician"], json={"how": "given"}).status_code == 409
    out(c, h, eid, lot, code=409)                                                          # pressed twice
    assert opened(c, h) == ([], [])                                                        # the visit is still open: nobody is asked yet
    assert c.post(f"/encounters/{eid}/cancel", headers=h["provider"], json={"reason": "went home", "seen": ["draft", "findings", "note"]}).status_code in (200, 409)
    c.post(f"/draws/{d['draw_id']}/end", headers=h["technician"], json={"how": "back"})
    eid, pid, body = start(c, h)
    finish(c, h, eid, body, EYLEA)
    out(c, h, eid, lot, code=409)                                                          # signed: too late


def test_a_cancelled_visit_leaves_its_dose_to_somebody(env, h):
    c = env["client"]
    lot = receive(c, h)
    pid = start(c, h)[1]
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    d = out(c, h, eid, lot)
    r = c.post(f"/encounters/{eid}/cancel", headers=h["provider"], json={"reason": "opened twice"})
    assert r.status_code == 200, r.text
    assert opened(c, h) == ([], [d["draw_id"]])
    assert c.post(f"/draws/{d['draw_id']}/end", headers=h["technician"], json={"how": "wasted"}).status_code == 200
    assert left(c, h, lot) == 4 and opened(c, h) == ([], [])


def test_an_expired_lot_is_neither_received_nor_taken_out(env, h):
    c = env["client"]
    assert "over" in receive(c, h, until=TODAY - dt.timedelta(days=1), code=422)["detail"]
    lot = receive(c, h, until=TODAY)                                                       # its last day is today: may still be used
    eid, pid, body = start(c, h)
    d = out(c, h, eid, lot)
    c.post(f"/draws/{d['draw_id']}/end", headers=h["technician"], json={"how": "back"})
    expire(env, lot)
    assert "take another one" in out(c, h, eid, lot, code=409)["detail"]
    (p,) = c.get("/stock", headers=h["technician"]).json()["products"]
    assert p["left"] == 0 and "off the shelf" in p["news"][0]


def test_an_expired_dose_that_was_given_is_the_physicians_to_know(env, h):
    c = env["client"]
    lot = receive(c, h, lot="OLD77")
    expire(env, lot)
    eid, pid, body = start(c, h)
    finish(c, h, eid, body, EYLEA, lot="old-77")                                           # typed by hand, another spelling
    (task,) = owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND title LIKE 'Expired drug%%'", pid)
    assert task["urgent"] and task["role"] == "provider" and left(c, h, lot) == 4
    # the same when the last day was misread and is corrected afterwards
    lot = receive(c, h, VABYSMO, lot="NEW1")
    eid, pid, body = start(c, h)
    out(c, h, eid, lot)
    finish(c, h, eid, body, VABYSMO)
    assert not owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND title LIKE 'Expired drug%%'", pid)
    for _ in range(2):
        assert c.post(f"/stock/{lot['lot_id']}/correct", headers=h["technician"], json={"expires_on": str(TODAY - dt.timedelta(days=9)), "source": "bought"}).status_code == 200
    assert len(owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND title LIKE 'Expired drug%%'", pid)) == 1


def test_which_box_was_it(env, h):
    c = env["client"]
    a, b, other = receive(c, h, until=TODAY + dt.timedelta(days=50)), receive(c, h), receive(c, h, VABYSMO)
    eid, pid, body = start(c, h)
    finish(c, h, eid, body, EYLEA)
    (t,) = rows(env, pid)
    (q,) = [x for x in c.get("/stock/open", headers=h["technician"]).json()["boxes"] if x["treatment_id"] not in OLD]
    assert [x["lot_id"] for x in q["lots"]] == [a["lot_id"], b["lot_id"]]                   # the one that ends first stands first; another drug is not offered
    say = lambda lot: c.post(f"/treatments/{t['treatment_id']}/box", headers=h["technician"], json={"lot_id": lot and lot["lot_id"]})      # noqa: E731
    assert say(other).status_code == 422
    assert say(b).json()["lot"] == b["lot"] and left(c, h, b) == 4 and opened(c, h) == ([], [])
    assert say(a).status_code == 409
    # none of them
    eid, pid, body = start(c, h)
    finish(c, h, eid, body, EYLEA)
    (t,) = rows(env, pid)
    assert say(None).status_code == 200 and opened(c, h) == ([], []) and (left(c, h, a), left(c, h, b)) == (5, 4)


def test_two_numbers_for_one_injection_are_the_physicians(env, h):
    c = env["client"]
    lot = receive(c, h, lot="AB124")
    eid, pid, body = start(c, h)
    finish(c, h, eid, body, EYLEA, lot="AB123")
    (t,) = rows(env, pid)
    assert opened(c, h)[0] == [str(t["treatment_id"])]
    assert c.post(f"/treatments/{t['treatment_id']}/box", headers=h["technician"], json={"lot_id": lot["lot_id"]}).json()["lot"] == "AB123"
    assert len(owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND title LIKE 'Two lot numbers%%' AND role = 'provider'", pid)) == 1


def test_a_treatment_taken_off_as_wrong_asks_about_its_dose_again(env, h):
    c = env["client"]
    lot = receive(c, h)
    eid, pid, body = start(c, h)
    d = out(c, h, eid, lot)
    finish(c, h, eid, body, EYLEA)
    (t,) = rows(env, pid)
    assert c.post(f"/treatments/{t['treatment_id']}/remove", headers=h["provider"], json={"reason": "it was not given"}).status_code == 200
    assert opened(c, h) == ([], [d["draw_id"]])


def test_counting(env, h):
    c = env["client"]
    lot = receive(c, h, count=5)
    url = f"/stock/{lot['lot_id']}/count"
    assert c.post(url, headers=h["technician"], json={"left": 3, "shown": 4, "reason": "counted"}).status_code == 409      # the page was out of date
    assert c.post(url, headers=h["technician"], json={"left": 3, "shown": 5, "reason": "two broke"}).json()["left"] == 3
    assert receive(c, h, lot=lot["lot"].lower() + " ", count=2)["left"] == 5                                                # more of the same lot
    assert receive(c, h, lot=lot["lot"], source="sample", count=1)["lot_id"] != lot["lot_id"]                               # a sample of the same lot is counted apart
    assert "ends on" in receive(c, h, lot=lot["lot"], until=TODAY + dt.timedelta(days=5), code=409)["detail"]
    assert [x["change"] for x in owner_rows(env, "SELECT * FROM drug_counts WHERE lot_id = %s ORDER BY done_at", lot["lot_id"])] == [5, -2, 2]
    for bad in ({"count": 0}, {"lot": "--"}, {"until": "2099-01-01"}, {"source": "gift"}, {"gtin": "12"}):
        receive(c, h, code=422, **bad)


def test_one_product_has_one_name(env, h):
    c = env["client"]
    for name, called in (("Eylea", EYLEA), ("aflibercept 2 mg (Eylea)", EYLEA), ("Eylea HD", "aflibercept 8 mg (Eylea HD)"), ("aflibercept 8 mg (Eylea HD)", "aflibercept 8 mg (Eylea HD)"), ("VABYSMO", VABYSMO), ("aflibercept", "aflibercept"), ("Zelotan", "Zelotan"), ("Kenalog-10", "Kenalog-10"), ("Kenalog-40", "Kenalog-40"), ("Kenalog", "triamcinolone (Kenalog)"), ("Lucentis 0.5 mg", "Lucentis 0.5 mg"), ("Lucentis", "ranibizumab (Lucentis)"), ("Eylea sample", "Eylea sample"), ("Eylea PFS", "Eylea PFS")):
        assert receive(c, h, name)["product"] == called
    assert receive(c, h, "zelotan")["product"] == "Zelotan"


def test_what_somebody_should_know(env, h):
    c = env["client"]
    soon = receive(c, h, lot="SOON1", until=TODAY + dt.timedelta(days=12), count=1)
    receive(c, h, VABYSMO)
    news = {p["product"]: p["news"] for p in c.get("/stock", headers=h["technician"]).json()["products"]}
    assert news[VABYSMO] == [] and news[EYLEA] == [f"1 of lot SOON1 ends on {stock.day(TODAY + dt.timedelta(days=12))}"]
    eid, pid, body = start(c, h)
    out(c, h, eid, soon)
    finish(c, h, eid, body, EYLEA)
    assert {p["product"]: p["news"] for p in c.get("/stock", headers=h["technician"]).json()["products"]}[EYLEA] == ["none left"]


def test_a_drug_the_chart_speaks_against_is_said_when_it_is_taken_out(env, h):
    c = env["client"]
    lot = receive(c, h)
    eid, pid, body = start(c, h, allergy="Eylea")
    out(c, h, eid, lot)
    (d,) = c.get(f"/encounters/{eid}", headers=h["technician"]).json()["context"]["drawn"]
    assert d["warn"] and "Eylea" in d["warn"][0]


# ---------- the claim ----------

def taken(c, h, lot, drug=EYLEA):
    """A signed injection visit whose dose came out of this lot."""
    eid, pid, body = start(c, h, INJECTED.format("Eylea"))
    out(c, h, eid, lot)
    body["billing"]["visit_code"]["modifiers"] = ["25"]
    return eid, pid, finish(c, h, eid, body, drug)["claim"]


def test_a_bought_dose_is_on_the_claim(env, h, clinic):
    c = env["client"]
    lot = receive(c, h)
    eid, pid, claim = taken(c, h, lot)
    assert [x[0] for x in drug_lines(claim)] == ["J0178"]
    (g,) = c.get(f"/stock/given?lot_id={lot['lot_id']}", headers=h["biller"]).json()
    assert g["claim"].startswith("on the claim") and not g["amiss"] and c.get("/stock", headers=h["biller"]).json()["unbilled"] == 0


@pytest.mark.parametrize("source, words", [("sample", "free sample"), ("pharmacy", "sent by a pharmacy")])
def test_a_drug_the_clinic_did_not_pay_for_is_never_billed_by_itself(env, h, clinic, source, words):
    c = env["client"]
    lot = receive(c, h, source=source)
    eid, pid, claim = taken(c, h, lot)
    assert drug_lines(claim) == [] and words in str(one(env, h, claim)["drugs"])
    assert rows(env, pid)[0]["lot"] == lot["lot"]                                          # the chart holds the number alone


def test_a_lot_that_turns_out_to_be_a_sample(env, h, clinic):
    """The claim that waits follows by itself; for one that has been approved the biller hears of it."""
    c = env["client"]
    lot = receive(c, h)
    waits, went = taken(c, h, lot), taken(c, h, lot)
    for cid, hold in ((waits[2]["claim_id"], True), (went[2]["claim_id"], False)):
        with psycopg.connect(env["owner"]) as conn:
            conn.execute("UPDATE billing_claims SET clearinghouse_status = %s WHERE claim_id = %s", ("review" if hold else "submitted", cid))
    assert c.post(f"/stock/{lot['lot_id']}/correct", headers=h["technician"], json={"expires_on": LATER, "source": "sample"}).status_code == 200
    assert drug_lines(one(env, h, waits[2])) == []
    tasks = owner_rows(env, "SELECT * FROM tasks WHERE title LIKE 'Claim bills a drug whose lot%%' AND patient_id = %s", went[1])
    assert len(tasks) == 1 and "free sample" in tasks[0]["detail"]


def test_a_box_that_is_named_later_changes_the_claim(env, h, clinic):
    c = env["client"]
    lot = receive(c, h, source="sample")
    eid, pid, done = visit(c, h, EYLEA, INJECTED.format("Eylea"))
    assert drug_lines(done["claim"]) == [] and "nobody has said yet which box" in str(one(env, h, done["claim"])["drugs"])      # only a sample is there: it may have been that one
    box(c, h, rows(env, pid)[0], lot)
    assert drug_lines(one(env, h, done["claim"])) == [] and "free sample" in str(one(env, h, done["claim"])["drugs"])
    # a bought one, or none of ours: nothing is left to ask
    for mine in (receive(c, h), None):
        eid, pid, done = visit(c, h, EYLEA, INJECTED.format("Eylea"))
        assert drug_lines(done["claim"]) == []
        box(c, h, rows(env, pid)[0], mine)
        assert [x[0] for x in drug_lines(one(env, h, done["claim"]))] == ["J0178"]


def test_bought_and_on_no_claim_is_counted(env, h, clinic):
    c = env["client"]
    lot = receive(c, h)
    eid, pid, claim = taken(c, h, lot)
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("ALTER TABLE billing_claims DISABLE TRIGGER USER")
        conn.execute("UPDATE billing_claims SET cpt_codes = (SELECT jsonb_agg(x) FROM jsonb_array_elements(cpt_codes) x WHERE NOT x ? 'drug') WHERE claim_id = %s", (claim["claim_id"],))
        conn.execute("ALTER TABLE billing_claims ENABLE TRIGGER USER")
    assert c.get("/stock", headers=h["biller"]).json()["unbilled"] == 1 and c.get("/stock", headers=h["technician"]).json()["unbilled"] == 0
    assert [g["claim"] for g in c.get("/stock/given", headers=h["biller"]).json()] == ["on no claim"]


# ---------- what the separate reviewer found ----------

def box(c, h, t, lot, code=200):
    r = c.post(f"/treatments/{t['treatment_id']}/box", headers=h["technician"], json={"lot_id": lot and lot["lot_id"]})
    assert r.status_code == code, r.text
    return r.json()


def injected(c, h, takes=(), eye="OD", drug=EYLEA, before=lambda eid: None, **detail):
    eid, pid, body = start(c, h, INJECTED.format("Eylea"))
    draws = [out(c, h, eid, lot, e) for lot, e in takes]
    before(draws)
    body["billing"]["visit_code"]["modifiers"] = ["25"]
    return eid, pid, finish(c, h, eid, body, drug, eye, **detail)["claim"], draws


@pytest.mark.parametrize("how", ["both are out", "one number", "typed", "the other eye", "a name of its own", "nobody took one out", "thrown away"])
def test_a_sample_that_may_have_been_given_is_asked_about(env, h, clinic, how):
    """No box is tied to the injection, and a dose nobody paid for was at hand: the drug is not billed by itself."""
    c, n = env["client"], number()
    bought = receive(c, h, lot=f"B{n}")
    free = receive(c, h, "Eylea sample" if how == "a name of its own" else EYLEA, lot=f"{'B' if how in ('one number', 'typed') else 'S'}{n}", source="sample")
    takes = {"both are out": [(bought, "OD"), (free, "OD")], "one number": [(bought, "OD"), (free, "OD")], "the other eye": [(free, "OS")], "a name of its own": [(free, "OD")], "thrown away": [(free, "OD")]}.get(how, [])
    throw = lambda draws: how == "thrown away" and c.post(f"/draws/{draws[0]['draw_id']}/end", headers=h["technician"], json={"how": "wasted"})      # noqa: E731
    eid, pid, claim, _ = injected(c, h, takes, before=throw, **({"lot": f"B{n}"} if how in ("one number", "typed") else {}))
    assert drug_lines(claim) == [] and "which the clinic did not pay for" in str(one(env, h, claim)["drugs"])
    (t,) = rows(env, pid)
    assert str(t["treatment_id"]) in opened(c, h)[0]                                       # the technician is asked which box it was
    box(c, h, t, bought)
    assert [x[0] for x in drug_lines(one(env, h, claim))] == ["J0178"]                      # and that settles it


def test_a_sample_stays_one_when_its_treatment_is_entered_again(env, h, clinic):
    c = env["client"]
    lot = receive(c, h, source="sample")
    eid, pid, claim, _ = injected(c, h, [(lot, "OD")])
    (t,) = rows(env, pid)
    assert c.post(f"/treatments/{t['treatment_id']}/remove", headers=h["provider"], json={"reason": "typing mistake"}).status_code == 200
    assert drug_lines(one(env, h, claim)) == []
    r = c.post(f"/patients/{pid}/treatments", headers=h["provider"], json={"name": "Intravitreal injection", "eye": "OD", "drug": EYLEA, "lot": lot["lot"], "done_on": str(t["done_on"])})
    assert r.status_code == 201, r.text
    assert drug_lines(one(env, h, claim)) == [] and "free sample" in str(one(env, h, claim)["drugs"]) and opened(c, h) == ([], []) and left(c, h, lot) == 4


def test_the_box_of_another_product_is_the_physicians_and_the_billers(env, h, clinic):
    """A biosimilar or the high dose under the name of Eylea: counted, but never written into the note as if it were Eylea."""
    c = env["client"]
    for name, waits in (("Pavblu", True), ("Eylea HD", False)):
        lot = receive(c, h, name)
        eid, pid, claim, _ = injected(c, h)
        if waits:
            with psycopg.connect(env["owner"]) as conn:
                conn.execute("UPDATE billing_claims SET clearinghouse_status = 'review' WHERE claim_id = %s", (claim["claim_id"],))
        (t,) = rows(env, pid)
        assert box(c, h, t, lot)["lot"] is None and left(c, h, lot) == 4
        (task,) = owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND title LIKE 'Another drug than in the note%%'", pid)
        assert task["urgent"] and task["role"] == "provider" and name in task["detail"]
        told = owner_rows(env, "SELECT * FROM tasks WHERE title LIKE 'Claim bills a drug whose lot%%' AND patient_id = %s", pid)
        assert drug_lines(one(env, h, claim)) == [] and name in str(one(env, h, claim)["drugs"]) if waits else name in told[0]["detail"]
        assert name in str(c.get(f"/stock/given?lot_id={lot['lot_id']}", headers=h["technician"]).json())


@pytest.mark.parametrize("a, b, one_product", [("Kenalog-10", "Kenalog-40", False), ("Lucentis 0.3", "Lucentis 0.5", False), ("Lucentis 300 mcg", "Lucentis 500 mcg", False), ("Not Avastin", "Avastin", False), ("Eylea sample", "Eylea PFS", False),
                                               ("Lucentis 0.5 mg", "Lucentis", False), ("Kenalog 40 mg", "triamcinolone (Kenalog) 40", True), ("Avastin", "bevacizumab (Avastin)", True), ("LUCENTIS 0.5 mg", "ranibizumab 0.5 mg (Lucentis)", True)])
def test_strengths_are_products_of_their_own(a, b, one_product):
    assert stock.same(a, b) is stock.same(b, a) is one_product
    assert not (stock.same(a, b) and stock.another(a, b))


def test_another_is_only_said_when_it_is_sure():
    for a, b, sure in ((EYLEA, "aflibercept (Pavblu)", True), (EYLEA, "aflibercept 8 mg (Eylea HD)", True), ("aflibercept", "aflibercept (Pavblu)", False), (EYLEA, "Eylea sample", False), ("Lucentis 0.3 mg", "Lucentis 0.5 mg", True), ("Lucentis", "Lucentis 0.5 mg", False)):
        assert stock.another(a, b) is stock.another(b, a) is sure, (a, b)


def test_a_lot_that_went_back_is_not_signed_as_given(env, h, clinic):
    """The physician had pressed its button, then the technician threw it away and took out another one."""
    c = env["client"]
    a, b = receive(c, h), receive(c, h, source="sample")

    def swap(draws):
        assert c.post(f"/draws/{draws[0]['draw_id']}/end", headers=h["technician"], json={"how": "wasted"}).status_code == 200
    eid, pid, claim, _ = injected(c, h, [(a, "OD"), (b, "OD")], before=swap, lot=a["lot"])
    assert rows(env, pid)[0]["lot"] == b["lot"] and (left(c, h, a), left(c, h, b)) == (4, 4) and drug_lines(claim) == []
    eid, pid, claim, _ = injected(c, h, [(a, "OD")], before=swap, lot=a["lot"])              # nothing else was taken out
    assert rows(env, pid)[0]["lot"] is None and left(c, h, a) == 3 and len(opened(c, h)[0]) == 1


def test_a_last_day_that_is_over_is_said_before_the_needle(env, h):
    c = env["client"]
    lot = receive(c, h)
    eid, pid, body = start(c, h)
    d = out(c, h, eid, lot)
    past = str(TODAY - dt.timedelta(days=7))
    assert c.post(f"/stock/{lot['lot_id']}/correct", headers=h["technician"], json={"expires_on": past, "source": "bought"}).status_code == 200
    (x,) = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["context"]["drawn"]
    assert "its last day was" in x["warn"][0]
    finish(c, h, eid, body, None)
    assert c.post(f"/draws/{d['draw_id']}/end", headers=h["technician"], json={"how": "given"}).status_code == 200
    assert {t["title"].split(":")[0] for t in owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND urgent", pid)} == {"Check the note", "Expired drug given"}


def test_a_bought_dose_outside_the_note_is_not_forgotten(env, h, clinic):
    c = env["client"]
    lot = receive(c, h)
    eid, pid, claim, (d,) = injected(c, h, [(lot, "OS")], drug=VABYSMO)
    assert c.post(f"/draws/{d['draw_id']}/end", headers=h["technician"], json={"how": "given"}).status_code == 200
    assert c.get("/stock", headers=h["biller"]).json()["unbilled"] == 1


def test_a_sample_given_outside_the_note_is_the_billers(env, h, clinic):
    """The claim bills the lot of the note; then the technician says that the free sample was given."""
    c = env["client"]
    a, b = receive(c, h), receive(c, h, source="sample")
    for went in (False, True):
        eid, pid, claim, draws = injected(c, h, [(a, "OD"), (b, "OD")], lot=a["lot"])
        assert [x[0] for x in drug_lines(claim)] == ["J0178"]
        if not went:
            with psycopg.connect(env["owner"]) as conn:
                conn.execute("UPDATE billing_claims SET clearinghouse_status = 'review' WHERE claim_id = %s", (claim["claim_id"],))
        else:
            with psycopg.connect(env["owner"]) as conn:
                conn.execute("UPDATE billing_claims SET clearinghouse_status = 'submitted' WHERE claim_id = %s", (claim["claim_id"],))
        assert c.post(f"/draws/{draws[1]['draw_id']}/end", headers=h["technician"], json={"how": "given"}).status_code == 200
        assert len(owner_rows(env, "SELECT * FROM tasks WHERE title LIKE 'Claim bills a drug whose lot%%' AND patient_id = %s", pid)) == went
        assert went or drug_lines(one(env, h, claim)) == []


def test_paid_for_after_all(env, h, clinic):
    c = env["client"]
    lot = receive(c, h, source="sample")
    eid, pid, claim, _ = injected(c, h, [(lot, "OD")])
    assert say(env, h, claim, not_billed="free sample").status_code == 200
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("UPDATE billing_claims SET clearinghouse_status = 'accepted' WHERE claim_id = %s", (claim["claim_id"],))
    assert c.post(f"/stock/{lot['lot_id']}/correct", headers=h["technician"], json={"expires_on": LATER, "source": "bought"}).status_code == 200
    assert len(owner_rows(env, "SELECT * FROM tasks WHERE title LIKE 'The clinic paid for a drug%%' AND role = 'biller' AND patient_id = %s", pid)) == 1


def test_taken_out_for_the_wrong_eye_is_one_dose(env, h):
    """The technician names the box: the dose that lay there for the other eye was that one."""
    c = env["client"]
    lot = receive(c, h)
    for typed in (None, lot["lot"]):
        have = left(c, h, lot)
        eid, pid, body = start(c, h)
        out(c, h, eid, lot, "OS")
        finish(c, h, eid, body, EYLEA, lot=typed)
        assert left(c, h, lot) == have - 1 and [len(x) for x in opened(c, h)] == [1, 1]
        box(c, h, rows(env, pid)[0], lot)
        assert left(c, h, lot) == have - 1 and opened(c, h) == ([], [])


def test_a_wrong_name_under_a_barcode_can_be_corrected(env, h):
    c, gtin = env["client"], "00361755005017"
    lot = receive(c, h, "Eylea HD", lot="W1", gtin=gtin)
    assert "belongs to aflibercept 8 mg (Eylea HD)" in receive(c, h, "Eylea", lot="W2", gtin=gtin, code=409)["detail"]
    fix = lambda which, code=200, **kw: (r := c.post(f"/stock/{which['lot_id']}/correct", headers=h["technician"], json={"expires_on": LATER, "source": "bought", **kw})).status_code == code and r.json()      # noqa: E731
    assert (x := fix(lot, product="Eylea", lot="W-1a")) and (x["product"], x["lot"], x["lot_key"]) == (EYLEA, "W-1a", "W1A")
    receive(c, h, "Eylea", lot="W2", gtin=gtin)
    # one that was used: its drug can be corrected, and the physician and the count hear of it; its number stands on a chart
    eid, pid, body = start(c, h)
    out(c, h, eid, lot)
    finish(c, h, eid, body, EYLEA)
    assert fix(lot, 409, lot="OTHER9")
    assert fix(lot, product="Pavblu")["product"] == "aflibercept (Pavblu)"
    assert len(owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND title LIKE 'Another drug than in the note%%'", pid)) == 1
    # typed first, scanned later: the next scan knows it
    lot = receive(c, h, VABYSMO, lot="T1")
    assert receive(c, h, VABYSMO, lot="T1", gtin="00350242096016")["gtin"] == "00350242096016"


def test_a_recall_also_finds_numbers_that_were_only_typed(env, h):
    c = env["client"]
    a, b = receive(c, h, lot="RC1"), receive(c, h, lot="RC1", source="sample")
    eid, pid, body = start(c, h)
    finish(c, h, eid, body, EYLEA, lot="rc-1")
    for lot in (a, b):
        (g,) = c.get(f"/stock/given?lot_id={lot['lot_id']}", headers=h["technician"]).json()
        assert g["patient_id"] == str(pid) and "nobody has named the box" in g["claim"]
    receive(c, h, lot="\u00c412", code=422)


# ---------- any order of steps ----------

def test_any_order_of_steps_keeps_the_count_right(env, h):
    """Random days at the refrigerator against a second account of who took what."""
    c, rnd = env["client"], random.Random(int(os.environ.get("SEED", 7)))
    for _ in range(int(os.environ.get("STOCK_N", 3))):
        lots = {(x := receive(c, h, drug, count=rnd.randint(1, 4), source=src))["lot_id"]: {**x, "drug": drug, "have": x["left"]} for drug, src in ((EYLEA, "bought"), (EYLEA, "sample"), (VABYSMO, "bought"))}
        visits = [dict(zip(("eid", "pid", "body"), start(c, h)), out={}, signed=None) for _ in range(3)]
        for _ in range(14):
            v, lot, eye = rnd.choice(visits), rnd.choice(list(lots.values())), rnd.choice(["OD", "OS"])
            step = rnd.choice(["out", "out", "back", "sign", "box", "count", "off"])
            if step == "out":
                ok = v["signed"] is None and (eye, lot["lot_id"]) not in v["out"]
                d = out(c, h, v["eid"], lot, eye, 201 if ok else 409)
                if ok:
                    v["out"][eye, lot["lot_id"]] = d["draw_id"]
                    lot["have"] -= 1
            elif step == "back" and v["out"]:
                k = rnd.choice(list(v["out"]))
                how = rnd.choice(["back", "wasted"])
                assert c.post(f"/draws/{v['out'].pop(k)}/end", headers=h["technician"], json={"how": how}).status_code == 200
                lots[k[1]]["have"] += how == "back"
            elif step == "sign" and v["signed"] is None:
                v["signed"] = drug = rnd.choice([EYLEA, VABYSMO])
                finish(c, h, v["eid"], v["body"], drug)
                fits = [k for k in v["out"] if k[0] == "OD" and lots[k[1]]["drug"] == drug]
                v["box"] = fits[0][1] if len(fits) == 1 else None                 # two lots of one drug lie there: a person says which one it was
                if v["box"]:
                    v["draw"] = v["out"].pop(fits[0])
            elif step == "box" and v["signed"] and not v["box"]:
                t = next(t for t in rows(env, v["pid"]) if not t["removed_at"]) if not v.get("off") else None
                if t:
                    r = c.post(f"/treatments/{t['treatment_id']}/box", headers=h["technician"], json={"lot_id": lot["lot_id"]})
                    assert r.status_code == (200 if lot["drug"] == v["signed"] else 422), r.text
                    if r.status_code == 200:
                        v["box"] = lot["lot_id"]
                        lot["have"] -= v["out"].pop(("OD", lot["lot_id"]), None) is None
                        v["draw"] = owner_rows(env, "SELECT draw_id::text FROM drug_draws WHERE treatment_id = %s", t["treatment_id"])[0]["draw_id"]
            elif step == "off" and v["signed"] and not v.get("off"):
                t = rows(env, v["pid"])[0]
                assert c.post(f"/treatments/{t['treatment_id']}/remove", headers=h["provider"], json={"reason": "wrong drug"}).status_code == 200
                v["off"] = True
                if v["box"]:
                    v["out"]["OD", v["box"]] = v["draw"]                  # out again: somebody says what became of it
            elif step == "count":
                n = rnd.randint(0, 5)
                assert c.post(f"/stock/{lot['lot_id']}/count", headers=h["technician"], json={"left": n, "shown": lot["have"], "reason": "counted"}).json()["left"] == n
                lot["have"] = n
            assert {k: left(c, h, x) for k, x in lots.items()} == {k: x["have"] for k, x in lots.items()}, step
            boxes, unused = opened(c, h)
            mine = {str(t["treatment_id"]) for w in visits if w["signed"] and not w["box"] and not w.get("off") for t in rows(env, w["pid"])}
            assert set(boxes) & {str(t["treatment_id"]) for w in visits for t in rows(env, w["pid"])} == mine, step
            before = {d["draw_id"] for d in owner_rows(env, "SELECT draw_id::text, encounter_id::text FROM drug_draws") if d["encounter_id"] not in {w["eid"] for w in visits}}
            assert {d for w in visits if w["signed"] for d in w["out"].values()} == set(unused) - before, step
            # what the chart says is the box that was used, if anybody knows
            for w in visits:
                if w["signed"] and not w.get("off"):
                    assert rows(env, w["pid"])[0]["lot"] == (lots[w["box"]]["lot"] if w["box"] else None), step
