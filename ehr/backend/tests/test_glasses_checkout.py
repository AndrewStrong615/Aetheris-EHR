"""What a pair of glasses costs, what was paid for it, and a pair that comes back (app/glasses_money.py, glasses_shop_routes.py, migration 088). SEED=, MONEY_N= for the random steps."""
import datetime as dt
import json
import os
import random
import threading
import uuid
from decimal import Decimal as D
from pathlib import Path

import psycopg
import pytest

from app import glasses_money as money
from tests.test_glasses import signed
from tests.test_glasses_shop import BODY, FITS, TODAY, frame, get, left, mine, on, ordered, press, send  # noqa: F401
from tests.test_integrity import h, owner_rows  # noqa: F401
from tests.test_join_charts import joined, separate
from tests.test_patient_payments import account, listed, owing, pay as pay_visit  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

LIST = {"prices": {"distance": 120, "reading": 90, "progressive": 250, "polycarbonate": 40, "anti-reflective": 60}, "tax": 5}


@pytest.mark.parametrize("c", json.loads((Path(__file__).parent / "glasses_money_cases.json").read_text()), ids=lambda c: c["name"])
def test_the_price(c):
    use, material, extras, name = c["of"]
    try:
        got = money.price(money.parts(use, material, extras, name and {"name": name}), c["listed"], c.get("was"), c["ask"])
    except ValueError as exc:
        got = {"error": str(exc)}
    got |= {"keys": [x[0] for x in got.get("lines", [])], "by_hand": [x[0] for x in got.get("lines", []) if x[3]]}
    assert {k: got.get(k) for k in c if k not in ("name", "of", "listed", "was", "ask", "gives")} == {k: v for k, v in c.items() if k not in ("name", "of", "listed", "was", "ask", "gives")}
    assert all(got[k] == v for k, v in c.get("gives", {}).items())


@pytest.fixture()
def shop(on, h):  # noqa: F811
    assert on.put("/clinic/glasses-prices", headers=h["admin"], json=LIST).status_code == 200
    yield on
    on.put("/clinic/glasses-prices", headers=h["admin"], json={"prices": {}})


def steps(c, h, o, what, ok=200, role="technician", **kw):  # noqa: F811
    r = c.post(f"/glasses-orders/{o['order_id']}/{what}", headers=h[role], json={**({"step": o["steps"][-1]["n"]} if what == "price" else {}), **kw})
    assert r.status_code == ok, r.text
    return r.json()


def paid(c, h, o, amount, ok=201, kind="payment", role="frontdesk", **kw):  # noqa: F811
    return steps(c, h, o, "payments", ok, role, **{"payment_id": str(uuid.uuid4()), "kind": kind, "amount": amount, "method": "card", "left": o["money"]["left"], **kw})


def bought(c, h, pays="169.05", **kw):  # noqa: F811
    """A pair with its price: distance lenses 120, polycarbonate 40, 1.00 for a case, 5% tax."""
    eid, pid = signed(c, h)
    return pid, ordered(c, h, eid, pid, price={"items": [{"what": "Case", "amount": 1}], "pays": pays}, **kw)


def ready(c, h, o):  # noqa: F811
    return press(c, h, press(c, h, o, "came", **FITS), "told")


def test_priced_paid_in_two_parts_and_picked_up(shop, h):  # noqa: F811
    c = shop
    pid, o = bought(c, h)
    assert o["money"] | {"price": None} == {"holds": True, "price": None, "paid": 0, "due": 169.05, "left": 169.05, "payments": []} and [x[2] for x in o["money"]["price"]["lines"]] == ["120.00", "40.00", "1.00"] and o["money"]["price"]["tax"] == "8.05"
    o = paid(c, h, o, 50)
    assert (o["money"]["paid"], o["money"]["left"]) == (50, 119.05) and o["state"] == "lab"
    o = press(c, h, o, "came", **FITS)
    assert "$119.05 is left to pay" in o["todo"]["says"]
    o = press(c, h, o, "told")
    d = press(c, h, o, "picked", 409)["detail"]
    assert d["code"] == "unpaid" and "$119.05" in d["message"]
    o = paid(c, h, o, 119.05, method="cash")
    assert o["money"]["left"] == 0 and [(p["amount"], p["method"]) for p in o["money"]["payments"]] == [("50.00", "card"), ("119.05", "cash")]
    o = press(c, h, o, "picked")
    page = c.get("/glasses-shop", headers=h["frontdesk"]).json()
    assert o["todo"] is None and o["order_id"] in [x["order_id"] for x in page["done"]] and mine(c, h, pid) == []
    r = c.get(f"/payments/{o['money']['payments'][0]['payment_id']}/receipt", headers=h["frontdesk"]).json()
    assert r["order_number"] == o["number"] and r["amount"] == "50.00"


def test_a_sum_that_was_not_on_the_screen_is_never_stored(shop, h):  # noqa: F811
    c, (eid, pid) = shop, signed(shop, h)
    rx = get(c, h, pid)["rx"]
    assert send(c, h, eid, rx, price={"pays": 100}).status_code == 409 and send(c, h, eid, rx, material="trivex", price={"pays": 168}).status_code == 422
    assert send(c, h, eid, rx, price={"pays": 147, "discount": 20, "why": " "}).status_code == 422
    assert get(c, h, pid)["orders"] == []                                          # nothing half done
    o = ordered(c, h, eid, pid, price={"pays": 168})
    c.put("/clinic/glasses-prices", headers=h["admin"], json={**LIST, "prices": {**LIST["prices"], "distance": 200}})
    o = steps(c, h, o, "price", discount=10, why="Friend of the house", pays="157.50")      # what was agreed stays what it was
    assert o["money"]["due"] == 157.5
    steps(c, h, o, "price", 409, pays=100)
    steps(c, h, {**o, "steps": o["steps"][:-1]}, "price", 409, pays=168)          # an old screen
    c.put("/clinic/glasses-prices", headers=h["admin"], json=LIST)


def test_without_a_price_list_nobody_hears_of_money(on, h):  # noqa: F811
    c, (eid, pid) = on, signed(on, h)
    o = ready(c, h, ordered(c, h, eid, pid))
    assert o["money"]["left"] is None and "left to pay" not in json.dumps(o["todo"])
    paid(c, h, o, 5, 409, left=0)
    assert press(c, h, o, "picked")["todo"] is None


def test_with_one_a_pair_without_a_price_is_asked_about_once(shop, h):  # noqa: F811
    c, (eid, pid) = shop, signed(shop, h)
    o = ready(c, h, ordered(c, h, eid, pid))
    why = press(c, h, o, "picked", 409)["detail"]["message"]
    assert "price" in why and press(c, h, o, "picked", unpaid=why)["state"] == "picked"


def test_no_more_than_is_open_and_one_press_is_one_payment(shop, h):  # noqa: F811
    c = shop
    pid, o = bought(c, h)
    paid(c, h, o, 170, 422)
    paid(c, h, o, 5, 422, kind="refund")
    one = str(uuid.uuid4())
    a, b = paid(c, h, o, 100, payment_id=one), paid(c, h, o, 100, payment_id=one)      # the same press twice, the second with what stood there before
    assert a["money"] == b["money"] and a["money"]["left"] == 69.05
    paid(c, h, o, 50, 409)                                                         # another desk with the old sum on the screen
    paid(c, h, a, 60, 409, payment_id=one)
    o = steps(c, h, a, "price", discount=121, why="Changed their mind", pays="40.95")      # the case is not on it any more
    assert o["money"]["left"] == -59.05 and paid(c, h, o, 1, 422)
    paid(c, h, o, 59.06, 422, kind="refund")
    o = paid(c, h, o, 59.05, kind="refund", method="cash")
    assert o["money"]["left"] == 0 and mine(c, h, pid) == []


def test_two_desks_take_the_same_money_once(shop, h):  # noqa: F811
    _, o = bought(shop, h)
    got = []
    ts = [threading.Thread(target=lambda: got.append(shop.post(f"/glasses-orders/{o['order_id']}/payments", headers=h["frontdesk"], json={"payment_id": str(uuid.uuid4()), "kind": "payment", "amount": 169.05, "method": "cash", "left": 169.05}).status_code)) for _ in range(4)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert sorted(got) == [201, 409, 409, 409]


def test_glasses_pay_no_visit_and_a_visit_no_glasses(shop, env, h, owing):  # noqa: F811
    """One book, two purses: balance, statement and copay know nothing of the money for glasses."""
    c, (pid, _, _) = shop, owing
    eid, other = signed(c, h)
    joined(env, h, pid, other)
    o = ordered(c, h, eid, pid, price={"pays": 168})
    before = c.get(f"/patients/{pid}/statement", headers=h["biller"]).json()
    o = paid(c, h, o, 168)
    a = account(env, h, pid)
    assert float(listed(env, h, pid)["balance"]) == 40 and float(a["received"]) == 0 and a["glasses"] == [] and [p["order_number"] for p in a["payments"]] == [o["number"]]
    assert c.get(f"/patients/{pid}/statement", headers=h["biller"]).json() == before
    assert pay_visit(env, h, pid, 10, kind="refund", note="gave it back").status_code == 409            # the visit's purse is empty
    assert pay_visit(env, h, pid, 40).status_code == 201 and listed(env, h, pid) is None
    o = steps(c, h, o, "price", discount=10, why="A scratch", pays="157.50")
    assert account(env, h, pid)["glasses"] == [{"number": o["number"], "left_to_pay": -10.5}] and listed(env, h, pid) is None
    with pytest.raises(psycopg.errors.CheckViolation):                             # the book itself refuses, whatever a page sends
        owner_rows(env, "INSERT INTO patient_payments (payment_id, clinic_id, patient_id, kind, amount, method, note, for_order, taken_by) SELECT gen_random_uuid(), clinic_id, patient_id, 'refund', -168.01, 'cash', 'too much', %s, taken_by FROM patient_payments WHERE for_order = %s RETURNING 1", o["order_id"], o["order_id"])


def test_entered_by_mistake(shop, env, h, owing):  # noqa: F811
    pid, o = bought(shop, h)
    o = paid(shop, h, o, 20)
    void = lambda p, role: shop.post(f"/payments/{p}/void", headers=h[role], json={"payment_id": str(uuid.uuid4()), "reason": "Wrong amount"}).status_code  # noqa: E731
    of_visit = pay_visit(env, h, owing[0], 5).json()["payment_id"]
    assert void(of_visit, "technician") == 404 and void(o["money"]["payments"][0]["payment_id"], "technician") == 201
    m = get(shop, h, pid)["orders"][0]["money"]
    assert m["paid"] == 0 and m["payments"] == [] and m["left"] == 169.05


def test_a_deposit_goes_over_when_the_pair_is_ordered_anew(shop, h):  # noqa: F811
    c = shop
    pid, a = bought(c, h)
    a = paid(c, h, a, 100)
    eid = a["encounter_id"]
    b = ordered(c, h, eid, pid, instead_of=a["order_id"], instead_step=a["steps"][-1]["n"], material="plastic", price={"pays": 126})
    assert (b["money"]["paid"], b["money"]["left"]) == (100, 26)
    old = next(x for x in get(c, h, pid)["orders"] if x["order_id"] == a["order_id"])
    assert old["money"]["holds"] is False and old["money"]["left"] is None and old["todo"] is None
    paid(c, h, old, 5, 409, left=5)
    b = press(c, h, b, "cancelled", reason="Gave up", paid=100, give_back=100, method="card", payment_id=str(uuid.uuid4()))
    assert b["money"]["left"] == 0 and mine(c, h, pid) == []
    a = press(c, h, next(x for x in get(c, h, pid)["orders"] if x["order_id"] == a["order_id"]), "back")
    assert (a["money"]["paid"], a["money"]["left"]) == (0, 169.05)
    a = press(c, h, press(c, h, a, "came", **FITS), "picked", unpaid="$169.05 is left to pay.")
    b = next(x for x in get(c, h, pid)["orders"] if x["order_id"] == b["order_id"])
    press(c, h, b, "back", 409)                                                    # one sale is one pair


def test_a_pair_made_once_more_after_the_pick_up_is_a_sale_of_its_own(shop, h):  # noqa: F811
    c = shop
    pid, a = bought(c, h)
    a = press(c, h, ready(c, h, paid(c, h, a, 169.05)), "picked")
    b = ordered(c, h, a["encounter_id"], pid, instead_of=a["order_id"], instead_step=a["steps"][-1]["n"], price={"discount": 160, "why": "Our mistake", "pays": 0})
    assert b["money"]["left"] == 0 and b["money"]["paid"] == 0
    a = next(x for x in get(c, h, pid)["orders"] if x["order_id"] == a["order_id"])
    assert a["money"]["left"] == 0
    a = press(c, h, a, "returned", reason="They want their money for the first one", paid=169.05, give_back=169.05)      # although another pair is on its way
    assert a["money"]["left"] == -169.05 and mine(c, h, pid) == ["give"]


def test_a_return_with_a_fee_given_back_later(shop, h):  # noqa: F811
    c = shop
    f = frame(c, h)
    eid, pid = signed(c, h)
    o = ordered(c, h, eid, pid, frame_id=f["frame_id"], own_frame=None, price={"pays": 294})       # the frame 120, lenses 120, polycarbonate 40, tax 14
    o = press(c, h, ready(c, h, paid(c, h, o, 294)), "picked")
    press(c, h, o, "returned", 422, reason="Too heavy", paid=294, give_back=250)                # what became of the frame?
    press(c, h, o, "returned", 422, reason="Too heavy", frame_back=True, paid=294)
    press(c, h, o, "returned", 409, reason="Too heavy", frame_back=True, paid=200, give_back=100)
    press(c, h, o, "returned", 422, reason="Too heavy", frame_back=True, paid=294, give_back=294.01)
    press(c, h, o, "returned", 409, reason="Too heavy", frame_back=True)
    o = press(c, h, o, "returned", reason="Too heavy", frame_back=True, paid=294, give_back=250)
    assert o["over"] == "returned" and left(c, h, f) == 2 and o["money"]["left"] == -250 and "$250.00" in o["todo"]["says"] and mine(c, h, pid) == ["give"]
    assert c.put("/clinic/glasses-shop", headers=h["admin"], json={"on": False}).status_code == 409
    o = paid(c, h, o, 250, kind="refund", method="check")
    assert o["money"]["left"] == 0 and mine(c, h, pid) == []
    steps(c, h, o, "price", 409, pays=1)
    o = press(c, h, o, "back")                                                     # pressed on the wrong pair: they have them, and the money that went back is owed again
    assert o["state"] == "picked" and o["money"]["left"] == 250 and left(c, h, f) == 1


def test_left_to_pay_after_the_pick_up_is_asked_for_a_week_later(shop, h, env):  # noqa: F811
    c = shop
    pid, o = bought(c, h)
    o = press(c, h, ready(c, h, o), "picked", unpaid="$169.05 is left to pay.")
    assert mine(c, h, pid) == [] and o["order_id"] in [x["order_id"] for x in c.get("/glasses-shop", headers=h["frontdesk"]).json()["open"]]
    owner_rows(env, "UPDATE glasses_order_steps SET done_at = done_at - interval '8 days' WHERE order_id = %s RETURNING 1", o["order_id"])
    assert mine(c, h, pid) == ["owes"]


def test_money_follows_its_order_when_two_charts_are_separated(shop, h, env):  # noqa: F811
    c = shop
    a, first = bought(c, h)
    first = paid(c, h, first, 10)
    visit, b = signed(c, h, lines=("-3.00 sphere add +2.00", "-1.75 sphere add +2.00"))
    join = joined(env, h, a, b)
    o = ordered(c, h, visit, a, price={"pays": 168}, looked=[f"Order {first['number']} of this patient is still open. This would be another pair."])
    o = paid(c, h, paid(c, h, o, 100), 30)
    wrong = o["money"]["payments"][1]["payment_id"]
    assert c.post(f"/payments/{wrong}/void", headers=h["frontdesk"], json={"payment_id": str(uuid.uuid4()), "reason": "Twice"}).status_code == 201
    r = separate(env, h, join)
    assert r.status_code == 200, r.text
    [x], [y] = get(c, h, a)["orders"], get(c, h, b)["orders"]
    assert (x["money"]["paid"], y["money"]["paid"], y["money"]["left"]) == (10, 100, 68)
    assert {p["order_number"] for p in account(env, h, b)["payments"]} == {o["number"]} and {p["order_number"] for p in account(env, h, a)["payments"]} == {first["number"]}
    # ordered anew for the wrong person: each keeps what they paid
    join = joined(env, h, a, b)
    n = ordered(c, h, visit, a, instead_of=first["order_id"], instead_step=first["steps"][-1]["n"], price={"pays": 168}, looked=[f"Order {o['number']} of this patient is still open. This would be another pair."])
    assert n["money"]["left"] == 158
    assert separate(env, h, join).status_code == 200
    was = next(x for x in get(c, h, a)["orders"] if x["order_id"] == first["order_id"])
    now = next(x for x in get(c, h, b)["orders"] if x["order_id"] == n["order_id"])
    assert was["money"]["left"] == -10 and now["money"]["left"] == 168


def anew(c, h, o, **kw):  # noqa: F811
    return ordered(c, h, o["encounter_id"], o["patient_id"], instead_of=o["order_id"], instead_step=o["steps"][-1]["n"], **kw)


def again(c, h, o):  # noqa: F811
    return next(x for x in get(c, h, o["patient_id"])["orders"] if x["order_id"] == o["order_id"])


def refused(c, h, o, kind, text, **kw):  # noqa: F811
    o = again(c, h, o)
    r = c.post(f"/glasses-orders/{o['order_id']}/steps", headers=h["technician"], json={"kind": kind, "step": o["steps"][-1]["n"], **kw})
    assert r.status_code == 409 and text in r.text, r.text


def test_one_sale_is_never_two_pairs(shop, h):  # noqa: F811
    """A, ordered anew as B, ordered anew as D: A came back beside D, and went out without its money."""
    _, a = bought(shop, h)
    a = paid(shop, h, a, 100)
    b = anew(shop, h, a, price={"pays": 168})
    d = anew(shop, h, b, price={"pays": 168})
    for x in (a, b):
        assert again(shop, h, x)["replaced_by"] == d["number"] and not again(shop, h, x)["can_go_back"]
        refused(shop, h, x, "back", f"order {d['number']} took the place of this one")
    d = press(shop, h, d, "cancelled", reason="Gave up", paid=100, give_back=100)
    a = press(shop, h, again(shop, h, a), "back")
    assert a["money"]["left"] == 69.05
    refused(shop, h, d, "back", f"order {a['number']} is made in its place by now")
    refused(shop, h, b, "back", f"order {a['number']} is made in its place by now")


def test_what_was_kept_of_a_returned_pair_pays_for_no_other(shop, h):  # noqa: F811
    _, a = bought(shop, h)
    b = press(shop, h, anew(shop, h, a, price={"pays": 168}), "cancelled", reason="Gave up")
    a = paid(shop, h, press(shop, h, again(shop, h, a), "back"), 169.05)
    a = press(shop, h, press(shop, h, ready(shop, h, a), "picked"), "returned", reason="Too heavy", paid=169.05, give_back=100)
    assert a["money"]["holds"] and a["money"]["left"] == -100 and a["over"] == "returned"          # its bill and receipt stay with it, although another order is newer
    assert not again(shop, h, b)["money"]["holds"] and not again(shop, h, b)["can_go_back"]
    refused(shop, h, b, "back", f"the patient has had order {a['number']} instead")


def test_money_never_lies_at_a_pair_without_a_price(shop, h):  # noqa: F811
    _, a = bought(shop, h)
    b = press(shop, h, anew(shop, h, a), "cancelled", reason="Gave up")          # nothing was paid yet: no price needed
    a = paid(shop, h, press(shop, h, again(shop, h, a), "back"), 100)
    r = send(shop, h, a["encounter_id"], get(shop, h, a["patient_id"])["rx"], instead_of=a["order_id"], instead_step=a["steps"][-1]["n"])
    assert r.status_code == 409 and "$100.00 was paid" in r.text and again(shop, h, a)["state"] == "lab"
    press(shop, h, a, "cancelled", reason="Gave up", paid=100, give_back=0)
    refused(shop, h, b, "back", "this order has no price, and $100.00 was paid")


def test_an_agreed_price_typed_by_hand_stands_against_a_new_list(shop, h):  # noqa: F811
    eid, pid = signed(shop, h)
    o = ordered(shop, h, eid, pid, material="trivex", price={"typed": {"trivex": 30}, "pays": 157.5})
    try:
        assert shop.put("/clinic/glasses-prices", headers=h["admin"], json={**LIST, "prices": {**LIST["prices"], "trivex": 90}}).status_code == 200
        o = steps(shop, h, o, "price", discount=10, why="friend", pays=147)
        assert ["trivex", "Trivex", "30.00", True] in o["money"]["price"]["lines"]
    finally:
        shop.put("/clinic/glasses-prices", headers=h["admin"], json=LIST)


def test_too_much_paid_is_said_while_the_patient_stands_there(shop, h):  # noqa: F811
    _, o = bought(shop, h)
    o = steps(shop, h, paid(shop, h, o, 169.05), "price", discount=100, why="sale", pays=63)
    o = press(shop, h, o, "came", **FITS)
    assert "$106.05 goes back to them" in o["todo"]["says"]
    refused(shop, h, o, "picked", (why := "$106.05 goes back to the patient: too much was paid."))
    assert press(shop, h, o, "picked", unpaid=why)["todo"]["what"] == "give"


def test_no_debt_arises_while_the_shop_is_switched_off(shop, h, env):  # noqa: F811
    _, o = bought(shop, h)
    o = press(shop, h, ready(shop, h, paid(shop, h, o, 169.05)), "picked")
    turn = lambda on: owner_rows(env, "UPDATE clinics SET glasses_shop = %s WHERE clinic_id = (SELECT clinic_id FROM glasses_orders WHERE order_id = %s) RETURNING 1", on, o["order_id"])  # noqa: E731
    void = lambda: shop.post(f"/payments/{o['money']['payments'][0]['payment_id']}/void", headers=h["biller"], json={"payment_id": str(uuid.uuid4()), "reason": "card declined"})  # noqa: E731
    try:
        turn(False)
        assert void().status_code == 409 and "switch it on first" in void().text
    finally:
        turn(True)
    assert void().status_code == 201 and again(shop, h, o)["money"]["left"] == 169.05


def test_a_payment_and_a_void_do_not_stop_each_other(shop, h):  # noqa: F811
    for _ in range(6):
        _, o = bought(shop, h)
        o = paid(shop, h, o, 69.05)
        first, got = o["money"]["payments"][0]["payment_id"], {}
        do = [lambda: shop.post(f"/glasses-orders/{o['order_id']}/payments", headers=h["frontdesk"], json={"payment_id": str(uuid.uuid4()), "kind": "payment", "amount": 100, "method": "cash", "left": 100}),  # noqa: B023
              lambda: shop.post(f"/payments/{first}/void", headers=h["biller"], json={"payment_id": str(uuid.uuid4()), "reason": "declined"})]  # noqa: B023
        all_ = [threading.Thread(target=lambda i=i, f=f: got.update({i: f().status_code})) for i, f in enumerate(do)]  # noqa: B023
        [t.start() for t in all_], [t.join() for t in all_]
        assert got[1] == 201 and got[0] in (201, 409)          # the void first: another sum is left by now, and the desk hears it
        assert again(shop, h, o)["money"]["paid"] == (100 if got[0] == 201 else 0)


def test_what_went_back_while_two_charts_were_joined_is_nobodys_debt(shop, h, env):  # noqa: F811
    pid, a = bought(shop, h)
    a = paid(shop, h, a, 100)
    visit, other = signed(shop, h)
    j = joined(env, h, pid, other)
    n = ordered(shop, h, visit, pid, instead_of=a["order_id"], instead_step=a["steps"][-1]["n"], price={"pays": 168})
    n = press(shop, h, paid(shop, h, n, 68), "cancelled", reason="Gave up", paid=168, give_back=150, method="cash", payment_id=str(uuid.uuid4()))
    assert n["money"]["left"] == 0 and sorted((y["kind"], y["amount"]) for y in n["money"]["payments"]) == [("payment", "100.00"), ("payment", "68.00"), ("refund", "68.00"), ("refund", "82.00")]
    assert separate(env, h, j).status_code == 200
    [x], [y] = get(shop, h, pid)["orders"], get(shop, h, other)["orders"]
    assert (x["money"]["paid"], x["money"]["left"], y["money"]["paid"], y["money"]["left"]) == (18, -18, 0, 0)          # the $18 the clinic kept were the first one's money
    desk = owner_rows(env, "SELECT detail FROM tasks WHERE patient_id = %s AND role = 'frontdesk'", pid)
    assert any(f"Glasses order {n['number']}" in t["detail"] and "Ask whose glasses they are" in t["detail"] for t in desk)


def test_two_people_and_then_one_again_have_two_purses(shop, h, env):  # noqa: F811
    pid, a = bought(shop, h)
    a = paid(shop, h, a, 100)
    visit, other = signed(shop, h)
    j = joined(env, h, pid, other)
    n = ordered(shop, h, visit, pid, instead_of=a["order_id"], instead_step=a["steps"][-1]["n"], price={"pays": 168})
    separate(env, h, j)
    a = press(shop, h, again(shop, h, a), "back")
    assert a["money"]["left"] == 69.05 and get(shop, h, other)["orders"][0]["money"]["left"] == 168
    joined(env, h, pid, other)
    now = {o["number"]: o for o in get(shop, h, pid)["orders"]}
    assert {k: (o["state"], o["money"]["holds"], o["money"]["left"]) for k, o in now.items()} == {a["number"]: ("lab", True, 69.05), n["number"]: ("lab", True, 168)}          # both are really being made, each with its own money
    assert press(shop, h, now[a["number"]], "came", **FITS)["state"] == "came"


def test_the_price_list(on, h):  # noqa: F811
    c = on
    put = lambda who="admin", **b: c.put("/clinic/glasses-prices", headers=h[who], json=b)  # noqa: E731
    assert put("frontdesk", prices={}).status_code == 403 and put(prices={"gold": 5}).status_code == 422 and put(prices={"distance": -1}).status_code == 422 and put(prices={}, tax=30).status_code == 422
    assert put(prices={"distance": "99.5"}, tax="8.250").json() == {"distance": "99.50", "tax": "8.25"} == c.get("/clinic/glasses-prices", headers=h["technician"]).json()
    stale = put(prices={"distance": 100}, was={})          # a page from before: what somebody else has entered since stays
    assert stale.status_code == 409 and "changed the prices meanwhile" in stale.text
    assert put(prices={}, was={"distance": "99.50", "tax": "8.25"}).json() == {} == c.get("/clinic/glasses-prices", headers=h["technician"]).json()


def test_any_order_of_steps_keeps_the_books_right(shop, h, env):  # noqa: F811
    """Random prices, payments, refunds, mistakes, orders anew, returns and take-backs beside an account of our own, kept sale by sale."""
    r, c = random.Random(int(os.environ.get("SEED", 5))), shop
    total = {"none": D(168), "case": D("178.50"), "free": D(0), "less": D("94.50")}
    asks = {"none": {}, "case": {"items": [{"what": "Case", "amount": 10}]}, "free": {"discount": 160, "why": "Our mistake"}, "less": {"discount": 70, "why": "Second pair"}}
    for _ in range(int(os.environ.get("MONEY_N", 5))):
        eid, pid = signed(c, h)
        sale, agreed, state, hist, keeps, cash, place = {}, {}, {}, {}, {}, {}, {}      # order -> sale; order -> price; order -> state; its states; order -> what is kept of its last end; sale -> {payment: amount}
        ended, came_back = {}, set()                                                     # order -> when it ended; those that ended with the glasses coming back
        carries = lambda s: next((k for k in sale if sale[k] == s and state[k] != "cancelled"), max((k for k in sale if sale[k] == s), key=lambda k: ended.get(k, (0, 0))))  # noqa: E731, B023
        after = lambda k: [x for n, old in place.items() if old == k for x in (n, *after(n))]  # noqa: E731, B023
        live = lambda k: [n for n in after(k) if state[n] != "cancelled"]  # noqa: E731, B023
        first = lambda k: first(place[k]) if k in place else k  # noqa: E731, B023
        family = lambda k: [x for x in (first(k), *after(first(k))) if x != k]  # noqa: E731, B023
        over = lambda k, kept=0, back=False: (state.update({k: "cancelled"}), hist[k].append("cancelled"), keeps.update({k: D(kept)}), ended.update({k: (len(ended), sum(map(len, hist.values())))}), came_back.add(k) if back else came_back.discard(k))  # noqa: E731, B023

        def booked(x, k, a):          # one press may be two rows: what goes back is written where it came in
            new = {y["payment_id"]: D(y["amount"]) * (-1 if y["kind"] == "refund" else 1) for o in get(c, h, pid)["orders"] if o["order_id"] == x.json()["order_id"] for y in o["money"]["payments"] if y["payment_id"] not in cash[sale[k]]}  # noqa: B023
            assert sum(new.values()) == a, (new, a)
            cash[sale[k]].update(new)  # noqa: B023

        for _ in range(26):
            seen = {o["order_id"]: o for o in get(c, h, pid)["orders"]}
            for k, o in seen.items():
                m, s = o["money"], sale[k]
                assert o["state"] == state[k] and m["holds"] == (carries(s) == k)
                if m["holds"]:
                    got = sum(cash[s].values(), D(0))
                    due = agreed.get(k) if state[k] != "cancelled" else min(got, keeps[k])
                    assert D(str(m["paid"])) == got and (m["due"] is None if due is None else D(str(m["left"])) == due - got), (m, due, got, hist[k])
            for s in {*sale.values()}:          # one sale, never two pairs
                assert sum(state[k] != "cancelled" or k in came_back for k in sale if sale[k] == s) <= 1
            assert D(str(account(env, h, pid)["balance"])) == 0
            o = r.choice([*seen.values()]) if seen else None
            what = r.choice(["order", "price", "price", "pay", "pay", "pay", "give", "void", "anew", "come", "picked", "end", "end", "back"]) if o else "order"
            if o is None and what != "order":
                continue
            k, m = o and o["order_id"], o and o["money"]
            at = o and {"step": o["steps"][-1]["n"]}
            if what in ("order", "anew"):
                if what == "anew" and (state[k] == "cancelled" or live(k)):
                    continue
                p = r.choice([*asks, None])
                kw = {"instead_of": k, "instead_step": at["step"]} if what == "anew" else {}
                kw |= {"price": {**asks[p], "pays": str(total[p])}} if p else {}
                x = send(c, h, eid, get(c, h, pid)["rx"], **kw)
                if x.status_code == 409 and isinstance(x.json()["detail"], dict):
                    x = send(c, h, eid, get(c, h, pid)["rx"], **kw, looked=x.json()["detail"]["lines"])
                if what == "anew" and not p and state[k] != "picked" and sum(cash[sale[k]].values()):
                    assert x.status_code == 409 and "goes over to the new one: enter its price" in x.text
                    continue
                assert x.status_code == 201, x.text
                n = x.json()["order_id"]
                sale[n] = sale[k] if what == "anew" and state[k] != "picked" else n
                cash.setdefault(sale[n], {})
                state[n], hist[n] = "lab", ["lab"]
                if p:
                    agreed[n] = total[p]
                if what == "anew":
                    place[n] = k
                    if state[k] != "picked":
                        over(k)
            elif what == "price":
                p = r.choice([*asks])
                x = c.post(f"/glasses-orders/{k}/price", headers=h["technician"], json={**at, **asks[p], "pays": str(total[p])})
                fine = state[k] != "cancelled"
                assert (x.status_code == 200) == fine, x.text
                if fine:
                    agreed[k] = total[p]
            elif what in ("pay", "give"):
                open_ = D(str(m["left"])) if m["left"] is not None else None
                most = open_ and (open_ if what == "pay" else -open_)
                a = r.choice([most, D("10.00"), D("33.33")]) if most and most > 0 else D(10)
                x = c.post(f"/glasses-orders/{k}/payments", headers=h["frontdesk"], json={"payment_id": (y := str(uuid.uuid4())), "kind": "payment" if what == "pay" else "refund", "amount": str(a), "method": r.choice(["cash", "card"]), "left": str(open_ or 0)})
                fine = bool(most) and 0 < a <= most
                assert (x.status_code == 201) == fine, (x.text, most, a)
                if fine:
                    booked(x, k, a if what == "pay" else -a)
            elif what == "void" and cash[sale[k]]:
                y = r.choice([*cash[sale[k]]])
                x = c.post(f"/payments/{y}/void", headers=h["technician"], json={"payment_id": str(uuid.uuid4()), "reason": "a mistake"})
                fine = sum(cash[sale[k]].values()) - cash[sale[k]][y] >= 0
                assert (x.status_code == 201) == fine, x.text
                if fine:
                    del cash[sale[k]][y]
            elif what in ("come", "picked"):
                kw = {"kind": "came", "unmeasured": True, "reason": "no lensmeter"} if what == "come" else {"kind": "picked"}
                says = None if what == "come" else f"${m['left']:.2f} is left to pay." if (m["left"] or 0) > 0 else f"${-m['left']:.2f} goes back to the patient: too much was paid." if (m["left"] or 0) < 0 else "Nobody has entered a price for these glasses." if m["due"] is None else None
                fine = state[k] == ("lab" if what == "come" else "came")
                x = c.post(f"/glasses-orders/{k}/steps", headers=h["technician"], json={**at, **kw})
                assert (x.status_code == 200) == (fine and not says), x.text
                if fine and says:
                    assert c.post(f"/glasses-orders/{k}/steps", headers=h["technician"], json={**at, **kw, "unpaid": says}).status_code == 200
                if fine:
                    state[k] = "came" if what == "come" else "picked"
                    hist[k].append(state[k])
            elif what == "end":
                got = D(str(m["paid"] or 0))
                back = r.choice([got, D(0), (got / 2).quantize(D("0.01"))])
                now = r.random() < .5
                x = c.post(f"/glasses-orders/{k}/steps", headers=h["technician"], json={**at, "kind": (kind := "returned" if state[k] == "picked" else "cancelled"), "reason": "no more", **({"paid": str(got), "give_back": str(back), "payment_id": (y := str(uuid.uuid4())), **({"method": "cash"} if now else {})} if got else {})})
                fine = state[k] != "cancelled" and (kind == "returned" or not live(k))
                assert (x.status_code == 200) == fine, x.text
                if fine:
                    over(k, got - back if got else 0, kind == "returned")
                    if got and back and now:
                        booked(x, k, -back)
            elif what == "back":
                blocked = state[k] == "cancelled" and (any(state[x] in ("lab", "came") or sale[x] == sale[k] and (state[x] == "picked" or x in came_back) for x in family(k)) or k not in agreed and sum(cash[sale[k]].values()))
                fine = len(hist[k]) > 1 and not live(k) and not blocked
                x = c.post(f"/glasses-orders/{k}/steps", headers=h["technician"], json={**at, "kind": "back"})
                assert (x.status_code == 200) == bool(fine), (x.text, hist[k])
                if fine:
                    hist[k].pop()
                    came_back.discard(k)
                    state[k] = hist[k][-1]
