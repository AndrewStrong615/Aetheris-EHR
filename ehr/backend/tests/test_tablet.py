"""The patient checks in on a tablet (app/tablet.py, migration 071): what the tablet can reach, what becomes of the answers, and the history they leave. Made-up patients, real PostgreSQL."""
import datetime as dt
import json
import pathlib
import random
import uuid

import pytest

from app import checkin_answers as ca, tablet
from tests.test_desk import NAMES, owner_rows_do
from tests.test_integrity import h, new_visit, owner_rows, queue, sign  # noqa: F401
from tests.test_join_charts import joined, separate
from tests.test_phase1 import env, pytestmark  # noqa: F401

BORN = {}       # patient -> birthday; names and days of their own, or the charts would look like one person


@pytest.fixture(autouse=True)
def on(env, h):
    owner_rows_do(env, "DELETE FROM tablet_tries")
    assert env["client"].put("/clinic/tablet", headers=h["admin"], json={"on": True}).json() == {"on": True}


def patient(env, h):
    who = str(uuid.uuid4()).translate(NAMES)
    born = str(dt.date(1930, 1, 1) + dt.timedelta(days=uuid.uuid4().int % 20000))
    r = env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": who[:12].capitalize(), "last_name": who[14:].capitalize(), "dob": born, "phone": "555-0100", "insurance_payer_id": "DEMO1", "insurance_member_id": "M123"})
    assert r.status_code == 201, r.text
    BORN[r.json()["patient_id"]] = born
    return r.json()["patient_id"]


def name(env, v):
    return owner_rows(env, "SELECT first_name FROM patients WHERE patient_id = %s", v["patient_id"])[0]["first_name"]


def come(env, h, pid=None, reason="pressure check"):
    """A booked patient is checked in: {patient_id, encounter_id, code}."""
    a = _book(env, h, pid, reason)
    r = env["client"].post(f"/appointments/{a['appointment_id']}/check-in", headers=h["frontdesk"])
    assert r.status_code == 200, r.text
    return {"patient_id": a["patient_id"], "encounter_id": r.json()["encounter"]["encounter_id"], "code": row(env, h, a)["tablet"]["code"], "appointment_id": a["appointment_id"]}


def _book(env, h, pid, reason):
    pid = pid or patient(env, h)
    r = env["client"].post("/appointments", headers=h["provider"], json={"patient_id": pid, "starts_at": dt.datetime.now(dt.timezone.utc).replace(hour=12).isoformat(), "reason": reason, "confirm_second": True})
    if r.status_code == 422:
        r = env["client"].post("/appointments?confirm_second=true", headers=h["provider"], json={"patient_id": pid, "starts_at": dt.datetime.now(dt.timezone.utc).replace(hour=12).isoformat(), "reason": reason})
    assert r.status_code == 201, r.text
    return {**r.json(), "patient_id": pid}


def row(env, h, a, role="frontdesk"):
    return next(x for x in env["client"].get("/appointments", headers=h[role]).json() if x["appointment_id"] == a["appointment_id"])


def start(env, code):
    return env["client"].post("/tablet/start", json={"code": code})


def bearer(x):
    return {"Authorization": "Bearer " + x}


def opened(env, v):
    t = start(env, v["code"])
    assert t.status_code == 200, t.text
    r = env["client"].post("/tablet/open", headers=bearer(t.json()["token"]), json={"dob": BORN[v["patient_id"]]})
    assert r.status_code == 200, r.text
    return r.json()


def answer(env, v, done=True, **said):
    """The patient answers and presses Finish: what the page got when it opened."""
    k = opened(env, v)
    r = env["client"].put("/tablet/answers", headers=bearer(k["key"]), json=said)
    assert r.status_code == 200, r.text
    if done:
        assert env["client"].post("/tablet/done", headers=bearer(k["key"])).status_code == 200
    return k


def history(env, h, v, role="technician"):
    r = env["client"].get(f"/patients/{v['patient_id']}/history", headers=h[role])
    assert r.status_code == 200, r.text
    return r.json()


def texts(x):
    return [r["text"] for r in x["checkin"]["rows"]]


def review(env, h, v, leave=(), role="technician"):
    w = history(env, h, v)["checkin"]
    return env["client"].post(f"/tablet-checkins/{w['checkin_id']}/review", headers=h[role], json={"keep": [r["id"] for r in w["rows"] if r["text"] not in leave], "state": w["state"]})


def chart(env, h, v):
    return env["client"].get(f"/patients/{v['patient_id']}", headers=h["technician"]).json()


def active(x, name):
    return [r for r in x[name] if r.get("status", "active") == "active" and not r.get("removed_at")]


ALL = {"reason": "left eye itches", "meds_added": [{"name": "Metformin", "how": "500 mg twice a day"}, {"name": "Latanoprost", "how": "at bedtime", "eye": "OU"}], "allergies_added": [{"substance": "sulfa", "reaction": "hives"}], "allergies_right": True, "meds_right": True,
       "history": {"health": ["diabetes", "lung"], "health_none": True, "eyes": ["glaucoma"], "operations": [{"what": "cataract", "eye": "OD"}], "family": [{"what": "glaucoma", "who": ["mother"]}], "social": {"smoking": "former", "driving": "yes"}}}


# ---------- what a tablet can reach ----------

def test_off_by_default_and_only_an_administrator_switches_it(env, h):
    assert owner_rows(env, "SELECT column_default FROM information_schema.columns WHERE table_name = 'clinics' AND column_name = 'tablet_checkin'")[0]["column_default"] == "false"
    env["client"].put("/clinic/tablet", headers=h["admin"], json={"on": False})
    a = _book(env, h, None, "check")
    e = env["client"].post(f"/appointments/{a['appointment_id']}/check-in", headers=h["frontdesk"]).json()["encounter"]
    assert row(env, h, a)["tablet"] is None
    assert env["client"].post(f"/encounters/{e['encounter_id']}/tablet", headers=h["frontdesk"]).status_code == 409


def test_nothing_is_told_before_the_birthday(env, h):
    v = come(env, h)
    assert start(env, "12345678").json()["detail"] == tablet.UNKNOWN == start(env, "").json()["detail"]
    r = start(env, v["code"][:4] + " " + v["code"][4:])
    assert r.status_code == 200 and set(r.json()) == {"token"}
    token = bearer(r.json()["token"])
    for method, path, body in (("PUT", "/tablet/answers", {}), ("POST", "/tablet/done", {})):      # the code alone opens nothing
        assert env["client"].request(method, path, headers=token, json=body).status_code == 401
    wrong = env["client"].post("/tablet/open", headers=token, json={"dob": "1999-02-04"})
    assert wrong.status_code == 403 and name(env, v) not in wrong.text
    k = env["client"].post("/tablet/open", headers=token, json={"dob": BORN[v["patient_id"]]}).json()
    assert k["first_name"] == name(env, v) and "last_name" not in k and "patient_id" not in k and v["patient_id"] not in json.dumps(k) and v["encounter_id"] not in json.dumps(k)


def test_five_wrong_birthdays_end_the_code(env, h):
    v = come(env, h)
    token = bearer(start(env, v["code"]).json()["token"])
    for n in range(5):
        assert env["client"].post("/tablet/open", headers=token, json={"dob": f"1999-01-0{n + 1}"}).status_code == 403
    assert env["client"].post("/tablet/open", headers=token, json={"dob": BORN[v["patient_id"]]}).status_code == 401
    assert start(env, v["code"]).status_code == 404
    assert row(env, h, v)["tablet"]["state"] == "over"
    new = env["client"].post(f"/encounters/{v['encounter_id']}/tablet", headers=h["frontdesk"]).json()
    assert new["code"] != v["code"] and opened(env, {**v, **new})["first_name"] == name(env, v)


def test_wrong_codes_are_limited_and_never_lock_the_staff_out(env, h):
    v = come(env, h)
    for _ in range(20):
        assert start(env, "00000000").status_code == 404
    assert start(env, v["code"]).status_code == 429
    r = env["client"].post("/auth/login", json={"email": "frontdesk@demo.example", "password": "wrong"})
    assert r.status_code == 401
    owner_rows_do(env, "UPDATE tablet_tries SET tried_at = tried_at - interval '16 minutes'")
    assert start(env, v["code"]).status_code == 200


def test_the_key_of_a_tablet_opens_no_other_route(env, h):
    """Every route of the server, with the tablet's token and key as the sign-in: 401, as without one."""
    from tests.test_authz import POLICY, url
    v = come(env, h)
    k = opened(env, v)
    for method, path in POLICY:
        for p in {url(path), path.replace("{patient_id}", v["patient_id"]).replace("{encounter_id}", v["encounter_id"])}:
            if "{" not in p:
                assert env["client"].request(method, p, headers=bearer(k["key"]), json={}).status_code == 401, (method, path)
    for head in h.values():      # nor does a person's sign-in open the tablet's
        assert env["client"].put("/tablet/answers", headers=head, json={}).status_code == 401


def test_a_finished_replaced_or_closed_check_in_is_shut(env, h):
    v = come(env, h)
    k = answer(env, v, reason="check")
    put = lambda key: env["client"].put("/tablet/answers", headers=bearer(key), json={"reason": "other"}).status_code      # noqa: E731
    assert put(k["key"]) == 401 and start(env, v["code"]).status_code == 404
    new = env["client"].post(f"/encounters/{v['encounter_id']}/tablet", headers=h["frontdesk"]).json()
    one = opened(env, {**v, **new})
    two = opened(env, {**v, **new})      # the page was loaded again: the old key is out
    assert put(one["key"]) == 401 and put(two["key"]) == 200
    env["client"].post(f"/encounters/{v['encounter_id']}/tablet", headers=h["frontdesk"])
    assert put(two["key"]) == 401
    v2 = come(env, h)
    k2 = opened(env, v2)
    owner_rows_do(env, "UPDATE tablet_checkins SET key_until = now() - interval '1 second' WHERE encounter_id = %s", v2["encounter_id"])
    assert put(k2["key"]) == 401
    k2 = opened(env, v2)
    assert env["client"].post(f"/encounters/{v2['encounter_id']}/cancel", headers=h["provider"], json={"reason": "left early"}).status_code == 200
    assert put(k2["key"]) == 401 and start(env, v2["code"]).status_code == 404


def test_one_patient_never_sees_or_changes_another(env, h):
    a, b = come(env, h), come(env, h)
    ka, kb = opened(env, a), opened(env, b)
    env["client"].put("/tablet/answers", headers=bearer(ka["key"]), json={"allergies_added": [{"substance": "latex"}]})
    assert history(env, h, b)["checkin"] is None and texts(history(env, h, a)) == ["Allergic to latex"]
    for extra in ({"patient_id": b["patient_id"]}, {"encounter_id": b["encounter_id"]}, {"checkin_id": "x"}):
        assert env["client"].put("/tablet/answers", headers=bearer(ka["key"]), json=extra).status_code == 422
    token = start(env, a["code"]).json()["token"]
    assert env["client"].put("/tablet/answers", headers=bearer(token), json={}).status_code == 401 and kb["key"] != ka["key"]


def test_a_chart_that_may_be_two_people_shows_nothing_of_it(env, h):
    pid = patient(env, h)
    env["client"].post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": "penicillin"})
    p = owner_rows(env, "SELECT * FROM patients WHERE patient_id = %s", pid)[0]
    env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": p["first_name"], "last_name": p["last_name"], "dob": BORN[pid]})
    v = come(env, h, pid)
    k = answer(env, v, allergies_right=True)
    assert k["quiet"] and k["allergies"] == [] and k["history"] is None
    assert texts(history(env, h, v)) == ["Says there are no allergies. The list has: penicillin"]
    assert review(env, h, v).status_code == 200
    assert not chart(env, h, v)["asked"].get("allergies"), "the list was not on the tablet: nobody went through it"


def test_every_look_of_a_tablet_is_in_the_access_log(env, h):
    v = come(env, h)
    answer(env, v, reason="check")
    rows = owner_rows(env, "SELECT * FROM audit_logs WHERE detail->>'route' LIKE '/tablet/%%' AND record_id = %s", v["patient_id"])
    assert rows and all(r["user_id"] is None for r in rows)
    r = env["client"].get(f"/patients/{v['patient_id']}/access", headers=h["admin"])
    assert r.status_code == 200


# ---------- the answers ----------

def test_one_press_puts_the_answers_on_the_chart(env, h):
    v = come(env, h)
    answer(env, v, **ALL)
    w = history(env, h, v)
    assert texts(w) == ["Comes for: “left eye itches”", "Allergic to sulfa (hives)", "Takes Metformin: 500 mg twice a day", "Takes Latanoprost, both eyes: at bedtime", "Diabetes", "Asthma or COPD", "Glaucoma",
                        "Eye operations: cataract surgery, right eye", "Family: glaucoma (mother)", "Smoking: not any more", "Driving: yes",
                        "Denied: high blood pressure, slow heartbeat or heart block, heart failure, other heart disease, stroke, kidney disease, liver disease, thyroid disease, rheumatoid arthritis, lupus or similar, sleep apnea, cancer"]
    r = review(env, h, v)
    assert r.status_code == 200, r.text
    c = chart(env, h, v)
    assert [(a["substance"], a["reaction"], a["source"]) for a in c["allergies"]] == [("sulfa", "hives", "patient")]
    assert [(m["name"], m["sig"], m["eye"], m["source"]) for m in sorted(active(c, "medications"), key=lambda m: m["name"])] == [("Latanoprost", "at bedtime", "OU", "patient"), ("Metformin", "500 mg twice a day", "NA", "patient")]
    assert {p["description"] for p in active(c, "problems")} == {"Diabetes", "Asthma or COPD", "Glaucoma"}
    assert c["asked"]["allergies"]["holds"] and not c["asked"]["allergies"]["none"] and c["asked"]["medications"]["holds"]
    e = env["client"].get(f"/encounters/{v['encounter_id']}", headers=h["technician"]).json()
    assert e["chief_complaint"] == "left eye itches; booked for: pressure check"
    now = r.json()
    assert now["checkin"] is None and dict(map(tuple, now["history"]["lines"]))["Denied"].startswith("high blood pressure, slow heartbeat") and now["history"]["from_patient"]
    assert "liver disease" in dict(map(tuple, now["history"]["lines"]))["Denied"] and "diabetes" not in dict(map(tuple, now["history"]["lines"]))["Denied"]


def test_what_is_unticked_does_not_reach_the_chart(env, h):
    v = come(env, h)
    answer(env, v, **ALL)
    assert review(env, h, v, leave=("Allergic to sulfa (hives)", "Diabetes", "Smoking: not any more", "Comes for: “left eye itches”")).status_code == 200
    c, w = chart(env, h, v), history(env, h, v)
    assert c["allergies"] == [] and "allergies" not in c["asked"] and "Diabetes" not in {p["description"] for p in c["problems"]}
    lines = dict(map(tuple, w["history"]["lines"]))
    assert "Smoking" not in lines and lines["Driving"] == "yes" and "diabetes" not in lines["Denied"] and "stroke" in lines["Denied"], "the one that was wrong is neither had nor denied"
    [t] = owner_rows(env, "SELECT answers, kept FROM tablet_checkins WHERE encounter_id = %s", v["encounter_id"])
    assert t["answers"]["allergies_added"][0]["substance"] == "sulfa" and "allergy:sulfa" not in t["kept"] and "med:metformin:" in t["kept"], "what the patient typed stays on file"


def test_a_stale_press_is_refused(env, h):
    v = come(env, h)
    answer(env, v, allergies_added=[{"substance": "sulfa"}])
    w = history(env, h, v)["checkin"]
    env["client"].post(f"/patients/{v['patient_id']}/allergies", headers=h["frontdesk"], json={"substance": "Sulfa"})
    body = {"keep": [r["id"] for r in w["rows"]], "state": w["state"]}
    assert env["client"].post(f"/tablet-checkins/{w['checkin_id']}/review", headers=h["technician"], json=body).status_code == 409
    assert texts(history(env, h, v)) == []
    assert review(env, h, v).status_code == 200 and review_again(env, h, w) == 409
    assert len(chart(env, h, v)["allergies"]) == 1


def review_again(env, h, w):
    return env["client"].post(f"/tablet-checkins/{w['checkin_id']}/review", headers=h["technician"], json={"keep": [], "state": ca.state([])}).status_code


def test_no_allergies_is_known_only_when_somebody_has_looked(env, h):
    v = come(env, h)
    answer(env, v, allergies_right=True, meds_right=True)
    assert "allergies" not in chart(env, h, v)["asked"]
    assert review(env, h, v).status_code == 200
    asked = chart(env, h, v)["asked"]
    assert asked["allergies"]["known_none"] and asked["medications"]["known_none"]


def test_an_allergy_the_patient_disputes_is_asked_about_and_stays(env, h):
    pid = patient(env, h)
    for s in ("penicillin", "latex"):
        env["client"].post(f"/patients/{pid}/allergies", headers=h["technician"], json={"substance": s})
    v = come(env, h, pid)
    k = opened(env, v)
    wrong = next(a["id"] for a in k["allergies"] if a["substance"] == "latex")
    env["client"].put("/tablet/answers", headers=bearer(k["key"]), json={"allergies_wrong": [wrong], "allergies_right": True})
    assert [(r["text"], r["kind"]) for r in history(env, h, v)["checkin"]["rows"]] == [("Says this is not right: allergy to latex", "ask")]
    assert review(env, h, v).status_code == 200
    c = chart(env, h, v)
    assert len(active(c, "allergies")) == 2 and "allergies" not in c["asked"]


def test_a_medicine_no_longer_taken_stays_on_the_list_with_the_words(env, h):
    pid = patient(env, h)
    m = env["client"].post(f"/patients/{pid}/medications", headers=h["technician"], json={"name": "timolol", "eye": "OU"}).json()
    v = come(env, h, pid)
    answer(env, v, meds_off=[m["med_id"]])
    assert texts(history(env, h, v)) == ["Does not take any more: timolol, both eyes"]
    assert review(env, h, v).status_code == 200
    [x] = active(chart(env, h, v), "medications")
    assert x["use_kind"] == "not using" and "check-in" in x["use_words"]
    v2 = come(env, h, pid)
    assert opened(env, v2)["medications"] == []


def test_the_next_visit_asks_only_what_changed(env, h):
    v = come(env, h)
    answer(env, v, **ALL)
    review(env, h, v)
    v2 = come(env, h, v["patient_id"])
    k = opened(env, v2)
    assert [a["substance"] for a in k["allergies"]] == ["sulfa"] and {m["name"] for m in k["medications"]} == {"Metformin", "Latanoprost"}
    assert k["history"]["operations"] == [{"what": "cataract", "eye": "OD"}] and k["answers"] is None
    env["client"].put("/tablet/answers", headers=bearer(k["key"]), json={"meds_right": True, "allergies_right": True, "history": {**k["history"], "social": {"smoking": "now"}}})
    assert texts(history(env, h, v2)) == ["Smoking: yes"]
    assert review(env, h, v2).status_code == 200
    w = history(env, h, v2)
    assert dict(map(tuple, w["history"]["lines"]))["Smoking"] == "yes" and dict(map(tuple, w["earlier"][0]["lines"]))["Smoking"] == "not any more"
    assert "Driving" in dict(map(tuple, w["history"]["lines"])), "not asked this time: what was said before stays"


def test_answers_nobody_looked_at_stand_in_the_boxes_next_time(env, h):
    v = come(env, h)
    answer(env, v, **ALL)
    env["client"].post(f"/encounters/{v['encounter_id']}/cancel", headers=h["provider"], json={"reason": "left early"})
    v2 = come(env, h, v["patient_id"])
    k = opened(env, v2)
    assert k["answers"]["allergies_added"] == [{"substance": "sulfa", "reaction": "hives"}] and k["answers"]["reason"] == ""
    env["client"].put("/tablet/answers", headers=bearer(k["key"]), json={**k["answers"], "contact": {}})
    assert "Allergic to sulfa (hives)" in texts(history(env, h, v2))
    assert review(env, h, v2).status_code == 200
    assert history(env, h, v2)["checkin"] is None, "the older answers are settled with the newer ones"
    assert len(chart(env, h, v2)["allergies"]) == 1


# ---------- before anybody has looked ----------

def check(env, h, v, *names):
    r = env["client"].post(f"/encounters/{v['encounter_id']}/check-meds", headers=h["provider"], json={"medications": [{"name": n, "eye": "OU", "sig": "twice a day"} for n in names]})
    assert r.status_code == 200, r.text
    return r.json()["alerts"] if isinstance(r.json(), dict) else r.json()


def test_the_drug_checks_read_the_answers_at_once(env, h):
    v = come(env, h)
    answer(env, v, done=False, allergies_added=[{"substance": "sulfa"}], history={"health": ["lung"]})
    found = check(env, h, v, "dorzolamide", "timolol")
    said = " ".join(a["message"] for a in found if a["severity"] == "stop")
    assert "sulfa said by the patient at check-in, not checked yet" in said and "asthma" in said.lower(), found
    w = history(env, h, v)["checkin"]
    assert w["filling"]
    assert review(env, h, v).status_code == 200
    said = " ".join(a["message"] for a in check(env, h, v, "dorzolamide", "timolol") if a["severity"] == "stop")
    assert "sulfa" in said and "check-in" not in said


def test_every_disease_that_can_be_ticked_is_read_the_same_before_and_after(env, h):
    """A warning may change its words with the press, never go away: the sentence of the tablet and the line on the problem list say the same to the drug check."""
    from app import cds, said_risks
    drugs = [{"name": n, "eye": "OU"} for n in ("timolol", "betaxolol", "brimonidine", "acetazolamide", "methazolamide", "atropine", "cyclopentolate", "prednisolone", "latanoprost", "pilocarpine", "phenylephrine", "ibuprofen", "doxycycline")]
    for key, name in ca.NAMES.items():
        words = ca.spoken({"history": {"health" if key in ca.HEALTH else "eyes": [key]}})["problems"]
        before = {a["message"].split(":")[0].split(" with ")[0] for a in cds.alerts(*said_risks.not_on_chart({"allergies": [], "problems": [], "tablet": words}, ""), drugs) if a["severity"] == "stop"}
        text = "Pregnant (said Jan 2, 2027)" if key == "pregnant" else name
        after = {a["message"].split(":")[0].split(" with ")[0] for a in cds.alerts([], [{"problem_id": "x", "code": None, "description": text, "eye": "NA", "status": "active"}], drugs) if a["severity"] == "stop"}
        assert before <= after, (key, before, after)


def test_urgent_words_put_the_patient_first(env, h):
    v = come(env, h)
    k = opened(env, v)
    r = env["client"].put("/tablet/answers", headers=bearer(k["key"]), json={"reason": "sudden loss of vision in my left eye"})
    assert r.json()["urgent"] is True and r.json()["forms"] == []
    e = next(x for x in env["client"].get("/encounters", headers=h["provider"]).json() if x["encounter_id"] == v["encounter_id"])
    assert e["urgent"]["first"] and "typed at check-in" in e["urgent"]["reasons"][0]["text"]
    assert env["client"].put("/tablet/answers", headers=bearer(k["key"]), json={"reason": "new glasses"}).json()["urgent"] is False


def test_signed_without_a_look_is_one_task(env, h):
    eid, pid, _, body = new_visit(env["client"], h)
    BORN[pid] = str(owner_rows(env, "SELECT dob FROM patients WHERE patient_id = %s", pid)[0]["dob"])
    v = {"patient_id": pid, "encounter_id": eid, **env["client"].post(f"/encounters/{eid}/tablet", headers=h["technician"]).json()}
    answer(env, v, contact={"phone": "555-0177"}, allergies_added=[{"substance": "latex"}])
    assert sign(env["client"], h, eid, body).status_code == 200
    tasks = owner_rows(env, "SELECT title, role FROM tasks WHERE patient_id = %s AND status = 'open'", pid)
    assert [t["role"] for t in tasks if t["title"] == tablet.TASK] == ["technician"] and [t["role"] for t in tasks if t["title"] == tablet.CONTACT_TASK] == ["frontdesk"]
    assert not [t for t in tasks if "latex" in t["title"]]
    assert review(env, h, v).status_code == 200
    assert not owner_rows(env, "SELECT 1 FROM tasks WHERE patient_id = %s AND status = 'open' AND title = %s", pid, tablet.TASK)
    assert [a["substance"] for a in chart(env, h, v)["allergies"]] == ["latex"]


# ---------- the front desk, the staff's own pen ----------

def test_new_contact_details_wait_for_the_front_desk(env, h):
    v = come(env, h)
    k = opened(env, v)
    assert k["contact"]["phone"] == "555-0100" and k["insured"]
    answer(env, v, contact={"phone": "(555) 0100", "address_line": "1 Main St", "city": "Springfield"}, insurance="changed")
    t = row(env, h, v)["tablet"]
    assert t["state"] == "done" and t["code"] is None and [(x["label"], x["was"], x["new"]) for x in t["contact"]] == [("Street address", None, "1 Main St"), ("City", None, "Springfield"), ("Says the insurance has changed", None, None)]
    assert chart(env, h, v)["address_line"] is None
    again = lambda: env["client"].post(f"/encounters/{v['encounter_id']}/tablet", headers=h["frontdesk"])      # noqa: E731
    assert again().status_code == 201 and row(env, h, v)["tablet"]["contact"] == t["contact"] and t["contact_id"] == t["checkin_id"], "a new code does not put the new address out of sight"
    post = lambda keep, state=t["contact_state"]: env["client"].post(f"/tablet-checkins/{t['checkin_id']}/contact", headers=h["frontdesk"], json={"keep": keep, "state": state})      # noqa: E731
    assert post(["address_line"], "x").status_code == 409
    assert post(["address_line", "insurance"]).json() == {"changed": ["address_line"]}
    c = chart(env, h, v)
    assert c["address_line"] == "1 Main St" and c["city"] is None and c["insurance_payer_id"] == "DEMO1" and row(env, h, v)["tablet"]["contact"] == []
    assert post(["city"]).status_code == 409
    assert row(env, h, v)["tablet"]["contact"] == []
    w = env["client"].get(f"/patients/{v['patient_id']}/history?visit={v['encounter_id']}", headers=h["technician"]).json()      # the technician follows the new one, and the answers nobody looked at still stand there
    assert w["tablet"]["state"] == "waiting" and w["tablet"]["code"] and w["checkin"]["encounter_id"] == v["encounter_id"]


def test_the_staff_write_the_history_too(env, h):
    v = {"patient_id": patient(env, h)}
    path = f"/patients/{v['patient_id']}/history"
    r = env["client"].post(path, headers=h["technician"], json={"after": None, "said": {"operations": [{"what": "lasik", "eye": "OU"}], "family_none": True}})
    assert r.status_code == 201 and r.json()["history"]["lines"] == [["Eye operations", "LASIK or PRK, both eyes"], ["Family", "none of the eye diseases asked about"]]
    assert env["client"].post(path, headers=h["provider"], json={"after": None, "said": {}}).status_code == 409
    r = env["client"].post(path, headers=h["provider"], json={"after": r.json()["history"]["history_id"], "said": {"operations_none": True}})
    assert r.json()["history"]["lines"] == [["Eye operations", "none"]] and len(r.json()["earlier"]) == 1
    found = env["client"].get(f"/patients/{v['patient_id']}", headers=h["provider"]).json()["history"]
    assert found[0]["text"] == "Eye operations: none" and env["client"].get(f"/patients/{v['patient_id']}", headers=h["frontdesk"]).json().get("history") is None


def test_the_answers_cannot_be_rewritten(env, h):
    import psycopg
    v = come(env, h)
    answer(env, v, reason="check")
    for q in ("UPDATE tablet_checkins SET answers = '{}' WHERE encounter_id = %s", "UPDATE tablet_checkins SET done_at = NULL WHERE encounter_id = %s", "UPDATE tablet_checkins SET patient_id = gen_random_uuid() WHERE encounter_id = %s"):
        with pytest.raises(psycopg.Error), psycopg.connect(env["owner"]) as c:
            c.execute(q, (v["encounter_id"],))


def test_history_follows_its_patient_when_charts_are_joined_and_separated(env, h):
    c, a, b = env["client"], patient(env, h), patient(env, h)
    write = lambda pid, after, said: c.post(f"/patients/{pid}/history", headers=h["technician"], json={"after": after, "said": said})      # noqa: E731
    write(b, None, {"family_none": True})
    v = come(env, h, b)
    answer(env, v, allergies_added=[{"substance": "sulfa"}])
    join = joined(env, h, a, b)
    w = history(env, h, {"patient_id": a})
    assert w["history"]["lines"] == [["Family", "none of the eye diseases asked about"]] and texts(w) == ["Allergic to sulfa"]
    assert write(a, w["history"]["history_id"], {"operations_none": True}).status_code == 201
    assert separate(env, h, join).status_code == 200
    mine, theirs = history(env, h, {"patient_id": a}), history(env, h, {"patient_id": b})
    assert mine["history"]["lines"] == [["Eye operations", "none"]] and mine["checkin"] is None and not mine["earlier"]
    assert theirs["history"]["lines"] == [["Family", "none of the eye diseases asked about"]] and texts(theirs) == ["Allergic to sulfa"]
    assert owner_rows(env, "SELECT 1 FROM tasks WHERE patient_id = %s AND status = 'open' AND detail LIKE '%%History written on%%Eye operations: none%%'", a)


# ---------- what the safety review found ----------

def put(env, k, **said):
    return env["client"].put("/tablet/answers", headers=bearer(k["key"]), json=said)


def add(env, h, pid, what, **x):
    r = env["client"].post(f"/patients/{pid}/{what}", headers=h["provider"], json=x)
    assert r.status_code == 201, r.text
    return r.json()


def stops(env, h, v, *names):
    return " ".join(a["message"] for a in check(env, h, v, *names) if a["severity"] == "stop").lower()


def titles(env, v, title):
    return owner_rows(env, "SELECT role, encounter_id FROM tasks WHERE patient_id = %s AND title = %s AND status = 'open'", v["patient_id"], title)


def test_every_check_in_nobody_has_looked_at_counts(env, h):
    """Two codes of one visit, the second one begun without what stood in the first: an allergy of the older one is still in the drug checks, and a press on the newer one does not settle it."""
    v = come(env, h)
    answer(env, v, allergies_added=[{"substance": "sulfa"}])
    new = env["client"].post(f"/encounters/{v['encounter_id']}/tablet", headers=h["frontdesk"]).json()
    k = opened(env, {**v, **new})
    owner_rows_do(env, "UPDATE tablet_checkins SET shown = '{\"from\": [], \"contact\": {}}' WHERE checkin_id = %s", new["checkin_id"])      # as after joining two charts: they never stood in its boxes
    assert put(env, k, allergies_added=[{"substance": "latex"}]).status_code == 200
    assert "sulfa" in stops(env, h, v, "dorzolamide")
    assert texts(history(env, h, v)) == ["Allergic to latex"] and review(env, h, v).status_code == 200
    assert texts(history(env, h, v)) == ["Allergic to sulfa"] and "sulfa" in stops(env, h, v, "dorzolamide")
    assert review(env, h, v).status_code == 200 and history(env, h, v)["checkin"] is None
    assert {a["substance"] for a in chart(env, h, v)["allergies"]} == {"latex", "sulfa"}


def test_what_stood_in_the_boxes_is_settled_with_the_newer_answers(env, h):
    v = come(env, h)
    answer(env, v, reason="sudden loss of vision", allergies_added=[{"substance": "sulfa"}])
    new = env["client"].post(f"/encounters/{v['encounter_id']}/tablet", headers=h["frontdesk"]).json()
    k = opened(env, {**v, **new})
    assert not k["mine"] and k["answers"]["reason"] == "sudden loss of vision", "the same visit: the reason stays"
    first = lambda: next(x for x in env["client"].get("/encounters", headers=h["provider"]).json() if x["encounter_id"] == v["encounter_id"])["urgent"]      # noqa: E731
    assert put(env, k, **{**k["answers"], "reason": "itching", "allergies_added": []}).status_code == 200
    assert first()["first"], "what was typed first is still waiting for somebody to look at it"
    assert env["client"].post("/tablet/done", headers=bearer(k["key"])).status_code == 200
    assert review(env, h, v).status_code == 200 and history(env, h, v)["checkin"] is None and chart(env, h, v)["allergies"] == []


def test_a_tablet_that_was_put_down_holds_nothing_up(env, h):
    v = come(env, h)
    k = answer(env, v, done=False, allergies_added=[{"substance": "latex"}])
    assert history(env, h, v)["checkin"]["filling"] and row(env, h, v)["tablet"]["code"] == v["code"], "the code is still needed when the page was closed"
    owner_rows_do(env, "UPDATE tablet_checkins SET key_until = now() - interval '1 second' WHERE encounter_id = %s", v["encounter_id"])
    assert not history(env, h, v)["checkin"]["filling"] and review(env, h, v).status_code == 200
    assert put(env, k, reason="x").status_code == 401 and [a["substance"] for a in chart(env, h, v)["allergies"]] == ["latex"]
    v2 = come(env, h)
    answer(env, v2, done=False, allergies_added=[{"substance": "latex"}])
    assert review(env, h, v2).status_code == 200, "nobody has to wait for the patient"


def test_taking_a_medicine_again(env, h):
    pid = patient(env, h)
    m = add(env, h, pid, "medications", name="timolol", eye="OU", sig="twice a day")
    v = come(env, h, pid)
    answer(env, v, meds_off=[m["med_id"]])
    assert review(env, h, v).status_code == 200
    v2 = come(env, h, pid)
    answer(env, v2, meds_added=[{"name": "Timolol", "eye": "OU"}])
    assert texts(history(env, h, v2)) == ["Takes again: timolol, both eyes"]
    assert review(env, h, v2).status_code == 200
    [x] = active(chart(env, h, v2), "medications")
    assert x["use_kind"] is None and x["use_words"] is None and x["med_id"] == m["med_id"]


@pytest.mark.parametrize("line, key", [("No asthma", "lung"), ("Mother had asthma", "lung"), ("Asthma ruled out", "lung"), ("Kidney stones", "kidney"), ("Shingles on the back", "herpes"), ("Genital herpes", "herpes"), ("Prediabetes", "diabetes"), ("Pulmonary hypertension", "pressure"),
                                       ("No stroke", "stroke"), ("Glaucoma suspect", "glaucoma"), ("Narrow angles", "glaucoma"), ("History of heart murmur", "slow"), ("Retinal vein occlusion", "retina"), ("Breast cancer screening", "cancer"), ("Family history of glaucoma", "glaucoma")])
def test_a_ticked_disease_is_never_swallowed_by_another_line(line, key):
    part = "health" if key in ca.HEALTH else "eyes"
    found = ca.rows({"history": {part: [key]}}, {"allergies": [], "medications": [], "problems": [{"description": line, "code": None}], "said": None, "open": True, "reason": None, "shown": {}})
    assert [r["id"] for r in found] == [f"has:{key}"]


def test_every_line_that_stands_for_a_disease_warns_as_loudly():
    """Every wording and code that takes the ticked disease's own line away: no stop of the drug check goes with it."""
    from app import cds, said_risks
    drugs = [{"name": n, "eye": "OU"} for n in ("timolol", "betaxolol", "brimonidine", "acetazolamide", "methazolamide", "atropine", "cyclopentolate", "prednisolone", "latanoprost", "pilocarpine", "phenylephrine", "ibuprofen", "doxycycline")]
    about = lambda al: {(a["message"].split(" ")[0], a["severity"]) for a in al if a["severity"] == "stop"}      # noqa: E731
    known = 0
    for key, (code, words) in ca.ON_LIST.items():
        said = about(cds.alerts(*said_risks.not_on_chart({"allergies": [], "problems": [], "tablet": ca.spoken({"history": {"health" if key in ca.HEALTH else "eyes": [key]}})["problems"]}, ""), drugs))
        for line in [{"code": None, "description": w} for w in words.split("|")] + [{"code": c, "description": "x"} for c in ("J45.909", "J44.9", "N18.30", "N18.6", "N17.9", "I44.2", "I44.7", "I45.10", "R00.1", "I50.9", "I48.91", "H20.9", "B00.52", "B02.33", "H40.1131", "H40.20X0", "Z33.1", "O09.90")]:
            line = {"problem_id": "x", "eye": "NA", "status": "active", **line}
            if ca._has(key, [line]):
                known += 1
                if key == "kidney" and line["code"] == "N18.30":      # the physician knows the stage, the patient only ticked "kidney disease"
                    continue
                assert said <= about(cds.alerts([], [line], drugs)), (key, line)
    assert known > 90


def test_none_typed_into_a_box_is_no_entry(env, h):
    v = come(env, h)
    answer(env, v, allergies_added=[{"substance": "NKDA"}], meds_added=[{"name": "none"}], history={"other": "I do not have asthma, just a cough"})
    assert [(r["kind"], r["text"]) for r in history(env, h, v)["checkin"]["rows"]] == [("ask", "Wrote “NKDA” under allergies"), ("ask", "Wrote “none” under medicines"), ("ask", "Wrote under other diseases: “I do not have asthma, just a cough”")]
    assert "asthma" not in stops(env, h, v, "timolol")
    assert review(env, h, v).status_code == 200
    c = chart(env, h, v)
    assert not c["allergies"] and not c["medications"] and not c["problems"] and "allergies" not in c["asked"]
    v = come(env, h)
    answer(env, v, allergies_added=[{"substance": "none"}], allergies_right=True, meds_added=[{"name": "nothing"}], meds_right=True)
    assert texts(history(env, h, v)) == [] and review(env, h, v).status_code == 200 and chart(env, h, v)["asked"]["allergies"]["known_none"], "the button says so, too"


def test_contact_details_are_what_the_patient_changed(env, h):
    """The front desk corrects the phone while the tablet still shows the old one: the old one is not offered as new. What was changed on a tablet nobody finished is not lost."""
    v = come(env, h)
    k = opened(env, v)
    env["client"].patch(f"/patients/{v['patient_id']}", headers=h["frontdesk"], json={"phone": "555-0222"})
    owner_rows_do(env, "UPDATE patients SET phone = '555-0222' WHERE patient_id = %s", v["patient_id"])
    assert put(env, k, contact={**k["contact"], "city": "Springfield"}).status_code == 200
    assert row(env, h, v)["tablet"]["contact"] == [], "not while the patient is at it"
    env["client"].post(f"/encounters/{v['encounter_id']}/tablet", headers=h["frontdesk"])
    t = row(env, h, v)["tablet"]
    assert [(x["key"], x["new"]) for x in t["contact"]] == [("city", "Springfield")] and t["contact_id"] != t["checkin_id"]
    assert env["client"].post(f"/encounters/{v['encounter_id']}/cancel", headers=h["provider"], json={"reason": "left early"}).status_code == 200
    assert [x["role"] for x in titles(env, v, tablet.CONTACT_TASK)] == ["frontdesk"] and [x["role"] for x in titles(env, v, tablet.TASK)] == ["technician"]
    v2 = come(env, h, v["patient_id"])
    answer(env, v2, contact={"phone": "555-0333"})
    t2 = row(env, h, v2)["tablet"]
    assert env["client"].post(f"/tablet-checkins/{t2['contact_id']}/contact", headers=h["frontdesk"], json={"keep": ["phone"], "state": t2["contact_state"]}).json() == {"changed": ["phone"]}
    assert titles(env, v, tablet.CONTACT_TASK) == [], "the earlier details stood in the boxes of this one"


def test_a_contact_task_ends_only_with_its_own_answers(env, h):
    v = come(env, h)
    answer(env, v, contact={"city": "Springfield"})
    assert env["client"].post(f"/encounters/{v['encounter_id']}/cancel", headers=h["provider"], json={"reason": "left early"}).status_code == 200
    v2 = come(env, h, v["patient_id"])
    answer(env, v2, contact={"phone": "555-0333"})
    owner_rows_do(env, "ALTER TABLE tablet_checkins DISABLE TRIGGER tablet_checkin_rules; UPDATE tablet_checkins SET shown = jsonb_set(shown, '{from}', '[]'); ALTER TABLE tablet_checkins ENABLE TRIGGER tablet_checkin_rules")
    t2 = row(env, h, v2)["tablet"]
    assert env["client"].post(f"/tablet-checkins/{t2['contact_id']}/contact", headers=h["frontdesk"], json={"keep": ["phone"], "state": t2["contact_state"]}).status_code == 200
    assert len(titles(env, v, tablet.CONTACT_TASK)) == 1


def test_what_is_denied_is_seen_before_it_is_written_down(env, h):
    pid = patient(env, h)
    add(env, h, pid, "problems", description="Primary open-angle glaucoma", code="H40.1131", eye="OU")
    v = come(env, h, pid)
    answer(env, v, history={"eyes_none": True})
    w = history(env, h, v)["checkin"]["rows"]
    assert [(r["kind"], r["text"][:60]) for r in w] == [("ask", "Says no to glaucoma. The list has: Primary open-angle glauco"), ("history", "Denied: glaucoma, macular degeneration, retinal tear or deta")]
    assert review(env, h, v, leave=(w[1]["text"],)).status_code == 200
    assert "Denied" not in dict(map(tuple, (history(env, h, v)["history"] or {"lines": []})["lines"]))
    v2 = come(env, h, pid)
    answer(env, v2, history={"eyes_none": True})
    assert review(env, h, v2).status_code == 200 and "Denied" in dict(map(tuple, history(env, h, v2)["history"]["lines"]))
    v3 = come(env, h, pid)
    answer(env, v3, history={"eyes_none": True})
    assert texts(history(env, h, v3)) == [], "said and looked at before: not again at every visit"


def test_who_has_left_leaves_no_open_tablet(env, h):
    v = come(env, h)
    k = answer(env, v, done=False, allergies_added=[{"substance": "sulfa"}])
    assert env["client"].post(f"/appointments/{v['appointment_id']}/status", headers=h["frontdesk"], json={"status": "left"}).status_code == 200
    assert put(env, k, reason="x").status_code == 401 and start(env, v["code"]).status_code == 404
    assert [x["role"] for x in titles(env, v, tablet.TASK)] == ["technician"] and texts(history(env, h, v)) == ["Allergic to sulfa"]


def test_a_disease_that_was_a_mistake_does_not_come_back(env, h):
    v = come(env, h)
    answer(env, v, history={"health": ["lung", "diabetes"], "health_none": True})
    review(env, h, v)
    p = next(x for x in active(chart(env, h, v), "problems") if "Asthma" in x["description"])
    assert env["client"].post(f"/problems/{p['problem_id']}/end", headers=h["provider"], json={"outcome": "mistake", "reason": "not asthma, tested"}).status_code == 200
    k = opened(env, come(env, h, v["patient_id"]))
    assert k["history"]["health"] == ["diabetes"] and not k["history"]["health_none"], "asked anew"


def test_a_pregnancy_is_asked_every_time(env, h):
    v = come(env, h)
    answer(env, v, history={"health": ["pregnant"], "health_none": True})
    review(env, h, v)
    assert opened(env, come(env, h, v["patient_id"]))["history"]["health"] == []


def test_another_reaction_or_other_directions_are_asked_about(env, h):
    pid = patient(env, h)
    add(env, h, pid, "allergies", substance="sulfa", reaction="rash")
    add(env, h, pid, "medications", name="Metformin", eye="NA", sig="once a day")
    v = come(env, h, pid)
    answer(env, v, allergies_added=[{"substance": "Sulfa", "reaction": "could not breathe"}], meds_added=[{"name": "metformin", "how": "twice a day"}], allergies_right=True, meds_right=True)
    assert [(r["kind"], r["text"]) for r in history(env, h, v)["checkin"]["rows"]] == [("ask", "Allergy to Sulfa: writes “could not breathe”, the list says rash"), ("ask", "metformin: writes “twice a day”, the list says once a day")]
    assert review(env, h, v).status_code == 200 and chart(env, h, v)["asked"] == {}


def test_what_arrives_during_the_signature_is_not_lost(env, h):
    import threading
    import time
    for n in range(8):
        eid, pid, _, body = new_visit(env["client"], h)
        BORN[pid] = str(owner_rows(env, "SELECT dob FROM patients WHERE patient_id = %s", pid)[0]["dob"])
        v = {"patient_id": pid, "encounter_id": eid, **env["client"].post(f"/encounters/{eid}/tablet", headers=h["technician"]).json()}
        k, got = opened(env, v), {}
        t = threading.Thread(target=lambda: got.update(sign=sign(env["client"], h, eid, body).status_code))
        t.start()
        time.sleep(0.01 * n)
        stored = put(env, k, allergies_added=[{"substance": "latex"}]).status_code == 200
        t.join()
        assert got["sign"] == 200 and len(titles(env, v, tablet.TASK)) == stored, n


def test_the_same_key_hears_again_that_it_is_done(env, h):
    v = come(env, h)
    k = answer(env, v, reason="sudden loss of vision")
    again = env["client"].post("/tablet/done", headers=bearer(k["key"]))
    assert again.status_code == 200 and again.json()["urgent"] is True and put(env, k, reason="x").status_code == 401
    assert review(env, h, v).status_code == 200 and env["client"].post("/tablet/done", headers=bearer(k["key"])).status_code == 401


def test_switched_off_shows_no_code(env, h):
    v = come(env, h)
    env["client"].put("/clinic/tablet", headers=h["admin"], json={"on": False})
    assert row(env, h, v)["tablet"]["code"] is None and start(env, v["code"]).status_code == 404


def test_small_things_of_the_review():
    base = {"allergies": [], "medications": [], "problems": [], "said": None, "open": True, "reason": "no eye pain; booked for: check", "shown": {}}
    t = lambda a, **c: [r["text"] for r in ca.rows(a, {**base, **c})]      # noqa: E731
    assert t({"reason": "eye pain"}) == ["Comes for: “eye pain”"] and t({"reason": "No eye pain."}) == []
    assert t({"allergies_added": [{"substance": "sulfa", "reaction": "rash"}, {"substance": "Sulfa", "reaction": "hives"}]}) == ["Allergic to sulfa (rash; hives)"]
    assert t({"meds_added": [{"name": "Latanoprost", "how": "at bedtime"}, {"name": "Metformin"}]}) == ["Takes Latanoprost (eye not said): at bedtime", "Takes Metformin"]
    ids = lambda a: [r["id"] for r in ca.rows(a, base)]      # noqa: E731
    assert ids({"allergies_added": [{"substance": "latex"}, {"substance": "sulfa"}]})[1:] == ids({"allergies_added": [{"substance": "sulfa"}]}), "an unticked line stays the same one"
    assert len(set(ids({"meds_added": [{"name": "timolol", "how": x, "eye": "OD"} for x in ("daily", "twice a day")]}))) == 2


def test_the_code_is_stored_nowhere(env, h):
    v = come(env, h)
    path = f"/encounters/{v['encounter_id']}/tablet"
    assert env["client"].post(path, headers={**h["frontdesk"], "X-Aetheris-Save": "a" * 32}).status_code == 400, "saves.py would keep the answer"
    r = env["client"].post(path, headers=h["frontdesk"])
    assert r.status_code == 201 and not owner_rows(env, "SELECT 1 FROM saves WHERE answer::text LIKE %s", f"%{r.json()['code']}%")


def test_the_copy_of_the_record_names_what_waits(env, h):
    from app import record_copy, db
    v = come(env, h)
    answer(env, v, allergies_added=[{"substance": "sulfa"}], history={"other": "gout"})
    clinic = owner_rows(env, "SELECT clinic_id FROM patients WHERE patient_id = %s", v["patient_id"])[0]["clinic_id"]
    with db.scoped(str(clinic), "") as conn:
        x = record_copy._loose(conn, v["patient_id"])
    assert x["allergies"] == ["Allergic to sulfa."] and x["problems"] == ["gout."]


# ---------- the questions, and random answers ----------

def test_the_page_and_the_server_ask_the_same_questions():
    web = pathlib.Path(__file__).parents[2] / "web" / "lib" / "checkin_questions.json"
    assert json.loads(web.read_text()) == ca.Q
    assert set(ca.ON_LIST) == set(ca.NAMES)


def random_answers(rng) -> dict:
    pick = lambda d: rng.sample(list(d), rng.randrange(0, 4))      # noqa: E731
    return {"reason": rng.choice(["", "new glasses", "blurry"]), "allergies_added": [{"substance": s, "reaction": rng.choice(["", "rash"])} for s in rng.sample(["sulfa", "latex", "penicillin", "iodine"], rng.randrange(0, 3))],
            "allergies_right": rng.random() < .5, "meds_right": rng.random() < .5, "meds_added": [{"name": n, "how": rng.choice(["", "daily"])} for n in rng.sample(["metformin", "lisinopril", "warfarin"], rng.randrange(0, 3))],
            "history": {"health": [k for k in pick(ca.HEALTH) if k != "pregnant"], "health_none": rng.random() < .5, "eyes": pick(ca.EYES), "operations": [{"what": w, "eye": rng.choice(["OD", "OS", "OU", "NA"])} for w in pick(ca.OPERATIONS)],
                        "family": [{"what": w, "who": rng.sample(list(ca.RELATIVES), rng.randrange(0, 3))} for w in pick(ca.FAMILY)], "social": {k: rng.choice([None, *v]) for k, v in ca.SOCIAL.items()}}}


@pytest.mark.parametrize("seed", range(int(__import__("os").environ.get("TABLET_N", "6"))))
def test_any_answers_reach_the_chart_once_and_whole(env, h, seed):
    """Two visits, random answers, random ticks: everything ticked stands on the chart exactly once, nothing unticked does, and after the press nothing is left to ask."""
    rng = random.Random(seed + int(__import__("os").environ.get("SEED", "0")) * 1000)
    pid = patient(env, h)
    want = {"allergies": set(), "medications": set(), "problems": set()}
    for _ in range(2):
        v = come(env, h, pid)
        answer(env, v, **random_answers(rng))
        w = history(env, h, v)["checkin"]
        keep = [r for r in w["rows"] if rng.random() < .7]
        for r in keep:
            kind = {"allergy": "allergies", "med": "medications", "has": "problems"}.get(r["kind"])
            if kind:
                want[kind].add(r["text"].removeprefix("Allergic to ").removeprefix("Takes ").split(" (")[0].split(":")[0])
        r = env["client"].post(f"/tablet-checkins/{w['checkin_id']}/review", headers=h["technician"], json={"keep": [x["id"] for x in keep], "state": w["state"]})
        assert r.status_code == 200, r.text
        c = chart(env, h, v)
        have = {"allergies": [a["substance"] for a in c["allergies"]], "medications": [m["name"] for m in c["medications"]], "problems": [p["description"].split(" (")[0] for p in c["problems"]]}
        assert {k: sorted(x) for k, x in have.items()} == {k: sorted(x) for k, x in want.items()}, (seed, w["rows"])
        lines = dict(map(tuple, (r.json()["history"] or {"lines": []})["lines"]))
        for x in keep:
            if x["kind"] == "history":
                label, text = x["text"].split(": ", 1)
                assert lines[label] == text
        assert env["client"].post(f"/encounters/{v['encounter_id']}/cancel", headers=h["provider"], json={"reason": "left early"}).status_code == 200
