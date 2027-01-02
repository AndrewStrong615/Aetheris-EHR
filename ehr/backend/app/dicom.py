"""What an uploaded imaging file is, checked before anything is stored (Phase 2A).

inspect(data, declared_type) accepts three formats, each checked by its own bytes (the declared Content-Type must
agree with them):
- DICOM Part 10 files (application/dicom): read with pydicom. Kept: the Study / Series / SOP Instance UIDs, SOP Class,
  modality, laterality (Image Laterality, else the series' Laterality), acquisition / study date-time, body part,
  device (manufacturer + model), series number / description, rows, columns, frames, transfer syntax. Required (else
  the file is refused as malformed): the three UIDs and the modality, which DICOM itself requires. Only ophthalmic and
  generic image modalities are accepted (SUPPORTED); a CT or MR file is refused, not stored.
- JPEG and PNG photos (image/jpeg, image/png): opened with Pillow, size-limited. They carry no reliable eye or patient,
  so the uploader must state the eye.

Patient identifiers in a DICOM file (structured name, birth date) are only COMPARED with the chart (identity()), then dropped:
they are never put in metadata, logs or error messages. The original file is stored byte for byte; the metadata here
is a normalized copy, and the PNG preview is derived from it (display only, not a diagnostic rendering).
Not implemented (documented in the PR): DICOMweb / DIMSE (C-STORE, QIDO, WADO), compressed transfer syntaxes other
than baseline JPEG for previews, structured reports, worklists.
"""
import datetime as dt
import hashlib
import io
import re
import unicodedata

from . import visual_field

SUPPORTED = {"OP": "ophthalmic photography", "OPT": "ophthalmic tomography (OCT)", "OPV": "visual field",
             "OPM": "ophthalmic mapping", "US": "ultrasound", "XC": "external camera photo", "OT": "other", "SC": "secondary capture"}
# A study's declared type and the modalities its files may have (an OCT study also holds its OP reference image).
KIND_MODALITIES = {"fundus_photo": {"OP", "XC", "SC", "OT"}, "oct_macula": {"OPT", "OP", "SC", "OT"},
                   "oct_nerve": {"OPT", "OP", "SC", "OT"}, "visual_field": {"OPV", "OPM", "SC", "OT"},
                   "outside_report": set(),
                   # only a person files a picture as one of these: no rule here knows from a file that it is one (machine_pictures.kind_of)
                   "autofluorescence": {"OP", "SC", "OT"}, "angiography": {"OP", "OPT", "SC", "OT"}, "front_photo": {"OP", "XC", "SC", "OT"},
                   "topography": {"OPM", "OP", "SC", "OT"}, "ultrasound": {"US", "SC", "OT"}}
MORE = {"autofluorescence": "Autofluorescence photo", "angiography": "Angiography", "front_photo": "Photo of the front of the eye", "topography": "Corneal topography", "ultrasound": "Ultrasound of the eye"}
OF_THE_RETINA = {"fundus_photo", "autofluorescence", "angiography"}      # each of them is a photo of the retina, for whoever says that there is none
LATERALITY = {"R": "OD", "L": "OS", "B": "OU", "U": "unknown"}
UID = re.compile(r"^[0-9]+(\.[0-9]+)*$")
MAX_PIXELS = 60_000_000          # decompression-bomb guard for photos and previews
PREVIEW_EDGE = 2048
DEFLATED = b"1.2.840.10008.1.2.1.99"


class Refused(ValueError):
    """The file is refused. status: 415 unsupported, 422 malformed. The message names no patient data."""

    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def sniff(data: bytes) -> str | None:
    if len(data) > 132 and data[128:132] == b"DICM":
        return "application/dicom"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:5] == b"%PDF-":
        return "application/pdf"
    return None


def _txt(v, n=200):
    if v is None or v == "":
        return None
    s = str(v).replace("\x00", "").strip()      # a NUL cannot be stored, and some machines fill up with it
    return s[:n] if s else None


def _when(date, time=None):
    """DICOM DA (YYYYMMDD) + TM (HHMMSS.frac) -> ISO text, or None. No timezone in the file: stored as written."""
    d = _txt(date)
    if not d or not re.fullmatch(r"\d{8}", d):
        return None
    try:
        day = dt.date(int(d[:4]), int(d[4:6]), int(d[6:8]))
    except ValueError:
        return None
    t = re.sub(r"[^0-9]", "", (_txt(time) or "").split(".")[0])
    if len(t) >= 4:
        try:
            return dt.datetime(day.year, day.month, day.day, int(t[:2]), int(t[2:4]),
                               int(t[4:6]) if len(t) >= 6 else 0).isoformat()
        except ValueError:
            pass
    return day.isoformat()


def _date_time(v):
    """DICOM DT (YYYYMMDDHHMMSS.ffffff&ZZXX) -> ISO text as the machine wrote it, or None; the time zone behind it is left out."""
    s = re.sub(r"[+-]\d{4}$", "", _txt(v) or "").split(".")[0]
    return _when(s[:8], s[8:])


def _norm(s):
    """Unicode-aware comparison form: compatibility-normalised (NFKC: full-width letters are the same letters), case
    folded, keeping every letter, combining mark (Devanagari vowel signs, accents) and digit; only spaces, hyphens,
    apostrophes and other punctuation are dropped. Nothing meaningful is removed: 'सीता' and 'सती' stay different,
    and so do 'Müller' and 'Muller' (see _component for how that case is reported)."""
    s = unicodedata.normalize("NFKC", s or "").casefold()
    return "".join(ch for ch in unicodedata.normalize("NFC", s) if unicodedata.category(ch)[0] in "LMN")


def _words(s):
    return [w for w in (_norm(x) for x in re.split(r"[\s\-.,']+", s or "")) if w]


def _bare(s):
    """_norm without combining marks. Used ONLY to tell 'differs by accents only' (uncertain) from a different
    name (conflict); it never makes two names agree."""
    return "".join(ch for ch in unicodedata.normalize("NFD", _norm(s)) if not unicodedata.combining(ch))


def _scripts(s):
    """The writing systems of a text's letters, from their Unicode names: {'LATIN'}, {'DEVANAGARI'}, {'CJK',
    'KATAKANA'}... Two name representations are compared only when they are written in the same script."""
    out = set()
    for ch in unicodedata.normalize("NFKC", s or ""):
        if unicodedata.category(ch)[0] == "L":
            out.add(unicodedata.name(ch, "UNKNOWN").split(" ")[0])
    return out


# The identity fields compared with the chart, in report order. DICOM Patient ID is NOT used: it is the sending
# system's own number, and this EHR has no documented mapping from any device's IDs to its patients.
FIELDS = ("family_name", "given_name", "birth_date")
FIELD_WORDS = {"family_name": "family name", "given_name": "given name", "birth_date": "birth date",
               "patient_number": "patient number"}
RESULTS = ("agree", "conflict", "uncertain", "missing")


def person_names(pn):
    """A DICOM Patient Name (PN) -> [(family, given), ...], one pair per representation that has a name: alphabetic,
    ideographic, phonetic ('Yamada^Tarou=山田^太郎=やまだ^たろう'). Components are split on '^' (family^given^middle^
    prefix^suffix). A group written without '^' but with one comma ('Doe, John', a common device habit) is read as
    family, given; any other group without '^' is a family name only (never guessed apart)."""
    if pn is None:
        return []
    groups = [str(g) for g in getattr(pn, "components", None) or str(pn).split("=")]
    out = []
    for g in groups:
        g = g.strip()
        if not g:
            continue
        if "^" in g:
            parts = g.split("^")
            fam, giv = parts[0].strip(), (parts[1].strip() if len(parts) > 1 else "")
        elif g.count(",") == 1:
            fam, giv = (x.strip() for x in g.split(","))
        else:
            fam, giv = g, ""
        if fam or giv:
            out.append((fam or None, giv or None))
    return out


def _component(value, chart, given=False):
    """One name component of ONE representation vs the chart: 'agree' | 'conflict' | 'uncertain' | 'missing'.
    Agree only if the letters are the same (case, spacing and punctuation aside). Uncertain: the same letters apart
    from accents ('Müller' / 'Muller'; Latin script only, where that is a common transcription habit), or a given name
    with extra words after the chart's ('Ada Marie' / 'Ada': a middle name, or another person). Anything else that is
    present differs: conflict."""
    if not value or not _norm(value):
        return "missing"
    got, want = _norm(value), _norm(chart)
    if got == want:
        return "agree"
    if given:
        fw, cw = _words(value), _words(chart)
        if cw and len(fw) > len(cw) and fw[:len(cw)] == cw:
            return "uncertain"
    if _bare(value) == _bare(chart) and _scripts(value) | _scripts(chart) == {"LATIN"}:
        return "uncertain"
    return "conflict"


def identity(file_ident: dict, first_name: str, last_name: str, dob):
    """Compare a file's patient identity with the chart. Returns (status, detail):
      'match'        family name, given name AND birth date are all in the file and all agree with the chart, the
                     two names within ONE name representation;
      'mismatch'     any field disagrees or is uncertain (a near match is never treated as a match; a person must
                     confirm), or the names agree only across different representations;
      'incomplete'   nothing disagrees, but at least one field is missing or unreadable in the file;
      'not_in_file'  the file has no name and no birth date.
    Names: each representation (alphabetic, ideographic, phonetic) is compared as a whole, and only representations
    written in the chart's script(s); the others cannot be compared and are ignored. If any comparable representation
    disagrees, that is reported even when another agrees.
    detail = {"agree", "conflict", "uncertain", "missing"}: lists of field NAMES only (FIELDS), never the values, so it
    can be stored and shown. The values themselves are not returned, logged or kept."""
    names = file_ident.get("names") or []
    chart_scripts = _scripts(first_name) | _scripts(last_name)
    groups = [(_component(f, last_name), _component(g, first_name, given=True)) for f, g in names
              if _scripts((f or "") + (g or "")) & chart_scripts]
    res = {}
    for k, field in enumerate(("family_name", "given_name")):
        got = {grp[k] for grp in groups}
        res[field] = next((r for r in ("conflict", "uncertain", "agree") if r in got), "missing")
    if res["family_name"] == res["given_name"] == "agree" and ("agree", "agree") not in groups:
        res["family_name"] = res["given_name"] = "uncertain"   # each agrees, but only in different representations
    if file_ident.get("dob"):
        res["birth_date"] = "agree" if file_ident["dob"] == dob.isoformat() else "conflict"
    else:
        res["birth_date"] = "missing"   # absent, or present but not a valid date
    detail = {k: [f for f in FIELDS if res[f] == k] for k in RESULTS}
    if detail["conflict"] or detail["uncertain"]:
        return "mismatch", detail
    if not names and not file_ident.get("dob_present"):
        return "not_in_file", detail
    return ("match" if not detail["missing"] else "incomplete"), detail


def _preview_png(img):
    from PIL import Image
    img.thumbnail((PREVIEW_EDGE, PREVIEW_EDGE), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "PNG", optimize=False)
    return out.getvalue()


def _dicom_preview(ds):
    """(png bytes, None) or (None, why). Plain min-max scaling to 8 bits: a display aid, not a diagnostic window."""
    if "PixelData" not in ds:
        return None, "this DICOM object has no image (pixel data) to show"
    try:
        import numpy as np
        import pydicom.pixels
        from PIL import Image
        if int(ds.get("Rows", 0)) * int(ds.get("Columns", 0)) > MAX_PIXELS:
            return None, "image too large for a preview"
        frames = int(ds.get("NumberOfFrames", 1) or 1)
        spp = int(ds.get("SamplesPerPixel", 1) or 1)
        # a volume (e.g. OCT B-scans): the middle frame, labelled as such. Only that one is unpacked: a small file can hold thousands of frames
        a = pydicom.pixels.pixel_array(ds, index=frames // 2)
        a = np.asarray(a, dtype=np.float64)
        lo, hi = float(a.min()), float(a.max())
        a = np.zeros_like(a) if hi <= lo else (a - lo) * (255.0 / (hi - lo))
        if str(ds.get("PhotometricInterpretation", "")) == "MONOCHROME1":
            a = 255.0 - a
        a = a.astype(np.uint8)
        img = Image.fromarray(a, "RGB" if spp == 3 and a.ndim == 3 else "L")
        return _preview_png(img), (f"preview shows frame {frames // 2 + 1} of {frames}" if frames > 1 else None)
    except Exception as exc:   # unsupported compression, odd bit depth, ...: stored, shown as "no preview"
        return None, f"preview not available for this file ({type(exc).__name__})"


def _spacing(item) -> list[float] | None:
    """PixelSpacing of one item: [mm down, mm across] of one pixel."""
    v = item.get("PixelSpacing") if item is not None else None
    try:
        v = [float(x) for x in v] if v is not None and not isinstance(v, str) and len(v) == 2 else None
    except (TypeError, ValueError):
        v = None
    return v


# The kinds of files (SOP classes) whose PixelSpacing is a size in the eye: photos of the eye with 8 or 16 bits, and the OCT. In every other kind it may be that of a screen, a printer or a detector.
MEASURABLE = {"OP": {"1.2.840.10008.5.1.4.1.1.77.1.5.1", "1.2.840.10008.5.1.4.1.1.77.1.5.2"}, "OPT": {"1.2.840.10008.5.1.4.1.1.77.1.5.4"}}


def _measures(group) -> list:
    """The pixel measures of one functional group: [] when it has none; several are all given back, so that two that differ are noticed."""
    return [m for m in (group.get("PixelMeasuresSequence") or [])] if group is not None else []


def _scale(ds, modality) -> dict:
    """How large one pixel of the SHOWN frame is, only when the file states it for certain: {"PixelSpacingMm": [down, across]}, or nothing at all.
    A MEASUREMENT IN MILLIMETRES RESTS ON THIS. Only the machine's own OCT and its own photo of the retina count (MEASURABLE). In an OCT the depth is measured, while the size across is worked out for an average
    eye, as both sizes of a photo are ("PixelSpacingNominal"): the viewer then says "about". A photo of the front of the eye, a screenshot, a report, a scan of a printout or a picture worked out from others has
    no size, whatever number stands in it. Two places that do not say the same, a number that cannot be one (0, negative, not a number, 1 mm for one pixel), or a file without rows and columns: no size.
    "PixelsNotSquare": a pixel is (or may be) longer than it is high, so that not even two lines on it can be compared."""
    if "PixelData" not in ds or not ds.get("Rows") or not ds.get("Columns"):
        return {}
    frames = int(ds.get("NumberOfFrames", 1) or 1)
    each, shared = ds.get("PerFrameFunctionalGroupsSequence"), ds.get("SharedFunctionalGroupsSequence") or []
    shown = each[frames // 2] if each and len(each) == frames else None      # the frame of the preview
    places = [p for p in (ds, *(m for g in shared for m in _measures(g)), *_measures(shown)) if "PixelSpacing" in p]
    said = [_spacing(p) for p in places]
    wrong = None in said or any(abs(v[k] - said[0][k]) > 0.01 * abs(said[0][k]) for v in said for k in (0, 1)) or not all(0.0005 <= x <= 0.2 for v in said for x in v)      # NaN fails the last test
    # the shape of a pixel, in every way in which a file can say it
    shapes, square = [_spacing(p) for p in places], True
    for name in ("ImagerPixelSpacing", "NominalScannedPixelSpacing", "PixelAspectRatio"):
        if name in ds:
            shapes.append(_spacing({"PixelSpacing": ds.get(name)}))
    for v in shapes:
        square = square and v is not None and v[0] > 0 and v[1] > 0 and abs(v[0] / v[1] - 1) <= 0.01
    odd = {} if square else {"PixelsNotSquare": True}
    ratio = _spacing({"PixelSpacing": ds.get("PixelAspectRatio")}) if "PixelAspectRatio" in ds else None
    own = not ({"DERIVED", "SECONDARY"} & {str(x).strip().upper() for x in (ds.get("ImageType") or [])[:2]}) and str(ds.get("BurnedInAnnotation") or "NO").strip().upper() == "NO" and not any(
        name in ds for name in ("ConversionType", "ImagerPixelSpacing", "NominalScannedPixelSpacing"))
    if not said or wrong or not own or str(ds.get("SOPClassUID")) not in MEASURABLE.get(modality, ()) or each and shown is None:
        return odd
    if "PixelAspectRatio" in ds and (not ratio or not ratio[1] or not said[0][0] or not abs(ratio[0] / ratio[1] * said[0][1] / said[0][0] - 1) <= 0.01):      # the same thing in another way
        return odd
    return {"PixelSpacingMm": said[0], **({"PixelSpacingNominal": True} if modality == "OP" else {}), **(odd if modality == "OP" else {})}


def _inspect_dicom(data):
    import pydicom
    from pydicom.errors import InvalidDicomError
    if DEFLATED in data[:4096]:      # the whole file is one packed stream: 200 KB can unpack to gigabytes before anything about it is known
        raise Refused("this DICOM file is packed as a whole (deflated), which is not read here: let the machine send it without that", 415)
    try:
        ds = pydicom.dcmread(io.BytesIO(data))
        ds.get("SOPInstanceUID")   # touch a few elements: a truncated file fails here, not later
        tsyntax = str(ds.file_meta.get("TransferSyntaxUID", "")) if hasattr(ds, "file_meta") else ""
    except (InvalidDicomError, Exception) as exc:
        raise Refused(f"not a readable DICOM file ({type(exc).__name__})") from None
    meta = {}
    for name in ("SOPInstanceUID", "StudyInstanceUID", "SeriesInstanceUID"):
        v = _txt(ds.get(name), 64)
        if not v or not UID.match(v):
            raise Refused(f"malformed DICOM: {name} is missing or not a valid UID")
        meta[name] = v
    modality = _txt(ds.get("Modality"), 16)
    if not modality:
        raise Refused("malformed DICOM: Modality is missing")
    if modality not in SUPPORTED:
        raise Refused(f"modality {modality} is not supported here (ophthalmic imaging only: "
                      f"{', '.join(sorted(SUPPORTED))})", 415)
    img_lat, ser_lat = _txt(ds.get("ImageLaterality")), _txt(ds.get("Laterality"))
    mea_lat = _txt(ds.get("MeasurementLaterality"))      # the eye of a visual field, which is no image
    for v in (img_lat, ser_lat, mea_lat):
        if v and v not in LATERALITY:
            raise Refused("malformed DICOM: laterality value is not R, L, B or U")
    if {img_lat, ser_lat} == {"R", "L"} or len({v for v in (mea_lat, img_lat or ser_lat, ser_lat) if v and v != "U"}) > 1 and mea_lat:
        raise Refused("the file contradicts itself about the eye (image, measurement and series laterality)")
    lat = LATERALITY[next((v for v in (img_lat, mea_lat, ser_lat) if v and v != "U"), "U")]
    device = " ".join(x for x in (_txt(ds.get("Manufacturer")), _txt(ds.get("ManufacturerModelName"))) if x) or None
    meta.update({
        "SOPClassUID": _txt(ds.get("SOPClassUID"), 64), "Modality": modality, "TransferSyntaxUID": tsyntax or None,
        "ImageLaterality": img_lat, "Laterality": ser_lat,
        # a visual field is dated by its test: its content date may be the day of the export
        "AcquisitionDateTime": (_when(ds.get("PerformedProcedureStepStartDate"), ds.get("PerformedProcedureStepStartTime")) if modality == "OPV" else None)
        or _date_time(ds.get("AcquisitionDateTime")) or _when(ds.get("AcquisitionDate") or ds.get("ContentDate"), ds.get("AcquisitionTime") or ds.get("ContentTime")),
        "StudyDateTime": _when(ds.get("StudyDate"), ds.get("StudyTime")),
        "BodyPartExamined": _txt(ds.get("BodyPartExamined"), 64), "Device": device,
        "SeriesNumber": int(ds.SeriesNumber) if _txt(ds.get("SeriesNumber")) and str(ds.SeriesNumber).isdigit() and int(ds.SeriesNumber) < 2**31 else None,
        "SeriesDescription": _txt(ds.get("SeriesDescription")), "StudyDescription": _txt(ds.get("StudyDescription")),
        "AccessionNumber": _txt(ds.get("AccessionNumber"), 64),
        "InstitutionName": _txt(ds.get("InstitutionName")),
        "Rows": int(ds.get("Rows")) if ds.get("Rows") is not None else None,
        "Columns": int(ds.get("Columns")) if ds.get("Columns") is not None else None,
        "NumberOfFrames": int(ds.get("NumberOfFrames") or 1) if "PixelData" in ds else 0,
    })
    meta["missing"] = [k for k in ("ImageLaterality", "AcquisitionDateTime", "StudyDateTime", "BodyPartExamined",
                                   "Device", "AccessionNumber") if not meta.get(k)]
    if mea_lat:
        meta["MeasurementLaterality"] = mea_lat
    try:
        meta.update(_scale(ds, modality))
    except Exception:      # a malformed scale is no scale: the picture is stored all the same
        pass
    if not img_lat and not ser_lat and not mea_lat:
        meta["missing"].append("Laterality")
    born = _txt(ds.get("PatientBirthDate"))
    ident = {"names": person_names(ds.get("PatientName")),
             "dob": _when(born),                     # None if absent or not a valid date
             "dob_present": bool(born)}
    preview, note = _dicom_preview(ds)
    if modality == "OPV" and preview is None and "PixelData" not in ds:
        try:      # the numbers of the test, and a picture drawn from them; a file whose numbers cannot be read is stored all the same, without them
            meta["VisualField"] = visual_field.line(ds)
            if preview := visual_field.draw(ds, {"OD": "R", "OS": "L", "OU": "B"}.get(lat), meta["AcquisitionDateTime"], device, dated=bool(_when(ds.get("PerformedProcedureStepStartDate")))):
                note = visual_field.NOTE
        except Exception as exc:
            meta.pop("VisualField", None)
            preview, note = None, f"the numbers of this visual field could not be read ({type(exc).__name__})"
    return {"format": "dicom", "laterality": lat, "metadata": meta, "identity": ident,
            "preview": preview, "preview_note": note}


def bare(data) -> bytes:
    """A photo with nothing but the picture in it, in the same format: what a camera writes beside it (EXIF, comments) can be a name or a place. Turned the way it was meant to stand."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(data)) as im:
            fmt, out = im.format, io.BytesIO()
            flat = ImageOps.exif_transpose(im)
            flat = flat if flat.mode in ("L", "RGB", *(("RGBA", "LA", "P", "1", "I;16") if fmt == "PNG" else ())) else flat.convert("RGB")
            clean = Image.new(flat.mode, flat.size)
            if flat.mode == "P":
                clean.putpalette(flat.getpalette())
            clean.paste(flat)
            clean.save(out, fmt, **({"quality": 92} if fmt == "JPEG" else {}))
        return out.getvalue()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise Refused(f"not a readable image ({type(exc).__name__})") from None


def _inspect_photo(data, kind):
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > MAX_PIXELS:
                raise Refused("image is too large (pixels)")
            fmt = im.format
            im.verify()   # structure check
        with Image.open(io.BytesIO(data)) as im:
            im.load()     # full decode: a truncated file fails here
            w, h, mode = im.width, im.height, im.mode
    except Refused:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise Refused(f"not a readable {kind.upper()} image ({type(exc).__name__})") from None
    if fmt != kind.upper():
        raise Refused("file content does not match its type", 415)
    meta = {"Rows": h, "Columns": w, "Mode": mode,
            "missing": ["Laterality", "AcquisitionDateTime", "Device", "StudyInstanceUID"]}
    return {"format": kind, "laterality": None, "metadata": meta, "identity": {},
            "preview": None, "preview_note": None}


def _inspect_pdf(data):
    if b"%%EOF" not in data[-4096:]:
        raise Refused("this PDF is incomplete (its end is missing): scan or download it again")
    return {"format": "pdf", "laterality": None, "metadata": {}, "identity": {}, "preview": None, "preview_note": "PDF"}


def inspect(data: bytes, declared_type: str) -> dict:
    """Validate an upload. Returns format, laterality from the file (None for photos), metadata, the file's identity
    fields (compare with identity(), then discard), preview PNG or None + note, sha256 and size."""
    if not data:
        raise Refused("empty file")
    real = sniff(data)
    if declared_type not in ("application/dicom", "image/jpeg", "image/png", "application/pdf"):
        raise Refused("only DICOM (application/dicom), JPEG, PNG and PDF files are accepted", 415)
    if real != declared_type:
        raise Refused("file content does not match its declared type", 415)
    out = (_inspect_dicom(data) if real == "application/dicom" else _inspect_pdf(data) if real == "application/pdf"
           else _inspect_photo(data, real.split("/")[1]))
    out.update(sha256=hashlib.sha256(data).hexdigest(), size=len(data), content_type=real)
    return out
