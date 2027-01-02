"""Papers from outside (migration 081): what is read on them, whose they are, that nothing is filed on the wrong chart in silence, lost, or filed twice. Real PostgreSQL, made-up patients and papers."""
import datetime as dt
import itertools
import json
import random
import uuid

import psycopg
import pytest

from app import backup, connect_machines, document_reading as reading, documents, storage
from tests.paper_maker import pdf
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

TODAY = dt.date(2027, 1, 2)
TECH, DOC, ADM, DESK, BILL = (f"{r}@demo.example" for r in ("technician", "provider", "admin", "frontdesk", "biller"))
numbers = itertools.count()


@pytest.fixture(scope="module", autouse=True)
def store(env, tmp_path_factory):  # noqa: F811
    storage.use(storage.LocalStorage(tmp_path_factory.mktemp("paper-store")))
    yield
    storage.use(None)


@pytest.fixture(scope="module")
def key(env, tmp_path_factory):  # noqa: F811
    with psycopg.connect(env["owner"]) as c:
        clinic = c.execute("SELECT name FROM clinics JOIN users USING (clinic_id) WHERE email = %s", (TECH,)).fetchone()[0]
    path = tmp_path_factory.mktemp("key") / "fax.key"
    assert connect_machines.main(["new", clinic, "Fax line", str(path), "fax"], lambda s: None, env["owner"]) == 0
    return path.read_text().strip()


@pytest.fixture(scope="module")
def who(env):  # noqa: F811
    return {r: login(env["client"], e) for r, e in (("desk", DESK), ("doctor", DOC), ("tech", TECH), ("admin", ADM), ("biller", BILL))}


def word(n):
    return "".join(chr(97 + int(d)) for d in f"{n:04d}")


def patient(env, last=None, first="Nora", dob=None, **more):  # noqa: F811
    n = next(numbers)
    p = {"first_name": first, "last_name": last or "Paper" + word(n), "dob": dob or f"{1930 + n % 60}-{n % 12 + 1:02d}-{n % 27 + 1:02d}", "sex": "F", **more}
    with psycopg.connect(env["owner"]) as c:
        cols = ", ".join(p)
        p["id"] = str(c.execute(f"INSERT INTO patients (clinic_id, {cols}) SELECT clinic_id, {', '.join(['%s'] * len(p))} FROM users WHERE email = %s RETURNING patient_id", (*p.values(), TECH)).fetchone()[0])
    return p


def us(day):
    return dt.date.fromisoformat(day).strftime("%m/%d/%Y")


def sheet(p, head="REFERRAL TO OPHTHALMOLOGY", more="", first=None, last=None, dob=None):
    return f"Plano Family Medicine\n{head}\nReferring provider: Ada Leewood, MD\nPatient: {first or p['first_name']} {last or p['last_name']}\nDOB: {us(dob or p['dob'])}\n{more}\nNumber {next(numbers)}"


def fax(env, key, *pages, sender="Plano Family Medicine", **how):  # noqa: F811
    r = env["client"].post("/machine/fax", content=pdf(*pages, **how), headers={"Authorization": "Bearer " + key, "X-Machine": "Fax line", "X-Fax-From": sender})
    assert r.status_code == 201, r.text
    return r.json()


def paper(env, who, doc):  # noqa: F811
    rows = [x for x in env["client"].get("/documents", headers=who["desk"]).json()["papers"] if x["document_id"] == doc]
    return rows[0] if rows else None


def file_it(env, who, doc, p, kind="referral", pages=(0,), status=200, **more):  # noqa: F811
    r = env["client"].post(f"/documents/{doc}/file", headers=who["desk"], json={"patient_id": p["id"], "kind": kind, "pages": list(pages), **more})
    assert r.status_code == status, r.text
    return r.json()


def q(env, sql, *args):  # noqa: F811
    with psycopg.connect(env["owner"], row_factory=psycopg.rows.dict_row) as c:
        return c.execute(sql, args).fetchall()


# ---------- what is read ----------

NAMES = {"Examplewood, Nora J": ("Nora J", "Examplewood"), "Nora Examplewood, DOB 3/4/50": ("Nora", "Examplewood"), "Mrs. Nora Examplewood": ("Nora", "Examplewood"), "Garcia Lopez, Maria": ("Maria", "Garcia Lopez"),
         "Robert Tabbert Jr.": ("Robert", "Tabbert Jr"), "NORA EXAMPLEWOOD (72F)": ("Nora", "Examplewood"), "O’Brien, Pat": ("Pat", "O’Brien"), "Nora Examplewood Sex: F": ("Nora", "Examplewood"),
         "Nora Examplewood Home phone: 555": ("Nora", "Examplewood"), "Nora Examplewood Chart: 7": ("Nora", "Examplewood"), "Anna-Lena Musterfrau": ("Anna-Lena", "Musterfrau"),
         "your patient Nora": None, "Cataract referral": None, "Dr. Lee": None, "Ada Leewood, MD": None, "Ada Leewood OD": None, "see attached list": None, "New patient referral": None, "Nora": None, "": None, "12345": None, "Medical records request": None}


@pytest.mark.parametrize("said", NAMES)
def test_a_name_behind_a_label(said):
    assert reading.name(said) == NAMES[said]


@pytest.mark.parametrize("said, day", [("DOB: 3/4/1950", dt.date(1950, 3, 4)), ("D.O.B. 03-04-1950", dt.date(1950, 3, 4)), ("Date of Birth: March 4, 1950", dt.date(1950, 3, 4)), ("DOB 1950-03-04", dt.date(1950, 3, 4)),
                                       ("DOB: 3/4/50", dt.date(1950, 3, 4)), ("DOB (mm/dd/yyyy): 03/04/1950", dt.date(1950, 3, 4)), ("DOB/Age: 03/04/1950 (76)", dt.date(1950, 3, 4)), ("Born 4 March 1950", dt.date(1950, 3, 4)), ("DOB: 3/4/25", None), ("DOB: 13/4/1950", None), ("DOB: 3/4/2050", None), ("DOB: unknown", None)])
def test_a_birthday(said, day):
    p = reading.read([f"Patient: Nora Examplewood\n{said}"], TODAY)["pages"][0]
    assert p["dobs"] == ([day] if day else []) and bool(p["odd"]) is (day is None)


@pytest.mark.parametrize("text, kind", [
    ("REFERRAL FORM\nReason: cataract", "referral"), ("Plano Eye\nConsultation report\nThank you for referring Mrs. Examplewood.", "report"), ("PRESCRIPTION REFILL REQUEST\nDrug: latanoprost", "refill"),
    ("Blue Plan\nNotice of approval\nAuthorization number: A1", "insurer"), ("REQUEST FOR MEDICAL RECORDS\nPlease send records from 2024 on", "records"), ("Save 40% off toner! Special offer.\nTo be removed from our fax list call", "ad"),
    ("Dear doctor,\nplease evaluate this patient with cataracts.", "referral"), ("Hello,\ncall me back.", None), ("", None),
    ("Dear doctor,\nthank you for referring Mrs. Examplewood. Please see my notes. Prior authorization number 7.", None)])      # several kinds speak: a person says it
def test_what_a_paper_is(text, kind):
    assert reading.read([text], TODAY)["kind"] == kind


def test_an_advertisement_that_names_a_patient_is_none():
    assert reading.read(["Patient: Nora Examplewood\nSpecial offer. Unsubscribe here."], TODAY)["kind"] is None


def test_what_a_referral_says():
    r = reading.read(["REFERRAL\nReferring provider: Ada Leewood, MD\nPatient: Ruth Fakenham\nPatient phone: (555) 010-7788\nSex: F\nInsurance: Medicare\nMember ID: 1TE0-TE0\nReason for referral: cataracts both eyes\n[ ] Urgent [x] Routine"], TODAY)
    assert (r["doctor"], r["reason"], r["phone"], r["sex"], r["member"], r["insurance"], r["urgent"]) == ("Dr. Ada Leewood", "cataracts both eyes", "(555) 010-7788", "F", "1TE0-TE0", "Medicare", False)
    assert reading.read(["REFERRAL\nURGENT\nReason: flashes"], TODAY)["urgent"] and not reading.read(["Referral, not urgent"], TODAY)["urgent"]


# ---------- from the fax line to the chart ----------

def test_a_referral_becomes_a_visit_to_book(env, who, key):  # noqa: F811
    p = patient(env)
    doc = fax(env, key, sheet(p, more="Reason for referral: cataracts both eyes"))["document_id"]
    x = paper(env, who, doc)
    assert x["patient"]["patient_id"] == p["id"] and x["kind"] == "referral" and x["why"] is None and x["leave"] == []
    assert env["client"].get(f"/documents/{doc}/pages/1", headers=who["desk"]).json()["src"].startswith("data:image/png;base64,")
    done = file_it(env, who, doc, p, about="cataracts both eyes", doctor="Dr. Ada Leewood")
    assert paper(env, who, doc) is None
    due = [r for r in env["client"].get("/recalls", headers=who["desk"]).json() if r["patient_id"] == p["id"]]
    assert [r["reason"] for r in due] == ["Referred by Dr. Ada Leewood: cataracts both eyes"] and due[0]["recall_id"] == done["recall_id"]
    assert q(env, "SELECT referring_name FROM patients WHERE patient_id = %s", p["id"])[0]["referring_name"] == "Dr. Ada Leewood"
    study = env["client"].get(f"/patients/{p['id']}/imaging", headers=who["doctor"]).json()["studies"][0]
    assert study["kind"] == "outside_report" and study["paper"] == "referral" and study["status"] == "available" and study["description"] == "Referral from Dr. Ada Leewood: cataracts both eyes"
    links = env["client"].post(f"/imaging/instances/{study['instances'][0]['instance_id']}/links", headers=who["doctor"]).json()
    assert env["client"].get(links.get("view_url") or links["original_url"]).status_code == 200
    assert p["id"] not in {u["patient_id"] for u in env["client"].get("/imaging/unread", headers=who["doctor"]).json()}      # read at the visit, no work before it
    assert not q(env, "SELECT 1 FROM patient_calls WHERE patient_id = %s", p["id"])
    assert env["client"].get(f"/documents/{doc}/pages/1", headers=who["desk"]).status_code == 404
    file_it(env, who, doc, p, status=409)


@pytest.mark.parametrize("more, urgent", [("Reason for referral: sudden loss of vision right eye", False), ("URGENT\nReason for referral: retina check", True)])
def test_an_urgent_referral_reaches_the_doctors_now(env, who, key, more, urgent):  # noqa: F811
    p = patient(env)
    doc = fax(env, key, sheet(p, more=more))["document_id"]
    x = paper(env, who, doc)
    assert x["urgent"] is urgent and (urgent or x["words"])
    file_it(env, who, doc, p, about=x["reason"], doctor=x["doctor"])
    row = [c for c in env["client"].get("/calls", headers=who["doctor"]).json() if c["patient_id"] == p["id"]]
    assert len(row) == 1 and row[0]["urgent"] and "Dr. Ada Leewood" in row[0]["said"]


def test_another_referring_doctor_on_file_stays(env, who, key):  # noqa: F811
    p = patient(env, referring_name="Dr. Old Friend")
    said = file_it(env, who, fax(env, key, sheet(p))["document_id"], p, doctor="Dr. Ada Leewood")["said"]
    assert "Dr. Old Friend" in said and q(env, "SELECT referring_name FROM patients WHERE patient_id = %s", p["id"])[0]["referring_name"] == "Dr. Old Friend"


def test_a_report_answers_the_open_referral(env, who, key):  # noqa: F811
    p = patient(env)
    with psycopg.connect(env["owner"]) as c:
        t = c.execute("INSERT INTO tasks (clinic_id, patient_id, kind, title, role, eye) SELECT clinic_id, %s, 'referral', 'Refer to retina, left eye', 'frontdesk', 'OS' FROM users WHERE email = %s RETURNING task_id", (p["id"], TECH)).fetchone()[0]
    doc = fax(env, key, sheet(p, head="Consultation report"))["document_id"]
    fit = env["client"].get(f"/documents/{doc}/fit?patient_id={p['id']}&pages=0", headers=who["desk"]).json()
    assert fit["differs"] == [] and [x["task_id"] for x in fit["open"]] == [str(t)]
    file_it(env, who, doc, p, kind="report", answers=str(t))
    row = q(env, "SELECT status, report_study_id, resolution FROM tasks WHERE task_id = %s", t)[0]
    assert row["status"] == "done" and row["report_study_id"]
    unread = [u for u in env["client"].get("/imaging/unread", headers=who["doctor"]).json() if u["patient_id"] == p["id"]]
    assert [u["description"] for u in unread] == ["Refer to retina, left eye"]
    other = patient(env)
    doc = fax(env, key, sheet(other, head="Consultation report"))["document_id"]
    file_it(env, who, doc, other, kind="report", answers=str(t), status=409)      # another patient's referral
    assert paper(env, who, doc)
    file_it(env, who, doc, other, kind="report")
    assert [u["study_id"] for u in env["client"].get("/imaging/unread", headers=who["doctor"]).json() if u["patient_id"] == other["id"]]


def test_a_pharmacy_an_insurer_and_a_request_for_records(env, who, key):  # noqa: F811
    for head, kind, list_ in (("PRESCRIPTION REFILL REQUEST", "refill", "calls"), ("Notice of approval", "insurer", "tasks"), ("REQUEST FOR MEDICAL RECORDS", "records", "tasks")):
        p = patient(env)
        doc = fax(env, key, sheet(p, head=head))["document_id"]
        x = paper(env, who, doc)
        assert x["kind"] == kind
        file_it(env, who, doc, p, kind=kind, about="latanoprost 0.005%")
        assert p["id"] not in {u["patient_id"] for u in env["client"].get("/imaging/unread", headers=who["doctor"]).json()}
        if list_ == "calls":
            c = [c for c in env["client"].get("/calls", headers=who["doctor"]).json() if c["patient_id"] == p["id"]]
            assert len(c) == 1 and "latanoprost" in c[0]["said"] and not c[0]["urgent"]
        else:
            assert len([t for t in env["client"].get("/tasks", headers=who["desk"]).json() if t["patient_id"] == p["id"]]) == 1


# ---------- whose is it? ----------

def test_nobody_is_chosen_when_anything_is_unsure(env, who, key):  # noqa: F811
    p = patient(env, first="Paula", dob="1951-05-06")
    cases = {"another birthday": sheet(p, dob="1951-05-07"), "nearly the name": sheet(p, first="Paul"), "no birthday": f"REFERRAL\nPatient: Paula {p['last_name']}", "two birthdays": sheet(p, more="Date of birth: 01/01/1940"),
             "an unreadable birthday too": sheet(p, more="DOB: see chart"), "two names": sheet(p, more="Name: Otto Beispiel"), "speaks of another": sheet(p, more="Mr. Beispiel was seen today."), "nothing": "Hello doctor"}
    for why, text in cases.items():
        x = paper(env, who, fax(env, key, text + f"\n{next(numbers)}")["document_id"])
        assert x["patient"] is None and x["why"], why
    assert paper(env, who, fax(env, key, sheet(p))["document_id"])["patient"]["patient_id"] == p["id"]
    patient(env, last=p["last_name"], first="Paula", dob="1951-05-06")      # a second chart of the same name and day
    x = paper(env, who, fax(env, key, sheet(p))["document_id"])
    assert x["patient"] is None and len(x["near"]) == 2


def test_the_wrong_chart_is_refused_until_somebody_has_looked(env, who, key):  # noqa: F811
    p, other = patient(env), patient(env, first="Otto")
    doc = fax(env, key, sheet(p))["document_id"]
    d = file_it(env, who, doc, other, status=409)["detail"]
    assert d["code"] == "differs" and len(d["differs"]) == 2 and not q(env, "SELECT 1 FROM imaging_studies WHERE patient_id = %s", other["id"])
    file_it(env, who, doc, other, status=409, looked=d["differs"][:1])      # not the whole of it was confirmed
    fit = env["client"].get(f"/documents/{doc}/fit?patient_id={other['id']}&pages=0", headers=who["desk"]).json()
    assert fit["differs"] == d["differs"]
    file_it(env, who, doc, other, looked=d["differs"])      # e.g. a married name: a person may know better


def test_a_former_name_is_this_patients(env, who, key):  # noqa: F811
    p = patient(env)
    old = p["last_name"]
    r = env["client"].post(f"/patients/{p['id']}/correct", headers=who["desk"], json={"first_name": p["first_name"], "last_name": "Married" + word(next(numbers)), "dob": p["dob"], "sex": "F", "reason": "married", "was": {k: p[k] for k in ("first_name", "last_name", "dob")} | {"sex": "F"}})
    assert r.status_code == 200, r.text
    doc = fax(env, key, sheet(p, last=old))["document_id"]
    assert env["client"].get(f"/documents/{doc}/fit?patient_id={p['id']}&pages=0", headers=who["desk"]).json()["differs"] == []


def test_two_patients_in_one_fax(env, who, key):  # noqa: F811
    a, b = patient(env), patient(env, first="Otto")
    doc = fax(env, key, sheet(a), "page two of the letter, without a name on it", sheet(b), "his page two, without a name")["document_id"]
    x = paper(env, who, doc)
    assert x["leave"] == [2, 3] and x["patient"]["patient_id"] == a["id"]
    d = file_it(env, who, doc, a, pages=[0, 1, 2, 3], status=409)["detail"]["differs"]
    assert any("Page 3 names Otto" in s for s in d)
    d = file_it(env, who, doc, a, pages=[0, 1], status=409)["detail"]["differs"]
    assert d == ["Page 2: no patient's name could be read there. Is it about the same patient?"]
    assert file_it(env, who, doc, a, pages=[0, 1], looked=d)["rest"] == 2
    rest = [y for y in env["client"].get("/documents", headers=who["desk"]).json()["papers"] if y["patient"] and y["patient"]["patient_id"] == b["id"]]
    assert len(rest) == 1 and rest[0]["pages"] == 2 and rest[0]["rest"]
    file_it(env, who, rest[0]["document_id"], b, pages=[0, 1], looked=d)
    assert [len(q(env, "SELECT 1 FROM imaging_instances i JOIN imaging_studies s USING (study_id) WHERE s.patient_id = %s AND i.status = 'stored'", p["id"])) for p in (a, b)] == [2, 2]


# ---------- nothing is lost, nothing twice ----------

def test_the_same_fax_again_is_one_paper(env, who, key):  # noqa: F811
    p = patient(env)
    data, h = pdf(sheet(p)), {"Authorization": "Bearer " + key, "X-Machine": "Fax line"}
    send = lambda: env["client"].post("/machine/fax", content=data, headers=h).json()      # noqa: E731
    doc = send()["document_id"]
    assert send()["status"] == "already"
    assert env["client"].post(f"/documents/{doc}/aside", headers=who["desk"], json={"reason": "a test page"}).status_code == 200
    assert paper(env, who, doc) is None and doc in {x["document_id"] for x in env["client"].get("/documents/aside", headers=who["desk"]).json()}
    assert send()["status"] == "waiting" and paper(env, who, doc)      # sent once more: it is wanted after all
    env["client"].post(f"/documents/{doc}/aside", headers=who["desk"], json={"reason": "a test page"})
    assert env["client"].post(f"/documents/{doc}/aside", headers=who["desk"], json={}).json() == {"status": "waiting"}
    file_it(env, who, doc, p)
    assert send() == {"status": "already", "was": "filed", "document_id": doc}
    again = fax(env, key, json.loads(json.dumps(q(env, "SELECT pages FROM incoming_documents WHERE document_id = %s", doc)[0]["pages"][0]["text"])).replace("\r", ""))["document_id"]
    assert paper(env, who, again)["again"]      # another file with the same words


def test_a_page_taken_off_a_chart_waits_again(env, who, key):  # noqa: F811
    p = patient(env)
    doc = fax(env, key, sheet(p), "second page")["document_id"]
    file_it(env, who, doc, p, pages=[0, 1], looked=["Page 2: no patient's name could be read there. Is it about the same patient?"])
    i = q(env, "SELECT i.instance_id FROM imaging_instances i JOIN imaging_studies s USING (study_id) WHERE s.patient_id = %s ORDER BY i.created_at, i.instance_id", p["id"])
    first = q(env, "SELECT pages -> 0 ->> 'id' AS id FROM incoming_documents WHERE document_id = %s", doc)[0]["id"]
    r = env["client"].post(f"/imaging/instances/{first}/remove", headers=who["admin"], json={"reason": "wrong patient"})
    assert r.status_code == 200 and "front desk" in r.json()["message"] and len(i) == 2
    x = [x for x in env["client"].get("/documents", headers=who["desk"]).json()["papers"] if x["note"] and p["last_name"] in x["note"]]
    assert x[0]["patient"] is None and x[0]["why"] == "It was taken off this very chart."      # never filled in with the chart it was just taken off
    assert file_it(env, who, x[0]["document_id"], p, status=409)["detail"]["differs"] == ["It was taken off this very chart."]
    assert len(x) == 1 and "wrong patient" in x[0]["note"] and env["client"].get(f"/documents/{x[0]['document_id']}/pages/1", headers=who["desk"]).status_code == 200


def test_a_store_that_fails_loses_nothing(env, who, key):  # noqa: F811
    class Broken:
        name = "broken"

        def put(self, *a):
            raise storage.StorageError("down")
        get = delete = put
    good, p = storage.backend(), patient(env)
    data, h = pdf(sheet(p)), {"Authorization": "Bearer " + key, "X-Machine": "Fax line"}
    storage.use(Broken())
    try:
        assert env["client"].post("/machine/fax", content=data, headers=h).status_code == 503      # the line keeps it
    finally:
        storage.use(good)
    assert env["client"].post("/machine/fax", content=data, headers=h).json()["status"] == "waiting"


def test_a_scan_by_hand_and_what_is_no_paper(env, who):  # noqa: F811
    p, c = patient(env), env["client"]
    doc = c.post("/documents", headers=who["desk"], content=pdf(sheet(p), scanned=True)).json()["document_id"]
    x = paper(env, who, doc)
    assert x["way"] == "scan" and (x["patient"] or x["why"] == "No patient's name could be read on it.")      # with Tesseract on this computer it is read
    if not x["patient"]:
        assert file_it(env, who, doc, p, kind="other", status=409)["detail"]["differs"] == ["No patient's name could be read on this paper."]
    file_it(env, who, doc, p, kind="other", looked=["No patient's name could be read on this paper."])
    for bad in (b"", b"hello", b"%PDF-1.4 nonsense", b"\x89PNG\r\n\x1a\nnonsense"):
        assert c.post("/documents", headers=who["desk"], content=bad).status_code == 422
    assert c.post("/machine/fax", content=pdf("x"), headers={"X-Machine": "Fax line"}).status_code == 401


def test_who_may_see_papers_and_that_every_look_is_written_down(env, who, key, monkeypatch):  # noqa: F811
    p, c = patient(env), env["client"]
    doc = fax(env, key, sheet(p))["document_id"]
    for r in ("doctor", "tech", "biller"):
        assert c.get("/documents", headers=who[r]).status_code == 403 and c.get(f"/documents/{doc}/pages/1", headers=who[r]).status_code == 403
    c.get(f"/documents/{doc}/pages/1", headers=who["desk"])
    assert q(env, "SELECT 1 FROM audit_logs WHERE table_name = 'incoming_documents' AND record_id = %s AND action = 'READ'", doc)
    assert p["last_name"] not in json.dumps(q(env, "SELECT detail FROM audit_logs WHERE table_name = 'incoming_documents'"), default=str)
    monkeypatch.setenv("APP_MODE", "production")
    assert c.post("/machine/fax", content=pdf("x"), headers={"Authorization": "Bearer " + key, "X-Machine": "Fax line"}).status_code in (404, 503)


def test_a_backup_holds_waiting_papers(env, key):  # noqa: F811
    doc = fax(env, key, sheet(patient(env)))["document_id"]
    with psycopg.connect(env["owner"]) as c:
        row = c.execute("SELECT clinic_id, pages -> 0 ->> 'id' FROM incoming_documents WHERE document_id = %s", (doc,)).fetchone()
        assert storage.key_for(row[0], row[1], "original") in {f[0] for f in backup._files(c)}


def test_random_papers_never_choose_the_wrong_chart(env):  # noqa: F811
    """Families, namesakes, twins and typing mistakes: a chart is filled in only when it is the very person the paper was written about, and never when a page names somebody else."""
    from app import db
    rng = random.Random(int(__import__("os").environ.get("SEED", "7")))
    firsts, lasts = ["Anna", "Anne", "Otto", "Hanna", "Jayden", "Hayden", "Maria", "Mario"], [x + word(next(numbers)) for x in ("Mill", "Mull", "Stone", "Stones")]
    days = ["1950-03-04", "1950-04-03", "1950-03-05", "1971-11-12"]
    people = [patient(env, last=rng.choice(lasts), first=rng.choice(firsts), dob=rng.choice(days)) for _ in range(40)]
    clinic = q(env, "SELECT clinic_id FROM users WHERE email = %s", TECH)[0]["clinic_id"]
    chosen = 0
    with db.scoped(str(clinic), "") as conn:
        for _ in range(400):
            a = rng.choice(people)
            about = [a] + ([rng.choice(people)] if rng.random() < .3 else [])
            texts = []
            for x in about:
                last, first, dob = x["last_name"], x["first_name"], x["dob"]
                label = rng.choice([f"Patient: {first} {last}", f"Patient name: {last}, {first}", f"RE: {first} {last}", f"Patient:\n{first} {last}"])
                texts.append("REFERRAL\n" + label + "\n" + rng.choice([f"DOB: {us(dob)}", f"Date of birth: {us(dob)}", f"born {us(dob)}", "", "DOB: illegible"]))
            if len(about) > 1 and rng.random() < .5:
                texts = ["\n".join(texts)]
            d = {"pages": [{"text": t} for t in texts]}
            w = documents._whose(conn, d, documents._reading(d, TODAY))
            if not w["patient"]:
                continue
            chosen += 1
            same = lambda x: (x["first_name"], x["last_name"], x["dob"]) == (a["first_name"], a["last_name"], a["dob"])      # noqa: E731
            assert str(w["patient"]["patient_id"]) == a["id"] and sum(map(same, people)) == 1, (texts, w)
            others = [i for i, x in enumerate(about) if not same(x)]
            assert len(texts) == 1 and not others or set(others) <= set(w["leave"]), (texts, w)
    assert chosen > 30      # enough of them for the test to say something


def test_the_rules_of_the_table(env, key):  # noqa: F811
    doc = fax(env, key, sheet(patient(env)))["document_id"]
    for bad in ("UPDATE incoming_documents SET pages = '[{\"id\": \"%s\"}]'::jsonb WHERE document_id = '%s'" % (uuid.uuid4(), doc),
                "UPDATE incoming_documents SET status = 'filed', decided_by = (SELECT user_id FROM users LIMIT 1), study_id = (SELECT study_id FROM imaging_studies LIMIT 1) WHERE document_id = '%s'" % doc):
        with psycopg.connect(env["owner"]) as c, pytest.raises(psycopg.errors.CheckViolation):
            c.execute(bad)


def test_the_papers_of_the_demo_are_read_as_the_server_reads_them():
    """What the public demo says about its made-up papers is what this code reads out of their words, or `make.py` has to be run again."""
    import importlib.util
    import pathlib
    made = pathlib.Path(__file__).parents[2] / "web" / "demo_papers"
    spec = importlib.util.spec_from_file_location("demo_papers_make", made / "make.py")
    spec.loader.exec_module(m := importlib.util.module_from_spec(spec))
    assert json.loads((made / "papers.json").read_text()) == json.loads(json.dumps(m.made()))


@pytest.mark.parametrize("said, doctor", [("Dr. Ellen Sampleworth", "Dr. Ellen Sampleworth"), ("Dr. Ellen Sampleworth, OD", "Dr. Ellen Sampleworth"), ("Ellen Sample MD", "Dr. Ellen Sample"), ("Ellen Sample", None), ("Drew Carr", None)])
def test_who_surely_is_a_doctor(said, doctor):
    assert reading.doctor("Referring provider: " + said) == doctor


# ---------- what a separate reviewer found ----------

def asked(env, who, doc, p, pages="0"):  # noqa: F811
    return env["client"].get(f"/documents/{doc}/fit?patient_id={p['id']}&pages={pages}", headers=who["desk"]).json()["differs"]


def waits(env, who, **has):  # noqa: F811
    return [x for x in env["client"].get("/documents", headers=who["desk"]).json()["papers"] if all(x[k] == v for k, v in has.items())]


def test_a_second_person_is_never_passed_over(env):  # noqa: F811
    """The reviewer's 150 papers. Before: 12 of 14 papers of somebody else were filled in with this patient, and 43 of 56 papers about two people were filed without a word."""
    from pathlib import Path

    from app import db
    papers = json.loads(Path(__file__).with_name("paper_people.json").read_text())
    lasts, hers, his = ["Bram", "Cold", "Dres", "Elm", "Farn", "Gold", "Hart"], ["Nora", "Ruth", "Clara", "Edith", "Olga"], ["Otto", "Karl", "Hugo", "Emil", "Bruno"]
    clinic, made, chosen = q(env, "SELECT clinic_id FROM users WHERE email = %s", TECH)[0]["clinic_id"], [], 0
    for kind in ("one", "two", "not"):
        for x in papers[kind]:
            n = len(made)
            (texts, whose) = x if kind == "two" else (x, "")
            a = patient(env, last=lasts[n % 7] + word(next(numbers)) + "a", first=hers[n % 5], dob=f"{1940 + n % 50}-{n % 12 + 1:02d}-{n % 27 + 1:02d}")
            g = patient(env, last=lasts[(n + 3) % 7] + word(next(numbers)) + "b", first=his[n % 5], dob=f"{1935 + n % 40}-{(n + 5) % 12 + 1:02d}-{(n + 9) % 27 + 1:02d}", sex="M")
            d, e = (dt.date.fromisoformat(y["dob"]) for y in (a, g))
            fill = dict(f=a["first_name"], l=a["last_name"], F=a["first_name"].upper(), L=a["last_name"].upper(), D=f"{d:%m/%d/%Y}", d2=f"{d.month}/{d.day}/{d:%y}", Dl=f"{d:%B} {d.day}, {d.year}", iso=d.isoformat(), dash=f"{d:%m-%d-%Y}", dot=f"{d:%m.%d.%Y}", sp=f"{d:%m %d %Y}",
                        dmy=f"{d.day} {d:%B} {d.year}", gf=g["first_name"], gl=g["last_name"], GF=g["first_name"].upper(), GL=g["last_name"].upper(), gfl=g["first_name"].lower(), gll=g["last_name"].lower(), G=f"{e:%m/%d/%Y}", Gdmy=f"{e.day} {e:%b} {e.year}")
            made.append((kind, [t.format(**fill) for t in texts], whose, a))
    with db.scoped(str(clinic), "") as conn:
        for kind, texts, whose, a in made:
            d = {"pages": [{"text": t} for t in texts]}
            r = documents._reading(d, TODAY)
            w = documents._whose(conn, d, r)
            mine = [i for i in range(len(texts)) if i not in w["leave"]]
            said = documents._differs(conn, d, r, conn.execute("SELECT * FROM patients WHERE patient_id = %s", (a["id"],)).fetchone(), mine)
            if kind == "one":
                chosen += bool(w["patient"])
                assert not w["patient"] or str(w["patient"]["patient_id"]) == a["id"], texts
            elif kind == "not" or whose == "b":
                assert w["patient"] is None and said, texts
            else:      # the other page is left out, or asked about
                assert 1 not in mine or said, texts
    assert chosen >= 44      # may only rise


def test_what_is_left_of_a_paper_for_two(env, who, key):  # noqa: F811
    a, b = patient(env), patient(env, first="Otto", sex="M")
    doc = fax(env, key, sheet(a), "Page 2. Plan: start warfarin 5 mg.", sheet(b))["document_id"]
    file_it(env, who, doc, a, pages=(0,))
    rest = next(x for x in waits(env, who, rest=True) if x["patient"] and x["patient"]["patient_id"] == b["id"])
    assert rest["leave"] == [0] and asked(env, who, rest["document_id"], b, "0,1") == ["Page 1: no patient's name could be read there. Is it about the same patient?"]      # the last page of the first patient's letter


def test_what_a_paper_leaves_open_is_ticked(env, who, key):  # noqa: F811
    a = patient(env, last="Twicehere", first="Maria", dob="1950-03-04")
    b = patient(env, last="Twicehere", first="Maria", dob="1971-11-12")
    doc = fax(env, key, "Consultation report\nESR 88, CRP 40, platelets high, seen by us")["document_id"]
    assert asked(env, who, doc, a) == ["No patient's name could be read on this paper."]
    doc = fax(env, key, "Consultation report\nPatient: Maria Twicehere\nESR 88")["document_id"]
    assert paper(env, who, doc)["patient"] is None and asked(env, who, doc, b) == ["It gives no birthday, and 2 charts here have this name."]
    p = patient(env)
    doc = fax(env, key, sheet(p, more="Sex: M"))["document_id"]
    assert paper(env, who, doc)["patient"] is None and asked(env, who, doc, p) == ["The paper speaks of a man, and this chart is a woman's."]
    doc = fax(env, key, sheet(p, last=p["last_name"] + " 2nd"))["document_id"]
    assert paper(env, who, doc)["patient"] is None


def test_the_former_name_of_somebody_else(env, who, key):  # noqa: F811
    was = {"first_name": "Nora", "last_name": "Oldnamer", "dob": "1944-02-03", "sex": "F"}
    a = patient(env, last="Oldnamer", first="Nora", dob="1944-02-03")
    assert env["client"].post(f"/patients/{a['id']}/correct", headers=who["desk"], json={**was, "last_name": "Brandnewname", "reason": "married", "was": was}).status_code == 200
    doc = fax(env, key, sheet(a))["document_id"]
    assert paper(env, who, doc)["patient"]["patient_id"] == a["id"]
    patient(env, last="Oldnamer", first="Nora", dob="1944-02-03")      # which of the two does a letter to Nora Oldnamer mean?
    assert paper(env, who, doc)["patient"] is None


def test_a_fax_sent_again_is_never_swallowed(env, who, key):  # noqa: F811
    p, b = patient(env), patient(env, first="Otto", sex="M")
    data, h = pdf(sheet(p), sheet(b)), {"Authorization": "Bearer " + key, "X-Machine": "Fax line"}
    send = lambda: env["client"].post("/machine/fax", content=data, headers=h).json()      # noqa: E731
    doc = send()["document_id"]
    file_it(env, who, doc, p)
    rest = next(x for x in waits(env, who, rest=True) if x["patient"] and x["patient"]["patient_id"] == b["id"])["document_id"]
    env["client"].post(f"/documents/{rest}/aside", headers=who["desk"], json={"reason": "not ours"})
    assert send() == {"status": "waiting", "document_id": rest} and paper(env, who, rest)
    file_it(env, who, rest, b)
    assert send()["was"] == "filed"
    page = q(env, "SELECT pages -> 0 ->> 'id' AS id FROM incoming_documents WHERE document_id = %s", doc)[0]["id"]
    env["client"].post(f"/imaging/instances/{page}/remove", headers=who["admin"], json={"reason": "wrong patient"})
    assert send()["was"] == "waiting"      # the page that was taken off waits
    words = env["client"].post("/machine/fax", content=data + b"\n%", headers=h).json()["document_id"]      # another file, one page of which stands on a chart
    assert paper(env, who, words)["again"]


def test_a_better_picture_of_a_page_waits_too_when_it_is_taken_off(env, who, key):  # noqa: F811
    import io

    from PIL import Image
    p = patient(env)
    doc = fax(env, key, sheet(p))["document_id"]
    file_it(env, who, doc, p, kind="report")
    page = q(env, "SELECT i.instance_id AS id, i.study_id AS s FROM incoming_documents d JOIN imaging_instances i USING (study_id) WHERE document_id = %s", doc)[0]
    Image.new("L", (50, 50), 200).save(out := io.BytesIO(), "PNG")
    new = env["client"].post(f"/imaging/{page['s']}/instances?replaces={page['id']}", content=out.getvalue(), headers={**who["tech"], "Content-Type": "image/png"})
    assert new.status_code == 201, new.text
    newest = q(env, "SELECT instance_id FROM imaging_instances WHERE study_id = %s AND status = 'stored'", page["s"])[0]["instance_id"]
    r = env["client"].post(f"/imaging/instances/{newest}/remove", headers=who["admin"], json={"reason": "wrong patient"})
    assert "front desk" in r.json()["message"] and len([x for x in waits(env, who) if x["note"] and p["last_name"] in x["note"]]) == 1


def test_a_fax_that_cannot_be_opened_is_heard_of(env, who, key):  # noqa: F811
    h = {"Authorization": "Bearer " + key, "X-Machine": "Fax line", "X-Fax-From": "Plano Hospital"}
    for data in (pdf(*[f"records, page {i}" for i in range(61)]), b"%PDF-1.4 damaged"):
        doc = env["client"].post("/machine/fax", content=data, headers=h).json()["document_id"]
        x = paper(env, who, doc)
        assert "Plano Hospital could not be opened" in x["note"] and "send it again" in x["note"] and x["patient"] is None
        assert env["client"].get(f"/documents/{doc}/pages/1", headers=who["desk"]).status_code == 200


@pytest.mark.parametrize("text, urgent", [
    ("Priority: Routine [ ] Urgent [x]", True), ("Priority: Routine [x] Urgent [ ]", False), ("[ ] Routine [x] Urgent", True), ("[x] Routine [ ] Urgent", False), ("Interpreter needed: No  URGENT", True), ("Latex allergy? No\nURGENT", True), ("Not urgent.", False),
    ("Plano Urgent Care\nReason: glasses", False), ("Emergency contact: Ada Lee", False), ("Routine ( ) Urgent (X)", True)])
def test_urgent_or_not(text, urgent):
    assert reading.read(["REFERRAL\n" + text], TODAY)["urgent"] is urgent


@pytest.mark.parametrize("text", ["I am referring this lady with sudden loss of vision in the right eye since this morning.", "Reason for referral: cataract evaluation,\nalso sudden loss of vision left eye since this morning",
                                  "Diagnosis: cataract\nComments: new curtain and flashes left eye", "Reason: URGENT\nacute angle closure"])
def test_alarming_words_count_wherever_they_stand(text):
    assert reading.read(["REFERRAL\n" + text], TODAY)["words"]
    assert reading.read([text + "\nTo be removed from our fax list call 555"], TODAY)["kind"] != "ad"


def test_an_urgent_report_reaches_the_doctors_now(env, who, key):  # noqa: F811
    p = patient(env)
    doc = fax(env, key, sheet(p, head="Pathology report", more="CRITICAL RESULT, URGENT\nGiant cell arteritis."))["document_id"]
    assert "sounds urgent" in file_it(env, who, doc, p, kind="report")["said"]
    assert [c["urgent"] for c in env["client"].get("/calls", headers=who["doctor"]).json() if c["patient_id"] == p["id"]] == [True]


@pytest.mark.parametrize("text, drug", [("Drug: timolol 0.5%\nDrug: latanoprost 0.005%", "timolol 0.5%; latanoprost 0.005%"), ("Medications:\n1. timolol\n2. latanoprost\nPrescriber: Dr. Lee", "timolol; latanoprost"), ("Medication: timolol 0.5%   Qty 1", "timolol 0.5%")])
def test_every_medicine_of_a_refill_request(text, drug):
    assert reading.read(["REFILL REQUEST\n" + text], TODAY)["drug"] == drug


@pytest.mark.parametrize("text", ["Medical Records Department\nRecords request fulfilled\nMRI report: optic nerve mass", "Release of information\nPathology result: melanoma"])
def test_a_result_is_never_taken_for_a_request(text):
    assert reading.read([text], TODAY)["kind"] is None


def test_only_what_the_card_offers_is_answered(env, who, key):  # noqa: F811
    p = patient(env)
    with psycopg.connect(env["owner"]) as c:
        t = c.execute("INSERT INTO tasks (clinic_id, patient_id, kind, title, role) SELECT clinic_id, %s, 'order', 'Doctor decides: MRI orbits', 'provider' FROM users WHERE email = %s RETURNING task_id", (p["id"], TECH)).fetchone()[0]
    file_it(env, who, fax(env, key, sheet(p))["document_id"], p, kind="report", answers=str(t), status=409)


def test_a_key_opens_one_thing(env, who, key):  # noqa: F811
    h = {"Authorization": "Bearer " + key, "X-Machine": "Fax line"}
    assert env["client"].get("/machine/worklist", headers=h).status_code == 401


def test_a_page_that_is_too_long_says_so():
    from app import pdf_pages
    assert pdf_pages.CUT.strip() == reading.CUT
    p = reading.read(["Patient: Nora Examplewood\nDOB: 3/4/1950\n" + "word " * 50 + pdf_pages.CUT], TODAY)
    assert "not read to its end" in reading.people(p["pages"], [0])[1][0]


def test_the_stamp_of_the_fax_line_is_not_the_paper(env):  # noqa: F811
    """A page that is one picture with a line of text above it: read by Tesseract, or said to be unread."""
    import io

    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("L", (850, 1100), 255)
    ImageDraw.Draw(img).multiline_text((60, 90), "Patient: Otto Beispiel\nDOB: 1/1/1940\nretinal detachment", fill=0, font=ImageFont.load_default(24))
    img.save(out := io.BytesIO(), "JPEG")
    j, c = out.getvalue(), b"q 612 0 0 792 0 0 cm /I Do Q BT /F1 9 Tf 40 780 Td (01/02/2027 10:22 From: Plano Family Medicine To: Eye Clinic Page 1 of 3) Tj ET"
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>", b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> /XObject << /I 6 0 R >> >> /Contents 4 0 R >>",
            b"<< /Length %d >>\nstream\n" % len(c) + c + b"\nendstream", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Type /XObject /Subtype /Image /Width 850 /Height 1100 /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n" % len(j) + j + b"\nendstream"]
    data, at = b"%PDF-1.4\n", []
    for i, x in enumerate(objs, 1):
        at.append(len(data))
        data += b"%d 0 obj\n" % i + x + b"\nendobj\n"
    data += b"xref\n0 7\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % a for a in at) + b"trailer << /Size 7 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % len(data)
    r = reading.read([documents.pages_of(data)[0]["text"]], TODAY)
    assert r["readable"] == [False] or "Beispiel" in str(r["pages"][0]["names"])


def test_looking_at_the_list_is_written_down(env, who, key):  # noqa: F811
    doc = fax(env, key, f"Patient: Zelda Nobodyhere\nDOB: 1/1/1950\nReferral, number {next(numbers)}")["document_id"]
    env["client"].get("/documents", headers=who["desk"])
    assert q(env, "SELECT 1 FROM audit_logs WHERE table_name = 'incoming_documents' AND action = 'READ' AND record_id = %s", doc)


def test_a_hostile_page_is_read_in_time():
    import time
    for bad in ("Patient: " + "A " * 9000, "Patient\n" * 2200, "1/2/1950 " * 2200, "[ ] Urgent " * 1800, "First name: " * 1600, "A" * 20000, "Patient " * 2500, "DOB " * 5000):
        t = time.time()
        reading.read([bad[:20000]], TODAY)
        assert time.time() - t < 2, bad[:20]
