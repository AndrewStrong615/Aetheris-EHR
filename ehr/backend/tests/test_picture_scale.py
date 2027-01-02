"""The size of a picture (dicom._scale): said only when the file states it for certain, because every measurement in the viewer rests on it. And the newer kinds of pictures (migration 073)."""
import io

import pydicom
import pytest
from pydicom.dataset import Dataset

from app import dicom
from app.main import app      # noqa: F401  (the routes)
from tests.test_phase1 import env, pytestmark      # noqa: F401
from tests.test_imaging import ada, dcm, h, store, study, up      # noqa: F401


OCT, SECONDARY_CAPTURE, PHOTO = "1.2.840.10008.5.1.4.1.1.77.1.5.4", "1.2.840.10008.5.1.4.1.1.7", "1.2.840.10008.5.1.4.1.1.77.1.5.1"


def sized(modality="OPT", frames=1, change=None):
    ds = pydicom.dcmread(io.BytesIO(dcm(modality=modality, frames=frames)))
    if modality == "OPT":
        ds.SOPClassUID = ds.file_meta.MediaStorageSOPClassUID = OCT
    if change:
        change(ds)
    out = io.BytesIO()
    ds.save_as(out, enforce_file_format=True)
    return dicom.inspect(out.getvalue(), "application/dicom")["metadata"]


def item(**kw):
    d = Dataset()
    for k, v in kw.items():
        setattr(d, k, v)
    return d


def measures(*mm):
    return item(PixelMeasuresSequence=[item(PixelSpacing=list(mm))])


def test_an_oct_has_its_true_size_down_and_across():
    assert sized(change=lambda ds: setattr(ds, "SharedFunctionalGroupsSequence", [measures(0.0039, 0.0117)]))["PixelSpacingMm"] == [0.0039, 0.0117]
    got = sized(change=lambda ds: setattr(ds, "PixelSpacing", [0.0039, 0.0117]))
    assert got["PixelSpacingMm"] == [0.0039, 0.0117] and "PixelSpacingNominal" not in got


def test_the_size_of_the_frame_that_is_shown():
    def own(ds):
        ds.PerFrameFunctionalGroupsSequence = [measures(0.004, 0.01), measures(0.004, 0.02), measures(0.004, 0.03)]
    assert sized(frames=3, change=own)["PixelSpacingMm"] == [0.004, 0.02]      # the preview is the middle one

    def one_short(ds):
        ds.PerFrameFunctionalGroupsSequence = [measures(0.004, 0.01), measures(0.004, 0.02)]
    assert "PixelSpacingMm" not in sized(frames=3, change=one_short)


def test_a_photo_of_the_retina_is_marked_as_worked_out_for_an_average_eye():
    got = sized("OP", change=lambda ds: setattr(ds, "PixelSpacing", [0.0116, 0.0116]))
    assert got["PixelSpacingMm"] == [0.0116, 0.0116] and got["PixelSpacingNominal"] is True


@pytest.mark.parametrize("modality", ["SC", "OT", "XC", "OPM", "US", "OPV"])
def test_other_files_have_no_size_whatever_number_stands_in_them(modality):
    assert "PixelSpacingMm" not in sized(modality, change=lambda ds: setattr(ds, "PixelSpacing", [0.01, 0.01]))


def both(ds):
    ds.PixelSpacing = [0.004, 0.01]
    ds.SharedFunctionalGroupsSequence = [measures(0.004, 0.02)]


def halved(ds):
    ds.PixelSpacing = [0.004, 0.01]
    ds.SharedFunctionalGroupsSequence = [item(PixelMeasuresSequence=[item(PixelSpacing=["0.004", "0"])])]


def two_sets(ds):
    ds.SharedFunctionalGroupsSequence = [item(PixelMeasuresSequence=[item(PixelSpacing=[0.004, 0.01]), item(PixelSpacing=[0.004, 0.02])])]


def other_class(uid):
    def change(ds):
        ds.PixelSpacing = [0.004, 0.01]
        ds.SOPClassUID = ds.file_meta.MediaStorageSOPClassUID = uid
    return change


def with_size(**kw):
    def change(ds):
        ds.PixelSpacing = [0.004, 0.01]
        for k, v in kw.items():
            setattr(ds, k, v)
    return change


def two_differ_and_a_third(ds):
    two_sets(ds)
    ds.PixelSpacing = [0.004, 0.01]


def two_groups(ds):
    ds.SharedFunctionalGroupsSequence = [measures(0.004, 0.01), measures(0.004, 0.02)]


@pytest.mark.parametrize("modality", ["OPT", "OP"])
def test_a_report_a_screenshot_or_a_derived_picture_has_no_size(modality):
    """It calls itself OCT or photo of the retina and states a size, but it is a picture of a page or a screen, or was worked out from others."""
    for change in (other_class(SECONDARY_CAPTURE), other_class("1.2.840.10008.5.1.4.1.1.104.1"), other_class(PHOTO if modality == "OPT" else OCT), with_size(ImageType=["DERIVED", "SECONDARY"]), with_size(ImageType=["ORIGINAL", "SECONDARY"]),
                   with_size(BurnedInAnnotation="YES"), with_size(ConversionType="WSD"), with_size(ImagerPixelSpacing=[0.004, 0.01]), with_size(NominalScannedPixelSpacing=[0.004, 0.01])):
        assert "PixelSpacingMm" not in sized(modality, change=change)
    assert sized(modality, change=with_size(ImageType=["ORIGINAL", "PRIMARY"], BurnedInAnnotation="NO"))["PixelSpacingMm"] == [0.004, 0.01]


def test_pixels_that_are_longer_than_high_are_marked():
    """Without a size two lines on a photo are compared with each other: not when a pixel is no square."""
    odd = lambda modality="OP", **kw: sized(modality, change=lambda ds: [setattr(ds, k, v) for k, v in kw.items()]).get("PixelsNotSquare")      # noqa: E731
    assert odd() is None and odd(PixelAspectRatio=["1", "1"]) is None and odd(PixelAspectRatio=["2", "2"]) is None and odd(PixelSpacing=[0.0116, 0.0116]) is None and odd("XC", ImagerPixelSpacing=[0.01, 0.01]) is None
    for kw in ({"PixelAspectRatio": ["1", "2"]}, {"PixelAspectRatio": ["0", "1"]}, {"PixelSpacing": [0.01, 0.02]}, {"ImagerPixelSpacing": [0.01, 0.02]}, {"NominalScannedPixelSpacing": [0.3, 0.1]}, {"PixelSpacing": [0, 0]}):
        assert odd(**kw) is True and odd("XC", **kw) is True, kw


@pytest.mark.parametrize("change", [
    None, both, two_differ_and_a_third, two_groups, halved, two_sets,
    lambda ds: setattr(ds, "PixelSpacing", [0, 0.01]), lambda ds: setattr(ds, "PixelSpacing", [-0.01, 0.01]), lambda ds: setattr(ds, "PixelSpacing", [1, 1]),
    lambda ds: setattr(ds, "PixelSpacing", [3.9, 11.7]),                     # micrometres in the place of millimetres
    lambda ds: setattr(ds, "PixelSpacing", [0.01, 0.01, 0.01]), lambda ds: setattr(ds, "PixelSpacing", None),
    lambda ds: setattr(ds, "ImagerPixelSpacing", [0.01, 0.01]), lambda ds: setattr(ds, "NominalScannedPixelSpacing", [0.01, 0.01]),      # the size on a detector or on paper
    lambda ds: (setattr(ds, "PixelSpacing", [0.004, 0.01]), setattr(ds, "PixelAspectRatio", ["1", "1"])),
])
def test_a_size_that_is_missing_doubtful_or_impossible_is_none(change):
    got = sized(change=change)
    assert "PixelSpacingMm" not in got and "PixelSpacingNominal" not in got and got["Modality"] == "OPT"      # the picture itself is stored all the same


@pytest.mark.parametrize("kind,modality", [("autofluorescence", "OP"), ("angiography", "OPT"), ("front_photo", "XC"), ("topography", "OPM"), ("ultrasound", "US")])
def test_the_newer_kinds_can_be_filed_and_read(env, h, ada, store, kind, modality):      # noqa: F811
    c = env["client"]
    s = study(c, h, ada, kind=kind, eye="OS")
    r = up(c, h, s["study_id"], dcm(modality=modality, image_lat="L"))
    assert r.status_code == 201, r.text
    wrong = up(c, h, s["study_id"], dcm(modality="OPV", image_lat="L"))
    assert wrong.status_code == 409 and kind.replace("_", " ") in wrong.json()["detail"]
    seen = c.get(f"/patients/{ada}/imaging", headers=h["provider"]).json()["studies"]
    mine = next(x for x in seen if x["study_id"] == s["study_id"])
    put = c.put(f"/imaging/{s['study_id']}", headers=h["provider"], json={"interpretation": "Looked at, nothing new.", "image_revision": mine["image_revision"]})
    assert put.status_code == 200, put.text


def test_every_list_of_names_knows_every_kind():
    from app import before_leaving, look_up, machine_pictures, record_copy, story
    from typing import get_args
    from app.imaging import KINDS
    every = set(get_args(KINDS))
    assert every == set(dicom.KIND_MODALITIES) and set(dicom.MORE) < every and set(get_args(machine_pictures.Kind)) == every - {"outside_report"}
    for names in (before_leaving.KINDS, look_up.KINDS, record_copy.KINDS, story.SCANS):
        assert set(names) == every
