"""Operations (app/surgery.py, surgery_routes.py, migration 077): an order becomes a plan, the day makes the visits afterwards, the surgeon signs what was done. Made-up patients, real PostgreSQL."""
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
    return {"diagnosis": "Cataract", "diagnosis_after": None, "day": TODAY, "description": "Clear corneal incision, phacoemulsification, lens in the bag.", "complications": None, "no_complications": True, "implant": None, "no_implant": True, "after": None, **x}


OP = {"surgery_id": 1, "kind": "cataract", "name": "Cataract surgery", "eye": "OS", "planned_on": TODAY, "status": "planned", "after_days": [1, 7, 30]}
LENS = {"model": "SN60WF", "power": 21.5, "cylinder": None, "axis": None, "serial": None}


def again(c, s=OP, **lens):
    return " ".join(surgery.look_again(s, c, {"lens": {"OS": {"state": "stands", "label": "SN60WF +21.5 D", "check": None, **LENS, **lens}}, "facts": {"OD": [], "OS": []}}, [], TODAY))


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
    """`return in n days`, said on the day d after the operation: the visit of its time, never one that would be seen too late."""
    op = TODAY - dt.timedelta(days=1)
    v = [{"recall_id": n, "status": "due", "after_days": n, "operated": op, "due_on": op + dt.timedelta(days=n), "booked": None} for n in (1, 7, 30)]
    at = lambda n, v=v, dos=TODAY: (surgery.same_visit(v, dos, TODAY + dt.timedelta(days=n)) or {}).get("recall_id")      # noqa: E731
    assert [at(n) for n in (1, 3, 5, 6, 7, 8, 14, 21, 22, 28, 30, 36, 37, 90)] == [None, None, 7, 7, 7, None, None, None, 30, 30, 30, 30, None, None]
    before = [{**x, "operated": TODAY + dt.timedelta(days=5), "due_on": TODAY + dt.timedelta(days=5 + x["after_days"])} for x in v]
    assert [at(n, before) for n in (6, 12, 35)] == [None] * 3, "said before the operation it is another visit"
    assert [at(n, [{**x, "operated": None} for x in v]) for n in (1, 6, 29)] == [None] * 3


def test_which_eye_a_text_names():
    for t, e in (("the right upper lid was marked", ["OD"]), ("LE prepped", ["OS"]), ("Os was draped", ["OS"]), ("left corneal incision", ["OS"]), ("the right lens capsule", ["OD"]), ("left in the capsular bag", []), ("The lens was left in the bag", []),
                 ("the cortex was left behind the iris", []), ("a right-handed grip", []), ("right eyelid and left eyelid", ["OD", "OS"]), ("left ptosis", ["OS"]), ("RE: patch", ["OD"]), ("re: the patient", [])):
        assert sorted(surgery._named(t)) == e, t
    for t in ("Cataract surgery left eye, patch the right eye", "Cataract surgery OD and OS", "Cataract surgery left eye, right one later"):
        assert surgery.of_order(t, "OS") is None, t
    assert surgery.of_order("Refer for cataract surgery left eye", "OS") is None


def test_complications_said_in_the_text():
    said = lambda t: "complic" in again(note(description=t)).lower()      # noqa: E731
    for t in ("PCR noted at 4 o'clock.", "There was a PC rent.", "The bag was torn.", "A fragment fell into the vitreous.", "The lens was placed in the sulcus.", "Hyphema at the end.", "Descemet membrane detachment.", "Surgery was not easy and the capsule ruptured.",
              "No difficulty until the posterior capsule tore.", "No sutures. Posterior capsular tear."):
        assert said(t), t
    for t in ("No PCR.", "No posterior capsular rupture or vitreous loss.", "Without zonular dialysis.", "There was no evidence of capsular tear, dropped nucleus or vitreous prolapse.", "No wound leak."):
        assert not said(t), t


def test_what_else_is_read_again_before_signing():
    assert "right eye" in again(note(diagnosis="Nuclear cataract, right eye")) and "right eye" in again(note(diagnosis_after="Cataract OD")) and not again(note(diagnosis="Nuclear cataract, left eye"))
    toric = {"power": 21.5, "cylinder": 2.25, "axis": 90}
    wrote = lambda **x: again(note(implant={**LENS, **toric, **x}, no_implant=False), **toric)      # noqa: E731
    assert not wrote() and wrote(axis=180) and wrote(cylinder=3) and wrote(cylinder=None, axis=None)
    assert any("axis" in x for x in surgery.problems(OP, {**note(no_implant=False, implant={**LENS, **toric, "axis": None})}, TODAY))
    old = note(day=TODAY - dt.timedelta(days=366))
    assert "366 days ago" in again(old, {**OP, "planned_on": None}) and not again(note(), {**OP, "planned_on": None})
    assert any("[PATIENT]" in x for x in surgery.problems(OP, note(description="[PATIENT] was prepped and draped as usual."), TODAY))


def test_which_operations_have_a_lens():
    other = lambda n: surgery.has_lens({"kind": "other", "name": n})      # noqa: E731
    assert other("Phaco with trabeculectomy") and other("Secondary IOL") and other("Lens exchange") and not other("Strabismus surgery") and not surgery.has_lens({"kind": "ptosis", "name": "Ptosis repair"})


def test_a_visit_before_the_operation_is_not_the_one_after_it():
    v = [{"recall_id": 1, "after_days": 1, "status": "done", "seen_on": TODAY, "booked": TODAY, "due_on": TODAY, "also": False}]
    later = TODAY + dt.timedelta(days=7)
    assert [n for n, _ in surgery.steps(OP, later, v, TODAY)["add"]] == [1, 7, 30] and [n for n, _ in surgery.steps(OP, TODAY - dt.timedelta(days=1), v, TODAY)["add"]] == [7, 30]
    assert surgery.steps(OP, TODAY - dt.timedelta(days=10), [], TODAY)["over"] == [1, 7]


# ---------- with the database ----------

def get(env, h, pid, role="provider"):
    r = env["client"].get(f"/patients/{pid}/surgeries", headers=h[role])
    assert r.status_code == 200, r.text
    return r.json()


def op(env, h, pid, eye="OS"):
    return next(s for s in get(env, h, pid)["operations"] if s["eye"] == eye)


def send(env, h, s, what, role="provider", **x):
    return env["client"].post(f"/surgeries/{s['surgery_id']}/{what}", headers=h[role], json={"rev": s["rev"], **({"corrects": s["note"]["version"]} if what == "note" and s["note"] else {}), **x})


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


# ---------- what the separate safety review found ----------

def open_tasks(env, pid, begins, role=None):
    return [t for t in rows(env, "tasks", pid) if t["title"].startswith(begins) and t["status"] == "open" and role in (None, t["role"])]


def add(env, h, pid, table, role="provider", **x):
    r = env["client"].post(f"/patients/{pid}/{table}", headers=h[role], json=x)
    assert r.status_code in (200, 201), r.text
    return r.json()


def test_an_operation_by_hand_goes_to_the_other_chart_with_all_that_belongs_to_it(env, h):
    a, b = two(env, h)
    plan(env, h, b)
    j = joined(env, h, a, b)
    send(env, h, op(env, h, a), "change", mine=True)
    assert write(env, h, op(env, h, a), day=day(-1)).status_code == 201
    first = next(r for r in rows(env, "recalls", a) if r["after_days"] == 1)
    assert env["client"].post(f"/recalls/{first['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": day(1) + "T15:00:00Z"}).status_code == 201
    r = separate(env, h, j)
    assert r.status_code == 200, r.text
    s = op(env, h, b)
    assert s["note"] and [v["after_days"] for v in s["visits"]] == [1, 7, 30] and len(rows(env, "appointments", b)) >= 1 and not get(env, h, a)["operations"]
    assert [t["surgery_id"] for t in rows(env, "treatments", b) if not t["removed_at"]] == [uuid.UUID(s["surgery_id"])] and not rows(env, "treatments", a) and not [r for r in rows(env, "recalls", a) if r["surgery_id"]]
    assert open_tasks(env, b, "Bill the operation", "biller") and not open_tasks(env, a, "Bill the operation")
    for pid in (a, b):
        assert env["client"].post(f"/encounters/{new_visit(env['client'], h, SAY, pid=pid)[0]}/find", headers=h["provider"], json={"ask": "cataract surgery"}).status_code in (200, 404)
        words(paper(env, h, pid))


def test_a_planned_day_that_does_not_fit_the_new_order_never_hides_it(env, h):
    for at, now in ((day(-5), {}), (day(60), {"title": "Cataract surgery left eye today"})):
        pid, _ = order(env, h)
        send(env, h, op(env, h, pid), "change", planned_on=at)
        order(env, h, pid=pid, **now)
        assert staff(env, h, pid) == [now.get("title", "Cataract surgery, left eye")]
    pid, _ = order(env, h)
    send(env, h, op(env, h, pid), "change", planned_on=day(0))
    order(env, h, pid=pid, title="Cataract surgery left eye today")
    assert not staff(env, h, pid) and op(env, h, pid)["wanted_by"]


def test_a_day_later_than_the_order_wanted_is_told_to_the_doctors(env, h):
    pid, _ = order(env, h, title="Cataract surgery left eye today")
    late = lambda: [t["urgent"] for t in open_tasks(env, pid, "Operation booked late", "provider")]      # noqa: E731
    move = lambda role, n: send(env, h, op(env, h, pid), "change", role, planned_on=day(n)).status_code      # noqa: E731
    assert move("frontdesk", 30) == 200 and late() == [True] and move("frontdesk", 31) == 200 and late() == [True]
    assert move("frontdesk", 0) == 200 and late() == [] and move("provider", 30) == 200 and late() == [], "a physician chose that day"
    assert move("frontdesk", 40) == 200 and late() == [True] and write(env, h, op(env, h, pid)).status_code == 201 and late() == []


def test_a_booking_that_ends_after_the_operation_was_called_off_is_not_booked_again(env, h):
    for how in ("cancelled", "no-show"):
        pid, _ = order(env, h)
        send(env, h, op(env, h, pid), "change", planned_on=day(5))
        first = next(r for r in rows(env, "recalls", pid) if r["after_days"] == 1)
        b = env["client"].post(f"/recalls/{first['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": day(6) + "T15:00:00Z"}).json()
        send(env, h, op(env, h, pid), "off", reason="Does not want it")
        assert env["client"].post(f"/appointments/{b['appointment_id']}/status", headers=h["frontdesk"], json={"status": how}).status_code == 200
        assert [r["status"] for r in rows(env, "recalls", pid) if r["after_days"] == 1] == ["closed"] and due(env, pid) == []


def test_calling_it_off_leaves_nobody_without_a_return(env, h):
    pid, _ = order(env, h)
    send(env, h, op(env, h, pid), "off", reason="Cataract is not ripe")
    assert open_tasks(env, pid, "No return visit after the operation was called off", "frontdesk")
    pid, _ = order(env, h, text=SAY + " Return in 3 months.")
    send(env, h, op(env, h, pid), "off", reason="Cataract is not ripe")
    assert not open_tasks(env, pid, "No return visit after"), "their return is on the list"


def test_a_return_ordered_before_the_operation_stays_its_own(env, h):
    pid, _ = order(env, h)
    send(env, h, op(env, h, pid), "change", planned_on=day(20))
    order(env, h, pid=pid, title="OCT macula left eye", text="Lens OS 3+ NS. Assessment: cataract OS. Plan: OCT macula left eye. Return in 3 weeks.")
    assert due(env, pid) == [(1, day(21)), (7, day(27)), (30, day(50))] and [str(r["due_on"]) for r in rows(env, "recalls", pid) if not r["surgery_id"]] == [day(21)]


def test_a_merged_visit_stays_the_only_one_of_its_time(env, h):
    pid, _ = order(env, h)
    assert write(env, h, op(env, h, pid), day=day(-1)).status_code == 201
    order(env, h, pid=pid, title="OCT macula left eye", text="Assessment: cataract OD. Pseudophakia OS. Plan: OCT macula left eye. Return in 1 week.")
    week = lambda: [(r["status"], r["after_days"]) for r in rows(env, "recalls", pid) if str(r["due_on"]) in (day(5), day(6), day(7)) and r["status"] == "due"]      # noqa: E731
    assert week() == [("due", 7)]
    send(env, h, op(env, h, pid), "take-back", reason="A word was wrong")
    assert write(env, h, op(env, h, pid), day=day(-1), reason="Once more").status_code == 201
    assert week() == [("due", 7)]


def test_what_was_said_and_is_not_on_the_lists_stands_before_the_operation(env, h):
    pid, _ = order(env, h)
    at = lambda what: [x["text"] for x in op(env, h, pid)["before"] if x["what"] == what]      # noqa: E731
    add(env, h, pid, "medications", "technician", name="Fragmin", sig="daily", eye="NA")
    m = add(env, h, pid, "medications", "technician", name="Flomax", sig="at night", eye="NA")
    assert at("Blood thinner") == ["Fragmin, on the medication list"] and len(at("Floppy iris")) == 1
    assert env["client"].post(f"/medications/{m['med_id']}/stop", headers=h["provider"], json={"reason": "side effects"}).status_code == 200
    assert len(at("Floppy iris")) == 1 and "stopped on" in at("Floppy iris")[0], "its effect on the iris stays"
    order(env, h, pid=pid, title="OCT macula left eye", text="He is allergic to sulfa. He takes warfrin. Lens OS 3+ NS. Assessment: cataract OS. Plan: OCT macula left eye.")
    assert any("ulfa" in x for x in at("Allergies")) and "nobody has asked yet" not in at("Allergies"), at("Allergies")
    assert any("warfrin" in x or "arfarin" in x for x in at("Blood thinner")), (at("Blood thinner"), [t["title"] for t in rows(env, "tasks", pid)])


def test_another_operation_with_a_lens_and_no_eye_in_its_name(env, h):
    pid = order(env, h, title="OCT macula left eye")[0]
    for n in ("Strabismus surgery right eye", "DMEK OS"):
        assert plan(env, h, pid, kind="other", name=n).status_code == 422
    assert plan(env, h, pid, kind="other", name="Phaco with goniotomy").status_code == 201
    s = op(env, h, pid)
    assert s["has_lens"] and [x for x in s["before"] if x["what"] == "Lens"] and write(env, h, s, implant=None).status_code == 422


def test_my_last_text_names_no_other_patient(env, h):
    pid, _ = order(env, h)
    who = get(env, h, pid)["patient"]
    assert write(env, h, op(env, h, pid), description=f"{who['first_name']} {who['last_name']}, born {who['dob']}, was prepped. Phaco without trouble.").status_code == 201
    text = env["client"].get("/surgeries/my-text/cataract", headers=h["provider"]).json()["text"]
    assert who["last_name"] not in text and str(who["dob"]) not in text and "[PATIENT]" in text
    other, _ = order(env, h)
    r = write(env, h, op(env, h, other), description=text)
    assert r.status_code == 422 and "[PATIENT]" in r.text


def test_only_the_surgeon_takes_a_note_back_and_corrects_the_newest(env, h):
    from tests.test_integrity import owner_rows as sql
    pid, _ = order(env, h)
    done = write(env, h, op(env, h, pid)).json()["operations"][0]
    now = write(env, h, done, reason="Serial number added").json()["operations"][0]
    r = write(env, h, now, reason="Another word", corrects=1)
    assert r.status_code == 409 and "corrected meanwhile" in r.text
    import psycopg
    with psycopg.connect(env["owner"], autocommit=True) as c:
        new = c.execute("INSERT INTO users (clinic_id, email, full_name, role, password_hash) SELECT clinic_id, 'other-surgeon@example.com', 'Dr. Other Surgeon', 'provider', password_hash FROM users WHERE user_id = %s ON CONFLICT (email) DO UPDATE SET role = 'provider', disabled_at = NULL RETURNING user_id", (now["surgeon"],)).fetchone()[0]
        c.execute("ALTER TABLE surgeries DISABLE TRIGGER steps")
        c.execute("UPDATE surgeries SET surgeon = %s WHERE surgery_id = %s", (new, now["surgery_id"]))
        c.execute("ALTER TABLE surgeries ENABLE TRIGGER steps")
        assert send(env, h, now, "take-back", reason="The wrong eye").status_code == 403
        c.execute("UPDATE users SET disabled_at = now() WHERE user_id = %s", (new,))
    assert send(env, h, now, "take-back", reason="The wrong eye").status_code == 200 and sql is not None


def test_visits_that_are_over_when_the_note_comes_are_said(env, h):
    pid = new_visit(env["client"], h, SAY)[1]
    plan(env, h, pid)
    body = {"day": day(-12), "diagnosis": "Nuclear cataract, left eye", "anesthesia": "topical", "implant": {"model": "SN60WF", "power": 21.5}, "description": "Clear corneal incision. Lens in the bag.", "no_complications": True}
    r = send(env, h, op(env, h, pid), "note", **body)
    assert r.status_code == 409 and any("Day 1 and Week 1 after this operation are over already" in x for x in r.json()["detail"]["lines"]), r.text
    assert due(env, pid) == []


def test_a_booked_visit_that_became_late_or_is_in_time_again(env, h):
    pid, _ = order(env, h)
    send(env, h, op(env, h, pid), "change", planned_on=day(20))
    week = next(r for r in rows(env, "recalls", pid) if r["after_days"] == 7)
    late = lambda: len(open_tasks(env, pid, "Return visit booked late"))      # noqa: E731
    env["client"].post(f"/recalls/{week['recall_id']}/schedule", headers=h["frontdesk"], json={"starts_at": day(34) + "T15:00:00Z"})
    assert late() == 1
    send(env, h, op(env, h, pid), "change", "frontdesk", planned_on=day(27))
    assert late() == 0
    send(env, h, op(env, h, pid), "change", "frontdesk", planned_on=day(13))
    assert late() == 1
