"""Glaucoma and retina on one screen (app/glance.py): which numbers of the physician's own words are drawn over time, and which never are. Made-up patients only."""
import datetime as dt
import json
import random
import uuid

import psycopg
import pytest

from app import glance, over_time
from tests.test_integrity import h  # noqa: F401
from tests.test_look_up import CHART, D, T, V1, V2, V3, note, scan
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_recap import back

TODAY = D(2026, 12, 25)


def read(box, words, eye="OD"):
    return glance.numbers(box, glance.BOXES.get(box, glance.READS.get(box)), words, eye)


@pytest.mark.parametrize("box, words, want", [
    ("optic_nerve", "0.6 cup, intact rim", {"cup": "0.6"}), ("optic_nerve", "0.65", {"cup": "0.65"}), ("optic_nerve", "C/D 0.7, inferior notch", {"cup": "0.7"}), ("optic_nerve", "c/d ratio of .45", {"cup": ".45"}),
    ("optic_nerve", "cup to disc 0.8, thin inferior rim; disc hemorrhage inferotemporally", {"cup": "0.8"}), ("optic_nerve", "0.7 cup, inferior thinning; average RNFL 74 µm", {"cup": "0.7", "rnfl": "74"}),
    ("optic_nerve", "RNFL average 81", {"rnfl": "81"}), ("optic_nerve", "0.5 right eye", {"cup": "0.5"}),
    ("visual_fields", "superior arcuate defect, 24-2 MD -6.2 dB", {"md": "-6.2", "test": "24-2"}), ("visual_fields", "HVF 24-2: MD −3.10 dB (p < 2%), PSD 2.4 dB, VFI 92%. Reliable.", {"md": "-3.10", "test": "24-2"}),
    ("visual_fields", "MD: +0.4", {"md": "+0.4", "test": None}), ("visual_fields", "10-2 mean deviation -9.8, dense superior paracentral scotoma", {"md": "-9.8", "test": "10-2"}),
    ("macula", "trace subretinal fluid; OCT CST 312 µm", {"cst": "312"}), ("macula", "dry, central macular thickness 268 microns", {"cst": "268"}), ("macula", "2+ drusen, no fluid, CMT: 291", {"cst": "291"}),
    ("oct_macula", "No fluid. CST 255 µm.", {"cst": "255"}), ("visual_field", "nasal step, MD -2.8", {"md": "-2.8", "test": None}), ("oct_nerve", "Average RNFL 88 µm, inferior thinning", {"rnfl": "88"})])
def test_numbers_that_are_drawn(box, words, want):
    assert read(box, words) == want


@pytest.mark.parametrize("box, words", [
    # another day, another eye, another person, a doubt, a goal, a change
    ("optic_nerve", "0.6, was 0.4 last year"), ("optic_nerve", "0.6 per outside notes"), ("optic_nerve", "0.4 to 0.5"), ("optic_nerve", "0.4-0.5"), ("optic_nerve", "0.6 h x 0.7 v"), ("optic_nerve", "0.6 x 0.7"), ("optic_nerve", "0.6, left 0.8"),
    ("optic_nerve", "0.7 in the left eye"), ("optic_nerve", "about 0.6"), ("optic_nerve", "0.6?"), ("optic_nerve", "> 0.6"), ("optic_nerve", "~0.6"), ("optic_nerve", "not 0.6"), ("optic_nerve", "0.6 previously"), ("optic_nerve", "0.5 disc diameters of atrophy"),
    ("optic_nerve", "father's cup 0.9"), ("optic_nerve", "no 0.6 cup"), ("optic_nerve", "1.6"), ("optic_nerve", "0.01"), ("optic_nerve", "rim 0.1 inferiorly, cup 0.8"), ("optic_nerve", "RNFL 74"), ("optic_nerve", "inferior RNFL 62 µm"), ("optic_nerve", "average RNFL 74, was 80"),
    ("optic_nerve", "average RNFL 740"), ("optic_nerve", "0.6 mm"), ("optic_nerve", "60% cup"), ("optic_nerve", ""), ("optic_nerve", "pink, healthy rim"),
    ("visual_fields", "MD 6.2 dB"), ("visual_fields", "MD - 6.2"), ("visual_fields", "MD-6.2"), ("visual_fields", "MD -6.2, was -4"), ("visual_fields", "MD -6.2, unreliable"), ("visual_fields", "MD -6.2, high false positives 33%"), ("visual_fields", "24-2 and 10-2, MD -6.2"),
    ("visual_fields", "MD -62"), ("visual_fields", "Dr. Kim, MD -2"), ("visual_fields", "MD goal -6"), ("visual_fields", "MD -3 to -6"), ("visual_fields", "full to confrontation"), ("visual_fields", "30-2 MD -3, learning effect"), ("visual_fields", "MD 1 of 2 -4.0"),
    ("macula", "312 µm"), ("macula", "CST 312, was 420"), ("macula", "CST 420 -> 312"), ("macula", "CST 312 before the injection"), ("macula", "CST down 312"), ("macula", "CST 3120"), ("macula", "CST 31"), ("macula", "CST about 300"), ("macula", "CST OS 312"), ("macula", "drusen, central thickness of the cornea 540"),
    ("macula", "CST 312%"), ("macula", "CST 312 segmentation error"), ("macula", "CST 312 / 290"), ("vessels", "0.6")])
def test_numbers_that_are_only_words(box, words):
    assert read(box, words) == {}


def test_whatever_stands_beside_a_number_it_is_drawn_only_when_every_word_is_known():
    """A second account from the outside: one strange word, number or sign anywhere in the box, and there is no point on the curve."""
    r, good = random.Random(5), {"optic_nerve": ["0.6 cup, intact rim", "c/d 0.7 with inferior notch"], "visual_fields": ["nasal step, 24-2 MD -4.2 dB"], "macula": ["dry, OCT CST 280 µm"]}
    strange = ["was", "last", "left", "os", "ou", "both", "other", "prior", "previous", "ago", "not", "if", "until", "about", "approximately", "outside", "mother", "maybe", "possible", "goal", "target", "error", "artifact", "unreliable", "?", "<", "~", "0.9", "-7", "400", "vs", "than",
               "improved", "worse", "yesterday", "repeat", "zebra", "ß", "右"]
    for _ in range(600):
        box = r.choice(list(good)); words = r.choice(good[box]).split()      # noqa: E702
        assert read(box, " ".join(words))
        words.insert(r.randint(0, len(words)), r.choice(strange))
        assert read(box, " ".join(words)) == {}, words


def one(side="OD", files=(), **k):
    return glance.build({**CHART, **k}, TODAY, files)[side]


def test_the_exam_of_each_signed_visit_in_the_physicians_words():
    notes = [note(V1, {"optic_nerve_od": "0.5 cup", "optic_nerve_os": "0.6 cup"}), note(V2, {"optic_nerve_od": "0.5 cup", "macula_od": "flat"}, unchanged={"optic_nerve_od": "2025-09-10"}), note(V3, {"optic_nerve_od": "0.6 cup", "iop_od": "16"}), note(V3, {"text": "That was the LEFT eye."}, "amendment", 2)]
    a = one(notes=notes)
    assert [(e["on"], e["words"], e["from"], e["corrected"]) for e in a["exams"]] == [
        ("2025-09-10", {"optic_nerve": "0.5 cup"}, {}, False), ("2026-03-10", {"optic_nerve": "0.5 cup", "macula": "flat"}, {"optic_nerve": "2025-09-10"}, False), ("2026-09-12", {"optic_nerve": "0.6 cup"}, {}, True)]
    assert [(p["on"], p["raw"], p["corrected"]) for p in a["cup"]] == [("2025-09-10", "0.5", False), ("2026-09-12", "0.6", True)]      # what was taken over was not measured that day
    assert [p["raw"] for p in one("OS", notes=notes)["cup"]] == ["0.6"]


def test_scans_and_their_numbers():
    rows = [scan("oct_macula", "OD", T(2026, 5, 1), "No fluid. CST 260 µm."), scan("oct_macula", "OU", T(2026, 6, 1), "CST 999"), scan("oct_macula", "OD", T(2026, 7, 1), "CST 300", read_outdated_at=T(2026, 7, 2)), scan("oct_macula", "OS", T(2026, 8, 1), "CST 270"),
            scan("fundus_photo", "NA", T(2026, 9, 1)), scan("oct_macula", "OD", T(2026, 10, 1), "CST 240", no_images_left=True), {**scan("oct_macula", "OD", None, "CST 250"), "created_at": T(2026, 11, 1)}]
    a = one(imaging=rows)
    assert [(s["on"], s["eye"], s["read"], s["outdated"], s["dated"]) for s in a["scans"]] == [("2026-05-01", "OD", "No fluid. CST 260 µm.", False, True), ("2026-06-01", "OU", "CST 999", False, True), ("2026-07-01", "OD", None, True, True), ("2026-09-01", None, None, False, True), ("2026-11-01", "OD", "CST 250", False, False)]
    assert [(p["on"], p["value"], p["source"]) for p in a["cst"]] == [("2026-05-01", 260.0, "read")]      # not of both eyes, not out of date, not without a day of its own
    assert [p["value"] for p in one("OS", imaging=rows)["cst"]] == [270.0]


def test_one_measurement_written_down_three_times_is_one_point():
    notes = [note(V1, {"visual_fields_od": "nasal step, 24-2 MD -4.2 dB"}), note(V2, {"visual_fields_od": "24-2 MD -5.0 dB"})]
    files = [{"eye": "OD", "on": D(2025, 9, 10), "line": "24-2, SITA Standard: MD -4.21 dB (p < 2%), PSD 3.1 dB. Fixation losses 1/14."}, {"eye": "OD", "on": D(2026, 3, 10), "line": "24-2: MD -7.9 dB."}, {"eye": "OS", "on": D(2026, 3, 10), "line": "MD 1.5 dB."},
             {"eye": "OD", "on": D(2026, 4, 1), "line": "24-2: MD not clear in the file (more than one set of healthy eyes), VFI 90%."}]
    md = one(notes=notes, files=files, imaging=[scan("visual_field", "OD", T(2025, 9, 10), "Nasal step. MD -4.2 dB.")])["md"]
    assert [(p["on"], p["value"], p["source"], p["test"]) for p in md] == [("2025-09-10", -4.2, "note", "24-2"), ("2026-03-10", -5.0, "note", "24-2"), ("2026-03-10", -7.9, "file", "24-2")]      # two that differ are both there
    assert [(p["value"], p["test"]) for p in one("OS", notes=notes, files=files)["md"]] == [(1.5, None)]


def test_what_the_assistant_draws_is_the_same_as_before():
    a, b = glance.build(CHART, TODAY), over_time.build(CHART, TODAY)
    assert {e: {k: a[e][k] for k in b[e]} for e in ("OD", "OS")} == {e: b[e] for e in ("OD", "OS")} and a["today"] == b["today"]
    empty = glance.build({"encounters": [], "notes": [], "medications": [], "treatments": []}, TODAY)["OD"]
    assert all(v == [] for v in empty.values()) and {"exams", "scans", "cup", "rnfl", "md", "cst"} <= set(empty)


def test_the_route_reads_the_machines_own_numbers_only_when_the_patient_and_eye_are_sure(env, h):      # noqa: F811
    pid, eid = back(env, h, 100, iop_od=24, iop_os=20)
    with psycopg.connect(env["owner"]) as conn:
        clinic, user = conn.execute("SELECT clinic_id, provider_id FROM encounters WHERE encounter_id = %s", (eid,)).fetchone()
        for n, (check, side, source, status) in enumerate([("match", "OD", "file", "stored"), ("mismatch_confirmed", "OD", "file", "stored"), ("match", "OS", "uploader", "stored"), ("incomplete", "OS", "file", "stored"), ("match", "OS", "file", "uploading")]):
            sid = conn.execute("INSERT INTO imaging_studies (clinic_id, patient_id, kind, eye, study_at, created_by) VALUES (%s, %s, 'visual_field', %s, %s, %s) RETURNING study_id", (clinic, pid, side, T(2026, 1, 1 + n), user)).fetchone()[0]
            conn.execute("INSERT INTO imaging_instances (clinic_id, study_id, format, content_type, size_bytes, sha256, laterality, laterality_source, identity_check, metadata, object_key, status, created_by) "
                         "VALUES (%s, %s, 'dicom', 'application/dicom', 1, %s, %s, %s, %s, %s, %s, 'uploading', %s)", (clinic, sid, f"{uuid.uuid4().hex}{uuid.uuid4().hex}", side, source, check, json.dumps({"VisualField": f"24-2: MD -{n + 1}.5 dB."}), str(uuid.uuid4()), user))
            if status == "stored":
                conn.execute("UPDATE imaging_instances SET status = 'stored' WHERE study_id = %s", (sid,))
    got = env["client"].get(f"/patients/{pid}/over-time", headers=h["provider"])
    assert got.status_code == 200, got.text
    assert [(p["value"], p["source"], p["test"]) for p in got.json()["OD"]["md"]] == [(-1.5, "file", "24-2")] and got.json()["OS"]["md"] == []
    assert env["client"].get(f"/patients/{pid}/over-time", headers=h["technician"]).status_code == 403


@pytest.mark.parametrize("seed", range(60))
def test_random_charts_lose_nothing(seed):
    """Every word of a signed exam is in the answer, and every point of a curve is a number that was written in that box on that day."""
    r, day0 = random.Random(seed), D(2023, 1, 1)
    truth, encounters, notes = {"OD": {}, "OS": {}}, [], []
    for n in range(r.randint(0, 12)):
        v, on, f = uuid.UUID(int=n + 1), day0 + dt.timedelta(days=n * 40 + r.randint(0, 30)), {}
        encounters.append(dict(encounter_id=v, date_of_service=on, status=r.choice(["signed", "billed", "in-progress"])))
        for side in ("OD", "OS"):
            kept = {}
            if r.random() < .7: f[f"optic_nerve_{side.lower()}"] = x = r.choice(["0.{} cup", "c/d 0.{}, inferior notch", "0.{}, was 0.3"]).format(r.randint(3, 9)); kept["optic_nerve"] = x      # noqa: E701, E702
            if r.random() < .5: f[f"macula_{side.lower()}"] = x = r.choice(["CST {}", "no fluid, CST {} µm", "CST {} other eye"]).format(r.randint(200, 600)); kept["macula"] = x      # noqa: E701, E702
            if kept and encounters[-1]["status"] != "in-progress":
                truth[side][str(on)] = kept
        notes.append(note(v, f))
    out = glance.build({"encounters": encounters, "notes": notes, "medications": [], "treatments": []}, TODAY)
    for side in ("OD", "OS"):
        assert {e["on"]: e["words"] for e in out[side]["exams"]} == truth[side]
        want = [(on, w["optic_nerve"]) for on, w in sorted(truth[side].items()) if "optic_nerve" in w and "was" not in w["optic_nerve"]]
        assert [p["on"] for p in out[side]["cup"]] == [on for on, _ in want] and all(p["raw"] in w for p, (_, w) in zip(out[side]["cup"], want))
        want = [(on, w["macula"]) for on, w in sorted(truth[side].items()) if "macula" in w and "other" not in w["macula"]]
        assert [(p["on"], f"{p['value']:.0f}" in w) for p, (_, w) in zip(out[side]["cst"], want)] == [(on, True) for on, _ in want]


@pytest.mark.parametrize("box, words", [   # what the separate reviewer got drawn: a part of the disc as the cup, one sector as the average, an unreliable or another test
    *[("optic_nerve", w) for w in ("thin rim 0.1", "notch, rim 0.05 inferiorly", "healthy rim 0.1 temporal", "0.3 disc hemorrhage", "0.5 ppa", "PPA 0.3 temporal", "peripapillary atrophy .5 disc", "notch 0.5", "inferior average RNFL 62, superior full",
                                   "superior RNFL average 95", "temporal mean RNFL 55 µm", "average RNFL 62 inferior")],
    *[("visual_fields", w) for w in ("superior hemifield MD -9.1 dB, inferior full", "no reliable field, MD -4.2", "24-2C MD -3.0", "MD +4.2")], *[("macula", w) for w in ("inferior CMT 312", "CMT 410 temporal, fovea dry", "inferior CST 340, central dry")]])
def test_a_part_is_not_the_whole(box, words):
    assert glance.numbers(box, glance.BOXES[box], words, "OD") == {}


def test_what_is_only_in_words_is_named():
    exams = [{"on": "2026-01-02", "words": {"visual_fields": "24-2 MD -3.0"}, "from": {}, "corrected": False}, {"on": "2026-06-02", "words": {"visual_fields": "MD 14.2, much worse", "optic_nerve": "cup 0.8 or 0.9", "macula": "drusen"}, "from": {}, "corrected": False},
             {"on": "2026-07-02", "words": {"visual_fields": "MD 14.2, much worse"}, "from": {"visual_fields": "2026-06-02"}, "corrected": False}]
    got = glance._series(exams, [], [{"eye": "OD", "on": "2026-08-01", "line": "24-2, name of the test not fully read: MD -4.21 dB"}, {"eye": "OS", "on": "2026-08-02", "line": "24-2: MD -4.21 dB"}], "OD")
    assert [p["value"] for p in got["md"]] == [-3.0] and sorted((u["on"], u["kind"]) for u in got["unread"]) == [("2026-06-02", "cup"), ("2026-06-02", "md"), ("2026-08-01", "md")]


def test_a_scan_without_an_eye_stands_with_both():
    scan = {"study_id": "s", "eye": "unknown", "kind": "oct_macula", "interpretation": "CST 312", "read_outdated_at": None, "encounter_id": None, "study_local": None, "study_at": None, "created_at": dt.datetime(2026, 5, 1, tzinfo=dt.timezone.utc), "has_images": True}
    for eye in ("OD", "OS"):
        assert [(s["eye"], s["read"]) for s in glance._scans({"encounters": [], "imaging": [scan]}, eye)] == [(None, "CST 312")]
