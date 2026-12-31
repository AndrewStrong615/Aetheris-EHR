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
from tests.test_recap import D, at, back, listed, open_visit, owner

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
    assert p["Still open"][0].startswith("Call waits for a doctor, today: \u201cwants to know") and p["Still open"][1:] == [f"Urgent: Read the result: MRI ({at(2)})", f"Refer to retina ({at(20)})"]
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
    assert r["encounter_id"] == now and p["New"][0] == "Today: pressure 41 right eye" and p["New"][1].startswith("Right eye: Pressure 41, was 16"), p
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
    assert p["New"] == [f"Called today (not answered yet): \u201c{said}\u201d"] and "Still open" not in p
    # also of somebody who has never been here
    new = person(env, h)
    book(env, new, day=1)
    env["client"].post(f"/patients/{new}/calls", headers=h["frontdesk"], json={"call_id": str(uuid.uuid4()), "said": said})
    assert parts(row(env, h, new, 1))["New"] == [f"Called today (not answered yet): \u201c{said}\u201d"]


def test_a_shared_chart_shows_nothing_and_a_second_chart_is_named(env, h, monkeypatch):
    pid, _ = back(env, h, 700)
    listed(env, pid, "Plaquenil 200 mg", "NA", 2400, source="staff")
    book(env, pid)
    monkeypatch.setattr(join_charts, "others", lambda conn, e, role: [1])
    p = parts(row(env, h, pid))
    assert "second chart" in p["New"][0] and "Tests on file" not in p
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
