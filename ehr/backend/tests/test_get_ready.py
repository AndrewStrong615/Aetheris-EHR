"""\"Get me ready for today\" (app/get_ready.py): one row per patient of the day, what is new, what is open, which test is not on file. Facts of the chart with their day, no conclusions, and never a silent gap."""
import datetime as dt
import os
import random
import uuid

import psycopg
import pytest

from app import get_ready, join_charts
from tests.test_integrity import h, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_imaging import png, study, up
from tests.test_recap import D, at, back, call, listed, open_visit, owner

T = dt.date.today()
DOCTOR = "(SELECT user_id FROM users WHERE email = 'provider@demo.example')"


def person(env, h, first="Ready", last=None):
    r = env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": first, "last_name": last or "R" + "".join(chr(97 + int(x, 16)) for x in uuid.uuid4().hex[:14]), "dob": "1955-05-05"})
    return r.json()["patient_id"]


def book(env, pid, day=0, time="09:00", reason="follow-up", status="scheduled", who=DOCTOR):
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        return conn.execute(f"INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason, status) SELECT clinic_id, patient_id, {who}, %s::date + %s::time, %s, %s FROM patients WHERE patient_id = %s RETURNING appointment_id",
                            (D(-day), time, reason, status, pid)).fetchone()[0]


def ready(env, h, day=0):
    r = env["client"].get("/get-ready" + (f"?day={D(-day)}" if day else ""), headers=h["provider"])
    assert r.status_code == 200, r.text
    return r.json()


def row(env, h, pid, day=0):
    found = [r for r in ready(env, h, day)["rows"] if r["patient_id"] == str(pid)]
    assert len(found) == 1, found
    return found[0]


def parts(r):
    return {p["label"]: p["items"] for p in r["parts"]}


def task(env, pid, kind, title, role="technician", days=10, eye=None, status="open", visit=None, detail=None, urgent=False):
    owner(env, "INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, eye, role, status, created_at, detail, urgent) SELECT clinic_id, patient_id, %s, %s, %s, %s, %s, %s, %s::date + time '10:00', %s, %s FROM patients WHERE patient_id = %s",
          visit, kind, title, eye, role, status, D(days), detail, urgent, pid)


def test_a_booked_patient_nobody_has_opened_yet(env, h):
    c = env["client"]
    pid, last = back(env, h, 38, plan="Return in 5 weeks.", iop_od=16, iop_os=15)
    book(env, pid, time="10:20", reason="glaucoma follow-up")
    listed(env, pid, "Pred Forte", "OD", 9, source="technician")
    listed(env, pid, "timolol 0.5%", "OU", 90, until=12, source="technician")
    listed(env, pid, "typed by mistake", "OU", 90, until=12, source="technician", mistake=True)
    book(env, pid, day=-7, status="no-show")
    task(env, pid, "order", "Visual field", eye="OU", visit=last)
    task(env, pid, "order", "OCT macula", eye="OD", status="done")
    task(env, pid, "referral", "Refer to retina", role="frontdesk", days=20)
    task(env, pid, "clinical", "Read the result: MRI", role="provider", days=2, urgent=True)
    task(env, pid, "claim-review", "Review claim", role="biller")
    call = c.post(f"/patients/{pid}/calls", headers=h["frontdesk"], json={"call_id": str(uuid.uuid4()), "said": "wants to know if she can swim", "can_wait": True})
    assert call.status_code in (200, 201), call.text
    r = row(env, h, pid)
    assert r["encounter_id"] is None and r["reason"] == "glaucoma follow-up" and r["last"] == {"on": str(D(38)), "by": None} and not r["came"]
    p = parts(r)
    assert p["New"] == [f"Appointment missed {at(7)}", f"Added to the medication list: Pred Forte, right eye ({at(9)})", f"Taken off the medication list: timolol 0.5%, both eyes ({at(12)}): \u201cx\u201d"]
    assert p["Urgent or waiting"] == ["A call waits for a doctor, today: \u201cwants to know if she can swim\u201d"] and p["Still open"] == [f"Urgent: Read the result: MRI ({at(2)})", f"Refer to retina ({at(20)})"]
    assert p["Ordered, still open"] == [f"Visual field, both eyes ({at(38)})"]      # the day of the visit that ordered it
    assert owner_rows(env, "SELECT 1 FROM audit_logs WHERE table_name = 'patients' AND record_id = %s AND action = 'READ' AND detail->>'route' = '/get-ready'", pid)


def test_nothing_found_is_an_empty_row_and_not_a_missing_one(env, h):
    pid = person(env, h)
    book(env, pid)
    assert {k: row(env, h, pid)[k] for k in ("last", "parts")} == {"last": None, "parts": []}


def test_who_is_on_the_day(env, h):
    c = env["client"]
    booked, twice, walk, begun, other, gone, tomorrow = (person(env, h) for _ in range(7))
    book(env, booked, time="08:00"); book(env, twice, time="08:10"); book(env, twice, time="15:00", reason="laser")
    book(env, gone, status="cancelled"); book(env, tomorrow, day=1)
    eid = open_visit(env, h, walk)
    book(env, begun, time="08:20"); here = open_visit(env, h, begun)      # begun by the doctor without the desk's check-in: one patient, not two
    with psycopg.connect(env["owner"], autocommit=True) as conn:
        doc = conn.execute("INSERT INTO users (clinic_id, email, full_name, role, password_hash) SELECT clinic_id, %s, 'Dr. Other', 'provider', 'x' FROM patients WHERE patient_id = %s RETURNING user_id", (f"{uuid.uuid4()}@demo.example", other)).fetchone()[0]
    book(env, other, who=f"'{doc}'")
    all_ = ready(env, h)["rows"]
    at_ = {r["patient_id"]: r for r in all_}
    assert [x for x in (booked, twice, begun) if x in at_] == [booked, twice, begun] and walk in at_ and not {other, gone, tomorrow} & set(at_) and len(at_) == len(all_)
    assert len(at_[twice]["times"]) == 2 and at_[twice]["reason"] == "follow-up; laser" and at_[walk]["encounter_id"] == eid and at_[walk]["came"] and at_[begun]["encounter_id"] == here
    assert [r["times"][0] for r in all_] == sorted((r["times"][0] for r in all_), key=dt.datetime.fromisoformat)
    assert row(env, h, tomorrow, 1)["encounter_id"] is None and booked not in {r["patient_id"] for r in ready(env, h, 1)["rows"]}
    for bad in (-1, 32):
        assert c.get(f"/get-ready?day={T + dt.timedelta(days=bad)}", headers=h["provider"]).status_code == 422
    for role in ("technician", "frontdesk", "biller", "admin"):
        assert c.get("/get-ready", headers=h[role]).status_code == 403


def test_the_visit_that_is_open(env, h):
    pid, _ = back(env, h, 60, iop_od=16, iop_os=15)
    old = open_visit(env, h, pid)
    owner(env, "UPDATE encounters SET date_of_service = %s WHERE encounter_id = %s", D(5), old)
    listed(env, pid, "Pred Forte", "OD", 20)
    now = open_visit(env, h, pid, iop_od=41, iop_os=15)
    r = row(env, h, pid)
    p = parts(r)
    assert r["encounter_id"] == now and p["Urgent or waiting"] == ["Today: pressure 41 right eye"] and p["New"][0].startswith("Right eye: Pressure 41, was 16"), p
    assert p["Still open"] == [f"Visit of {at(5)} not signed (Demo Provider)"], p


def test_a_drug_on_the_list_for_years_and_no_test(env, h):
    pid, _ = back(env, h, 700)
    listed(env, pid, "Plaquenil 200 mg", "NA", 2400, source="staff")
    book(env, pid)
    assert [x for x in parts(row(env, h, pid))["Tests on file"] if x.startswith("Plaquenil 200 mg on the medication list at least since") and "no OCT of the macula or visual field" in x]


def test_words_of_a_worrying_call_stand_once(env, h):
    pid, _ = back(env, h, 30)
    book(env, pid)
    said = "sudden loss of vision right eye since this morning"
    assert env["client"].post(f"/patients/{pid}/calls", headers=h["frontdesk"], json={"call_id": str(uuid.uuid4()), "said": said}).status_code in (200, 201)
    p = parts(row(env, h, pid))
    assert p == {"Urgent or waiting": [f"A call waits for a doctor, today: \u201c{said}\u201d"]}
    # also of somebody who has never been here
    new = person(env, h)
    book(env, new, day=1)
    env["client"].post(f"/patients/{new}/calls", headers=h["frontdesk"], json={"call_id": str(uuid.uuid4()), "said": said})
    assert parts(row(env, h, new, 1)) == {"Urgent or waiting": [f"A call waits for a doctor, today: \u201c{said}\u201d"]}


def test_a_shared_chart_shows_nothing_and_a_second_chart_is_named(env, h, monkeypatch):
    pid, _ = back(env, h, 700)
    listed(env, pid, "Plaquenil 200 mg", "NA", 2400, source="staff")
    book(env, pid)
    monkeypatch.setattr(join_charts, "others", lambda conn, e, role: [1])
    p = parts(row(env, h, pid))
    assert "second chart" in p["Please look"][0] and "Tests on file" not in p
    monkeypatch.setattr(join_charts, "mixed_up", lambda conn, x, role: "mixed")
    r = row(env, h, pid)
    assert list(parts(r)) == ["Please look"] and r["last"] is None


def test_a_part_that_fails_is_named_and_the_rest_stands(env, h, monkeypatch):
    pid, _ = back(env, h, 30)
    book(env, pid)
    task(env, pid, "order", "Visual field")
    def broken(conn, *a):
        conn.execute("SELECT 1 / 0")
    monkeypatch.setattr(get_ready.recap, "since", broken)
    monkeypatch.setattr(get_ready.watching, "of", broken)
    p = parts(row(env, h, pid))
    assert p["Please look"] == ["A part of this chart could not be read: New, Tests on file"] and p["Ordered, still open"] == [f"Visual field ({at(10)})"]


def test_more_than_four_are_counted(env, h):
    pid = person(env, h)
    book(env, pid)
    for i in range(7):
        task(env, pid, "order", f"Test number {i}")
    p = next(x for x in row(env, h, pid)["parts"] if x["label"] == "Ordered, still open")
    assert len(p["items"]) == get_ready.SHOWN and p["more"] == 3


def test_two_of_one_name_are_told_apart(env, h):
    name = "Twin" + "".join(chr(97 + int(x, 16)) for x in uuid.uuid4().hex[:12])
    a, b = person(env, h, "Pat", name), person(env, h, "Pat", name)
    book(env, a, day=3); book(env, b, day=3, time="11:00")
    assert all("(born May 5, 1955)" in row(env, h, x, 3)["name"] for x in (a, b))


def test_random_days_against_a_second_count(env, h):
    """Every row that was put on a chart stands in its line or is counted in "more", and nothing of another patient does."""
    r = random.Random(int(os.environ.get("SEED", 31)))
    day, truth = 9, {}
    for i in range(int(os.environ.get("PATIENTS", 25))):
        seen = r.random() < .7
        pid = back(env, h, 90)[0] if seen else person(env, h)
        mark = f"q{i}x"
        want = {"New": 0, "Still open": 0, "Ordered, still open": 0}
        for k in range(r.randint(0, 7)):
            what = r.choice(["order", "referral", "rx", "clinical", "claim-review", "done", "missed", "old missed", "med", "med gone"])
            if what in ("order", "referral", "rx", "clinical", "claim-review"):
                task(env, pid, what, f"{mark} {what} {k}", role="biller" if what == "claim-review" else "technician", days=r.randint(0, 80))
                want["Ordered, still open" if what == "order" else "Still open"] += what != "claim-review"
            elif what == "done":
                task(env, pid, "order", f"{mark} done {k}", status=r.choice(["done", "cancelled"]))
            elif what == "med gone":
                listed(env, pid, f"{mark} gone {k}", "OD", 85, until=20, source="technician"); want["New"] += seen
            elif what == "med":
                listed(env, pid, f"{mark} med {k}", "OD", 15, source="technician"); want["New"] += seen and not want.get("med"); want["med"] = 1
            else:
                book(env, pid, day=-(40 if what == "missed" else 200), time=f"{8 + k:02d}:00", status="no-show")
                hit = what == "missed" or not seen
                want["New"] += hit and not want.get("missed"); want["missed"] = want.get("missed") or hit
        time = f"{r.randint(8, 16):02d}:{r.randint(0, 59):02d}"
        book(env, pid, day=day, time=time)
        truth[str(pid)] = (mark, {k: v for k, v in want.items() if k[0] in "NSO" and v}, time)
    got = {x["patient_id"]: x for x in ready(env, h, day)["rows"]}
    assert set(truth) <= set(got)
    for pid, (mark, want, _) in truth.items():
        assert {p["label"]: len(p["items"]) + p["more"] for p in got[pid]["parts"]} == want, (mark, got[pid])
        assert all(mark in t or "missed" in t for p in got[pid]["parts"] for t in p["items"])
    assert [truth[p][2] for p in got if p in truth] == sorted(t for _, _, t in truth.values())


# ---------- what the separate reviewer found ----------

def late(env, eid, days):
    """That visit was signed so many days ago."""
    owner(env, "ALTER TABLE encounters DISABLE TRIGGER USER")
    owner(env, "UPDATE encounters SET signed_at = now() - make_interval(days => %s) WHERE encounter_id = %s", days, eid)
    owner(env, "ALTER TABLE encounters ENABLE TRIGGER USER")


def test_nothing_hides_a_waiting_call_or_an_urgent_pressure(env, h):
    pid, last = back(env, h, 30, iop_od=16, iop_os=15)
    for i in range(5):
        owner(env, "INSERT INTO next_time_notes (next_id, clinic_id, patient_id, encounter_id, words, written_by) SELECT gen_random_uuid(), clinic_id, patient_id, encounter_id, %s, provider_id FROM encounters WHERE encounter_id = %s", f"check angle {i}", last)
    call(env, h, pid, "wants to know about her glasses", 2, can_wait=True)
    call(env, h, pid, "sudden loss of vision right eye since this morning", 0)
    for i in range(4):
        call(env, h, pid, f"question number {i}", 3, can_wait=True)
    open_visit(env, h, pid, iop_od=48, iop_os=15)
    p = parts(row(env, h, pid))
    first = p["Urgent or waiting"]
    assert len(first) == 7 and first[:2] == ["Today: pressure 48 right eye", "A call waits for a doctor, today: \u201csudden loss of vision right eye since this morning\u201d"] and len(p["New"]) == get_ready.SHOWN


def test_calls_with_the_same_words_are_two_calls(env, h):
    pid, _ = back(env, h, 90)
    book(env, pid, reason="eye pain")
    call(env, h, pid, "eye pain", 40)
    call(env, h, pid, "eye pain", 5, "spoke")
    p = parts(row(env, h, pid))
    assert p["Urgent or waiting"] == [f"A call waits for a doctor, {at(40)}: \u201ceye pain\u201d"] and p["New"] == [f"Called {at(5)} (a doctor called back): \u201ceye pain\u201d"]
    for i in range(3):
        call(env, h, pid, f"eye pain {i}", 6 + i, "week")
    assert parts(row(env, h, pid))["New"][-1] == "and 2 more calls on the chart"
    call(env, h, pid, 'she says "my eye is red" and "it hurts"', 1)
    assert f'A call waits for a doctor, {at(1)}: \u201cshe says "my eye is red" and "it hurts"\u201d' in parts(row(env, h, pid))["Urgent or waiting"]


def test_come_today_is_said_whatever_the_call_was_about(env, h):
    pid, _ = back(env, h, 30)
    book(env, pid)
    call(env, h, pid, "wants to know about her glasses", 1, "today", can_wait=True)
    p = parts(row(env, h, pid))
    assert len(p) == 1 and p["Urgent or waiting"][0].endswith(f"said \u201ccome today\u201d, today. The call, {at(1)}: \u201cwants to know about her glasses\u201d"), p
    # seen since: over
    seen = back(env, h, 0, pid)[1]
    late(env, seen, -1)
    book(env, pid, day=2)
    assert "Urgent or waiting" not in parts(row(env, h, pid, 2))


def test_the_day_of_the_visit_counts_and_not_the_late_signature(env, h):
    pid, last = back(env, h, 20)
    late(env, last, 2)
    listed(env, pid, "timolol 0.5%", "OU", 90, until=10, source="technician")
    listed(env, pid, "Pred Forte", "OU", 10, source="technician")
    book(env, pid)
    assert set(parts(row(env, h, pid))["New"]) == {f"Taken off the medication list: timolol 0.5%, both eyes ({at(10)}): \u201cx\u201d", f"Added to the medication list: Pred Forte, both eyes ({at(10)})"}


def test_unread_scans_of_open_visits_and_equal_ones_are_counted(env, h):
    c = env["client"]
    pid, _ = back(env, h, 30)
    old = open_visit(env, h, pid)
    s = study(c, h, pid, encounter_id=old, eye="OS")
    assert up(c, h, s["study_id"], png(4), "image/png", eye="OS").status_code == 201
    owner(env, "UPDATE encounters SET date_of_service = %s WHERE encounter_id = %s", D(3), old)
    book(env, pid)
    assert [x for x in parts(row(env, h, pid))["New"] if "not read by a doctor yet" in x]
    pid, _ = back(env, h, 30)
    book(env, pid)
    for i in range(3):
        s = study(c, h, pid)
        assert up(c, h, s["study_id"], png(50 + i), "image/png", eye="OD").status_code == 201
    assert [x.endswith("not read by a doctor yet (3 of these)") for x in parts(row(env, h, pid))["New"]] == [True]


def test_what_else_changed_since_the_last_visit(env, h):
    c = env["client"]
    pid, older = back(env, h, 60)
    last = back(env, h, 30, pid)[1]
    late(env, older, 1)      # an older visit signed after the newer one
    assert c.post(f"/encounters/{last}/amend", headers=h["provider"], json={"text": "Wrong eye: the tear is in the left eye."}).status_code in (200, 201)
    listed(env, pid, "timolol 0.5%", "OU", 90, source="technician")
    owner(env, "UPDATE medications SET use_kind = 'not using', use_words = 'He stopped it himself, it burned', use_on = %s, use_by = " + DOCTOR + " WHERE patient_id = %s", D(2), pid)
    owner(env, "INSERT INTO allergies (clinic_id, patient_id, substance, recorded_at, removed_at, removed_reason, removed_by) SELECT clinic_id, patient_id, 'penicillin', %s, now(), 'tolerated amoxicillin', " + DOCTOR + " FROM patients WHERE patient_id = %s", D(90), pid)
    owner(env, "INSERT INTO problems (clinic_id, patient_id, code, description, eye, status, recorded_at, ended_at, ended_reason, ended_by) SELECT clinic_id, patient_id, 'H20.011', 'Iritis', 'OD', 'resolved', %s, now(), 'gone', " + DOCTOR + " FROM patients WHERE patient_id = %s", D(90), pid)
    book(env, pid, time="08:00", status="no-show"); book(env, pid, time="15:00")
    r = next(x for x in ready(env, h)["rows"] if x["patient_id"] == str(pid))
    whole = [p for p in r["parts"] if p["label"] == "New"][0]
    assert whole["more"] == 2
    get_ready.SHOWN, kept = 20, get_ready.SHOWN
    try:
        new = parts(row(env, h, pid))["New"]
    finally:
        get_ready.SHOWN = kept
    for x in ("Appointment missed today", f"Visit of {at(60)} was signed {at(1)}, after the last visit", f"Visit of {at(30)} was corrected today: \u201cWrong eye: the tear is in the left eye.\u201d", f"timolol 0.5%, both eyes: Does not use it now, said {at(2)}: \u201cHe stopped it himself, it burned\u201d",
              "Taken off the allergies: penicillin (today): \u201ctolerated amoxicillin\u201d", "Taken off the problem list: Iritis, right eye (today): \u201cgone\u201d"):
        assert x in new, (x, new)


def test_a_visit_begun_without_the_desk_keeps_its_booking(env, h):
    pid = person(env, h)
    book(env, pid, time="23:30", reason="post-op check, week 1, right eye")
    eid = open_visit(env, h, pid)
    r = row(env, h, pid)
    assert r["encounter_id"] == eid and not r["came"] and r["reason"] == "post-op check, week 1, right eye" and len(r["times"]) == 1 and "23:30" in r["times"][0], r


def test_somebody_who_left_is_said_to_have_left(env, h):
    c, pid = env["client"], person(env, h)
    a = book(env, pid, time="08:30")
    assert c.post(f"/appointments/{a}/check-in", headers=h["frontdesk"], json={}).status_code == 200
    eid = str(owner_rows(env, "SELECT encounter_id FROM appointments WHERE appointment_id = %s", a)[0]["encounter_id"])
    assert not row(env, h, pid)["left"]
    c.put(f"/encounters/{eid}/findings", headers=h["technician"], json={"iop_od": 15, "iop_os": 15})
    assert c.post(f"/appointments/{a}/status", headers=h["frontdesk"], json={"status": "left"}).status_code == 200
    r = row(env, h, pid)
    assert r["left"] and not r["came"] and r["encounter_id"] == eid


def test_the_eye_is_said_unless_the_title_names_it():
    for title, eye, said in (("Schirmer test, dry eye workup", "OS", ", left eye"), ("ketotifen eye drops", "OD", ", right eye"), ("OCT macula right eye", "OD", ""), ("OCT OD", "OD", ""), ("OCT right eye", "OU", ", both eyes"), ("OCT", None, ""), ("OCT", "NA", "")):
        assert get_ready._with_eye(title, eye) == title + said


def test_two_open_visits_of_one_day_are_one_row_of_the_first(env, h):
    """Found by the demo comparison: which of the two was shown was chance."""
    pid = person(env, h)
    book(env, pid, time="23:40")
    first, second = open_visit(env, h, pid, iop_od=44, iop_os=15), open_visit(env, h, pid)
    if first == second:      # the desk's rule joined them: nothing to choose
        return
    for _ in range(2):
        r = row(env, h, pid)
        assert r["encounter_id"] == first and parts(r)["Urgent or waiting"] == ["Today: pressure 44 right eye"] and [x for x in parts(r)["Still open"] if x.startswith("Visit of today not signed")]
        owner(env, "UPDATE encounters SET chief_complaint = 'touched' WHERE encounter_id = %s", first)      # moves the row to the end of the table
