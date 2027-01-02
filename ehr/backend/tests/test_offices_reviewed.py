"""What a separate reviewer found in the first version of several offices (tests/test_offices.py), each kept as a test."""
import time
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from tests import test_reminders as texts
from tests.test_booking import book, monday
from tests.test_desk import owner_rows_do
from tests.test_hours import clinic, doctor, patient  # noqa: F401
from tests.test_integrity import h, owner_rows  # noqa: F401
from tests.test_offices import LATER, at_office, call, lot, one_office, today_booking, two, walk_in  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401


@pytest.fixture
def remind(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(texts.reminders, "FROM", 0)
    monkeypatch.setattr(texts.reminders, "UNTIL", 24)
    owner_rows_do(env, "DELETE FROM patient_texts")
    owner_rows_do(env, "DELETE FROM text_stops")
    owner_rows_do(env, "UPDATE clinics SET reminders = true, reminders_ran = NULL, hours = NULL, phone = '(214) 555-0199'")
    yield
    owner_rows_do(env, "UPDATE clinics SET reminders = false")


# ---------- reminders

@pytest.mark.parametrize("several", [False, True])
@pytest.mark.parametrize("word", ["YES", "NO"])
def test_a_patient_answers_the_reminder(env, h, clinic, remind, several, word):
    a = texts.booking(env, h, 2, **({"office_id": two(clinic, h)[1]} if several else {}))
    assert texts.run(env) == 1
    body = texts.texts(env, a["patient_id"])[-1]
    assert ("our Frisco office (1 Example Rd, Frisco, TX 75034)" in body) == several and ("office" in body) == several
    texts.says(env, h, a["patient_id"], word)
    now = texts.now_(env, a)
    assert now["confirmed_at"] is not None if word == "YES" else now["status"] == "cancelled"


def test_confirmed_for_one_office_is_not_confirmed_for_the_other(env, h, clinic, remind):
    plano, frisco = two(clinic, h)
    a = texts.booking(env, h, 2, office_id=plano)
    assert texts.run(env) == 1
    call(clinic, h, "frontdesk", "POST", f"/appointments/{a['appointment_id']}/confirm", {"starts_at": a["starts_at"]})
    m = call(clinic, h, "frontdesk", "POST", f"/appointments/{a['appointment_id']}/move", {"starts_at": a["starts_at"], "office_id": frisco})
    assert m["confirmed_at"] is None and "Now at Frisco, before at Plano" in m["other_office"]
    assert texts.run(env) == 1 and "our Frisco office" in texts.texts(env, a["patient_id"])[-1]


def test_setting_up_offices_texts_nobody_again(env, h, clinic, remind):
    a = [texts.booking(env, h, 2) for _ in range(3)]
    assert texts.run(env) == 3
    plano, frisco = two(clinic, h)
    assert texts.run(env) == 0
    call(clinic, h, "admin", "PATCH", f"/clinic/offices/{plano}", {"address_line": "9 Main St"})
    assert texts.run(env) == 0
    texts.says(env, h, a[0]["patient_id"], "YES")      # an answer to a text from before there were two
    assert texts.now_(env, a[0])["confirmed_at"] is not None
    call(clinic, h, "frontdesk", "POST", f"/appointments/{a[1]['appointment_id']}/move", {"starts_at": a[1]["starts_at"], "office_id": frisco})
    assert texts.run(env) == 1      # only the one who has to go elsewhere


# ---------- where the visit is

@pytest.mark.parametrize("opened,booked,desk", [("plano", "frisco", "frisco"), ("frisco", "frisco", "plano"), ("plano", "plano", "frisco")])
def test_check_in_to_a_visit_the_doctor_opened_goes_by_the_desk(env, h, clinic, opened, booked, desk):
    c, at = clinic, dict(zip(("plano", "frisco"), two(clinic, h)))
    pid = patient(c, h, "Join" + opened[0] + desk[0])
    a, e = today_booking(env, c, h, pid, doctor(env), at[booked]), walk_in(c, h, pid, at[opened])["encounter_id"]
    path = f"/appointments/{a['appointment_id']}/check-in?desk={at[desk]}"
    if booked != desk:
        assert c.post(path, headers=h["frontdesk"]).status_code == 409
        path += "&here=true"
    assert call(c, h, "frontdesk", "POST", path)["joined"]
    assert at_office(env, "encounters", "encounter_id", e) == at_office(env, "appointments", "appointment_id", a["appointment_id"]) == at[desk]


def test_a_dose_that_is_out_keeps_the_visit_where_its_box_lies(env, h, clinic):
    c = clinic
    plano, frisco = two(c, h)
    pid = patient(c, h, "Joindose")
    a, e = today_booking(env, c, h, pid, doctor(env), frisco), walk_in(c, h, pid, plano)["encounter_id"]
    call(c, h, "technician", "POST", f"/encounters/{e}/draws", {"lot_id": lot(c, h, plano)["lot_id"], "eye": "OD"}, 201)
    call(c, h, "frontdesk", "POST", f"/appointments/{a['appointment_id']}/check-in?desk={frisco}")
    assert at_office(env, "encounters", "encounter_id", e) == plano


# ---------- closing an office

def test_closing_waits_for_a_move_that_is_under_way(env, h, clinic):
    c, doc = clinic, doctor(env)
    plano, frisco = two(c, h)
    a = book(c, h, patient(c, h, "Race"), doc, monday(), office_id=plano)
    with psycopg.connect(env["owner"]) as conn, ThreadPoolExecutor(2) as ex:      # the move is held in its middle: the time it gives back is locked
        conn.execute("INSERT INTO freed_times (clinic_id, provider_id, starts_at) SELECT clinic_id, provider_id, starts_at FROM appointments WHERE appointment_id = %s", (a["appointment_id"],))
        move = ex.submit(lambda: c.post(f"/appointments/{a['appointment_id']}/move", headers=h["frontdesk"], json={"starts_at": f"{monday()}T11:00:00Z", "office_id": frisco}))
        time.sleep(1)
        close = ex.submit(lambda: c.post(f"/clinic/offices/{frisco}/close", headers=h["admin"]))
        time.sleep(1)
        conn.rollback()
        assert move.result().status_code == 200 and close.result().status_code == 409 and "1 booked visit" in close.result().text
    # and the other way round: closed a moment ago, and a page that still offers it
    b = book(c, h, patient(c, h, "Racetwo"), doc, monday(), "13:00", office_id=plano)
    call(c, h, "frontdesk", "POST", f"/appointments/{a['appointment_id']}/move", {"starts_at": f"{monday()}T09:00:00Z", "office_id": plano})
    call(c, h, "admin", "POST", f"/clinic/offices/{frisco}/close")
    with psycopg.connect(env["owner"]) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE appointments SET office_id = %s WHERE appointment_id = %s", (frisco, b["appointment_id"]))


def test_not_closed_while_a_dose_from_there_is_out(env, h, clinic):
    c = clinic
    _, frisco = two(c, h)
    e, box = walk_in(c, h, patient(c, h, "Backin"), frisco)["encounter_id"], lot(c, h, frisco, 1)
    d = call(c, h, "technician", "POST", f"/encounters/{e}/draws", {"lot_id": box["lot_id"], "eye": "OD"}, 201)
    r = c.post(f"/encounters/{e}/cancel", headers=h["provider"], json={"reason": "opened by mistake"})
    if r.status_code == 409:
        call(c, h, "provider", "POST", f"/encounters/{e}/cancel", {"reason": "opened by mistake", "seen": r.json()["detail"]["has_content"]})
    r = c.post(f"/clinic/offices/{frisco}/close", headers=h["admin"])
    assert r.status_code == 409 and "1 dose taken out" in r.text
    call(c, h, "technician", "POST", f"/draws/{d['draw_id']}/end", {"how": "wasted"})
    call(c, h, "admin", "POST", f"/clinic/offices/{frisco}/close")


def test_a_doctor_who_was_only_there_has_no_plan_afterwards(env, h, clinic):
    c, doc = clinic, doctor(env)
    two(c, h)
    allen = next(o["office_id"] for o in call(c, h, "admin", "POST", "/clinic/offices", {"name": "Allen"}, 201)["offices"] if o["name"] == "Allen")
    call(c, h, "admin", "PUT", f"/clinic/offices/plan/{doc}", {"days": [None, *[allen] * 5, None], "was": None})
    assert doc not in call(c, h, "admin", "POST", f"/clinic/offices/{allen}/close")["plan"]


# ---------- the drug stock

def test_what_was_misread_of_a_delivery_is_corrected_in_every_office(env, h, clinic):
    """A free sample that is "bought" in the other office would be billed."""
    c = clinic
    plano, frisco = two(c, h)
    a, own = lot(c, h, plano, 5), lot(c, h, frisco, 3)      # Frisco has a delivery of its own as well
    b = call(c, h, "technician", "POST", f"/stock/{a['lot_id']}/send", {"office_id": frisco, "count": 2, "shown": 5})
    r = call(c, h, "technician", "POST", f"/stock/{b['lot_id']}/correct", {"expires_on": LATER, "source": "sample", "lot": "S" + a["lot"]})      # from either side
    assert r["also"] == ["Plano"]
    lots = {x["lot_id"]: x for p in call(c, h, "biller", "GET", "/stock")["products"] for x in p["lots"]}
    assert [(lots[x]["source"], lots[x]["lot"], lots[x]["left"]) for x in (a["lot_id"], b["lot_id"])] == [("sample", "S" + a["lot"], 3), ("sample", "S" + a["lot"], 2)]
    assert (lots[own["lot_id"]]["source"], lots[own["lot_id"]]["lot"]) == ("bought", own["lot"])


def test_two_offices_send_the_same_lot_to_each_other(env, h, clinic):
    c = clinic
    plano, frisco = two(c, h)
    a, b, bad = lot(c, h, plano, 100), None, []
    b = lot(c, h, frisco, 100, a["lot"])

    def go(box, to):
        for _ in range(12):
            left = next(x["left"] for p in c.get("/stock", headers=h["technician"]).json()["products"] for x in p["lots"] if x["lot_id"] == box["lot_id"])
            r = c.post(f"/stock/{box['lot_id']}/send", headers=h["technician"], json={"office_id": to, "count": 1, "shown": left})
            if r.status_code not in (200, 409):
                bad.append(r.text)
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(lambda z: go(*z), [(a, frisco), (b, plano)] * 2))
    assert not bad and sum(p["left"] for p in call(c, h, "biller", "GET", "/stock")["products"]) == 200
