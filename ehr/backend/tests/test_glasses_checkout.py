"""What a pair of glasses costs, what was paid for it, and a pair that comes back (app/glasses_money.py, glasses_shop_routes.py, migration 087). SEED=, MONEY_N= for the random steps."""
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


def test_the_price_list(on, h):  # noqa: F811
    c = on
    put = lambda who="admin", **b: c.put("/clinic/glasses-prices", headers=h[who], json=b)  # noqa: E731
    assert put("frontdesk", prices={}).status_code == 403 and put(prices={"gold": 5}).status_code == 422 and put(prices={"distance": -1}).status_code == 422 and put(prices={}, tax=30).status_code == 422
    assert put(prices={"distance": "99.5"}, tax="8.250").json() == {"distance": "99.50", "tax": "8.25"} == c.get("/clinic/glasses-prices", headers=h["technician"]).json()
    assert put(prices={}).json() == {} == c.get("/clinic/glasses-prices", headers=h["technician"]).json()


def test_any_order_of_steps_keeps_the_books_right(shop, h, env):  # noqa: F811
    """Random prices, payments, refunds, mistakes, orders anew, returns and take-backs beside an account of our own, kept sale by sale."""
    r, c = random.Random(int(os.environ.get("SEED", 5))), shop
    total = {"none": D(168), "case": D("178.50"), "free": D(0), "less": D("94.50")}
    asks = {"none": {}, "case": {"items": [{"what": "Case", "amount": 10}]}, "free": {"discount": 160, "why": "Our mistake"}, "less": {"discount": 70, "why": "Second pair"}}
    for _ in range(int(os.environ.get("MONEY_N", 5))):
        eid, pid = signed(c, h)
        sale, agreed, state, hist, keeps, cash, place = {}, {}, {}, {}, {}, {}, {}      # order -> sale; order -> price; order -> state; its states; sale -> what is kept of the last end; sale -> {payment: amount}
        carries = lambda s: next((k for k in reversed(sale) if sale[k] == s and state[k] != "cancelled"), next(k for k in reversed(sale) if sale[k] == s))  # noqa: E731, B023
        live = lambda k: [n for n, old in place.items() if old == k and state[n] != "cancelled"]  # noqa: E731, B023
        for _ in range(22):
            seen = {o["order_id"]: o for o in get(c, h, pid)["orders"]}
            for k, o in seen.items():
                m, s = o["money"], sale[k]
                assert o["state"] == state[k] and m["holds"] == (carries(s) == k)
                if m["holds"]:
                    got = sum(cash[s].values(), D(0))
                    due = agreed.get(k) if state[k] != "cancelled" else min(got, keeps.get(s, D(0)))
                    assert D(str(m["paid"])) == got and (m["due"] is None if due is None else D(str(m["left"])) == due - got), (m, due, got, hist[k])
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
                        state[k] = "cancelled"
                        hist[k].append("cancelled")
                        keeps[sale[k]] = D(0)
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
                    cash[sale[k]][y] = a if what == "pay" else -a
            elif what == "void" and cash[sale[k]]:
                y = r.choice([*cash[sale[k]]])
                x = c.post(f"/payments/{y}/void", headers=h["technician"], json={"payment_id": str(uuid.uuid4()), "reason": "a mistake"})
                fine = sum(cash[sale[k]].values()) - cash[sale[k]][y] >= 0
                assert (x.status_code == 201) == fine, x.text
                if fine:
                    del cash[sale[k]][y]
            elif what in ("come", "picked"):
                kw = {"kind": "came", "unmeasured": True, "reason": "no lensmeter"} if what == "come" else {"kind": "picked"}
                says = None if what == "come" else f"${m['left']:.2f} is left to pay." if (m["left"] or 0) > 0 else "Nobody has entered a price for these glasses." if m["due"] is None else None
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
                    state[k] = "cancelled"
                    hist[k].append("cancelled")
                    keeps[sale[k]] = got - back if got else D(0)
                    if got and back and now:
                        cash[sale[k]][y] = -back
            elif what == "back":
                old = place.get(k) if state[k] == "cancelled" else None
                blocked = old and (live(old) or state[old] not in (("cancelled",) if sale[old] == sale[k] else ("cancelled", "picked")))
                fine = len(hist[k]) > 1 and not live(k) and not blocked
                x = c.post(f"/glasses-orders/{k}/steps", headers=h["technician"], json={**at, "kind": "back"})
                assert (x.status_code == 200) == bool(fine), (x.text, hist[k])
                if fine:
                    hist[k].pop()
                    state[k] = hist[k][-1]
