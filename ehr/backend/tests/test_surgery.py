"""Operations (app/surgery.py, surgery_routes.py, migration 075): an order becomes a plan, the day makes the visits afterwards, the surgeon signs what was done. Made-up patients, real PostgreSQL."""
import datetime as dt
import os
import random
import uuid

import pytest

from app import lens_plan, surgery
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_lens_plan import check, put
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_record_copy import paper, words
from tests.test_separate_charts import joined, rows, separate, two
from tests.review_util import sign_confirming

TODAY = dt.date.today()
SAY = "Lens OS 3+ NS. Assessment: cataract OS. Plan: cataract surgery left eye."
day = lambda n: (TODAY + dt.timedelta(days=n)).isoformat()      # noqa: E731


# ---------- the rules, without a database ----------

@pytest.mark.parametrize("title, eye, kind", [
    ("Cataract surgery, left eye", "OS", "cataract"), ("Schedule cataract surgery left eye.", "OS", "cataract"), ("Cataract surgery", "OS", "cataract"), ("Phaco/IOL OD", "OD", "cataract"), ("Cataract extraction with IOL, right eye", "OD", "cataract"),
    ("Cataract surgery both eyes", "OU", "cataract"), ("Left eye cataract surgery", "OS", "cataract"), ("RD repair OD today", "OD", "detachment"), ("Retinal detachment repair left eye this week", "OS", "detachment"), ("DMEK OS", "OS", "cornea"),
    ("Pars plana vitrectomy right eye", "OD", "vitrectomy"), ("Trabeculectomy left eye", "OS", "trabeculectomy"), ("Ahmed valve OD", "OD", "tube"), ("Pterygium excision, right eye", "OD", "pterygium"), ("Ptosis repair both eyes", "OU", "ptosis")])
def test_orders_that_are_an_operation(title, eye, kind):
    assert surgery.of_order(title, eye) == kind


@pytest.mark.parametrize("title, eye", [
    ("Cardiac clearance for cataract surgery", "OS"), ("Cataract surgery left eye", "OD"), ("Cataract surgery OS pending clearance", "OS"), ("Discuss cataract surgery", "OS"), ("Cataract surgery left eye", None), ("Cataract surgery evaluation", "OS"),
    ("Cataract surgery left eye with Dr. Kim", "OS"), ("Prior auth for blepharoplasty", "OU"), ("Postpone cataract surgery left eye", "OS"), ("Cancel cataract surgery", "OS"), ("Cataract surgery right eye first, then left", "OU"), ("No cataract surgery", "OS"),
    ("Cataract surgery right eye in 6 months", "OD"), ("Cataract surgery if vision worse", "OD"), ("YAG capsulotomy left eye", "OS"), ("SLT right eye", "OD"), ("Biometry for cataract surgery", "OS"), ("Cataract surgery consent", "OS"), ("Cataract surgery right then left eye", "OU")])
def test_and_those_that_stay_an_ordinary_order(title, eye):
    assert surgery.of_order(title, eye) is None


def test_every_operation_ends_an_old_lens_plan_or_leaves_it_as_it_should():
    for k, (name, _, _) in surgery.KINDS.items():
        if k != "other":
            assert lens_plan.surgery({"name": name}) if k == "cataract" else lens_plan._another(name), name


def note(**x):
    return {"day": TODAY, "description": "Clear corneal incision, phacoemulsification, lens in the bag.", "complications": None, "no_complications": True, "implant": None, "no_implant": True, "after": None, **x}


OP = {"surgery_id": 1, "kind": "cataract", "name": "Cataract surgery", "eye": "OS", "planned_on": TODAY, "status": "planned", "after_days": [1, 7, 30]}
LENS = {"model": "SN60WF", "power": 21.5, "cylinder": None, "axis": None, "serial": None}


def again(c, s=OP, **lens):
    return " ".join(surgery.look_again(s, c, {"lens": {"OS": {"state": "stands", "label": "SN60WF +21.5 D", "check": None, **LENS, **lens}}, "facts": {"OD": [], "OS": []}}, []))


@pytest.mark.parametrize("text", ["The right eye was prepped and draped.", "Phaco was done OD.", "The posterior capsule ruptured.", "A capsular tear was seen.", "Vitreous loss, anterior vitrectomy.", "An SN60WF +22.0 D was placed.", "A MA60AC lens was placed in the sulcus."])
def test_a_text_that_does_not_fit_is_read_again(text):
    assert again(note(implant=LENS, no_implant=False, description=text)), text


@pytest.mark.parametrize("text", ["The left eye was prepped.", "No vitreous loss.", "The posterior capsule was intact without rupture.", "An SN60WF +21.5 D was placed in the bag.", "There was no capsular tear or vitreous loss.", "2% lidocaine, 2.4 mm incision."])
def test_and_an_ordinary_one_is_not(text):
    assert again(note(implant=LENS, no_implant=False, description=text)) == "", text


def test_the_lens_of_the_note_against_the_plan():
    assert "Planned was SN60WF +21.5 D" in again(note(implant=LENS | {"power": 22.0}, no_implant=False))
    assert "Planned was" in again(note(implant=LENS | {"model": "MA60MA"}, no_implant=False))
    assert surgery.problems(OP, note(no_implant=False), TODAY) == ["Say which lens was put in, or that none was."]
    assert surgery.problems(OP, note(no_complications=False), TODAY) and surgery.problems(OP, note(complications="Small tear."), TODAY) and surgery.problems(OP, note(day=TODAY + dt.timedelta(days=1)), TODAY)


def test_no_two_visits_for_one_return():
    v = [{"recall_id": n, "status": "due", "due_on": TODAY + dt.timedelta(days=n), "booked": None} for n in (6, 29)]
    at = lambda n: (surgery.same_visit(v, TODAY, TODAY + dt.timedelta(days=n)) or {}).get("recall_id")      # noqa: E731
    assert [at(n) for n in (1, 5, 7, 14, 28, 30, 90)] == [None, 6, 6, None, 29, 29, None]


# ---------- with the database ----------

def get(env, h, pid, role="provider"):
    r = env["client"].get(f"/patients/{pid}/surgeries", headers=h[role])
    assert r.status_code == 200, r.text
    return r.json()


def op(env, h, pid, eye="OS"):
    return next(s for s in get(env, h, pid)["operations"] if s["eye"] == eye)


def send(env, h, s, what, role="provider", **x):
    return env["client"].post(f"/surgeries/{s['surgery_id']}/{what}", headers=h[role], json={"rev": s["rev"], **x})


def plan(env, h, pid, role="provider", **x):
    return env["client"].post(f"/patients/{pid}/surgeries", headers=h[role], json={"kind": "cataract", "eye": "OS", **x})


def order(env, h, text=SAY, title="Cataract surgery, left eye", eye="OS", **more):
    eid, pid, _, body = new_visit(env["client"], h, text, pid=more.pop("pid", None))
    r = sign_confirming(env["client"], h["provider"], eid, body | {"orders": [{"title": title, "eye": eye, "kind": "procedure"}]} | more)
    assert r.status_code == 200, r.text
    return pid, eid


def write(env, h, s, role="provider", **x):
    body = {"day": day(0), "diagnosis": "Nuclear cataract, left eye", "anesthesia": "topical", "implant": {"model": "SN60WF", "power": 21.5}, "description": "Clear corneal incision. Phacoemulsification. Lens in the bag.", "no_complications": True, **x}
    r = send(env, h, s, "note", role, **body)
    if r.status_code == 409 and isinstance(r.json()["detail"], dict) and r.json()["detail"]["code"] == "look":
        r = send(env, h, s, "note", role, **body, seen=r.json()["detail"]["lines"])
    return r


def staff(env, h, pid, role="technician"):
    return [t["title"] for t in env["client"].get("/tasks", headers=h[role]).json() if t["patient_id"] == pid]


def due(env, pid, *status):
    return sorted((r["after_days"], str(r["due_on"])) for r in rows(env, "recalls", pid) if r["surgery_id"] and r["status"] in (status or ("due", "scheduled")))


def test_from_the_order_to_the_visits_afterwards(env, h):
    pid, eid = order(env, h)
    s = op(env, h, pid)
    assert (s["kind"], s["status"], s["encounter_id"], s["planned_on"], s["after_days"]) == ("cataract", "planned", eid, None, [1, 7, 30]) and not s["visits"]
    assert not staff(env, h, pid), "the staff have one row for it, the operation"
    assert not [t for t in rows(env, "tasks", pid) if t["title"].startswith("No return interval")], "its visits afterwards come with its day"
    assert [t["operation"] for t in env["client"].get(f"/patients/{pid}", headers=h["provider"]).json()["tasks"] if t["title"].startswith("Cataract")] == [True]
    r = send(env, h, s, "change", "frontdesk", planned_on=day(10), place="Lakeside Surgery Center")
    assert r.status_code == 200, r.text
    assert due(env, pid) == [(1, day(11)), (7, day(17)), (30, day(40))]
    assert {r["reason"] for r in rows(env, "recalls", pid) if r["surgery_id"]} == {"Day 1 after cataract surgery, left eye", "Week 1 after cataract surgery, left eye", "Month 1 after cataract surgery, left eye"}
    lst = [x for x in env["client"].get("/recalls", headers=h["frontdesk"]).json() if x["patient_id"] == pid and x["surgery_id"]]
    assert {x["after_days"]: x["late_after"] for x in lst} == {1: day(11), 7: day(18), 30: day(47)}
    # moved: what was not booked moves with it, what is booked is told once
    first = next(x for x in lst if x["after_days"] == 1)
    assert env["client"].post(f"/recalls/{first['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": day(11) + "T15:00:00Z"}).status_code == 201
    for n in (20, 21):
        assert send(env, h, op(env, h, pid), "change", "frontdesk", planned_on=day(n)).status_code == 200
    told = [t for t in rows(env, "tasks", pid) if t["title"].startswith("Visits after the operation") and t["status"] == "open"]
    assert due(env, pid) == [(1, day(22)), (7, day(28)), (30, day(51))] and len(told) == 1 and surgery.day_words(TODAY + dt.timedelta(days=22)) in told[0]["detail"]
    # back to the day that was booked: nothing to tell any more
    assert send(env, h, op(env, h, pid), "change", "frontdesk", planned_on=day(10)).status_code == 200
    assert not [t for t in rows(env, "tasks", pid) if t["title"].startswith("Visits after the operation") and t["status"] == "open"]


def test_ordered_again_is_one_operation_and_both_eyes_are_two(env, h):
    pid, _ = order(env, h)
    order(env, h, pid=pid)
    assert len(get(env, h, pid)["operations"]) == 1 and not staff(env, h, pid)
    order(env, h, pid=pid, title="Cataract surgery both eyes", eye="OU")
    assert sorted(s["eye"] for s in get(env, h, pid)["operations"]) == ["OD", "OS"]
    r = plan(env, h, pid)
    assert r.status_code == 409 and "planned for the left eye already" in r.text


def test_an_unusual_order_and_an_operated_eye_stay_an_order(env, h):
    pid, _ = order(env, h, title="Cataract surgery left eye pending clearance")
    assert not get(env, h, pid)["operations"] and staff(env, h, pid)
    pid = order(env, h)[0]
    assert write(env, h, op(env, h, pid)).status_code == 201
    order(env, h, pid=pid)
    assert len(get(env, h, pid)["operations"]) == 1 and staff(env, h, pid) == ["Cataract surgery, left eye"]


def test_the_surgeon_signs_and_everything_follows(env, h):
    pid, _ = order(env, h)
    put(env, h, pid, "OS")
    send(env, h, op(env, h, pid), "change", planned_on=day(0))
    before = {x["what"]: x for x in op(env, h, pid)["before"]}
    assert before["Lens"]["text"] == "SN60WF +21.5 D, target -0.25" and before["Allergies"]["text"] == "nobody has asked yet"
    s = op(env, h, pid)
    for role in ("technician", "frontdesk", "biller", "admin"):
        assert write(env, h, s, role).status_code == 403
    assert write(env, h, s, implant=None).status_code == 422
    r = send(env, h, s, "note", day=day(0), diagnosis="Cataract", anesthesia="topical", implant={"model": "SN60WF", "power": 22}, description="The right eye was prepped and draped as usual.", no_complications=True)
    assert r.status_code == 409 and len(r.json()["detail"]["lines"]) == 2 and not rows(env, "operative_notes", pid)
    r = write(env, h, s)
    assert r.status_code == 201, r.text
    done = r.json()["operations"][0]
    assert done["status"] == "done" and dict(map(tuple, done["note"]["lines"]))["Lens"] == "SN60WF +21.5 D" and not done["before"]
    t = rows(env, "treatments", pid)
    assert [(x["name"], x["eye"], str(x["done_on"]), x["encounter_id"]) for x in t] == [("Cataract surgery", "OS", day(0), None)]
    assert [x["status"] for x in rows(env, "tasks", pid) if x["title"] == "Cataract surgery, left eye"] == ["done"]
    assert len([x for x in staff(env, h, pid, "biller") if x.startswith("Bill the operation: cataract surgery, left eye")]) == 1
    assert env["client"].post(f"/treatments/{t[0]['treatment_id']}/remove", headers=h["provider"], json={"reason": "a mistake"}).status_code == 409
    assert write(env, h, s).status_code == 409, "a page from before"
    assert write(env, h, done).status_code == 422, "a correction says what it corrects"
    r = write(env, h, done, reason="Serial number added", implant={"model": "SN60WF", "power": 21.5, "serial": "123"})
    assert r.status_code == 201 and len(rows(env, "treatments", pid)) == 1 and r.json()["operations"][0]["earlier"][0]["version"] == 1
    assert "serial number 123" in words(paper(env, h, pid)) and "Lens in the bag" in env["client"].post(f"/patients/{pid}/look-up", headers=h["provider"], json={"question": "phacoemulsification"}).text
    assert env["client"].get("/surgeries/my-text/cataract", headers=h["provider"]).json()["text"].startswith("Clear corneal")


def test_taken_back_and_written_again(env, h):
    pid, _ = order(env, h)
    s = write(env, h, op(env, h, pid)).json()["operations"][0]
    r = send(env, h, s, "take-back", reason="The wrong eye")
    s = r.json()["operations"][0]
    assert s["status"] == "planned" and not s["note"] and s["earlier"][0]["withdrawn"] and not [t for t in rows(env, "treatments", pid) if not t["removed_at"]]
    assert not [x for x in staff(env, h, pid, "biller") if x.startswith("Bill the")] and [x for x in staff(env, h, pid, "biller") if "taken back" in x]
    assert write(env, h, s, day=day(-1)).status_code == 201
    assert [str(t["done_on"]) for t in rows(env, "treatments", pid) if not t["removed_at"]] == [day(-1)]


def test_called_off(env, h):
    pid, _ = order(env, h)
    send(env, h, op(env, h, pid), "change", planned_on=day(5))
    assert send(env, h, op(env, h, pid), "off", "frontdesk", reason="Does not want it").status_code == 200
    assert op(env, h, pid)["status"] == "off" and due(env, pid) == [] and [t for t in staff(env, h, pid, "provider") if t.startswith("Operation called off")]
    assert [x["status"] for x in rows(env, "tasks", pid) if x["title"] == "Cataract surgery, left eye"] == ["cancelled"]
    assert send(env, h, op(env, h, pid), "change", planned_on=day(6)).status_code == 409 and write(env, h, op(env, h, pid)).status_code == 409
    assert plan(env, h, pid).status_code == 201


def test_a_return_visit_ordered_afterwards_is_not_booked_twice_and_not_lost(env, h):
    pid, _ = order(env, h)
    assert write(env, h, op(env, h, pid), day=day(-1)).status_code == 201
    first = next(r for r in rows(env, "recalls", pid) if r["after_days"] == 1)
    eid, _, _, body = new_visit(env["client"], h, "Assessment: cataract OD. Pseudophakia OS. Plan: return in 1 week.", pid=pid)
    r = sign_confirming(env["client"], h["provider"], eid, body | {"fulfilled_recalls": [str(first["recall_id"])]})
    assert r.status_code == 200, r.text
    assert due(env, pid) == [(7, day(7)), (30, day(29))], "the physician's own day, one visit"
    s = op(env, h, pid)
    assert [(v["name"], v["status"]) for v in s["visits"]] == [("Day 1", "done"), ("Week 1", "due"), ("Month 1", "due")]
    send(env, h, s, "take-back", reason="The wrong patient")
    send(env, h, op(env, h, pid), "off", reason="Never done")
    left = [r for r in rows(env, "recalls", pid) if r["status"] == "due"]
    assert [(str(r["due_on"]), r["surgery_id"]) for r in left if r["encounter_id"]] and len([r for r in left if str(r["due_on"]) == day(7)]) == 1


def test_day_one_is_overlooked_at_once(env, h):
    pid, _ = order(env, h)
    assert write(env, h, op(env, h, pid), day=day(-1)).status_code == 201
    late = lambda: [x for x in env["client"].get("/tasks/overlooked", headers=h["provider"]).json() if x["patient_id"] == pid]      # noqa: E731
    assert late() == []
    import psycopg
    with psycopg.connect(env["owner"], autocommit=True) as c:
        c.execute("UPDATE recalls SET due_on = current_date - 1 WHERE patient_id = %s AND after_days = 1", (pid,))
    assert [(x["title"], x["urgent"]) for x in late()] == [("Return visit not booked: Day 1 after cataract surgery, left eye", True)]


def test_by_hand_without_a_visit(env, h):
    pid = order(env, h, title="OCT macula left eye")[0]
    assert plan(env, h, pid, "technician").status_code == 403 and plan(env, h, pid, kind="other").status_code == 422 and plan(env, h, pid, name="Something").status_code == 422
    r = plan(env, h, pid, kind="other", name="Conjunctival flap", eye="OU")
    assert r.status_code == 201 and len(r.json()["operations"]) == 2
    s = op(env, h, pid)
    assert send(env, h, s, "change", "frontdesk", planned_on=day(-3)).status_code == 422 and send(env, h, s, "change", "frontdesk", after_days=[1]).status_code == 403
    assert send(env, h, s, "change", planned_on=day(3), after_days=[2, 2, 14]).status_code == 200 and due(env, pid) == [(2, day(5)), (14, day(17))]
    a = [x for x in env["client"].get("/recalls", headers=h["frontdesk"]).json() if x["patient_id"] == pid and x["after_days"] == 2][0]
    b = env["client"].post(f"/recalls/{a['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": day(9) + "T15:00:00Z"}).json()
    assert b["late"] is True
    assert send(env, h, op(env, h, pid), "change", after_days=[14]).status_code == 200
    assert [t for t in staff(env, h, pid, "frontdesk") if t.startswith("Visits after the operation")]
    assert pid in {r["patient_id"] for r in env["client"].get("/surgeries/open", headers=h["frontdesk"]).json()["rows"]}


def test_who_sees_what(env, h):
    pid, _ = order(env, h)
    assert write(env, h, op(env, h, pid)).status_code == 201
    desk, biller = get(env, h, pid, "frontdesk")["operations"][0], get(env, h, pid, "biller")["operations"][0]
    assert desk["note"] is None and desk["before"] == [] and biller["note"]["lines"]


def test_rows_never_change(env, h):
    import psycopg
    pid, _ = order(env, h)
    s = write(env, h, op(env, h, pid)).json()["operations"][0]
    with psycopg.connect(env["owner"], autocommit=True) as c:
        for q in ("UPDATE surgeries SET status = 'planned'", "UPDATE surgeries SET eye = 'OD'", "UPDATE surgeries SET status = 'off', off_reason = 'because'"):
            with pytest.raises(psycopg.errors.CheckViolation):
                c.execute(q + " WHERE surgery_id = %s", (s["surgery_id"],))


def test_joined_and_separated(env, h):
    a, b = two(env, h)
    order(env, h, pid=b)
    j = joined(env, h, a, b)
    s = op(env, h, a)
    assert s["before"][0]["what"] == "This patient" and write(env, h, s).status_code == 409
    assert send(env, h, s, "change", "technician", mine=True).status_code == 403 and send(env, h, s, "change", mine=True).status_code == 200
    assert write(env, h, op(env, h, a)).status_code == 201
    assert separate(env, h, j).status_code == 200
    assert not get(env, h, a)["operations"] and op(env, h, b)["status"] == "done"
    assert [t["surgery_id"] for t in rows(env, "treatments", b) if not t["removed_at"]] and not [t for t in rows(env, "treatments", a) if not t["removed_at"]]


@pytest.mark.parametrize("seed", range(int(os.environ.get("SEED", 0)), int(os.environ.get("SEED", 0)) + int(os.environ.get("SURGERY_N", 6))))
def test_any_order_of_steps_leaves_one_visit_for_each_time(env, h, seed):
    """Random days, bookings, notes and take-backs: every wanted visit stands there exactly once, on the day that belongs to the operation, and a booked one that does not fit is told in one task."""
    r, c = random.Random(seed), env["client"]
    pid, _ = order(env, h)
    for _ in range(14):
        s, what = op(env, h, pid), r.choice(["day", "day", "none", "book", "note", "back", "days"])
        if s["status"] == "planned" and what in ("day", "none", "days"):
            x = {"planned_on": None if what == "none" else day(r.randint(0, 40))} if what != "days" else {"after_days": sorted(r.sample([1, 7, 30, 90], r.randint(0, 4)))}
            assert send(env, h, s, "change", **x).status_code == 200
        elif what == "book":
            lst = [x for x in c.get("/recalls", headers=h["frontdesk"]).json() if x["patient_id"] == pid and x["after_days"]]
            if lst:
                x = r.choice(lst)
                assert c.post(f"/recalls/{x['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": f"{max(x['due_on'], day(1))}T15:00:00Z"}).status_code == 201
        elif what == "note" and s["status"] == "planned":
            assert write(env, h, s, day=day(-r.randint(0, 3)), **({"reason": "again"} if s["earlier"] else {})).status_code == 201
        elif what == "back" and s["status"] == "done":
            assert send(env, h, s, "take-back", reason="wrong").status_code == 200
        s = op(env, h, pid)
        live = [v for v in rows(env, "recalls", pid) if v["surgery_id"] and v["status"] in ("due", "scheduled")]
        at = s["day"] and dt.date.fromisoformat(s["day"])
        plain = [v for v in live if v["status"] == "due"]
        assert len({v["after_days"] for v in live}) == len(live)
        assert all(at and v["due_on"] == at + dt.timedelta(days=v["after_days"]) and v["after_days"] in s["after_days"] for v in plain), (seed, what)
        if at:
            assert set(s["after_days"]) <= {v["after_days"] for v in live} | {n for n in s["after_days"] if at + dt.timedelta(days=n + surgery.grace(n)) < TODAY}, (seed, what)
        booked = {str(a["recall_id"]): a["starts_at"].date() for a in rows(env, "appointments", pid) if a["status"] == "scheduled"}
        wrong = [v for v in live if v["status"] == "scheduled" and not (at and v["after_days"] in s["after_days"] and at < booked[str(v["recall_id"])] and abs((booked[str(v["recall_id"])] - at).days - v["after_days"]) <= surgery.grace(v["after_days"]))]
        told = [t for t in rows(env, "tasks", pid) if t["title"].startswith("Visits after the operation") and t["status"] == "open"]
        assert len(told) == bool(wrong), (seed, what, wrong, told)


def test_the_consent_form_is_looked_up_for_the_day_and_the_eye_of_the_operation(env, h):
    c = env["client"]
    pid, eid = order(env, h)
    assert op(env, h, pid)["consent"] is None, "the clinic does not use the forms"
    c.put("/clinic/consents", headers=h["admin"], json={"on": True})
    try:
        assert op(env, h, pid)["consent"]["state"] == "missing"
        form = lambda eye: c.post(f"/patients/{pid}/consents", headers=h["technician"], json={"form": "cataract", "eye": eye, "visit": eid})      # noqa: E731
        sign = lambda: [c.post(f"/consents/{x['id']}/paper", headers=h["technician"]).status_code for x in c.get(f"/patients/{pid}/consents", headers=h["technician"]).json()["lines"] if x["state"] == "waiting"]      # noqa: E731
        assert form("OD").status_code == 201 and sign() == [200]
        s = op(env, h, pid)
        assert s["consent"]["state"] == "missing" and "right eye only" in s["consent"]["note"]
        assert form("OS").status_code == 201
        assert op(env, h, pid)["consent"]["state"] == "missing", "asked for is not signed"
        assert sign() == [200] and op(env, h, pid)["consent"]["state"] == "signed"
        assert send(env, h, op(env, h, pid), "change", "frontdesk", planned_on=day(90)).status_code == 200 and op(env, h, pid)["consent"]["state"] == "signed"
        assert send(env, h, op(env, h, pid), "change", "frontdesk", planned_on=day(91)).status_code == 200
        late = op(env, h, pid)["consent"]
        assert late["state"] == "missing" and "The last one is from" in late["note"], "on the day of the operation it is too old"
    finally:
        c.put("/clinic/consents", headers=h["admin"], json={"on": False})
