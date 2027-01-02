"""Pictures that an eye machine sends by itself (migration 070): what may be filed without a person, what must wait, and that nothing is lost or filed twice. Real PostgreSQL, made-up patients and files."""
import datetime as dt
import io
import itertools
import random
import uuid

import psycopg
import pytest
from pydicom.dataset import Dataset
from pydicom.uid import generate_uid

from app import connect_machines, db, machine_pictures as mp, storage
from tests.test_phase1 import ADMIN, env, login, pytestmark  # noqa: F401

TECH, DOC, ADM, DESK = (f"{r}@demo.example" for r in ("technician", "provider", "admin", "frontdesk"))
names, rooms = itertools.count(), itertools.count()
ROOM, CLOCK = ["OCT room"], [None, 0]      # the machine; when this test began (so that "3 minutes ago" is the same moment all through it), and the clinic's hours from UTC


def new_room():
    ROOM[0] = f"OCT room {next(rooms)}"


@pytest.fixture(autouse=True)
def room():
    """A machine of its own for every test: what one machine sent before is a part of every decision."""
    CLOCK[0] = dt.datetime.now(dt.timezone.utc)
    new_room()


@pytest.fixture(scope="module", autouse=True)
def store(env, tmp_path_factory):  # noqa: F811
    CLOCK[1] = 12 - dt.datetime.now(dt.timezone.utc).hour      # the clinic of these tests lies where it is midday now: at midnight "20 minutes ago" would be another day
    with psycopg.connect(env["owner"]) as c:
        c.execute("UPDATE clinics SET time_zone = %s WHERE clinic_id = (SELECT clinic_id FROM users WHERE email = %s)", (f"Etc/GMT{-CLOCK[1]:+d}" if CLOCK[1] else "UTC", TECH))
    storage.use(storage.LocalStorage(tmp_path_factory.mktemp("machine-store")))
    yield
    storage.use(None)


@pytest.fixture(scope="module")
def key(env, tmp_path_factory):  # noqa: F811
    with psycopg.connect(env["owner"]) as c:
        clinic = c.execute("SELECT name FROM clinics JOIN users USING (clinic_id) WHERE email = %s", (TECH,)).fetchone()[0]
    path = tmp_path_factory.mktemp("key") / "machine.key"
    said = []
    assert connect_machines.main(["new", clinic, "Testing room", str(path)], said.append, env["owner"]) == 0
    k = path.read_text().strip()
    assert k not in " ".join(said) and path.stat().st_mode & 0o77 == 0
    return k


@pytest.fixture
def h(env):  # noqa: F811
    return login(env["client"], TECH)


def now():
    return (CLOCK[0] + dt.timedelta(hours=CLOCK[1])).replace(tzinfo=None, microsecond=0)


def patient(env, last=None, first="Nora", dob=None, sex="F"):  # noqa: F811
    """A made-up patient with a name and birthday of their own."""
    n = next(names)
    last = last or "Machine" + "".join(chr(97 + int(d)) for d in f"{n:04d}")
    dob = dob or f"{1930 + n % 60}-{n % 12 + 1:02d}-{n % 27 + 1:02d}"
    with psycopg.connect(env["owner"]) as c:
        pid = c.execute("INSERT INTO patients (clinic_id, first_name, last_name, dob, sex) SELECT clinic_id, %s, %s, %s, %s FROM users WHERE email = %s RETURNING patient_id", (first, last, dob, sex, TECH)).fetchone()[0]
    return {"id": str(pid), "first": first, "last": last, "dob": dob}


def visit(env, p, ago=60, status="in-progress", signed_ago=None, day=None):  # noqa: F811
    with psycopg.connect(env["owner"]) as c:
        c.execute("SELECT set_config('app.clinic_id', (SELECT clinic_id::text FROM users WHERE email = %s), true), set_config('app.user_id', (SELECT user_id::text FROM users WHERE email = %s), true)", (DOC, DOC))
        eid = c.execute("INSERT INTO encounters (clinic_id, patient_id, provider_id, status, date_of_service, created_at) SELECT clinic_id, %s, user_id, 'in-progress', %s, now() - make_interval(mins => %s) FROM users WHERE email = %s RETURNING encounter_id",
                        (p["id"], day or now().date(), ago, DOC)).fetchone()[0]
        if status == "signed":
            c.execute("UPDATE encounters SET status = 'signed', signed_at = now() - make_interval(mins => %s), signed_by = provider_id WHERE encounter_id = %s", (signed_ago or 0, eid))
        elif status != "in-progress":
            c.execute("UPDATE encounters SET status = %s, cancelled_at = now(), cancelled_by = provider_id, cancel_reason = 'opened by mistake' WHERE encounter_id = %s", (status, eid))
    return str(eid)


def scan(p, eye="R", modality="OPT", series="Macular Cube 512x128", at=None, study=None, sop=None, number=None, pn=None, dob=None, shade=0, **more):
    """One made-up DICOM file as a machine writes it. at: minutes ago, or a datetime, or None = no time."""
    from pydicom.dataset import FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian
    ds, meta = Dataset(), FileMetaDataset()
    meta.MediaStorageSOPClassUID, meta.MediaStorageSOPInstanceUID, meta.TransferSyntaxUID = "1.2.840.10008.5.1.4.1.1.77.1.5.1", sop or generate_uid(), ExplicitVRLittleEndian
    ds.file_meta = meta
    ds.SOPClassUID, ds.SOPInstanceUID, ds.StudyInstanceUID, ds.SeriesInstanceUID = meta.MediaStorageSOPClassUID, meta.MediaStorageSOPInstanceUID, study or generate_uid(), generate_uid()
    ds.Modality = modality
    if eye:
        ds.ImageLaterality = eye
    ds.SpecificCharacterSet = "ISO_IR 192"
    ds.PatientName = f"{p['last']}^{p['first']}" if pn is None else pn
    ds.PatientBirthDate = (p["dob"] if dob is None else dob).replace("-", "")
    ds.PatientID = number if number is not None else ""
    if at is not None:
        t = at if isinstance(at, dt.datetime) else now() - dt.timedelta(minutes=at)
        ds.AcquisitionDate, ds.AcquisitionTime = f"{t:%Y%m%d}", f"{t:%H%M%S}"
        ds.StudyDate, ds.StudyTime = ds.AcquisitionDate, ds.AcquisitionTime
    if series:
        ds.SeriesDescription = series
    ds.Rows = ds.Columns = 8
    ds.SamplesPerPixel, ds.PhotometricInterpretation, ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 1, "MONOCHROME2", 8, 8, 7, 0
    ds.PixelData = bytes((i + shade) % 256 for i in range(64))
    for k, v in more.items():
        setattr(ds, k, v)
    out = io.BytesIO()
    ds.save_as(out, enforce_file_format=True)
    return out.getvalue()


def send(env, key, data, machine=None, makes=None):  # noqa: F811
    r = env["client"].post("/machine/pictures", content=data, headers={"Authorization": "Bearer " + key, "X-Machine": machine or ROOM[0], "Content-Type": "application/dicom", **({"X-Makes": makes} if makes else {})})
    return r.json()["status"] if r.status_code == 201 else r.status_code


def chart(env, h, p):  # noqa: F811
    r = env["client"].get(f"/patients/{p['id']}/imaging", headers=h)
    assert r.status_code == 200, r.text
    return [s for s in r.json()["studies"] if s["instances"]] if isinstance(r.json(), dict) else [s for s in r.json() if s["instances"]]


def held(env, h, p=None):  # noqa: F811
    """What waits, for everybody or on one patient's page."""
    r = env["client"].get("/arrivals", headers=h, params={"patient_id": p["id"]} if p else {})
    assert r.status_code == 200, r.text
    return r.json()["waiting"]


def why(env, p):  # noqa: F811
    with psycopg.connect(env["owner"]) as c:
        rows = c.execute("SELECT why FROM imaging_arrivals WHERE said_dob = %s AND status = 'held' ORDER BY received_at DESC", (p["dob"],)).fetchall()
    return set(rows[0][0]) if rows else None


def file(env, h, p, group, **more):  # noqa: F811
    return env["client"].post("/arrivals/file", headers=h, json={"patient_id": p["id"], "pictures": [{"arrival_id": x["arrival_id"], "kind": x["kind"] or "oct_macula", "eye": None if x["eye"] != "unknown" else "OD"} for x in group["pictures"]], **more})


# ---------- certain: filed without anybody ----------

def test_a_certain_picture_is_on_the_visit_by_itself(env, h, key):  # noqa: F811
    p = patient(env)
    e = visit(env, p)
    study = generate_uid()
    assert [send(env, key, scan(p, eye, at=20 - n, study=study, series=s)) for n, (eye, s) in enumerate([("R", "Macular Cube"), ("L", "Macular Cube"), ("R", "Optic Disc Cube"), ("L", "Optic Disc Cube")])] == ["filed"] * 4
    got = chart(env, h, p)
    assert sorted((s["kind"], s["eye"]) for s in got) == [("oct_macula", "OD"), ("oct_macula", "OS"), ("oct_nerve", "OD"), ("oct_nerve", "OS")]
    assert {s["encounter_id"] for s in got} == {e} and all(s["sent_by"] == ROOM[0] and s["instances"][0]["identity_check"] == "match" for s in got)
    assert not held(env, h, p)
    link = env["client"].post(f"/imaging/instances/{got[0]['instances'][0]['instance_id']}/links", headers=h).json()
    assert env["client"].get(link["view_url"]).status_code == 200 and env["client"].get(link["original_url"]).content[128:132] == b"DICM"
    with psycopg.connect(env["owner"]) as c:      # the patient named in the file is not kept once it is filed
        assert c.execute("SELECT count(*) FROM imaging_arrivals WHERE status = 'filed' AND num_nonnulls(said_family, said_given, said_dob, said, said_chart) > 0").fetchone()[0] == 0


def test_kinds_and_eyes(env, h, key):  # noqa: F811
    p = patient(env)
    visit(env, p)
    assert send(env, key, scan(p, "B", "OPV", None, at=9), "Field room 1") == "filed"
    assert send(env, key, scan(p, "R", "OP", "Color Fundus", at=8), "Camera") == "filed"
    assert send(env, key, scan(p, "L", "OP", None, at=7), "Camera", "fundus_photo") == "filed"
    assert sorted((s["kind"], s["eye"]) for s in chart(env, h, p)) == [("fundus_photo", "OD"), ("fundus_photo", "OS"), ("visual_field", "OU")]


@pytest.mark.parametrize("modality,series,makes,kind", [
    ("OPT", "Macular Cube 512x128", None, "oct_macula"), ("OPT", "3D Macula(6.0x6.0mm)", None, "oct_macula"), ("OPT", "Ganglion Cell OU", None, "oct_macula"), ("OPT", "Optic Disc Cube 200x200", None, "oct_nerve"),
    ("OPT", "ONH RNFL circle", None, "oct_nerve"), ("OPT", "3D Wide Macula and Disc", None, None), ("OPT", "HD 5 Line Raster", None, None), ("OPT", "Cornea Radial", None, None), ("OPT", "Anterior Segment 5 Line", None, None),
    ("OPT", "", None, None), ("OPT", "OCTA Macula 6x6", None, None), ("OP", "Fundus", None, "fundus_photo"), ("OP", "", None, None), ("OP", "", "fundus_photo", "fundus_photo"), ("OP", "Slit lamp", "fundus_photo", None),
    ("OP", "Retina Autofluorescence", "fundus_photo", None), ("OP", "FA mid phase retina", "fundus_photo", None), ("OP", "IR reference macula", "fundus_photo", None), ("OPV", "24-2", None, "visual_field"),
    ("OPM", "Macula", None, None), ("SC", "Macula report", None, None), ("XC", "Retina", "fundus_photo", None), ("OT", "Macula", None, None)])
def test_a_kind_only_from_known_words(modality, series, makes, kind):
    import pydicom
    f = mp.facts(scan({"last": "A", "first": "B", "dob": "1950-01-01"}, modality=modality, series=series), makes)
    assert f["kind"] == kind and pydicom is not None


def test_after_the_signature(env, h, key):  # noqa: F811
    """Taken during the visit, sent after it was signed: on the chart, unread, and the signed visit is untouched."""
    p = patient(env)
    visit(env, p, 60, "signed", 2)
    assert send(env, key, scan(p, at=20)) == "filed"
    [s] = chart(env, h, p)
    assert s["encounter_id"] is None
    assert s["study_id"] in [x["study_id"] for x in env["client"].get("/imaging/unread", headers=login(env["client"], DOC)).json()]


def test_an_order_is_closed_by_the_picture(env, h, key):  # noqa: F811
    p = patient(env)
    old = visit(env, p, 60 * 24 * 30, day=now().date() - dt.timedelta(30))
    with psycopg.connect(env["owner"]) as c:
        t = c.execute("INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, role, eye, created_at) SELECT clinic_id, patient_id, encounter_id, 'order', 'OCT macula right eye', 'technician', 'OD', now() - interval '30 days' FROM encounters WHERE encounter_id = %s RETURNING task_id", (old,)).fetchone()[0]
    visit(env, p)
    assert send(env, key, scan(p, at=5)) == "filed"
    with psycopg.connect(env["owner"]) as c:
        assert c.execute("SELECT status, done_by FROM tasks WHERE task_id = %s", (t,)).fetchone() == ("done", None)


def test_our_number_makes_an_accent_certain(env, h, key):  # noqa: F811
    p = patient(env, last="Müllerin" + "x" * next(names))
    visit(env, p)
    plain = f"{p['last'].replace('ü', 'u')}^Nora"
    assert send(env, key, scan(p, pn=plain, at=6)) == "held" and why(env, p) == {"spelling"}
    assert send(env, key, scan(p, pn=plain, at=5, number=mp.number_of(p["id"]))) == "filed"
    assert chart(env, h, p)[0]["instances"][0]["identity_check"] == "by_number"


# ---------- not certain: held, with the reason ----------

def test_why_a_picture_waits(env, h, key):  # noqa: F811
    c = env["client"]
    for reason, make in {"no_eye": lambda p: scan(p, None, at=5), "no_kind": lambda p: scan(p, series="Raster", at=5), "no_time": lambda p: scan(p), "clock": lambda p: scan(p, at=-60), "before": lambda p: scan(p, at=100),
                         "nobody": lambda p: scan(p, pn=p["last"] + "^Paul", at=5), "number": lambda p: scan(p, at=5, number=mp.number_of(uuid.uuid4()))}.items():
        p = patient(env)
        visit(env, p)
        data = make(p)
        if reason == "before" and (now() - dt.timedelta(minutes=100)).date() != now().date() or reason == "clock" and (now() + dt.timedelta(minutes=60)).date() != now().date():
            continue      # around midnight these are another day
        assert send(env, key, data) == "held" and why(env, p) == {reason}, (reason, why(env, p))
        assert not chart(env, h, p)
    p = patient(env)
    assert send(env, key, scan(p, pn="", at=5)) == "held" and why(env, p) == {"no_identity"}
    assert all(g["why"] and all(len(w) > 10 for w in g["why"]) for g in held(env, h)) and c.get("/arrivals", headers=login(c, DESK)).status_code == 403


def test_no_visit_two_visits_left_or_over(env, h, key):  # noqa: F811
    a, b, d, e, f = (patient(env) for _ in range(5))
    assert send(env, key, scan(a, at=5)) == "held" and why(env, a) == {"no_visit"}
    visit(env, b), visit(env, b, 30)
    assert send(env, key, scan(b, at=5)) == "held" and why(env, b) == {"two_visits"}
    visit(env, d, 90, "signed", 40)
    assert send(env, key, scan(d, at=5)) == "held" and why(env, d) == {"over"}
    visit(env, e, 60, "cancelled")
    assert send(env, key, scan(e, at=5)) == "held" and why(env, e) == {"no_visit"}
    visit(env, f, day=now().date() - dt.timedelta(1))
    assert send(env, key, scan(f, at=5)) == "held" and why(env, f) == {"no_visit"}


def test_people_who_can_be_mistaken(env, h, key):  # noqa: F811
    a = patient(env)
    visit(env, a)
    twin = patient(env, a["last"], "Paul", a["dob"], "M")
    assert send(env, key, scan(a, at=9)) == "filed"      # the twin is not here
    visit(env, twin)
    assert send(env, key, scan(a, "L", at=8)) == "held" and why(env, a) == {"namesake"}
    new_room()
    x = patient(env)
    y = patient(env, x["last"], x["first"], "1999-09-09")      # the same full name, another birthday
    visit(env, x)
    assert send(env, key, scan(x, at=9)) == "filed"
    visit(env, y)
    assert send(env, key, scan(x, "L", at=8)) == "held" and why(env, x) == {"namesake"}
    new_room()
    b = patient(env)
    visit(env, b)
    patient(env, b["last"], b["first"], b["dob"])
    assert send(env, key, scan(b, at=5)) == "held" and why(env, b) == {"several"}
    assert len(held(env, h, b)[0]["pictures"]) == 1 and len([g for g in held(env, h) if g["dob"] == b["dob"]][0]["likely"]) == 2
    d = patient(env)
    visit(env, d)
    patient(env, d["last"] + "n", d["first"], d["dob"])      # one letter more: perhaps a second chart
    assert send(env, key, scan(d, at=5)) == "held" and "double" in why(env, d)


def test_the_machine_was_still_set_to_the_last_patient(env, h, key):  # noqa: F811
    """Right, left, and then right again: the next patient sat down. What follows is in the same doubt, until a person has said whose it is."""
    p = patient(env)
    visit(env, p)
    assert [send(env, key, scan(p, e, at=at)) for e, at in (("R", 20), ("L", 19))] == ["filed"] * 2
    assert send(env, key, scan(p, "R", at=16)) == "held" and why(env, p) == {"again"}
    assert send(env, key, scan(p, "L", at=14)) == "held" and why(env, p) == {"again"}
    assert send(env, key, scan(p, "R", at=13, series="Optic Disc Cube")) == "held" and why(env, p) == {"again"}      # a kind that had not come before
    new_room()
    q = patient(env)
    visit(env, q)
    assert send(env, key, scan(q, "R", at=40)) == "filed"
    assert send(env, key, scan(q, "L", at=25, series="Optic Disc Cube")) == "held" and why(env, q) == {"pause"}
    assert send(env, key, scan(q, "L", "OPV", None, at=24), "Field room 1") == "filed"      # another machine
    assert len(chart(env, h, p)) == 2 and len(chart(env, h, q)) == 2


def test_never_by_itself_onto_a_chart_it_was_taken_off(env, h, key):  # noqa: F811
    p = patient(env)
    visit(env, p)
    data = scan(p, at=5)
    assert send(env, key, data) == "filed" and send(env, key, data) == "already"
    [s] = chart(env, h, p)
    r = env["client"].post(f"/imaging/instances/{s['instances'][0]['instance_id']}/remove", headers=login(env["client"], DOC), json={"reason": "wrong patient"})
    assert r.status_code == 200, r.text
    [g] = held(env, h, p)      # the machine has forgotten it: the clinic's only copy waits again, with its file
    link = env["client"].post(f"/imaging/instances/{g['pictures'][0]['arrival_id']}/links", headers=h).json()
    assert why(env, p) == {"taken_off"} and env["client"].get(link["original_url"]).content == data and send(env, key, data) == "already"
    assert send(env, key, scan(p, "L", at=3)) == "held" and why(env, p) == {"left", "taken_off"}      # what comes behind it is in the same doubt
    new_room()
    p = patient(env)
    visit(env, p)
    sop = generate_uid()
    assert send(env, key, scan(p, "L", at=4, sop=sop)) == "filed"
    assert send(env, key, scan(p, "L", at=4, sop=sop, shade=3)) == "held" and why(env, p) >= {"changed"}


def test_a_read_never_goes_out_of_date_by_itself(env, h, key):  # noqa: F811
    p, study = patient(env), generate_uid()
    visit(env, p)
    assert send(env, key, scan(p, at=6, study=study)) == "filed"
    [s] = chart(env, h, p)
    doc = login(env["client"], DOC)
    assert env["client"].put(f"/imaging/{s['study_id']}", headers=doc, json={"interpretation": "No fluid", "image_revision": s["image_revision"]}).status_code == 200
    assert send(env, key, scan(p, at=5, study=study)) == "filed"
    got = {x["study_id"]: x["read_status"] for x in chart(env, h, p)}
    assert got.pop(s["study_id"]) == "current" and list(got.values()) == ["none"]


def test_a_person_has_filed_the_scan_elsewhere(env, h, key):  # noqa: F811
    """The same DICOM study, uploaded by hand to another patient: never onto two charts."""
    p, other, study = patient(env), patient(env), generate_uid()
    visit(env, p)
    sid = env["client"].post(f"/patients/{other['id']}/imaging", headers=h, json={"kind": "oct_macula", "eye": "OD"}).json()["study_id"]
    r = env["client"].post(f"/imaging/{sid}/instances", headers={**h, "Content-Type": "application/dicom"}, content=scan(other, at=5, study=study))
    assert r.status_code == 201, r.text
    assert send(env, key, scan(p, at=5, study=study)) == "held" and why(env, p) == {"clash"}
    [g] = held(env, h, p)
    assert file(env, h, p, g).status_code == 409 and not chart(env, h, p)
    # and the other way round
    new_room()
    assert send(env, key, scan(p, "L", at=4, study=(s2 := generate_uid()))) == "filed"
    sid = env["client"].post(f"/patients/{other['id']}/imaging", headers=h, json={"kind": "oct_macula", "eye": "OS"}).json()["study_id"]
    assert env["client"].post(f"/imaging/{sid}/instances", headers={**h, "Content-Type": "application/dicom"}, content=scan(other, "L", at=4, study=s2)).status_code == 409


# ---------- a person decides ----------

def test_a_person_files_what_waits(env, h, key):  # noqa: F811
    p, study = patient(env), generate_uid()
    e = visit(env, p)
    send(env, key, scan(p, None, at=6, study=study)), send(env, key, scan(p, "L", at=5, study=study, series="Raster"))
    [g] = held(env, h, p)
    assert len(g["pictures"]) == 2 and [x for x in held(env, h) if x["id"] == g["id"]][0]["likely"][0]["patient_id"] == p["id"]
    link = env["client"].post(f"/imaging/instances/{g['pictures'][0]['arrival_id']}/links", headers=h).json()
    assert env["client"].get(link["view_url"]).status_code == 200
    body = {"patient_id": p["id"], "pictures": [{"arrival_id": x["arrival_id"], "kind": "oct_macula"} for x in g["pictures"]]}
    assert env["client"].post("/arrivals/file", headers=h, json=body).status_code == 422 and len(held(env, h, p)) == 1      # one eye is missing: nothing is filed
    body["pictures"][1]["eye"] = "OD"      # the file says left
    body["pictures"][0]["eye"] = "OD"
    assert env["client"].post("/arrivals/file", headers=h, json=body).status_code == 409 and not chart(env, h, p)
    r = file(env, h, p, g)
    assert r.status_code == 200 and r.json() == {"filed": 2, "visit": 2, "chart": 0}, r.text
    assert {(s["eye"], s["encounter_id"]) for s in chart(env, h, p)} == {("OD", e), ("OS", e)} and not held(env, h, p)
    assert file(env, h, p, g).status_code == 409
    assert env["client"].get(link["view_url"]).status_code == 200      # the same picture, now on the chart


def test_another_name_needs_a_reason(env, h, key):  # noqa: F811
    p, q = patient(env), patient(env)
    visit(env, p)
    send(env, key, scan(p, pn="Test^Person", at=5))
    g = [x for x in held(env, h) if x["family"] == "Test"][0]
    r = file(env, h, p, g)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "identity_mismatch" and "Test" not in r.text
    token = r.json()["detail"]["confirmation"]
    assert file(env, h, q, g, confirmation=token, reason="typed wrong at the machine").status_code == 409      # the yes was for another patient
    assert file(env, h, p, g, confirmation=token).status_code == 422
    assert file(env, h, p, g, confirmation=token, reason="typed wrong at the machine").status_code == 200
    i = chart(env, h, p)[0]["instances"][0]
    assert i["identity_check"] == "mismatch_confirmed" and i["identity_detail"]["confirmation"]["reason"] == "typed wrong at the machine"


def test_put_aside_and_back(env, h, key):  # noqa: F811
    p = patient(env)
    data = scan(p, at=5)
    send(env, key, data)
    [g] = held(env, h, p)
    ids = [g["pictures"][0]["arrival_id"]]
    c = env["client"]
    assert c.post("/arrivals/put-aside", headers=h, json={"arrival_ids": ids, "reason": " "}).status_code == 422
    assert c.post("/arrivals/put-aside", headers=h, json={"arrival_ids": ids, "reason": "Test picture"}).status_code == 200 and not held(env, h, p)
    assert file(env, h, p, g).status_code == 409 and c.post(f"/imaging/instances/{ids[0]}/links", headers=h).status_code == 404
    assert c.post("/arrivals/put-aside", headers=h, json={"arrival_ids": ids}).status_code == 200 and len(held(env, h, p)) == 1
    c.post("/arrivals/put-aside", headers=h, json={"arrival_ids": ids, "reason": "Test picture"})
    assert send(env, key, data) == "held" and len(held(env, h, p)) == 1      # sent once more from the machine


def test_who_sees_what_waits(env, h, key):  # noqa: F811
    c, doc = env["client"], login(env["client"], DOC)
    p = patient(env)
    send(env, key, scan(p, at=5))
    assert p["last"] in [g["family"] for g in held(env, h)] and p["last"] not in [g["family"] for g in held(env, doc)] and len(held(env, doc, p)) == 1
    n = c.get("/arrivals/news", headers=doc, params={"patient_id": p["id"]}).json()
    assert n == {"images": 0, "held": 1}
    file(env, h, p, held(env, h, p)[0])
    after = c.get("/arrivals/news", headers=doc, params={"patient_id": p["id"]}).json()
    assert after["held"] == 0 and after["images"] > 0
    with psycopg.connect(env["owner"]) as o:
        other = o.execute("SELECT clinic_id FROM clinics WHERE clinic_id <> (SELECT clinic_id FROM users WHERE email = %s) LIMIT 1", (DOC,)).fetchone()[0]
    with db.scoped(other, "") as conn:      # another clinic sees nothing of it
        assert conn.execute("SELECT count(*) AS n FROM imaging_arrivals").fetchone()["n"] == 0
    with pytest.raises(psycopg.errors.InsufficientPrivilege), db.scoped(other, "") as conn:      # the API itself cannot read the keys
        conn.execute("SELECT * FROM machine_keys")


# ---------- nothing is lost, nothing twice ----------

def test_the_store_is_down(env, h, key, monkeypatch):  # noqa: F811
    p = patient(env)
    visit(env, p)
    data = scan(p, at=5)
    good = storage.LocalStorage.put

    def half(self, k, *a):
        if k.endswith("preview"):
            raise storage.StorageError("full")
        return good(self, k, *a)
    monkeypatch.setattr(storage.LocalStorage, "put", half)
    assert send(env, key, data) == 503 and not chart(env, h, p) and not held(env, h, p)
    monkeypatch.setattr(storage.LocalStorage, "put", good)
    assert send(env, key, data) == "filed" and send(env, key, data) == "already" and len(chart(env, h, p)) == 1


def test_the_same_file_many_times_at_once(env, h, key):  # noqa: F811
    from concurrent.futures import ThreadPoolExecutor
    p = patient(env)
    visit(env, p)
    data = scan(p, at=5)
    with ThreadPoolExecutor(6) as pool:
        got = list(pool.map(lambda _: send(env, key, data), range(6)))
    assert sorted(got) == ["already"] * 5 + ["filed"]
    [s] = chart(env, h, p)
    assert len(s["instances"]) == 1


def test_filed_between_two_questions(env, h, key, monkeypatch):  # noqa: F811
    """Is it on a chart? Is it waiting? Asked one after the other, a picture filed in between stood in neither, and its second copy waited for a person (seen once on GitHub)."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from app import machine_pictures as mp
    p = patient(env)
    visit(env, p)
    data = scan(p, at=5)
    stored, looked, filed = threading.Event(), threading.Event(), threading.Event()
    decide, plain = mp.decide, psycopg.Connection.execute

    def waits(*a):      # the first copy: its file is stored, and it is filed only once the second one has asked its first question
        if not stored.is_set():
            stored.set()
            assert looked.wait(10)
        return decide(*a)

    def asks(self, query, *a, **k):
        got = plain(self, query, *a, **k)
        if stored.is_set() and not looked.is_set() and "FROM imaging_instances WHERE sop_instance_uid" in str(query):
            looked.set()
            assert filed.wait(10)
        return got
    monkeypatch.setattr(mp, "decide", waits)
    monkeypatch.setattr(psycopg.Connection, "execute", asks)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(send, env, key, data)
        first.add_done_callback(lambda _: filed.set())
        assert stored.wait(10)
        second = pool.submit(send, env, key, data)
        assert (first.result(), second.result()) == ("filed", "already")
    assert looked.is_set() and len(chart(env, h, p)) == 1 and not held(env, h, p)


def test_a_file_that_cannot_be_read_is_told(env, key):  # noqa: F811
    p = patient(env)
    assert send(env, key, b"nonsense") == 415 and send(env, key, scan(p, modality="CT", at=5)) == 415 and send(env, key, scan(p, modality="CT", at=5)) == 415
    tasks = [t for t in env["client"].get("/tasks", headers=login(env["client"], ADM)).json() if t["title"] == f"Pictures from {ROOM[0]} do not arrive"]
    assert len(tasks) == 2 and not any(p["last"] in t["detail"] for t in tasks)


def test_only_with_a_key_and_not_in_production(env, key, h, monkeypatch):  # noqa: F811
    c, p = env["client"], patient(env)
    assert send(env, "aem_" + "x" * 43, scan(p, at=5)) == 401 and send(env, h["Authorization"][7:], scan(p, at=5)) == 401
    assert c.get("/machine/worklist").status_code == 401 and c.get("/arrivals", headers={"Authorization": "Bearer " + key}).status_code == 401
    monkeypatch.setenv("APP_MODE", "production")
    assert send(env, key, scan(p, at=5)) == 404 and connect_machines.main(["list"], lambda _: None, env["owner"]) == 1
    monkeypatch.delenv("APP_MODE")
    with psycopg.connect(env["owner"]) as o:
        kid = str(o.execute("SELECT key_id FROM machine_keys").fetchone()[0])
    try:
        assert connect_machines.main(["off", kid], lambda _: None, env["owner"]) == 0 and send(env, key, scan(p, at=5)) == 401
    finally:
        with psycopg.connect(env["owner"]) as o:
            o.execute("UPDATE machine_keys SET disabled_at = NULL")


def test_the_worklist_names_who_is_here(env, key):  # noqa: F811
    p, gone = patient(env, last="O'Work^list"), patient(env)
    visit(env, p), visit(env, gone, 60, "signed", 1)
    rows = env["client"].get("/machine/worklist", headers={"Authorization": "Bearer " + key, "X-Machine": "OCT room 2"}).json()
    [w] = [r for r in rows if r["family"] == "O'Work list"]
    assert mp.chart_of(w["number"]) == p["id"] and p["id"] not in str(w) and gone["last"] not in str(rows) and w["study_uid"].startswith("2.25.") and len(w["study_uid"]) <= 64
    assert send(env, key, scan(p, at=5, number=w["number"], study=w["study_uid"], pn=f"{w['family']}^{w['given']}")) == "filed"


# ---------- random clinics against what is true ----------

def test_random_days_never_file_onto_the_wrong_patient(env, h, key):  # noqa: F811
    """Patients with look-alikes, machines left on the last patient, missing eyes and wrong clocks. Whatever is filed by itself names exactly that patient, is the eye and kind the file says, and is on a visit of its time."""
    rng = random.Random(int(__import__("os").environ.get("SEED", 7)))
    people = []
    for n in range(24):
        last, dob = f"Random{chr(97 + (n if n < 16 else 8 + n // 2))}", f"19{40 + (n if n < 16 else 8 + n // 2)}-05-{rng.choice([11, 11, 12])}"      # the last eight are pairs
        p = patient(env, last, rng.choice(["Ann", "Anna", "Paul"]), dob)
        if rng.random() < .8:
            p["visit"], p["open"] = visit(env, p, ago := rng.choice([60, 130, 130])), ago
        people.append(p)
    truth, t = {}, 125.0
    for p in rng.sample(people, len(people)) + rng.sample(people, 6):      # one sitting after the other, on two machines; a few come back
        room, number = rng.choice(["One", "Two"]), rng.choice(["", "", mp.number_of(p["id"]), mp.number_of(p["id"]), mp.number_of(rng.choice(people)["id"])])
        modality, series = rng.choice([("OPT", "Macula"), ("OPT", "Optic Disc"), ("OPT", "Line"), ("OPV", "24-2"), ("OP", "Fundus")])
        for eye in rng.choice([["R", "L"], ["R", "L"], ["B"], ["R", None]]):
            t -= rng.choice([.5, 1])
            sop, at = generate_uid(), now() - dt.timedelta(minutes=t)
            truth[sop] = (p, eye, t, modality, series)
            assert send(env, key, scan(p, eye, modality, series, at=at, sop=sop, number=number), room) in ("filed", "held")
        t -= rng.choice([2, 4])
    with psycopg.connect(env["owner"]) as c:
        rows = c.execute("SELECT i.sop_instance_uid, s.patient_id::text, s.eye, i.laterality, s.kind, s.encounter_id::text FROM imaging_instances i JOIN imaging_studies s USING (study_id) WHERE i.sop_instance_uid = ANY(%s)", (list(truth),)).fetchall()
        assert c.execute("SELECT count(*) FROM imaging_arrivals WHERE sop_uid = ANY(%s)", (list(truth),)).fetchone()[0] == len(truth)
    assert len(rows) >= 5
    for sop, pid, study_eye, lat, kind, enc in rows:
        p, eye, at, modality, series = truth[sop]
        twins = [q for q in people if q["last"] == p["last"] and q["dob"] == p["dob"] and q["id"] != p["id"]]
        assert pid == p["id"] and study_eye == lat == {"R": "OD", "L": "OS", "B": "OU"}[eye] and enc == p["visit"] and at <= p["open"] + 15
        assert kind == {"Macula": "oct_macula", "Optic Disc": "oct_nerve", "24-2": "visual_field", "Fundus": "fundus_photo"}[series]
        assert not any(q["first"] == p["first"] or "visit" in q for q in twins)


def test_what_waits_is_in_the_backup(env, h, key, tmp_path):  # noqa: F811
    """A held picture is on no chart, and it is the only copy the clinic has here. After a restore the machines' keys are off: one that was switched off since would work again."""
    from app import backup
    from tests.test_backup import dburl, keypair
    p = patient(env)
    data = scan(p, at=5)
    assert send(env, key, data) == "held"
    identity, recipient = keypair(tmp_path)
    folder, problems = backup.create(tmp_path / "copies", recipient, env["owner"], storage.backend())
    assert problems == []
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute("DROP DATABASE IF EXISTS ehr_machine_restored WITH (FORCE)")
        c.execute("CREATE DATABASE ehr_machine_restored")
    url, new = dburl("ehr_machine_restored"), storage.LocalStorage(tmp_path / "new")
    assert backup.restore(folder, identity, url, new)[1] == []
    with psycopg.connect(url) as c:
        k = c.execute("SELECT object_key FROM imaging_arrivals WHERE said_dob = %s", (p["dob"],)).fetchone()[0]
        assert new.get(k) == data and c.execute("SELECT count(*) FROM machine_keys WHERE disabled_at IS NULL").fetchone()[0] == 0
        assert "eye machines' connection is switched off" in c.execute("SELECT string_agg(detail, '') FROM tasks WHERE role = 'admin'").fetchone()[0]
