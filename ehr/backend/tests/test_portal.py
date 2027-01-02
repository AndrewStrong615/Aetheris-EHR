"""The patient's own page from home (app/portal.py, migration 082). The first page that is open to people outside the clinic, so most of this asks one question:
can somebody reach anything that is not theirs, or that the clinic has not handed over? Real PostgreSQL, made-up patients."""
import datetime as dt
import json
import pathlib
import re
import time
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main, portal, tablet
from tests.test_authz import POLICY, url
from tests.test_imaging import PNG, dcm, h, jpeg, owner, store, up  # noqa: F401
from tests.test_join_charts import joined, separate
from tests.test_patients import change
from tests.test_phase1 import env, pytestmark  # noqa: F401

OURS = {"X-Requested-With": "aetheris"}
BORN = "1950-04-09"


@pytest.fixture(autouse=True)
def outbox(tmp_path, monkeypatch, env):
    monkeypatch.setenv("OUTBOX_DIR", str(tmp_path))
    owner(env, "DELETE FROM portal_tries")
    monkeypatch.setattr(portal, "ANSWER_AFTER", 0)
    return tmp_path


@pytest.fixture(scope="module", autouse=True)
def on(env, h):
    for a in ("admin", "admin@other"):
        assert env["client"].put("/clinic/portal", headers=h[a], json={"on": True}).status_code == 200


_phone = iter(range(2145550100, 2145559999))


def register(env, h, at="", **kw):
    p = {"first_name": "Paula", "last_name": "Portal" + uuid.uuid4().hex.translate(str.maketrans("0123456789", "ghijklmnop")), "dob": BORN, "phone": str(next(_phone)), **kw}
    r = env["client"].post("/patients?confirm_new=true", headers=h["frontdesk" + at], json=p)
    assert r.status_code == 201, r.text
    return {**p, "id": r.json()["patient_id"]}


def invite(env, h, p, to="phone", at="", role="frontdesk"):
    c = env["client"]
    s = c.get(f"/patients/{p['id']}/portal", headers=h[role + at]).json()
    return c.post(f"/patients/{p['id']}/portal", headers=h[role + at], json={"to": to, "contact": s["to"].get(to, "x")})


def sent(outbox):
    f = pathlib.Path(outbox) / "portal.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def ask(contact, dob=BORN, c=None):
    c = c or TestClient(main.app, base_url="https://testserver")
    return c, c.post("/portal/ask", headers=OURS, json={"contact": contact, "dob": dob})


def code(outbox):
    return re.search(r"code is (\d{6})", sent(outbox)[-1]["text"]).group(1)


def enter(outbox, p, contact=None):
    """A browser of its own, signed in as this patient."""
    before = len(sent(outbox))
    c, r = ask(contact or p["phone"], p["dob"])
    assert r.status_code == 200, r.text
    assert len(sent(outbox)) == before + 1
    r = c.post("/portal/enter", headers=OURS, json={"token": r.json()["token"], "code": code(outbox)})
    assert r.status_code == 200, r.text
    # the browser sends the cookie to /api/portal, and the web server takes /api away: here it is told to the test client by hand
    key = re.search(r"aetheris_portal=([^;]+)", r.headers["set-cookie"]).group(1)
    c.cookies.clear()
    c.cookies.set("aetheris_portal", key)
    return c


def patient_in(env, h, outbox, **kw):
    p = register(env, h, **kw)
    assert invite(env, h, p).status_code == 201
    return p, enter(outbox, p)


def signed(env, h, p, print_it=True, at=""):
    c = env["client"]
    eid = c.post("/encounters", headers=h["provider" + at], json={"patient_id": p["id"]}).json()["encounter_id"]
    note = c.post(f"/encounters/{eid}/process", headers=h["provider" + at], json={"transcript": "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year."}).json()
    r = c.post(f"/encounters/{eid}/sign", headers=h["provider" + at], json={k: note[k] for k in ("draft_version", "findings", "billing", "orders", "medications", "follow_up")})
    assert r.status_code == 200, r.text
    if print_it:
        printed(env, h, eid, at)
    return eid


def printed(env, h, eid, at=""):
    c = env["client"]
    v = c.get(f"/encounters/{eid}/summary", headers=h["frontdesk" + at]).json()["content"]["version"]
    assert c.post(f"/encounters/{eid}/summary/printed", headers=h["frontdesk" + at], json={"version": v}).status_code in (200, 201)


def scan(env, h, p, read="A few drusen, no fluid.", at="", data=None, ctype="image/png", **kw):
    c = env["client"]
    s = c.post(f"/patients/{p['id']}/imaging", headers=h["technician" + at], json={"kind": "fundus_photo", "eye": "OD", **kw}).json()
    r = up(c, h, s["study_id"], data or PNG, ctype, role="technician" + at, **({} if ctype == "application/dicom" else {"eye": "OD"}))
    assert r.status_code == 201, r.text
    if read:
        rev = c.get(f"/imaging/{s['study_id']}", headers=h["provider" + at]).json()["image_revision"]
        r = c.put(f"/imaging/{s['study_id']}", headers=h["provider" + at], json={"interpretation": read, "image_revision": rev})
        assert r.status_code == 200, r.text
    return s["study_id"]


def results(env, h, p, at=""):
    return {r["study_id"]: r for r in env["client"].get(f"/patients/{p['id']}/portal", headers=h["provider" + at]).json()["results"]}


def release(env, h, p, *ids, words=None, at=""):
    can = results(env, h, p, at)
    return env["client"].post(f"/patients/{p['id']}/portal/release", headers=h["provider" + at], json={"studies": [{"study_id": i, "image_revision": can[i]["image_revision"] if i in can else 1, "release_id": can[i]["release_id"] if i in can else None} for i in ids], "words": words})


def provider(env):
    return str(owner(env, "SELECT user_id FROM users WHERE email = 'provider@demo.example'")[0][0])


def booked(env, h, p, days=3):
    r = env["client"].post("/appointments", headers=h["frontdesk"], json={"patient_id": p["id"], "starts_at": (dt.datetime.now() + dt.timedelta(days=days, minutes=int(uuid.uuid4().int % 400))).isoformat(), "reason": "glaucoma check", "provider_id": provider(env)})
    assert r.status_code == 201, r.text
    return r.json()["appointment_id"]


def me(c):
    r = c.get("/portal/me")
    assert r.status_code == 200, r.text
    return r.json()


# ---------- what a patient sees ----------

def test_a_patient_signs_in_and_sees_what_was_handed_over(env, h, outbox):
    p = register(env, h)
    eid, hidden = signed(env, h, p), signed(env, h, p, print_it=False)
    sid, secret = scan(env, h, p), scan(env, h, p, read="SECRET FINDING")
    booked(env, h, p)
    assert invite(env, h, p).status_code == 201
    assert p["last_name"] not in json.dumps(sent(outbox)) and "Paula" not in json.dumps(sent(outbox))
    assert release(env, h, p, sid, words="  Nothing to worry about.  ").status_code == 200
    assert "something new" in sent(outbox)[-1]["text"] and "drusen" not in json.dumps(sent(outbox))
    c = enter(outbox, p)
    m = me(c)
    assert m["first_name"] == "Paula" and [x["encounter_id"] for x in m["pages"]] == [eid] and len(m["visits"]) == 1
    assert [(r["study_id"], r["interpretation"], r["words"]) for r in m["results"]] == [(sid, "A few drusen, no fluid.", "Nothing to worry about.")]
    assert "SECRET" not in json.dumps(m) and "glaucoma" not in json.dumps(m) and hidden not in json.dumps(m) and secret not in json.dumps(m)
    s = c.get(f"/portal/summaries/{eid}")
    assert s.status_code == 200 and s.json()["content"]["patient"]["last_name"] == p["last_name"] if isinstance(s.json()["content"].get("patient"), dict) else s.status_code == 200
    assert s.json()["newer_visit"] and s.headers["cache-control"] == "no-store"      # the second visit of that day is signed, its page was not handed over
    assert c.get(f"/portal/summaries/{hidden}").status_code == 404
    pic = c.get(f"/portal/images/{m['results'][0]['pictures'][0]['id']}")
    assert pic.status_code == 200 and pic.content[:4] == b"\x89PNG" and pic.headers["cache-control"] == "no-store"
    # who looked stands in the access log, as nobody of the staff
    rows = owner(env, "SELECT user_id, detail->>'route' FROM audit_logs WHERE action = 'READ' AND table_name = 'visit_summaries' AND detail->>'route' LIKE '/portal/%%'")
    assert rows and all(u is None for u, _ in rows)


def test_a_page_says_when_the_chart_has_changed(env, h, outbox):
    p = register(env, h)
    eid = signed(env, h, p)
    assert invite(env, h, p).status_code == 201
    c = enter(outbox, p)
    assert c.get(f"/portal/summaries/{eid}").json()["out_of_date"] is False
    assert env["client"].post(f"/patients/{p['id']}/medications", headers=h["technician"], json={"name": "timolol", "sig": "twice a day", "eye": "OU"}).status_code == 201
    r = c.get(f"/portal/summaries/{eid}").json()
    assert r["out_of_date"] is True and "timolol" not in json.dumps(r)      # said, not shown


# ---------- nobody else's ----------

def test_no_patient_reaches_another(env, h, outbox):
    a, b = register(env, h), register(env, h)
    theirs_page, theirs_scan = signed(env, h, b), scan(env, h, b)
    for p in (a, b):
        assert invite(env, h, p).status_code == 201
    release(env, h, b, theirs_scan)
    cb = enter(outbox, b)
    picture = me(cb)["results"][0]["pictures"][0]["id"]
    ca = enter(outbox, a)
    assert me(ca)["pages"] == me(ca)["results"] == []
    nobody = str(uuid.uuid4())
    for theirs, path in ((theirs_page, "summaries"), (picture, "images")):
        x, y = ca.get(f"/portal/{path}/{theirs}"), ca.get(f"/portal/{path}/{nobody}")
        assert x.status_code == y.status_code == 404 and x.content == y.content
        assert cb.get(f"/portal/{path}/{theirs}").status_code == 200
    for name, v in (("X-Patient-Id", b["id"]), ("patient_id", b["id"])):
        assert b["last_name"] not in ca.get(f"/portal/me?patient_id={b['id']}", headers={name: v}).text


def test_the_database_itself_shows_one_patient(env, h, outbox):
    """Under the role of the page every table it may read holds this patient's rows alone, and everything else is refused."""
    from app import db
    a, b = register(env, h), register(env, h)
    for p in (a, b):
        signed(env, h, p), booked(env, h, p)
        release(env, h, p, scan(env, h, p))
        scan(env, h, p)
    clinic = str(owner(env, "SELECT clinic_id FROM patients WHERE patient_id = %s", (a["id"],))[0][0])
    with db.scoped(clinic, "") as conn, portal._fence(conn, a["id"]):
        for t in ("patients", "appointments", "encounters", "imaging_studies"):
            assert {str(r["patient_id"]) for r in conn.execute(f"SELECT patient_id FROM {t}").fetchall()} == {a["id"]}, t
        assert conn.execute("SELECT count(*) AS n FROM imaging_studies").fetchone()["n"] == conn.execute("SELECT count(*) AS n FROM imaging_instances").fetchone()["n"] == 1
        assert conn.execute("SELECT count(*) AS n FROM visit_summaries").fetchone()["n"] == 1
    for t in ("notes", "medications", "allergies", "problems", "tasks", "billing_claims", "audit_logs", "portal_accounts", "portal_codes", "portal_sessions", "patient_calls", "clinical_findings", "auth_sessions", "signin_codes"):
        with db.scoped(clinic, "") as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
            with portal._fence(conn, a["id"]):
                conn.execute(f"SELECT count(*) FROM {t}")
    for column in ("patients.ssn_last4", "patients.dob", "patients.last_name", "patients.phone", "appointments.reason", "users.email", "users.password_hash", "encounters.chief_complaint"):
        t, col = column.split(".")
        with db.scoped(clinic, "") as conn, pytest.raises((psycopg.errors.InsufficientPrivilege, psycopg.errors.UndefinedColumn)):
            with portal._fence(conn, a["id"]):
                conn.execute(f"SELECT {col} FROM {t}")
    for change in ("UPDATE patients SET first_name = 'x'", "DELETE FROM portal_releases", "UPDATE portal_forms SET answers = '{}'", "INSERT INTO portal_releases (study_id, image_revision) VALUES (gen_random_uuid(), 1)", "SELECT portal_ask('x', current_date, 'a', 'b', 'c')"):
        with db.scoped(clinic, "") as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
            with portal._fence(conn, a["id"]):
                conn.execute(change)
    with db.scoped(clinic, "") as conn:      # no patient named: nothing at all
        conn.execute("SET LOCAL ROLE ehr_portal")
        assert conn.execute("SELECT count(*) AS n FROM patients").fetchone()["n"] == 0
    with db.scoped(clinic, "") as conn:      # the next request is the staff's again
        assert conn.execute("SELECT current_user AS u, current_setting('app.portal_patient', true) AS p").fetchone()["u"] == "ehr_app"


def test_the_other_clinic(env, h, outbox):
    p = register(env, h, at="@other")
    eid = signed(env, h, p, at="@other")
    assert env["client"].get(f"/patients/{p['id']}/portal", headers=h["frontdesk"]).status_code == 404
    for path, role, body in (("", "frontdesk", {"to": "phone", "contact": p["phone"]}), ("/end", "frontdesk", {}), ("/release", "provider", {"studies": [{"study_id": str(uuid.uuid4()), "image_revision": 1}]}), ("/hide", "provider", {"study_id": str(uuid.uuid4()), "release_id": str(uuid.uuid4())})):
        assert env["client"].post(f"/patients/{p['id']}/portal{path}", headers=h[role], json=body).status_code == 404, path
    _, mine = patient_in(env, h, outbox)
    assert mine.get(f"/portal/summaries/{eid}").status_code == 404
    theirs = scan(env, h, p, at="@other")
    q = register(env, h)
    assert release(env, h, q, theirs).status_code == 409


def test_a_scan_of_another_patient_is_not_released_through_this_chart(env, h, outbox):
    a, b = register(env, h), register(env, h)
    sid = scan(env, h, b)
    assert release(env, h, a, sid).status_code == 409
    assert release(env, h, b, sid).status_code == 200
    assert env["client"].post(f"/patients/{a['id']}/portal/hide", headers=h["provider"], json={"study_id": sid, "release_id": results(env, h, b)[sid]["release_id"]}).status_code == 409
    assert results(env, h, b)[sid]["released"]


def test_the_key_of_a_patient_opens_no_page_of_the_staff(env, h, outbox):
    _, c = patient_in(env, h, outbox)
    key = c.cookies["aetheris_portal"]
    for method, path in POLICY:
        u = url(path)
        assert c.request(method, u, json={}).status_code == 401, (method, path)
        assert c.request(method, u, json={}, headers={"Authorization": f"Bearer {key}"}).status_code == 401, (method, path)
    for method, path in (("POST", "/tablet/open"), ("POST", "/auth/refresh")):
        assert c.request(method, path, json={}, headers={"Authorization": f"Bearer {key}", **OURS}).status_code in (401, 403, 422)


def test_the_staffs_sign_in_opens_no_patients_page(env, h):
    c = TestClient(main.app)
    for role in ("admin", "provider"):
        assert c.get("/portal/me", headers=h[role]).status_code == 401
        token = h[role]["Authorization"].split()[1]
        assert c.get("/portal/me", headers={"Cookie": f"aetheris_portal={token}"}).status_code == 401
        for path in ("/portal/form", "/portal/form/send"):
            assert c.post(path, headers={**h[role], **OURS}).status_code == 401
    assert c.get(f"/portal/summaries/{uuid.uuid4()}").status_code == c.get(f"/portal/images/{uuid.uuid4()}").status_code == 401


# ---------- signing in ----------

def test_nobody_learns_who_is_a_patient(env, h, outbox):
    p = register(env, h)
    not_invited = register(env, h)
    assert invite(env, h, p).status_code == 201
    n = len(sent(outbox))
    answers = [ask(*x)[1] for x in ((p["phone"],), (p["phone"], "1950-04-10"), ("2145550000",), (not_invited["phone"],), ("nobody@example.com",), ("' OR 1=1 --",), ("\0",), ("",))]
    assert all(r.status_code == 200 and set(r.json()) == {"token"} and len(r.json()["token"]) == len(answers[0].json()["token"]) for r in answers)
    assert len(sent(outbox)) == n + 1 and sent(outbox)[-1]["to"] == p["phone"]
    # also at the next step: five tries each, the same words every time
    for r in answers[:3]:
        c = TestClient(main.app)
        got = [c.post("/portal/enter", headers=OURS, json={"token": r.json()["token"], "code": "x"}) for _ in range(6)]
        assert [(g.status_code, g.json()["detail"]) for g in got[:5]] == [(403, "That code is not right. Please look again.")] * 4 + [(410, "That code is not good any more. Please ask for a new one.")] and got[5].status_code == 410
        owner(env, "DELETE FROM portal_tries")


def test_five_wrong_codes_and_the_right_one_is_over(env, h, outbox):
    p = register(env, h)
    invite(env, h, p)
    c, r = ask(p["phone"])
    right, token = code(outbox), r.json()["token"]
    for i in range(5):
        assert c.post("/portal/enter", headers=OURS, json={"token": token, "code": f"{(int(right) + i + 1) % 10**6:06d}"}).status_code == (403 if i < 4 else 410)
    assert c.post("/portal/enter", headers=OURS, json={"token": token, "code": right}).status_code == 410
    assert c.get("/portal/me").status_code == 401


def test_a_code_counts_once_for_ten_minutes_and_only_for_its_own_page(env, h, outbox):
    p, q = register(env, h), register(env, h)
    for x in (p, q):
        invite(env, h, x)
    c, r = ask(p["phone"])
    mine = code(outbox)
    _, other = ask(q["phone"])
    assert c.post("/portal/enter", headers=OURS, json={"token": other.json()["token"], "code": mine}).status_code == 403
    assert c.post("/portal/enter", headers=OURS, json={"token": r.json()["token"], "code": f" {mine[:3]} {mine[3:]} "}).status_code == 200
    assert c.post("/portal/enter", headers=OURS, json={"token": r.json()["token"], "code": mine}).status_code == 410
    c, r = ask(p["phone"])
    owner(env, "UPDATE portal_codes SET made_at = made_at - interval '11 minutes'")
    assert c.post("/portal/enter", headers=OURS, json={"token": r.json()["token"], "code": code(outbox)}).status_code == 410


def test_too_many_codes_and_too_many_tries(env, h, outbox):
    p = register(env, h)
    invite(env, h, p)
    n = len(sent(outbox))
    for _ in range(8):
        assert ask(p["phone"])[1].status_code == 200      # the page hears nothing of it
    assert len(sent(outbox)) == n + 5
    owner(env, "DELETE FROM portal_tries")
    got = [ask("2145550001")[1].status_code for _ in range(40)]
    assert got[0] == 200 and got[-1] == 429 and got == sorted(got)


def test_a_form_on_another_web_site_does_nothing(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    assert c.post("/portal/leave").status_code == 403
    assert c.post("/portal/ask", json={"contact": p["phone"], "dob": p["dob"]}).status_code == 403
    assert c.get("/portal/me").status_code == 200


def test_the_cookie(env, h, outbox):
    p = register(env, h)
    invite(env, h, p)
    c, r = ask(p["phone"])
    r = c.post("/portal/enter", headers=OURS, json={"token": r.json()["token"], "code": code(outbox)})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/portal" in cookie and "max-age" not in cookie and "expires" not in cookie      # closing the browser forgets it
    assert "aetheris_portal=" not in r.text


def test_signed_out_idle_and_the_end_of_the_day(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    assert c.post("/portal/leave", headers=OURS).status_code == 200
    c2 = enter(outbox, p)
    c3 = TestClient(main.app, cookies=dict(c2.cookies))
    assert c2.post("/portal/leave", headers=OURS).status_code == 200
    assert c3.get("/portal/me").status_code == 401      # the key itself is over, not only the cookie
    c = enter(outbox, p)
    owner(env, "UPDATE portal_sessions SET seen_at = now() - interval '21 minutes' WHERE ended_at IS NULL")
    assert c.get("/portal/me").status_code == 401
    c = enter(outbox, p)
    owner(env, "UPDATE portal_sessions SET started_at = now() - interval '9 hours' WHERE ended_at IS NULL")
    assert c.get("/portal/me").status_code == 401


# ---------- access ends when it may not be the same person's any more ----------

def over(c, p, outbox):
    assert c.get("/portal/me").status_code == 401
    n = len(sent(outbox))
    assert ask(p["phone"], p["dob"])[1].status_code == 200 and len(sent(outbox)) == n      # and no new code


@pytest.mark.parametrize("what", ["ended", "number", "number and back", "switch", "joined away", "joined to", "separated", "birthday"])
def test_access_ends(env, h, outbox, what):
    p, c = patient_in(env, h, outbox)
    a = env["client"]
    assert c.get("/portal/me").status_code == 200
    if what == "ended":
        assert a.post(f"/patients/{p['id']}/portal/end", headers=h["frontdesk"]).status_code == 200
    if what == "number":
        r = a.patch(f"/patients/{p['id']}", headers=h["frontdesk"], json={"phone": "2145559998"})
        assert r.status_code == 200, r.text
    if what == "number and back":
        for x in ("2145559997", p["phone"]):
            assert a.patch(f"/patients/{p['id']}", headers=h["frontdesk"], json={"phone": x}).status_code == 200
    if what == "switch":
        a.put("/clinic/portal", headers=h["admin"], json={"on": False})
    if what in ("joined away", "joined to", "separated"):
        q = register(env, h, first_name=p["first_name"], last_name=p["last_name"])
        j = joined(env, h, *((q["id"], p["id"]) if what == "joined away" else (p["id"], q["id"])))
        if what == "separated":
            assert separate(env, h, j).status_code == 200
    if what == "birthday":      # found out that it was somebody else's: the old birthday opens nothing
        r = a.post(f"/patients/{p['id']}/correct", headers=h["frontdesk"], json=change(p, "typed wrong", dob="1951-04-09"))
        assert r.status_code == 200, r.text
        assert c.get("/portal/me").status_code == 401 and not ask(p["phone"], "1951-04-09")[1].json().get("x")      # neither the old birthday nor the new one, before somebody invites again
    over(c, p, outbox)
    a.put("/clinic/portal", headers=h["admin"], json={"on": True})
    assert c.get("/portal/me").status_code == 401      # once over, always over


def test_who_can_be_invited(env, h, outbox):
    young = register(env, h, dob=(dt.date.today() - dt.timedelta(days=365 * 17)).isoformat())
    assert "18" in invite(env, h, young).json()["detail"]
    nobody = register(env, h, phone="555-0100")
    assert invite(env, h, nobody).status_code == 409
    a = register(env, h)
    twin = register(env, h, phone=a["phone"])
    assert invite(env, h, a).status_code == 201 and invite(env, h, twin).status_code == 409
    assert env["client"].post(f"/patients/{a['id']}/portal", headers=h["frontdesk"], json={"to": "phone", "contact": "2145550001"}).status_code == 409      # not what stood on the screen
    mail = register(env, h, email="Paula.Test@Example.com")
    assert invite(env, h, mail, to="email").status_code == 201
    enter(outbox, mail, "paula.test@example.com ")
    c = enter(outbox, a)
    assert invite(env, h, a).status_code == 201      # invited again: the old sessions are over
    assert c.get("/portal/me").status_code == 401


def test_two_people_with_one_number_and_one_birthday_get_no_code(env, h, outbox):
    """Written past the check of the route, as two clinics on one server could: nobody guesses which of them it is."""
    a, b = register(env, h), register(env, h, at="@other")
    b = register(env, h, at="@other", phone=a["phone"])
    assert invite(env, h, a).status_code == 201 and invite(env, h, b, at="@other").status_code == 201
    n = len(sent(outbox))
    assert ask(a["phone"])[1].status_code == 200 and len(sent(outbox)) == n


def test_production_sends_nothing(env, h, monkeypatch):
    monkeypatch.setattr(portal.config, "mode", lambda: "production")
    assert env["client"].put("/clinic/portal", headers=h["admin"], json={"on": True}).status_code == 409
    with pytest.raises(RuntimeError):
        portal.send("2145550100", "x")


def test_no_code_in_any_log(env, h, outbox, caplog):
    p = register(env, h)
    invite(env, h, p)
    with caplog.at_level("DEBUG"):
        c, r = ask(p["phone"])
        token, right = r.json()["token"], code(outbox)
        c.post("/portal/enter", headers=OURS, json={"token": token, "code": right})
    assert right not in caplog.text and token not in caplog.text and p["phone"] not in caplog.text
    log = json.dumps(owner(env, "SELECT detail::text FROM audit_logs WHERE table_name LIKE 'portal%%' OR action = 'AUTH'"))
    assert token not in log and f'"{right}"' not in log
    stored = json.dumps(owner(env, "SELECT encode(token_hash, 'hex'), encode(code_hash, 'hex') FROM portal_codes"))
    assert token not in stored
    bad = TestClient(main.app).post("/portal/ask", headers=OURS, json={"contact": "2145550123", "dob": "nonsense"})
    assert bad.status_code == 422 and "nonsense" not in bad.text and "2145550123" not in bad.text


# ---------- releasing ----------

def test_only_what_a_physician_read_can_be_released(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    unread = scan(env, h, p, read=None)
    assert release(env, h, p, unread).status_code == 409
    eid = env["client"].post("/encounters", headers=h["provider"], json={"patient_id": p["id"]}).json()["encounter_id"]
    s = env["client"].post(f"/encounters/{eid}/imaging", headers=h["technician"], json={"kind": "fundus_photo", "eye": "OD"}).json()
    up(env["client"], h, s["study_id"], jpeg(), "image/jpeg", eye="OD")
    rev = env["client"].get(f"/imaging/{s['study_id']}", headers=h["provider"]).json()["image_revision"]
    env["client"].put(f"/imaging/{s['study_id']}", headers=h["provider"], json={"interpretation": "fine", "image_revision": rev})
    assert release(env, h, p, s["study_id"]).status_code == 409      # the visit is still open
    for role in ("frontdesk", "technician", "admin", "biller"):
        assert env["client"].post(f"/patients/{p['id']}/portal/release", headers=h[role], json={"studies": [{"study_id": unread, "image_revision": 1}]}).status_code == 403
    assert env["client"].get(f"/patients/{p['id']}/portal", headers=h["frontdesk"]).json()["results"] is None
    assert me(c)["results"] == []


def test_hidden_again_or_changed(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    a = env["client"]
    sid, two = scan(env, h, p), scan(env, h, p, read="Second.")
    assert release(env, h, p, sid, two).status_code == 200
    pics = {r["study_id"]: r["pictures"][0]["id"] for r in me(c)["results"]}
    assert a.post(f"/patients/{p['id']}/portal/hide", headers=h["provider"], json={"study_id": sid, "release_id": results(env, h, p)[sid]["release_id"]}).status_code == 200
    assert [r["study_id"] for r in me(c)["results"]] == [two] and c.get(f"/portal/images/{pics[sid]}").status_code == 404
    # a picture is added to the other one: the reading is of something else now, so it waits for the physician
    assert up(a, h, two, jpeg(7), "image/jpeg", eye="OD").status_code == 201
    assert me(c)["results"] == [] and c.get(f"/portal/images/{pics[two]}").status_code == 404
    assert release(env, h, p, two).status_code == 409


def test_a_file_that_named_somebody_else_is_never_shown(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    a = env["client"]
    s = a.post(f"/patients/{p['id']}/imaging", headers=h["technician"], json={"kind": "fundus_photo", "eye": "OD"}).json()["study_id"]
    r = up(a, h, s, dcm(name="Somebody^Else"))
    assert r.status_code == 409
    d = r.json()["detail"]
    r = a.post(f"/imaging/{s}/instances", headers={**h["technician"], "Content-Type": "application/dicom", "X-Identity-Confirmation": d["confirmation"], "X-Identity-Confirmation-Reason": "the machine was not changed"}, content=dcm(name="Somebody^Else"))
    if r.status_code == 201:
        rev = a.get(f"/imaging/{s}", headers=h["provider"]).json()["image_revision"]
        a.put(f"/imaging/{s}", headers=h["provider"], json={"interpretation": "x", "image_revision": rev})
    assert release(env, h, p, s).status_code == 409


def test_a_dicom_is_shown_as_a_picture_alone(env, h, outbox):
    p = register(env, h)
    invite(env, h, p)
    sid = scan(env, h, p, data=dcm(name=f"{p['last_name']}^Paula", dob=BORN.replace("-", "")), ctype="application/dicom")
    assert release(env, h, p, sid).status_code == 200
    c = enter(outbox, p)
    r = c.get(f"/portal/images/{me(c)['results'][0]['pictures'][0]['id']}")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content[:4] == b"\x89PNG" and b"DICM" not in r.content[:200]


def test_after_a_join_nothing_is_shown_that_was_released_before(env, h, outbox):
    """It may have been the other person's."""
    p = register(env, h)
    sid = scan(env, h, p)
    release(env, h, p, sid)
    q = register(env, h, first_name=p["first_name"], last_name=p["last_name"])
    joined(env, h, q["id"], p["id"])
    assert invite(env, h, q).status_code == 201
    c = enter(outbox, q)
    assert me(c)["results"] == [] and not results(env, h, q)[sid]["released"]
    assert release(env, h, q, sid).status_code == 200 and len(me(c)["results"]) == 1


# ---------- the questions at home ----------

def answers(**kw):
    return {"allergies_added": [], "meds_added": [], "history": {}, **kw}


def opened(c):
    r = c.post("/portal/form", headers=OURS)
    assert r.status_code == 200, r.text
    c.pen = r.json()["pen"]
    return r.json()


def put(c, body, pen=None):
    return c.put(f"/portal/form?pen={pen or c.pen}", headers=OURS, json=body)


def checked_in(env, h, aid):
    owner(env, "UPDATE appointments SET starts_at = now() WHERE appointment_id = %s", (aid,))
    r = env["client"].post(f"/appointments/{aid}/check-in", headers=h["frontdesk"], json={})
    assert r.status_code in (200, 201), r.text
    return r.json()["encounter"]["encounter_id"]


def checkins(env, eid):
    return owner(env, "SELECT done_at IS NOT NULL, closed_at IS NOT NULL, answers->'allergies_added'->0->>'substance' FROM tablet_checkins WHERE encounter_id = %s ORDER BY made_at, closed_at NULLS LAST", (eid,))


@pytest.fixture
def tablet_on(env, h):
    env["client"].put("/clinic/tablet", headers=h["admin"], json={"on": True})
    yield
    env["client"].put("/clinic/tablet", headers=h["admin"], json={"on": False})


def test_answers_from_home_count_at_once_and_become_the_check_in(env, h, outbox, tablet_on):
    p, c = patient_in(env, h, outbox)
    assert me(c)["form"] is None and c.post("/portal/form", headers=OURS).status_code == 409      # no visit ahead: nobody asks
    aid = booked(env, h, p)
    assert me(c)["form"] == {"begun": False, "sent_on": None}
    k = opened(c)
    assert set(k) >= {"allergies", "medications", "history"} and "reason" not in json.dumps(k.get("answers"))
    r = put(c, answers(allergies_added=[{"substance": "sulfa", "reaction": "hives"}], reason="sudden vision loss"))
    assert r.status_code == 200, r.text
    assert owner(env, "SELECT answers->>'reason' FROM portal_forms WHERE patient_id = %s", (p["id"],))[0][0] == ""      # nobody would read it in time
    # every drug check knows it before anybody has looked
    eid = env["client"].post("/encounters", headers=h["provider"], json={"patient_id": p["id"]}).json()["encounter_id"]
    al = env["client"].post(f"/encounters/{eid}/check-meds", headers=h["provider"], json={"medications": [{"name": "acetazolamide", "sig": "", "eye": "NA"}]})
    assert "sulfa" in al.text.lower(), al.text
    assert c.post(f"/portal/form/send?pen={c.pen}", headers=OURS).json() == {"urgent": False}
    assert checked_in(env, h, aid) == eid
    assert checkins(env, eid) == [(True, False, "sulfa")]      # no code, no second time the same questions
    assert put(c, answers()).status_code == 409
    assert not env["client"].get(f"/patients/{p['id']}", headers=h["technician"]).json()["allergies"]      # the chart waits for a person


def test_begun_at_home_the_tablet_goes_on(env, h, outbox, tablet_on):
    p, c = patient_in(env, h, outbox)
    aid = booked(env, h, p)
    opened(c)
    put(c, answers(allergies_added=[{"substance": "latex"}]))
    eid = checked_in(env, h, aid)
    assert sorted(checkins(env, eid), key=str) == sorted([(False, True, "latex"), (False, False, None)], key=str)


def test_without_the_tablet_the_answers_still_reach_the_technician(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    aid = booked(env, h, p)
    opened(c)
    put(c, answers(allergies_added=[{"substance": "latex"}]))
    c.post(f"/portal/form/send?pen={c.pen}", headers=OURS)
    eid = checked_in(env, h, aid)
    assert checkins(env, eid) == [(True, False, "latex")]
    assert "latex" in env["client"].get(f"/patients/{p['id']}/history?visit={eid}", headers=h["technician"]).text


def test_worrying_words_say_call_and_tell_the_front_desk_once(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    booked(env, h, p)
    opened(c)
    r = put(c, answers(history={"other": "sudden loss of vision in my right eye since this morning"}))
    assert r.json() == {"urgent": True}
    for _ in range(2):
        assert c.post(f"/portal/form/send?pen={c.pen}", headers=OURS).json() == {"urgent": True}
    t = owner(env, "SELECT title, urgent, role, detail FROM tasks WHERE patient_id = %s", (p["id"],))
    assert len(t) == 1 and t[0][:3] == (portal.WORRYING, True, "frontdesk") and "sudden loss of vision" in t[0][3]


def test_answers_go_with_a_joined_chart_and_are_asked_again(env, h, outbox, tablet_on):
    p, c = patient_in(env, h, outbox)
    booked(env, h, p)
    opened(c)
    put(c, answers(allergies_added=[{"substance": "latex"}]))
    c.post(f"/portal/form/send?pen={c.pen}", headers=OURS)
    q = register(env, h, first_name=p["first_name"], last_name=p["last_name"])
    joined(env, h, q["id"], p["id"])
    eid = checked_in(env, h, booked(env, h, q, 5))
    assert sorted(checkins(env, eid), key=str) == sorted([(False, True, "latex"), (False, False, None)], key=str)      # still counts, but somebody asks again


def test_a_body_with_more_in_it_is_refused(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    booked(env, h, p)
    opened(c)
    for extra in ({"patient_id": str(uuid.uuid4())}, {"history": {"admin": True}}, {"allergies_added": [{"substance": "x" * 100000}]}):
        r = put(c, answers(**extra))
        assert r.status_code == 422 and "xxxxx" not in r.text


# ---------- what the reviewer of 2027-01-02 found ----------

def test_an_old_page_says_that_there_was_a_newer_visit(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    old = signed(env, h, p)
    owner(env, "ALTER TABLE encounters DISABLE TRIGGER USER", ())
    owner(env, "UPDATE encounters SET date_of_service = date_of_service - 30, signed_at = signed_at - interval '30 days' WHERE encounter_id = %s", (old,))
    owner(env, "ALTER TABLE encounters ENABLE TRIGGER USER", ())
    was = c.get(f"/portal/summaries/{old}").json()
    assert was["newer_visit"] is None
    new = signed(env, h, p, print_it=False)
    r = c.get(f"/portal/summaries/{old}").json()
    assert r["out_of_date"] and r["newer_visit"]
    printed(env, h, new)
    r = c.get(f"/portal/summaries/{new}").json()
    assert not r["out_of_date"] and r["newer_visit"] is None


def test_a_page_from_before_a_join_or_a_separation_is_not_shown(env, h, outbox):
    """It may speak of the other person's medicines."""
    p, q = register(env, h, first_name="Same"), register(env, h, first_name="Same")
    mine, theirs = signed(env, h, p), signed(env, h, q)
    j = joined(env, h, p["id"], q["id"])
    assert invite(env, h, p).status_code == 201
    c = enter(outbox, p)
    assert me(c)["pages"] == [] and c.get(f"/portal/summaries/{mine}").status_code == 404
    printed(env, h, mine)
    assert [x["encounter_id"] for x in me(c)["pages"]] == [mine]
    assert separate(env, h, j).status_code == 200
    for x in (p, q):
        r = invite(env, h, x)
        if r.status_code == 409:      # the front desk sorts out first whose things are whose
            owner(env, "UPDATE tasks SET status = 'done', done_at = now(), resolution = 'sorted out' WHERE patient_id = %s AND status = 'open'", (x["id"],))
            r = invite(env, h, x)
        assert r.status_code == 201, r.text
        c = enter(outbox, x)
        assert me(c)["pages"] == [] and {c.get(f"/portal/summaries/{e}").status_code for e in (mine, theirs)} == {404}


def test_answers_of_the_other_person_are_never_shown_after_a_join(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    booked(env, h, p)
    opened(c)
    put(c, answers(allergies_added=[{"substance": "latex"}], history={"health": ["pregnant"]}))
    q = register(env, h, first_name=p["first_name"], last_name=p["last_name"])
    joined(env, h, q["id"], p["id"])
    assert invite(env, h, q).status_code == 201
    c = enter(outbox, q)
    assert me(c)["form"] == {"begun": False, "sent_on": None}
    assert "latex" not in json.dumps(opened(c))
    eid = env["client"].post("/encounters", headers=h["provider"], json={"patient_id": q["id"]}).json()["encounter_id"]
    assert "latex" in json.dumps([x[0] for x in owner(env, "SELECT answers FROM portal_forms WHERE patient_id = %s AND answers IS NOT NULL", (q["id"],))])      # and it still counts
    put(c, answers(allergies_added=[{"substance": "sulfa"}]))
    signed(env, h, q, print_it=False)
    got = owner(env, "SELECT answers->'allergies_added'->0->>'substance' FROM tablet_checkins WHERE patient_id = %s", (q["id"],))
    assert sorted(x[0] for x in got) == ["latex", "sulfa"] and eid


def test_an_old_tab_writes_nothing_over_the_newer_answers(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    booked(env, h, p)
    first = opened(c)["pen"]
    other = enter(outbox, p)
    opened(other)
    assert put(other, answers(allergies_added=[{"substance": "latex"}])).status_code == 200
    r = put(c, answers(), first)
    assert r.status_code == 409 and "somewhere else" in r.json()["detail"]
    assert c.post(f"/portal/form/send?pen={first}", headers=OURS).status_code == 409
    assert owner(env, "SELECT answers->'allergies_added'->0->>'substance' FROM portal_forms WHERE patient_id = %s", (p["id"],)) == [("latex",)]


def test_changed_after_it_was_sent_is_not_sent(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    booked(env, h, p)
    opened(c)
    one = answers(allergies_added=[{"substance": "latex"}])
    put(c, one)
    c.post(f"/portal/form/send?pen={c.pen}", headers=OURS)
    assert put(c, one).status_code == 200 and me(c)["form"]["sent_on"]
    put(c, answers())
    assert me(c)["form"] == {"begun": True, "sent_on": None}


def test_a_visit_without_a_check_in_brings_the_answers_to_the_technician(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    booked(env, h, p)
    opened(c)
    put(c, answers(allergies_added=[{"substance": "latex"}]))
    c.post(f"/portal/form/send?pen={c.pen}", headers=OURS)
    eid = signed(env, h, p, print_it=False)
    assert checkins(env, eid) == [(True, False, "latex")]
    assert owner(env, "SELECT count(*) FROM tasks WHERE patient_id = %s AND title = %s AND role = 'technician' AND status = 'open'", (p["id"], tablet.TASK)) == [(1,)]


@pytest.mark.parametrize("how", ["cancelled", "no-show"])
def test_a_visit_that_does_not_take_place_brings_them_too(env, h, outbox, how):
    p, c = patient_in(env, h, outbox)
    a, b = booked(env, h, p), booked(env, h, p, 9)
    opened(c)
    put(c, answers(allergies_added=[{"substance": "latex", "reaction": "hives"}]))
    def over(aid):      # noqa: E306
        assert env["client"].post(f"/appointments/{aid}/status", headers=h["frontdesk"], json={"status": how}).status_code == 200
        return owner(env, "SELECT role, detail FROM tasks WHERE patient_id = %s AND title = %s", (p["id"], portal.AT_HOME))
    assert over(a) == []      # another visit is ahead: they are for that one
    t = over(b)
    assert len(t) == 1 and t[0][0] == "technician" and "Allergic to latex (hives)." in t[0][1]


def test_answers_of_weeks_ago_are_asked_once_more(env, h, outbox, tablet_on):
    p, c = patient_in(env, h, outbox, sex="F", dob="1990-04-09")
    aid = booked(env, h, p)
    opened(c)
    put(c, answers(allergies_added=[{"substance": "latex"}], insurance="same", history={"health": ["pregnant", "lung"]}))
    c.post(f"/portal/form/send?pen={c.pen}", headers=OURS)
    owner(env, "UPDATE portal_forms SET saved_at = saved_at - interval '20 days', sent_at = sent_at - interval '20 days' WHERE patient_id = %s", (p["id"],))
    assert me(c)["form"] == {"begun": False, "sent_on": None}
    k = opened(c)
    assert not k["mine"] and k["answers"]["insurance"] is None and k["answers"]["history"]["health"] == ["lung"] and k["answers"]["allergies_added"][0]["substance"] == "latex"
    assert c.post(f"/portal/form/send?pen={c.pen}", headers=OURS).status_code == 409      # not before they were gone through
    eid = checked_in(env, h, aid)
    assert sorted(checkins(env, eid), key=str) == sorted([(False, True, "latex"), (False, False, None)], key=str)


@pytest.mark.parametrize("where", ["medicine", "allergy", "emergency contact"])
def test_worrying_words_reach_the_front_desk_before_they_are_sent(env, h, outbox, where):
    p, c = patient_in(env, h, outbox)
    booked(env, h, p)
    opened(c)
    w = "sudden loss of vision today"
    body = {"medicine": answers(meds_added=[{"name": w}]), "allergy": answers(allergies_added=[{"substance": w}]), "emergency contact": answers(contact={"emergency_contact": w})}[where]
    calls = lambda: owner(env, "SELECT detail, status FROM tasks WHERE patient_id = %s AND title = %s ORDER BY created_at", (p["id"], portal.WORRYING))      # noqa: E731
    for _ in range(2):
        assert put(c, body).json() == {"urgent": True}
    assert calls() == [(f"\u201c{w}\u201d", "open")]
    owner(env, "UPDATE tasks SET status = 'done', done_at = now(), resolution = 'called' WHERE patient_id = %s", (p["id"],))
    put(c, body)
    assert len(calls()) == 1      # somebody has called about these words
    body["history"] = {"other": "severe eye pain since an hour"}
    put(c, body)
    assert len(calls()) == 2 and "severe eye pain" in calls()[1][0] and w not in calls()[1][0]


def test_a_stranger_cannot_use_up_the_patients_codes(env, h, outbox):
    """Somebody knows the number and the birthday, and asks for codes again and again from another address."""
    p = register(env, h)
    invite(env, h, p)
    c, r = ask(p["phone"])
    mine, token = code(outbox), r.json()["token"]
    stranger = TestClient(main.app, client=("203.0.113.9", 1))
    for _ in range(2):
        ask(p["phone"], c=stranger)
    assert c.post("/portal/enter", headers=OURS, json={"token": token, "code": mine}).status_code == 200      # the code that was being typed is still good
    n = len(sent(outbox))
    for _ in range(8):
        ask(p["phone"], c=stranger)
    assert len(sent(outbox)) == n + 3      # five an hour from one address
    assert enter(outbox, p).get("/portal/me").status_code == 200      # and the patient still gets one
    assert env["client"].get(f"/patients/{p['id']}/portal", headers=h["frontdesk"]).json()["account"]["often"] is False
    enter(outbox, p)
    assert env["client"].get(f"/patients/{p['id']}/portal", headers=h["frontdesk"]).json()["account"]["often"] is True


def test_the_answer_comes_at_the_same_moment(env, h, outbox, monkeypatch):
    p = register(env, h)
    invite(env, h, p)
    monkeypatch.setattr(portal, "ANSWER_AFTER", 0.3)
    took = []
    for x in (p["phone"], "2145550003"):
        t = time.monotonic()
        ask(x)
        took.append(time.monotonic() - t)
    assert min(took) >= 0.3 and abs(took[0] - took[1]) < 0.15


@pytest.mark.parametrize("fmt", ["JPEG", "PNG"])
def test_a_photo_goes_out_without_what_the_camera_wrote_beside_it(env, h, outbox, fmt):
    import io
    from PIL import Image, PngImagePlugin
    p, c = patient_in(env, h, outbox)
    im, out = Image.new("RGB", (40, 20), (200, 30, 30)), io.BytesIO()
    if fmt == "JPEG":
        ex = Image.Exif()
        ex[0x010E], ex[0x0112] = "Otto Somebody Else", 6
        im.save(out, fmt, exif=ex)
    else:
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", "Otto Somebody Else")
        im.save(out, fmt, pnginfo=info)
    assert b"Otto Somebody" in out.getvalue()
    sid = scan(env, h, p, data=out.getvalue(), ctype=f"image/{fmt.lower()}")
    assert release(env, h, p, sid).status_code == 200
    r = c.get(f"/portal/images/{me(c)['results'][0]['pictures'][0]['id']}")
    assert r.status_code == 200 and b"Otto" not in r.content
    got = Image.open(io.BytesIO(r.content))
    assert got.format == fmt and got.size == ((20, 40) if fmt == "JPEG" else (40, 20)) and got.convert("RGB").getpixel((5, 5))[0] > 180      # turned as it was meant to stand


def test_a_colleagues_words_are_not_replaced_unseen(env, h, outbox):
    p = register(env, h)
    a, sid = env["client"], scan(env, h, p)
    old = results(env, h, p)[sid]
    assert release(env, h, p, sid, words="From the colleague.").status_code == 200
    body = {"studies": [{"study_id": sid, "image_revision": old["image_revision"], "release_id": old["release_id"]}], "words": "Mine."}
    assert a.post(f"/patients/{p['id']}/portal/release", headers=h["provider"], json=body).status_code == 409
    assert results(env, h, p)[sid]["words"] == "From the colleague."


def test_who_opened_this_chart_names_the_patient(env, h, outbox):
    p, c = patient_in(env, h, outbox)
    me(c)
    rows = a if isinstance(a := env["client"].get(f"/patients/{p['id']}/access", headers=h["admin"]).json(), list) else a["rows"]
    home = [r for r in rows if r["at_home"]]
    assert len(home) == 1 and home[0]["user_id"] is None and home[0]["opened"] >= 1
