"""A practice with several offices (app/offices.py, migration 090). The faults that harm: a patient sent to the wrong office, a drug out of the wrong refrigerator, and somebody nobody sees because they stand under another office."""
import datetime as dt
import os
import random
import uuid

import psycopg
import pytest

from tests.test_booking import book, holiday, monday, second_doctor
from tests.test_hours import clinic, doctor, patient  # noqa: F401
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.review_util import sign_confirming

LATER = str(dt.date.today() + dt.timedelta(days=300))
OF = ("appointments", "encounters", "freed_times", "drug_lots", "closures")


def wipe(env):
    with psycopg.connect(env["owner"]) as conn:
        conn.execute("SET session_replication_role = replica")      # visits of other tests are closed for good: only here, to begin with one office again
        for t in ("drug_draws", "drug_counts", "drug_lots", "freed_times", "closures", "offices"):
            conn.execute(f"DELETE FROM {t}")
        for t in OF:
            conn.execute(f"UPDATE {t} SET office_id = NULL WHERE office_id IS NOT NULL")
        conn.execute("UPDATE clinics SET office_plan = '{}', hours = NULL")
        conn.execute("UPDATE appointments SET status = 'cancelled' WHERE status = 'scheduled'")


@pytest.fixture(autouse=True)
def one_office(env):
    wipe(env)
    yield
    wipe(env)


def call(c, h, who, method, path, body=None, code=200):
    r = c.request(method, path, headers=h[who], json=body)
    assert r.status_code == code, (path, r.status_code, r.text)
    return r.json()


def two(c, h, doc=None, plan=None):
    """Plano (so far) and Frisco. plan: the doctor is in Plano from Monday to Wednesday and in Frisco on Thursday and Friday."""
    x = call(c, h, "admin", "POST", "/clinic/offices", {"name": "Frisco", "present": "Plano", "phone": "972-555-0100", "address_line": "1 Example Rd", "city": "Frisco", "state": "TX", "zip": "75034"}, 201)
    of = {o["name"]: o["office_id"] for o in x["offices"]}
    if doc:
        call(c, h, "admin", "PUT", f"/clinic/offices/plan/{doc}", {"days": [None, of["Plano"], of["Plano"], of["Plano"], of["Frisco"], of["Frisco"], None], "was": None})
    return of["Plano"], of["Frisco"]


def lot(c, h, office, count=5, number=None):
    return call(c, h, "technician", "POST", "/stock/receive", {"product": "aflibercept (Eylea)", "lot": number or "7" + str(uuid.uuid4().int)[:7], "expires_on": LATER, "count": count, "source": "bought", "office_id": office}, 201)


def at_office(env, table, key, id_):
    return str(owner_rows(env, f"SELECT office_id FROM {table} WHERE {key} = %s", id_)[0]["office_id"])


def walk_in(c, h, pid, office=None, code=201, who="provider"):
    return call(c, h, who, "POST", "/encounters", {"patient_id": pid, **({"office_id": office} if office else {})}, code)


def test_a_clinic_with_one_office_sees_nothing_of_it(env, h, clinic):
    c, doc = clinic, doctor(env)
    assert call(c, h, "frontdesk", "GET", "/clinic/offices") == {"offices": [], "plan": {}}
    a = book(c, h, patient(c, h, "Solo"), doc, monday())
    assert a["office_id"] is None and not a.get("unusual")
    assert call(c, h, "provider", "GET", f"/encounters/{walk_in(c, h, patient(c, h, 'Walk'))['encounter_id']}")["office_id"] is None
    assert call(c, h, "technician", "POST", "/stock/receive", {"product": "Vabysmo", "lot": "77123", "expires_on": LATER, "count": 1, "source": "bought"}, 201)["left"] == 1
    assert call(c, h, "biller", "GET", "/stock")["products"][0]["office"] is None


def test_the_second_office_takes_nothing_away(env, h, clinic):
    """Whatever is booked, open or on the shelf when the second office comes is where everything was so far."""
    c, doc = clinic, doctor(env)
    a, e = book(c, h, patient(c, h, "Before"), doc, monday()), walk_in(c, h, patient(c, h, "Sitting"))
    box = call(c, h, "technician", "POST", "/stock/receive", {"product": "Vabysmo", "lot": "77124", "expires_on": LATER, "count": 2, "source": "bought"}, 201)
    assert "name" in c.post("/clinic/offices", headers=h["admin"], json={"name": "Frisco"}).text      # the first one needs a name, too
    plano, frisco = two(c, h)
    assert at_office(env, "appointments", "appointment_id", a["appointment_id"]) == at_office(env, "encounters", "encounter_id", e["encounter_id"]) == at_office(env, "drug_lots", "lot_id", box["lot_id"]) == plano
    assert c.post("/clinic/offices", headers=h["admin"], json={"name": "frisco"}).status_code == 409
    for who in ("frontdesk", "technician", "provider", "biller"):
        assert c.post("/clinic/offices", headers=h[who], json={"name": "Allen"}).status_code == 403


def test_the_office_of_a_booking_is_said_or_planned_never_guessed(env, h, clinic):
    c, doc = clinic, doctor(env)
    plano, frisco = two(c, h)
    pid, mon = patient(c, h, "Where"), monday()
    r = c.post("/appointments?confirm_second=true", headers=h["frontdesk"], json={"patient_id": pid, "provider_id": doc, "starts_at": f"{mon}T09:00:00Z"})
    assert r.status_code == 422 and "Choose the office" in r.text
    assert c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).status_code == 422
    with psycopg.connect(env["owner"]) as conn, pytest.raises(psycopg.errors.CheckViolation):      # and no other way around it
        conn.execute("INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at) SELECT clinic_id, patient_id, %s, now() + interval '9 days' FROM patients WHERE patient_id = %s", (doc, pid))
    call(c, h, "admin", "PUT", f"/clinic/offices/plan/{doc}", {"days": [None, plano, plano, plano, frisco, frisco, None], "was": None})
    assert book(c, h, pid, doc, mon)["office_id"] == plano
    assert book(c, h, pid, doc, mon + dt.timedelta(days=3))["office_id"] == frisco
    other = book(c, h, pid, doc, mon, "11:00", office_id=frisco)      # said: it counts, and whoever books hears that it is unusual
    assert other["office_id"] == frisco and "Plano" in str(other["unusual"])
    assert c.put(f"/clinic/offices/plan/{doc}", headers=h["admin"], json={"days": None, "was": None}).status_code == 409      # another administrator's plan is not written over


def test_a_moved_booking_says_that_the_place_changes(env, h, clinic):
    c, doc, mon = clinic, doctor(env), monday()
    plano, frisco = two(c, h, doc)
    a = book(c, h, patient(c, h, "Moved"), doc, mon)
    r = call(c, h, "frontdesk", "POST", f"/appointments/{a['appointment_id']}/move", {"starts_at": f"{mon + dt.timedelta(days=3)}T09:00:00Z"})
    assert r["office_id"] == frisco and "Plano" in str(r["other_office"])
    r = call(c, h, "frontdesk", "POST", f"/appointments/{a['appointment_id']}/move", {"starts_at": f"{mon + dt.timedelta(days=4)}T10:00:00Z"})
    assert r["office_id"] == frisco and not r.get("other_office")


def test_a_visit_ordered_by_the_doctor_is_booked_where_they_are(env, h, clinic):
    c, doc = clinic, doctor(env)
    plano, frisco = two(c, h, doc)
    pid = patient(c, h, "Return")
    e = walk_in(c, h, pid, frisco)
    n = call(c, h, "provider", "POST", f"/encounters/{e['encounter_id']}/process", {"transcript": "Lens OS 2+ NS. Cornea OD clear. Assessment: cataract OS. Plan: return 4 weeks."})
    assert sign_confirming(c, h["provider"], e["encounter_id"], {k: n[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")}).status_code == 200
    rec = next(r for r in call(c, h, "frontdesk", "GET", "/recalls") if r["patient_id"] == pid)
    thu = monday(4) + dt.timedelta(days=3)
    a = call(c, h, "frontdesk", "POST", f"/recalls/{rec['recall_id']}/schedule", {"starts_at": f"{thu}T09:00:00Z", "provider_id": doc}, 201)
    assert at_office(env, "appointments", "appointment_id", a["appointment_id"]) == frisco


def today_booking(env, c, h, pid, doc, office):
    """A booking of today: nobody can book one in the past, so its time is set here."""
    a = book(c, h, pid, doc, monday(), office_id=office)
    owner_rows(env, "UPDATE appointments SET starts_at = now() WHERE appointment_id = %s RETURNING 1", a["appointment_id"])
    return a


def test_who_comes_to_the_wrong_office_is_asked_about(env, h, clinic):
    c, doc = clinic, doctor(env)
    plano, frisco = two(c, h)
    a = today_booking(env, c, h, patient(c, h, "Wrong"), doc, frisco)
    path = f"/appointments/{a['appointment_id']}/check-in"
    r = c.post(f"{path}?desk={plano}", headers=h["frontdesk"])
    assert r.status_code == 409 and r.json()["detail"]["booked_at"] == "Frisco" and r.json()["detail"]["desk_at"] == "Plano"
    assert owner_rows(env, "SELECT status, encounter_id FROM appointments WHERE appointment_id = %s", a["appointment_id"])[0] == {"status": "scheduled", "encounter_id": None}
    eid = call(c, h, "frontdesk", "POST", f"{path}?desk={plano}&here=true")["encounter"]["encounter_id"]
    assert at_office(env, "encounters", "encounter_id", eid) == at_office(env, "appointments", "appointment_id", a["appointment_id"]) == plano
    b = today_booking(env, c, h, patient(c, h, "Right"), doc, frisco)
    eid = call(c, h, "frontdesk", "POST", f"/appointments/{b['appointment_id']}/check-in?desk={frisco}")["encounter"]["encounter_id"]
    assert at_office(env, "encounters", "encounter_id", eid) == frisco


def test_a_visit_goes_to_the_office_it_is_in(env, h, clinic):
    c = clinic
    plano, frisco = two(c, h)
    e, box = walk_in(c, h, patient(c, h, "Sits"), plano), lot(c, h, plano)
    path = f"/encounters/{e['encounter_id']}/office"
    d = call(c, h, "technician", "POST", f"/encounters/{e['encounter_id']}/draws", {"lot_id": box["lot_id"], "eye": "OD"}, 201)
    assert "put it back" in call(c, h, "technician", "POST", path, {"office_id": frisco, "was": plano}, 409)["detail"]
    call(c, h, "technician", "POST", f"/draws/{d['draw_id']}/end", {"how": "back"})
    assert call(c, h, "technician", "POST", path, {"office_id": frisco, "was": plano})["office"] == "Frisco"
    assert "Frisco" in call(c, h, "frontdesk", "POST", path, {"office_id": plano, "was": plano}, 409)["detail"]      # an older page
    call(c, h, "provider", "POST", f"/encounters/{e['encounter_id']}/cancel", {"reason": "opened by mistake"})
    call(c, h, "frontdesk", "POST", path, {"office_id": plano, "was": frisco}, 409)
    assert c.post(path, headers=h["biller"], json={"office_id": plano, "was": frisco}).status_code == 403


def test_a_drug_comes_out_of_the_refrigerator_of_this_office(env, h, clinic):
    c = clinic
    plano, frisco = two(c, h)
    assert c.post("/stock/receive", headers=h["technician"], json={"product": "Eylea", "lot": "123", "expires_on": LATER, "count": 1, "source": "bought"}).status_code == 422      # whose shelf?
    here, there = lot(c, h, plano, 3, "555"), lot(c, h, frisco, 2, "555")      # the same lot in two refrigerators
    assert here["lot_id"] != there["lot_id"]
    e = walk_in(c, h, patient(c, h, "Shot"), frisco)["encounter_id"]
    assert "Plano" in call(c, h, "technician", "POST", f"/encounters/{e}/draws", {"lot_id": here["lot_id"], "eye": "OS"}, 409)["detail"]
    call(c, h, "technician", "POST", f"/encounters/{e}/draws", {"lot_id": there["lot_id"], "eye": "OS"}, 201)
    left = lambda: {p["office"]: p["left"] for p in call(c, h, "biller", "GET", "/stock")["products"]}
    assert left() == {"Plano": 3, "Frisco": 1}
    send = f"/stock/{here['lot_id']}/send"
    call(c, h, "technician", "POST", send, {"office_id": frisco, "count": 2, "shown": 5}, 409)
    call(c, h, "technician", "POST", send, {"office_id": frisco, "count": 4, "shown": 3}, 409)
    assert call(c, h, "technician", "POST", send, {"office_id": frisco, "count": 2, "shown": 3})["lot_id"] == there["lot_id"]
    assert left() == {"Plano": 1, "Frisco": 3}


def test_nobody_is_left_out_of_a_list_because_of_the_office(env, h, clinic):
    """The server's lists name the office and narrow nothing: a call, an urgent pressure or an unsigned visit at the other office stands on them."""
    c, doc = clinic, doctor(env)
    plano, frisco = two(c, h)
    pids = {o: patient(c, h, n) for o, n in ((plano, "Inplano"), (frisco, "Infrisco"))}
    visits = {o: walk_in(c, h, p, o)["encounter_id"] for o, p in pids.items()}
    for e in visits.values():
        assert c.put(f"/encounters/{e}/findings", headers=h["technician"], json={"iop_od": 48}).status_code == 200
    calls = [call(c, h, "frontdesk", "POST", f"/patients/{p}/calls", {"call_id": str(uuid.uuid4()), "said": "right eye very painful since last night"}, 201)["call_id"] for p in pids.values()]
    for who in ("technician", "provider"):
        rows = {x["encounter_id"]: x for x in call(c, h, who, "GET", "/encounters")}
        assert all(rows[e]["office_id"] == o and rows[e]["urgent"] for o, e in visits.items()), who
    assert set(calls) <= {x["call_id"] for x in call(c, h, "provider", "GET", "/calls")}
    booked = [book(c, h, p, doc, monday(), t, office_id=o)["appointment_id"] for (o, p), t in zip(pids.items(), ("09:00", "13:00"))]
    assert set(booked) <= {a["appointment_id"] for a in call(c, h, "frontdesk", "GET", f"/appointments?day={monday()}")}


def test_an_office_that_is_closed_on_a_day(env, h, clinic):
    c, doc, mon = clinic, doctor(env), monday()
    plano, frisco = two(c, h)
    a, b = book(c, h, patient(c, h, "Shutone"), doc, mon, office_id=plano), book(c, h, patient(c, h, "Opentwo"), doc, mon, "11:00", office_id=frisco)
    call(c, h, "admin", "POST", "/clinic/closures", [{"from_day": str(mon), "office_id": plano}], 201)
    rows = {x["appointment_id"]: x for x in call(c, h, "frontdesk", "GET", "/appointments/to-move")}
    assert a["appointment_id"] in rows and rows[a["appointment_id"]]["office"] == "Plano" and b["appointment_id"] not in rows
    call(c, h, "admin", "PUT", f"/clinic/offices/{frisco}/hours", {"hours": {"days": [None, ["13:00", "17:00"], *[["09:00", "17:00"]] * 4, None]}, "was": None})
    assert b["appointment_id"] in {x["appointment_id"] for x in call(c, h, "frontdesk", "GET", "/appointments/to-move")}


def test_an_office_is_given_up_only_when_nobody_is_there(env, h, clinic):
    c, doc = clinic, doctor(env)
    plano, frisco = two(c, h, doc)
    a, box = book(c, h, patient(c, h, "Still"), doc, monday(), office_id=frisco), lot(c, h, frisco, 1)
    said = call(c, h, "admin", "POST", f"/clinic/offices/{frisco}/close", code=409)["detail"]
    assert "1 booked visit" in said and "1 dose" in said
    call(c, h, "frontdesk", "POST", f"/appointments/{a['appointment_id']}/status", {"status": "cancelled"})
    call(c, h, "technician", "POST", f"/stock/{box['lot_id']}/send", {"office_id": plano, "count": 1, "shown": 1})
    assert [o["name"] for o in call(c, h, "admin", "POST", f"/clinic/offices/{frisco}/close")["offices"]] == ["Plano"]
    assert book(c, h, patient(c, h, "After"), doc, monday(), "15:00")["office_id"] == plano      # one again: nobody has to say it
    assert c.post("/appointments?confirm_second=true", headers=h["frontdesk"], json={"patient_id": patient(c, h, "Gone"), "provider_id": doc, "starts_at": f"{monday()}T16:00:00Z", "office_id": frisco}).status_code in (409, 422)


def test_any_order_of_steps_keeps_everybody_and_every_dose_in_their_office(env, h, clinic):
    """Random days in two offices against a list kept beside them: where each booking and visit is, and how many doses each refrigerator holds."""
    c, doc, doc2, rnd = clinic, doctor(env), second_doctor(env), random.Random(int(os.environ.get("SEED", "22")))
    plano, frisco = two(c, h, doc)
    name = {plano: "Plano", frisco: "Frisco"}
    days = [d for n in range(40) if (d := monday() + dt.timedelta(days=n)).weekday() < 5 and not holiday(d)]
    planned = lambda d: plano if d.weekday() < 3 else frisco
    booked, visits, out, boxes = {}, {}, {}, {o: lot(c, h, o, 20, "900") for o in name}
    left = {o: 20 for o in name}
    pids = [patient(c, h, f"Any{chr(97 + n)}") for n in range(8)]
    for step in range(int(os.environ.get("OFFICE_N", "90"))):
        what, o = rnd.choice(["book", "book", "move", "visit", "send", "draw", "draw", "back", "goes"]), rnd.choice([plano, frisco])
        if what == "book":
            d, who, said = rnd.choice(days), rnd.choice([doc, doc2]), rnd.choice([None, o])
            r = c.post("/appointments?confirm_second=true", headers=h["frontdesk"], json={"patient_id": rnd.choice(pids), "provider_id": who, "starts_at": f"{d}T{rnd.randint(9, 16):02d}:{rnd.randint(0, 59):02d}:00Z", **({"office_id": said} if said else {})})
            assert r.status_code == (422 if who == doc2 and not said else 201), r.text
            if r.status_code == 201:
                booked[r.json()["appointment_id"]] = said or planned(d)
        elif what == "move" and booked:
            a, d = rnd.choice(list(booked)), rnd.choice(days)
            r = call(c, h, "frontdesk", "POST", f"/appointments/{a}/move", {"starts_at": f"{d}T{rnd.randint(9, 16):02d}:{rnd.randint(0, 59):02d}:00Z", "office_id": o})
            assert bool(r.get("other_office")) == (booked[a] != o)
            booked[a] = o
        elif what == "visit" and len(visits) < len(pids):
            visits[walk_in(c, h, pids[len(visits)], o)["encounter_id"]] = o
        elif what == "send":
            other, n = frisco if o == plano else plano, rnd.randint(1, 6)
            r = c.post(f"/stock/{boxes[o]['lot_id']}/send", headers=h["technician"], json={"office_id": other, "count": n, "shown": left[o]})
            assert r.status_code == (200 if n <= left[o] else 409), r.text
            if n <= left[o]:
                left[o], left[other] = left[o] - n, left[other] + n
        elif what == "draw" and visits:
            e, eye = rnd.choice(list(visits)), rnd.choice(["OD", "OS"])
            twice = any(x[0] == e and x[1] == eye for x in out.values())
            r = c.post(f"/encounters/{e}/draws", headers=h["technician"], json={"lot_id": boxes[o]["lot_id"], "eye": eye})
            assert r.status_code == (201 if visits[e] == o and not twice else 409), r.text
            if r.status_code == 201:
                out[r.json()["draw_id"]] = (e, eye, o)
                left[o] -= 1
        elif what == "back" and out:
            d = rnd.choice(list(out))
            call(c, h, "technician", "POST", f"/draws/{d}/end", {"how": "back"})
            left[out.pop(d)[2]] += 1
        elif what == "goes" and visits:
            e = rnd.choice(list(visits))
            r = c.post(f"/encounters/{e}/office", headers=h["frontdesk"], json={"office_id": o, "was": visits[e]})
            assert r.status_code == (409 if visits[e] != o and any(x[0] == e for x in out.values()) else 200), r.text
            if r.status_code == 200:
                visits[e] = o
    assert {k: at_office(env, "appointments", "appointment_id", k) for k in booked} == booked
    assert {k: at_office(env, "encounters", "encounter_id", k) for k in visits} == visits
    assert {p["office"]: p["left"] for p in call(c, h, "biller", "GET", "/stock")["products"]} == {name[o]: n for o, n in left.items()}
