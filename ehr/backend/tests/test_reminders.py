"""Texts before a visit and what patients answer (app/reminders.py, migration 080). Nothing leaves: the test sender keeps every text in the database."""
import datetime as dt
import json
import os
import pathlib
import random
import uuid

import pytest

from app import config, reminders, worker
from tests.test_desk import NAMES, owner_rows_do
from tests.test_integrity import h, owner_rows, queue  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

NUMBERS = iter(f"214555{n:04d}" for n in range(1000, 9999))


@pytest.fixture(autouse=True)
def clean(env, h):
    owner_rows_do(env, "DELETE FROM patient_texts")
    owner_rows_do(env, "DELETE FROM text_stops")
    owner_rows_do(env, "UPDATE appointments SET starts_at = starts_at - interval '400 days' WHERE starts_at > now() - interval '100 days'")
    owner_rows_do(env, "UPDATE clinics SET reminders = true, reminders_ran = NULL, hours = NULL, phone = '(214) 555-0199'")
    was, reminders.FROM, reminders.UNTIL = (reminders.FROM, reminders.UNTIL), 0, 24      # the tests run at any hour
    yield
    reminders.FROM, reminders.UNTIL = was


def patient(env, h, phone="", first="Nora", **more):
    r = env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": first, "last_name": "Text" + str(uuid.uuid4()).translate(NAMES), "dob": "1961-02-03", "phone": next(NUMBERS) if phone == "" else phone, **more})
    assert r.status_code == 201, r.text
    return r.json()["patient_id"]


def booking(env, h, days, pid=None, hour=10, fresh=False, reason="pressure check", **more):
    pid = pid or patient(env, h)
    at = dt.datetime.combine(dt.date.today() + dt.timedelta(days=days), dt.time(hour), dt.timezone.utc)
    r = env["client"].post("/appointments?confirm_second=true", headers=h["provider"], json={"patient_id": pid, "starts_at": at.isoformat(), "reason": reason, **more})
    assert r.status_code == 201, r.text
    a = r.json()
    if not fresh:
        owner_rows_do(env, "UPDATE appointments SET created_at = now() - interval '9 days' WHERE appointment_id = %s", a["appointment_id"])
    owner_rows_do(env, "UPDATE appointments SET closed_ok = ARRAY['weekday'] WHERE appointment_id = %s", a["appointment_id"])
    return {**a, "patient_id": pid}


def clinic(env):
    return owner_rows(env, "SELECT clinic_id FROM users WHERE email = 'frontdesk@demo.example'")[0]["clinic_id"]


def run(env):
    return reminders.run(clinic(env))


def texts(env, pid, way="out"):
    return [t["body"] for t in owner_rows(env, "SELECT body FROM patient_texts WHERE patient_id = %s AND way = %s ORDER BY at", pid, way)]


def says(env, h, pid, words, code=200):
    r = env["client"].post(f"/patients/{pid}/texts/answer", headers=h["frontdesk"], json={"said": words})
    assert r.status_code == code, r.text
    return r.json()


def now_(env, a):
    return owner_rows(env, "SELECT * FROM appointments WHERE appointment_id = %s", a["appointment_id"])[0]


def desk(env, h):
    r = env["client"].get("/texts", headers=h["frontdesk"])
    assert r.status_code == 200, r.text
    return r.json()


def yesterday(env):
    """A night goes by since the texts of today."""
    owner_rows_do(env, "UPDATE patient_texts SET at = at - interval '1 day'")


# ---------- the rules

@pytest.mark.parametrize("said, kind", json.loads((pathlib.Path(__file__).parent / "text_wordings.json").read_text(encoding="utf-8")))      # read by web/e2e/texts_unit.mjs, too
def test_an_answer_counts_only_as_a_whole_known_wording(said, kind):
    assert reminders.read(said) == kind


def test_a_thumb_from_another_make_of_phone():
    about = "Eye Clinic: Nora, your visit is Tuesday, Jan 5 at 10:00 AM with Dr. A."
    assert reminders.read(f"Liked “{about}”", about) == "yes" and reminders.read("Liked “Eye Clinic: Nora, your vis…”", about) == "yes"
    assert reminders.read("Liked “Something else entirely”", about) == "other" and reminders.read(f"Disliked “{about}”", about) == "other"


def test_no_wording_stands_in_two_lists_and_the_web_reads_the_same_file():
    every = [w for k in reminders.KINDS for w in reminders.W[k]]
    assert len(every) == len(set(every)) and all(reminders.read(w) == k for k in reminders.KINDS for w in reminders.W[k])
    here = pathlib.Path(reminders.__file__).parent
    assert json.loads((here.parents[1] / "web" / "lib" / "text_replies.json").read_text()) == reminders.W
    # a carrier takes these for STOP; our text must ask for none of them
    assert not any(x in reminders.W["texts"]["reminder"].split() for x in ("CANCEL", "END", "QUIT"))


@pytest.mark.parametrize("phone, ten", [("214-555-0201", "2145550201"), ("(214) 555-0201", "2145550201"), ("+1 214 555 0201", "2145550201"), ("12145550201", "2145550201"), ("2145550201", "2145550201"),
                                        ("555-0100", None), ("214-555-0201 ext 4", None), ("214-555-0201 or 214-555-0202", None), ("work", None), ("", None), (None, None), ("114-555-0201", None), ("+44 20 7946 0958", None)])
def test_numbers(phone, ten):
    assert reminders.number(phone) == ten


# ---------- who gets a text, and when

def test_one_text_three_days_before_and_one_the_day_before(env, h):
    far, near = booking(env, h, 4), booking(env, h, 3)
    assert run(env) == 1 and run(env) == 0 and not texts(env, far["patient_id"])
    (t,) = texts(env, near["patient_id"])
    assert t.startswith("Eye Clinic: Nora, your visit is ") or ": Nora, your visit is " in t
    assert "at 10:00 AM with " in t and "YES" in t and "NO " in t and "(214) 555-0199" in t and "pressure" not in t      # never why they come
    yesterday(env)
    owner_rows_do(env, "UPDATE appointments SET starts_at = starts_at - interval '2 days' WHERE appointment_id = %s", near["appointment_id"])
    owner_rows_do(env, "UPDATE patient_texts SET starts_at = starts_at - interval '2 days'")      # two days go by
    run(env); run(env)
    assert len(texts(env, near["patient_id"])) == 2 and "your visit is tomorrow, " in texts(env, near["patient_id"])[1]


def test_who_gets_none(env, h):
    c = env["client"]
    booked_today, cancelled, off = booking(env, h, 2, fresh=True), booking(env, h, 2), booking(env, h, 1)
    assert c.post(f"/appointments/{cancelled['appointment_id']}/status", headers=h["frontdesk"], json={"status": "cancelled"}).status_code == 200
    assert c.post(f"/appointments/{off['appointment_id']}/confirm", headers=h["frontdesk"], json={"starts_at": off["starts_at"]}).status_code == 200
    calls = {"no phone number on file": patient(env, h, phone=None), "no number that can get a text": patient(env, h, phone="555-0100"), "speaks Spanish, the texts are in English": patient(env, h, language="Spanish"),
             "needs an interpreter": patient(env, h, needs_interpreter=True)}
    sign = booking(env, h, 2, patient(env, h, language="American Sign Language", needs_interpreter=True))
    for p in calls.values():
        booking(env, h, 2, p)
    assert run(env) == 1 and texts(env, sign["patient_id"])      # somebody who signs reads the text
    assert {x["why"]: x["patient_id"] for x in desk(env, h)["call"]} == calls
    some = calls["needs an interpreter"]
    a = owner_rows(env, "SELECT * FROM appointments WHERE patient_id = %s", some)[0]
    assert c.post(f"/appointments/{a['appointment_id']}/confirm", headers=h["frontdesk"], json={"starts_at": a["starts_at"].isoformat()}).status_code == 200
    assert some not in [x["patient_id"] for x in desk(env, h)["call"]]


def test_nobody_is_sent_to_a_locked_door(env, h):
    a = booking(env, h, 2)
    day = (dt.date.today() + dt.timedelta(days=2)).isoformat()
    assert env["client"].post("/clinic/closures", headers=h["admin"], json=[{"from_day": day, "to_day": day, "label": "Painting"}]).status_code == 201
    try:
        assert run(env) == 0 and not desk(env, h)["call"]      # on the list of bookings to move
    finally:
        owner_rows_do(env, "DELETE FROM closures")
    assert run(env) == 1 and texts(env, a["patient_id"])


def test_only_by_day_and_only_when_it_is_on(env, h):
    booking(env, h, 2)
    hour = owner_rows(env, "SELECT extract(hour FROM now() AT TIME ZONE time_zone)::int AS h FROM clinics WHERE clinic_id = %s", clinic(env))[0]["h"]
    reminders.FROM, reminders.UNTIL = (hour + 1, 24) if hour < 23 else (0, hour)
    assert run(env) == 0
    reminders.FROM, reminders.UNTIL = 0, 24
    owner_rows_do(env, "UPDATE clinics SET reminders = false")
    assert run(env) == 0 and reminders.run_due() == 0
    owner_rows_do(env, "UPDATE clinics SET reminders = true, reminders_ran = NULL")
    assert reminders.run_due() == 1 and reminders.run_due() == 0      # as the worker does it


def test_two_visits_on_one_day_are_one_text(env, h):
    a = booking(env, h, 2, hour=10)
    b = booking(env, h, 2, a["patient_id"], hour=15)
    assert run(env) == 1 and run(env) == 0
    (t,) = texts(env, a["patient_id"])
    assert "at 10:00 AM with" in t and "and at 3:00 PM with" in t
    assert says(env, h, a["patient_id"], "yes")["result"] == "confirmed" and now_(env, a)["confirmed_at"] and now_(env, b)["confirmed_at"]
    assert says(env, h, a["patient_id"], "no")["result"] == "desk" and now_(env, a)["status"] == now_(env, b)["status"] == "scheduled"


def test_a_text_that_does_not_arrive_is_a_call_and_never_sent_again(env, h):
    a, b = booking(env, h, 2, patient(env, h, phone="214-555-0000")), booking(env, h, 2)
    assert run(env) == 1 and run(env) == 0
    assert [(x["patient_id"], x["why"]) for x in desk(env, h)["call"]] == [(a["patient_id"], "the text did not arrive")]
    # the program died between writing it down and sending it
    owner_rows_do(env, "UPDATE patient_texts SET state = 'sending', at = at - interval '11 minutes' WHERE patient_id = %s", b["patient_id"])
    assert run(env) == 0 and {x["patient_id"] for x in desk(env, h)["call"]} == {a["patient_id"], b["patient_id"]}


# ---------- answers

def test_yes_is_of_this_time_with_this_doctor(env, h):
    a = booking(env, h, 3)
    run(env)
    r = says(env, h, a["patient_id"], "Yes")
    assert r["result"] == "confirmed" and r["answer"].startswith("Thank you, Nora. We expect you ") and now_(env, a)["confirmed_at"] and not now_(env, a)["confirmed_by"]
    day = dt.datetime.fromisoformat(a["starts_at"]).date().isoformat()
    assert [x["confirmed_at"] is not None for x in env["client"].get(f"/appointments?day={day}", headers=h["frontdesk"]).json() if x["appointment_id"] == a["appointment_id"]] == [True]
    assert env["client"].post(f"/appointments/{a['appointment_id']}/move", headers=h["frontdesk"], json={"starts_at": (dt.datetime.fromisoformat(a["starts_at"]) + dt.timedelta(hours=2)).isoformat()}).status_code == 200
    assert now_(env, a)["confirmed_at"] is None
    assert run(env) == 1 and "at 12:00 PM" in texts(env, a["patient_id"])[-1]      # another time is another reminder
    assert says(env, h, a["patient_id"], "yes")["result"] == "confirmed"


def test_no_cancels_as_the_desk_does_and_feeds_the_waiting_list(env, h):
    a = booking(env, h, 3)
    run(env)
    r = says(env, h, a["patient_id"], "NO")
    assert r["result"] == "cancelled" and "is cancelled. We will call you" in r["answer"] and now_(env, a)["status"] == "cancelled"
    assert owner_rows(env, "SELECT status FROM recalls WHERE recall_id = %s", now_(env, a)["recall_id"])[0]["status"] == "due"
    assert owner_rows(env, "SELECT 1 FROM freed_times WHERE starts_at = %s AND provider_id = %s", a["starts_at"], a["provider_id"])
    assert not desk(env, h)["open"] and [x["what"] for x in desk(env, h)["today"]] == ["sent", "cancelled"]
    r = says(env, h, a["patient_id"], "no")      # once more: nothing happens, nobody is asked
    assert r["result"] == "none" and not desk(env, h)["open"]
    r = says(env, h, a["patient_id"], "yes")      # a change of mind is never silent
    assert r["result"] == "desk" and "call you" in r["answer"] and desk(env, h)["open"][0]["why"] == "says yes, but that visit was cancelled" and now_(env, a)["status"] == "cancelled"


def test_a_no_that_a_person_has_to_read(env, h, monkeypatch):
    c = env["client"]
    def asked(a, why):
        r = says(env, h, a["patient_id"], "no")
        assert r["result"] == "desk" and now_(env, a)["status"] == "scheduled", why
        assert [x["why"] for x in desk(env, h)["open"] if x["patient_id"] == a["patient_id"]] == [why]
    worried = booking(env, h, 2, reason="sudden flashes and a curtain in the left eye")
    called = booking(env, h, 2)
    assert c.post(f"/patients/{called['patient_id']}/calls", headers=h["frontdesk"], json={"call_id": str(uuid.uuid4()), "said": "right eye hurts badly"}).status_code == 201
    moved = booking(env, h, 2)
    run(env)
    owner_rows_do(env, "UPDATE appointments SET starts_at = starts_at + interval '1 hour' WHERE appointment_id = %s", moved["appointment_id"])
    asked(worried, "called about the eye lately" if owner_rows(env, "SELECT 1 FROM patient_calls WHERE patient_id = %s", worried["patient_id"]) else "look at why they come before you cancel")
    asked(called, "called about the eye lately")
    asked(moved, "says no, but the visit was changed since the reminder")
    op = booking(env, h, 2, reason="PO1 OD")
    asks = booking(env, h, 2)
    assert c.post(f"/patients/{asks['patient_id']}/calls", headers=h["frontdesk"], json={"call_id": str(uuid.uuid4()), "said": "asks about parking", "can_wait": True}).status_code == 201
    done = booking(env, h, 2, reason="pressure check")
    assert c.post(f"/patients/{done['patient_id']}/treatments", headers=h["provider"], json={"name": "Cataract surgery", "eye": "OD", "done_on": dt.date.today().isoformat()}).status_code == 201
    run(env)
    asked(op, "this visit belongs to an operation"); asked(asks, "called lately: look at that first"); asked(done, "treated today: ask whether the visit can wait")
    soon = booking(env, h, 2)
    run(env)
    monkeypatch.setattr(reminders, "TOO_CLOSE", dt.timedelta(days=3))
    asked(soon, "the visit begins soon")


def test_a_family_on_one_number(env, h):
    phone = next(NUMBERS)
    a, b = booking(env, h, 2, patient(env, h, phone, "Mia")), booking(env, h, 2, patient(env, h, phone, "Leo"))
    assert run(env) == 2
    assert says(env, h, a["patient_id"], "yes")["result"] == "desk" and not now_(env, a)["confirmed_at"] and not now_(env, b)["confirmed_at"]
    assert says(env, h, a["patient_id"], "no")["result"] == "desk" and now_(env, a)["status"] == now_(env, b)["status"] == "scheduled"
    phone2 = next(NUMBERS)
    d, e = booking(env, h, 2, patient(env, h, phone2, "Mia"), hour=9), booking(env, h, 2, patient(env, h, phone2, "Leo"), hour=11)
    run(env)
    for x in (d, e):      # the newest text is Leo's: with Mia's settled, a yes is his. The other way round nobody knows
        other = e if x is d else d
        assert env["client"].post(f"/appointments/{x['appointment_id']}/confirm", headers=h["frontdesk"], json={"starts_at": x["starts_at"]}).status_code == 200
        if x is d:
            assert says(env, h, d["patient_id"], "yes")["result"] == "confirmed" and now_(env, other)["confirmed_at"]
    assert says(env, h, a["patient_id"], "my eye is fine, can Leo come later?")["result"] == "desk"
    assert desk(env, h)["open"][-1]["why"] == "this number belongs to more than one patient: ask who wrote"


def test_words_of_their_own_reach_a_person_and_bad_ones_the_doctors(env, h):
    c, a, b = env["client"], booking(env, h, 2), booking(env, h, 2)
    run(env)
    r = says(env, h, a["patient_id"], "Can I come at 4 instead?")
    assert r["result"] == "desk" and "do not wait for us: call (214) 555-0199" in r["answer"]
    assert says(env, h, a["patient_id"], "or Friday")["answer"] is None      # not the same sentence again
    says(env, h, b["patient_id"], "Since this morning I have sudden loss of vision in my right eye")
    rows = desk(env, h)["open"]
    assert [(x["patient_id"], x["said"], bool(x["call_id"])) for x in rows] == [(a["patient_id"], "Can I come at 4 instead?", False), (a["patient_id"], "or Friday", False), (b["patient_id"], "Since this morning I have sudden loss of vision in my right eye", True)]
    (call,) = [x for x in c.get("/calls", headers=h["provider"]).json() if x["patient_id"] == b["patient_id"]]
    assert call["first"] and call["taken_by_name"] == "the patient, by text message" and "loss of vision" in call["words"]
    assert c.get(f"/patients/{b['patient_id']}", headers=h["provider"]).json()["calls"][0]["said"].startswith("Since this morning")
    # the front desk thinks it is the eye: the same way
    assert c.post(f"/texts/{rows[0]['text_id']}/doctors", headers=h["frontdesk"]).status_code == 200
    assert [x["taken_by_name"] for x in c.get("/calls", headers=h["provider"]).json() if x["patient_id"] == a["patient_id"]] not in ([], ["the patient, by text message"])
    for how, row in (("dealt", rows[1]), ("comes", rows[0])):
        assert c.post(f"/texts/{row['text_id']}/over", headers=h["frontdesk"], json={"how": how, "starts_at": a["starts_at"]}).status_code == 200
    assert now_(env, a)["confirmed_at"] and c.post(f"/texts/{rows[0]['text_id']}/over", headers=h["frontdesk"], json={"how": "dealt"}).status_code == 409
    assert c.post(f"/texts/{rows[2]['text_id']}/over", headers=h["frontdesk"], json={"how": "cancel", "starts_at": "2031-01-01T10:00:00Z"}).status_code == 409 and now_(env, b)["status"] == "scheduled"
    assert c.post(f"/texts/{rows[2]['text_id']}/over", headers=h["frontdesk"], json={"how": "cancel", "starts_at": b["starts_at"]}).status_code == 200 and now_(env, b)["status"] == "cancelled"


def test_no_second_text_while_an_answer_waits(env, h):
    a = booking(env, h, 1)
    run(env)
    says(env, h, a["patient_id"], "is parking free")
    yesterday(env)
    assert run(env) == 0
    (row,) = desk(env, h)["open"]
    assert env["client"].post(f"/texts/{row['text_id']}/over", headers=h["frontdesk"], json={"how": "dealt"}).status_code == 200
    assert run(env) == 1


def test_stop_start_and_a_wrong_number(env, h):
    c, a = env["client"], booking(env, h, 3)
    run(env)
    assert "no more texts" in says(env, h, a["patient_id"], "STOP")["answer"]
    b = booking(env, h, 2, a["patient_id"])
    assert run(env) == 0 and [x["why"] for x in desk(env, h)["call"] if x["starts_at"][:10] == b["starts_at"][:10]] == ["does not want texts"]
    assert c.put(f"/patients/{a['patient_id']}/texts", headers=h["frontdesk"], json={"on": True}).status_code == 409      # only they can
    assert says(env, h, a["patient_id"], "start")["kind"] == "start" and run(env) == 1
    assert c.put(f"/patients/{a['patient_id']}/texts", headers=h["frontdesk"], json={"on": False}).json()["stop"] == "staff"
    assert c.put(f"/patients/{a['patient_id']}/texts", headers=h["frontdesk"], json={"on": True}).json()["stop"] is None
    assert says(env, h, a["patient_id"], "wrong number")["result"] == "desk" and now_(env, a)["status"] == "scheduled"
    assert "wrong number" in desk(env, h)["open"][0]["why"]
    d = booking(env, h, 2, patient(env, h, owner_rows(env, "SELECT phone FROM patients WHERE patient_id = %s", a["patient_id"])[0]["phone"]))
    assert run(env) == 0 and not texts(env, d["patient_id"])      # the number, whoever's chart it stands on


def test_switch_roles_and_production(env, h, monkeypatch):
    c = env["client"]
    assert c.put("/clinic/reminders", headers=h["frontdesk"], json={"on": True}).status_code == 403
    owner_rows_do(env, "UPDATE clinics SET phone = NULL, reminders = false")
    assert c.put("/clinic/reminders", headers=h["admin"], json={"on": True}).status_code == 409
    owner_rows_do(env, "UPDATE clinics SET phone = '(214) 555-0199'")
    r = c.put("/clinic/reminders", headers=h["admin"], json={"on": True}).json()
    assert r["on"] and "Nora, your visit is " in r["example"]
    a = booking(env, h, 2)
    monkeypatch.setattr(config, "mode", lambda: "production")
    assert run(env) == 0 and not texts(env, a["patient_id"])
    assert c.put("/clinic/reminders", headers=h["admin"], json={"on": True}).status_code == 409
    assert c.post(f"/patients/{a['patient_id']}/texts/answer", headers=h["frontdesk"], json={"said": "yes"}).status_code == 404
    with pytest.raises(RuntimeError):
        reminders.sender()


def test_the_worker_runs_it(env, h):
    a = booking(env, h, 2)
    owner_rows_do(env, "UPDATE clinics SET desk_agent = false, bill_agent = false")
    try:
        worker.agents()
    finally:
        owner_rows_do(env, "UPDATE clinics SET desk_agent = true, bill_agent = true")
    assert len(texts(env, a["patient_id"])) == 1


# ---------- what the safety review of 2027-01-02 found

def test_a_no_to_our_own_question_cancels_nothing(env, h):
    for words in ("Can I come at 4 instead?", "half of what I look at is not where it was, please phone"):
        a = booking(env, h, 2)
        run(env)
        assert "If something is wrong with your eye" in says(env, h, a["patient_id"], words)["answer"]
        assert says(env, h, a["patient_id"], "No")["result"] == "desk" and now_(env, a)["status"] == "scheduled"
        for x in desk(env, h)["open"]:
            assert env["client"].post(f"/texts/{x['text_id']}/over", headers=h["frontdesk"], json={"how": "dealt"}).status_code == 200
        assert says(env, h, a["patient_id"], "No")["result"] == "desk" and now_(env, a)["status"] == "scheduled"      # read by now, still the same question
        assert says(env, h, a["patient_id"], "yes please")["result"] == "desk" and not now_(env, a)["confirmed_at"]
        assert says(env, h, a["patient_id"], "ok")["result"] == "none" and not now_(env, a)["confirmed_at"]


def test_a_no_after_the_visit_was_booked_anew(env, h):
    a = booking(env, h, 2)
    run(env)
    assert says(env, h, a["patient_id"], "no")["result"] == "cancelled"
    assert says(env, h, a["patient_id"], "ok")["result"] == "none" and not desk(env, h)["open"]      # "We will call you": "ok"
    b = booking(env, h, 2, a["patient_id"], fresh=True)
    assert says(env, h, a["patient_id"], "cancel")["result"] == "desk" and now_(env, b)["status"] == "scheduled"
    assert "another one is booked" in desk(env, h)["open"][0]["why"]


def test_a_fault_while_cancelling_keeps_the_words(env, h, monkeypatch):
    a = booking(env, h, 2)
    run(env)
    def broken(*_):
        raise RuntimeError("x")
    monkeypatch.setattr(reminders, "appointment_status", broken)
    assert says(env, h, a["patient_id"], "no")["result"] == "desk" and now_(env, a)["status"] == "scheduled" and "please do it" in desk(env, h)["open"][0]["why"]


def test_an_answered_call_does_not_lose_the_no(env, h):
    """The booking rests on a doctor's "come this week": cancelling it asks the doctors again, which a patient's text cannot do in nobody's name."""
    c, pid = env["client"], patient(env, h)
    call = c.post(f"/patients/{pid}/calls", headers=h["frontdesk"], json={"call_id": str(uuid.uuid4()), "said": "glasses feel odd", "can_wait": True}).json()
    a = booking(env, h, 2, pid)
    assert c.post(f"/calls/{call['call_id']}/answer", headers=h["provider"], json={"answer": "week"}).status_code == 201
    run(env)
    assert says(env, h, pid, "No")["result"] == "desk" and now_(env, a)["status"] == "scheduled" and [x["said"] for x in desk(env, h)["open"]] == ["No"]


def test_two_charts_of_two_people_are_separated_again(env, h):
    from tests.test_join_charts import joined
    rose_phone = next(NUMBERS)
    rosa, rose = patient(env, h, first="Rosa"), patient(env, h, rose_phone, first="Rose")
    a = booking(env, h, 2, rose)
    join = joined(env, h, rosa, rose)
    assert run(env) == 1 and "Rosa, your visit" in texts(env, rosa)[0]
    r = env["client"].post(f"/chart-joins/{join}/separate", headers=h["admin"], json={"reason": "two people"})
    assert r.status_code == 200, r.text
    assert run(env) == 1 and "Rose, your visit" in texts(env, rose)[0]      # told on her own number
    r = says(env, h, rosa, "no")
    assert r["result"] == "desk" and "Rose" not in (r["answer"] or "") and now_(env, a)["status"] == "scheduled"
    (row,) = [x for x in desk(env, h)["open"] if x["patient_id"] == rosa]
    assert row["appointment_id"] is None and row["starts_at"] is None


def test_two_visits_after_a_join_are_two(env, h):
    from tests.test_join_charts import joined
    phone = next(NUMBERS)
    one, two = patient(env, h, phone), patient(env, h, phone)
    a, b = booking(env, h, 2, one, hour=10), booking(env, h, 2, two, hour=15)
    assert run(env) == 2
    joined(env, h, one, two)
    assert says(env, h, one, "no")["result"] == "desk" and now_(env, a)["status"] == now_(env, b)["status"] == "scheduled"


def test_old_and_wrong_numbers_change_nothing(env, h):
    c, a = env["client"], booking(env, h, 1)
    run(env)
    old = owner_rows(env, "SELECT phone FROM patient_texts WHERE patient_id = %s", a["patient_id"])[0]["phone"]
    assert says(env, h, a["patient_id"], "wrong number")["result"] == "desk"
    assert says(env, h, a["patient_id"], "No")["result"] == "desk" and now_(env, a)["status"] == "scheduled"
    assert says(env, h, a["patient_id"], "start")["result"] == "desk" and run(env) == 0      # not by the stranger
    for x in desk(env, h)["open"]:
        assert c.post(f"/texts/{x['text_id']}/over", headers=h["frontdesk"], json={"how": "dealt"}).status_code == 200
    assert c.patch(f"/patients/{a['patient_id']}", headers=h["frontdesk"], json={"phone": next(NUMBERS)}).status_code == 200
    assert not desk(env, h)["quiet"] and run(env) == 1      # the right number gets a reminder of its own
    b = booking(env, h, 2)
    run(env)
    old = owner_rows(env, "SELECT phone FROM patient_texts WHERE patient_id = %s", b["patient_id"])[0]["phone"]
    assert c.patch(f"/patients/{b['patient_id']}", headers=h["frontdesk"], json={"phone": next(NUMBERS)}).status_code == 200
    from app import db
    with db.scoped(clinic(env), "") as conn:
        r = reminders.incoming(conn, old, "no")
    assert r["result"] == "desk" and now_(env, b)["status"] == "scheduled" and "not on the chart any more" in desk(env, h)["open"][-1]["why"]


def test_what_comes_in_is_never_dropped(env, h):
    a, b = booking(env, h, 2), booking(env, h, 2)
    run(env)
    owner_rows_do(env, "UPDATE patient_texts SET state = 'failed', why = 'nobody knows whether it went' WHERE patient_id = %s", a["patient_id"])
    owner_rows_do(env, "UPDATE patient_texts SET at = at - interval '40 days' WHERE patient_id = %s", b["patient_id"])
    never = patient(env, h)
    for p in (a["patient_id"], b["patient_id"], never):
        assert says(env, h, p, "sudden loss of vision in my right eye")["result"] == "desk"
        assert [x["first"] for x in env["client"].get("/calls", headers=h["provider"]).json() if x["patient_id"] == p] == [True]
        assert says(env, h, p, "STOP")["kind"] == "stop" and owner_rows(env, "SELECT 1 FROM text_stops s JOIN patients p ON regexp_replace(p.phone, '\\D', '', 'g') = s.phone WHERE p.patient_id = %s", p)
    assert len(desk(env, h)["open"]) == 3


def test_a_long_text_reaches_the_doctor_whole(env, h):
    a = booking(env, h, 2)
    run(env)
    said = "Thank you for writing, the parking was good last time. " * 20 + "Since this morning sudden loss of vision in my right eye"
    says(env, h, a["patient_id"], said)
    (call,) = [x for x in env["client"].get("/calls", headers=h["provider"]).json() if x["patient_id"] == a["patient_id"]]
    assert call["said"] == said
    assert env["client"].post(f"/calls/{call['call_id']}/answer", headers=h["provider"], json={"answer": "today"}).status_code == 201


def test_after_stop_nothing_goes_out_and_only_they_take_it_back(env, h):
    c, a = env["client"], booking(env, h, 2)
    run(env)
    assert c.put(f"/patients/{a['patient_id']}/texts", headers=h["frontdesk"], json={"on": False}).json()["stop"] == "staff"
    assert "no more texts" in says(env, h, a["patient_id"], "STOP")["answer"]
    n = len(texts(env, a["patient_id"]))
    for x in ("ok", "what?", "no", "stop"):
        assert says(env, h, a["patient_id"], x)["answer"] is None
    assert len(texts(env, a["patient_id"])) == n and now_(env, a)["status"] == "scheduled" and [x["said"] for x in desk(env, h)["open"]] == ["what?", "no"]
    assert c.put(f"/patients/{a['patient_id']}/texts", headers=h["frontdesk"], json={"on": True}).status_code == 409


def test_what_the_last_text_says_is_true_or_they_are_told_again(env, h):
    c, a = env["client"], booking(env, h, 1, hour=16)
    move = lambda a, **x: c.post(f"/appointments/{a['appointment_id']}/move", headers=h["frontdesk"], json=x)      # noqa: E731
    at = lambda hour: dt.datetime.fromisoformat(a["starts_at"]).replace(hour=hour).isoformat()      # noqa: E731
    run(env)
    assert move(a, starts_at=at(8)).status_code == 200 and run(env) == 1 and says(env, h, a["patient_id"], "yes")["result"] == "confirmed"
    assert move(a, starts_at=at(16)).status_code == 200 and run(env) == 1 and "at 4:00 PM" in texts(env, a["patient_id"])[-1] and run(env) == 0
    # another doctor at the same time: the yes to the old text counts no more
    b = booking(env, h, 2)
    run(env)
    other = owner_rows(env, "INSERT INTO users (clinic_id, email, full_name, role, password_hash) SELECT clinic_id, gen_random_uuid() || '@demo.example', 'Dr. Else', 'provider', password_hash FROM users WHERE email = 'provider@demo.example' RETURNING user_id")[0]["user_id"]
    owner_rows_do(env, "UPDATE appointments SET provider_id = %s WHERE appointment_id = %s", other, b["appointment_id"])
    assert says(env, h, b["patient_id"], "yes")["result"] == "desk" and not now_(env, b)["confirmed_at"]
    # the second visit of the day is moved
    d = booking(env, h, 2, hour=10)
    e = booking(env, h, 2, d["patient_id"], hour=15)
    run(env)
    assert move(e, starts_at=dt.datetime.fromisoformat(e["starts_at"]).replace(hour=11).isoformat()).status_code == 200
    assert says(env, h, d["patient_id"], "yes")["result"] == "desk" and not now_(env, e)["confirmed_at"]
    # the day is closed meanwhile
    f = booking(env, h, 3)
    run(env)
    day = (dt.date.today() + dt.timedelta(days=3)).isoformat()
    assert c.post("/clinic/closures", headers=h["admin"], json=[{"from_day": day, "to_day": day, "label": "Painting"}]).status_code == 201
    try:
        assert says(env, h, f["patient_id"], "yes")["result"] == "desk" and not now_(env, f)["confirmed_at"]
    finally:
        owner_rows_do(env, "DELETE FROM closures")


def test_two_visits_are_never_ended_with_one_press(env, h):
    a = booking(env, h, 2, hour=10)
    b = booking(env, h, 2, a["patient_id"], hour=14)
    run(env)
    says(env, h, a["patient_id"], "no")
    (row,) = desk(env, h)["open"]
    assert row["several"]
    for how in ("cancel", "comes"):
        assert env["client"].post(f"/texts/{row['text_id']}/over", headers=h["frontdesk"], json={"how": how, "starts_at": a["starts_at"]}).status_code == 409
    assert now_(env, a)["status"] == now_(env, b)["status"] == "scheduled" and desk(env, h)["open"]


def test_a_visit_told_once_and_moved_since_still_counts(env, h):
    """Two visits of one day in one reminder; one is moved, and the next reminder names the other alone. "No" may mean the moved one, whose new day nobody has told them yet."""
    c = env["client"]
    a = booking(env, h, 1, hour=10)
    b = booking(env, h, 1, a["patient_id"], hour=15)
    run(env)
    later = (dt.datetime.fromisoformat(b["starts_at"]) + dt.timedelta(days=9)).isoformat()
    assert c.post(f"/appointments/{b['appointment_id']}/move", headers=h["frontdesk"], json={"starts_at": later}).status_code == 200
    assert run(env) == 1
    assert says(env, h, a["patient_id"], "no")["result"] == "desk" and now_(env, a)["status"] == now_(env, b)["status"] == "scheduled"
    # cancelled instead of moved: only one visit is left, and a clear answer counts
    d = booking(env, h, 1, hour=10)
    e = booking(env, h, 1, d["patient_id"], hour=15)
    run(env)
    assert c.post(f"/appointments/{e['appointment_id']}/status", headers=h["frontdesk"], json={"status": "cancelled"}).status_code == 200 and run(env) == 1
    assert says(env, h, d["patient_id"], "no")["result"] == "cancelled"


def test_it_says_when_it_stands_still(env, h):
    c = env["client"]
    owner_rows_do(env, "UPDATE clinics SET reminders = false, reminders_ran = now() - interval '5 days'")
    assert c.put("/clinic/reminders", headers=h["admin"], json={"on": True}).status_code == 200 and desk(env, h)["trouble"] is None
    owner_rows_do(env, "UPDATE clinics SET reminders_ran = reminders_ran - interval '55 minutes'")      # an hour later, no worker
    assert desk(env, h)["trouble"]
    assert reminders.run_due() == 0 and desk(env, h)["trouble"] is None


def test_somebody_else_on_the_number_waits_for_an_answer(env, h):
    phone = next(NUMBERS)
    a = booking(env, h, 2, patient(env, h, phone, "Mia"))
    run(env)
    says(env, h, a["patient_id"], "my eye itches a little")
    assert desk(env, h)["open"][0]["why"] is None
    b = booking(env, h, 2, patient(env, h, phone, "Leo"))
    assert run(env) == 0 and [(x["patient_id"], x["why"]) for x in desk(env, h)["call"]] == [(b["patient_id"], "somebody else on this number wrote, and nobody has read that yet")]
    says(env, h, a["patient_id"], "it itches more")
    assert "more than one patient" in desk(env, h)["open"][-1]["why"]


def test_ok_again_and_again_is_answered_once(env, h):
    a = booking(env, h, 2)
    run(env)
    assert says(env, h, a["patient_id"], "ok")["answer"] and [says(env, h, a["patient_id"], x)["answer"] for x in ("ok", "yes", "👍", "thanks")] == [None] * 4 and not desk(env, h)["open"]


# ---------- any order of steps

SAYS = {"yes": ["yes", "Y", "👍", "Yes, thank you"], "no": ["no", "Cancel", "can't make it"], "words": ["yes but later", "is it far?", "my eye is red and hurts since yesterday", "no I mean yes"], "stop": ["stop"], "start": ["start"]}


def test_any_order_of_steps(env, h):
    """Patients on shared and own numbers, days that go by, moves, cancellations, answers. After every step: nobody got one reminder twice, nobody who said STOP got one, a booking is cancelled or
    confirmed only by a clear answer that could mean no other visit, and every other answer stands in front of a person."""
    seed = int(os.environ.get("SEED", random.randrange(10 ** 6)))
    c = env["client"]
    for n in range(int(os.environ.get("TEXTS_N", 6))):
        rnd, log = random.Random(seed + n), []
        owner_rows_do(env, "DELETE FROM patient_texts"); owner_rows_do(env, "DELETE FROM text_stops")
        owner_rows_do(env, "UPDATE appointments SET starts_at = starts_at - interval '400 days' WHERE starts_at > now() - interval '100 days'")
        shared = next(NUMBERS)
        people = [patient(env, h, phone=shared if rnd.random() < .4 else "") for _ in range(4)]
        for p in people:
            for _ in range(rnd.choice((1, 1, 2))):
                booking(env, h, rnd.choice((1, 2, 3)), p, hour=rnd.randrange(8, 17), fresh=rnd.random() < .2, reason=rnd.choice(("pressure check", "sudden loss of vision", "Eylea, right eye")))
        stopped = set()
        where = f"SEED={seed + n} TEXTS_N=1"
        rows = lambda: {a["appointment_id"]: a for a in owner_rows(env, "SELECT a.*, p.phone FROM appointments a JOIN patients p USING (patient_id) WHERE a.patient_id = ANY(%s::uuid[]) ORDER BY a.starts_at, a.created_at", people)}
        for _ in range(14):
            step, was = rnd.choice(("run", "run", "day", "move", "off", "say", "say", "say", "say")), rows()
            before = owner_rows(env, "SELECT * FROM patient_texts ORDER BY at")
            some = rnd.choice(list(was.values()))
            log.append((step, str(some["appointment_id"])[:4]))
            if step == "run":
                run(env)
            elif step == "day":
                yesterday(env)
            elif step in ("move", "off") and some["status"] == "scheduled":
                day = dt.datetime.combine(dt.date.today() + dt.timedelta(days=rnd.choice((1, 2, 3))), dt.time(rnd.randrange(8, 17)), dt.timezone.utc)
                r = c.post(f"/appointments/{some['appointment_id']}/" + ("move" if step == "move" else "status"), headers=h["frontdesk"], json={"starts_at": day.isoformat()} if step == "move" else {"status": "cancelled"})
                assert r.status_code == 200, r.text
            elif step == "say" and any(t["phone"] == some["phone"] and t["step"] for t in before):
                kind = rnd.choice(("yes", "yes", "no", "no", "words", "stop", "start"))
                said = rnd.choice(SAYS[kind])
                r = says(env, h, some["patient_id"], said)
                log.append((said, r["result"]))
                now, late = rows(), [k for k, a in was.items()]
                told = [t for t in before if t["phone"] == some["phone"] and t["step"]]
                newest = {}      # each booking with the time it was told last
                for t in told:
                    for x in t["named"]:
                        newest[x] = t
                maybe = {x for x, t in newest.items() if t["starts_at"] > dt.datetime.now(dt.timezone.utc)}
                gone, sure = [k for k in late if was[k]["status"] != now[k]["status"]], [k for k in late if bool(was[k]["confirmed_at"]) != bool(now[k]["confirmed_at"])]
                out = [t for t in before if t["phone"] == some["phone"] and t["way"] == "out"]
                clear = not [t for t in before if t["phone"] == some["phone"] and t["state"] == "open"] and out[-1]["sentence"] != "other" and some["phone"] not in stopped      # nothing unread, and our last words were no question
                last = [t for t in out if t["step"]][-1]["named"]
                assert not gone or clear and kind == "no" and gone == last and gone == [k for k in maybe if was[k]["status"] != "cancelled"] and was[gone[0]]["reason"] != "sudden loss of vision", (where, log)
                assert not sure or clear and kind == "yes" and set(sure) <= set(last) and set(sure) <= maybe and len({(was[k]["patient_id"], was[k]["starts_at"].date()) for k in sure}) == 1, (where, log)
                if sure:      # nothing else was open
                    assert not [k for k in maybe if was[k]["status"] == "scheduled" and not now[k]["confirmed_at"] and now[k]["starts_at"] == newest[k]["starts_at"]], (where, log)
                if r["result"] == "desk":
                    assert any(x["said"] == said for x in desk(env, h)["open"]), (where, log)
                else:
                    assert r["result"] != "none" or kind in ("stop", "start") or kind == "no" and all(was[k]["status"] == "cancelled" for k in maybe) or kind == "yes" and (all(was[k]["confirmed_at"] for k in last) or out[-1]["sentence"]), (where, log)
                stopped = stopped | {some["phone"]} if kind == "stop" else stopped - {some["phone"]} if kind == "start" else stopped
            after = owner_rows(env, "SELECT * FROM patient_texts ORDER BY at")
            new = [t for t in after if t["step"] and t["text_id"] not in {b["text_id"] for b in before}]
            for p in people:      # the same words twice as the same step only when something else was said about that visit in between
                mine = [t for t in after if t["step"] and t["patient_id"] == uuid.UUID(str(p))]
                for i, t in enumerate(mine):
                    twin = next((j for j in range(i) if (mine[j]["words"], mine[j]["step"], mine[j]["phone"]) == (t["words"], t["step"], t["phone"])), None)
                    assert twin is None or any(set(x["named"]) & set(t["named"]) and x["words"] != t["words"] for x in mine[twin + 1:i]), (where, log)
            assert len({(t["patient_id"], t["starts_at"].date()) for t in new}) == len(new), (where, log)
            for t in new:
                assert t["phone"] not in stopped and all(was[x]["status"] == "scheduled" for x in t["named"]) and not all(was[x]["confirmed_at"] for x in t["named"]), (where, log)
                assert not [b for b in before if b["phone"] == t["phone"] and b["state"] == "open"], (where, log)
