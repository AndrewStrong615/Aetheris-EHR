"""The question after a visit, the answers that must reach a person, and notices to a group (app/feedback.py, migration 087). Nothing leaves: the test sender keeps every text in the database."""
import datetime as dt
import json
import os
import pathlib
import random
import re
import uuid

import psycopg
import pytest

from app import config, feedback, reminders, worker
from tests.test_desk import owner_rows_do
from tests.test_integrity import h, owner_rows, queue  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_reminders import booking, clinic, patient, says, texts

WEB = pathlib.Path(feedback.__file__).parents[2] / "web"


@pytest.fixture(autouse=True)
def clean(env, h):
    """Only the patients of the test at hand can be asked: everybody else's visits were long ago."""
    owner_rows_do(env, "DELETE FROM patient_texts")
    for t in ("patient_surveys", "notices", "offer_consents", "text_stops"):
        owner_rows_do(env, f"DELETE FROM {t}")
    owner_rows_do(env, "ALTER TABLE encounters DISABLE TRIGGER USER")
    owner_rows_do(env, "UPDATE encounters SET date_of_service = date_of_service - 4000 WHERE date_of_service > current_date - 4000")
    owner_rows_do(env, "ALTER TABLE encounters ENABLE TRIGGER USER")
    owner_rows_do(env, "UPDATE appointments SET starts_at = starts_at - interval '400 days' WHERE starts_at > now() - interval '100 days'")
    owner_rows_do(env, "UPDATE clinics SET surveys = true, survey_reviews = true, reminders = true, reminders_ran = NULL, feedback_ran = NULL, hours = NULL, phone = '(214) 555-0199'")
    was, reminders.FROM, reminders.UNTIL = (reminders.FROM, reminders.UNTIL), 0, 24      # the tests run at any hour
    yield
    reminders.FROM, reminders.UNTIL = was


def visit(env, pid, days=1, status="signed", provider="provider@demo.example"):
    """A visit that many days ago, signed."""
    eid = str(uuid.uuid4())
    owner_rows_do(env, "INSERT INTO encounters (encounter_id, clinic_id, patient_id, provider_id, date_of_service, status, signed_at, cancelled_at, cancelled_by, cancel_reason) SELECT %s, clinic_id, %s, user_id, current_date - %s::int, %s, CASE WHEN %s IN ('signed', 'billed') THEN now() - interval '1 hour' END, "
                  "CASE WHEN %s = 'cancelled' THEN now() END, CASE WHEN %s = 'cancelled' THEN user_id END, CASE WHEN %s = 'cancelled' THEN 'left' END FROM users WHERE email = %s",
                  eid, pid, days, *[status] * 5, provider)
    return eid


def run(env):
    return feedback.run(clinic(env))


def asked(env, h, days=1, **more):
    """A patient who was asked. Returns their number, and the key of the link."""
    pid = patient(env, h, **more)
    visit(env, pid, days)
    assert run(env) >= 1
    return pid, feedback.key_of(row(env, pid)["survey_id"])


def row(env, pid):
    return owner_rows(env, "SELECT * FROM patient_surveys WHERE patient_id = %s ORDER BY asked_at DESC", pid)[0]


def send(env, key, code=200, **body):
    r = env["client"].post("/feedback/send", json={"key": key, **body})
    assert r.status_code == code, r.text
    return r.json()


def desk(env, h):
    r = env["client"].get("/surveys", headers=h["frontdesk"])
    assert r.status_code == 200, r.text
    return r.json()


def calls(env, h, pid):
    r = env["client"].get("/calls", headers=h["provider"])
    assert r.status_code == 200, r.text
    return [c for c in r.json() if c["patient_id"] == pid]


# ---------- the rules

@pytest.mark.parametrize("words", ["Thank you!", "Great visit, the staff was very friendly.", "Dr. Long is the best", "Everything was perfect 👍", "", "Love the office and the team"])
def test_plain_praise_waits_for_nobody(words):
    assert feedback.praise(words, {"long"})


@pytest.mark.parametrize("words", ["Great, but I waited two hours", "The staff was not friendly", "Long wait", "Dr. Nobody was great", "Never again", "Thanks for nothing", "I am still waiting for my glasses", "great, my eye hurts",
                                   "Not very good", "no", "Who is the best doctor for my mother?", "The visit was great, please call me", "very very bad", "My care was late", "Gracias", "hmm"])
def test_every_other_word_is_read_by_a_person(words):
    assert not feedback.praise(words, {"long"})


def test_what_an_administrator_reads_once_more():
    look = feedback.look_again
    assert look("news", "We are closed on Monday, January 18. We are back on Tuesday.") == []
    assert look("offer", "20% off all sunglasses in May.") == [] and "offer" in look("news", "New designer frames are here")[0]
    assert all(look("news", x) for x in ("We are closed today.", "Do you still need sunglasses?", "Reply YES if you want one", "Trunk show on Friday", "Time for your yearly check"))
    for words in ("20% off Botox this week!", "$50 off all frames", "Half price sunglasses", "Summer sale"):
        with pytest.raises(feedback.HTTPException):
            feedback.no_price("news", words)
        feedback.no_price("offer", words)
    for words in ("Time for your glaucoma check.", "Your results are here", "See www.example.com", "Please leave us a Google review"):
        assert look("news", words) and look("offer", words), words


def test_both_copies_of_the_wording_are_the_same_and_say_what_the_law_wants():
    w = reminders.W["texts"]
    assert json.loads((WEB / "lib" / "text_replies.json").read_text())["texts"] == w
    for k in ("survey", "notice"):
        assert w[k].startswith("{clinic}:") and "STOP" in w[k] and "{phone}" in w[k]
        assert reminders.read(w[k]) == "other"


# ---------- who is asked

def test_everybody_is_asked_once_whoever_it_is(env, h):
    """Nobody is chosen: the text does not depend on the visit, the doctor or what stands in the chart."""
    a, b, c = patient(env, h, first="Anna"), patient(env, h, first="Bert"), patient(env, h, first="Carl")
    visit(env, a), visit(env, b, 2, provider="provider@demo.example"), visit(env, c, 13, status="billed")
    assert run(env) == 3 and run(env) == 0
    day = f"{dt.date.today() - dt.timedelta(days=1):%A, %b %-d}"
    assert len(texts(env, a)) == 1 and f"Anna, how was your visit on {day}?" in texts(env, a)[0] and texts(env, a)[0].endswith("Reply STOP for no more texts.")
    visit(env, a)      # another visit soon after
    assert run(env) == 0
    owner_rows_do(env, "UPDATE patient_surveys SET asked_at = asked_at - interval '91 days'")
    assert run(env) == 1 and len(texts(env, a)) == 2


def test_who_is_not_asked(env, h):
    never = {"open": dict(status="in-progress"), "cancelled": dict(status="cancelled"), "today": dict(days=0), "long ago": dict(days=15)}
    for v in never.values():
        visit(env, patient(env, h), **v)
    for more in (dict(phone="555-0100"), dict(language="Spanish"), dict(needs_interpreter=True)):
        visit(env, patient(env, h, **more))
    stop = patient(env, h)
    visit(env, stop)
    owner_rows_do(env, "INSERT INTO text_stops (clinic_id, phone, why) SELECT clinic_id, regexp_replace(phone, '\\D', '', 'g'), 'stop' FROM patients WHERE patient_id = %s", stop)
    assert run(env) == 0
    visit(env, patient(env, h))
    owner_rows_do(env, "UPDATE clinics SET surveys = false")
    assert run(env) == 0


def test_the_question_waits_behind_whatever_is_open(env, h):
    wrote, reminded, called = patient(env, h), patient(env, h), patient(env, h)
    for p in (wrote, reminded, called):
        visit(env, p)
    owner_rows_do(env, "INSERT INTO patient_texts (clinic_id, patient_id, way, phone, body, state, read_as, result) SELECT clinic_id, patient_id, 'in', '2145550123', 'my eye hurts', 'open', 'other', 'desk' FROM patients WHERE patient_id = %s", wrote)
    booking(env, h, 2, reminded)
    assert reminders.run(clinic(env)) == 1
    assert env["client"].post(f"/patients/{called}/calls", headers=h["frontdesk"], json={"call_id": str(uuid.uuid4()), "said": "eye is red"}).status_code == 201
    assert run(env) == 0
    says(env, h, reminded, "yes")
    owner_rows_do(env, "UPDATE patient_texts SET state = 'done' WHERE patient_id = %s", wrote)
    assert run(env) == 2 and not [t for t in texts(env, called)]


def test_the_key_stands_nowhere(env, h):
    pid, key = asked(env, h)
    assert len(key) >= 24
    for t in ("patient_surveys", "patient_texts", "audit_logs"):
        assert not owner_rows(env, f"SELECT 1 FROM {t} x WHERE position(%s IN x::text) > 0", key), t
    assert env["client"].get(f"/patients/{pid}/texts", headers=h["frontdesk"]).json()["survey"].endswith("/feedback#" + key)


def test_the_worker_asks_only_the_clinics_that_switched_it_on(env, h, monkeypatch):
    monkeypatch.setattr(config, "WORKER_DATABASE_URL", env["owner"])
    visit(env, patient(env, h))
    assert feedback.run_due() == 1 and feedback.run_due() == 0
    owner_rows_do(env, "UPDATE clinics SET feedback_ran = NULL, surveys = false")
    visit(env, patient(env, h))
    assert feedback.run_due() == 0
    assert "feedback" in pathlib.Path(worker.__file__).read_text()


# ---------- the page of the patient

def test_the_page_shows_nothing_of_the_patient(env, h):
    pid, key = asked(env, h, first="Zelda")
    r = env["client"].post("/feedback/open", json={"key": key})
    assert r.status_code == 200 and "no-store" in r.headers["cache-control"]
    assert set(r.json()) == {"clinic", "phone", "day", "answered", "review"} and "Zelda" not in r.text
    send(env, key, rating=5, words="The staff was great, my secret is 42")
    again = env["client"].post("/feedback/open", json={"key": key})
    assert again.json()["answered"] is True and "secret" not in again.text


def test_a_wrong_or_old_key_opens_nothing(env, h):
    pid, key = asked(env, h)
    for k in ("x" * 24, key[:-1] + ("A" if key[-1] != "A" else "B")):
        assert env["client"].post("/feedback/open", json={"key": k}).status_code == 404
        send(env, k, 404, rating=1)
    owner_rows_do(env, "UPDATE patient_surveys SET open_until = now() - interval '1 minute'")
    assert env["client"].post("/feedback/open", json={"key": key}).status_code == 404
    r = env["client"].post("/feedback/send", json={"key": key + "#", "rating": 9, "words": "private words"})
    assert r.status_code == 422 and "private words" not in r.text and key not in r.text


def test_the_way_to_a_review_is_the_same_for_everybody(env, h):
    """Asking only those who were happy is what the FTC rule calls unfair."""
    answers = [dict(rating=5), dict(rating=1), dict(rating=3, words="I waited for two hours"), dict(worse=False)]
    got = []
    for a in answers:
        _, key = asked(env, h)
        got.append(send(env, key, **a))
    assert all(g["review"] is True and g["answered"] for g in got)
    owner_rows_do(env, "UPDATE clinics SET survey_reviews = false")
    _, key = asked(env, h)
    assert send(env, key, rating=5)["review"] is False


# ---------- an answer that has to reach a person

def test_worse_goes_to_the_doctors_at_once(env, h):
    pid, key = asked(env, h)
    assert send(env, key, rating=5, worse=True)["urgent"] is True
    c, = calls(env, h, pid)
    assert c["urgent"] and "got worse" in c["said"] and c["taken_by_name"] == "the patient, in the answer after a visit" and feedback.WORSE in c["words"]


@pytest.mark.parametrize("words", ["Since yesterday I see flashes and a curtain", "sudden loss of vision in the left eye", "severe pain"])
def test_known_bad_words_go_to_the_doctors_whatever_else_was_pressed(env, h, words):
    pid, key = asked(env, h)
    assert send(env, key, rating=5, worse=False, words=words)["urgent"] is True
    assert [words in c["said"] for c in calls(env, h, pid)] == [True]


def test_an_unhappy_answer_waits_for_the_front_desk(env, h):
    for a in (dict(rating=1), dict(rating=2), dict(rating=5, words="Nice. I need a new glasses prescription"), dict(words="rude")):
        pid, key = asked(env, h)
        assert send(env, key, **a)["urgent"] is False
        x, = [x for x in desk(env, h) if x["patient_id"] == pid]
        assert (x["rating"], x["words"]) == (a.get("rating"), a.get("words")) and not calls(env, h, pid)
    for a in (dict(rating=5), dict(rating=3), dict(rating=4, words="Thank you so much!", worse=False)):
        pid, key = asked(env, h)
        send(env, key, **a)
        assert not [x for x in desk(env, h) if x["patient_id"] == pid]


def test_poor_and_worse_reach_both(env, h):
    pid, key = asked(env, h)
    send(env, key, rating=1, worse=True, words="nobody listened")
    x, = [x for x in desk(env, h) if x["patient_id"] == pid]
    assert x["doctors"] and len(calls(env, h, pid)) == 1


def test_sent_twice_is_one_answer_and_more_words_are_never_lost(env, h):
    c, (pid, key) = env["client"], asked(env, h)
    for _ in range(3):
        send(env, key, rating=2, words="Long wait")
    x, = desk(env, h)
    assert x["answers"] == 1
    assert c.post(f"/surveys/{x['survey_id']}/over", headers=h["frontdesk"], json={"answers": 1}).status_code == 200 and not desk(env, h)
    send(env, key, rating=2, words="Long wait")      # the page once more: nobody is called again
    assert not desk(env, h)
    send(env, key, rating=4, words="And my glasses are wrong")
    x, = desk(env, h)
    assert x["words"] == "Long wait\n\nAnd my glasses are wrong" and x["rating"] == 4
    assert send(env, key, worse=True)["urgent"] is True and len(calls(env, h, pid)) == 1
    assert send(env, key, worse=False)["urgent"] is False and row(env, pid)["worse"] is True      # somebody has to hear it: a later "no" takes nothing back


def test_a_press_for_words_nobody_has_read_is_refused(env, h):
    c, (pid, key) = env["client"], asked(env, h)
    send(env, key, rating=1)
    x, = desk(env, h)
    send(env, key, words="and the doctor was rude")
    assert c.post(f"/surveys/{x['survey_id']}/over", headers=h["frontdesk"], json={"answers": x["answers"]}).status_code == 409
    x, = desk(env, h)
    for _ in range(2):
        assert c.post(f"/surveys/{x['survey_id']}/doctors", headers=h["frontdesk"], json={"answers": x["answers"]}).status_code == 200
    assert len(calls(env, h, pid)) == 1 and desk(env, h)[0]["doctors"]
    assert c.post(f"/surveys/{x['survey_id']}/over", headers=h["frontdesk"], json={"answers": x["answers"]}).status_code == 200
    assert c.post(f"/surveys/{x['survey_id']}/over", headers=h["frontdesk"], json={"answers": x["answers"]}).status_code == 409


def test_nothing_or_only_invisible_signs_is_no_answer(env, h):
    _, key = asked(env, h)
    send(env, key, 422)
    send(env, key, 422, words=" ​ \n")
    for i in range(20):
        send(env, key, words=f"word {i}")
    send(env, key, 429, words="one more")


def test_a_link_still_works_when_the_question_is_switched_off(env, h):
    pid, key = asked(env, h)
    owner_rows_do(env, "UPDATE clinics SET surveys = false")
    send(env, key, rating=1)
    assert desk(env, h)


# ---------- what a patient texts back

@pytest.mark.parametrize("kind", ["survey", "notice"])
def test_a_no_to_our_question_never_cancels_a_visit(env, h, kind):
    pid = patient(env, h)
    a = booking(env, h, 2, pid)
    assert reminders.run(clinic(env)) == 1
    visit(env, pid)
    if kind == "survey":      # held while the reminder is open; asked all the same when it was confirmed by phone and is open again
        owner_rows_do(env, "UPDATE appointments SET confirmed_at = now() WHERE appointment_id = %s", a["appointment_id"])
        assert run(env) == 1
    else:
        notice(env, h, "We are closed on Friday.")
        assert run(env) >= 1
    for confirmed in (True, False):
        owner_rows_do(env, "UPDATE appointments SET confirmed_at = %s WHERE appointment_id = %s", dt.datetime.now(dt.timezone.utc) if confirmed else None, a["appointment_id"])
        for word in ("no", "yes"):
            r = says(env, h, pid, word)
            status = owner_rows(env, "SELECT status, confirmed_at FROM appointments WHERE appointment_id = %s", a["appointment_id"])[0]
            assert r["result"] == "desk" and status["status"] == "scheduled" and bool(status["confirmed_at"]) is confirmed
            owner_rows_do(env, "DELETE FROM patient_texts WHERE way = 'in' OR sentence = 'other'")


def test_an_answer_by_text_is_read_by_a_person(env, h):
    pid, _ = asked(env, h)
    assert says(env, h, pid, "It was terrible")["result"] == "desk" and says(env, h, pid, "5")["result"] == "desk"
    assert owner_rows(env, "SELECT count(*) AS n FROM patient_texts WHERE patient_id = %s AND state = 'open'", pid)[0]["n"] == 2
    other, _ = asked(env, h)
    assert says(env, h, other, "Thanks!")["result"] == "none" and says(env, h, other, "STOP")["result"] == "none"
    assert owner_rows(env, "SELECT 1 FROM text_stops WHERE why = 'stop'")


def test_thanks_behind_a_notice_does_not_hide_an_open_reminder(env, h):
    pid = patient(env, h)
    booking(env, h, 2, pid)
    assert reminders.run(clinic(env)) == 1
    visit(env, pid, 20)
    notice(env, h, "We are closed on Friday.")
    assert run(env) == 1
    assert says(env, h, pid, "ok")["result"] == "desk"


# ---------- notices

def reach(env, h, kind="news", who="seen", provider=None):
    r = env["client"].get(f"/notices/reach?kind={kind}&who={who}" + (f"&provider_id={provider}" if provider else ""), headers=h["admin"])
    assert r.status_code == 200, r.text
    return r.json()


def notice(env, h, words, code=201, kind="news", who="seen", provider=None, **more):
    body = {"notice_id": str(uuid.uuid4()), "kind": kind, "who": who, "provider_id": provider, "words": words, "unpaid": True, "planned": reach(env, h, kind, who, provider)["get"], "sure": True, **more}
    r = env["client"].post("/notices", headers=h["admin"], json=body)
    assert r.status_code == code, r.text
    return r.json()


def test_news_go_once_to_every_number(env, h):
    a, b, wife = patient(env, h), patient(env, h), None
    for p in (a, b):
        visit(env, p, 30)
    phone = owner_rows(env, "SELECT phone FROM patients WHERE patient_id = %s", a)[0]["phone"]
    wife = patient(env, h, phone=phone, first="Gerda")
    visit(env, wife, 40)
    spanish = patient(env, h, language="Spanish")
    visit(env, spanish, 3)
    r = reach(env, h)
    assert r["get"] == 2 and {x["why"]: x["n"] for x in r["cannot"]} == {feedback.SHARED: 1, "speaks another language, the texts are in English": 1}
    owner_rows_do(env, "UPDATE clinics SET surveys = false")
    n = notice(env, h, "We are closed on Monday, January 18")
    assert run(env) == 2 and run(env) == 0
    assert texts(env, a) + texts(env, wife) == ["Aetheris Eye Clinic: We are closed on Monday, January 18. Questions: call (214) 555-0199. Reply STOP for no more texts."] or len(texts(env, a) + texts(env, wife)) == 1
    got = env["client"].get("/notices", headers=h["admin"]).json()["rows"]
    assert [(x["notice_id"], x["state"], x["sent"]) for x in got] == [(n["notice_id"], "done", 2)]


def test_an_offer_goes_only_to_who_signed_for_it(env, h):
    c, a, b = env["client"], patient(env, h), patient(env, h)
    for p in (a, b):
        visit(env, p, 30)
    assert reach(env, h, "offer")["get"] == 0
    assert c.put(f"/patients/{a}/offers", headers=h["frontdesk"], json={"on": True}).json()["offers"]
    assert reach(env, h, "offer") == {"get": 1, "cannot": [{"why": "has not signed for offers by text", "n": 1}]}
    owner_rows_do(env, "UPDATE clinics SET surveys = false")
    notice(env, h, "20% off all sunglasses in May", kind="offer")
    c.put(f"/patients/{a}/offers", headers=h["frontdesk"], json={"on": False})      # taken back before the pass
    assert run(env) == 0 and not texts(env, a)
    c.put(f"/patients/{a}/offers", headers=h["frontdesk"], json={"on": True})
    owner_rows_do(env, "UPDATE patients SET phone = '214-555-9999' WHERE patient_id = %s", a)      # another number: they signed for the old one
    assert reach(env, h, "offer")["get"] == 0 and c.get(f"/patients/{a}/texts", headers=h["frontdesk"]).json()["offers"] is None


def test_the_groups(env, h):
    c = env["client"]
    lately, away, booked, old, nobody = (patient(env, h) for _ in range(5))
    visit(env, lately, 10), visit(env, away, 500), visit(env, booked, 500), visit(env, old, 1200)
    booking(env, h, 20, booked)
    assert (reach(env, h)["get"], reach(env, h, who="away")["get"]) == (3, 1)
    doctor = owner_rows(env, "SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0]["user_id"]
    desk_ = owner_rows(env, "SELECT user_id FROM users WHERE email = 'frontdesk@demo.example'")[0]["user_id"]
    assert reach(env, h, who="doctor", provider=doctor)["get"] == 3
    for q in ("who=doctor", f"who=doctor&provider_id={desk_}", f"who=seen&provider_id={doctor}", "who=glaucoma"):
        assert c.get(f"/notices/reach?kind=news&{q}", headers=h["admin"]).status_code == 422, q


def test_a_notice_is_refused_until_everything_is_right(env, h):
    p = patient(env, h)
    visit(env, p, 30)
    words = "We are closed on Monday."
    notice(env, h, words, 409, unpaid=False)
    notice(env, h, words, 409, planned=2)
    assert notice(env, h, "Time for your glaucoma check", 409, sure=False)["detail"]["look"]
    last = owner_rows(env, "SELECT first_name || ' ' || last_name AS n FROM patients WHERE patient_id = %s", p)[0]["n"]
    assert "name of a patient" in str(notice(env, h, f"We miss {last}, he was great", 409, sure=False))
    assert not owner_rows(env, "SELECT 1 FROM notices")
    one = notice(env, h, words, sure=False)
    assert notice(env, h, words, notice_id=one["notice_id"])["notice_id"] == one["notice_id"] and len(owner_rows(env, "SELECT 1 FROM notices")) == 1      # the same press twice
    assert "last notice went out today" in str(notice(env, h, "We are open again.", 409, sure=False))


def test_a_notice_can_be_stopped_and_stays_stopped(env, h, monkeypatch):
    c = env["client"]
    owner_rows_do(env, "UPDATE clinics SET surveys = false")
    for _ in range(5):
        visit(env, patient(env, h), 30)
    n = notice(env, h, "We are closed on Monday.")
    monkeypatch.setattr(feedback, "AT_ONCE", 2)
    assert run(env) == 2
    assert c.post(f"/notices/{n['notice_id']}/stop", headers=h["admin"]).status_code == 200 and run(env) == 0
    assert c.post(f"/notices/{n['notice_id']}/stop", headers=h["admin"]).status_code == 409
    with psycopg.connect(env["owner"]) as o, pytest.raises(psycopg.errors.CheckViolation, match="does not begin again"):
        o.execute("UPDATE notices SET state = 'going', ended_at = NULL, ended_by = NULL")


def test_who_stops_between_two_passes_gets_nothing(env, h, monkeypatch):
    owner_rows_do(env, "UPDATE clinics SET surveys = false")
    people = [patient(env, h) for _ in range(4)]
    for p in people:
        visit(env, p, 30)
    notice(env, h, "We are closed on Monday.")
    monkeypatch.setattr(feedback, "AT_ONCE", 2)
    assert run(env) == 2
    late, = [p for p in people if not texts(env, p)][:1]
    owner_rows_do(env, "INSERT INTO text_stops (clinic_id, phone, why) SELECT clinic_id, regexp_replace(phone, '\\D', '', 'g'), 'stop' FROM patients WHERE patient_id = %s", late)
    assert run(env) == 1 and run(env) == 0 and not texts(env, late)
    assert owner_rows(env, "SELECT state FROM notices")[0]["state"] == "done"


# ---------- who may, and production

def test_only_an_administrator_switches_and_sends(env, h):
    c = env["client"]
    for who in ("frontdesk", "provider", "technician", "biller"):
        assert c.put("/clinic/surveys", headers=h[who], json={"on": True, "reviews": True}).status_code == 403
        assert c.get("/notices", headers=h[who]).status_code == 403 and c.get("/reports/feedback", headers=h[who]).status_code == 403
    for who in ("provider", "technician", "biller"):
        assert c.get("/surveys", headers=h[who]).status_code == 403
    r = c.put("/clinic/surveys", headers=h["admin"], json={"on": True, "reviews": False}).json()
    assert r["on"] and not r["reviews"] and "(link)" in r["example"]
    owner_rows_do(env, "UPDATE clinics SET phone = NULL")
    assert c.put("/clinic/surveys", headers=h["admin"], json={"on": True, "reviews": False}).status_code == 409
    assert c.put("/clinic/surveys", headers=h["admin"], json={"on": False, "reviews": False}).status_code == 200


def test_production_sends_nothing(env, h, monkeypatch):
    visit(env, patient(env, h))
    monkeypatch.setattr(config, "mode", lambda: "production")
    assert run(env) == 0
    assert env["client"].put("/clinic/surveys", headers=h["admin"], json={"on": True, "reviews": False}).status_code == 409
    r = env["client"].post("/notices", headers=h["admin"], json={"notice_id": str(uuid.uuid4()), "kind": "news", "who": "seen", "words": "We are closed on Monday.", "unpaid": True, "planned": 1})
    assert r.status_code == 409


def test_the_report_counts_what_was_answered(env, h):
    for a in (dict(rating=5), dict(rating=5, words="Thank you"), dict(rating=2, words="Long wait")):
        _, key = asked(env, h)
        send(env, key, **a)
    asked(env, h)
    r = env["client"].get("/reports/feedback", headers=h["admin"]).json()
    assert (r["asked"], r["answered"], r["rated"], r["average"], r["waits"]) == (4, 3, 3, 4.0, 1)
    assert r["spread"] == [{"rating": 5, "n": 2}, {"rating": 4, "n": 0}, {"rating": 3, "n": 0}, {"rating": 2, "n": 1}, {"rating": 1, "n": 0}] and len(r["rows"]) == 3


# ---------- the chart, and any order of steps

def test_answers_are_in_the_copy_of_the_record(env, h):
    pid, key = asked(env, h)
    send(env, key, rating=2, words="Long wait for <b>nothing</b>")
    owner_rows_do(env, "INSERT INTO notes (clinic_id, encounter_id, version, kind, content) SELECT clinic_id, encounter_id, 1, 'signed', '{\"findings\": {}, \"billing\": {}}' FROM encounters WHERE patient_id = %s", pid)
    r = env["client"].post(f"/patients/{pid}/record-copies", headers=h["frontdesk"], json={"form": "paper"})
    assert r.status_code in (200, 201) and "Your answers after visits" in r.text and "&lt;b&gt;nothing" in r.text


SAID = [dict(rating=r) for r in range(1, 6)] + [dict(worse=True), dict(worse=False), dict(words="Thank you"), dict(words="Waited two hours"), dict(words="sudden loss of vision"), dict(rating=5, worse=False, words="Great staff"),
                                                dict(rating=1, worse=True, words="still in severe pain")]


def test_in_any_order_of_steps_every_word_that_matters_reaches_a_person(env, h):
    """A second account of what has to be read, kept beside the app: after every step the front desk's list and the doctors' calls hold exactly that."""
    rng, c = random.Random(int(os.environ.get("SEED", "27"))), env["client"]
    for _ in range(int(os.environ.get("FEEDBACK_N", "12"))):
        pid, key = asked(env, h)
        rating = worse = None
        words, waits, called = [], False, 0
        for _ in range(rng.randint(2, 9)):
            if rng.random() < .3 and waits:
                x, = [x for x in desk(env, h) if x["patient_id"] == pid]
                assert c.post(f"/surveys/{x['survey_id']}/over", headers=h["frontdesk"], json={"answers": x["answers"]}).status_code == 200
                waits = False
                continue
            a = rng.choice(SAID)
            got = send(env, key, **a)
            new = a.get("words") and a["words"] not in words
            read = new and not feedback.praise(a["words"])
            bad = new and re.search("vision|severe", a["words"]) or a.get("worse") and not worse or read and (worse or a.get("worse") or called)
            called += bool(bad)
            if a.get("rating", 9) <= 2 and a["rating"] != rating or read:
                waits = True
            was = worse
            rating, worse, words = a.get("rating", rating), worse or a.get("worse", worse), words + ([a["words"]] if new else [])
            assert got["urgent"] == bool(a.get("worse") or re.search("vision|severe", a.get("words", "")) or bad and was)
            r = row(env, pid)
            assert (r["rating"], r["worse"], r["words"]) == (rating, worse, "\n\n".join(words) or None)
            assert bool([x for x in desk(env, h) if x["patient_id"] == pid]) is waits and len(calls(env, h, pid)) == called


# ---------- what the separate reviewer found (2027-01-02)

def test_more_words_behind_worse_reach_the_doctors(env, h):
    pid, key = asked(env, h)
    send(env, key, worse=True)
    assert send(env, key, worse=True, words="Now the other one, too")["urgent"]
    assert len(calls(env, h, pid)) == 2 and any("the other one" in c["said"] for c in calls(env, h, pid))
    x, = [x for x in desk(env, h) if x["patient_id"] == pid]
    assert x["doctors"]
    # once a doctor has answered, the front desk may ask again
    env["client"].post(f"/calls/{row(env, pid)['call_id']}/answer", headers=h["provider"], json={"answer": "line", "words": "Use the drops."})
    x, = [x for x in desk(env, h) if x["patient_id"] == pid]
    assert not x["doctors"]
    assert env["client"].post(f"/surveys/{x['survey_id']}/doctors", headers=h["frontdesk"], json={"answers": x["answers"]}).status_code == 200
    assert len(owner_rows(env, "SELECT 1 FROM patient_calls WHERE patient_id = %s", pid)) == 3


@pytest.mark.parametrize("first", ["survey", "news", "asks"])
@pytest.mark.parametrize("said", ["No", "Yes"])
def test_a_reminder_behind_our_other_text_does_not_make_the_no_sure(env, h, first, said):
    pid, _ = asked(env, h)
    if first != "survey":
        owner_rows_do(env, "DELETE FROM patient_texts"), notice(env, h, "Do you still need your sunglasses? Reply YES or NO." if first == "asks" else "We have a new phone number from Monday.", sure=True)
        run(env)
    owner_rows_do(env, "UPDATE patient_texts SET at = at - interval '20 hours'")
    b = booking(env, h, 1, pid)["appointment_id"]
    assert reminders.run(clinic(env)) == 1
    got = says(env, h, pid, said)["result"]
    assert got == ("confirmed" if said == "Yes" and first != "asks" else "desk")
    assert owner_rows(env, "SELECT status FROM appointments WHERE appointment_id = %s", b)[0]["status"] == "scheduled"


@pytest.mark.parametrize("words", ["I want to die", "I don't want to live like this", "I feel like ending it all", "You injected the wrong eye", "I got the wrong eye injected", "the eye is gone black", "my baby's eye is white in photos",
                                   "it is getting darker", "green stuff in the eye", "I put the drops in the wrong eye", "the pharmacy gave me something else", "I got another patient's drops"])
def test_grave_words_go_to_the_doctors(env, h, words):
    pid, key = asked(env, h)
    assert send(env, key, rating=5, worse=False, words=words)["urgent"] and len(calls(env, h, pid)) == 1


@pytest.mark.parametrize("words", ["I can see so much better now!", "I was seen right away."])
def test_good_news_are_no_emergency(env, h, words):
    pid, key = asked(env, h)
    assert not send(env, key, rating=5, words=words)["urgent"] and not calls(env, h, pid)


def test_a_call_goes_with_its_visit_when_charts_are_separated(env, h):
    anna = patient(env, h)
    bert, key = asked(env, h)
    chart = lambda pid: owner_rows(env, "SELECT phone FROM patients WHERE patient_id = %s", pid)[0]["phone"]      # noqa: E731
    phone = chart(bert)
    from tests.test_join_charts import joined, separate
    j = joined(env, h, anna, bert)
    send(env, key, words="severe pain")
    assert [reminders.number(x["call_back"]) for x in calls(env, h, anna)] == [reminders.number(phone)]
    r = separate(env, h, j)
    assert r.status_code == 200, r.text
    assert not calls(env, h, anna) and len(calls(env, h, bert)) == 1 and row(env, bert)["words"] == "severe pain"


def test_a_link_to_a_stranger_closes_and_another_number_is_said(env, h):
    pid, key = asked(env, h)
    owner_rows_do(env, "UPDATE patients SET phone = '214-555-8123' WHERE patient_id = %s", pid)
    send(env, key, worse=True, words="this is not me")
    x, = [x for x in desk(env, h) if x["patient_id"] == pid]
    call, = calls(env, h, pid)
    assert x["other_phone"] and any("another number than on the chart" in w for w in call["words"])
    other, key = asked(env, h)
    says(env, h, other, "wrong number")
    send(env, key, 404, worse=True)


def test_stop_and_another_number_end_the_signed_yes(env, h):
    pid, _ = asked(env, h)
    on = lambda: env["client"].put(f"/patients/{pid}/offers", headers=h["frontdesk"], json={"on": True}).json()["offers"]      # noqa: E731
    there = lambda: env["client"].get(f"/patients/{pid}/texts", headers=h["frontdesk"]).json()["offers"]      # noqa: E731
    assert on() and there()
    says(env, h, pid, "STOP"), says(env, h, pid, "START")
    assert there() is None and on()
    was = owner_rows(env, "SELECT phone FROM patients WHERE patient_id = %s", pid)[0]["phone"]
    for phone in ("214-555-8124", was):
        r = env["client"].patch(f"/patients/{pid}", headers=h["frontdesk"], json={"phone": phone})
        assert r.status_code == 200, r.text
    assert there() is None


def test_an_answer_with_lines_sent_again_is_one(env, h):
    pid, key = asked(env, h)
    for _ in range(3):
        send(env, key, words="I have severe pain.\n\n \r\n\nPlease call me.")
    assert len(calls(env, h, pid)) == 1 and row(env, pid)["words"] == "I have severe pain.\nPlease call me."


def test_a_bill_beside_a_pain_reaches_the_front_desk(env, h):
    pid, key = asked(env, h)
    send(env, key, rating=3, words="My eye hurts a bit. Also you billed me twice.")
    assert len(calls(env, h, pid)) == 1 and [x for x in desk(env, h) if x["patient_id"] == pid]


def test_an_urgent_answer_is_never_too_much(env, h):
    pid, key = asked(env, h)
    for n in range(20):
        send(env, key, words=f"and one more thing, number {n}")
    send(env, key, 429, words="and another one")
    assert send(env, key, worse=True, words="sudden loss of vision")["urgent"]
    call, = calls(env, h, pid)
    assert "sudden loss of vision" in call["said"]


def test_closed_today_is_not_sent_tomorrow(env, h, monkeypatch):
    for _ in range(3):
        visit(env, patient(env, h))
    monkeypatch.setattr(feedback, "AT_ONCE", 1)
    owner_rows_do(env, "UPDATE clinics SET surveys = false")
    notice(env, h, "We are closed today because of the snow.", sure=True)
    assert run(env) == 1
    owner_rows_do(env, "UPDATE notices SET made_at = made_at - interval '1 day'")
    assert run(env) == 0 and owner_rows(env, "SELECT state FROM notices")[0]["state"] == "stopped"


def test_a_corrected_number_gets_no_second_notice(env, h, monkeypatch):
    people = [patient(env, h) for _ in range(2)]
    for pid in people:
        visit(env, pid)
    monkeypatch.setattr(feedback, "AT_ONCE", 1)
    owner_rows_do(env, "UPDATE clinics SET surveys = false")
    notice(env, h, "We have a new doctor from Monday.", sure=True)
    assert run(env) == 1
    first = owner_rows(env, "SELECT patient_id FROM patient_texts WHERE sentence = 'notice'")[0]["patient_id"]
    owner_rows_do(env, "UPDATE patients SET phone = '214-555-8125' WHERE patient_id = %s", first)
    assert run(env) == 1 and run(env) == 0
    assert len({t["patient_id"] for t in owner_rows(env, "SELECT patient_id FROM patient_texts WHERE sentence = 'notice'")}) == 2


def test_who_waited_for_us_is_still_asked(env, h):
    """A complaint that took us three weeks must not take the unhappy out of the survey."""
    pid = patient(env, h)
    visit(env, pid, 20)
    assert run(env) == 0      # too long ago, and nothing held it
    by = owner_rows(env, "SELECT user_id FROM users WHERE email = 'frontdesk@demo.example'")[0]["user_id"]
    owner_rows_do(env, "INSERT INTO patient_texts (clinic_id, patient_id, way, phone, body, state, read_as, result, at, over_at, over_by, over_how) SELECT clinic_id, patient_id, 'in', right(regexp_replace(phone, '\\D', '', 'g'), 10), 'terrible visit', "
                  "'done', 'other', 'desk', now() - interval '19 days', now(), %s, 'dealt' FROM patients WHERE patient_id = %s", by, pid)
    assert run(env) == 1


def test_a_question_that_did_not_arrive_was_not_asked(env, h):
    pid, _ = asked(env, h, 5)
    owner_rows_do(env, "UPDATE patient_texts SET state = 'failed', why = 'no such number' WHERE patient_id = %s", pid)
    assert env["client"].get("/reports/feedback", headers=h["admin"]).json()["asked"] == 0 and run(env) == 0      # not twice about one visit
    visit(env, pid, 1)
    assert run(env) == 1
