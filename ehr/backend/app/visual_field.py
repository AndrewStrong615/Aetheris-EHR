"""A visual field test out of the field machine's DICOM file (modality OPV: numbers, no picture): its numbers as one line, and a picture drawn from its test points, so that
it can be looked at, laid beside the last one and read like any other scan. Called by dicom.py for a file whose patient and eye are checked there.

Nothing is worked out: every number is the file's own, named as DICOM names it, and one that is missing or impossible is left out. Nothing says "normal" or "worse".
Built after the standard (Ophthalmic Visual Field Static Perimetry) and the way an open reader (R package visualFields) uses it. NEVER TRIED WITH A REAL MACHINE'S FILE."""
import io
import math
import re

MAX_POINTS = 600
NOTE = "drawn from the numbers in the file, not the machine's own printout"
SHADES = ((0.5, 0), (1, 70), (2, 130), (5, 190))      # percent of healthy eyes with so low a value -> grey
EYES = {"R": "OD, right eye", "L": "OS, left eye", "B": "OU, both eyes together"}
SHORT = {"visual field index": "VFI", "glaucoma hemifield test": "GHT"}


def _num(ds, name, lo, hi):
    """A plain number of the file within what is possible, else None."""
    v = ds.get(name) if ds is not None else None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and lo <= v <= hi else None


def _only(ds, name):
    """The one item of a sequence. Several (two sets of healthy eyes, say) are not chosen between."""
    s = ds.get(name) if ds is not None else None
    return s[0] if s is not None and len(s) == 1 else None


def _words(v, n=60):
    return re.sub(r"\s+", " ", "".join(c if c.isprintable() else " " for c in str(v or ""))).strip()[:n]


def _say(v):
    return f"{v:.2f}".rstrip("0").rstrip(".").replace("-0", "0") if abs(v) < 0.005 else f"{v:.2f}".rstrip("0").rstrip(".")


def _rare(ds, seq, name):
    p = _num(_only(ds, seq), name, 0, 100)
    return f" (p < {_say(p)}%)" if p and p <= 10 else ""


def _test(ds):
    """"24-2, SITA Standard": the codes of the protocol that name a pattern or a strategy."""
    names = []
    for item in (ds.get("PerformedProtocolCodeSequence") or [])[:10]:
        names.append(item.get("CodeMeaning"))
        for m in (item.get("ContentItemModifierSequence") or [])[:10]:
            names += [c.get("CodeMeaning") for c in (m.get("ConceptCodeSequence") or [])[:3]]
    found = [_words(re.sub(r"\b(?:visual field|test pattern|test strategy|strategy|pattern)\b", " ", str(n), flags=re.I)) for n in names if n and re.search(r"pattern|strategy", str(n), re.I)]
    return ", ".join(dict.fromkeys(filter(None, found)))[:80]


def _indices(ds):
    out = []
    for g in (ds.get("VisualFieldGlobalResultsIndexSequence") or [])[:12]:
        for o in (g.get("DataObservationSequence") or [])[:3]:
            name = _words((_only(o, "ConceptNameCodeSequence") or {}).get("CodeMeaning"), 40)
            v, unit = _num(o, "NumericValue", -1000, 1000), _words((_only(o, "MeasurementUnitsCodeSequence") or {}).get("CodeValue"), 8)
            said = _words((_only(o, "ConceptCodeSequence") or {}).get("CodeMeaning"), 40)
            if name and (v is not None or said):
                out.append(f"{SHORT.get(name.lower(), name)} {said or _say(v) + ('%' if unit == '%' else f' {unit}' if unit not in ('', '1') else '')}")
    return list(dict.fromkeys(out))[:5]


def line(ds) -> str:
    """"24-2: MD -4.21 dB (p < 2%), PSD 3.1 dB (p < 1%), VFI 92%. Fixation losses 1/14, false positives 2%, false negatives 3%." or "" when the file has no such numbers."""
    norm = _only(ds, "ResultsNormalsSequence")
    md, psd, mean = _num(norm, "GlobalDeviationFromNormal", -60, 60), _num(norm, "LocalizedDeviationFromNormal", 0, 60), _num(ds, "VisualFieldMeanSensitivity", 0, 60)
    found = [md is not None and f"MD {_say(md)} dB" + _rare(norm, "GlobalDeviationProbabilitySequence", "GlobalDeviationProbability"),
             psd is not None and f"PSD {_say(psd)} dB" + _rare(norm, "LocalizedDeviationProbabilitySequence", "LocalizedDeviationProbability"),
             md is None and mean is not None and f"mean sensitivity {_say(mean)} dB", *_indices(ds)]
    fix, trial = _only(ds, "FixationSequence"), _only(ds, "VisualFieldCatchTrialSequence")
    lost, looked = _num(fix, "PatientNotProperlyFixatedQuantity", 0, 999), _num(fix, "FixationCheckedQuantity", 1, 999)
    trust = [lost is not None and looked is not None and lost <= looked and f"fixation losses {_say(lost)}/{_say(looked)}"]
    for label, key, n in (("false positives", "FalsePositives", "PositiveCatchTrialsQuantity"), ("false negatives", "FalseNegatives", "NegativeCatchTrialsQuantity")):
        p = _num(trial, f"{key}Estimate", 0, 100) if trial is not None and trial.get(f"{key}EstimateFlag") == "YES" else None
        q, of = _num(trial, f"{key}Quantity", 0, 999), _num(trial, n, 1, 999)
        trust.append(f"{label} {_say(p)}%" if p is not None else q is not None and of is not None and q <= of and f"{label} {_say(q)}/{_say(of)}")
    found, trust = [x for x in found if x], ", ".join(x for x in trust if x)
    if not found:
        return ""
    test = _test(ds)
    return (f"{test}: " if test else "") + ", ".join(found) + "." + (f" {trust[0].upper()}{trust[1:]}." if trust else "")


def _points(ds):
    out = []
    for p in (ds.get("VisualFieldTestPointSequence") or [])[:MAX_POINTS + 1]:
        x, y = _num(p, "VisualFieldTestPointXCoordinate", -90, 90), _num(p, "VisualFieldTestPointYCoordinate", -90, 90)
        if x is None or y is None:
            return []
        seen, n = _words(p.get("StimulusResults")), _only(p, "VisualFieldTestPointNormalsSequence")
        db = _num(p, "SensitivityValue", -5, 60)
        out.append({"x": x, "y": y, "db": "<0" if seen == "NOT SEEN" else "0" if seen == "SEEN AT MAX" and db is None else "?" if db is None else f"{db:.0f}".replace("-0", "0"),
                    "dev": _num(n, "GeneralizedDefectCorrectedSensitivityDeviationValue", -60, 60), "p": _num(n, "GeneralizedDefectCorrectedSensitivityDeviationProbabilityValue", 0, 100)})
    return out if len(out) <= MAX_POINTS else []


def draw(ds, eye, when, device) -> bytes | None:
    """A PNG: on the left what was seen at each point (dB), on the right how far each point lies below its surroundings, darker the rarer that is in healthy eyes. Right and left, up and
    down as the patient sees it, as the file gives it. It names the eye, the test, the day and the machine, never the patient. None = the file has no points."""
    from PIL import Image, ImageDraw, ImageFont
    pts = _points(ds)
    if not pts:
        return None
    dev = [p for p in pts if p["dev"] is not None]
    wide, side, top = (1500 if dev else 760), 700, 110
    img = Image.new("L", (wide, top + side + 50), 255)
    d, font = ImageDraw.Draw(img), lambda n: ImageFont.load_default(n)      # noqa: E731
    d.text((30, 22), EYES.get(eye, "Eye not in the file"), 0, font(34))
    d.text((30, 68), "  ·  ".join(x for x in ("Visual field " + _test(ds), (when or "").replace("T", " ")[:16], device or "") if x.strip()), 60, font(20))
    reach = max(max(abs(p["x"]), abs(p["y"])) for p in pts) or 1
    xs = sorted({p["x"] for p in pts})
    step = min((b - a for a, b in zip(xs, xs[1:]) if b - a > 0.5), default=reach) * (side / 2 - 45) / reach
    size = max(11, min(30, int(step * 0.42)))

    def panel(left, title, rows, cell):
        cx, cy, k = left + side / 2, top + side / 2, (side / 2 - 45) / reach
        d.line((left + 20, cy, left + side - 20, cy), 215, 2)
        d.line((cx, top + 20, cx, top + side - 20), 215, 2)
        for p in rows:
            cell(p, cx + p["x"] * k, cy - p["y"] * k)
        d.text((cx, top + side + 20), title, 60, font(20), anchor="mm")

    def seen(p, x, y):
        d.text((x, y), p["db"], 0, font(size), anchor="mm")

    clear = all(p["p"] is None or p["p"] > 0 for p in dev)      # 0 could mean "never in healthy eyes" or "not given": then nothing is shaded

    def deviation(p, x, y):
        grey = next((g for limit, g in SHADES if clear and p["p"] is not None and p["p"] <= limit), None)
        r = size * 0.95
        if grey is not None:
            d.rectangle((x - r, y - r * 0.8, x + r, y + r * 0.8), grey)
        d.text((x, y), f"{p['dev']:.0f}".replace("-0", "0") if abs(p["dev"]) < 0.5 else f"{p['dev']:.0f}", 255 if grey is not None and grey < 140 else 0, font(size), anchor="mm")

    panel(20, "Sensitivity, dB", pts, seen)
    if dev:
        panel(770, "Pattern deviation, dB" + (", shaded: in 5, 2, 1, 0.5% of healthy eyes" if clear and any(p["p"] is not None for p in dev) else ", without shading (rarity not given)"), dev, deviation)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()
