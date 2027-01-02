"""The day of an operation in the surgery center (app/surgery_day.py, surgery_day_routes.py, migration 087): the wrong patient, eye, lens, or an allergy nobody heard of must never pass in silence. Made-up patients, real PostgreSQL."""
import datetime as dt
import itertools
import os
import random

import psycopg
import pytest

from app import config
from app import surgery_day as day_of
from tests.test_integrity import h, owner_rows  # noqa: F401
from tests.test_join_charts import register
from tests.test_lens_plan import check, put
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_record_copy import paper, words
from tests.test_separate_charts import joined, separate, two
from tests.test_surgery import TODAY, day, note

LISTS = {"allergies": [], "problems": [], "medications": []}


# ---------- medicines, without a database ----------

def drug(name, *allergies, problems=(), route="iv"):
    lists = {**LISTS, "allergies": [{"allergy_id": str(i), "substance": a, "reaction": None} for i, a in enumerate(allergies)], "problems": [{"problem_id": str(i), "code": None, "description": p, "eye": None, "status": "active"} for i, p in enumerate(problems)]}
    return day_of.check_drug(name, "OD", route, lists)


@pytest.mark.parametrize("name, allergy", [
    ("midazolam", "midazolam"), ("Versed", "midazolam"), ("midazolam", "Versed"), ("fentanyl", "fentanyl"), ("propofol", "eggs"), ("Diprivan", "soy"), ("Diprivan 1%", "egg allergy"), ("ondansetron", "Zofran"), ("cefuroxime", "cephalosporins"), ("Ancef", "Keflex"),
    ("moxifloxacin", "Cipro"), ("moxifloxacin intracameral", "fluoroquinolones"), ("lidocaine 2%", "lidocaine"), ("lidocaine", "Xylocaine"), ("acetazolamide", "sulfa"), ("Betadine 5%", "iodine"), ("ketorolac", "NSAIDs"), ("epinephrine", "sulfites"), ("trypan blue", "VisionBlue"),
    ("hyaluronidase", "Hylenex"), ("fentanyl and midazolam", "Versed"), ("lidocaine with epinephrine", "sulfites"), ("propofol", "anesthesia"), ("midazolam", "anaesthetics")])
def test_an_allergy_is_a_stop(name, allergy):
    assert [x for x in drug(name, allergy) if x["level"] == "stop"], (name, allergy, drug(name, allergy))


@pytest.mark.parametrize("name, allergy", [("fentanyl", "codeine"), ("fentanyl", "morphine"), ("midazolam", "Valium"), ("bupivacaine", "lidocaine"), ("ropivacaine", "lidocaine"), ("cefuroxime", "penicillin"), ("remifentanil", "opioids"), ("Flubbox", "latex"), ("fentanyl", "flubbox"), ("fentanyl Flubbox", "latex"), ("midazolan", "latex")])
def test_what_is_near_or_cannot_be_compared_is_said(name, allergy):
    assert drug(name, allergy), (name, allergy)


@pytest.mark.parametrize("name, allergies", [("midazolam", ["latex"]), ("fentanyl", ["penicillin"]), ("propofol", ["sulfa"]), ("lidocaine", ["latex", "penicillin"]), ("ondansetron", []), ("moxifloxacin", ["sulfa"]), ("trypan blue", ["sulfa"]), ("tropicamide", []), ("Betadine", ["latex"]), ("fentanyl", []), ("phenylephrine and ketorolac", ["latex"])])
def test_an_ordinary_one_asks_nothing(name, allergies):
    assert drug(name, *allergies) == [], drug(name, *allergies)


# ---------- the clinic ----------

@pytest.fixture
def center(env, h):  # noqa: F811
    c = env["client"]
    assert c.put("/clinic/surgery-center", headers=h["admin"], json={"on": True}).json() == {"on": True}
    yield c
    c.put("/clinic/surgery-center", headers=h["admin"], json={"on": False})


_days = itertools.count()
NOW = f"{dt.datetime.now(dt.timezone.utc):%H:%M}"      # the tests' clinics live in UTC
EARLY = "00:00"                                        # always over


def planned(env, h, eye="OD", kind="cataract", on=0, anesthesia="sedation", asked=True):      # noqa: F811
    c, pid = env["client"], register(env, h, dob=str(dt.date(1930, 3, 1) + dt.timedelta(days=next(_days))))["patient_id"]      # a birthday of their own: two alike on one day are said
    op = c.post(f"/patients/{pid}/surgeries", headers=h["provider"], json={"kind": kind, "eye": eye}).json()["operations"][0]
    op = c.post(f"/surgeries/{op['surgery_id']}/change", headers=h["provider"], json={"rev": op["rev"], "planned_on": day(on), "anesthesia": anesthesia}).json()["operations"][0]
    if asked:
        gone(env, h, pid)
    return pid, op


def gone(env, h, pid):      # noqa: F811
    shown = [a["allergy_id"] for a in env["client"].get(f"/patients/{pid}", headers=h["technician"]).json()["allergies"]]
    assert env["client"].post(f"/patients/{pid}/asked", headers=h["technician"], json={"list": "allergies", "shown": shown}).status_code in (200, 201)


def born(env, pid):      # noqa: F811
    return str(owner_rows(env, "SELECT dob FROM patients WHERE patient_id = %s", pid)[0]["dob"])


def get(env, h, op, who="technician"):      # noqa: F811
    r = env["client"].get(f"/surgeries/{op['surgery_id']}/day", headers=h[who])
    assert r.status_code == 200, r.text
    return r.json()


def write(env, h, op, part, who=None, press=False, **x):      # noqa: F811
    """One entry as the page sends it. press: whatever is to be read has been read."""
    who = who or ("provider" if part in ("anesthesia", "release") else "technician")
    body = {"rev": get(env, h, op)["operation"]["rev"], "part": part, "at": EARLY, **x}
    r = env["client"].post(f"/surgeries/{op['surgery_id']}/day", headers=h[who], json=body)
    if press and r.status_code == 409 and r.json()["detail"].get("code") == "look":
        r = env["client"].post(f"/surgeries/{op['surgery_id']}/day", headers=h[who], json={**body, "seen": [x["text"] for x in r.json()["detail"]["lines"]], **({"despite": "the surgeon has decided"} if part == "timeout" and r.json()["detail"]["stops"] else {})})
    return r


def arrival(env, pid, eye="OD", **x):      # noqa: F811
    return {"birthday": born(env, pid), "says": eye, "marked": eye, "ate": NOW, "drank": NOW, "escort": "her son", "sys": 130, "dia": 80, "pulse": 70, "spo2": 98, **x}


SURE = {"kind": "sedation", "asa": 2, "airway": 2, "agreed": True}


def texts(r):
    d = r.json()["detail"]
    return " ".join(x["text"] for x in d["lines"]) if isinstance(d, dict) and "lines" in d else str(d)


def test_a_whole_day(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    put(env, h, pid, eye="OD")
    assert check(env, h, pid, eye="OD", birthday=born(env, pid))["result"] == "same"
    row = lambda: next((x for x in center.get("/surgeries/open", headers=h["technician"]).json()["days"] if x["patient_id"] == pid), None)      # noqa: E731
    assert row()["next"] == "arrival" and row()["arrived"] is None
    page = write(env, h, op, "arrival", **arrival(env, pid))
    assert page.status_code == 201, page.text
    assert row()["waits"] == "anesthesia" and row()["arrived"] == EARLY
    assert write(env, h, op, "anesthesia", who="technician", **SURE).status_code == 403
    r = write(env, h, op, "anesthesia", **SURE)      # ate just now, by the clock of the arrival that is the day before
    assert r.status_code == 201 or "hours are over" in texts(r)
    assert write(env, h, op, "anesthesia", press=True, **SURE).status_code in (201, 409)
    r = write(env, h, op, "timeout", birthday=born(env, pid), eye="OD", present="Dr. Demo, R. Nurse")
    assert r.status_code == 201 or not r.json()["detail"]["stops"], r.text
    r = write(env, h, op, "timeout", press=True, birthday=born(env, pid), eye="OD", present="Dr. Demo, R. Nurse")
    for what in ("surgery_start", "surgery_end"):
        assert write(env, h, op, "moment", what=what).status_code == 201
    assert write(env, h, op, "drug", name="midazolam", dose="1 mg", route="iv").status_code == 201
    assert write(env, h, op, "vitals", sys=128, dia=78, pulse=66, spo2=99).status_code == 201
    assert row()["waits"] == "release"
    assert write(env, h, op, "home", escort="her son", told=True, pain=1).status_code == 409                     # no physician said so, and the first visit is not booked
    assert write(env, h, op, "release").status_code == 201
    r = write(env, h, op, "home", escort="her son", told=True, pain=1)
    assert texts(r) == "The first visit after the operation is not booked yet."
    page = write(env, h, op, "home", press=True, escort="her son", told=True, pain=1).json()
    assert [s["state"] for s in page["steps"]] == ["done"] * 5 and row() is None
    # the surgeon's note knows the kind of anesthesia, and the record is found again everywhere
    s = center.get(f"/patients/{pid}/surgeries", headers=h["provider"]).json()["operations"][0]
    assert s["center"]["anesthesia"] == "sedation" and s["center"]["home"] and not s["center"]["stops"]
    assert "Day of surgery" in words(paper(env, h, pid)) and "midazolam 1 mg, into a vein" in words(paper(env, h, pid))


def test_switched_off_nobody_sees_it(env, h):  # noqa: F811
    c = env["client"]
    pid, op = planned(env, h)
    assert c.get("/clinic/surgery-center", headers=h["frontdesk"]).json() == {"on": False}
    assert c.get("/surgeries/open", headers=h["technician"]).json()["days"] == []
    assert c.get(f"/patients/{pid}/surgeries", headers=h["provider"]).json()["operations"][0]["center"] is None
    assert write(env, h, op, "arrival", **arrival(env, pid)).status_code == 409


def test_the_wrong_patient(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    for part, x in (("arrival", arrival(env, pid, birthday="1931-01-01")), ("arrival", {k: v for k, v in arrival(env, pid).items() if k != "birthday"}), ("timeout", {"birthday": "1931-01-01", "eye": "OD", "present": "all"})):
        r = write(env, h, op, part, press=True, **x)
        assert r.status_code in (409, 422) and "ristband" in r.text, r.text
        assert r.status_code == 422 or r.json()["detail"]["code"] == "stop"
    assert get(env, h, op)["entries"] == []


def test_the_wrong_eye(env, h, center):  # noqa: F811
    pid, op = planned(env, h, eye="OD")
    r = write(env, h, op, "arrival", **arrival(env, pid, says="OS"))
    assert "named the LEFT EYE" in texts(r) and get(env, h, op)["entries"] == []
    assert write(env, h, op, "arrival", press=True, **arrival(env, pid, says="OS", marked="OS")).status_code == 201      # it is written down, and stays a stop
    for who in ("technician", "provider"):
        assert any("LEFT EYE is marked" in x for x in next(x for x in center.get("/surgeries/open", headers=h[who]).json()["days"] if x["patient_id"] == pid)["stops"])
    r = write(env, h, op, "timeout", press=True, birthday=born(env, pid), eye="OS", present="all")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "stop"
    r = write(env, h, op, "timeout", birthday=born(env, pid), eye="OD", present="all")
    seen = [x["text"] for x in r.json()["detail"]["lines"]]
    assert r.json()["detail"]["stops"] and write(env, h, op, "timeout", birthday=born(env, pid), eye="OD", present="all", seen=seen).status_code == 409      # read, but no reason given
    r = write(env, h, op, "moment", what="surgery_start")
    assert "no time-out is written down" in texts(r) and "LEFT EYE is marked" in texts(r)
    # the arrival is corrected, and the stops are gone
    old = get(env, h, op)["entries"][0]["entry_id"]
    x = {k: v for k, v in arrival(env, pid).items() if k != "birthday"}
    assert write(env, h, op, "arrival", corrects=old, **x).status_code == 422                    # no reason
    assert write(env, h, op, "arrival", corrects=old, reason="marked again", **x).status_code == 201
    assert write(env, h, op, "arrival", corrects=old, reason="marked again", **x).status_code == 409      # that one was corrected already
    page = get(env, h, op)
    assert not [w for w in page["watch"] if w["what"] == "Eye"] and page["past"][0]["why"] == "marked again" and len(page["entries"]) == 1


def test_the_wrong_lens(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    at = lambda: " ".join(w["text"] for w in get(env, h, op)["watch"])      # noqa: E731
    assert "no lens planned yet" in at()
    put(env, h, pid, eye="OD")
    assert "Nobody has compared the lens box" in at()
    assert check(env, h, pid, eye="OD", power=12.0, birthday=born(env, pid))["result"] == "stop"
    assert "NOT this plan" in at()
    r = write(env, h, op, "timeout", birthday=born(env, pid), eye="OD", present="all")
    assert r.json()["detail"]["stops"] and "NOT this plan" in texts(r)
    assert check(env, h, pid, eye="OD", birthday=born(env, pid))["result"] == "same"
    assert "NOT this plan" not in at() and "compared the lens box" not in at()


def test_allergies(env, h, center):  # noqa: F811
    pid, op = planned(env, h, asked=False)
    assert "Nobody has gone through the allergy list" in texts(write(env, h, op, "timeout", birthday=born(env, pid), eye="OD", present="all"))
    assert "Nobody has gone through" in texts(write(env, h, op, "drug", name="midazolam", dose="1 mg", route="iv"))
    center.post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": "midazolam", "reaction": "hives"})
    gone(env, h, pid)
    r = write(env, h, op, "drug", name="Versed", dose="1 mg", route="iv")
    assert r.status_code == 409 and "documented allergy to midazolam" in texts(r) and get(env, h, op)["entries"] == []
    assert "midazolam (hives)" in texts(write(env, h, op, "timeout", birthday=born(env, pid), eye="OD", present="all"))      # read out loud
    assert write(env, h, op, "drug", press=True, name="Versed", dose="1 mg", route="iv").status_code == 201
    assert "documented allergy to midazolam" in str(get(env, h, op)["entries"][0]["lines"])              # what stood there is kept beside it


def test_only_its_own_day(env, h, center):  # noqa: F811
    pid, op = planned(env, h, on=3)
    r = write(env, h, op, "arrival", **arrival(env, pid))
    assert r.status_code == 409 and "is planned for" in r.text
    rev = get(env, h, op)["operation"]["rev"]
    center.post(f"/surgeries/{op['surgery_id']}/change", headers=h["technician"], json={"rev": rev, "planned_on": day(0)})
    assert write(env, h, op, "arrival", **arrival(env, pid)).status_code == 201
    rev = get(env, h, op)["operation"]["rev"]
    move = lambda: center.post(f"/surgeries/{op['surgery_id']}/change", headers=h["frontdesk"], json={"rev": rev, "planned_on": day(5)})      # noqa: E731
    assert move().status_code == 409 and "gone home" in move().text
    assert write(env, h, op, "home", press=True, told=True).status_code == 201
    assert move().status_code == 200
    page = get(env, h, op)
    assert page["entries"] == [] and len(page["past"]) == 2 and page["steps"][0]["state"] == "next"      # nothing of that day counts for the new one


def test_times_numbers_and_what_is_missing(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    late = f"{dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=30):%H:%M}"
    if late > NOW:
        assert "still to come" in write(env, h, op, "vitals", at=late, pulse=70).text
    for bad in ({}, {"sys": 120}, {"sys": 80, "dia": 120}, {"pulse": 2}, {"pulse": 70, "at": "7:5"}, {"pulse": 70, "at": "24:00"}):
        assert write(env, h, op, "vitals", **bad).status_code == 422, bad
    assert "upper blood pressure 205" in texts(write(env, h, op, "vitals", sys=205, dia=90))
    assert "oxygen 88%" in texts(write(env, h, op, "vitals", spo2=88))
    assert write(env, h, op, "moment", what="surgery_end").status_code == 201
    assert write(env, h, op, "moment", what="surgery_end").status_code == 409                      # one of each
    page = get(env, h, op)
    assert any("no anesthesia check" in w["text"].lower() for w in page["watch"])


@pytest.mark.parametrize("ate, arrived, until, hours, here", [("22:00", "07:00", "09:00", 11, []), ("06:00", "07:00", "09:00", 3, []), ("07:30", "07:00", "09:00", 25.5, []), ("07:30", "07:00", "09:00", 1.5, ["ate"])])
def test_hours_without_food(ate, arrived, until, hours, here):
    """The last one: a meal in the waiting room is no meal of the day before."""
    c = {"ate": ate, "at": arrived, "here": here}
    assert day_of._hours(c, "ate", until) == hours and day_of.before_arrival(c, "ate").endswith("after arriving" if here else "the day before" if ate > arrived else "AM")


def test_topical_needs_no_anesthesia_step(env, h, center):  # noqa: F811
    pid, op = planned(env, h, anesthesia="topical")
    page = write(env, h, op, "arrival", press=True, **{k: v for k, v in arrival(env, pid).items() if k not in ("ate", "drank")}).json()
    assert [s["state"] for s in page["steps"]] == ["done", "skip", "next", "later", "later"] and not [w for w in page["watch"] if w["what"] in ("Anesthesia", "Food and drink")]


def test_called_off_on_the_day_the_patient_still_goes_home(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    write(env, h, op, "arrival", press=True, **arrival(env, pid))
    center.post(f"/surgeries/{op['surgery_id']}/off", headers=h["provider"], json={"rev": get(env, h, op)["operation"]["rev"], "reason": "high blood pressure"})
    here = lambda: [x for x in center.get("/surgeries/open", headers=h["technician"]).json()["days"] if x["patient_id"] == pid]      # noqa: E731
    assert here()[0]["next"] == "home"
    assert write(env, h, op, "timeout", birthday=born(env, pid), eye="OD", present="all").status_code == 409
    assert write(env, h, op, "home", press=True, told=True).status_code == 201 and here() == []


def test_the_operative_note_hears_of_it(env, h, center):  # noqa: F811
    pid, op = planned(env, h, kind="pterygium")
    write(env, h, op, "arrival", press=True, **arrival(env, pid))
    body = {"rev": get(env, h, op)["operation"]["rev"], "day": day(0), "diagnosis": "Pterygium", "anesthesia": "topical", "description": "Removed, conjunctiva closed with glue.", "no_complications": True}
    r = center.post(f"/surgeries/{op['surgery_id']}/note", headers=h["provider"], json=body)
    assert r.status_code == 409 and "Day of surgery: no time-out is written down." in r.json()["detail"]["lines"]


def test_charts_joined_and_separated(env, h, center):  # noqa: F811
    c, (kept, other) = center, two(env, h)
    op = c.post(f"/patients/{other}/surgeries", headers=h["provider"], json={"kind": "pterygium", "eye": "OD"}).json()["operations"][0]
    op = c.post(f"/surgeries/{op['surgery_id']}/change", headers=h["provider"], json={"rev": op["rev"], "planned_on": day(0)}).json()["operations"][0]
    assert write(env, h, op, "vitals", pulse=70).status_code == 201
    join = joined(env, h, kept, other)
    assert write(env, h, op, "vitals", pulse=71).status_code == 409 and "Two charts" in write(env, h, op, "vitals", pulse=71).text
    assert str(owner_rows(env, "SELECT patient_id FROM surgery_entries WHERE surgery_id = %s", op["surgery_id"])[0]["patient_id"]) == kept
    separate(env, h, join)
    assert str(owner_rows(env, "SELECT patient_id FROM surgery_entries WHERE surgery_id = %s", op["surgery_id"])[0]["patient_id"]) == other


def test_two_alike_on_one_day(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    assert "same last name" not in str(get(env, h, op)["watch"])
    twin = register(env, h, dob=born(env, pid))["patient_id"]
    x = center.post(f"/patients/{twin}/surgeries", headers=h["provider"], json={"kind": "pterygium", "eye": "OD"}).json()["operations"][0]
    center.post(f"/surgeries/{x['surgery_id']}/change", headers=h["provider"], json={"rev": x["rev"], "planned_on": day(0)})
    assert "same last name or birthday" in texts(write(env, h, op, "arrival", **arrival(env, pid)))


def test_who_gives_the_anesthesia(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    doctor = op["surgeon"]
    set_to = lambda who, x: center.post(f"/surgeries/{op['surgery_id']}/change", headers=h[who], json={"rev": get(env, h, op)["operation"]["rev"], "anesthetist": x})      # noqa: E731
    assert set_to("frontdesk", doctor).status_code == 200 and get(env, h, op)["operation"]["anesthetist"] == doctor
    nurse = str(owner_rows(env, "SELECT user_id FROM users WHERE email = 'technician@demo.example'")[0]["user_id"])
    assert set_to("provider", nurse).status_code == 422 and set_to("provider", None).status_code == 200


def test_nothing_written_ever_changes(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    write(env, h, op, "vitals", pulse=70)
    for sql in ("UPDATE surgery_entries SET content = '{}'", "DELETE FROM surgery_entries"):
        with psycopg.connect(config.DATABASE_URL) as o, pytest.raises(psycopg.errors.InsufficientPrivilege):
            o.execute(sql)


# ---------- what the separate reviewer broke ----------

def note_for(env, h, op, press=False, **x):      # noqa: F811
    body = {"rev": get(env, h, op, "provider")["operation"]["rev"], "day": day(0), "diagnosis": "Pterygium", "anesthesia": "topical", "description": "Removed, conjunctiva closed with glue.", "no_complications": True, **x}
    at = lambda b: env["client"].post(f"/surgeries/{op['surgery_id']}/note", headers=h["provider"], json=b)      # noqa: E731
    r = at(body)
    return at({**body, "seen": r.json()["detail"]["lines"]}) if press and r.status_code == 409 else r


def listed(env, h, pid, who="technician"):      # noqa: F811
    return [x for x in env["client"].get("/surgeries/open", headers=h[who]).json()["days"] if x["patient_id"] == pid]


def back(env, h, op, part):      # noqa: F811
    page = get(env, h, op)
    r = env["client"].post(f"/surgeries/{op['surgery_id']}/day/take-back", headers=h["provider"], json={"rev": page["operation"]["rev"], "entry_id": next(e["entry_id"] for e in page["entries"] if e["part"] == part), "reason": "by mistake"})
    assert r.status_code == 200, r.text
    return r.json()


def ago(env, op, days, *parts):      # noqa: F811
    """As if it had been written so many days ago."""
    with psycopg.connect(env["owner"], autocommit=True) as o:
        o.execute("ALTER TABLE surgery_entries DISABLE TRIGGER USER; ALTER TABLE surgeries DISABLE TRIGGER USER")
        o.execute("UPDATE surgeries SET planned_on = planned_on - %s WHERE surgery_id = %s", (days, op["surgery_id"]))
        o.execute("UPDATE surgery_entries SET day = day - %s, recorded_at = recorded_at - make_interval(days => %s) WHERE surgery_id = %s", (days, days, op["surgery_id"]))
        o.execute("ALTER TABLE surgery_entries ENABLE TRIGGER USER; ALTER TABLE surgeries ENABLE TRIGGER USER")


def test_a_note_of_another_day_hides_nothing(env, h, center):  # noqa: F811
    pid, op = planned(env, h, kind="pterygium", anesthesia="topical")
    assert write(env, h, op, "arrival", press=True, **arrival(env, pid, says="OS", marked="OS")).status_code == 201
    r = note_for(env, h, op, press=True, day=day(-1))
    assert r.status_code == 422 and "came to the surgery center for this on" in r.text
    assert "LEFT EYE is marked" in str(note_for(env, h, op).json()["detail"]["lines"])
    # past midnight: the patient came yesterday, and the note is of today
    ago(env, op, 1)
    r = note_for(env, h, op)
    assert "LEFT EYE is marked" in str(r.json()["detail"]["lines"])
    assert note_for(env, h, op, press=True).status_code in (200, 201)
    assert listed(env, h, pid)[0]["arrived"] and get(env, h, op)["entries"]             # still here, and the record still counts
    assert write(env, h, op, "home", press=True, told=True).status_code == 201 and get(env, h, op)["steps"][-1]["state"] == "done"


def test_what_is_new_since_the_time_out(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    put(env, h, pid, eye="OD")
    check(env, h, pid, eye="OD", birthday=born(env, pid))
    write(env, h, op, "arrival", press=True, **arrival(env, pid))
    write(env, h, op, "anesthesia", press=True, **SURE)
    assert write(env, h, op, "timeout", press=True, birthday=born(env, pid), eye="OD", present="all").status_code == 201
    center.post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": "povidone iodine", "reaction": "anaphylaxis"})
    put(env, h, pid, eye="OD", power=12.0)
    said = texts(write(env, h, op, "moment", what="surgery_start"))
    assert "povidone iodine" in said and "Nobody has compared the lens box" in said


def test_a_bad_number_stays_until_that_number_is_measured_again(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    write(env, h, op, "arrival", press=True, **arrival(env, pid, spo2=82, sugar=38))
    write(env, h, op, "vitals", pulse=70)
    at = lambda: str([w["text"] for w in get(env, h, op)["watch"] if w["what"] == "Measured"])      # noqa: E731
    assert "oxygen 82%" in at() and "blood sugar 38" in at()
    write(env, h, op, "vitals", spo2=98)
    assert "oxygen" not in at() and "blood sugar 38" in at()


def test_drops_and_a_sedative_are_more_than_drops(env, h, center):  # noqa: F811
    pid, op = planned(env, h, anesthesia="topical")
    write(env, h, op, "arrival", press=True, **{k: v for k, v in arrival(env, pid).items() if k not in ("ate", "drank", "escort")})
    assert "last ate" in texts(write(env, h, op, "drug", name="Versed", dose="2 mg", route="iv"))
    page = write(env, h, op, "drug", press=True, name="Versed", dose="2 mg", route="iv").json()
    assert page["steps"][1]["state"] == "next" and page["kind"] == "sedation"
    said = texts(write(env, h, op, "home", told=True))
    assert "No physician has written" in said and "Nobody is written down who takes" in said


def test_nobody_asked_the_patient(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    r = write(env, h, op, "timeout", birthday=born(env, pid), eye="OD", present="all")
    assert "nobody has asked the patient which eye" in texts(r) and r.json()["detail"]["stops"]


def test_a_day_that_is_over(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    ago(env, op, 1)
    assert "was planned for" in texts(write(env, h, op, "arrival", **arrival(env, pid))) and get(env, h, op)["entries"] == []


def test_gone_home_taken_back_is_still_here(env, h, center):  # noqa: F811
    pid, op = planned(env, h, kind="pterygium", anesthesia="topical")
    write(env, h, op, "arrival", press=True, **arrival(env, pid))
    write(env, h, op, "moment", press=True, what="surgery_start")
    write(env, h, op, "home", press=True, told=True)
    old = next(e["entry_id"] for e in get(env, h, op)["entries"] if e["part"] == "home")
    assert write(env, h, op, "home", press=True, told=True, pain=2, corrects=old, reason="pain asked").status_code == 201
    back(env, h, op, "home")
    ago(env, op, 1)
    assert listed(env, h, pid)[0]["home"] is None


def test_switched_off_while_somebody_is_in_it(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    other, later = planned(env, h)
    write(env, h, op, "arrival", press=True, **arrival(env, pid))
    center.put("/clinic/surgery-center", headers=h["admin"], json={"on": False})
    assert listed(env, h, pid) and not listed(env, h, other) and get(env, h, op)["on"]
    assert write(env, h, later, "arrival", **arrival(env, other)).status_code == 409
    assert write(env, h, op, "home", press=True, told=True).status_code == 201
    assert write(env, h, op, "vitals", pulse=70).status_code == 409


def test_a_release_before_the_end_does_not_count(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    ago(env, op, 1)
    at = lambda part, t, **x: write(env, h, op, part, press=True, at=t, **x)      # noqa: E731
    at("arrival", "08:00", **{**arrival(env, pid), "ate": "20:00", "drank": "20:00"})
    assert at("release", "08:10").status_code == 201
    at("moment", "09:00", what="surgery_start"); at("moment", "09:30", what="surgery_end")      # noqa: E702
    assert listed(env, h, pid)[0]["waits"] == "release"
    said = texts(write(env, h, op, "home", at="09:20", told=True, escort="her son"))
    assert "before the operation ended" in said and "after this time" in said
    assert at("release", "10:00").status_code == 201 and listed(env, h, pid)[0]["waits"] == "nurse"
    at("drug", "10:05", name="midazolam", dose="1 mg", route="iv")
    assert listed(env, h, pid)[0]["waits"] == "release"


def test_here_again_on_the_same_day_begins_anew(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    write(env, h, op, "arrival", press=True, **arrival(env, pid))
    write(env, h, op, "timeout", press=True, birthday=born(env, pid), eye="OD", present="all")
    write(env, h, op, "home", press=True, told=True)
    assert listed(env, h, pid)[0]["home"] and not listed(env, h, pid)[0]["operated"]      # nobody was operated on: it does not vanish
    page = write(env, h, op, "arrival", press=True, **arrival(env, pid)).json()
    assert [e["part"] for e in page["entries"]] == ["arrival"] and len(page["past"]) == 3
    assert "no time-out is written down" in texts(write(env, h, op, "moment", what="surgery_start"))
    assert words(paper(env, h, pid)).count("birthday compared with the chart") == 2              # the copy of the record has both


def test_what_was_read_stays_on_file(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    center.post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": "midazolam"})
    write(env, h, op, "moment", press=True, what="surgery_start")
    assert "no time-out is written down" in str(get(env, h, op)["entries"][0]["lines"])
    e = next(x for x in write(env, h, op, "drug", press=True, name="Versed", dose="1 mg", route="iv").json()["entries"] if x["part"] == "drug")
    shown = center.get(f"/patients/{pid}", headers=h["technician"]).json()["allergies"][0]["allergy_id"]
    assert center.post(f"/allergies/{shown}/remove", headers=h["provider"], json={"reason": "entered by mistake"}).status_code in (200, 201)
    page = write(env, h, op, "drug", press=True, name="Versed", dose="2 mg", route="iv").json()
    page = write(env, h, op, "drug", press=True, name="Versed", dose="2 mg", route="iv", corrects=e["entry_id"], reason="dose").json()
    assert "allergy to midazolam" in str([x["lines"] for x in page["entries"] if x["part"] == "drug"])


def test_past_midnight(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    ago(env, op, 1)
    at = lambda part, t, **x: write(env, h, op, part, press=True, at=t, **x)      # noqa: E731
    at("arrival", "21:00", **{**arrival(env, pid), "ate": "10:00", "drank": "10:00"})
    at("timeout", "23:40", birthday=born(env, pid), eye="OD", present="all")
    at("vitals", "23:50", spo2=99)
    with_night = [at("moment", "00:00", what="surgery_start"), at("vitals", "00:00", spo2=80)]
    assert all(r.status_code == 201 for r in with_night), with_night[0].text
    page = get(env, h, op)
    assert "12:00 AM after midnight" in str(page["entries"][-1]["lines"]) and any("oxygen 80%" in w["text"] for w in page["watch"]) and not any("The time-out was at" in w["text"] for w in page["watch"])


@pytest.mark.parametrize("dose, eye, said", [("1 drop in the LEFT eye", "left eye", True), ("1 drop OU", "both eyes", True), ("1 drop", "right eye", False), ("1 gtt OD", "right eye", False)])
def test_the_eye_of_a_drop(env, h, center, dose, eye, said):  # noqa: F811
    pid, op = planned(env, h)
    r = write(env, h, op, "drug", name="tropicamide", dose=dose, route="drops")
    assert (r.status_code == 409 and "These words name the" in r.text) == said
    e = write(env, h, op, "drug", press=True, name="tropicamide", dose=dose, route="drops").json()["entries"][0]
    assert e["lines"][0][1].endswith(f"drops, {eye}")


def test_eaten_in_the_waiting_room(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    page = write(env, h, op, "arrival", press=True, **arrival(env, pid, ate="00:01", drank="00:01")).json()
    if NOW > "00:01":
        assert "12:01 AM after arriving" in str(page["entries"][0]["lines"])


def test_the_other_eye_on_the_same_day(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    x = next(o for o in center.post(f"/patients/{pid}/surgeries", headers=h["provider"], json={"kind": "pterygium", "eye": "OS"}).json()["operations"] if o["eye"] == "OS")
    center.post(f"/surgeries/{x['surgery_id']}/change", headers=h["provider"], json={"rev": x["rev"], "planned_on": day(0)})
    write(env, h, op, "drug", press=True, name="midazolam", dose="2 mg", route="iv")
    assert "midazolam 2 mg, into a vein" in str([w for w in get(env, h, x)["watch"] if w["what"] == "Other operation"])


def test_the_stop_does_not_name_the_planned_eye(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    r = write(env, h, op, "timeout", birthday=born(env, pid), eye="OS", present="all")
    assert r.json()["detail"]["code"] == "stop" and "right" not in r.text.lower()


def test_the_copy_of_the_record_says_who_wrote_and_that_it_was_called_off(env, h, center):  # noqa: F811
    pid, op = planned(env, h)
    write(env, h, op, "arrival", press=True, **arrival(env, pid))
    center.post(f"/surgeries/{op['surgery_id']}/off", headers=h["provider"], json={"rev": get(env, h, op)["operation"]["rev"], "reason": "high blood pressure"})
    text = words(paper(env, h, pid))
    assert "Called off: high blood pressure" in text and "Written by" in text


@pytest.mark.parametrize("name, allergy, level", [
    ("Dex-Moxi-Ketor", "ketorolac", "stop"), ("Dex-Moxi-Ketor", "NSAIDs", "stop"), ("Pred-Moxi-Brom", "bromfenac", "stop"), ("pred-moxi-nepaf", "nepafenac", "stop"), ("Tylenol #3", "codeine", "stop"), ("oxycodone", "codeine", "look"), ("tramadol", "codeine", "look"), ("fentanyl", "Lortab", "look"),
    ("fentanyl", "pain meds", "look"), ("Tylenol PM", "Benadryl", "stop"), ("midazolam", "Xanax", "look"), ("midazolam", "alprazolam", "look"), ("lorazepam", "clonazepam", "look"), ("lidocaine with epi", "epinephrine", "stop"), ("lidocaine-epi", "epinephrine", "stop"),
    ("Xylocaine 1% w/ epi", "epinephrine", "stop"), ("balanced salt solution with epi", "epinephrine", "stop"), ("Xylocaine 2% with epi", "sulfites", "stop"), ("lidocaine", "dental numbing", "look"), ("MKO melt", "ketamine", "stop"), ("MKO", "Versed", "stop"), ("sux", "succinylcholine", "stop"),
    ("Healon", "hyaluronic acid", "stop"), ("propofol", "anesthesia - nausea", "stop")])
def test_short_forms_and_relatives(name, allergy, level):
    found = drug(name, allergy)
    assert found and (level == "look" or [x for x in found if x["level"] == "stop"]), (name, allergy, found)


@pytest.mark.parametrize("name, problem, level", [("succinylcholine", "Malignant hyperthermia", "stop"), ("midazolam", "Obstructive sleep apnea", "look"), ("Zofran", "Long QT syndrome", "stop")])
def test_the_few_diseases(name, problem, level):
    assert [x for x in drug(name, problems=[problem]) if x["level"] == level]


@pytest.mark.parametrize("name, allergies", [("tropicamide", ["anesthesia - nausea"]), ("Betadine", ["general anesthesia"]), ("propofol", ["peanuts"]), ("BSS", ["penicillin"]), ("Viscoat", ["latex"]), ("oxygen 2 l nasal cannula", ["sulfa"]), ("lactated Ringer's", []), ("fentanyl 50 mcg iv", []), ("dex-moxi", ["latex"]), ("lidocaine 1% PF", ["codeine"])])
def test_staff_who_are_asked_for_nothing_stop_reading(name, allergies):
    assert drug(name, *allergies) == [], drug(name, *allergies)


# ---------- any order of steps ----------

def test_any_order_of_steps(env, h, center):  # noqa: F811
    """Random steps against a second account of what was typed: a wrong birthday is never on file, every eye that does not fit stands as a stop, no operation is begun without a time-out unless somebody read that, what counts is what was written last and not taken back."""
    rng = random.Random(int(os.environ.get("SEED", "26")))
    for _ in range(int(os.environ.get("DAYS_N", "5"))):
        eye = rng.choice(("OD", "OS"))
        pid, op = planned(env, h, eye=eye, anesthesia=rng.choice(("topical", "sedation", None)), asked=rng.random() < 0.5)
        birthday, mine = born(env, pid), {}                # entry_id -> (part, content as typed)
        for _ in range(14):
            part = rng.choice(("arrival", "arrival", "anesthesia", "timeout", "timeout", "vitals", "drug", "moment", "moment", "release", "home", "back"))
            if part == "back":
                if mine:
                    gone_id = rng.choice(list(mine))
                    r = center.post(f"/surgeries/{op['surgery_id']}/day/take-back", headers=h["provider"], json={"rev": get(env, h, op)["operation"]["rev"], "entry_id": gone_id, "reason": "by mistake"})
                    assert r.status_code == 200, r.text
                    del mine[gone_id]
            else:
                e, b = rng.choice(("OD", "OS")), rng.choice((birthday, birthday, "1930-02-03"))
                x = {"arrival": {"birthday": b, "says": e, "marked": rng.choice(("OD", "OS", None))}, "anesthesia": SURE, "timeout": {"birthday": b, "eye": e, "present": "all"}, "vitals": {"pulse": rng.choice((30, 70))},
                     "drug": {"name": rng.choice(("fentanyl", "Flubbox")), "dose": "1", "route": "iv"}, "moment": {"what": rng.choice(("surgery_start", "surgery_end"))}, "release": {}, "home": {"told": True}}[part]
                same = next((i for i, (p, c) in mine.items() if p == part and (part in day_of.ONCE or part == "moment" and c["what"] == x["what"])), None)
                again = part == "arrival" and same and any(p == "home" for p, _ in mine.values())      # gone home and here once more: a new record
                fix = {"corrects": same, "reason": "typed wrong"} if same and rng.random() < 0.6 else {}
                r = write(env, h, op, part, press=True, **x, **fix)
                wrong = part in ("arrival", "timeout") and b != birthday or part == "timeout" and e != eye or same and not fix and not again
                assert (r.status_code == 409) == bool(wrong), (part, x, fix, r.text)
                if not wrong:
                    assert r.status_code == 201, r.text
                    mine.pop(same, None)
                    if again and not fix:
                        mine.clear()
                    new = [n for n in r.json()["entries"] if n["entry_id"] not in mine]
                    assert len(new) == 1 and new[0]["part"] == part
                    mine[new[0]["entry_id"]] = (part, x)
            page = get(env, h, op)
            assert {n["entry_id"] for n in page["entries"]} == set(mine)
            stops = " ".join(w["text"] for w in page["watch"] if w["level"] == "stop")
            a = next((c for p, c in mine.values() if p == "arrival"), None)
            t, begun = any(p == "timeout" for p, _ in mine.values()), any(p == "moment" and c["what"] == "surgery_start" for p, c in mine.values())
            assert ("The patient named" in stops) == bool(a and a["says"] != eye)
            assert (" is marked." in stops) == bool(a and a["marked"] and a["marked"] != eye)
            assert ("no time-out is written down" in stops) == (begun and not t)
            assert "1930-02-03" not in str(owner_rows(env, "SELECT content FROM surgery_entries WHERE surgery_id = %s", op["surgery_id"]))
