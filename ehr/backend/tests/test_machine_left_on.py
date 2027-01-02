"""The worst that pictures which arrive by themselves can do: the machine is still set to the last patient, and the next one's pictures go onto that chart. And what a separate reviewer walked past in the first
version (2027-01-01): every test here was a fault once. Real PostgreSQL, made-up patients and files."""
import datetime as dt
import os
import random
import uuid

import psycopg
import pytest
from pydicom.dataset import Dataset
from pydicom.sequence import Sequence
from pydicom.uid import generate_uid

from app import machine_pictures as mp, storage
from tests.test_machine_pictures import ADM, DOC, TECH, chart, env, file, h, held, key, login, new_room, now, patient, pytestmark, CLOCK, ROOM, room, scan, send, store, visit, why  # noqa: F401


def give(env, h, p, g):  # noqa: F811
    """A person who was there says whose they are, and why they are sure if the file names somebody else."""
    r = file(env, h, p, g)
    if r.status_code == 409 and isinstance(r.json()["detail"], dict):
        r = file(env, h, p, g, confirmation=r.json()["detail"]["confirmation"], reason="I took them")
    return r


def two(env):  # noqa: F811
    p, q = patient(env), patient(env)
    visit(env, p), visit(env, q)
    return p, q


def checks(env, p):  # noqa: F811
    with psycopg.connect(env["owner"]) as c:
        return [t[0] for t in c.execute("SELECT detail FROM tasks WHERE patient_id = %s AND status = 'open' AND role = 'provider' AND urgent AND title LIKE 'Check that%%'", (p["id"],)).fetchall()]


def test_the_next_patient_under_the_same_study_number(env, h, key):  # noqa: F811
    """One study number per entry of the machine's list: the pictures of both patients carry it, and a person must be able to tell them apart."""
    (p, q), study = two(env), generate_uid()
    assert [send(env, key, scan(p, e, at=at, study=study)) for e, at in (("R", 20), ("L", 19), ("R", 15), ("L", 14))] == ["filed", "filed", "held", "held"]
    [g] = held(env, h, p)
    assert g["doubt"] and give(env, h, q, g).json() == {"filed": 2, "visit": 2, "chart": 0}
    assert len(chart(env, h, p)) == len(chart(env, h, q)) == 2
    assert send(env, key, scan(p, "R", at=13, study=study, series="Optic Disc Cube")) == "held" and why(env, p) == {"left", "pause"}
    [g] = held(env, h, p)
    assert give(env, h, p, g).status_code == 200 and len(chart(env, h, p)) == 3


def test_what_a_person_has_said_is_not_forgotten(env, h, key):  # noqa: F811
    p, q = two(env)
    assert [send(env, key, scan(p, e, at=at, series=s)) for e, at, s in (("R", 12, "Macula"), ("L", 11, "Macula"), ("R", 8, "5 Line"))] == ["filed", "filed", "held"]
    assert send(env, key, scan(p, "L", at=7, series="Optic Disc")) == "filed"      # nobody has said anything yet
    [g] = held(env, h, p)
    assert give(env, h, q, g).status_code == 200
    assert send(env, key, scan(p, "R", at=6, series="Optic Disc")) == "held" and why(env, p) == {"left"}
    [words] = checks(env, p)      # and the one that had filed itself behind it is to be looked at, by its time
    assert f"{now() - dt.timedelta(minutes=7):%H:%M}" in words and "L" not in [s["eye"] for s in chart(env, h, q)]
    new_room()      # put aside counts as much
    r, _ = two(env)
    send(env, key, scan(r, None, at=9))
    env["client"].post("/arrivals/put-aside", headers=h, json={"arrival_ids": [held(env, h, r)[0]["pictures"][0]["arrival_id"]], "reason": "not hers"})
    assert send(env, key, scan(r, "R", at=8)) == "held" and why(env, r) == {"left"}


def test_the_newest_first(env, h, key):  # noqa: F811
    """Sent in the evening, the newest first: the first one cannot be known to be the next patient's, but it is not left standing without a word."""
    p, _ = two(env)
    assert [send(env, key, scan(p, e, at=at)) for e, at in (("L", 14), ("R", 15), ("L", 29), ("R", 30))] == ["filed", "held", "held", "held"]
    assert "order" in why(env, p) and "pause" in why(env, p) and len(checks(env, p)) == 1


def test_a_clock_without_seconds(env, h, key):  # noqa: F811
    p, _ = two(env)
    t = (now() - dt.timedelta(minutes=20)).replace(second=0)
    u = t + dt.timedelta(minutes=4)
    assert [send(env, key, scan(p, e, at=x)) for e, x in (("R", t), ("L", t), ("R", u), ("L", u))] == ["filed", "filed", "held", "held"] and "again" in why(env, p)


def test_only_one_eye_was_done(env, h, key):  # noqa: F811
    """The last patient's right eye only, then the next one's right eye: nothing but the time speaks against it. A second try within a minute or two is one."""
    p, _ = two(env)
    assert [send(env, key, scan(p, "R", at=at)) for at in (20, 19, 16)] == ["filed", "filed", "held"] and why(env, p) == {"again"}


def test_another_patient_in_between(env, h, key):  # noqa: F811
    p, q = two(env)
    assert [send(env, key, scan(x, e, at=at)) for x, e, at in ((p, "R", 9), (q, "R", 8), (p, "L", 7))] == ["filed", "filed", "held"] and why(env, p) == {"between"}
    assert send(env, key, scan(q, "L", at=6)) == "held" and why(env, q) == {"between"}


def test_a_visual_field_takes_its_time(env, h, key):  # noqa: F811
    p, _ = two(env)
    assert [send(env, key, scan(p, e, "OPV", "24-2", at=at), "Field room 1") for e, at in (("R", 30), ("L", 21), ("R", 12))] == ["filed", "filed", "held"]


def test_days_with_a_forgetful_operator(env, h, key):  # noqa: F811
    """Whole days at one machine; for one patient in four nobody changes the name. In order, in the evening, and with a clock that knows no seconds. None of this can be seen with certainty: the numbers are
    those of the signs in _somebody_else, and may only get better."""
    rng, wrong, forgotten, needless, right, told = random.Random(int(os.environ.get("SEED", 1))), 0, 0, 0, 0, 0
    for mode in ("in order", "newest first", "minutes only"):
        people, out, t, setto = [patient(env) for _ in range(20)], [], 290.0, None
        for p in people:
            visit(env, p, ago=300)
        for p in people:
            setto = named = setto if setto and rng.random() < .25 else p
            for s in rng.choice([["Macular Cube"], ["Macular Cube", "Optic Disc Cube"], ["Optic Disc Cube"]]):
                for e in ("R", "L"):
                    t -= rng.choice([.5, 1, 1.5])
                    at = now() - dt.timedelta(minutes=t)
                    if at.date() == now().date():
                        out.append((p, named, scan(named, e, at=at.replace(second=0) if mode == "minutes only" else at, series=s)))
            t -= rng.choice([2, 4, 6])
        got = [(p, named, send(env, key, d, machine=f"{mode} {uuid.uuid4().hex[:6]}"[:0] or mode)) for p, named, d in (reversed(out) if mode == "newest first" else out)]
        assert {r for *_, r in got} <= {"filed", "held"}
        bad = {named["id"]: named for p, named, r in got if p is not named and r == "filed"}
        wrong += sum(p is not named and r == "filed" for p, named, r in got)
        forgotten += sum(p is not named for p, named, _ in got)
        needless += sum(p is named and r == "held" for p, named, r in got if mode != "newest first")
        right += sum(p is named for p, named, _ in got if mode != "newest first")
        told += sum(bool(checks(env, x)) for x in bad.values())
        if mode == "newest first":
            assert told >= len(bad) - 1, "a picture that filed itself wrongly in the evening is found when the older ones come"
    print("SIGNS", {"wrong": wrong, "forgotten": forgotten, "needless": needless, "right": right, "told": told})
    assert wrong <= max(3, forgotten * .2) and needless <= right * .15


def mixed(env, h, key, say):  # noqa: F811
    """P's nerve, then Q's macula under P's name at once (looks like P's own), then Q's nerve, which is held. `say` = what a person does with the held ones. Answers the times the physicians are told to check."""
    new_room()
    p, q = two(env)
    at = now() - dt.timedelta(minutes=9)
    sent = [send(env, key, scan(p, e, at=at + dt.timedelta(minutes=n), series=s)) for n, (e, s) in enumerate((e, s) for s in ("Optic Disc", "Macula", "Optic Disc ") for e in "RL")]
    assert sent[:4] == ["filed"] * 4 and sent[4:] == ["held"] * 2, sent
    say(p, q)
    return p, q, {f"{at + dt.timedelta(minutes=n):%H:%M}" for n in range(4)}


def test_the_earlier_ones_are_in_doubt_too(env, h, key):  # noqa: F811
    for say in (lambda p, q: [give(env, h, q, g) for g in held(env, h, p)],
                lambda p, q: env["client"].post("/arrivals/put-aside", headers=h, json={"arrival_ids": [x["arrival_id"] for g in held(env, h, p) for x in g["pictures"]], "reason": "the next patient's"})):
        p, q, times = mixed(env, h, key, say)
        [words] = checks(env, p)
        assert all(t in words for t in times), (times, words)
        assert not checks(env, q)


def test_taking_one_off_names_the_others(env, h, key):  # noqa: F811
    p, _ = two(env)
    assert [send(env, key, scan(p, e, at=at)) for e, at in (("R", 5), ("L", 4))] == ["filed"] * 2
    doc = login(env["client"], DOC)
    first = next(s["instances"][0]["instance_id"] for s in chart(env, h, p) if s["eye"] == "OD")
    words = env["client"].post(f"/imaging/instances/{first}/remove", headers=doc, json={"reason": "not hers at all"}).json()["message"]
    assert f"1 more from {ROOM[0]} filed itself on this chart that day" in words and f"{now() - dt.timedelta(minutes=4):%H:%M}" in words
    # taken off by mistake, and put back: nothing of it stays
    [g] = held(env, h, p)
    assert file(env, h, p, g).status_code == 200 and send(env, key, scan(p, "L", at=3)) == "filed"


def test_a_name_corrected_at_the_machine(env, h, key):  # noqa: F811
    """Sent again under the right name: the wrong chart is told, and once it is off there, the corrected one can be filed."""
    (p, q), sop = two(env), generate_uid()
    assert send(env, key, scan(p, "R", at=4, sop=sop)) == "filed" and send(env, key, scan(q, "R", at=4, sop=sop)) == "held"
    assert why(env, q) == {"renamed"} and held(env, h, q)[0]["doubt"]
    with psycopg.connect(env["owner"]) as c:
        [[title, urgent]] = c.execute("SELECT title, urgent FROM tasks WHERE patient_id = %s AND status = 'open'", (p["id"],)).fetchall()
    assert urgent and "sent again under another patient's name" in title and q["last"] not in title
    r = file(env, h, q, held(env, h, q)[0])
    assert r.status_code == 409 and p["last"] in r.json()["detail"]
    one = chart(env, h, p)[0]["instances"][0]["instance_id"]
    assert "newer version" in env["client"].post(f"/imaging/instances/{one}/remove", headers=login(env["client"], DOC), json={"reason": "the name was corrected"}).json()["message"]
    assert not held(env, h, p) and file(env, h, q, held(env, h, q)[0]).status_code == 200 and len(chart(env, h, q)) == 1
    assert not [i for s in chart(env, h, p) for i in s["instances"] if i["status"] == "stored"]


def test_the_order_within_one_sitting(env, h, key):  # noqa: F811
    """Many machines send the left eye first, or as they like: no reason to ask, as long as it comes at once. Hours later it may be a whole day, the newest first."""
    p, _ = two(env)
    assert [send(env, key, scan(p, e, at=at, series=s)) for e, at, s in (("L", 4, "Macula"), ("R", 5, "Macula"), ("L", 2, "Optic Disc"), ("R", 3, "Optic Disc"))] == ["filed"] * 4
    new_room()
    q, _ = two(env)
    assert [send(env, key, scan(q, e, at=at)) for e, at in (("L", 40), ("R", 41))] == ["filed", "held"] and why(env, q) == {"order"}


def test_beside_a_scan_uploaded_by_hand(env, h, key):  # noqa: F811
    p, _ = two(env)
    study = generate_uid()
    sid = env["client"].post(f"/patients/{p['id']}/imaging", headers=h, json={"kind": "oct_macula", "eye": "OD"}).json()["study_id"]
    assert env["client"].post(f"/imaging/{sid}/instances", headers={**h, "Content-Type": "application/dicom"}, content=scan(p, at=5, study=study)).status_code == 201
    assert send(env, key, scan(p, "L", at=4, study=study)) == "held" and why(env, p) == {"clash"}
    assert file(env, h, p, held(env, h, p)[0]).status_code == 200 and {s["eye"] for s in chart(env, h, p)} == {"OD", "OS"}


@pytest.mark.parametrize("more", [{"series": "Macula \u5de6"}, {"StudyDescription": "OCT O.S."}, {"StudyDescription": "OCT O. S."}, {"StudyDescription": "OCT LT eye"}, {"StudyDescription": "OCT \u5de6"}, {"ImageComments": "ojo izquierdo"}])
def test_an_eye_in_other_words(env, h, key, more):  # noqa: F811
    p, _ = two(env)
    assert send(env, key, scan(p, "R", at=5, **more)) == "held"
    [g] = [g for g in held(env, h, p) if g["family"] == p["last"]]
    assert g["pictures"][0]["eye"] == "unknown" and not chart(env, h, p)


def test_letters_nobody_knows_are_no_kind():
    assert mp.kind_of("OP", mp._words("\u524d\u773c\u90e8"), "fundus_photo") is None and mp.kind_of("OP", mp._words("Fundus O.D."), None) == "fundus_photo"


def test_one_card_never_holds_two_sittings(env, h, key):  # noqa: F811
    (p, _), study = two(env), generate_uid()
    for e, at in (("R", 30), ("R", 36), ("L", 35)):
        send(env, key, scan(p, e, at=at, study=study, dob="19000101"))
    assert sorted(len(g["pictures"]) for g in held(env, h) if g["family"] == p["last"]) == [1, 2]


# ---------- what the file says about itself ----------

def stamp(t):
    return f"{t:%Y%m%d%H%M%S}"


def test_when_it_was_taken(env, h, key):  # noqa: F811
    """An OCT is dated by AcquisitionDateTime. The time of the study, of the export, or two that disagree are not the picture's."""
    def one(ago, **more):
        new_room()
        p = patient(env)
        visit(env, p)
        return send(env, key, scan(p, **({"AcquisitionDateTime": stamp(now() - dt.timedelta(minutes=ago))} if ago else {}), **more)), why(env, p)
    new, old = now() - dt.timedelta(minutes=5), now() - dt.timedelta(days=200)
    date = lambda k, t: {k + "Date": f"{t:%Y%m%d}", k + "Time": f"{t:%H%M%S}"}      # noqa: E731
    assert one(5) == ("filed", None) and one(5, **date("Content", new), **date("Study", new)) == ("filed", None)
    assert one(200 * 24 * 60, **date("Content", new), **date("Study", old))[1] >= {"time", "no_visit"}
    for only in ("Content", "Study"):
        assert one(0, **date(only, new)) == ("held", {"time"})
    assert one(5, **date("Study", old)) == ("held", {"time"}) and one(5, **date("Acquisition", new - dt.timedelta(minutes=3))) == ("held", {"time"})
    here, far = f"{CLOCK[1]:+03d}00", f"{CLOCK[1] + (5 if CLOCK[1] < 5 else -5):+03d}00"
    assert one(5, TimezoneOffsetFromUTC=far) == ("held", {"clock"}) and one(5, TimezoneOffsetFromUTC=here) == ("filed", None)
    new_room()
    p = patient(env)
    visit(env, p)
    assert send(env, key, scan(p, AcquisitionDateTime=stamp(new) + ".000000" + far)) == "held" and why(env, p) == {"clock"}
    new_room()
    p = patient(env)      # a pause is seen by it, too
    visit(env, p)
    assert [send(env, key, scan(p, e, AcquisitionDateTime=stamp(now() - dt.timedelta(minutes=at)), **date("Study", now() - dt.timedelta(minutes=50)))) for e, at in (("R", 49), ("L", 20))] == ["filed", "held"]


def region(words):
    m = Dataset()
    m.CodeValue, m.CodingSchemeDesignator, m.CodeMeaning = "7771000", "SCT", words
    a = Dataset()
    a.CodeValue, a.CodingSchemeDesignator, a.CodeMeaning, a.AnatomicRegionModifierSequence = "82859000", "SCT", "Macula", Sequence([m])
    return Sequence([a])


def frames(eye):
    f, s = Dataset(), Dataset()
    f.FrameLaterality = eye
    s.FrameAnatomySequence = Sequence([f])
    return Sequence([s])


@pytest.mark.parametrize("more,ok", [({"series": "Macula OS"}, False), ({"series": "Macula Left Eye"}, False), ({"series": "Macula L"}, False), ({"StudyDescription": "OCT left eye"}, False), ({"SharedFunctionalGroupsSequence": frames("L")}, False),
                                     ({"PerFrameFunctionalGroupsSequence": frames("L")}, False), ({"AnatomicRegionSequence": region("Left")}, False), ({"Laterality": "B"}, False),
                                     ({"series": "Macula OD"}, True), ({"series": "Macula OU"}, True), ({"SharedFunctionalGroupsSequence": frames("R")}, True), ({"AnatomicRegionSequence": region("Right")}, True)])
def test_two_eyes_named_for_one_picture(env, h, key, more, ok):  # noqa: F811
    p = patient(env)
    visit(env, p)
    assert send(env, key, scan(p, "R", at=5, **more)) == ("filed" if ok else "held")
    if not ok:
        assert why(env, p) == {"eye_said"} and held(env, h, p)[0]["pictures"][0]["eye"] == "unknown"      # nobody is shown one of the two as if it were known: a person says it
        assert file(env, h, p, held(env, h, p)[0]).status_code == 200 and chart(env, h, p)[0]["eye"] == "OD"


@pytest.mark.parametrize("modality,series,makes", [("OP", "Ant Seg Color", "fundus_photo"), ("OP", "Color Ext", "fundus_photo"), ("OP", "Conjunctiva", "fundus_photo"), ("OP", "Red Reflex", "fundus_photo"), ("OP", "Macular Cube", None),
                                                   ("OP", "LSLO Macula", None), ("OP", "Fundus AF", None), ("OP", "Fundus FAF", "fundus_photo"), ("OPT", "AngioPlex Macula 3x3", None), ("OPT", "Macula En Face", None),
                                                   ("OPT", "HD Angio Macula", None), ("OPT", "Macula Report", None), ("OPT", "AS-OCT Macula lens", None)])
def test_an_unknown_word_is_no_kind(modality, series, makes):
    assert mp.facts(scan({"last": "A", "first": "B", "dob": "1950-01-01"}, modality=modality, series=series), makes)["kind"] is None


def test_the_light_of_a_photo():
    def kind(*light):
        return mp.facts(scan({"last": "A", "first": "B", "dob": "1950-01-01"}, modality="OP", series="Fundus", ImageType=["ORIGINAL", "PRIMARY", *light]), None)["kind"]
    assert kind() == kind("COLOR") == "fundus_photo" and kind("FLUORESCEIN") is None and kind("REDFREE") is None


def test_more_to_a_name(env, h, key):  # noqa: F811
    p = patient(env, first="Ann")
    visit(env, p)
    f = p["last"]
    for pn, reason in ((f"{f}^Ann^A\\Doe^Bob", {"no_identity", "name"}), (f"{f}^Ann=佐藤^花子", {"name"}), (f"{f}^Ann^^^Jr", {"name"}), (f"{f}^Ann^Zoe", {"spelling"})):
        new_room()
        assert send(env, key, scan(p, at=5, pn=pn)) == "held" and reason <= why(env, p) <= reason | {"again"}, (pn, why(env, p))
    q = patient(env)
    assert send(env, key, scan(p, at=5, number=mp.number_of(q["id"]).lower())) == "held" and "number" in why(env, p)
    new_room()
    z = patient(env, first="Ann Zoe")
    visit(env, z)
    assert send(env, key, scan(z, at=5, pn=f"{z['last']}^Ann^Zoe^Dr")) == "filed"


def test_the_number_of_another_chart(env, h, key):  # noqa: F811
    """No name in the file, but the number of Q's chart from our own list: onto P's chart only with a reason."""
    p, q = two(env)
    send(env, key, scan(q, at=5, pn="", dob="", number=mp.number_of(q["id"])))
    [g] = held(env, h, q)
    r = file(env, h, p, g)
    assert r.status_code == 409 and r.json()["detail"]["conflicts"] == ["patient_number"] and "patient number in the file is not" in r.json()["detail"]["message"]
    assert file(env, h, q, g).status_code == 200


# ---------- nothing is lost ----------

def test_while_somebody_uploads_it(env, h, key, monkeypatch):  # noqa: F811
    """A person uploads the same file by hand, and it fails. "We have it" said to the machine in between would have lost the picture."""
    p = patient(env)
    visit(env, p)
    d, st, said = scan(p, at=5), storage.backend(), []
    sid = env["client"].post(f"/patients/{p['id']}/imaging", headers=h, json={"kind": "oct_macula", "eye": "OD"}).json()["study_id"]
    real = st.put

    def put(*_):
        monkeypatch.setattr(st, "put", real)
        said.append(send(env, key, d))
        raise storage.StorageError("down")
    monkeypatch.setattr(st, "put", put)
    assert env["client"].post(f"/imaging/{sid}/instances", headers={**h, "Content-Type": "application/dicom"}, content=d).status_code == 503
    assert said == [503] and send(env, key, d) in ("filed", "held")


def test_taken_off_while_the_store_is_down(env, h, key, monkeypatch):  # noqa: F811
    p = patient(env)
    visit(env, p)
    send(env, key, scan(p, at=5))
    [s] = chart(env, h, p)
    url, doc = f"/imaging/instances/{s['instances'][0]['instance_id']}/remove", login(env["client"], DOC)

    def down(*_):
        raise storage.StorageError("down")
    with monkeypatch.context() as m:
        m.setattr(storage.LocalStorage, "get", down)
        assert env["client"].post(url, headers=doc, json={"reason": "wrong patient"}).status_code == 503 and len(chart(env, h, p)) == 1
    r = env["client"].post(url, headers=doc, json={"reason": "wrong patient"})
    assert r.status_code == 200 and "waits" in r.json()["message"]
    q = patient(env)
    visit(env, q)
    assert give(env, h, q, held(env, h, p)[0]).status_code == 200 and len(chart(env, h, q)) == 1


def test_put_aside_is_found_again(env, h, key):  # noqa: F811
    c, p = env["client"], patient(env)
    send(env, key, scan(p, at=5))
    ids = [held(env, h, p)[0]["pictures"][0]["arrival_id"]]
    c.post("/arrivals/put-aside", headers=h, json={"arrival_ids": ids, "reason": "a test"})
    assert c.get("/arrivals", headers=h).json()["aside"] >= 1
    [g] = [g for g in c.get("/arrivals/aside", headers=h).json() if g["family"] == p["last"]]
    assert g["reason"] == "a test" and g["by"] and [x["arrival_id"] for x in g["pictures"]] == ids
    assert c.post("/arrivals/put-aside", headers=h, json={"arrival_ids": ids}).status_code == 200 and ids[0] in [x["arrival_id"] for g in held(env, h, p) for x in g["pictures"]]


def test_every_refusal_is_told(env, key):  # noqa: F811
    p = patient(env)
    visit(env, p)
    assert send(env, key, scan(p, at=5, SeriesNumber="3000000000")) == "filed"      # a number too large is left out, a NUL too: no reason to lose a picture
    assert send(env, key, scan(p, "L", at=4, series="Macu\x00la")) == "filed"
    before = len(env["client"].get("/tasks", headers=login(env["client"], ADM)).json())
    assert send(env, key, scan(p, at=5, InstitutionName="x", AcquisitionDate="00010101", AcquisitionTime="1")) in ("held", 422)
    assert send(env, key, b"") in (400, 415, 422)
    assert len(env["client"].get("/tasks", headers=login(env["client"], ADM)).json()) > before


def test_a_small_file_that_unpacks_to_a_large_one(env, key):  # noqa: F811
    import io
    import pydicom
    from pydicom.uid import DeflatedExplicitVRLittleEndian
    ds = pydicom.dcmread(io.BytesIO(scan(patient(env), at=5)))
    ds.Rows = ds.Columns = 1000
    ds.NumberOfFrames, ds.PixelData = 20, bytes(20_000_000)
    ds.file_meta.TransferSyntaxUID = DeflatedExplicitVRLittleEndian
    out = io.BytesIO()
    ds.save_as(out, enforce_file_format=True)
    assert len(out.getvalue()) < 100_000 and send(env, key, out.getvalue()) == 415


def test_hundreds_of_them(env, h, key):  # noqa: F811
    """The list is asked for every 20 seconds: quick, and the newest are never hidden behind the oldest. On the patient's own page all of theirs."""
    import time
    with psycopg.connect(env["owner"]) as c:
        c.execute("INSERT INTO imaging_arrivals (clinic_id, status, machine, sop_uid, study_uid, sha256, object_key, modality, eye, said_family, said_given, said_dob, said, info, why, received_at) SELECT u.clinic_id, 'held', 'many', '9.1.' || n, '9.2.' || n, "
                  "lpad(to_hex(n), 64, '0'), 'many/' || n, 'OPT', 'OD', 'Ln' || n, 'Fn' || n, date '1930-01-01' + n * 7, '{\"names\": [], \"dob\": null}', '{\"metadata\": {}}', '{no_visit}', now() - interval '2 hours' FROM users u, generate_series(1, 520) n WHERE email = %s", (TECH,))
    try:
        p = patient(env)
        send(env, key, scan(p, at=5))
        t = time.time()
        r = env["client"].get("/arrivals", headers=h).json()
        assert time.time() - t < 4 and r["older"] >= 20 and len(held(env, h, p)) == 1
        mine = next(g for g in r["waiting"] if g["family"] == p["last"])
        assert mine["likely"][0]["patient_id"] == p["id"]
        late = r["waiting"][-1]
        assert late["likely"] is None and env["client"].get("/arrivals/likely", headers=h, params={"arrival_id": late["id"]}).json() == []
    finally:
        with psycopg.connect(env["owner"]) as c:
            c.execute("DELETE FROM imaging_arrivals WHERE machine = 'many'")
