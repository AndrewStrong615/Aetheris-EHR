"""The clinic's own glasses shop: frames, orders from a signed prescription, pick-up (app/glasses_shop.py, glasses_shop_routes.py, migration 085). SEED=, SHOP_N= for the random steps."""
import datetime as dt
import os
import random
from types import SimpleNamespace

import pytest

from app import glasses, refraction
from app import glasses_shop as shop
from app.refraction import Lens
from tests.test_glasses import change, ready, signed
from tests.test_integrity import h, owner_rows  # noqa: F401
from tests.test_join_charts import joined, separate
from tests.test_phase1 import env, pytestmark  # noqa: F401

E = glasses.eye
TODAY = dt.date.today()
RX = (E("-2.25 -0.50 x 090 add +2.00"), E("-1.75 sphere add +2.00"))


# ---------- what a lens must hold, and what the lensmeter says ----------

def test_reading_glasses_have_the_add_in_them():
    assert str(shop.made(RX[0], "reading")) == "-0.25 -0.50 x 090" and str(shop.made(RX[0], "distance")) == "-2.25 -0.50 x 090" and shop.made(RX[0], "progressive").add == 2
    assert shop.made({"balance": True}, "reading").balance


@pytest.mark.parametrize("typed, lens", [
    ("-2.25 -0.50 x 90", Lens(-2.25, -.5, 90)), ("-2.25-0.50x90", Lens(-2.25, -.5, 90)), ("\u22122.25 \u22120.50 \u00d7 090 add +2.00", Lens(-2.25, -.5, 90, 2.0)), ("-2.25 -0.50 90", Lens(-2.25, -.5, 90)), ("plano", Lens(0)), ("0.00 -0.12 x 180", Lens(0, -.12, 180)),
    ("+1.06 sph", Lens(1.06)), ("pl -0.75 x 5 add 1.50", Lens(0, -.75, 5, 1.5)), ("- 2.25", Lens(-2.25)), ("-1.00 prism 2 BO 1 bu", Lens(-1, prism=((2.0, "BO"), (1.0, "BU")))), ("+.50", Lens(.5)), ("-1.00 2 bi", Lens(-1, prism=((2.0, "BI"),))),
    *((t, Lens(-2.25, -.5, 90)) for t in ("-2.25 -0.50 axis 90", "-2.25 -0.50 ax 90", "-2.25 -0.50 @ 90", "-2.25 / -0.50 x 90\u00b0", "S -2.25 C -0.50 A 90", "-2.250 -0.500 x 90", "-2.25 D -0.50 D x 90", "-2.25DS -0.50 x 90")), ("-2.25 D", Lens(-2.25)), ("-2.25 0.00 x 0", Lens(-2.25)),
    ("-2.25 -0.50 x 90 add+2.00", Lens(-2.25, -.5, 90, 2.0)), ("-2.25 add 0.00", Lens(-2.25)), ("-1.00 1.5 base in", Lens(-1, prism=((1.5, "BI"),))), ("plano 0.00", Lens(0))])
def test_what_the_lensmeter_says(typed, lens):
    assert shop.reading(typed) == lens


@pytest.mark.parametrize("typed", ["2.25", "-2.25 0.50 x 90", "-2.25 -0.50", "-2.25 -0.50 x 200", "-225", "fine", "", "-2.25 and -1.75", "-2.25 -0.50 x 90 add +9", "-2.25 ok", "-2.25 - 0.50 - 90", "-2.25 0.50", "-2.25 -0.50 x", "S 2.25", "-2.25 -0.50 @ 900"])
def test_a_reading_that_may_mean_something_else_is_asked_again(typed):
    with pytest.raises(ValueError):
        shop.reading(typed)


@pytest.mark.parametrize("want, got, wrong", [
    ("-2.25 -0.50 x 090", "-2.25 -0.50 x 90", []), ("-2.25 -0.50 x 090", "-2.75 +0.50 x 180", []), ("-2.25 -0.50 x 090", "-2.31 -0.44 x 86", []), ("-2.25 -0.50 x 090", "-2.25 -0.50 x 80", ["axis"]), ("-2.25 -0.50 x 090", "+2.25 -0.50 x 90", ["power"]),
    ("-2.25 -0.50 x 090", "-2.25", ["power", "cylinder"]), ("-2.25 sphere", "-2.50", ["power"]), ("-2.25 sphere", "-2.25 -0.25 x 90", ["cylinder"]), ("-1.00 -2.00 x 180", "-1.00 -2.00 x 2", []), ("-1.00 -2.00 x 180", "-1.00 -2.00 x 3", ["axis"]), ("-10.00 sphere", "-10.18", []),
    ("-10.00 sphere", "-10.25", ["power"]), ("-2.25 sphere add +2.00", "-2.25 add +2.00", []), ("-2.25 sphere add +2.00", "-2.25", ["add (not read)"]), ("-2.25 sphere add +2.00", "-2.25 add +2.25", ["add"]), ("-2.25 sphere", "-2.25 add +1", ["add"]),
    ("-1.00 sphere prism 2 BO", "-1.00", ["prism (not read)"]), ("-1.00 sphere prism 2 BO", "-1.00 2 BI", ["prism"]), ("-1.00 sphere prism 2 BO", "-1.00 1.75 BO", []), ("-1.00 sphere", "-1.00 0.25 BO", [])])
def test_what_is_still_the_ordered_lens(want, got, wrong):
    assert shop.off(shop.lens(E(want)), shop.reading(got)) == wrong


def test_no_wrong_lens_passes_and_no_right_one_is_stopped():
    """Random lenses, either way of writing the cylinder: the ordered one always fits, one that is a quarter off in any number never does."""
    r = random.Random(int(os.environ.get("SEED", 7)))
    for _ in range(4000):
        x = Lens(r.randint(-26, 26) / 4, r.choice([0, 0, *(k / 4 for k in range(-16, 17) if k)]), None, r.choice([None, 1.5, 2.25]))
        x = Lens(x.sphere, x.cyl, r.randint(1, 180) if x.cyl else None, x.add)
        other = Lens(x.sphere + x.cyl, -x.cyl, (x.axis + 89) % 180 + 1, x.add) if x.cyl else x
        pro = r.random() < .5
        assert not shop.off(x, other, pro) and not shop.off(other, x, pro)
        bad = r.choice([Lens(x.sphere + .25, x.cyl, x.axis, x.add), Lens(x.sphere - .25, x.cyl, x.axis, x.add), Lens(x.sphere, x.cyl, x.axis, (x.add or 0) + .25)] + ([Lens(x.sphere, x.cyl, (x.axis + 14 + r.randint(1, 120)) % 180 or 180, x.add)] if x.cyl else []))
        assert shop.off(x, bad, pro), (x, bad)


def test_exchanged_lenses_are_named():
    assert "exchanged" in shop.compare(*RX, "distance", Lens(-1.75), Lens(-2.25, -.5, 90))[0]
    assert shop.compare(*RX, "distance", Lens(-2.25, -.5, 90), Lens(-1.75)) == []
    assert shop.compare(RX[0], {"balance": True}, "distance", Lens(-2.25, -.5, 90), Lens(0.0, balance=True)) == []
    out = shop.compare(*RX, "distance", Lens(-2.25, -.5, 90), Lens(-2.25))
    assert out == ["Left lens: power off. It reads -2.25 sphere, ordered is -1.75 sphere."]


def test_lenses_no_reason_makes_right():
    """Exchanged, the wrong sign, or more than half a dioptre off: never kept. A quarter off may be, by somebody who says why."""
    fits = Lens(-1.75)
    for got in (Lens(2.25, -.5, 90), Lens(-3.0, -.5, 90), Lens(-2.25, -1.25, 90), Lens(-2.25, .5, 90)):
        assert shop.never(*RX, "distance", got, fits), got
    for got in (Lens(-2.5, -.5, 90), Lens(-2.25, -.75, 90), Lens(-2.25, -.5, 70), Lens(-2.75, .5, 180)):
        assert not shop.never(*RX, "distance", got, fits), got
    assert shop.never(*RX, "distance", Lens(-1.75), Lens(-2.25, -.5, 90)) and shop.never(*RX, "progressive", Lens(-2.25, -.5, 90, 1.0), Lens(-1.75, add=2.0))


def test_what_is_read_once_more():
    body = SimpleNamespace(material="plastic", pd_od=31, pd_os=31, height_od=None, height_os=None, note=None, use="distance")
    look = lambda age=40, left=1, others=(), rx=RX, **kw: shop.look_again(*rx, SimpleNamespace(**{**vars(body), **kw}), age, left, list(others))
    assert look() == [] and "9" in look(age=9, pd_od=26, pd_os=26)[0] and look(age=9, pd_od=26, pd_os=26, material="trivex") == []
    assert "balance" in look(rx=(RX[0], {"balance": True}))[0] and "none of this frame" in look(left=0)[0] and "1004" in look(others=[1004])[0]
    assert "differ by 4" in look(pd_od=29, pd_os=33)[0] and "unusual" in look(pd_od=25, pd_os=25)[0] and "lens numbers" in look(note="add +2.50 please")[0] and look(note="Thin edges please") == []


# ---------- the clinic ----------

@pytest.fixture()
def on(env, h):  # noqa: F811
    c = env["client"]
    assert c.put("/clinic/glasses-shop", headers=h["admin"], json={"on": True}).status_code == 200
    return c


def get(c, h, pid, role="frontdesk"):  # noqa: F811
    r = c.get(f"/patients/{pid}/glasses", headers=h[role])
    assert r.status_code == 200, r.text
    return r.json()


BODY = {"use": "distance", "material": "polycarbonate", "pd_od": 31.5, "pd_os": 31, "own_frame": "Patient's own, black", "due": str(TODAY + dt.timedelta(days=7))}


def send(c, h, eid, rx, **kw):  # noqa: F811
    return c.post(f"/encounters/{eid}/glasses-orders", headers=h["frontdesk"], json={**BODY, "rx_id": rx["rx_id"], **kw})


def ordered(c, h, eid, pid, **kw):  # noqa: F811
    r = send(c, h, eid, get(c, h, pid)["rx"], **kw)
    assert r.status_code == 201, r.text
    return r.json()


def press(c, h, o, kind, ok=200, **kw):  # noqa: F811
    r = c.post(f"/glasses-orders/{o['order_id']}/steps", headers=h["technician"], json={"kind": kind, "step": o["steps"][-1]["n"], **kw})
    assert r.status_code == ok, r.text
    return r.json()


FITS = {"right": "-2.25 -0.50 x 90", "left": "-1.75"}


def mine(c, h, pid):  # noqa: F811
    r = c.get("/glasses-shop/open", headers=h["frontdesk"])
    assert r.status_code == 200, r.text
    return [o["todo"]["what"] for o in r.json()["rows"] if o["patient_id"] == pid]


def frame(c, h, **kw):  # noqa: F811
    r = c.post("/frames/receive", headers=h["frontdesk"], json={"brand": "Invento", "model": f"M{random.randrange(10**9)}", "colour": "black", "size": "52-18-140", "price": 120, "count": 2, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def left(c, h, f):  # noqa: F811
    return next(x["left"] for x in c.get("/frames", headers=h["technician"]).json() if x["frame_id"] == f["frame_id"])


def test_from_the_signed_prescription_to_the_pick_up(on, h):  # noqa: F811
    c, (eid, pid) = on, signed(on, h)
    f = frame(c, h)
    o = ordered(c, h, eid, pid, frame_id=f["frame_id"], own_frame=None, use="progressive", height_od=18, height_os=18.5)
    assert o["od"] == "-2.25 -0.50 x 090 add +2.00" and o["state"] == "lab" and o["todo"] is None and left(c, h, f) == 1 and mine(c, h, pid) == []
    o = press(c, h, o, "came", right="-2.25 -0.50 x 90 add 2.00", left="-1.75 add 2.00")
    assert o["came"]["wrong"] == [] and mine(c, h, pid) == ["tell"]
    o = press(c, h, o, "told")
    assert mine(c, h, pid) == []
    o = press(c, h, o, "picked")
    assert o["state"] == "picked" and mine(c, h, pid) == [] and left(c, h, f) == 1
    page = c.get("/glasses-shop", headers=h["admin"]).json()
    assert o["order_id"] in [x["order_id"] for x in page["done"]] and o["order_id"] not in [x["order_id"] for x in page["open"]]


def test_lenses_that_differ_are_never_taken_in_silence(on, h):  # noqa: F811
    c, (eid, pid) = on, signed(on, h)
    o = ordered(c, h, eid, pid)
    r = press(c, h, o, "came", 409, right="-1.75", left="-2.25 -0.50 x 90")
    assert r["detail"]["code"] == "differs" and "exchanged" in r["detail"]["lines"][0] and get(c, h, pid)["orders"][0]["state"] == "lab"
    press(c, h, o, "came", 422, right="-2.25 -0.50 x 90")
    press(c, h, o, "came", 422, unmeasured=True)
    back = press(c, h, o, "again", reason="The lenses were exchanged", due=BODY["due"])
    assert back["state"] == "lab" and press(c, h, back, "came", **FITS)["state"] == "came"


def test_kept_although_they_differ_stays_on_file(on, h):  # noqa: F811
    c, (eid, pid) = on, signed(on, h)
    o = press(c, h, ordered(c, h, eid, pid), "came", right="-2.50 -0.50 x 90", left="-1.75", reason="The doctor looked through them and agreed")
    assert "Right lens: power off" in o["came"]["wrong"][0] and o["steps"][-1]["reason"].startswith("The doctor") and o["state"] == "came"


def test_what_differs_or_was_not_measured_is_said_to_whoever_hands_them_out(on, h):  # noqa: F811
    c, (eid, pid) = on, signed(on, h)
    o = press(c, h, ordered(c, h, eid, pid), "came", right="-2.50 -0.50 x 90", left="-1.75", reason="The doctor agreed")
    assert "ordered is -2.25" in o["todo"]["says"] and "kept although" in o["todo"]["says"]
    o = press(c, h, press(c, h, o, "back"), "came", unmeasured=True, reason="the lensmeter is broken")
    assert "not measured" in o["todo"]["says"]
    o = press(c, h, o, "back")
    for right, lft in (("-1.75", "-2.25 -0.50 x 90"), ("+2.25 -0.50 x 90", "-1.75")):          # exchanged, the wrong sign: no reason helps
        d = press(c, h, o, "came", 409, right=right, left=lft)["detail"]
        assert d["never"] and press(c, h, o, "came", 409, right=right, left=lft, reason="The patient likes them")["detail"]["never"]
    assert get(c, h, pid)["orders"][0]["state"] == "lab"


def test_an_order_cancelled_again_took_nobodys_place(on, h):  # noqa: F811
    """Ordered anew by mistake and cancelled: the first pair can go on, be ordered anew once more, and what the doctor said about worn glasses stays on the list."""
    c, (eid, pid) = on, signed(on, h)
    first = ordered(c, h, eid, pid)
    second = ordered(c, h, eid, pid, instead_of=first["order_id"], instead_step=1)
    at = lambda o: next(x for x in get(c, h, pid)["orders"] if x["order_id"] == o["order_id"])  # noqa: E731
    press(c, h, at(first), "back", 409)
    press(c, h, second, "cancelled", reason="Pressed the wrong button")
    assert at(first)["replaced_by"] is None and press(c, h, at(first), "back")["state"] == "lab"
    assert "in its place" in press(c, h, at(second), "back", 409)["detail"]
    worn = press(c, h, press(c, h, at(first), "came", **FITS), "picked")
    assert change(c, h, eid, od="-3.25 -0.50 x 090 add +2.00", os="-1.75 sphere add +2.00").status_code in (200, 201)
    third = ordered(c, h, eid, pid, instead_of=worn["order_id"], instead_step=at(worn)["steps"][-1]["n"])
    assert at(worn)["todo"]["what"] == "changed" and f"order {third['number']} is on its way" in at(worn)["todo"]["says"]      # they still wear the wrong ones and do not know
    press(c, h, at(worn), "again", 409, reason="a scratch", due=BODY["due"]), press(c, h, at(worn), "back", 409)
    assert send(c, h, eid, get(c, h, pid)["rx"], instead_of=worn["order_id"], instead_step=at(worn)["steps"][-1]["n"]).status_code == 409
    third = press(c, h, third, "came", right="-3.25 -0.50 x 90", left="-1.75")
    press(c, h, third, "told")
    assert mine(c, h, pid) == []
    press(c, h, at(third), "cancelled", reason="They want another shop")
    assert mine(c, h, pid) == ["changed"]


def test_a_later_visit_never_hides_the_doctors_word_about_this_pair(on, h):  # noqa: F811
    """Withdrawn or corrected, and then seen again with other numbers: still stopped for good, and "keep them" for the new visit does not answer it."""
    c, (eid, pid) = on, signed(on, h)
    o = press(c, h, ordered(c, h, eid, pid), "came", **FITS)
    signed(c, h, pid=pid, lines=("-3.00 sphere add +2.00", "-1.75 sphere add +2.00"))
    o = press(c, h, get(c, h, pid)["orders"][0], "kept", reason="Wants both pairs", about=get(c, h, pid)["orders"][0]["changed"]["mark"])
    assert change(c, h, eid, od="-2.25 -0.50 x 100 add +2.00", os="-1.75 sphere add +2.00").status_code in (200, 201)
    o = get(c, h, pid)["orders"][0]
    assert o["changed"]["what"] == "corrected" and o["changed"]["firm"] and o["todo"]["hot"]
    press(c, h, o, "told", 409), press(c, h, o, "kept", 409, reason="looks fine", about=o["changed"]["mark"])
    assert change(c, h, eid, withdrawn=True).status_code in (200, 201) and get(c, h, pid)["orders"][0]["changed"]["what"] == "withdrawn"


def test_only_what_goes_into_the_lenses_stops_them_and_still_right_is_no_news(on, h):  # noqa: F811
    c, (eid, pid) = on, signed(on, h)
    far = ordered(c, h, eid, pid)
    far = press(c, h, press(c, h, far, "came", **FITS), "told")
    assert change(c, h, eid, od="-2.25 -0.50 x 090 add +2.50", os="-1.75 sphere add +2.50").status_code in (200, 201)      # only the add: these are distance glasses
    assert get(c, h, pid)["orders"][0]["changed"] is None and mine(c, h, pid) == []
    worn = press(c, h, get(c, h, pid)["orders"][0], "picked")
    assert change(c, h, eid, od="-2.75 -0.50 x 090 add +2.50", os="-1.75 sphere add +2.50").status_code in (200, 201)
    o = get(c, h, pid)["orders"][0]
    press(c, h, o, "kept", reason="Called them", about=o["todo"]["about"])
    assert change(c, h, eid, od="-2.75 -0.50 x 090 add +2.50", os="-1.75 sphere add +2.50", reason="still right").status_code in (200, 201)
    assert mine(c, h, pid) == [] and worn["state"] == "picked"


def test_an_old_screen_does_nothing(on, h):  # noqa: F811
    c, (eid, pid) = on, signed(on, h)
    o = ordered(c, h, eid, pid)
    press(c, h, o, "came", **FITS)
    assert "meanwhile" in press(c, h, o, "cancelled", 409, reason="by mistake")["detail"]


def test_steps_that_make_no_sense_are_refused_and_the_last_can_be_taken_back(on, h):  # noqa: F811
    c, (eid, pid) = on, signed(on, h)
    o = ordered(c, h, eid, pid)
    press(c, h, o, "picked", 409), press(c, h, o, "told", 409), press(c, h, o, "back", 409), press(c, h, o, "kept", 409, reason="because", about="x")
    o = press(c, h, press(c, h, o, "came", **FITS), "picked")
    press(c, h, o, "cancelled", 409, reason="too late")
    o = press(c, h, o, "back")
    assert o["state"] == "came" and press(c, h, o, "back")["state"] == "lab"


@pytest.mark.parametrize("how", ["withdrawn", "corrected", "held"])
def test_the_doctors_later_word_stops_the_glasses(on, h, how):  # noqa: F811
    """Withdrawn, corrected or in doubt: nobody hears that they are ready, nobody gets them, nobody has them made again."""
    c, (eid, pid) = on, signed(on, h)
    o = press(c, h, ordered(c, h, eid, pid), "came", **FITS)
    if how == "held":
        e = c.get(f"/encounters/{eid}", headers=h["provider"]).json()
        assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "OD and OS were swapped."}).status_code in (200, 201), e
    else:
        assert change(c, h, eid, **({"withdrawn": True} if how == "withdrawn" else {"od": "-2.25 -0.50 x 100 add +2.00", "os": "-1.75 sphere add +2.00"})).status_code in (200, 201)
    assert mine(c, h, pid) == ["changed"]
    o = get(c, h, pid)["orders"][0]
    assert o["todo"]["hot"] and o["changed"]["firm"]
    for kind, kw in (("told", {}), ("picked", {}), ("again", {"reason": "once more", "due": BODY["due"]}), ("kept", {"reason": "looks fine", "about": o["changed"]["mark"]})):
        press(c, h, o, kind, 409, **kw)
    rx = get(c, h, pid)["rx"]
    if how == "corrected":
        new = ordered(c, h, eid, pid, instead_of=o["order_id"], instead_step=o["steps"][-1]["n"])
        now = {x["order_id"]: x for x in get(c, h, pid)["orders"]}
        assert now[o["order_id"]]["state"] == "cancelled" and now[o["order_id"]]["replaced_by"] == new["number"] and "x 100" in new["od"] and mine(c, h, pid) == []
        press(c, h, now[o["order_id"]], "back", 409)
    else:
        assert rx["od"] is None and rx["why"] and send(c, h, eid, rx).status_code == 409
        if how == "held":                                                    # the doctor says that it stands: the same numbers, nothing to do but tell them
            assert change(c, h, eid, od="-2.25 -0.50 x 090 add +2.00", os="-1.75 sphere add +2.00", reason="still right").status_code in (200, 201)
            assert mine(c, h, pid) == ["tell"] and press(c, h, get(c, h, pid)["orders"][0], "picked")["state"] == "picked"
        else:
            press(c, h, o, "cancelled", reason="Withdrawn by the doctor")
            assert mine(c, h, pid) == []


def test_glasses_that_are_worn_already_when_the_doctor_corrects_them(on, h):  # noqa: F811
    c, (eid, pid) = on, signed(on, h)
    o = press(c, h, press(c, h, ordered(c, h, eid, pid), "came", **FITS), "picked")
    assert change(c, h, eid, od="-3.25 -0.50 x 090 add +2.00", os="-1.75 sphere add +2.00").status_code in (200, 201)
    assert mine(c, h, pid) == ["changed"]
    o = get(c, h, pid)["orders"][0]
    o = press(c, h, o, "kept", reason="Called, wants to keep them", about=o["changed"]["mark"])
    assert mine(c, h, pid) == []
    assert change(c, h, eid, withdrawn=True).status_code in (200, 201) and mine(c, h, pid) == ["changed"]      # another change is news again


def test_a_later_visit_with_other_numbers_is_asked_about(on, h, env):  # noqa: F811
    c, (eid, pid) = on, signed(on, h)
    o = press(c, h, ordered(c, h, eid, pid), "came", **FITS)
    signed(c, h, pid=pid, lines=("-3.00 sphere add +2.00", "-1.75 sphere add +2.00"))
    o = get(c, h, pid)["orders"][0]
    assert o["changed"]["what"] == "newer" and not o["changed"]["firm"] and mine(c, h, pid) == ["changed"]
    press(c, h, o, "picked", 409)
    o = press(c, h, o, "kept", reason="Wants both pairs", about=o["changed"]["mark"])
    assert mine(c, h, pid) == ["tell"] and press(c, h, o, "picked")["state"] == "picked" and mine(c, h, pid) == []
    eid2, pid2 = signed(c, h)
    ordered(c, h, eid2, pid2)
    signed(c, h, pid=pid2)                                                   # the same numbers once more: nothing to ask
    assert get(c, h, pid2)["orders"][0]["changed"] is None


def test_only_from_a_prescription_that_stands(on, h):  # noqa: F811
    c = on
    eid, pid, _ = ready(c, h)
    assert get(c, h, pid)["rx"] is None and send(c, h, eid, {"rx_id": "00000000-0000-4000-8000-000000000000"}).status_code == 409
    eid, pid = signed(c, h)
    rx = get(c, h, pid)["rx"]
    assert change(c, h, eid, od="-2.50 sphere add +2.00", os="-1.75 sphere add +2.00").status_code in (200, 201)
    assert send(c, h, eid, rx).status_code == 409 and get(c, h, pid)["orders"] == []      # the numbers on the screen are not the ones that count
    eid, pid = signed(c, h, lines=("-2.25 sphere", "-1.75 sphere"))
    assert get(c, h, pid)["rx"]["uses"] == ["distance"] and send(c, h, eid, get(c, h, pid)["rx"], use="reading").status_code == 422


@pytest.mark.parametrize("bad", [{"use": "bifocal"}, {"height_od": 18, "height_os": 18}, {"own_frame": None}, {"frame_id": "00000000-0000-4000-8000-000000000000"}, {"pd_od": 63}, {"pd_od": 31.25}, {"due": str(TODAY - dt.timedelta(days=3))}, {"extras": ["gold"]}, {"material": "glass"}])
def test_an_order_that_cannot_be_made_is_refused(on, h, bad):  # noqa: F811
    eid, pid = signed(on, h)
    assert send(on, h, eid, get(on, h, pid)["rx"], **bad).status_code == 422


def test_what_is_unusual_is_read_once_more(on, h):  # noqa: F811
    c, (eid, pid) = on, signed(on, h)
    f = frame(c, h, count=1)
    ordered(c, h, eid, pid, frame_id=f["frame_id"], own_frame=None)
    r = send(c, h, eid, get(c, h, pid)["rx"], frame_id=f["frame_id"], own_frame=None)
    assert r.status_code == 409 and len(r.json()["detail"]["lines"]) == 2
    assert send(c, h, eid, get(c, h, pid)["rx"], frame_id=f["frame_id"], own_frame=None, looked=r.json()["detail"]["lines"][:1]).status_code == 409
    assert ordered(c, h, eid, pid, frame_id=f["frame_id"], own_frame=None, looked=r.json()["detail"]["lines"])["state"] == "lab" and left(c, h, f) == -1      # a count that cannot be right is shown


def test_late_and_never_picked_up(on, h, env):  # noqa: F811
    c, (eid, pid) = on, signed(on, h)
    o = ordered(c, h, eid, pid)
    owner_rows(env, "UPDATE glasses_orders SET due = current_date - 1 WHERE order_id = %s RETURNING 1", o["order_id"])
    assert mine(c, h, pid) == ["late"]
    o = press(c, h, o, "later", due=str(TODAY + dt.timedelta(days=3)), reason="Lab is behind")
    assert mine(c, h, pid) == []
    o = press(c, h, press(c, h, o, "came", **FITS), "told")
    owner_rows(env, "UPDATE glasses_order_steps SET done_at = done_at - interval '15 days' WHERE order_id = %s AND kind = 'told' RETURNING 1", o["order_id"])
    assert mine(c, h, pid) == ["waiting"] and press(c, h, o, "told") and mine(c, h, pid) == []


def test_a_chart_that_may_hold_two_people(on, h, env, monkeypatch):  # noqa: F811
    c, (eid, pid) = on, signed(on, h)
    o = press(c, h, ordered(c, h, eid, pid), "came", **FITS)
    from app import join_charts
    monkeypatch.setattr(join_charts, "mixed_up", lambda *a: "two people")
    assert get(c, h, pid)["mixed"] and send(c, h, eid, get(c, h, pid)["rx"]).status_code == 409
    press(c, h, o, "picked", 409), press(c, h, o, "told", 409)


def test_switched_off_nobody_sees_anything(on, h):  # noqa: F811
    c, (eid, pid) = on, signed(on, h)
    rx, o = get(c, h, pid)["rx"], ordered(c, h, eid, pid)
    assert "still open" in c.put("/clinic/glasses-shop", headers=h["admin"], json={"on": False}).json()["detail"]
    for x in c.get("/glasses-shop", headers=h["admin"]).json()["open"]:
        if x["state"] not in ("picked", "cancelled"):
            press(c, h, x, "cancelled", reason="test over", frame_back=True)
    for x in c.get("/glasses-shop", headers=h["admin"]).json()["open"]:                  # a patient who wears wrong glasses is not forgotten either
        assert "not settled" in c.put("/clinic/glasses-shop", headers=h["admin"], json={"on": False}).json()["detail"]
        press(c, h, x, "kept", reason="test over", about=x["todo"]["about"])
    assert c.put("/clinic/glasses-shop", headers=h["admin"], json={"on": False}).json() == {"on": False, "open": 0}
    assert get(c, h, pid) == {"on": False} and c.get("/glasses-shop/open", headers=h["technician"]).json() == {"on": False, "rows": [], "open": 0} and send(c, h, eid, rx).status_code == 409
    assert c.put("/clinic/glasses-shop", headers=h["frontdesk"], json={"on": True}).status_code == 403


# ---------- frames ----------

def test_frames_come_in_are_counted_and_corrected(on, h):  # noqa: F811
    c = on
    f = frame(c, h, barcode=str(random.randrange(10**11, 10**12)))
    same = {k: f[k] for k in ("brand", "model", "colour", "size", "barcode", "price")}
    assert frame(c, h, **{**same, "brand": f["brand"].upper(), "price": None}, count=3)["left"] == 5
    assert c.post("/frames/receive", headers=h["frontdesk"], json={**same, "price": 99, "count": 1}).status_code == 409                            # two prices
    assert c.post("/frames/receive", headers=h["frontdesk"], json={"brand": "Other", "model": "X", "barcode": f["barcode"], "count": 1}).status_code == 409
    say = lambda **b: c.post(f"/frames/{f['frame_id']}/count", headers=h["technician"], json=b)
    assert say(left=4, shown=2, reason="counted").status_code == 409 and say(left=4, shown=5, reason="one broke").json()["left"] == 4
    other = frame(c, h)
    fix = lambda **b: c.post(f"/frames/{f['frame_id']}/correct", headers=h["technician"], json={**same, "price": 140, "shown": same, **b})
    assert fix(model=other["model"]).status_code == 409 and fix(barcode=None).json()["price"] == 140
    assert "meanwhile" in fix(price=150).json()["detail"]                    # the screen still shows the old price
    assert fix(price=0, shown={**same, "barcode": None, "price": 140}).json()["price"] == 0


def test_a_pair_ordered_anew_for_the_other_person_is_asked_about_when_the_charts_are_separated(on, h, env):  # noqa: F811
    c, (a_visit, a) = on, signed(on, h)
    first = ordered(c, h, a_visit, a)
    b_visit, b = signed(c, h, lines=("-3.00 sphere add +2.00", "-1.75 sphere add +2.00"))
    join = joined(env, h, a, b)
    new = ordered(c, h, b_visit, a, instead_of=first["order_id"], instead_step=1)
    assert mine(c, h, a) == []
    r = separate(env, h, join)
    assert r.status_code == 200, r.text
    assert [o["order_id"] for o in get(c, h, b)["orders"]] == [new["order_id"]]
    o = get(c, h, a)["orders"][0]
    assert o["order_id"] == first["order_id"] and o["todo"]["what"] == "apart" and mine(c, h, a) == ["apart"] and o["replaced_by"] is None
    assert o["order_id"] in {x["order_id"] for x in c.get("/glasses-shop", headers=h["technician"]).json()["open"]}
    press(c, h, o, "kept", reason="Asked, needs none", about=o["todo"]["about"])
    assert mine(c, h, a) == []


@pytest.mark.parametrize("price", [-1, 1.234, 10000])
def test_a_price_that_is_none(on, h, price):  # noqa: F811
    assert on.post("/frames/receive", headers=h["frontdesk"], json={"brand": "A", "model": "B", "price": price, "count": 1}).status_code == 422


def test_any_order_of_steps_keeps_the_count_and_never_hands_out_wrong_glasses(on, h):  # noqa: F811
    """Random presses, corrections by the doctor and new orders, beside an account of our own: how many frames are left, where each pair stands, and that nobody gets a pair whose numbers are not the ones that count."""
    r, c = random.Random(int(os.environ.get("SEED", 3))), on
    f = frame(c, h, count=9)
    for _ in range(int(os.environ.get("SHOP_N", 4))):
        eid, pid = signed(c, h)
        truth, doubt, taken = ["-2.25 -0.50 x 090 add +2.00", "-1.75 sphere add +2.00"], False, {}      # taken: order -> does it hold one of our frames
        state, numbers, place, one_sale = {}, {}, {}, set()                  # place: order -> the one it was ordered instead of; one_sale: that one was not picked up yet, so both are one sale (test_glasses_checkout)
        live = lambda k: [n for n, old in place.items() if old == k and state[n][-1] != "cancelled"]  # noqa: E731, B023
        for _ in range(14):
            orders = {o["order_id"]: o for o in get(c, h, pid)["orders"]}
            assert {k: o["state"] for k, o in orders.items()} == {k: v[-1] for k, v in state.items()}
            same = {k: all(str(shop.made(E(a), "distance")) == str(shop.made(E(b), "distance")) for a, b in zip(numbers[k], truth)) for k in orders}
            for k, x in orders.items():                                      # whose glasses are wrong is on the list until they have or know of others
                wrong = (doubt or not same[k]) and state[k][-1] != "cancelled" and not (state[k][-1] == "picked" and any(state[n][-1] in ("told", "picked") for n in live(k)))
                assert bool(x["todo"] and x["todo"]["what"] == "changed") == wrong, (x["todo"], state[k])
            what = r.choice(["order", "came", "came", "told", "picked", "picked", "again", "cancelled", "back", "instead", "correct", "still", "withdraw"])
            o = r.choice([*orders.values()]) if orders else None
            if what in ("order", "instead"):
                if what == "instead" and not o:
                    continue
                kw = {"instead_of": o["order_id"], "instead_step": o["steps"][-1]["n"]} if what == "instead" else {}
                ours = r.random() < .6
                kw.update({"frame_id": f["frame_id"], "own_frame": None} if ours else {})
                rx = get(c, h, pid)["rx"]
                x = send(c, h, eid, rx, **kw)
                if x.status_code == 409 and isinstance(x.json()["detail"], dict):
                    x = send(c, h, eid, rx, **kw, looked=x.json()["detail"]["lines"])
                fine = not doubt and not (kw.get("instead_of") and (state[o["order_id"]][-1] == "cancelled" or live(o["order_id"])))
                assert (x.status_code == 201) == fine, x.text
                if fine:
                    k = x.json()["order_id"]
                    state[k], taken[k], numbers[k] = ["lab"], ours, list(truth)
                    if what == "instead":
                        place[k] = o["order_id"]
                        one_sale |= {k} if state[o["order_id"]][-1] != "picked" else set()
                    if what == "instead" and state[o["order_id"]][-1] != "picked":
                        state[o["order_id"]].append("cancelled")
                        taken[o["order_id"]] = taken[o["order_id"]] and not ours
            elif what in ("correct", "still", "withdraw"):
                new = [f"-{r.randint(4, 20) / 4:.2f} sphere add +2.00", truth[1]] if what == "correct" else truth
                x = change(c, h, eid, **({"withdrawn": True} if what == "withdraw" else {"od": new[0], "os": new[1]}))
                if x.status_code in (200, 201):
                    doubt, truth = what == "withdraw", list(new)
            elif o:
                k, kw = o["order_id"], {"came": {"unmeasured": True, "reason": "no lensmeter"}, "again": {"reason": "scratched", "due": BODY["due"]}, "cancelled": {"reason": "changed their mind", "frame_back": True}}.get(what, {})
                x = c.post(f"/glasses-orders/{k}/steps", headers=h["technician"], json={"kind": what, "step": o["steps"][-1]["n"], **kw})
                right = not doubt and same[k]
                now, can = state[k][-1], {"came": ("lab",), "told": ("came", "told"), "picked": ("came", "told"), "again": ("lab", "came", "told", "picked"), "cancelled": ("lab", "came", "told")}
                old = place.get(k) if now == "cancelled" else None
                fine = len(state[k]) > 1 and not live(k) and not (old and (live(old) or state[old][-1] not in (("cancelled",) if k in one_sale else ("cancelled", "picked")))) if what == "back" else now in can[what] and not live(k) and (right or what in ("came", "cancelled"))
                assert (x.status_code == 200) == fine, (what, now, right, x.text)
                if fine and what == "back":
                    gone = state[k].pop()
                    taken[k] = o["frame_id"] is not None if gone == "cancelled" else taken[k]
                elif fine:
                    state[k].append("lab" if what == "again" else what)
                    taken[k] = taken[k] and what != "cancelled"
        f["left"] -= sum(taken.values())
        assert left(c, h, f) == f["left"]
