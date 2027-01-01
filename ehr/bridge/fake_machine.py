"""A made-up eye machine for tests and for trying things out: it asks the bridge who is here, draws pictures of an eye that does not exist, and sends them over real DICOM.

  python fake_machine.py                                  who is here?
  python fake_machine.py --patient "Beispiel"             the whole set of this patient from the list: macula and nerve of both eyes, photographs, visual fields
  python fake_machine.py --typed "Smith^Jon" 19570314     the same, with a name somebody typed at the machine
  ... --only oct_macula --eye R                           one kind, one eye

Nothing in here comes from a person or a real machine."""
import argparse
import datetime as dt
import io

import numpy as np
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, generate_uid
from pynetdicom import AE

SOP = {"OPT": "1.2.840.10008.5.1.4.1.1.77.1.5.4", "OP": "1.2.840.10008.5.1.4.1.1.77.1.5.1", "OPV": "1.2.840.10008.5.1.4.1.1.80.1"}
WORKLIST = "1.2.840.10008.5.1.4.31"
# kind: (modality, what the machine calls it, the machine)
KINDS = {"oct_macula": ("OPT", "Macular Cube 512x128", "FAKE_OCT"), "oct_nerve": ("OPT", "Optic Disc Cube 200x200", "FAKE_OCT"), "fundus_photo": ("OP", "Color Fundus", "FAKE_CAMERA"), "visual_field": ("OPV", "24-2", "FAKE_FIELD")}


def draw(kind: str, eye: str, seed=0) -> np.ndarray:
    """A picture one can tell apart at a glance. The disc lies towards the nose, so right and left are mirrored as in a real eye."""
    rng, h, w = np.random.default_rng(seed), 320, 512
    y, x = np.mgrid[0:h, 0:w].astype(float)
    if eye == "L":
        x = w - 1 - x
    if kind == "fundus_photo":
        cx, cy, r = w / 2, h / 2, h / 2 - 6
        d = np.hypot(x - cx, y - cy)
        img = np.stack([200 - d * .35, 95 - d * .22, 45 - d * .12], -1)
        img[np.hypot(x - cx - 78, y - cy) < 24] = (250, 220, 165)
        for k in (-1, 1):
            for t in (.9, 1.25):      # vessels out of the disc, above and below
                arc = cy + k * 95 * np.sin(np.clip((cx + 78 - x) / 190, 0, 1) * np.pi * .62 * t)
                img[(np.abs(y - arc) < 2.2) & (x < cx + 78)] *= (.66, .42, .5)
        m = np.exp(-(np.hypot(x - cx + 30, y - cy) / 26) ** 2)[..., None]
        img = img * (1 - .38 * m) + rng.normal(0, 3, img.shape)
        img[d > r] = 0
        return np.clip(img, 0, 255).astype(np.uint8)
    dip = -34 * np.exp(-((x - w / 2) / 46) ** 2) if kind == "oct_macula" else 88 * np.exp(-((x - w / 2) / 52) ** 4)
    top = 120 + 10 * np.sin(x / 90) - (dip if kind == "oct_macula" else 0)
    img = np.full((h, w), 18.0)
    for depth, thick, light in ((0, 9, 175), (16, 12, 95), (32, 8, 150), (46, 22, 60), (72, 5, 190), (82, 9, 235), (96, 60, 120)):
        at = top + depth + (dip if kind == "oct_nerve" else 0) * (1 if depth < 90 else .5)
        img += light * ((y >= at) & (y < at + thick)) * np.exp(-np.maximum(0, depth - 90) / 60)
    return np.clip(img * rng.gamma(6, 1 / 6, img.shape), 0, 255).astype(np.uint8)


def picture(kind: str, eye: str, who: dict, at: dt.datetime | None = None, study=None, seed=0, frames=3, **more) -> Dataset:
    """who: name ("Last^First"), dob (YYYYMMDD), number (from the worklist, or "")."""
    modality, words, _ = KINDS[kind]
    at = at or dt.datetime.now()
    ds, meta = Dataset(), FileMetaDataset()
    meta.MediaStorageSOPClassUID, meta.MediaStorageSOPInstanceUID, meta.TransferSyntaxUID = SOP[modality], generate_uid(), ExplicitVRLittleEndian
    ds.file_meta = meta
    ds.SpecificCharacterSet = "ISO_IR 192"
    ds.SOPClassUID, ds.SOPInstanceUID, ds.StudyInstanceUID, ds.SeriesInstanceUID = SOP[modality], meta.MediaStorageSOPInstanceUID, study or generate_uid(), generate_uid()
    ds.PatientName, ds.PatientBirthDate, ds.PatientID, ds.PatientSex = who["name"], who["dob"], who.get("number", ""), ""
    ds.Modality, ds.SeriesDescription, ds.Manufacturer, ds.ManufacturerModelName = modality, words, "Made-up Optics", f"Pretend {modality}"
    ds.StudyDate = ds.AcquisitionDate = ds.ContentDate = f"{at:%Y%m%d}"
    ds.StudyTime = ds.AcquisitionTime = ds.ContentTime = f"{at:%H%M%S}"
    ds.SeriesNumber, ds.InstanceNumber, ds.AccessionNumber, ds.StudyID, ds.ReferringPhysicianName = 1, 1, "", "", ""
    if kind == "visual_field":
        ds.MeasurementLaterality = eye
        _field(ds, eye, seed)
    else:
        ds.ImageLaterality = eye
        a = draw(kind, eye, seed)
        ds.Rows, ds.Columns, ds.SamplesPerPixel = a.shape[0], a.shape[1], 3 if a.ndim == 3 else 1
        ds.PhotometricInterpretation = "RGB" if a.ndim == 3 else "MONOCHROME2"
        if a.ndim == 3:
            ds.PlanarConfiguration = 0
        elif frames > 1:
            a, ds.NumberOfFrames = np.stack([a] * frames), frames
        ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 8, 8, 7, 0
        ds.PixelData = a.tobytes()
    for k, v in more.items():
        setattr(ds, k, v)
    return ds


def _sub(**kw):
    d = Dataset()
    for k, v in kw.items():
        setattr(d, k, v)
    return d


def _field(ds, eye, seed):
    """A 24-2 test with a loss above, towards the nose (an arcuate defect), the way the DICOM standard writes one."""
    code = lambda m: _sub(CodeValue="1", CodingSchemeDesignator="99FAKE", CodeMeaning=m)      # noqa: E731
    rng = np.random.default_rng(seed)
    ds.PerformedProcedureStepStartDate, ds.PerformedProcedureStepStartTime = ds.StudyDate, ds.StudyTime
    ds.PerformedProtocolCodeSequence = [code("Visual Field 24-2 Test Pattern"), code("SITA Standard Test Strategy")]
    ds.ResultsNormalsSequence = [_sub(GlobalDeviationFromNormal=-4.2, LocalizedDeviationFromNormal=3.6)]
    ds.VisualFieldTestPointSequence, side = [], 1 if eye == "R" else -1
    for y in range(-21, 22, 6):
        reach = {3: 27, 9: 21, 15: 15, 21: 9}[abs(y)]
        for x in range(-reach, reach + 1, 6):
            if x * side == 27 or x == 27 * side:
                continue      # 24-2 has its two far points on the side of the nose only
            bad = y > 3 and x * side < 6
            dev = -18.0 - float(rng.integers(0, 6)) if bad else float(rng.integers(-2, 1))
            ds.VisualFieldTestPointSequence.append(_sub(
                VisualFieldTestPointXCoordinate=float(x), VisualFieldTestPointYCoordinate=float(y), StimulusResults="SEEN", SensitivityValue=max(0.0, 29.0 + dev),
                VisualFieldTestPointNormalsSequence=[_sub(GeneralizedDefectCorrectedSensitivityDeviationFlag="YES", GeneralizedDefectCorrectedSensitivityDeviationValue=dev + 1,
                                                          GeneralizedDefectCorrectedSensitivityDeviationProbabilityValue=0.5 if bad else 50.0)]))


def as_file(ds: Dataset) -> bytes:
    out = io.BytesIO()
    ds.save_as(out, enforce_file_format=True)
    return out.getvalue()


def _call(to, me, contexts):
    ae = AE(ae_title=me)
    for c in contexts:
        ae.add_requested_context(c, ExplicitVRLittleEndian)
    return ae.associate(to[0], to[1], ae_title="AETHERIS")


def worklist(to, name="", me="FAKE_OCT") -> list[dict] | None:
    """Who is here, as the machine's screen would show it; None: no answer."""
    a = _call(to, me, [WORKLIST])
    if not a.is_established:
        return None
    q = _sub(PatientName=name, PatientID="", PatientBirthDate="", StudyInstanceUID="", ScheduledProcedureStepSequence=[_sub(Modality="OPT", ScheduledStationAETitle=me)])
    out, last = [], None
    for status, ds in a.send_c_find(q, WORKLIST):
        last = status.Status if status else None
        if ds is not None:
            out.append({"name": str(ds.PatientName), "dob": str(ds.PatientBirthDate), "number": str(ds.PatientID), "study": str(ds.StudyInstanceUID)})
    a.release()
    return out if last == 0 else None


def send(to, pictures: list[Dataset], me="FAKE_OCT") -> list[int | None]:
    """DICOM's answer for each picture (0 = stored); None: no connection."""
    a = _call(to, me, sorted({p.SOPClassUID for p in pictures}))
    if not a.is_established:
        return [None] * len(pictures)
    got = [a.send_c_store(p).get("Status") for p in pictures]
    a.release()
    return got


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--to", default="127.0.0.1:11112")
    ap.add_argument("--patient")
    ap.add_argument("--typed", nargs=2)
    ap.add_argument("--only", choices=KINDS)
    ap.add_argument("--eye", choices=["R", "L"])
    o = ap.parse_args()
    to = (o.to.rsplit(":", 1)[0], int(o.to.rsplit(":", 1)[1]))
    here = [] if o.typed else worklist(to, o.patient or "")
    if here is None:
        raise SystemExit("The bridge does not answer, or does not know this machine.")
    if not o.typed and (not o.patient or len(here) != 1):
        print("\n".join(f"{p['name']}  {p['dob']}" for p in here) or "Nobody is here.")
        raise SystemExit(0 if not o.patient else 1)
    who = {"name": o.typed[0], "dob": o.typed[1]} if o.typed else here[0]
    study = who.get("study") or generate_uid()      # one sitting = one study, the one from the list when the patient was picked there
    for kind in [o.only] if o.only else KINDS:
        for n, eye in enumerate([o.eye] if o.eye else ["R", "L"]):
            [status] = send(to, [picture(kind, eye, who, study=study, seed=n)], KINDS[kind][2])
            print(f"{kind} {eye}: {'stored' if status == 0 else 'FAILED ' + (hex(status) if status else '(no connection)')}")
