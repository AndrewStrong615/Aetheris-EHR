"""Contact lenses (app/contact_lenses.py): typed as they stand on the box, trial lenses are no prescription, rows are never changed, and only what counts today is printed."""
import datetime as dt
import os
import random

import psycopg
import pytest

from app import contact_lenses as cl
from tests import test_integrity as base
from tests.test_integrity import h, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_record_copy import paper, words

R = {"brand": "Biofinity", "bc": "8.6", "dia": "14.0", "sph": "-2.25"}
L = {**R, "sph": "-3.00"}


def eye(**x):
    return cl.Eye(**{**R, **x})


# ---------- the rules, without a database ----------

@pytest.mark.parametrize("typed, stored", [
    ({"sph": "-2.25"}, {"sph": -2.25}), ({"sph": "\u22122,25"}, {"sph": -2.25}), ({"sph": "- 2.25"}, {"sph": -2.25}), ({"sph": "+1.5"}, {"sph": 1.5}), ({"sph": "-.75"}, {"sph": -0.75}), ({"sph": "-4"}, {"sph": -4.0}),
    ({"sph": "plano"}, {"sph": 0.0}), ({"sph": "PL"}, {"sph": 0.0}), ({"sph": "0.00"}, {"sph": 0.0}), ({"sph": "-15.50"}, {"sph": -15.5}),
    ({"cyl": "-0.75", "axis": "180"}, {"cyl": -0.75, "axis": 180}), ({"cyl": "-1.25", "axis": "005"}, {"cyl": -1.25, "axis": 5}), ({"cyl": "0"}, {}),
    ({"add": "+2.00"}, {"add": 2.0}), ({"add": "2.50 N"}, {"add": 2.5, "zone": "N"}), ({"add": "High"}, {"add": "high"}), ({"add": "med D"}, {"add": "medium", "zone": "D"}), ({"add": "+1.50d"}, {"add": 1.5, "zone": "D"}),
    ({"bc": "8.60mm", "dia": "14.2 mm"}, {"bc": 8.6, "dia": 14.2}), ({"brand": " biofinity  "}, {"brand": "Biofinity"}), ({"brand": "Custom Scleral 16", "bc": "7.85", "dia": "16"}, {"brand": "Custom Scleral 16", "bc": 7.85, "dia": 16.0})])
def test_what_was_typed_is_what_is_stored(typed, stored):
    got = cl.read(eye(**typed), "od")
    assert got == {"brand": "Biofinity", "bc": 8.6, "dia": 14.0, "sph": -2.25} | stored
    assert cl.read(cl.Eye(**cl.typed(got)), "od") == got                                       # "same as last time" fills in exactly what is on file


@pytest.mark.parametrize("typed, says", [
    ({"sph": "2.25"}, "plus or minus"), ({"sph": ""}, "power is missing"), ({"sph": "-225"}, "more than 30|decimals"), ({"sph": "-2.30"}, "steps of 0.25"), ({"sph": "-15"}, "decimals"), ({"sph": "-31.00"}, "more than 30"), ({"sph": "-2.25 -0.75 x 180"}, "cannot be read"),
    ({"sph": "--2"}, "cannot be read"), ({"sph": "NaN"}, "cannot be read"), ({"sph": "1e1"}, "cannot be read"), ({"sph": "-2.25 OD"}, "cannot be read"), ({"sph": "-\u0662"}, "cannot be read"),
    ({"cyl": "0.75", "axis": "90"}, "plus or minus"), ({"cyl": "+0.75", "axis": "90"}, "minus cylinder"), ({"cyl": "-0.75"}, "needs its axis"), ({"cyl": "-0.75", "axis": "0"}, "needs its axis"), ({"cyl": "-0.75", "axis": "181"}, "needs its axis"), ({"cyl": "-0.75", "axis": "90.5"}, "needs its axis"),
    ({"axis": "90"}, "axis needs a cylinder"), ({"cyl": "-12.00", "axis": "90"}, "more than 10"), ({"add": "-2.00"}, "cannot be read"), ({"add": "9"}, "cannot be read"), ({"add": "2.10"}, "cannot be read"), ({"add": "+2 D N"}, "cannot be read"),
    ({"bc": "14.0", "dia": "8.6"}, "base curve .14.0"), ({"bc": "86"}, "base curve"), ({"bc": ""}, "base curve is missing"), ({"dia": ""}, "diameter is missing"), ({"dia": "142"}, "diameter"), ({"bc": "-8.6"}, "base curve"),
    ({"brand": ""}, "name of the lens is missing"), ({"brand": "-2.25"}, "no name"), ({"brand": "Bio\x00finity"}, "no name")])
def test_what_cannot_be_is_refused_by_name(typed, says):
    with pytest.raises(ValueError, match=says) as wrong:
        cl.read(eye(**typed), "os")
    assert str(wrong.value).startswith("Left eye: ")


def lens(sph, **x):
    return {"brand": "Some Lens", "bc": 8.6, "dia": 14.2, "sph": sph, **x}


@pytest.mark.parametrize("od, os, glasses, before, says", [
    (lens(-2.25), lens(-3), {"od": "-2.25 sphere", "os": "-3.00 sphere"}, None, []),
    (lens(-3), lens(-2), {"od": "-2.00 sphere", "os": "-3.00 sphere"}, None, ["exchanged"]),
    (lens(-3), lens(-2), None, {"od": lens(-2), "os": lens(-3)}, ["exchanged"]),
    (lens(-7.25), lens(-7.25), {"od": "-8.00 sphere", "os": "-8.00 sphere"}, None, []),                     # at the eye -8.00 glasses are -7.25
    (lens(-2.25), lens(-5), {"od": "-2.25 sphere", "os": "-3.00 sphere"}, None, ["Left eye: -5.00 is 2.1 D more minus"]),
    (lens(-3), lens(-1), {"od": "-3.00 sphere", "os": "-3.00 sphere"}, None, []),                            # one eye for reading
    (lens(-3), lens(0.5), {"od": "-3.00 sphere", "os": "-3.00 sphere"}, None, ["plus and the other minus", "Left eye"]),
    (lens(2.25), lens(-2.25), None, None, ["plus and the other minus"]),
    (lens(-2.25), {"none": True}, {"od": "-2.25 sphere", "os": None}, None, []),
    (lens(-3.5), {"none": True}, None, {"od": lens(-2), "os": {"none": True}}, ["Right eye: -3.50 is 1.5 D more minus than the last contact lenses"]),
    (lens(-9, bc=7.8, dia=16.5), {"none": True}, {"od": "-2.00 sphere", "os": None}, None, []),              # a hard lens carries tears: its power says little
    (lens(-2.25), lens(-3), {"od": "nobody can read this", "os": "balance"}, None, []),
    (lens(-2.25) | {"brand": "Biofinity"}, lens(-2.25) | {"brand": "Acuvue Oasys for Astigmatism", "bc": 8.6, "dia": 14.5}, None, None, ["Biofinity is made with base curve 8.6 and diameter 14.0", "no cylinder is written"]),
    (lens(-2.25, cyl=-0.75, axis=90) | {"brand": "MyDay", "bc": 8.4}, {"none": True}, None, None, ["made without a cylinder"]),
    (lens(-2.25) | {"brand": "Acuvue Oasys for Presbyopia", "bc": 8.4, "dia": 14.3}, {"none": True}, None, None, ["has an add"])])
def test_what_is_read_once_more(od, os, glasses, before, says):
    got = cl.look_again(od, os, glasses, before)
    assert len(got) == len(says) and all(any(s in g for g in got) for s in says), got


def test_the_lens_list_passes_its_own_questions():
    for name, (curves, sizes, _, kind) in cl.LENSES.items():
        for b in curves:
            x = cl.read(cl.Eye(brand=name.upper(), bc=b, dia=sizes[0], sph="-2.00", **({"cyl": "-0.75", "axis": "10"} if kind == "toric" else {"add": "low"} if kind == "multifocal" else {})), "od")
            assert x["brand"] == name and not cl.look_again(x, x, None, None)


def test_a_year_is_a_year():
    assert cl.a_year_from(dt.date(2028, 2, 29)) == dt.date(2029, 3, 1) and cl.a_year_from(dt.date(2027, 1, 2)) == dt.date(2028, 1, 2)


# ---------- the routes ----------

BODY = {}


def new_visit(c, h, pid=None):
    eid, pid, _, BODY[eid] = base.new_visit(c, h, pid=pid)
    return eid, pid


def sign(c, h, eid, extra=None, expect=200):
    """As the page does: with the contact lenses that the signing window showed."""
    if "contact_lenses" not in (extra or {}):
        shown = c.post(f"/encounters/{eid}/medication-list", headers=h["provider"], json={"medications": []}).json()["contact_lenses"]
        extra = {**(extra or {}), "contact_lenses": shown["rx"] if shown else "none"}
    r = base.sign(c, h, eid, BODY[eid] | (extra or {}))
    assert r.status_code == expect, r.text
    return r.json()


def put(c, h, eid, who="provider", **x):
    """Writes as the page does: with the row that stands there now, and reading once more what it is asked to."""
    pid = owner_rows(c.env, "SELECT patient_id FROM encounters WHERE encounter_id = %s", eid)[0]["patient_id"]
    now = next((r for r in c.get(f"/patients/{pid}/contact-lenses", headers=h["provider"]).json()["rows"] if r["encounter_id"] == str(eid)), None)
    body = {"was": now and now["rx_id"], **({} if x.get("act") in ("withdraw", "still right") else {"od": R, "os": L, "final": True}), **x}
    r = c.post(f"/encounters/{eid}/contact-lenses", headers=h[who], json=body)
    if r.status_code == 409 and isinstance(r.json()["detail"], dict) and r.json()["detail"]["code"] == "look":
        r = c.post(f"/encounters/{eid}/contact-lenses", headers=h[who], json=body | {"seen": r.json()["detail"]["lines"]})
    return r


@pytest.fixture
def c(env):
    env["client"].env = env
    return env["client"]


def state(c, h, pid, eid):
    return next(r for r in c.get(f"/patients/{pid}/contact-lenses", headers=h["provider"]).json()["rows"] if r["encounter_id"] == str(eid))["standing"]["state"]


def sheet(c, h, eid, who="frontdesk"):
    return c.get(f"/encounters/{eid}/contact-lenses", headers=h[who]).json()


def tasks(env, pid):
    return [r["detail"] for r in owner_rows(env, "SELECT detail FROM tasks WHERE patient_id = %s AND title = 'Contact lens prescription changed: tell the patient' AND status = 'open'", pid)]


def test_from_trial_lenses_to_the_page_the_patient_takes_home(c, env, h):
    eid, pid = new_visit(c, h)
    assert c.get(f"/patients/{pid}/contact-lenses", headers=h["provider"]).json()["rows"] == []
    assert put(c, h, eid, final=None).status_code == 422                                        # trial or prescription: somebody says so
    assert put(c, h, eid, od=None, os=None).status_code == 422
    assert put(c, h, eid, final=False).status_code == 201
    assert state(c, h, pid, eid) == "trial"
    shown = c.post(f"/encounters/{eid}/medication-list", headers=h["provider"], json={"medications": []}).json()["contact_lenses"]
    assert shown["final"] is False and shown["od"] == "Biofinity, -2.25, base curve 8.6, diameter 14.0"
    r = put(c, h, eid, os=None, replacement="month", notes="Not at night.")
    assert r.status_code == 201, r.text
    row, = r.json()["rows"]
    assert row["final"] and row["os"] is None and row["od"]["sph"] == "-2.25" and row["mine"]
    assert sheet(c, h, eid)["state"] == "open" and sheet(c, h, eid)["od"] is None                # nothing to give out before the signature
    # the signing window showed the trial lenses
    draft = sign(c, h, eid, extra={"contact_lenses": shown["rx"]}, expect=409)
    assert "contact lenses" in str(draft)
    sign(c, h, eid, extra={"contact_lenses": row["rx_id"]})
    page = sheet(c, h, eid)
    assert page["state"] is None and page["od"] == {"brand": "Biofinity", "bc": "8.6", "dia": "14.0", "sph": "-2.25", "cyl": "", "axis": "", "add": ""} and page["os"] is None
    assert page["replacement"] == "every month" and page["notes"] == "Not at night." and not page["tell"] and page["physician"]
    until = owner_rows(env, "SELECT expires_on, current_date AS today FROM prescriptions WHERE encounter_id = %s ORDER BY created_at DESC LIMIT 1", eid)[0]
    assert until["expires_on"] == cl.a_year_from(until["today"])
    take_home = c.get(f"/encounters/{eid}/summary", headers=h["frontdesk"]).json()
    assert take_home["content"]["contacts"]["od"]["sph"] == "-2.25"
    assert c.get(f"/encounters/{eid}/contact-lenses", headers=h["biller"]).status_code == 403
    chart = c.get(f"/patients/{pid}", headers=h["provider"]).json()["prescriptions"]
    assert [x["words"] for x in chart] == [{"od": "Biofinity, -2.25, base curve 8.6, diameter 14.0", "os": "no lens"}]
    assert "Biofinity, -2.25, base curve 8.6, diameter 14.0" in words(paper(env, h, pid))


def prescribed(c, h, **x):
    eid, pid = new_visit(c, h)
    assert put(c, h, eid, **x).status_code == 201
    sign(c, h, eid)
    return eid, pid


def test_trial_lenses_are_no_prescription_and_become_one_later(c, env, h):
    eid, pid = prescribed(c, h, final=False)
    page = sheet(c, h, eid)
    assert page["state"] == "trial" and page["od"] is None and "no prescription" in page["tell"][0]
    assert put(c, h, eid).status_code == 422                                                     # signed: why?
    assert put(c, h, eid, reason="They see well and wear them all day.").status_code == 201
    assert sheet(c, h, eid)["state"] is None and not tasks(env, pid)                             # the patient had nothing that is wrong now
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SET session_replication_role = replica")
        eid, pid = prescribed(c, h, final=False)
        conn.execute("UPDATE encounters SET date_of_service = current_date - 181 WHERE encounter_id = %s", (eid,))
        conn.commit()
    assert "new visit" in put(c, h, eid, reason="Fine now.").json()["detail"]


def test_corrected_withdrawn_and_held(c, env, h):
    eid, pid = prescribed(c, h)
    until = sheet(c, h, eid)["until"]
    assert put(c, h, eid, od=L, os=R, reason="The eyes were exchanged.").status_code == 201
    assert sheet(c, h, eid)["od"]["sph"] == "-3.00" and sheet(c, h, eid)["until"] == until and "was corrected" in tasks(env, pid)[0]
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "The right eye is the left one."}).status_code == 201
    page = sheet(c, h, eid)
    assert page["state"] == "held" and page["od"] is None and "Still right" in page["tell"][0]
    assert put(c, h, eid, act="still right").status_code == 201
    assert sheet(c, h, eid)["state"] is None
    assert put(c, h, eid, act="still right").status_code == 409                                  # nothing to confirm
    assert put(c, h, eid, act="withdraw").status_code == 422
    assert put(c, h, eid, act="withdraw", reason="An ulcer.").status_code == 201
    assert sheet(c, h, eid)["state"] == "withdrawn" and len(t := tasks(env, pid)) == 1 and "must not buy" in t[0]
    assert put(c, h, eid, act="withdraw", reason="Again.").status_code == 409
    assert put(c, h, eid, reason="Healed.").status_code == 201 and sheet(c, h, eid)["state"] is None


def test_only_what_stood_on_the_screen_is_replaced_and_what_is_odd_is_read_first(c, env, h):
    eid, pid = new_visit(c, h)
    body = {"was": None, "od": R, "os": {**L, "sph": "+3.00"}, "final": True}
    r = c.post(f"/encounters/{eid}/contact-lenses", headers=h["provider"], json=body)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "look" and "plus and the other minus" in r.json()["detail"]["lines"][0]
    assert c.post(f"/encounters/{eid}/contact-lenses", headers=h["provider"], json=body | {"seen": r.json()["detail"]["lines"]}).status_code == 201
    assert c.post(f"/encounters/{eid}/contact-lenses", headers=h["provider"], json=body | {"os": L}).json()["detail"]["code"] == "changed"
    r = put(c, h, eid, od={**R, "sph": "2.25"}, os={**L, "cyl": "-0.75"})
    assert r.status_code == 422 and "Right eye: " in r.json()["detail"] and "Left eye: " in r.json()["detail"]
    assert put(c, h, eid, who="technician").status_code == 403
    with psycopg.connect(env["owner"]) as conn:      # another physician's visit
        conn.execute("SET session_replication_role = replica")
        other, _ = new_visit(c, h)
        conn.execute("UPDATE encounters SET provider_id = (SELECT user_id FROM users u WHERE u.role = 'provider' AND u.user_id <> encounters.provider_id LIMIT 1) WHERE encounter_id = %s", (other,))
        conn.commit()
    assert put(c, h, other).status_code == 409


def test_the_last_lenses_and_the_glasses_are_compared(c, env, h):
    eid, pid = prescribed(c, h)
    two, _ = new_visit(c, h, pid)
    body = {"was": None, "od": {**R, "sph": "-3.00"}, "os": {**L, "sph": "-2.25"}, "final": True}
    r = c.post(f"/encounters/{two}/contact-lenses", headers=h["provider"], json=body).json()["detail"]
    assert r["code"] == "look" and "exchanged when compared with the last contact lenses" in r["lines"][0]
    assert put(c, h, two).status_code == 201
    assert state(c, h, pid, eid) is None                                                         # the old one counts until the new one is signed
    sign(c, h, two)
    assert state(c, h, pid, eid) == "newer" and state(c, h, pid, two) is None
    assert put(c, h, two, act="withdraw", reason="Wrong lens.").status_code == 201
    assert state(c, h, pid, eid) == "again" and put(c, h, eid, act="still right").status_code == 201 and state(c, h, pid, eid) is None


def test_a_row_is_never_changed(c, env, h):
    eid, pid = new_visit(c, h)
    put(c, h, eid)
    with psycopg.connect(env["owner"]) as conn:
        for q in ("UPDATE prescriptions SET final = false WHERE encounter_id = %s", "UPDATE prescriptions SET withdrawn = true WHERE encounter_id = %s"):
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(q, (eid,))
            conn.rollback()
    sign(c, h, eid)
    with psycopg.connect(env["owner"]) as conn:
        for q in ("DELETE FROM prescriptions WHERE encounter_id = %s", "INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, expires_on, final) SELECT clinic_id, encounter_id, kind, od, os, expires_on, true FROM prescriptions WHERE encounter_id = %s"):
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(q, (eid,))
            conn.rollback()


def test_any_order_of_steps_prints_only_what_counts(c, env, h):
    """Random steps on three visits of one patient against a second, simpler account of what the patient may be given."""
    seed = int(os.environ.get("SEED", 7))
    rnd = random.Random(seed)
    for _ in range(int(os.environ.get("LENS_N", 3))):
        eids, pid, log = [], None, {}
        first, pid = new_visit(c, h)
        eids = [first]
        log[first] = {"signed": 0, "last": None, "note": 0, "at": 0, "was": False}
        clock = 0
        for _ in range(14):
            clock += 1
            e = rnd.choice(eids)
            s = log[e]
            step = rnd.choice(["final", "trial", "withdraw", "still", "sign", "amend", "visit"])
            if step == "visit" and len(eids) < 3 and all(x["signed"] for x in log.values()):
                e = new_visit(c, h, pid)[0]
                eids.append(e)
                log[e] = {"signed": 0, "last": None, "note": 0, "at": 0, "was": False}
            elif step == "sign" and not s["signed"]:
                sign(c, h, e)
                s["signed"], s["was"] = clock, bool(s["last"] and s["last"][0] == "final")
            elif step == "amend" and s["signed"]:
                assert c.post(f"/encounters/{e}/amend", headers=h["provider"], json={"text": "More words."}).status_code == 201
                s["note"] = clock
            elif step in ("final", "trial", "withdraw"):
                sph = f"-{rnd.randrange(4, 24) / 4:.2f}"
                r = put(c, h, e, **({"act": "withdraw"} if step == "withdraw" else {"od": {**R, "sph": sph}, "final": step == "final"}), **({"reason": "a reason"} if s["signed"] else {}))
                ok = step != "withdraw" or s["last"] and s["last"][0] != "withdraw"
                assert (r.status_code == 201) == bool(ok), (seed, step, r.text)
                if ok:
                    s["last"], s["at"] = (step, sph if step != "withdraw" else s["last"][1]), clock
                    s["was"] = s["was"] or bool(s["signed"] and step == "final")      # a prescription of this visit has been in force
            elif step == "still" and s["last"]:
                r = put(c, h, e, act="still right")
                if r.status_code == 201:
                    s["at"] = clock
            for k, e in enumerate(eids):
                s, later = log[e], [log[x] for x in eids[k + 1:]]
                good = (s["signed"] and s["last"] and s["last"][0] == "final" and s["at"] > s["note"] and not any(x["signed"] and x["last"] and x["last"][0] == "final" for x in later)
                        and not any(x["signed"] and x["last"] and x["at"] > s["at"] and (x["last"][0] == "withdraw" and x["at"] > x["signed"] or x["last"][0] == "trial" and x["was"]) for x in later))
                if not s["last"]:
                    continue
                page = sheet(c, h, e)
                assert bool(page.get("od")) == bool(good) and (not good or page["od"]["sph"] == s["last"][1]), (seed, step, page, log)


# ---------- what the separate reviewer found (2027-01-02) ----------

TORIC = {"brand": "Biofinity Toric", "bc": "8.7", "dia": "14.5", "sph": "-2.00", "cyl": "-0.75", "axis": "180"}


def raw(c, h, eid, **b):
    return c.post(f"/encounters/{eid}/contact-lenses", headers=h["provider"], json={"act": "write", "final": True, "was": None, **b})


def printed_page(c, h, eid):
    s = c.get(f"/encounters/{eid}/summary", headers=h["frontdesk"]).json()
    assert c.post(f"/encounters/{eid}/summary/printed", headers=h["frontdesk"], json={"version": s["content"]["version"]}).status_code in (200, 201)
    return lambda: c.get(f"/encounters/{eid}/summary", headers=h["frontdesk"]).json()


@pytest.mark.parametrize("od, os, replacement, says", [
    ({**R, "sph": "-22.5"}, {**L, "sph": "-12.5"}, None, ["very strong", "very strong", "far apart"]),
    (R, {**L, "sph": "-12.50"}, None, ["very strong", "far apart"]),
    ({"brand": "MyDay", "bc": "8.4", "dia": "14.2", "sph": "-2.25"}, None, "month", ["every day"]),
    ({**R, "brand": "Some multifocal", "add": "+2.00 D"}, None, None, ["not for diopters"]),
    ({**R, "brand": "Some multifocal", "add": "+2.00 D"}, {**L, "brand": "Some multifocal", "add": "+2.00 N"}, None, [])])
def test_slips_of_the_hand_are_read_once_more(od, os, replacement, says):
    got = cl.look_again(cl.read(cl.Eye(**od), "od"), cl.read(cl.Eye(**os), "os") if os else {"none": True}, None, None, replacement)
    assert len(got) == len(says) and all(any(s in g for g in got) for s in says), got


def test_exchanged_and_turned_cylinders_are_read_once_more():
    eye_ = lambda **x: cl.read(cl.Eye(**{**TORIC, **x}), "od")      # noqa: E731
    od, os = eye_(), eye_(sph="-1.75", cyl="-1.25", axis="90")
    assert cl.look_again(od, os, None, {"od": od, "os": os}) == []
    got = cl.look_again(os, od, None, {"od": od, "os": os})
    assert len(got) == 1 and "exchanged" in got[0] and "-1.75 -1.25 x 090" in got[0], got
    got = cl.look_again(eye_(axis="18"), eye_(axis="90"), None, {"od": od, "os": eye_()})
    assert len(got) == 1 and "90 degrees" in got[0] and got[0].startswith("Left eye"), got      # 180 and 018 are 18 degrees apart
    assert cl.look_again(eye_(axis="5"), eye_(axis="175"), {"od": "-2.00 -0.75 x 175", "os": "-2.75 +0.75 x 090"}, None) == []      # the same glasses, written with a plus cylinder


@pytest.mark.parametrize("typed", [{"sph": "-2."}, {"bc": "8."}, {"cyl": "0", "axis": "90"}, {"cyl": "plano", "axis": "90"}])
def test_half_typed_numbers_are_refused(typed):
    with pytest.raises(ValueError):
        cl.read(eye(**typed), "od")


def test_an_older_prescription_does_not_come_back_by_itself(c, env, h):
    a, pid = prescribed(c, h)
    b, _ = new_visit(c, h, pid)
    put(c, h, b, od={**R, "sph": "-2.75"}, os={**L, "sph": "-3.50"})
    sign(c, h, b)
    assert sheet(c, h, a)["state"] == "newer"
    put(c, h, b, final=False, od={**R, "sph": "-2.75"}, os={**L, "sph": "-3.50"}, reason="still fitting")
    assert sheet(c, h, a)["state"] == "again"
    put(c, h, b, act="withdraw", reason="red eye")
    assert sheet(c, h, a)["state"] == "again" and "withdrawn by the doctor" in sheet(c, h, b)["tell"][0]
    assert put(c, h, a, act="still right").status_code == 201 and sheet(c, h, a)["state"] is None
    assert "counts now" in tasks(env, pid)[0]


def test_what_was_taken_back_before_the_signature_never_was(c, env, h):
    a, pid = prescribed(c, h)
    b, _ = new_visit(c, h, pid)
    put(c, h, b)
    put(c, h, b, act="withdraw")
    sign(c, h, b)
    assert sheet(c, h, a)["state"] is None and sheet(c, h, a)["tell"] == [] and state(c, h, pid, b) == "back"
    assert c.get(f"/encounters/{b}/contact-lenses", headers=h["frontdesk"]).status_code == 404
    assert not [t for t in c.get(f"/encounters/{b}/summary", headers=h["frontdesk"]).json()["tell"] if "contact" in t]
    assert "A later one was withdrawn" not in words(paper(env, h, pid))


def test_lenses_tried_later_are_named_on_the_older_prescription(c, env, h):
    a, pid = prescribed(c, h)
    b, _ = new_visit(c, h, pid)
    put(c, h, b, final=False)
    sign(c, h, b)
    page = sheet(c, h, a)
    assert page["state"] is None and "were tried at the later visit" in page["tell"][0]
    put(c, h, b, act="withdraw", reason="ulcer, stop all lenses")
    assert sheet(c, h, a)["state"] == "again"


def test_the_desk_is_told_the_newest_state_and_the_year_does_not_grow(c, env, h):
    a, pid = prescribed(c, h)
    with psycopg.connect(env["owner"]) as k:
        k.execute("SET session_replication_role = replica")
        k.execute("UPDATE prescriptions SET expires_on = current_date + 186 WHERE encounter_id = %s", (a,))
    until = sheet(c, h, a)["until"]
    put(c, h, a, act="withdraw", reason="wrong lens")
    assert "withdrawn" in tasks(env, pid)[0]
    assert put(c, h, a, od={**R, "sph": "-2.50"}, reason="new lens chosen").status_code == 201
    page, told = sheet(c, h, a), tasks(env, pid)
    assert page["state"] is None and page["until"] == until and len(told) == 1 and "counts now" in told[0]


def test_the_printed_page_is_out_of_date_only_when_it_is_wrong(c, env, h):
    a, pid = prescribed(c, h, replacement="month")
    now = printed_page(c, h, a)
    assert not now()["printed"]["out_of_date"]
    put(c, h, a, replacement="month", notes="NOT AT NIGHT", reason="forgotten")
    assert now()["printed"]["out_of_date"]
    now = printed_page(c, h, a)
    b, _ = new_visit(c, h, pid)
    put(c, h, b)
    sign(c, h, b)
    assert sheet(c, h, a)["state"] == "newer" and now()["printed"]["out_of_date"] is False


def test_a_chart_two_people_shared_prints_none(c, env, h, monkeypatch):
    from app import join_charts
    a, pid = prescribed(c, h)
    monkeypatch.setattr(join_charts, "mixed_up", lambda *x: "Two people shared this chart.")
    page = sheet(c, h, a)
    assert page["state"] == "mixed" and page["od"] is None and "whose lenses" in page["tell"][0]


def test_a_screen_that_does_not_show_them_signs_nothing(c, env, h):
    eid, pid = new_visit(c, h)
    put(c, h, eid)
    sign(c, h, eid, extra={"contact_lenses": None}, expect=409)
    old = {"kind": "contacts", "od": {"sph": -9, "bc": 8.6, "dia": 14.0}, "os": {"sph": -9, "bc": 8.6, "dia": 14.0}}
    assert c.post(f"/encounters/{eid}/prescriptions", headers=h["provider"], json=old).status_code == 409
    sign(c, h, eid)


def test_still_right_does_not_change_the_day_it_was_written(c, env, h):
    a, pid = prescribed(c, h)
    with psycopg.connect(env["owner"]) as k:
        k.execute("SET session_replication_role = replica")
        k.execute("UPDATE prescriptions SET created_at = created_at - interval '40 days' WHERE encounter_id = %s", (a,))
    written = sheet(c, h, a)["written"]
    c.post(f"/encounters/{a}/amend", headers=h["provider"], json={"text": "One more line."})
    assert put(c, h, a, act="still right").status_code == 201 and sheet(c, h, a)["written"] == written
