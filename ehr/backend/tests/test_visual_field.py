"""The field machine's DICOM file (app/visual_field.py): its eye, its numbers, a picture drawn from its points. Made-up files after the DICOM standard; never tried with a real machine's."""
import io

import pytest

from app import dicom, visual_field as vf
from tests.test_imaging import dcm, study, up
from tests.test_integrity import h  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401


def ds_(**kw):
    from pydicom.dataset import Dataset
    d = Dataset()
    for k, v in kw.items():
        setattr(d, k, v)
    return d


code = lambda s, v="1": ds_(CodeValue=v, CodingSchemeDesignator="DCM", CodeMeaning=s)      # noqa: E731
GRID = [(x, y) for y, n in ((21, 9), (15, 15), (9, 21), (3, 27), (-3, 27), (-9, 21), (-15, 15), (-21, 9)) for x in range(max(-n, -21), n + 1, 6)]      # 54 points, as on the left eye


def field(eye="L", change=None, points=True, **kw):
    """A 24-2 of one eye with a superior nasal loss, as a complete file."""
    import pydicom
    ds = pydicom.dcmread(io.BytesIO(dcm(modality="OPV", image_lat=None, pixels=False, **kw)))
    ds.MeasurementLaterality = eye
    ds.PerformedProcedureStepStartDate, ds.PerformedProcedureStepStartTime, ds.ContentDate = "20261130", "093000", "20261215"
    ds.PerformedProtocolCodeSequence = [code("Visual Field 24-2 Test Pattern"), code("SITA Standard Test Strategy")]
    ds.ResultsNormalsSequence = [ds_(GlobalDeviationFromNormal=-4.21, LocalizedDeviationFromNormal=3.1, GlobalDeviationProbabilitySequence=[ds_(GlobalDeviationProbability=2.0)],
                                     LocalizedDeviationProbabilitySequence=[ds_(LocalizedDeviationProbability=0.5)])]
    ds.VisualFieldGlobalResultsIndexSequence = [
        ds_(DataObservationSequence=[ds_(ConceptNameCodeSequence=[code("Visual Field Index")], NumericValue="92", MeasurementUnitsCodeSequence=[code("percent", "%")])]),
        ds_(DataObservationSequence=[ds_(ConceptNameCodeSequence=[code("Glaucoma Hemifield Test")], ConceptCodeSequence=[code("Outside normal limits")])])]
    ds.FixationSequence = [ds_(FixationCheckedQuantity=14, PatientNotProperlyFixatedQuantity=1)]
    ds.VisualFieldCatchTrialSequence = [ds_(FalsePositivesEstimateFlag="YES", FalsePositivesEstimate=2.0, FalseNegativesEstimateFlag="NO", FalseNegativesQuantity=1, NegativeCatchTrialsQuantity=8)]
    if points:
        ds.VisualFieldTestPointSequence = [
            ds_(VisualFieldTestPointXCoordinate=float(x), VisualFieldTestPointYCoordinate=float(y), StimulusResults="NOT SEEN" if (bad := x > 8 and y > 8) and x > 14 else "SEEN", SensitivityValue=0.0 if bad else 29.0,
                VisualFieldTestPointNormalsSequence=[ds_(GeneralizedDefectCorrectedSensitivityDeviationFlag="YES", GeneralizedDefectCorrectedSensitivityDeviationValue=-17.0 if bad else -0.3,
                                                         GeneralizedDefectCorrectedSensitivityDeviationProbabilityValue=0.5 if bad else 50.0)]) for x, y in GRID]
    if change:
        change(ds)
    out = io.BytesIO()
    ds.save_as(out, enforce_file_format=True)
    return out.getvalue()


LINE = "24-2, SITA Standard: MD -4.21 dB (p < 2%), PSD 3.1 dB (p < 0.5%), VFI 92%, GHT Outside normal limits. Fixation losses 1/14, false positives 2%, false negatives 1/8."


def read(**kw):
    return dicom.inspect(field(**kw), "application/dicom")


def test_the_numbers_the_eye_and_the_day_of_the_test():
    i = read()
    assert i["metadata"]["VisualField"] == LINE and i["laterality"] == "OS" and i["metadata"]["AcquisitionDateTime"] == "2026-11-30T09:30:00"
    assert read(eye="R")["laterality"] == "OD" and read(eye="B")["laterality"] == "OU"


def test_a_picture_is_drawn_from_the_points():
    from PIL import Image
    i = read()
    im = Image.open(io.BytesIO(i["preview"]))
    assert im.size == (1500, 860) and len(GRID) == 54 and i["preview_note"] == vf.NOTE
    dark = lambda box: sum(p < 128 for p in im.crop(box).get_flattened_data())      # noqa: E731
    assert dark((1120, 110, 1470, 460)) > 2 * dark((770, 460, 1120, 810))      # the loss of this field is up and to the right, and so is the black in the picture
    none = read(points=False)
    assert none["preview"] is None and none["metadata"]["VisualField"] == LINE


def test_a_file_that_contradicts_itself_about_the_eye():
    for name, v in (("ImageLaterality", "R"), ("Laterality", "R")):
        with pytest.raises(dicom.Refused, match="contradicts"):
            read(change=lambda d: setattr(d, name, v))
    with pytest.raises(dicom.Refused, match="contradicts"):
        read(eye="B", change=lambda d: setattr(d, "Laterality", "R"))
    with pytest.raises(dicom.Refused, match="laterality"):
        read(eye="X")
    assert read(change=lambda d: setattr(d, "Laterality", "L"))["laterality"] == "OS"
    assert read(eye="", change=lambda d: delattr(d, "MeasurementLaterality"))["laterality"] == "unknown"


def test_what_is_impossible_or_ambiguous_is_left_out():
    norm = lambda d: d.ResultsNormalsSequence[0]      # noqa: E731
    assert "MD" not in read(change=lambda d: setattr(norm(d), "GlobalDeviationFromNormal", float("nan")))["metadata"]["VisualField"]
    assert "MD" not in read(change=lambda d: setattr(norm(d), "GlobalDeviationFromNormal", 4000.0))["metadata"]["VisualField"]
    two = read(change=lambda d: d.ResultsNormalsSequence.append(ds_(GlobalDeviationFromNormal=-9.0)))["metadata"]["VisualField"]      # two sets of healthy eyes
    assert "MD not clear in the file" in two and "4.21" not in two
    assert "reliability not clear" in read(change=lambda d: d.VisualFieldCatchTrialSequence.append(ds_(FalsePositivesEstimateFlag="YES", FalsePositivesEstimate=40.0)))["metadata"]["VisualField"]
    assert "VFI" not in read(change=lambda d: setattr(d.VisualFieldGlobalResultsIndexSequence[0].DataObservationSequence[0], "NumericValue", "920"))["metadata"]["VisualField"]
    assert "Fixation" not in read(change=lambda d: setattr(d.FixationSequence[0], "PatientNotProperlyFixatedQuantity", 20))["metadata"]["VisualField"]
    assert "MD -4.21 dB, PSD" in read(change=lambda d: setattr(norm(d).GlobalDeviationProbabilitySequence[0], "GlobalDeviationProbability", 0.0))["metadata"]["VisualField"]
    assert read(change=lambda d: setattr(d.VisualFieldTestPointSequence[3], "VisualFieldTestPointXCoordinate", float("inf")))["preview"] is None      # a hole in the picture would look like a field
    assert read(change=lambda d: setattr(d, "VisualFieldTestPointSequence", d.VisualFieldTestPointSequence[:] * 20))["preview"] is None


def drawn(monkeypatch, change):
    """(the words written on the picture, how many rectangles were filled, how many framed)"""
    from PIL import ImageDraw
    words, filled, framed = [], [], []
    text, rect = ImageDraw.ImageDraw.text, ImageDraw.ImageDraw.rectangle
    with monkeypatch.context() as m:
        m.setattr(ImageDraw.ImageDraw, "text", lambda s, at, t, *a, **k: (words.append(t), text(s, at, t, *a, **k))[1])
        m.setattr(ImageDraw.ImageDraw, "rectangle", lambda s, box, fill=None, *a, **k: ((framed if fill is None else filled).append(box), rect(s, box, fill, *a, **k))[1])
        assert read(change=change)["preview"]
    return words, len(filled), len(framed)


def test_a_point_that_lacks_something_never_looks_healthy(monkeypatch):
    """Found by a reviewer: bad points without a deviation vanished from the right half, those without a rarity stood there unshaded, and one rarity of 0 took the shading off all others."""
    n = lambda p: p.VisualFieldTestPointNormalsSequence[0]      # noqa: E731
    P = "GeneralizedDefectCorrectedSensitivityDeviationProbabilityValue"
    bad = lambda d: [p for p in d.VisualFieldTestPointSequence if n(p).GeneralizedDefectCorrectedSensitivityDeviationValue < -5]      # noqa: E731
    words, filled, framed = drawn(monkeypatch, lambda d: None)
    assert (filled, framed) == (6, 0) and "?" not in words and not any("?" in w or "Framed" in w or "complete" in w for w in words)
    words, filled, framed = drawn(monkeypatch, lambda d: [delattr(p, "VisualFieldTestPointNormalsSequence") for p in bad(d)])
    assert words.count("?") == 6 and any("no deviation in the file (6)" in w for w in words)
    words, filled, framed = drawn(monkeypatch, lambda d: [delattr(n(p), P) for p in bad(d)[:2]])
    assert (filled, framed) == (4, 2) and any("not said how rare (2)" in w for w in words)
    words, filled, framed = drawn(monkeypatch, lambda d: setattr(n(d.VisualFieldTestPointSequence[0]), P, 0.0))
    assert (filled, framed) == (6, 1)
    words, *_ = drawn(monkeypatch, lambda d: setattr(d, "VisualFieldTestPointSequence", [p for p in d.VisualFieldTestPointSequence if p not in bad(d)]))
    assert any("Not complete: 48 points" in w for w in words)


def test_a_point_tested_twice_shows_the_lower_value(monkeypatch):
    def twice(d):
        import copy
        q = copy.deepcopy(d.VisualFieldTestPointSequence[0])
        q.SensitivityValue = 3.0
        d.VisualFieldTestPointSequence.append(q)
    words, *_ = drawn(monkeypatch, twice)
    assert "3" in words and "55 points" not in " ".join(words) and any("1 tested twice" in w for w in words)


@pytest.mark.parametrize("pattern,strategy,shown", [("24-2 Blue on Yellow", "Full Threshold", "24-2 Blue on Yellow, Full Threshold:"), ("24-2", "SITA-SWAP", "24-2, SITA SWAP:"), ("FDT 24-2", "ZEST", "FDT 24-2, ZEST:"),
                                                    ("24-2 Stimulus Size V", "SITA Faster", "24-2 Stimulus Size V, SITA Faster:"), ("24-2", "Flubbo", "24-2, name of the test not fully read:")])
def test_the_kind_of_test_is_never_named_in_part(pattern, strategy, shown):
    def other(d):
        d.PerformedProtocolCodeSequence = [code(f"Visual Field {pattern} Test Pattern"), code(f"{strategy} Test Strategy")]
    assert read(change=other)["metadata"]["VisualField"].startswith(shown)


@pytest.mark.parametrize("healthy", [0.4, -0.3, -2.0])
def test_rarities_that_cannot_be_percent_shade_nothing(monkeypatch, healthy):
    def fractions(d):
        for p in d.VisualFieldTestPointSequence:
            m = p.VisualFieldTestPointNormalsSequence[0]
            m.GeneralizedDefectCorrectedSensitivityDeviationProbabilityValue /= 100
            if m.GeneralizedDefectCorrectedSensitivityDeviationValue > -5:
                m.GeneralizedDefectCorrectedSensitivityDeviationValue = healthy
    words, filled, _ = drawn(monkeypatch, fractions)
    assert filled == 0 and any("how rare is not clear" in w for w in words)
    said = read(change=fractions)["metadata"]["VisualField"]
    assert "p <" not in said and "false positives" not in said and "MD -4.21 dB, PSD 3.1 dB" in said


def test_only_known_words_of_a_file_are_shown(monkeypatch):
    def named(d):
        d.PerformedProtocolCodeSequence = [code("Visual Field 24-2 Test Pattern for Otto Beispiel"), code("<b>Otto</b> SITA Fast Test Strategy")]
        d.VisualFieldGlobalResultsIndexSequence[1].DataObservationSequence[0].ConceptCodeSequence = [code("Otto Beispiel")]
    assert read(change=named)["metadata"]["VisualField"].startswith("24-2, SITA Fast, name of the test not fully read: MD") and "GHT not read" in read(change=named)["metadata"]["VisualField"] and "Otto" not in read(change=named)["metadata"]["VisualField"]
    assert not any("Otto" in w or "Synthetic" in w for w in drawn(monkeypatch, named)[0])


def test_without_the_day_of_the_test_the_picture_says_so(monkeypatch):
    assert any("does not say the day of the test" in w for w in drawn(monkeypatch, lambda d: delattr(d, "PerformedProcedureStepStartDate"))[0])


def test_an_unknown_eye_in_one_place_does_not_hide_the_one_that_is_said():
    assert read(eye="R", change=lambda d: setattr(d, "ImageLaterality", "U"))["laterality"] == "OD" and read(eye="U")["laterality"] == "unknown"


def test_an_empty_visual_field_is_stored_as_before():
    i = dicom.inspect(dcm(modality="OPV", pixels=False), "application/dicom")
    assert i["preview"] is None and not i["metadata"]["VisualField"] and "no image" in i["preview_note"]


def test_filed_with_its_eye_and_shown_with_its_picture(env, h):
    c = env["client"]
    ada = next(p for p in c.post("/patients/search", headers=h["technician"], json={"q": "Synthetic"}).json() if p["first_name"] == "Ada")["patient_id"]
    s = c.post(f"/patients/{ada}/imaging", headers=h["technician"], json={"kind": "visual_field", "eye": "OS"}).json()
    r = up(c, h, s["study_id"], field())
    assert r.status_code == 201, r.text
    i = r.json()["instances"][0]
    assert i["laterality"] == "OS" and i["metadata"]["VisualField"] == LINE
    link = c.post(f"/imaging/instances/{i['instance_id']}/links", headers=h["technician"]).json()
    assert link["view_url"]
    s = c.post(f"/patients/{ada}/imaging", headers=h["technician"], json={"kind": "visual_field", "eye": "OD"}).json()
    assert up(c, h, s["study_id"], field()).status_code in (409, 422)      # the left eye's test does not go into the right eye's study
