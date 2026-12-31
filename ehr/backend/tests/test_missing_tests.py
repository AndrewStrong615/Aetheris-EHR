"""Missing tests, told to the technician before the doctor comes in (app/missing_tests.py): the rule of the doctor's own box (watching.py), in fewer words, for whoever still waits for the technician."""
import re

import pytest

from app import join_charts, missing_tests, watching
from tests.test_integrity import h, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_recap import D, T, listed, open_visit, owner
from tests.test_watching import DM, DRY, HCQ, POAG, day, problem, signed, study, v

GLAUCOMA = ("H40.1132", "Primary open-angle glaucoma", 900)


def told(env, h, eid, role="technician"):
    r = env["client"].get(f"/encounters/{eid}/missing-tests", headers=h[role])
    assert r.status_code == 200, r.text
    return r.json()["tests"]


def row(env, h, eid):
    """What stands on the technician's list for this visit."""
    r = env["client"].get("/missing-tests", headers=h["technician"])
    assert r.status_code == 200, r.text
    return next((x for x in r.json() if x["encounter_id"] == eid), None)


def patient(env, h, n=100, *problems):
    pid, _ = signed(env, h, n, DRY)
    for p in problems or [GLAUCOMA]:
        problem(env, pid, *p)
    return pid


def say(problems=(), meds=(), entries=()):
    return [x["text"] for x in watching.lines(T, list(meds), list(problems), list(entries), say=missing_tests._short)]


# ---------- the words ----------

def test_the_words():
    old = lambda n, **kw: watching.entry(D(n), kinds=["visual_field"], **kw)      # noqa: E731
    assert say([POAG]) == ["Visual field: none stored or billed here"]
    assert say([POAG], entries=[old(800)]) == [f"Visual field: the last one here is of {day(800)}"]
    assert say([POAG], entries=[old(800, dated=False)]) == [f"Visual field: the last one here has no date, filed {day(800)}"]
    assert say([POAG], entries=[old(800), v(700, "HVF full.")]) == [f"Visual field: the last one here is of {day(800)} (an entry of {day(700)} may speak of one)"]
    assert say([DM]) == ["Exam or photo of the retina: none stored or billed here"] and say(meds=[HCQ]) == ["OCT of the macula or visual field: none stored or billed here"]


@pytest.mark.parametrize("reason, said", [("Plaquenil check", 1), ("Plaquenil screening", 1), ("hydroxychloroquine toxicity exam", 1), ("annual exam", 1), ("hx GPA, plaquenil check", 1), ("on HRT, plaquenil check", 1), ("last seen 10-2, plaquenil", 1),
                                          ("works in the field", 1), ("had CT head scan", 1), ("missed last VF", 1), ("refused VF last time", 1), ("no VF done last time", 1), ("missed OCT appt", 1), ("OCT and 10-2 for Plaquenil", 0), ("visual field today", 0), ("needs VF", 0), ("plaquenil check, fields", 0), ("VF 24-2", 0)])
def test_what_they_come_for_keeps_the_line_away_only_if_it_names_the_test(reason, said):
    """The very day on which the test is missed: the patient comes for the drug check, and nobody has ordered anything."""
    today = watching.entry(T, reason, reason=True)
    assert len(say(meds=[HCQ], entries=[today])) == said
    assert watching.lines(T, [HCQ], [], [today]) != [] or not said      # the doctor's own box has the same rule
    assert not say(meds=[HCQ], entries=[watching.entry(D(100), "Plaquenil check, no toxicity.")])      # what was done at an earlier visit counts as before


# ---------- through the server ----------

def test_the_technician_sees_it_on_the_list_and_on_the_intake_page(env, h):
    pid = patient(env, h, 700)
    eid = open_visit(env, h, pid)
    said = [{"text": "Visual field: none stored or billed here", "why": f"Glaucoma on the problem list at least since {day(900)}"}]
    assert told(env, h, eid) == said and row(env, h, eid) == {"encounter_id": eid, "patient_id": pid, "tests": said, "failed": False}
    assert told(env, h, eid, "provider") == said and told(env, h, eid, "admin") == said
    # an order that is open stands on the same page
    owner(env, "INSERT INTO tasks (clinic_id, patient_id, kind, title, role) SELECT clinic_id, patient_id, 'order', 'Visual field 24-2, both eyes', 'technician' FROM patients WHERE patient_id = %s", pid)
    assert told(env, h, eid) == [] and row(env, h, eid) is None


def test_the_same_facts_as_in_the_doctors_box(env, h):
    """One rule: whatever the recap says about tests is said here, about the same test and day, and nothing else."""
    c = env["client"]
    for n, problems in ((700, [GLAUCOMA]), (700, [("E11.9", "Type 2 diabetes", 900), GLAUCOMA]), (100, [("E11.9", "Type 2 diabetes", 200)])):
        eid = open_visit(env, h, patient(env, h, n, *problems))
        box = [x["text"] for x in c.get(f"/encounters/{eid}/recap", headers=h["provider"]).json()["lines"] if x["kind"] == "watch"]
        mine = told(env, h, eid)
        assert len(box) == len(mine) == sum(p[2] >= 365 for p in problems)
        for long, short in zip(box, mine):
            assert long.startswith(short["why"] + ". ") and re.findall(r"[A-Z][a-z]{2} \d+, \d{4}", long.partition(". ")[2]) == re.findall(r"[A-Z][a-z]{2} \d+, \d{4}", short["text"])


def test_a_test_that_is_done_today_ends_the_line(env, h):
    c = env["client"]
    pid = patient(env, h, 700, GLAUCOMA, ("E11.9", "Type 2 diabetes", 900))
    eid = open_visit(env, h, pid)
    assert len(told(env, h, eid)) == 2
    assert c.put(f"/encounters/{eid}/findings", headers=h["technician"], json={"visual_fields_od": "full", "visual_fields_os": "full"}).status_code == 200      # with the fingers: no machine
    assert len(told(env, h, eid)) == 2
    assert c.put(f"/encounters/{eid}/findings", headers=h["technician"], json={"dilation_time": f"{T}T10:00:00Z"}).status_code == 200      # the doctor will look at the retina
    assert [t["text"][:12] for t in told(env, h, eid)] == ["Visual field"]
    owner(env, "INSERT INTO imaging_studies (clinic_id, patient_id, encounter_id, kind, eye, study_at, created_by) SELECT clinic_id, patient_id, encounter_id, 'visual_field', 'OU', now(), provider_id FROM encounters WHERE encounter_id = %s", eid)
    assert len(told(env, h, eid)) == 0      # named as being done, although no picture is there yet


def test_only_who_still_waits_for_the_technician(env, h):
    c = env["client"]
    pid = patient(env, h, 700)
    eid = open_visit(env, h, pid)
    assert row(env, h, eid)
    assert c.put(f"/encounters/{eid}/findings", headers=h["technician"], json={"iop_od": 15, "iop_os": 15}).status_code == 200
    assert row(env, h, eid) and c.post(f"/encounters/{eid}/intake-done", headers=h["technician"]).status_code == 200
    assert row(env, h, eid) is None and told(env, h, eid)      # the page can still be opened
    assert c.post(f"/encounters/{eid}/cancel", headers=h["provider"], json={"reason": "opened by mistake", "seen": ["measurements"]}).status_code == 200
    assert told(env, h, eid) == []
    owner(env, "UPDATE encounters SET date_of_service = %s WHERE encounter_id = %s", D(1), other := open_visit(env, h, pid))
    assert row(env, h, other) is None      # yesterday's


def test_a_first_visit_and_a_patient_without_such_a_disease(env, h):
    pid = signed(env, h, 700, DRY)[0]
    assert told(env, h, open_visit(env, h, pid)) == []


def test_charts_of_two_people_and_two_charts_of_one(env, h):
    pid = patient(env, h, 700)
    eid = open_visit(env, h, pid)
    assert told(env, h, eid)
    # a second chart may hold the test
    other = owner_rows(env, "INSERT INTO patients (clinic_id, first_name, last_name, dob, sex) SELECT clinic_id, first_name, last_name, dob, sex FROM patients WHERE patient_id = %s RETURNING patient_id AS it", pid)[0]["it"]
    assert told(env, h, eid) == [] and row(env, h, eid) is None
    assert env["client"].post(f"/patients/{pid}/apart", headers=h["frontdesk"], json={"other": str(other)}).status_code == 200
    assert told(env, h, eid)
    owner(env, "INSERT INTO tasks (clinic_id, patient_id, kind, title, role, detail) SELECT clinic_id, patient_id, 'clinical', %s, 'technician', 'x' FROM patients WHERE patient_id = %s", join_charts.MIXED, pid)
    assert told(env, h, eid) == [] and row(env, h, eid) is None


def test_one_chart_that_cannot_be_read_does_not_hide_the_others(env, h, monkeypatch):
    bad, good = (open_visit(env, h, patient(env, h, 700)) for _ in range(2))
    whose = owner_rows(env, "SELECT patient_id AS it FROM encounters WHERE encounter_id = %s", bad)[0]["it"]
    of = watching.of
    monkeypatch.setattr(watching, "of", lambda conn, e, *a: conn.execute("SELECT 1/0") if str(e["patient_id"]) == str(whose) else of(conn, e, *a))
    assert row(env, h, bad) | {"patient_id": ""} == {"encounter_id": bad, "patient_id": "", "tests": [], "failed": True} and row(env, h, good)["tests"]


def test_who_may_ask_and_what_is_logged(env, h):
    c = env["client"]
    pid = patient(env, h, 700)
    eid = open_visit(env, h, pid)
    assert [c.get("/missing-tests", headers=h[r]).status_code for r in ("provider", "frontdesk", "biller")] == [403] * 3
    assert c.get(f"/encounters/{eid}/missing-tests", headers=h["frontdesk"]).status_code == 403
    assert c.get("/encounters/00000000-0000-0000-0000-000000000000/missing-tests", headers=h["technician"]).status_code == 404
    count = lambda route: owner_rows(env, "SELECT count(*) AS n, count(DISTINCT a.record_id) AS records FROM audit_logs a JOIN problems p ON p.problem_id::text = a.record_id WHERE p.patient_id = %s AND a.action = 'READ' AND a.detail->>'route' = %s", pid, route)[0]      # noqa: E731
    for _ in range(3):      # the page asks again after every save and once a minute: the same look, logged once
        c.get("/missing-tests", headers={**h["technician"], "X-Aetheris-Background": "1"})
        c.get(f"/encounters/{eid}/missing-tests", headers={**h["technician"], "X-Aetheris-Background": "1"})
    for route in ("/missing-tests", "/encounters/{encounter_id}/missing-tests"):
        assert (x := count(route))["n"] == x["records"] > 0, route


# ---------- what the separate reviewer found (2026-12-31): a test that was not done keeps no line away ----------

def order(env, pid, status="open", resolution=None, title="Visual field 24-2, both eyes", kind="order", role="technician", detail=None):
    owner(env, "INSERT INTO tasks (clinic_id, patient_id, kind, title, role, status, resolution, detail, done_at) SELECT clinic_id, patient_id, %s, %s, %s, %s, %s, %s, CASE WHEN %s = 'open' THEN NULL ELSE now() END FROM patients WHERE patient_id = %s", kind, title, role, status, resolution, detail, status, pid)


FIELDS = {1: ["Return in 6 months for a visual field.", "Will repeat the field at the next visit.", "Visual field at the next visit.", "Patient was too tired, field not done.", "Visual field could not be completed.", "VF cancelled, machine broken.", "Schedule HVF and return in 4 months.",
              "She never had a visual field.", "Needs VF 24-2 before next appointment.", "Patient left before visual field.", "We will do fields when she returns.", "HVF due.", "No visual field on file.", "Did not tolerate the visual field.", "Order visual field both eyes."],
          0: ["HVF 24-2 today: reliable, superior arcuate OS. Return in 6 months.", "VF stable since last visit, repeat in 1 year.", "Fields full OU; will see her in 4 months.", "She had a visual field at Dr. Ortiz in March.", "Reviewed HVF with patient, continue drops, needs refill.",
              "Humphrey field done today and reviewed. Schedule OCT next visit.", "Visual field progression left eye, order brimonidine.", "VF OU full\nReturn 6 mo", "Outside field from 3/2025 full.", "No visual field defect."]}
RETINA = {1: ["Return for dilated exam.", "Declined dilation today.", "Dilation deferred, she drives.", "Dilated exam next time.", "Needs a dilated exam."],
          0: ["Dilated exam today, no retinopathy. Return in 1 year.", "DFE: flat, no DR OU, next visit 1 year.", "Diabetes without retinopathy, dilated exam yearly.", "Fundus normal both eyes, will follow.", "No diabetic retinopathy OU."]}


@pytest.mark.parametrize("problem_, words", [(POAG, FIELDS), (DM, RETINA)])
def test_done_or_only_wanted(problem_, words):
    for n, sentences in words.items():
        assert [x for x in sentences if len(say([problem_], entries=[v(100, x)])) != n] == [], n


def test_an_order_that_was_not_carried_out(env, h):
    pid = patient(env, h, 700)
    eid = open_visit(env, h, pid)
    order(env, pid, "cancelled", "the machine was broken")
    assert told(env, h, eid)
    order(env, pid, "cancelled", "Patient refused the visual field")
    assert told(env, h, eid)
    order(env, pid, "cancelled", "had her visual field at Dr. Kim's last month")
    assert not told(env, h, eid)
    done = patient(env, h, 700)
    order(env, done, "done", "filed")
    assert not told(env, h, open_visit(env, h, done))


def test_what_the_office_writes_about_a_test(env, h):
    """The front desk's letters, the biller's claims and the technician's list of medicines name tests for other reasons; a result to read is of a test that was done."""
    pid = patient(env, h, 700)
    eid = open_visit(env, h, pid)
    order(env, pid, title="Denied: visual field 92083 of 2023", kind="claim-rejected", role="biller")
    order(env, pid, title="Letter to Dr. Kim: field loss", kind="letter", role="frontdesk")
    order(env, pid, title="Check the medication list with the patient", kind="clinical", detail="Said: visual field at home")
    assert told(env, h, eid)
    order(env, pid, title="Read the result: visual field 24-2", kind="clinical", role="provider")
    assert not told(env, h, eid)


@pytest.mark.parametrize("status, n", [("deleted", 1), ("withdrawn", 1), ("failed", 1), ("uploading", 1), ("stored", 0)])
def test_a_picture_that_was_taken_off_or_never_arrived(env, h, status, n):
    pid = patient(env, h, 700)
    study(env, pid, kind="visual_field", at=D(100), created=D(100), status="stored" if status in ("deleted", "withdrawn") else status)
    if status in ("deleted", "withdrawn"):
        owner(env, "ALTER TABLE imaging_instances DISABLE TRIGGER USER")
        owner(env, "UPDATE imaging_instances i SET status = %s, removed_at = now(), removed_by = i.created_by, removed_reason = 'another patient' FROM imaging_studies s WHERE s.study_id = i.study_id AND s.patient_id = %s", status, pid)
        owner(env, "ALTER TABLE imaging_instances ENABLE TRIGGER USER")
    assert len(told(env, h, open_visit(env, h, pid))) == n


@pytest.mark.parametrize("plan, n", [("Visual field next visit. Return in 1 year.", 1), ("Return in 1 year with visual field.", 1), ("Visual field declined by the patient. Return in 1 year.", 1), ("Visual field full today. Return in 1 year.", 0)])
def test_what_the_last_plan_wanted_is_not_done_yet(env, h, plan, n):
    """The doctor wanted it at this very visit: the line is there, and names the entry that speaks of the test."""
    pid, _ = signed(env, h, 400, f"Lens clear both eyes. Assessment: glaucoma both eyes. Plan: {plan}")
    problem(env, pid, *GLAUCOMA)
    owner(env, "UPDATE tasks SET status = 'cancelled' WHERE patient_id = %s", pid)
    assert [t["text"] for t in told(env, h, open_visit(env, h, pid))] == [f"Visual field: none stored or billed here (an entry of {day(400)} may speak of one)"] * n


def test_the_reason_on_any_day(env, h):
    """What they come for is judged alike for a visit that was opened yesterday, a booking of tomorrow, and one of yesterday that nobody closed."""
    pid = patient(env, h, 700, ("H04.123", "Dry eye", 900))
    listed(env, pid, "Plaquenil 200 mg", None, 2200)
    book = lambda n, reason: owner(env, "INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason) SELECT p.clinic_id, p.patient_id, u.user_id, now() + make_interval(days => %s), %s FROM patients p JOIN users u ON u.clinic_id = p.clinic_id AND u.email = 'provider@demo.example' WHERE patient_id = %s", n, reason, pid)      # noqa: E731
    eid = open_visit(env, h, pid, chief_complaint="Plaquenil check")
    assert told(env, h, eid)
    owner(env, "UPDATE encounters SET date_of_service = %s WHERE encounter_id = %s", D(1), eid)
    book(1, "Plaquenil check")
    book(-1, "Plaquenil check, visual field")
    assert told(env, h, eid)
    book(30, "visual field for Plaquenil")      # it is booked: nobody has to ask
    assert not told(env, h, eid)


def test_elmiron_needs_a_picture(env, h):
    for reason, n in (("Elmiron eye exam", 1), ("annual eye exam", 1), ("OCT and photos, Elmiron", 0)):
        pid = patient(env, h, 700, ("H04.123", "Dry eye", 900))
        listed(env, pid, "Elmiron 100 mg", None, 900)
        assert len(told(env, h, open_visit(env, h, pid, chief_complaint=reason))) == n, reason


def test_a_bill_that_was_taken_back(env, h):
    """Billed, and taken back as never done: it is not the last one here."""
    def field(body):
        body["billing"]["diagnostics"] = [{"code": "92083", "description": "Visual field", "modifiers": []}]
    pid, old = signed(env, h, 700, DRY, change=field)
    problem(env, pid, *GLAUCOMA)
    eid = open_visit(env, h, pid)
    assert told(env, h, eid)[0]["text"] == f"Visual field: the last one here is of {day(700)}"
    for x in ("DISABLE", "ENABLE"):
        owner(env, f"ALTER TABLE billing_claims {x} TRIGGER USER")
        if x == "DISABLE":
            owner(env, "UPDATE billing_claims SET frequency_code = '8', original_ref = 'P1', clearinghouse_status = 'paid' WHERE encounter_id = %s", old)
    assert told(env, h, eid)[0]["text"] == f"Visual field: none stored or billed here (an entry of {day(700)} may speak of one)"


def test_a_clinic_full_of_them_is_quick(env, h):
    import time
    ids = [open_visit(env, h, patient(env, h, 700)) for _ in range(12)]
    t = time.perf_counter()
    rows = {r["encounter_id"] for r in env["client"].get("/missing-tests", headers=h["technician"]).json()}
    took = time.perf_counter() - t
    assert set(ids) <= rows and took < .15 * len(rows), f"{took:.2f} s for {len(rows)} patients"
