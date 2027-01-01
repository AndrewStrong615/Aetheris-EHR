"""Asking an insurer for an approval electronically (app/ask_insurer.py, migration 068), against the pretend insurer only. Invented patients; nothing leaves the building."""
import datetime as dt
import os
import random
import threading

import psycopg
import pytest

from app import ask_insurer as ai, clearinghouse, papers, worker, x12
from tests.review_util import sign_confirming
from tests.test_approvals import D, T, given, noted, page as chart, person, typed, waiting
from tests.test_integrity import h, new_visit, owner_rows, queue  # noqa: F401
from tests.test_join_charts import joined, separate, two
from tests.test_phase1 import env, pytestmark  # noqa: F401

BEFORE = "Macula OS subretinal fluid. Assessment: wet AMD OS. "


class House(clearinghouse.StubClearinghouse):
    """The pretend insurer on a bad line. fail: what happens next, one entry per call: 'down' (certainly not there), 'lost' (it has it, the answer got lost), 'broken' (gone before it arrived, and nobody knows)."""
    def __init__(self, path, *fail, change=None):
        super().__init__(path)
        self.fail, self.came, self.change = list(fail), [], change

    def ask(self, trace, edi278, facts):
        how = self.fail.pop(0) if self.fail else None
        if how == "down":
            raise clearinghouse.NotSent("connection refused")
        if how == "broken":
            raise TimeoutError("no answer")
        self.came.append((trace, edi278, facts))
        out = super().ask(trace, edi278, facts)
        if how == "lost":
            raise TimeoutError("no answer")
        return self.change(out) if self.change else out

    def answer(self, trace):
        if self.fail and self.fail[0] in ("down", "deaf"):
            self.fail.pop(0)
            raise clearinghouse.NotSent("connection refused")
        out = super().answer(trace)
        return self.change(out) if self.change and out else out


def shown(c, h, eid, body):
    r = c.post(f"/encounters/{eid}/medication-list", headers=h["provider"], json={"medications": body["medications"], "orders": body["orders"], "follow_up": body["follow_up"],
                                                                                  **{k: body["findings"].get(k) for k in ("assessment_text", "plan_text")}})
    assert r.status_code == 200, r.text
    return r.json()["papers"]


def visit(env, h, plan="Do a prior auth for Eylea, left eye. Return in 4 weeks.", member="M1", payer="DEMO1", pid=None, before=BEFORE, off=False, order=None, **said):
    """A signed visit as the signing window sends it. -> (visit, patient, the lines about papers)"""
    c = env["client"]
    pid = pid or person(env, h, insurance_payer_id=payer, insurance_member_id=member)
    eid, _, _, body = new_visit(c, h, f"{before}Plan: {plan}", pid=pid)
    body["orders"] += [{"kind": "procedure", "title": order, "eye": "OS"}] if order else []
    seen = shown(c, h, eid, body)
    r = sign_confirming(c, h["provider"], eid, {**body, "papers": {"shown": [p["key"] for p in seen], "on": [] if off else [{"key": p["key"], **said} for p in seen]}})
    assert r.status_code == 200, r.text
    return eid, pid, seen


def rows(env, pid):
    return owner_rows(env, "SELECT * FROM approval_requests WHERE patient_id = %s ORDER BY created_at", pid)


def due(env, pid):
    """An hour later."""
    owner_rows(env, "UPDATE approval_requests SET next_at = now() - interval '1 second', lease_until = CASE WHEN status = 'sending' THEN now() - interval '1 second' END WHERE patient_id = %s AND status IN ('ready', 'sending', 'waiting') RETURNING 1", pid)


def work(env, pid, house):
    due(env, pid)
    return [ai.process(r["clinic_id"], r["request_id"], house) for r in rows(env, pid) if r["status"] in ai.LIVE]


def tasks(env, h, pid, role="frontdesk"):
    return [t for t in env["client"].get("/tasks", headers=h[role]).json() if t["patient_id"] == pid and (t["paper_id"] or "nsurer" in t["title"])]


def every(env, pid, like="%nsurer%"):
    return owner_rows(env, "SELECT * FROM tasks WHERE patient_id = %s AND title LIKE %s ORDER BY created_at", pid, like)


def approvals(env, h, pid):
    return chart(env, h, pid)


# ---------- the message itself ----------

def asked(**more):
    return {"trace": "ab" * 16, "payer": "DEMO1", "member": "M1", "holder": None, "patient": {"last_name": "O'Made~Up*", "first_name": "Ann", "dob": D(-20000), "sex": "F"}, "clinic": {"name": "Eye Clinic", "npi": "1234567893"},
            "physician": {"name": "Pat Doe", "npi": "1234567893"}, "diagnoses": ["H35.3221"], "codes": [("J0178", 2), ("67028", 1)], "eye": "OS", "urgent": False, "renews": None, "day": T, **more}


def test_the_request_is_one_whole_message():
    for holder in (None, {"relation": "spouse", "last_name": "Made", "first_name": "Bo", "dob": D(-21000)}):
        segs = x12.segments(x12.build_278(asked(holder=holder, renews="PA-1"), 7))
        st = [s[0] for s in segs].index("ST")
        se = next(s for s in segs if s[0] == "SE")
        assert int(se[1]) == [s[0] for s in segs].index("SE") - st + 1 and segs[0][15] == "T"                # counted right, and marked as a test
        levels = [s for s in segs if s[0] == "HL"]
        assert [int(s[1]) for s in levels] == list(range(1, len(levels) + 1)) and all(not s[2] or int(s[2]) < int(s[1]) for s in levels)
        assert [s[1] for s in segs if s[0] == "SV1"] == ["HC:J0178:LT", "HC:67028:LT"] and ["REF", "BB", "PA-1"] in segs and ["HI", "ABK:H353221"] in segs


@pytest.mark.parametrize("text", ["", "hello", "ISA", x12.build_278(asked(), 1)[:60], x12.build_278(asked(), 1).replace("*278*", "*271*")])
def test_what_cannot_be_read_is_no_answer(text):
    with pytest.raises(ValueError):
        x12.parse_278(text)


# ---------- from the signature to the approval, without a press ----------

def test_from_the_signature_to_the_number_on_the_claim(env, h, tmp_path):
    c, house = env["client"], House(tmp_path)
    eid, pid, seen = visit(env, h)
    assert [(p["label"], p["says"]) for p in seen] == [("Facts for the insurer: Eylea, left eye", "goes to the insurer by itself")]
    assert rows(env, pid)[0]["status"] == "ready" and not tasks(env, h, pid)                                     # nobody has to do anything
    assert work(env, pid, house) == ["approved"]
    [(trace, edi, facts)] = house.came
    [r] = rows(env, pid)
    assert trace == r["request_id"].hex and "SV1*HC:J0178:LT" in edi and "wet AMD".lower() not in edi.lower() and "left eye" in facts.lower() and "M1" in facts
    [a] = approvals(env, h, pid)["approvals"]
    assert (a["for"], a["treatments_allowed"], a["over"], a["payer_id"]) == ("Eylea, left eye", 12, False, "DEMO1") and a["auth_number"].startswith("PA-TEST-")
    assert all(t["status"] == "done" for t in every(env, pid)) and len(every(env, pid)) == 2 and not tasks(env, h, pid)
    [p] = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["papers"]
    assert p["how"] == "sent electronically" and p["given_on"]
    sheet = c.get(f"/papers/{p['paper_id']}", headers=h["frontdesk"]).json()
    assert sheet["content"]["drug"] == "Eylea" and sheet["given_by_name"] is None and sheet["can_send"] is False
    # the next injection carries the number by itself
    eid, _, _, body = new_visit(c, h, "Macula OS subretinal fluid. Intravitreal injection OS done today without complication. Assessment: wet AMD OS. Plan: return 4 weeks.", pid=pid)
    body["treatments"] = [{"code": "67028", "eye": "OS", "drug": "aflibercept 2 mg (Eylea)"}]
    claim = sign_confirming(c, h["provider"], eid, body).json()["claim"]
    assert claim["prior_auth_number"] == a["auth_number"] and not noted(claim)


def test_the_worker_finds_it_by_itself(env, h, tmp_path):
    _, pid, _ = visit(env, h)
    assert (str(rows(env, pid)[0]["request_id"]), "approved") in worker.run_once(House(tmp_path))


def test_a_worker_that_may_not_read_charts_leaves_it_to_the_front_desk(env, h, tmp_path, monkeypatch):
    """The billing role sees no notes. Without the API's role this worker sends nothing, says nothing, and the sheet comes back to the front desk's list."""
    _, pid, _ = visit(env, h)
    with monkeypatch.context() as m:
        m.setattr(worker.config, "DATABASE_URL", "")
        assert not worker.reads_charts() and worker.renew_approvals() == 0
        assert str(rows(env, pid)[0]["request_id"]) not in dict(worker.run_once(House(tmp_path)))
    assert rows(env, pid)[0]["status"] == "ready" and not tasks(env, h, pid)
    owner_rows(env, "UPDATE approval_requests SET created_at = now() - interval '16 minutes' WHERE patient_id = %s RETURNING 1", pid)
    assert [t["title"] for t in tasks(env, h, pid)] == ["Facts for the insurer: Eylea, left eye"]


def test_production_never_reads_charts_with_the_password_everybody_knows(monkeypatch):
    monkeypatch.setenv("APP_MODE", "production")
    monkeypatch.setattr(worker.config, "DATABASE_URL", "postgresql://ehr_app:ehr_app_dev@db/ehr")
    assert not worker.reads_charts()
    monkeypatch.setattr(worker.config, "DATABASE_URL", "postgresql://ehr_app:s3cret@db/ehr")
    assert worker.reads_charts()


def test_the_sheet_says_only_what_the_page_says(env, h, tmp_path):
    """Every word of the text that goes along stands on the printed sheet's data; what is missing on the chart is for the staff and is not sent."""
    house = House(tmp_path)
    _, pid, _ = visit(env, h)
    work(env, pid, house)
    facts, sheet = house.came[0][2], rows(env, pid)[0]["sheet"]
    assert sheet["missing"] and not any(m in facts for m in sheet["missing"])
    for e in sheet["eyes"]:
        assert all(d["code"] in facts for d in e["diagnoses"]) and all(s["text"] in facts for s in e["said"]) and all(t["text"] in facts for t in e["treatments"] + e["tried"])


@pytest.mark.parametrize("plan, why", [("Do a prior auth for Xiidra, left eye.", "drops"), ("Do a prior auth for Avastin, left eye.", "no code that is sure")])
def test_what_cannot_be_asked_electronically_is_printed_as_before(env, h, plan, why):
    _, pid, seen = visit(env, h, plan)
    assert seen[0]["says"] is None and not rows(env, pid) and len(tasks(env, h, pid)) == 1


def test_no_insurer_or_an_insurer_that_takes_none(env, h, monkeypatch):
    monkeypatch.setattr(clearinghouse.StubClearinghouse, "can_ask", lambda self, payer: False)
    _, pid, seen = visit(env, h)
    assert seen[0]["says"] is None and not rows(env, pid) and len(tasks(env, h, pid)) == 1
    assert env["client"].post(f"/patients/{pid}/approvals/ask", headers=h["frontdesk"], json={"drug": "Eylea", "eye": "OS"}).status_code == 409


def test_production_has_no_pretend_insurer(monkeypatch):
    monkeypatch.setenv("APP_MODE", "production")
    assert clearinghouse.can_ask("DEMO1") is False


def test_an_eye_nobody_said_waits_for_the_physician(env, h, tmp_path):
    c = env["client"]
    _, pid, seen = visit(env, h, "Do a prior auth for Eylea. Return in 4 weeks.")
    assert seen[0]["need"] == "eye" and not rows(env, pid)
    [t] = tasks(env, h, pid)
    assert c.post(f"/papers/{t['paper_id']}/send", headers=h["frontdesk"]).status_code == 409
    assert c.post(f"/papers/{t['paper_id']}/told", headers=h["frontdesk"], json={"eye": "OS"}).status_code == 200
    assert work(env, pid, House(tmp_path)) == ["approved"]


# ---------- a drug that was ordered ----------

def test_an_ordered_drug_without_an_approval_is_one_line_in_the_window(env, h, tmp_path):
    c = env["client"]
    _, pid, seen = visit(env, h, "Return in 2 weeks.", order="Start Eylea left eye next visit.")
    assert [(p["why"], p["label"]) for p in seen] == [("order", "Facts for the insurer: Eylea, left eye")] and "no approval is on file" in seen[0]["says"]
    assert work(env, pid, House(tmp_path)) == ["approved"]
    assert visit(env, h, "Return in 2 weeks.", order="Start Eylea left eye next visit.", pid=pid)[2] == []                    # approved: not again
    _, pid, seen = visit(env, h, "Return in 2 weeks.", order="Start Eylea left eye next visit.", off=True)
    assert seen and not rows(env, pid) and not every(env, pid)                                                     # taken off: nothing
    eid, pid, _, body = new_visit(c, h, f"{BEFORE}Plan: Return in 2 weeks.")
    body["orders"] = [{"kind": "procedure", "title": "Eylea injection, left eye", "eye": "OS"}]
    assert sign_confirming(c, h["provider"], eid, body).status_code == 200 and not rows(env, pid)                   # a client that shows no papers starts none


@pytest.mark.parametrize("title, drug", [
    ("Start Eylea left eye next visit", "Eylea"), ("Eylea injection OS in 4 weeks", "Eylea"), ("Switch to Vabysmo", "Vabysmo"), ("Eylea once approved", "Eylea"), ("Schedule intravitreal Eylea HD, left eye", "Eylea HD"),
    ("Discuss Eylea", None), ("No Eylea", None), ("Stop Eylea", None), ("Eylea or Avastin", None), ("Hold Eylea", None), ("Ask cardiology before Eylea", None), ("Eylea sample", None), ("Eylea if fluid persists", None),
    ("OCT macula after Eylea", None), ("Eylea declined", None), ("Consider Eylea", None), ("OCT macula", None), ("", None), ("Eylea at Dr. Kim's", None), ("Avoid Eylea", None), ("Last Eylea in 4 weeks", None)])
def test_which_orders_are_plain(title, drug):
    assert ai.ordered(title) == drug


# ---------- every other answer ----------

def test_a_refusal_goes_to_the_physicians_with_the_insurers_words(env, h, tmp_path):
    _, pid, _ = visit(env, h, "Do a prior auth for Vabysmo, left eye. Return in 4 weeks.")
    assert work(env, pid, House(tmp_path)) == ["denied"]
    assert not tasks(env, h, pid)
    [t] = tasks(env, h, pid, "provider")
    assert t["title"] == "The insurer refused Vabysmo, left eye" and "Step therapy" in t["detail"]
    [r] = approvals(env, h, pid)["requests"]
    assert r["status"] == "denied" and "Step therapy" in r["text"] and r["can_ask"] and not approvals(env, h, pid)["approvals"]
    # what was tried was typed in meanwhile; asked again, the insurer has the same rules and another record
    given(env, h, pid, 60, drug="bevacizumab (Avastin)")
    assert env["client"].post(f"/patients/{pid}/approvals/ask", headers=h["frontdesk"], json={"drug": "Vabysmo", "eye": "OS"}).status_code == 200
    assert not tasks(env, h, pid, "provider") and work(env, pid, House(tmp_path)) == ["approved"] and not approvals(env, h, pid)["requests"]


def test_no_approval_needed(env, h, tmp_path):
    _, pid, _ = visit(env, h, payer="MEDICARE", member="1EG4TE5MK73")
    assert work(env, pid, House(tmp_path)) == ["not needed"]
    assert not tasks(env, h, pid) and "no approval is needed" in approvals(env, h, pid)["requests"][0]["text"]
    assert visit(env, h, "Return in 2 weeks.", order="Start Eylea left eye next visit.", pid=pid)[2] == []


def test_the_insurer_takes_its_time(env, h, tmp_path):
    _, pid, _ = visit(env, h, member="W1")
    house = House(tmp_path)
    assert work(env, pid, house) == ["waiting"] and not tasks(env, h, pid)
    [t] = every(env, pid, papers.ANSWER + "%")
    assert t["status"] == "open" and t["due_on"] == D(ai.LATE)
    assert "has not answered yet" in approvals(env, h, pid)["requests"][0]["text"] and not approvals(env, h, pid)["awaited"]      # one place says it
    assert work(env, pid, house) == ["approved"] and len(house.came) == 1


def test_no_answer_for_a_week_is_the_front_desks(env, h, tmp_path):
    _, pid, _ = visit(env, h, member="S1")
    house = House(tmp_path)
    assert work(env, pid, house) == ["waiting"]
    owner_rows(env, "UPDATE tasks SET due_on = current_date WHERE patient_id = %s AND title LIKE %s RETURNING 1", pid, papers.ANSWER + "%")
    [t] = tasks(env, h, pid)
    assert approvals(env, h, pid)["requests"][0]["late"]
    # they hear by phone that it was refused, and close it: nobody asks for the answer any more
    assert env["client"].post(f"/tasks/{t['task_id']}/done", headers=h["frontdesk"], json={"resolution": "Refused by phone"}).status_code == 200
    assert work(env, pid, house) == ["stopped"] and not approvals(env, h, pid)["requests"]


def test_the_approval_was_typed_in_first(env, h, tmp_path):
    _, pid, _ = visit(env, h, member="S1")
    work(env, pid, House(tmp_path))
    typed(env, h, pid)
    assert [r["status"] for r in rows(env, pid)] == ["stopped"] and not [t for t in every(env, pid) if t["status"] == "open"]


def test_the_insurer_wants_more_or_does_not_know_the_patient(env, h, tmp_path):
    for member, status, words in (("D1", "asks", "OCT of the macula"), ("X1", "refused", "Member number not found")):
        _, pid, _ = visit(env, h, member=member)
        assert work(env, pid, House(tmp_path)) == [status]
        [t] = tasks(env, h, pid)
        assert words in t["detail"] and t["due_on"] == str(T) and words in approvals(env, h, pid)["requests"][0]["text"]
        assert env["client"].post(f"/patients/{pid}/approvals/ask", headers=h["frontdesk"], json={"drug": "Eylea", "eye": "OS"}).status_code == 200
        assert not tasks(env, h, pid)                                                                               # asked again: the old question is over


@pytest.mark.parametrize("old, new, why", [
    ("*M1~", "*M2~", "another member"), ("SV1*HC:J0178:LT", "SV1*HC:J0178:RT", "exactly what was asked"), ("SV1*HC:J0178:LT", "SV1*HC:J9035:LT", "exactly what was asked"), ("HCR*A1", "HCR*A6", "changed or left out"),
    ("HCR*A1*PA-TEST-", "HCR*A1*?", "names no approval number"), (f"{T:%Y%m%d}-{D(364):%Y%m%d}", f"{D(-400):%Y%m%d}-{D(-36):%Y%m%d}", "days cannot be right"), ("DTP*472*RD8", "DTP*999*RD8", "from when until when"),
    ("HSD*VS*12", "HSD*VS*0", "number of treatments"), ("HSD*VS*12", "HSD*VS*12~HSD*VS*3", "more than one"), ("TRN*2*", "TRN*2*9", "another request"), ("ISA*", "XXX*", "not an X12 message"), ("HCR*A1", "HCR*ZZ", "changed or left out")])
def test_an_answer_that_is_not_surely_the_answer_is_read_by_a_person(env, h, tmp_path, old, new, why):
    def change(edi):
        assert old in edi, edi
        return edi.replace(old, new)
    _, pid, _ = visit(env, h)
    assert work(env, pid, House(tmp_path, change=change)) == ["asks"]
    [t] = tasks(env, h, pid)
    assert why in t["detail"] and not approvals(env, h, pid)["approvals"]
    typed(env, h, pid)                                                                                                 # the person asked, and types it in
    assert not tasks(env, h, pid) and not approvals(env, h, pid)["requests"]


# ---------- a bad line ----------

def test_sent_once_however_bad_the_line(env, h, tmp_path):
    for fail, steps in ((["down", "down"], ["ready", "ready", "approved"]), (["lost"], ["sending", "approved"]), (["broken"], ["sending", "ready", "approved"]), (["lost", "deaf", "deaf"], ["sending", "sending", "sending", "approved"])):
        _, pid, _ = visit(env, h)
        house, said = House(tmp_path, *fail), []
        for _ in steps:
            said += work(env, pid, house)
        assert said == steps and len(house.came) == 1 and len(approvals(env, h, pid)["approvals"]) == 1


def test_not_reached_at_all_is_printed(env, h, tmp_path):
    _, pid, _ = visit(env, h)
    house = House(tmp_path, *["down"] * 9)
    for _ in range(worker.MAX_ATTEMPTS):
        last = work(env, pid, house)
    assert last == ["failed"] and not house.came
    [t] = tasks(env, h, pid)
    assert t["paper_id"] and "not reached" in t["detail"] and "could not be sent" in approvals(env, h, pid)["requests"][0]["text"]
    sheet = env["client"].get(f"/papers/{t['paper_id']}", headers=h["frontdesk"]).json()
    assert env["client"].post(f"/papers/{t['paper_id']}/given", headers=h["frontdesk"], json={"how": "faxed", "version": sheet["content"]["version"]}).status_code == 200


@pytest.mark.parametrize("spoil, why", [
    ("UPDATE patients SET insurance_member_id = 'OTHER' WHERE patient_id = %s RETURNING 1", "insurance on the chart was changed"),
    ("UPDATE patients SET insurance_payer_id = 'NEW' WHERE patient_id = %s RETURNING 1", "insurance on the chart was changed")])
def test_what_changed_since_the_signature_stops_it(env, h, tmp_path, spoil, why):
    _, pid, _ = visit(env, h)
    owner_rows(env, spoil, pid)
    house = House(tmp_path)
    assert work(env, pid, house) == ["failed"] and not house.came and why in tasks(env, h, pid)[0]["detail"]


def test_no_member_number_or_no_diagnosis_of_that_eye(env, h, tmp_path):
    house = House(tmp_path)
    _, pid, _ = visit(env, h, member="")
    assert work(env, pid, house) == ["failed"] and "no member number" in tasks(env, h, pid)[0]["detail"]
    _, pid, _ = visit(env, h, "Do a prior auth for Eylea, right eye. Return in 4 weeks.")
    assert work(env, pid, house) == ["failed"] and "no signed diagnosis names the right eye" in tasks(env, h, pid)[0]["detail"] and not house.came


def test_printed_or_corrected_before_the_worker_came(env, h, tmp_path):
    c, house = env["client"], House(tmp_path)
    eid, pid, _ = visit(env, h)
    paper = rows(env, pid)[0]["paper_id"]
    sheet = c.get(f"/papers/{paper}", headers=h["frontdesk"]).json()
    assert c.post(f"/papers/{paper}/given", headers=h["frontdesk"], json={"how": "faxed", "version": sheet["content"]["version"]}).status_code == 200
    assert rows(env, pid)[0]["status"] == "stopped" and not work(env, pid, house)
    eid, pid, _ = visit(env, h)
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Eylea is meant for the right eye."}).status_code == 201
    assert work(env, pid, house) == ["stopped"] and not house.came
    [t] = tasks(env, h, pid)
    assert t["title"].startswith(papers.ASK)


def test_two_presses_and_two_workers_at_one_moment(env, h, tmp_path):
    c, house = env["client"], House(tmp_path)
    _, pid, _ = visit(env, h, "Return in 4 weeks.")
    answers = []
    press = lambda: answers.append(c.post(f"/patients/{pid}/approvals/ask", headers=h["frontdesk"], json={"drug": "Eylea", "eye": "OS"}).status_code)      # noqa: E731
    many = [threading.Thread(target=press) for _ in range(4)]
    [t.start() for t in many], [t.join() for t in many]
    assert sorted(answers) == [200, 409, 409, 409] and len(rows(env, pid)) == 1 and len(every(env, pid)) == 1
    [r], done = rows(env, pid), []
    many = [threading.Thread(target=lambda: done.append(ai.process(r["clinic_id"], r["request_id"], house))) for _ in range(4)]
    [t.start() for t in many], [t.join() for t in many]
    assert sorted(map(str, done)) == ["None", "None", "None", "approved"] and len(house.came) == 1


def test_an_ended_request_never_changes(env, h, tmp_path):
    _, pid, _ = visit(env, h)
    work(env, pid, House(tmp_path))
    with pytest.raises(psycopg.errors.CheckViolation):
        owner_rows(env, "UPDATE approval_requests SET status = 'denied', auth_id = NULL WHERE patient_id = %s RETURNING 1", pid)


# ---------- before one runs out ----------

def running_out(env, h, member="M1", plan="Return in 4 weeks.", drug="aflibercept 2 mg (Eylea)", until=20, **more):
    """An approval that ends soon, and the drug given at the last visit."""
    c, pid = env["client"], person(env, h, insurance_member_id=member)
    typed(env, h, pid, valid_from=str(D(-300)), valid_until=str(D(until)), **more)
    eid, _, _, body = new_visit(c, h, f"Macula OS subretinal fluid. Intravitreal injection OS done today without complication. Assessment: wet AMD OS. Plan: {plan}", pid=pid)
    body["treatments"] = [{"code": "67028", "eye": "OS", "drug": drug}]
    r = sign_confirming(c, h["provider"], eid, body)
    assert r.status_code == 200, r.text
    return pid


def clinic(env, pid):
    return owner_rows(env, "SELECT clinic_id FROM patients WHERE patient_id = %s", pid)[0]["clinic_id"]


def listed(env, h, pid):
    return [a for a in env["client"].get("/approvals", headers=h["frontdesk"]).json() if a["patient_id"] == pid]


def test_the_next_one_is_asked_for_before_it_ends(env, h, tmp_path):
    pid = running_out(env, h)
    [a] = listed(env, h, pid)
    assert a["can_ask"] and a["kind"] == "ends"
    ai.renew(clinic(env, pid))
    [r] = rows(env, pid)
    assert r["renews"] == owner_rows(env, "SELECT auth_id FROM prior_auths WHERE patient_id = %s", pid)[0]["auth_id"] and r["created_by"] is None
    assert not listed(env, h, pid) and not tasks(env, h, pid)                                                        # nobody is asked to do what is being done
    ai.renew(clinic(env, pid))
    assert len(rows(env, pid)) == 1
    house = House(tmp_path)
    assert work(env, pid, house) == ["approved"] and "REF*BB*PA-100" in house.came[0][1] and not listed(env, h, pid)
    ai.renew(clinic(env, pid))
    assert len(rows(env, pid)) == 1


@pytest.mark.parametrize("what", ["Last Eylea today. Switch to Vabysmo next time. Return in 4 weeks.", "Hold further injections. Return in 4 weeks.", "other drug", "seen since", "asked", "off", "hand"])
def test_what_is_not_plain_stays_with_the_front_desk(env, h, what):
    c = env["client"]
    pid = running_out(env, h, plan=what if "." in what else "Return in 4 weeks.", drug="faricimab (Vabysmo)" if what == "other drug" else "aflibercept 2 mg (Eylea)")
    if what == "seen since":                                                                                          # the injection was a month ago, and today there was none
        pid = person(env, h)
        typed(env, h, pid, valid_from=str(D(-300)), valid_until=str(D(20)))
        given(env, h, pid, 30)
        visit(env, h, "Return in 3 months.", pid=pid, before="Macula OS dry. Assessment: wet AMD OS. ")
    if what == "asked":
        assert c.post(f"/approvals/{listed(env, h, pid)[0]['auth_id']}/asked", headers=h["frontdesk"], json={}).status_code == 200
    who = clinic(env, pid)
    if what == "off":
        owner_rows(env, "UPDATE clinics SET auto_submit_clean_claims = false WHERE clinic_id = %s RETURNING 1", who)
    try:
        if what != "hand":
            ai.renew(who)
            assert not rows(env, pid)
    finally:
        owner_rows(env, "UPDATE clinics SET auto_submit_clean_claims = true WHERE clinic_id = %s RETURNING 1", who)
    if what == "hand":
        assert c.post(f"/patients/{pid}/approvals/ask", headers=h["frontdesk"], json={"drug": "Eylea", "eye": "OS"}).status_code == 200 and not listed(env, h, pid)


def test_a_refused_renewal_is_not_repeated_by_itself(env, h, tmp_path):
    pid = running_out(env, h, member="X1")
    ai.renew(clinic(env, pid))
    assert work(env, pid, House(tmp_path)) == ["refused"]
    ai.renew(clinic(env, pid))
    assert len(rows(env, pid)) == 1 and not listed(env, h, pid) and len(tasks(env, h, pid)) == 1                       # one thing to do stands once


# ---------- the claim, and before the needle ----------

def test_the_claim_of_a_drug_the_insurer_refused_waits(env, h, tmp_path):
    c = env["client"]
    _, pid, _ = visit(env, h, "Do a prior auth for Vabysmo, left eye. Return in 4 weeks.")
    work(env, pid, House(tmp_path))
    eid, _, _, body = new_visit(c, h, "Macula OS subretinal fluid. Intravitreal injection OS done today without complication. Assessment: wet AMD OS. Plan: return 4 weeks.", pid=pid)
    [line] = c.get(f"/encounters/{eid}", headers=h["technician"]).json()["context"]["approvals"]
    assert line["for"] == "Vabysmo, left eye" and "refused" in line["asked"]
    body["treatments"] = [{"code": "67028", "eye": "OS", "drug": "faricimab (Vabysmo)"}]
    claim = sign_confirming(c, h["provider"], eid, body).json()["claim"]
    assert "refused" in noted(claim)[0] and claim["clearinghouse_status"] == "review"
    typed(env, h, pid, drug="Vabysmo")                                                                                # the insurer changed its mind
    assert waiting(env, eid)["prior_auth_number"] == "PA-100" and not noted(waiting(env, eid))


# ---------- what the safety review found (2027-01-01) ----------

class Mid(House):
    """Something happens here while the request is on its way."""
    def __init__(self, path, mid, **more):
        super().__init__(path, **more)
        self.mid = mid

    def ask(self, *a):
        out = super().ask(*a)
        self.mid()
        return out


def last_visit(env, pid):
    return owner_rows(env, "SELECT encounter_id FROM encounters WHERE patient_id = %s ORDER BY created_at DESC LIMIT 1", pid)[0]["encounter_id"]


def injected_again(env, h, pid, *drugs, plan="Return in 4 weeks."):
    """Another visit with an injection into the left eye. -> (visit, claim)"""
    c = env["client"]
    eid, _, _, body = new_visit(c, h, f"Macula OS subretinal fluid. Intravitreal injection OS done today without complication. Assessment: wet AMD OS. Plan: {plan}", pid=pid)
    body["treatments"] = [{"code": "67028", "eye": "OS", "drug": d} for d in drugs or ["aflibercept 2 mg (Eylea)"]]
    r = sign_confirming(c, h["provider"], eid, body)
    assert r.status_code == 200, r.text
    return eid, r.json()["claim"]


@pytest.mark.parametrize("plan", ["Vabysmo left eye in 4 weeks.", "Try Vabysmo next visit. Return in 4 weeks.", "Treatment complete. Observe. Return in 3 months.", "Observe without injection. Return in 4 weeks.", "Avastin from here on. Return in 4 weeks.",
                                  "Patient is moving to Florida.", "Eylea failed. Return in 4 weeks.", "Return as needed.", "Return in 6 months.", "Eylea HD left eye in 4 weeks.", "Continue Eylea right eye. Return in 4 weeks.", "Eylea if fluid. Return in 4 weeks."])
def test_a_plan_with_one_unknown_word_is_not_renewed_by_itself(env, h, plan):
    pid = running_out(env, h, plan=plan)
    ai.renew(clinic(env, pid))
    assert not rows(env, pid) and [a["can_ask"] for a in listed(env, h, pid)] == [True]                              # the front desk has its row, with the button


@pytest.mark.parametrize("plan", ["Continue Eylea left eye every 4 weeks. Return in 4 weeks.", "Repeat injection OS in 4 to 6 weeks.", "Eylea again next visit. RTC 8 weeks with OCT macula."])
def test_a_plan_that_goes_on_is_renewed(env, h, plan):
    pid = running_out(env, h, plan=plan)
    ai.renew(clinic(env, pid))
    assert len(rows(env, pid)) == 1


@pytest.mark.parametrize("what", ["We will stop Eylea.", "No more injections, the patient wishes to stop.", "Please hold the prior auth, I want to talk to the patient first.", "order: Switch to Vabysmo left eye next visit.", "order: Stop Eylea.",
                                  "order: Patient information sheet", "Vabysmo approved", "booked for Vabysmo", "open visit", "assessment"])
def test_whatever_else_speaks_about_it_stays_with_a_person(env, h, what):
    c = env["client"]
    if what.startswith("order: ") or what == "assessment":
        pid = person(env, h)
        typed(env, h, pid, valid_from=str(D(-300)), valid_until=str(D(20)))
        eid, _, _, body = new_visit(c, h, f"Macula OS subretinal fluid. Intravitreal injection OS done today without complication. Assessment: wet AMD OS{', inactive' if what == 'assessment' else ''}. Plan: Return in 4 weeks.", pid=pid)
        body["treatments"] = [{"code": "67028", "eye": "OS", "drug": "aflibercept 2 mg (Eylea)"}]
        body["orders"] += [{"kind": "procedure", "title": what[7:], "eye": "OS"}] if what != "assessment" else []
        seen = shown(c, h, eid, body)
        assert sign_confirming(c, h["provider"], eid, {**body, "papers": {"shown": [p["key"] for p in seen], "on": []}}).status_code == 200
    else:
        pid = running_out(env, h)
        if what == "Vabysmo approved":
            typed(env, h, pid, drug="Vabysmo", auth_number="PA-V")
        elif what == "booked for Vabysmo":
            owner_rows(env, "INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason) SELECT clinic_id, patient_id, provider_id, now() + interval '20 days', 'Vabysmo left eye' FROM encounters WHERE encounter_id = %s RETURNING 1", last_visit(env, pid))
        elif what == "open visit":
            new_visit(c, h, "Here today.", pid=pid)
        else:
            assert c.post(f"/encounters/{last_visit(env, pid)}/amend", headers=h["provider"], json={"text": what}).status_code == 201
    ai.renew(clinic(env, pid))
    assert not rows(env, pid)


def test_a_line_the_physician_took_off_is_not_sent_the_next_night(env, h):
    """The approval is used up, the physician ordered the next injection and took "goes to the insurer" off."""
    c, pid = env["client"], person(env, h)
    typed(env, h, pid, valid_from=str(D(-300)), valid_until=str(D(200)), treatments_allowed=1)
    given(env, h, pid, 40)
    eid, _, _, body = new_visit(c, h, "Macula OS subretinal fluid. Intravitreal injection OS done today without complication. Assessment: wet AMD OS. Plan: Return in 4 weeks.", pid=pid)
    body["treatments"] = [{"code": "67028", "eye": "OS", "drug": "aflibercept 2 mg (Eylea)"}]
    body["orders"] += [{"kind": "procedure", "title": "Eylea left eye next visit", "eye": "OS"}]
    seen = shown(c, h, eid, body)
    r = sign_confirming(c, h["provider"], eid, {**body, "papers": {"shown": [p["key"] for p in seen], "on": []}})
    assert r.status_code == 200 and [p["why"] for p in seen] == ["order"], (r.text, seen)
    ai.renew(clinic(env, pid))
    assert not rows(env, pid)


def test_used_up_by_todays_injection_the_window_and_the_signature_agree(env, h):
    """The window does not know of it yet and the signature does: a 409 here would come back at every press."""
    c, pid = env["client"], person(env, h)
    typed(env, h, pid, valid_from=str(D(-300)), valid_until=str(D(200)), treatments_allowed=1)
    eid, _, _, body = new_visit(c, h, "Macula OS subretinal fluid. Intravitreal injection OS done today without complication. Assessment: wet AMD OS. Plan: Return in 4 weeks.", pid=pid)
    body["treatments"] = [{"code": "67028", "eye": "OS", "drug": "aflibercept 2 mg (Eylea)"}]
    body["orders"] += [{"kind": "procedure", "title": "Eylea left eye next visit", "eye": "OS"}]
    assert sign_confirming(c, h["provider"], eid, {**body, "papers": {"shown": [p["key"] for p in shown(c, h, eid, body)], "on": []}}).status_code == 200
    ai.renew(clinic(env, pid))
    assert len(rows(env, pid)) == 1                                                                                   # nobody took a line off, so the next one is asked for now


@pytest.mark.parametrize("how", ["not needed", "mistake"])
def test_closed_or_taken_off_before_the_worker_came(env, h, tmp_path, how):
    c, pid = env["client"], running_out(env, h)
    ai.renew(clinic(env, pid))
    a = approvals(env, h, pid)["approvals"][0]
    r = c.post(f"/approvals/{a['auth_id']}/not-needed", headers=h["frontdesk"]) if how == "not needed" else c.post(f"/approvals/{a['auth_id']}/remove", headers=h["frontdesk"], json={"reason": "another patient's letter"})
    house = House(tmp_path)
    assert r.status_code == 200 and not work(env, pid, house) and not house.came
    assert [x["status"] for x in rows(env, pid)] == ["stopped"] and [t["status"] for t in every(env, pid, "Facts%")] == ["cancelled"]


def test_what_the_physician_asked_for_goes_although_the_desk_closed_the_old_one(env, h, tmp_path):
    c, pid = env["client"], person(env, h)
    typed(env, h, pid, valid_from=str(D(-300)), valid_until=str(D(20)))
    visit(env, h, pid=pid)
    a = approvals(env, h, pid)["approvals"][0]
    assert c.post(f"/approvals/{a['auth_id']}/not-needed", headers=h["frontdesk"]).status_code == 200
    assert work(env, pid, House(tmp_path)) == ["approved"]


def test_the_second_insurers_approval_is_not_asked_for_at_the_first(env, h, tmp_path):
    c, pid = env["client"], person(env, h, insurance_payer_id="FIRSTCO")
    assert c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"second_payer_id": "SECONDCO", "second_member_id": "Z9"}).status_code == 200
    typed(env, h, pid, valid_from=str(D(-300)), valid_until=str(D(20)), plan=2)
    injected_again(env, h, pid)
    ai.renew(clinic(env, pid))
    assert not rows(env, pid) and [a["can_ask"] for a in listed(env, h, pid)] == [False]
    # and what the second one approves does not end what the first one was asked
    visit(env, h, pid=pid)
    owner_rows(env, "UPDATE patients SET insurance_member_id = 'S1' WHERE patient_id = %s RETURNING 1", pid)
    owner_rows(env, "UPDATE approval_requests SET member_id = 'S1' WHERE patient_id = %s RETURNING 1", pid)
    assert work(env, pid, House(tmp_path)) == ["waiting"]
    typed(env, h, pid, plan=2, auth_number="PA-2")
    assert rows(env, pid)[0]["status"] == "waiting" and len(listed(env, h, pid)) == 0 and len(approvals(env, h, pid)["requests"]) == 1


@pytest.mark.parametrize("plan, member, payer, old, new, why", [
    ("Eylea", "1EG4TE5MK73", "MEDICARE", "HC:67028:LT", "HC:67028:RT", "exactly what was asked for"), ("Eylea", "1EG4TE5MK73", "MEDICARE", "*1EG4TE5MK73", "*1EG4TE5MK99", "another member number"),
    ("Eylea", "1EG4TE5MK73", "MEDICARE", "for this service.", "if our pharmacy supplies it.", "something else beside it"), ("Vabysmo", "M1", "DEMO1", "*M1~", "*M2~", "another member number"),
    ("Vabysmo", "M1", "DEMO1", "HC:J2777:LT", "HC:J2777:RT", "exactly what was asked for"), ("Eylea", "M1", "DEMO1", "HSD*VS*12", "HSD*FL*3", "changed or left out"),
    ("Eylea", "M1", "DEMO1", "HSD*VS*12", "HSD*VS*12~MSG*Only when supplied by our specialty pharmacy.", "may be a condition")])
def test_every_answer_is_checked_whatever_it_says(env, h, tmp_path, plan, member, payer, old, new, why):
    _, pid, _ = visit(env, h, f"Do a prior auth for {plan}, left eye. Return in 4 weeks.", member=member, payer=payer)

    def change(e):
        assert old in e, e
        return e.replace(old, new)
    assert work(env, pid, House(tmp_path, change=change)) == ["asks"]
    [t] = tasks(env, h, pid)
    assert why in t["detail"] and not approvals(env, h, pid)["approvals"] and not tasks(env, h, pid, "provider")


def test_a_harmless_sentence_beside_an_approval(env, h, tmp_path):
    _, pid, _ = visit(env, h)
    assert work(env, pid, House(tmp_path, change=lambda e: e.replace("HSD*VS*12", "HSD*VS*12~MSG*Approved as requested. This authorization is not a guarantee of payment."))) == ["approved"]


def test_a_decision_about_one_line_only(env, h, tmp_path):
    def change(e):
        seg, sv = (next(s for s in e.split("~") if s.startswith(k)) for k in ("HCR", "SV1"))
        return e.replace(seg + "~", "").replace(sv + "~", sv + "~" + seg + "~")
    _, pid, _ = visit(env, h)
    assert work(env, pid, House(tmp_path, change=change)) == ["asks"] and "only a part" in tasks(env, h, pid)[0]["detail"]


def test_undecided_but_it_says_something(env, h, tmp_path):
    """Somebody reads it today, and the answer still comes by itself."""
    _, pid, _ = visit(env, h, member="W1")
    house = House(tmp_path, change=lambda e: e.replace("The request is being looked at.", "Please fax the visual field within 48 hours or the request will be closed."))
    assert work(env, pid, house) == ["waiting"]
    [t] = tasks(env, h, pid)
    assert "fax the visual field within 48 hours" in t["detail"] and "fax the visual field" in approvals(env, h, pid)["requests"][0]["text"]
    assert work(env, pid, house) == ["approved"] and not tasks(env, h, pid)


def test_not_needed_is_over_when_the_insurer_gave_one_since_or_the_number_changed(env, h, tmp_path):
    c = env["client"]
    for how in ("number", "given"):
        _, pid, _ = visit(env, h, member="1EG4TE5MK73", payer="MEDICARE")
        assert work(env, pid, House(tmp_path)) == ["not needed"]
        assert not noted(injected_again(env, h, pid)[1])
        if how == "number":
            assert c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_member_id": "ADV777"}).status_code == 200
            typed(env, h, pid, valid_from=str(D(-60)), valid_until=str(D(-2)))
            assert listed(env, h, pid) and "ended" in noted(injected_again(env, h, pid)[1])[0]
            _, _, seen = visit(env, h, "Return in 2 weeks.", order="Start Eylea left eye next visit.", pid=pid)
            assert [p["why"] for p in seen] == ["order"]
        else:
            typed(env, h, pid, valid_from=str(D(-80)), valid_until=str(D(10)))
            assert [a["kind"] for a in listed(env, h, pid)] == ["ends"]


def test_an_old_letter_typed_in_for_the_file_answers_nothing(env, h, tmp_path):
    _, pid, _ = visit(env, h, member="W1")
    house = House(tmp_path)
    work(env, pid, house)
    typed(env, h, pid, valid_from=str(D(-700)), valid_until=str(D(-340)))
    assert rows(env, pid)[0]["status"] == "waiting" and work(env, pid, house) == ["approved"]
    _, pid, _ = visit(env, h, "Do a prior auth for Vabysmo, left eye. Return in 4 weeks.")
    assert work(env, pid, House(tmp_path)) == ["denied"]
    typed(env, h, pid, drug="Vabysmo", valid_from=str(D(-700)), valid_until=str(D(-340)))
    assert len(tasks(env, h, pid, "provider")) == 1 and "refused" in approvals(env, h, pid)["requests"][0]["text"]


def test_an_approval_typed_on_the_wrong_patient_gives_the_work_back(env, h, tmp_path):
    c = env["client"]
    _, pid, _ = visit(env, h, member="W1")
    work(env, pid, House(tmp_path))
    typed(env, h, pid)
    assert rows(env, pid)[0]["status"] == "stopped" and not tasks(env, h, pid)
    a = approvals(env, h, pid)["approvals"][0]
    assert c.post(f"/approvals/{a['auth_id']}/remove", headers=h["frontdesk"], json={"reason": "typed on the wrong patient"}).status_code == 200
    [t] = tasks(env, h, pid)
    assert "entered by mistake" in t["detail"] and t["due_on"] == str(D(0)) and approvals(env, h, pid)["awaited"]
    typed(env, h, pid, auth_number="PA-9")                                                                            # the right one
    assert not tasks(env, h, pid)


@pytest.mark.parametrize("what", ["amended", "closed"])
def test_the_sheet_was_changed_in_the_seconds_it_was_on_its_way(env, h, tmp_path, what):
    c = env["client"]
    eid, pid, _ = visit(env, h)

    def mid():
        if what == "amended":
            assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Eylea is meant for the right eye."}).status_code == 201
        else:
            [t] = [t for t in every(env, pid, "%") if t["status"] == "open" and t["kind"] == "letter"]
            assert c.post(f"/tasks/{t['task_id']}/done", headers=h["frontdesk"], json={"resolution": "doctor says do not ask", "outcome": "not-done"}).status_code == 200
    assert work(env, pid, Mid(tmp_path, mid)) == ["asks"]
    [t] = tasks(env, h, pid)
    assert ("meant for the right eye" if what == "amended" else "doctor says do not ask") in t["detail"] and "it approved it, number PA-TEST" in t["detail"] and not approvals(env, h, pid)["approvals"]


def test_a_birthday_corrected_while_it_was_on_its_way(env, h, tmp_path):
    c = env["client"]
    _, pid, _ = visit(env, h, member="S1")
    p = owner_rows(env, "SELECT first_name, last_name, sex, dob::text FROM patients WHERE patient_id = %s", pid)[0]
    work(env, pid, Mid(tmp_path, lambda: c.post(f"/patients/{pid}/correct", headers=h["frontdesk"], json={**p, "dob": "1950-01-02", "was": p, "reason": "typing mistake at registration"}).raise_for_status()))
    assert any(t["kind"] == "letter" and t["status"] == "open" for t in every(env, pid, "%"))                            # a corrected sheet, as for one that was printed


def test_ask_again_does_not_go_past_the_question_to_the_physician(env, h, tmp_path):
    c = env["client"]
    eid, pid, _ = visit(env, h)
    c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Eylea is meant for the right eye."})
    r = c.post(f"/patients/{pid}/approvals/ask", headers=h["frontdesk"], json={"drug": "Eylea", "eye": "OS"})
    house = House(tmp_path)
    work(env, pid, house)
    assert r.status_code == 409 and "physician" in r.json()["detail"] and not house.came


def test_an_answer_that_cannot_be_written_down(env, h, tmp_path, monkeypatch):
    _, pid, _ = visit(env, h)
    assert work(env, pid, House(tmp_path, change=lambda e: e.replace("HSD*VS*12", "HSD*VS*12~MSG*Ok\x00then"))) == ["asks"]
    _, pid, _ = visit(env, h)
    monkeypatch.setattr(ai.ap, "arrived", lambda *a: 1 / 0)
    assert work(env, pid, House(tmp_path)) == ["asks"] and len(tasks(env, h, pid)) == 1 and not approvals(env, h, pid)["approvals"]
    monkeypatch.setattr(ai, "record", lambda *a: 1 / 0)
    _, pid, _ = visit(env, h)
    assert work(env, pid, House(tmp_path)) == ["failed"] and "could not be written down" in tasks(env, h, pid)[0]["detail"]


def test_nobody_answers_for_a_quarter_of_an_hour_and_it_is_printed(env, h, tmp_path):
    c = env["client"]
    _, pid, _ = visit(env, h)
    assert work(env, pid, House(tmp_path, "broken")) == ["sending"]
    r = rows(env, pid)[0]
    p = c.get(f"/papers/{r['paper_id']}", headers=h["frontdesk"]).json()
    give = lambda: c.post(f"/papers/{r['paper_id']}/given", headers=h["frontdesk"], json={"how": "faxed", "version": p["content"]["version"]}).status_code      # noqa: E731
    assert give() == 409
    owner_rows(env, "UPDATE approval_requests SET created_at = now() - interval '16 minutes' WHERE patient_id = %s RETURNING 1", pid)
    assert give() in (200, 201) and rows(env, pid)[0]["status"] == "stopped"


def test_an_order_whose_words_name_the_other_eye_is_not_offered(env, h):
    c, pid = env["client"], person(env, h)
    eid, _, _, body = new_visit(c, h, f"{BEFORE}Plan: Return in 2 weeks.", pid=pid)
    body["orders"] += [{"kind": "procedure", "title": "Start Eylea right eye next visit.", "eye": "OS"}]
    assert not shown(c, h, eid, body)


def test_two_drugs_under_one_code_each_need_their_own_answer(env, h, tmp_path):
    _, pid, _ = visit(env, h, member="1EG4TE5MK73", payer="MEDICARE")
    work(env, pid, House(tmp_path))
    g = lambda d: {"code": "67028", "name": "Intravitreal injection", "eye": "OS", "drug": d}      # noqa: E731
    with ai.db.scoped(clinic(env, pid), "") as conn:
        one, both = (ai.on_claim(conn, rows(env, pid)[0]["patient_id"], {1: [g(d) for d in ds]}, "MEDICARE", T)[0] for ds in (["aflibercept 2 mg (Eylea)"], ["aflibercept 2 mg (Eylea)", "dexamethasone implant 0.7 mg (Ozurdex)"]))
    assert one == {1} and not both


def test_the_claim_says_what_the_insurer_said_last(env, h, tmp_path):
    _, pid, _ = visit(env, h, member="D1")
    house = House(tmp_path)
    eid, claim = injected_again(env, h, pid)
    assert "being sent" in noted(claim)[0]
    assert work(env, pid, house) == ["asks"] and "needs a person" in noted(waiting(env, eid))[0]


def test_typed_in_at_the_moment_the_answer_arrives(env, h, tmp_path):
    c = env["client"]
    for n in range(4):
        _, pid, _ = visit(env, h, member="W1")
        house, got = House(tmp_path), []
        work(env, pid, house)
        injected_again(env, h, pid)
        due(env, pid)
        [r], both = rows(env, pid), threading.Barrier(2)

        def desk():
            both.wait()
            got.append(c.post(f"/patients/{pid}/approvals", headers=h["frontdesk"], json={"drug": "Eylea", "eye": "OS", "auth_number": "PA-9", "valid_from": str(D(0)), "valid_until": str(D(200))}).status_code)

        def insurer():
            both.wait()
            got.append(ai.process(r["clinic_id"], r["request_id"], house))
        ts = [threading.Thread(target=f) for f in (desk, insurer)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert len(got) == 2 and 201 in got and not tasks(env, h, pid), got


# ---------- two people on one chart, and who may ----------

def test_a_chart_that_was_joined_by_mistake(env, h, tmp_path):
    a, b = two(env, h, {"insurance_payer_id": "DEMO1", "insurance_member_id": "W1"})
    visit(env, h, pid=a)
    join = joined(env, h, a, b)
    house = House(tmp_path)
    assert work(env, a, house) == ["waiting"]
    assert separate(env, h, join).status_code == 200
    assert work(env, a, house) == ["asks"] and "two people" in every(env, a, papers.ANSWER + "%")[0]["detail"]          # the approval is not entered on a chart nobody has gone through
    _, pid, _ = visit(env, h)
    r = rows(env, pid)[0]
    other = env["client"].post(f"/papers/{r['paper_id']}/send", headers=h["biller"])
    assert other.status_code == 403
    assert env["client"].post(f"/patients/{pid}/approvals/ask", headers=h["technician"], json={"drug": "Eylea", "eye": "OS"}).status_code == 403


# ---------- any order of steps ----------

def test_any_order_of_steps_loses_nothing_and_asks_nothing_twice(env, h, tmp_path):
    """Random days at the desk on a bad line (SEED=, ASK_N= for more). Afterwards compared with what the insurer itself has on file: no request came twice, each came with the insurance that was on the chart at that moment,
    every approval is one the insurer gave or a person typed in, and whatever did not lead to one is still on somebody's list unless a person closed it."""
    c = env["client"]
    seed = int(os.environ.get("SEED", random.randrange(10 ** 6)))
    rnd, all_came = random.Random(seed), []
    for n in range(int(os.environ.get("ASK_N", 6))):
        member = rnd.choice("MMWWSDX") + str(n)
        eid, pid, _ = visit(env, h, rnd.choice(["Do a prior auth for Eylea, left eye. Return in 4 weeks.", "Do a prior auth for Vabysmo, left eye. Return in 4 weeks.", "Return in 4 weeks."]), member=member)
        closed, steps, house = set(), [], House(tmp_path / str(n))
        for _ in range(12):
            step = rnd.choice(["work", "work", "work", "work", "press", "press", "type", "print", "close", "amend", "insure", "remove", "renew"])
            steps.append(step)
            if step == "work":
                house.fail = rnd.choices(["down", "lost", "broken", "deaf", None], k=rnd.randint(0, 2))
                before = {r["request_id"]: len(house.came) for r in rows(env, pid)}
                work(env, pid, house)
                now = owner_rows(env, "SELECT insurance_payer_id AS p, insurance_member_id AS m FROM patients WHERE patient_id = %s", pid)[0]
                for _, edi, _ in house.came[min(before.values(), default=0):]:
                    assert f"*MI*{now['m']}~" in edi, (seed, n, steps)
            elif step == "press":
                assert c.post(f"/patients/{pid}/approvals/ask", headers=h["frontdesk"], json={"drug": rnd.choice(["Eylea", "Vabysmo"]), "eye": rnd.choice(["OS", "OS", "OU"])}).status_code in (200, 409)
            elif step == "type":
                typed(env, h, pid, drug=rnd.choice(["Eylea", "Vabysmo"]), auth_number=f"PA-{rnd.randrange(10 ** 9)}")
            elif step == "print":
                for t in tasks(env, h, pid)[:1]:
                    if t["paper_id"] and (p := c.get(f"/papers/{t['paper_id']}", headers=h["frontdesk"]).json())["content"]:
                        assert c.post(f"/papers/{t['paper_id']}/given", headers=h["frontdesk"], json={"how": "faxed", "version": p["content"]["version"]}).status_code in (200, 409)
            elif step == "close":
                for role in ("frontdesk", "provider"):
                    for t in tasks(env, h, pid, role)[:1]:
                        if not t["paper_id"]:
                            assert c.post(f"/tasks/{t['task_id']}/done", headers=h[role], json={"resolution": "done by phone"}).status_code == 200
                            closed.add(t["task_id"])
            elif step == "amend":
                c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": rnd.choice(["Cornea OD is clear.", "Eylea is meant for the right eye."])})
            elif step == "insure":
                c.patch(f"/patients/{pid}", headers=h["frontdesk"], json={"insurance_member_id": rnd.choice("MWD") + str(rnd.randint(10, 99))})
            elif step == "remove":
                for a in approvals(env, h, pid)["approvals"][:1]:
                    c.post(f"/approvals/{a['auth_id']}/remove", headers=h["frontdesk"], json={"reason": "typed by mistake"})
            else:
                ai.renew(clinic(env, pid))
            at = (seed, n, steps)
            mine, open_ = rows(env, pid), {str(t["task_id"]) for t in owner_rows(env, "SELECT task_id FROM tasks WHERE patient_id = %s AND status = 'open'", pid)}
            live = [r for r in mine if r["status"] in ai.LIVE]
            assert not any(a is not b and a["drug"] == b["drug"] and (a["eye"] in (b["eye"], "OU")) for a in live for b in live), at
            for r in mine:
                if r["status"] == "waiting" or r["status"] in ("denied", "asks", "refused") and not any(x["created_at"] > r["created_at"] and x["drug"] == r["drug"] for x in mine):
                    assert str(r["task_id"]) in open_ | closed or any(a["drug"] == r["drug"] and a["created_at"] > r["created_at"] for a in owner_rows(env, "SELECT drug, created_at FROM prior_auths WHERE patient_id = %s", pid)), (at, r)
        house.fail = []
        work(env, pid, house), work(env, pid, house)
        mine = rows(env, pid)
        assert all(r["status"] not in ("ready", "sending") for r in mine), (seed, n, steps, [r["status"] for r in mine])
        all_came += [t for t, _, _ in house.came]
        gave = {t for t, _, _ in house.came if "HCR*A1*" in (house.answer(t) or "")}
        for a in owner_rows(env, "SELECT a.auth_id, a.auth_number, r.request_id FROM prior_auths a LEFT JOIN approval_requests r USING (auth_id) WHERE a.patient_id = %s AND a.entered_by IS NULL", pid):
            assert a["request_id"].hex in gave and a["auth_number"] == f"PA-TEST-{a['request_id'].hex[:8].upper()}", (seed, n, steps)
        assert {r["request_id"].hex for r in mine if r["sent_at"]} <= {t for t, _, _ in house.came}, (seed, n, steps)
    assert len(all_came) == len(set(all_came)), seed
