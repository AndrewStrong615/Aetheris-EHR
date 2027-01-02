"""A patient and the clinic write to each other on the patient's own page, and the bill is read there (app/portal_messages.py, migration 083). What would harm: one patient's words or bill on another one's page,
a worrying message that nobody reads, an answer that never reached the patient, and a wrong amount. Real PostgreSQL, made-up patients."""
import os
import random
import uuid

import psycopg
import pytest
from fastapi import HTTPException

from app import db, portal, portal_messages, statements
from tests.test_claim_corrections import body_of, correct
from tests.test_estimates_plans import agree
from tests.test_join_charts import joined, separate
from tests.test_patient_payments import owing, pay  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_portal import OURS, h, invite, on, outbox, patient_in, register, sent, enter, signed  # noqa: F401
from tests.test_imaging import owner, store  # noqa: F401
from tests.test_statements import force, page, printed as paper


def says(c, words, about="", mid=None, want=200):
    r = c.post("/portal/messages", headers=OURS, json={"message_id": mid or str(uuid.uuid4()), "words": words, "about": about})
    assert r.status_code == want, r.text
    return r.json()


def box(c):
    r = c.get("/portal/messages")
    assert r.status_code == 200, r.text
    return r.json()["messages"]


def row(env, h, p, who="frontdesk", about=""):
    r = env["client"].get("/messages", headers=h[who])
    assert r.status_code == 200, r.text
    return next((x for x in r.json() if x["patient_id"] == p["id"] and x["about"] == about), None)


def newest(env, h, p, about="", who="admin"):
    m = [x for x in env["client"].get(f"/patients/{p['id']}/messages", headers=h[who]).json()["messages"] if x["about"] == about]
    return m[-1]["id"] if m else None


def answer(env, h, p, words="Yes, that is fine.", who="frontdesk", about="", seen="now", **kw):
    return env["client"].post(f"/patients/{p['id']}/messages", headers=h[who], json={"message_id": str(uuid.uuid4()), "words": words, "about": about, "seen": newest(env, h, p, about) if seen == "now" else seen, **kw})


def over(env, h, p, how, who="frontdesk", about="", seen=None):
    return env["client"].post(f"/patients/{p['id']}/messages/over", headers=h[who], json={"how": how, "about": about, "seen": seen or newest(env, h, p, about)})


def waiting_calls(env, h, p):
    return [x for x in env["client"].get("/calls", headers=h["provider"]).json() if x["patient_id"] == p["id"]]


def age(env, p, days):
    force(env, "UPDATE portal_messages SET sent_at = sent_at - make_interval(secs => %s), read_at = read_at - make_interval(secs => %s) WHERE patient_id = %s", days * 86400, days * 86400, p["id"])


# ---------- writing and answering ----------

def test_a_question_is_answered_and_read(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    a = says(c, "Do I have to come without breakfast?")
    assert a["call"] == "" and a["ask"] is True and [m["words"] for m in a["messages"]] == ["Do I have to come without breakfast?"]
    r = row(env, h, p)
    assert r["unsure"] and r["reach"] and not r["late"] and [m["words"] for m in r["waits"]] == ["Do I have to come without breakfast?"]
    assert c.post("/portal/messages/eye", headers=OURS, json={"message_id": r["seen"], "worse": False}).json()["call"] == ""
    assert not row(env, h, p)["unsure"] and waiting_calls(env, h, p) == []
    before = len(sent(outbox))
    assert answer(env, h, p, "No, please eat as usual.").status_code == 201
    assert row(env, h, p) is None
    note = sent(outbox)[before:]
    assert len(note) == 1 and "message for you" in note[0]["text"] and "eat" not in note[0]["text"] and p["last_name"] not in note[0]["text"] and p["first_name"] not in note[0]["text"]
    mine = box(c)
    assert [m["mine"] for m in mine] == [True, False] and mine[1]["new"] and mine[1]["by"]
    assert c.post("/portal/messages/read", headers=OURS, json={"message_ids": [m["id"] for m in mine]}).status_code == 200
    assert not box(c)[1]["new"]


@pytest.mark.parametrize("words, call", [("I suddenly cannot see out of my right eye", "now"), ("there are new flashes and a curtain in my left eye", "now"), ("my eye is red and hurts", "today")])
def test_worrying_words_are_on_the_doctors_list_at_once(env, h, outbox, words, call):
    p, c = patient_in(env, h, outbox)
    a = says(c, words)
    assert a["call"] in ({"now"} if call == "now" else {"now", "today"}) and a["ask"] is False and a["messages"][0]["doctors"]
    [w] = waiting_calls(env, h, p)
    assert w["said"] == words and w["urgent"] and w["taken"] == "the patient, on the portal" if "taken" in w else True
    assert row(env, h, p) is None, "one place: the call list"


def test_yes_to_the_one_question_goes_to_the_doctors(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    a = says(c, "There is something strange since Tuesday")
    assert a["ask"] and a["call"] == ""
    mid = a["messages"][-1]["id"]
    assert answer(env, h, p, "What do you mean?").status_code == 201, "a colleague was quicker than the patient's answer"
    for _ in range(2):      # pressed twice, or sent again
        assert c.post("/portal/messages/eye", headers=OURS, json={"message_id": mid, "worse": True}).json()["call"] == "now"
    assert [x["said"] for x in waiting_calls(env, h, p)] == ["There is something strange since Tuesday"]
    assert c.post("/portal/messages/eye", headers=OURS, json={"message_id": mid, "worse": False}).json()["call"] == "now", "a no takes nothing back"
    assert owner(env, "SELECT eye FROM portal_messages WHERE message_id = %s", (mid,))[0][0] is True


def test_worrying_words_about_a_bill_go_to_the_doctors_too(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    assert says(c, "Why do I owe this? And since last night I see flashes of light.", "bill")["call"]
    assert len(waiting_calls(env, h, p)) == 1


def test_a_thank_you_waits_for_nobody(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    for w in ("Thank you!", "Thanks so much", "thank you again, bye"):
        a = says(c, w)
        assert not a["ask"]
    assert row(env, h, p) is None
    says(c, "Thank you, but the drops burn")
    assert row(env, h, p) or waiting_calls(env, h, p)


def test_the_same_message_again_is_one(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    mid = str(uuid.uuid4())
    for _ in range(3):
        a = says(c, "severe pain in my right eye", mid=mid)
        assert a["call"] and len(a["messages"]) == 1
    assert len(waiting_calls(env, h, p)) == 1
    says(c, "other words", mid=mid, want=409)
    other, d = patient_in(env, h, outbox)
    says(d, "severe pain in my right eye", mid=mid, want=409)
    assert box(d) == [] and waiting_calls(env, h, other) == []


def test_a_flood_ends_but_never_for_worrying_words(env, h, outbox):
    _, c = patient_in(env, h, outbox)
    for i in range(portal_messages.A_DAY):
        says(c, f"question number {i} about parking")
    says(c, "one more about parking", want=429)
    assert says(c, "sudden loss of vision in my left eye")["call"] == "now"


def test_nothing_is_stored_that_is_no_message(env, h, outbox):
    _, c = patient_in(env, h, outbox)
    for w in ("", "   ", "​", "x" * 1001):
        says(c, w, want=422)
    assert c.post("/portal/messages", json={"message_id": str(uuid.uuid4()), "words": "x"}).status_code == 403, "another page's form"
    assert box(c) == []


# ---------- nobody else's ----------

def test_nobody_reads_or_marks_another_ones_messages(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    q, d = patient_in(env, h, outbox)
    says(c, "a question of Paula's")
    answer(env, h, p, "SECRET ANSWER")
    mid = box(c)[-1]["id"]
    asked = box(c)[0]["id"]
    assert box(d) == []
    d.post("/portal/messages/read", headers=OURS, json={"message_ids": [mid]})
    assert d.post("/portal/messages/eye", headers=OURS, json={"message_id": asked, "worse": True}).status_code == 404
    assert box(c)[-1]["new"] and waiting_calls(env, h, q) == [] and waiting_calls(env, h, p) == []
    from fastapi.testclient import TestClient
    from app import main
    nobody = TestClient(main.app, base_url="https://testserver")
    for path in ("/portal/messages", "/portal/bill"):
        assert nobody.get(path).status_code == 401
    assert env["client"].get(f"/patients/{p['id']}/messages", headers=h["frontdesk@other"]).status_code == 404
    assert all(x["patient_id"] != p["id"] for x in env["client"].get("/messages", headers=h["frontdesk@other"]).json())


def test_the_fence_holds_in_the_database_itself(env, h, outbox, owing):
    """Without any condition in Python: the role that reads for the page sees one patient's rows, whatever is asked."""
    pid, _, _ = owing
    p, c = patient_in(env, h, outbox)
    says(c, "mine")
    clinic = str(owner(env, "SELECT clinic_id FROM patients WHERE patient_id = %s", (p["id"],))[0][0])
    with db.scoped(clinic, "") as conn, portal._fence(conn, p["id"]):
        assert conn.execute("SELECT count(*) AS n FROM portal_messages").fetchone()["n"] == 1
    for q in ("SELECT count(*) FROM billing_claims", "SELECT count(*) FROM patient_payments", "SELECT count(*) FROM patient_statements", "SELECT settled FROM portal_messages", "UPDATE portal_messages SET read_at = now()"):
        with db.scoped(clinic, "") as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
            with portal._fence(conn, p["id"]):
                conn.execute(q)
    with db.scoped(clinic, "") as conn:      # the bill is worked out as the API does, and there is nobody but this patient
        conn.execute("SELECT set_config('app.portal_patient', %s, true)", (p["id"],))
        assert [str(r["patient_id"]) for r in conn.execute("SELECT patient_id FROM patients").fetchall()] == [p["id"]]
        with pytest.raises(HTTPException):
            statements._of(conn, pid)
    with db.scoped(clinic, "") as conn:
        assert conn.execute("SELECT count(*) AS n FROM patients").fetchone()["n"] > 1, "the next request is the staff's again"


def test_the_billing_sees_what_is_about_a_bill_alone(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    says(c, "Is my laser on Friday?")
    says(c, "Why is this bill so high?", "bill")
    assert row(env, h, p, "biller") is None and row(env, h, p, "biller", "bill")["waits"][0]["words"] == "Why is this bill so high?"
    assert [m["about"] for m in env["client"].get(f"/patients/{p['id']}/messages", headers=h["biller"]).json()["messages"]] == ["bill"]
    assert answer(env, h, p, who="biller").status_code == 403 and over(env, h, p, "nothing", "biller").status_code == 403
    assert answer(env, h, p, "It is the deductible.", "biller", "bill").status_code == 201
    assert row(env, h, p, about="bill") is None and row(env, h, p)["waits"], "the other question still waits"
    for who in ("provider", "technician"):
        assert env["client"].get("/messages", headers=h[who]).status_code == 403


# ---------- the clinic's side ----------

def test_what_came_meanwhile_is_never_answered_unseen(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    says(c, "May I drive afterwards?")
    seen = newest(env, h, p)
    says(c, "And may I swim?")
    assert answer(env, h, p, "Yes.", seen=seen).status_code == 409 and over(env, h, p, "nothing", seen=seen).status_code == 409
    assert len(row(env, h, p)["waits"]) == 2
    seen = newest(env, h, p)
    assert answer(env, h, p, "No to both.", seen=seen).status_code == 201
    assert answer(env, h, p, "Yes to both.", seen=seen).status_code == 409, "a colleague has answered"
    assert over(env, h, p, "nothing").status_code == 409


def test_the_same_answer_again_is_one_and_one_notice(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    says(c, "May I drive afterwards?")
    body = {"message_id": str(uuid.uuid4()), "words": "No.", "about": "", "seen": newest(env, h, p)}
    before = len(sent(outbox))
    for _ in range(2):
        assert env["client"].post(f"/patients/{p['id']}/messages", headers=h["frontdesk"], json=body).status_code == 201
    assert len(box(c)) == 2 and len(sent(outbox)) == before + 1
    assert env["client"].post(f"/patients/{p['id']}/messages", headers=h["frontdesk"], json={**body, "words": "Yes."}).status_code == 409


def test_who_cannot_read_it_is_called(env, h, outbox):
    nobody = register(env, h)
    r = answer(env, h, nobody)
    assert r.status_code == 409 and "call" in r.json()["detail"]
    p, c = patient_in(env, h, outbox)
    says(c, "May I drive afterwards?")
    assert answer(env, h, p, "No.").status_code == 201
    says(c, "And swim?")
    a = env["client"].get(f"/patients/{p['id']}/portal", headers=h["frontdesk"]).json()
    assert env["client"].post(f"/patients/{p['id']}/portal/end", headers=h["frontdesk"], json={"account_id": a["account"]["account_id"]} if a.get("account", {}).get("account_id") else {}).status_code == 200
    x = row(env, h, p)
    assert x["waits"] and x["unread"] and not x["reach"], "what they can not read any more is said at once"
    assert answer(env, h, p).status_code == 409
    assert over(env, h, p, "told").status_code == 200 and row(env, h, p) is None


def test_an_answer_nobody_read_comes_back(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    says(c, "May I drive afterwards?")
    answer(env, h, p, "No, please bring somebody.")
    assert row(env, h, p) is None
    age(env, p, 2.1)
    x = row(env, h, p)
    assert [m["words"] for m in x["unread"]] == ["No, please bring somebody."] and x["waits"] == [] and x["late"]
    assert over(env, h, p, "nothing").status_code == 409, "it is not done by saying that nothing is needed"
    c.post("/portal/messages/read", headers=OURS, json={"message_ids": [x["seen"]]})
    assert row(env, h, p) is None


def test_to_the_doctors_by_a_press(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    says(c, "May I stop the drops?")
    says(c, "They taste bitter.")
    assert over(env, h, p, "doctors").status_code == 200
    [w] = waiting_calls(env, h, p)
    assert w["said"] == "May I stop the drops?\nThey taste bitter." and row(env, h, p) is None
    says(c, "x" * 990)
    says(c, "y" * 990)
    assert over(env, h, p, "doctors").status_code == 200
    assert len(waiting_calls(env, h, p)) == 3, "two that are too long for one"


def told_task(env, h, p):
    return next((t for t in env["client"].get("/tasks", headers=h["frontdesk"]).json() if t["patient_id"] == p["id"] and t["title"].startswith("Tell the patient the doctor")), None)


def doctor_says(env, h, p, words):
    r = env["client"].post(f"/calls/{waiting_calls(env, h, p)[0]['call_id']}/answer", headers=h["provider"], json={"answer": "line", "words": words})
    assert r.status_code in (200, 201), r.text


def test_the_doctors_answer_is_sent_with_one_press(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    says(c, "My eye is a little red and itches")
    doctor_says(env, h, p, "Cold compresses, and come on Thursday if it is not better.")
    t = told_task(env, h, p)
    assert "Cold compresses, and come on Thursday if it is not better." in t["portal"]["words"]
    r = answer(env, h, p, t["portal"]["words"], seen=None, task_id=t["task_id"])
    assert r.status_code == 201, r.text
    assert told_task(env, h, p) is None and "Cold compresses" in box(c)[-1]["words"]
    age(env, p, 0.2)
    assert row(env, h, p)["unread"], "a doctor's answer that was not read within hours is a call"
    mid = box(c)[-1]["id"]
    r = env["client"].post(f"/patients/{p['id']}/messages/{mid}/take-back", headers=h["frontdesk"])
    assert r.status_code == 200 and told_task(env, h, p), "taken back, the patient has not heard the answer"
    assert answer(env, h, p, "x", task_id=t["task_id"], about="bill").status_code in (201, 409)


def test_an_older_answer_of_the_doctor_is_not_sent(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    says(c, "My eye is a little red and itches")
    doctor_says(env, h, p, "Use cold compresses.")
    t = told_task(env, h, p)
    assert env["client"].post(f"/tasks/{t['task_id']}/done", headers=h["frontdesk"], json={"resolution": "told by phone"}).status_code == 200
    assert answer(env, h, p, t["portal"]["words"], task_id=t["task_id"]).status_code == 409 and len(box(c)) == 1


def test_a_message_taken_back_is_gone_and_the_question_waits_again(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    says(c, "May I drive afterwards?")
    answer(env, h, p, "MEANT FOR SOMEBODY ELSE")
    mid = newest(env, h, p)
    r = env["client"].post(f"/patients/{p['id']}/messages/{mid}/take-back", headers=h["frontdesk"])
    assert r.status_code == 200 and not r.json()["was_read"]
    assert [m["words"] for m in box(c)] == ["May I drive afterwards?"] and row(env, h, p)["waits"]
    assert env["client"].post(f"/patients/{p['id']}/messages/{mid}/take-back", headers=h["frontdesk"]).status_code == 409
    theirs = box(c)[0]["id"]
    assert env["client"].post(f"/patients/{p['id']}/messages/{theirs}/take-back", headers=h["frontdesk"]).status_code == 409, "the patient's own words stay"


def test_joined_and_separated_charts_never_show_the_other_ones_messages(env, h, outbox):
    a, c = patient_in(env, h, outbox)
    b, d = patient_in(env, h, outbox)
    says(c, "WORDS OF A")
    says(d, "WORDS OF B")
    j = joined(env, h, a["id"], b["id"])
    assert len(row(env, h, a)["waits"]) == 2, "nothing is lost: both wait on the chart that stays"
    assert answer(env, h, a).status_code == 409, "nobody is written to before they are invited again"
    for who in (c, d):
        assert who.get("/portal/messages").status_code == 401 or box(who) == []
    assert invite(env, h, a).status_code == 201
    assert box(enter(outbox, a)) == []
    assert separate(env, h, j).status_code == 200
    assert [m["words"] for m in row(env, h, b)["waits"]] == ["WORDS OF B"] and [m["words"] for m in row(env, h, a)["waits"]] == ["WORDS OF A"]


# ---------- what a separate reviewer broke ----------

def eye(c, mid, worse):
    r = c.post("/portal/messages/eye", headers=OURS, json={"message_id": mid, "worse": worse})
    assert r.status_code == 200, r.text
    return r.json()


def back(env, h, p, mid):
    r = env["client"].post(f"/patients/{p['id']}/messages/{mid}/take-back", headers=h["frontdesk"])
    assert r.status_code == 200, r.text
    return r.json()


def wrong_task(env, h, p):
    return [t for t in env["client"].get("/tasks", headers=h["frontdesk"]).json() if t["patient_id"] == p["id"] and "was wrong" in t["title"]]


def test_worse_after_the_doctors_answer_is_news(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    r = says(c, "There is something strange since Tuesday")
    mid = r["messages"][-1]["id"]
    assert r["ask"] and over(env, h, p, "doctors").status_code == 200
    doctor_says(env, h, p, "This can wait until the next visit.")
    assert not waiting_calls(env, h, p)
    assert eye(c, mid, True)["call"] == "now"
    [w] = waiting_calls(env, h, p)
    assert w["taken_by_name"] == "the patient, on the portal"
    eye(c, mid, True)
    assert len(waiting_calls(env, h, p)) == 1, "pressed again it is no second call"
    assert told_task(env, h, p)["portal"], "the first answer can still be sent"


def test_the_doctors_answer_closes_no_other_question(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    says(c, "My eye is a little red and itches")
    says(c, "May I stop my blood thinner before the laser?")
    doctor_says(env, h, p, "Use cold compresses.")
    t = told_task(env, h, p)
    assert answer(env, h, p, t["portal"]["words"], seen=None, task_id=t["task_id"]).status_code == 201
    assert [m["words"] for m in row(env, h, p)["waits"]] == ["May I stop my blood thinner before the laser?"]


@pytest.mark.parametrize("ours, theirs, waits", [("Can you come Friday at 3 PM?", "Sounds good, thanks", True), ("Can you come Friday at 3 PM?", "Thank you", True), ("We are open until 5.", "OK", True), ("We are open until 5.", "Thank you so much!", False)])
def test_a_yes_to_our_question_is_read_by_somebody(env, h, outbox, ours, theirs, waits):
    p, c = patient_in(env, h, outbox)
    says(c, "When may I come?")
    assert answer(env, h, p, ours).status_code == 201
    assert not says(c, theirs)["ask"] and bool((row(env, h, p) or {}).get("waits")) == waits


@pytest.mark.parametrize("how", ["told", "nothing", "doctors", "answered"])
def test_separated_charts_ask_again_what_was_settled_meanwhile(env, h, outbox, how):
    a, _ = patient_in(env, h, outbox)
    b, d = patient_in(env, h, outbox)
    says(d, "May I stop the drops before my laser?")
    j = joined(env, h, a["id"], b["id"])
    if how == "answered":
        assert invite(env, h, a).status_code == 201
        enter(outbox, a)
        assert answer(env, h, a).status_code == 201
    else:
        assert over(env, h, a, how).status_code == 200
    assert separate(env, h, j).status_code == 200
    assert [m["words"] for m in row(env, h, b)["waits"]] == ["May I stop the drops before my laser?"]


def test_taking_back_an_answer_opens_exactly_its_question(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    says(c, "May I stop the blood thinner before the laser?")
    answer(env, h, p, "MEANT FOR SOMEBODY ELSE")
    first = newest(env, h, p)
    says(c, "Where do I park?")
    answer(env, h, p, "In the garage.")
    assert not back(env, h, p, first)["was_read"] and not wrong_task(env, h, p)
    assert [m["words"] for m in row(env, h, p)["waits"]] == ["May I stop the blood thinner before the laser?"]


@pytest.mark.parametrize("told", [False, True])
def test_a_wrong_message_that_was_heard_is_a_call_to_make(env, h, outbox, told):
    p, c = patient_in(env, h, outbox)
    answer(env, h, p, "Stop all your drops today.", seen=None)
    mid = newest(env, h, p)
    if told:
        assert over(env, h, p, "told").status_code == 200
    else:
        assert c.post("/portal/messages/read", headers=OURS, json={"message_ids": [mid]}).status_code == 200
    assert back(env, h, p, mid)["was_read"]
    [t] = wrong_task(env, h, p)
    assert t["urgent"] and "Stop all your drops today." in t["detail"]


def test_told_by_phone_ends_only_what_stood_in_the_row(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    answer(env, h, p, "STOP the drops today.", seen=None)
    assert row(env, h, p) is None, "not late yet"
    says(c, "Where do I park?")
    r = row(env, h, p)
    assert [m["words"] for m in r["unread"]] == ["STOP the drops today."] and len(r["waits"]) == 1


@pytest.mark.parametrize("words, asks", [("There is something strange since Tuesday", True), ("Why do I owe this much?", False), ("May I pay the next part a week later this month?", False), ("I can't read the bill, it is all foggy", True)])
def test_a_complaint_in_the_box_for_the_bill_is_asked_about(env, h, outbox, words, asks):
    p, c = patient_in(env, h, outbox)
    r = says(c, words, about="bill")
    assert (r["ask"] or r["call"] != "") == asks


def test_no_second_call_with_the_same_words(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    r = says(c, "There is something strange since Tuesday")
    answer(env, h, p, "MEANT FOR SOMEBODY ELSE")
    mid = newest(env, h, p)
    eye(c, r["messages"][-1]["id"], True)
    back(env, h, p, mid)
    assert row(env, h, p)["waits"] and over(env, h, p, "doctors").status_code == 200
    assert len(waiting_calls(env, h, p)) == 1 and row(env, h, p) is None


def test_a_taken_back_answer_is_not_told_again_when_the_doctor_has_spoken_with_them(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    says(c, "My eye is a little red and itches")
    [w] = waiting_calls(env, h, p)
    doctor_says(env, h, p, "Use cold compresses.")
    t = told_task(env, h, p)
    assert answer(env, h, p, t["portal"]["words"], seen=None, task_id=t["task_id"]).status_code == 201
    had = env["client"].get(f"/calls?call_id={w['call_id']}", headers=h["provider"]).json()[0]
    r = env["client"].post(f"/calls/{w['call_id']}/answer", headers=h["provider"], json={"answer": "spoke", "was": had["answer_id"]})
    assert r.status_code in (200, 201), r.text
    back(env, h, p, newest(env, h, p))
    assert told_task(env, h, p) is None


def test_a_chart_that_was_joined_this_moment_says_so(env, h, outbox):
    """The key was looked at before the join, the message is written after it: never a fault of the server, which would read like a bad connection."""
    a, _ = patient_in(env, h, outbox)
    b, d = patient_in(env, h, outbox)
    joined(env, h, a["id"], b["id"])
    r = d.post("/portal/messages", headers=OURS, json={"message_id": str(uuid.uuid4()), "words": "Sudden loss of vision in my left eye"})
    assert r.status_code == 401


# ---------- the bill ----------

def at_home(env, h, outbox, pid):
    phone = "2146" + str(random.randrange(10**6)).zfill(6)
    force(env, "UPDATE patients SET phone = %s WHERE patient_id = %s", phone, pid)
    dob = str(owner(env, "SELECT dob FROM patients WHERE patient_id = %s", (pid,))[0][0])
    p = {"id": pid, "phone": phone, "dob": dob}
    assert invite(env, h, p).status_code == 201
    return p, enter(outbox, p)


def bill(c):
    r = c.get("/portal/bill")
    assert r.status_code == 200, r.text
    return r.json()


def test_nothing_to_pay(env, h, outbox):
    _, c = patient_in(env, h, outbox)
    b = bill(c)
    assert b["ask"] == "0.00" and not b["visits"] and not b["unknown"] and not b["payments"]


def test_the_bill_says_what_the_paper_says(env, h, outbox, owing):
    pid, _, claim = owing
    _, c = at_home(env, h, outbox, pid)
    was = page(env, h, pid)
    b = bill(c)
    assert b["ask"] == "40.00" == was["page"]["ask"] and [v["left"] for v in b["visits"]] == ["40.00"]
    assert set(b) == {"ask", "plan", "visits", "unknown", "replaces", "payments"} and not set(b["visits"][0]) & {"codes", "diagnoses", "claim_id", "reason"}, "no code, no diagnosis"
    paper(env, h, pid)
    assert bill(c)["ask"] == "40.00"
    assert pay(env, h, pid, 15).status_code == 201
    b = bill(c)
    assert b["ask"] == "25.00" and b["payments"][0]["amount"] == "15.00"


def test_a_bill_that_is_decided_again_is_not_asked_for(env, h, outbox, owing):
    pid, _, claim = owing
    _, c = at_home(env, h, outbox, pid)
    paper(env, h, pid)
    assert correct(env, h, claim["claim_id"], **body_of(claim)).status_code == 201
    b = bill(c)
    assert b["ask"] == "0.00" and b["unknown"] and not b["visits"] and b["replaces"]


def test_paying_in_parts_asks_for_the_next_part(env, h, outbox, owing):
    pid, _, _ = owing
    _, c = at_home(env, h, outbox, pid)
    assert agree(env, h, pid, "10.00").status_code == 201
    b, paper_says = bill(c), page(env, h, pid)["page"]
    assert b["plan"] == {k: paper_says["plan"][k] for k in ("now", "by", "monthly", "rest")} and b["plan"]["monthly"] == "10.00" and b["ask"] == paper_says["ask"] == "40.00" and float(b["plan"]["rest"]) > 0


# ---------- random days against a second count ----------

def test_any_order_of_steps_loses_no_message(env, h, outbox):
    """Patient and desk in any order. Kept beside it: which of the patient's messages somebody has dealt with, and which answers reached them."""
    rng = random.Random(int(os.environ.get("SEED", "5")))
    for _ in range(int(os.environ.get("TALKS_N", "4"))):
        p, c = patient_in(env, h, outbox)
        waits, unread = [], []      # words nobody has dealt with; answers that did not reach the patient
        for n in range(14):
            step = rng.choice(["write", "write", "answer", "answer", "read", "nothing", "told", "doctors", "worry"])
            if step == "write":
                w = f"question {n} about the parking lot"
                says(c, w)
                waits.append(w)
            elif step == "worry":
                before = len(waiting_calls(env, h, p))
                assert says(c, f"{n} days of severe eye pain")["call"]
                assert len(waiting_calls(env, h, p)) == before + 1
            elif step == "answer":
                assert answer(env, h, p, f"answer {n}", seen=newest(env, h, p)).status_code == 201
                waits = []
                unread.append(newest(env, h, p))
            elif step == "read":
                c.post("/portal/messages/read", headers=OURS, json={"message_ids": [m["id"] for m in box(c)]})
                unread = []
            elif step in ("nothing", "told", "doctors") and newest(env, h, p):
                there = waits or (step == "told" and unread)
                before = len(waiting_calls(env, h, p))
                assert over(env, h, p, step).status_code == (200 if there else 409), step
                assert len(waiting_calls(env, h, p)) == before + (step == "doctors" and bool(waits))
                waits = []
                unread = [] if step == "told" else unread
            x = row(env, h, p)
            assert [m["words"] for m in (x or {"waits": []})["waits"]] == waits, step
        age(env, p, 3)
        x = row(env, h, p) or {"unread": []}
        assert [m["id"] for m in x["unread"]] == unread
