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
GRID = [(x, y) for y, n in ((21, 9), (15, 15), (9, 21), (3, 27), (-3, 27), (-9, 21), (-15, 15), (-21, 9)) for x in range(-n, n + 1, 6)]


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
    assert im.size == (1500, 860) and i["preview_note"] == vf.NOTE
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
    assert "MD" not in read(change=lambda d: d.ResultsNormalsSequence.append(ds_(GlobalDeviationFromNormal=-9.0)))["metadata"]["VisualField"]      # two sets of healthy eyes
    assert "Fixation" not in read(change=lambda d: setattr(d.FixationSequence[0], "PatientNotProperlyFixatedQuantity", 20))["metadata"]["VisualField"]
    assert "MD -4.21 dB, PSD" in read(change=lambda d: setattr(norm(d).GlobalDeviationProbabilitySequence[0], "GlobalDeviationProbability", 0.0))["metadata"]["VisualField"]
    assert read(change=lambda d: setattr(d.VisualFieldTestPointSequence[3], "VisualFieldTestPointXCoordinate", float("inf")))["preview"] is None      # a hole in the picture would look like a field
    assert read(change=lambda d: setattr(d, "VisualFieldTestPointSequence", d.VisualFieldTestPointSequence[:] * 20))["preview"] is None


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
