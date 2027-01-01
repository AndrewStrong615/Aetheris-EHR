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
# The names of tests and results are free text in a file: only these words are shown, so that nothing else (a patient's name, say) gets into the line or the picture.
TEST_WORDS = set("sita standard fast faster swap full threshold fastpac dynamic normal top low vision macula glaucoma esterman binocular monocular superior nasal step peripheral g g1 g2 m m1 m2 n1 d1 screening central blue yellow white on swap fdt matrix zest stimulus size i ii iii iv v kinetic static head mounted".split())
RESULT_WORDS = set("within outside normal limits borderline abnormally high low sensitivity general generalized reduction of in and or not performed".split())
POINTS = {"24-2": 52, "30-2": 74, "10-2": 68}      # the fewest points such a test has (without those on the blind spot)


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


def _known(text, words):
    """Words of a file, if all of them are known ones."""
    got = _words(text)
    return got if got and all(w in words for w in re.findall(r"[^\W_]+", got.lower())) else ""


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
    found, left = [], False
    for n in names:
        if not n or not re.search(r"pattern|strategy", str(n), re.I):
            continue
        ws = [w for w in re.findall(r"[0-9]{2}-[0-9]C?(?![^\W_])|[^\W_]+", str(n)[:200]) if w.lower() not in ("visual", "field", "test", "pattern", "strategy")]
        known = [w for w in ws if re.fullmatch(r"[0-9]{2}-[0-9]C?|[0-9]{1,2}", w) or w.lower() in TEST_WORDS]
        left |= len(known) < len(ws)      # "blue on yellow" left out without a word would look like the ordinary test
        found.append(" ".join(known))
    return ", ".join([*dict.fromkeys(filter(None, found)), *(["name of the test not fully read"] if left else [])])[:160]


def _indices(ds):
    out = []
    for g in (ds.get("VisualFieldGlobalResultsIndexSequence") or [])[:12]:
        for o in (g.get("DataObservationSequence") or [])[:3]:
            name = SHORT.get(_words((_only(o, "ConceptNameCodeSequence") or {}).get("CodeMeaning"), 40).lower())
            told = (_only(o, "ConceptCodeSequence") or {}).get("CodeMeaning")
            said = told and (_known(told, RESULT_WORDS) or "not read (see the printout)")
            v = _num(o, "NumericValue", 0, 100) if (_only(o, "MeasurementUnitsCodeSequence") or {}).get("CodeValue") == "%" else None
            if name and (v is not None or said):
                out.append(f"{name} {said or _say(v) + '%'}")
    return list(dict.fromkeys(out))[:5]


def _percent(ds) -> bool:
    """False when the rarities of this file cannot be percent, as the standard wants them: a point no worse than expected is not among the lowest 5 of 100 (fractions of 1 would
    make a healthy field black), and none of 1 or less is anything but the 1 and 0.5 that machines print. Then no rarity and no estimate in percent is shown."""
    pts = [p for p in _points(ds) if p["p"]]
    return not any(p["dev"] is not None and p["dev"] >= -1 and p["p"] <= 5 for p in pts) and (not pts or max(p["p"] for p in pts) > 1 or all(p["p"] in (0.5, 1) for p in pts))


def line(ds) -> str:
    """"24-2: MD -4.21 dB (p < 2%), PSD 3.1 dB (p < 1%), VFI 92%. Fixation losses 1/14, false positives 2%, false negatives 3%." or "" when the file has no such numbers."""
    norm, percent = _only(ds, "ResultsNormalsSequence"), _percent(ds)
    several = len(ds.get("ResultsNormalsSequence") or []) > 1
    md, psd, mean = _num(norm, "GlobalDeviationFromNormal", -60, 60), _num(norm, "LocalizedDeviationFromNormal", 0, 60), _num(ds, "VisualFieldMeanSensitivity", 0, 60)
    found = [md is not None and f"MD {_say(md)} dB" + _rare(norm, "GlobalDeviationProbabilitySequence", "GlobalDeviationProbability") * percent,
             psd is not None and f"PSD {_say(psd)} dB" + _rare(norm, "LocalizedDeviationProbabilitySequence", "LocalizedDeviationProbability") * percent,
             several and "MD not clear in the file (more than one set of healthy eyes)",
             md is None and not several and mean is not None and f"mean sensitivity {_say(mean)} dB", *_indices(ds)]
    fix, trial = _only(ds, "FixationSequence"), _only(ds, "VisualFieldCatchTrialSequence")
    lost, looked = _num(fix, "PatientNotProperlyFixatedQuantity", 0, 999), _num(fix, "FixationCheckedQuantity", 1, 999)
    trust = [lost is not None and looked is not None and lost <= looked and f"fixation losses {_say(lost)}/{_say(looked)}"]
    if len(ds.get("VisualFieldCatchTrialSequence") or []) > 1 or len(ds.get("FixationSequence") or []) > 1:
        trust.append("reliability not clear in the file")
    for label, key, n in (("false positives", "FalsePositives", "PositiveCatchTrialsQuantity"), ("false negatives", "FalseNegatives", "NegativeCatchTrialsQuantity")):
        p = _num(trial, f"{key}Estimate", 0, 100) if percent and trial is not None and trial.get(f"{key}EstimateFlag") == "YES" else None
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


def _low(p):
    return -1 if p["db"] == "<0" else 99 if p["db"] == "?" else int(p["db"])


def draw(ds, eye, when, device, dated=True) -> bytes | None:
    """A PNG: on the left what was seen at each point (dB), on the right how far each point lies below its surroundings, darker the rarer that is in healthy eyes. Right and left, up and
    down as the patient sees it, as the file gives it. It names the eye, the test, the day and the machine, never the patient. None = the file has no points.
    WHAT THE FILE LACKS MUST BE SEEN: a point that is missing, or has no deviation or no rarity, would look like a healthy one, so it is marked and counted below the picture."""
    from PIL import Image, ImageDraw, ImageFont
    every = _points(ds)
    if not every:
        return None
    place = {}
    for p in every:      # tested twice: the lower one
        at = round(p["x"], 1), round(p["y"], 1)
        place[at] = min(place.get(at, p), p, key=lambda q: (_low(q), q["dev"] if q["dev"] is not None else -99))
    pts, test, percent = list(place.values()), _test(ds), _percent(ds)
    dev = any(p["dev"] is not None for p in pts)
    wide, side, top = (1500 if dev else 760), 700, 110
    shaded = dev and percent and any(p["p"] for p in pts)
    least = next((n for t, n in POINTS.items() if re.search(rf"(?<![0-9-]){t}(?![0-9])", test)), 0)
    lacks, again, no_dev, no_p = least - len(pts), len(every) - len(pts), sum(p["dev"] is None for p in pts), sum(p["dev"] is not None and not p["p"] for p in pts)
    notes = [lacks > 0 and f"Not complete: {len(pts)} points, such a test has at least {least}.", again and f"{again} tested twice: the lower value.",
             dev and no_dev and f"? = no deviation in the file ({no_dev}).", shaded and no_p and f"Framed = not said how rare ({no_p}).", not dated and when and "The file does not say the day of the test, only when it was written."]
    notes = [n for n in notes if n]
    img = Image.new("L", (wide, top + side + 50 + 28 * len(notes)), 255)
    d, font = ImageDraw.Draw(img), lambda n: ImageFont.load_default(n)      # noqa: E731
    d.text((30, 22), EYES.get(eye, "Eye not in the file"), 0, font(34))
    d.text((30, 68), "  ·  ".join(x for x in (f"Visual field {test}".strip(), f"{len(pts)} points", (when or "").replace("T", " ")[:16], device or "") if x.strip()), 60, font(20))
    for n, words in enumerate(notes):
        d.text((30, top + side + 44 + 28 * n), words, 0, font(20))
    reach = max(max(abs(p["x"]), abs(p["y"])) for p in pts) or 1
    gaps = [b - a for c in ("x", "y") for v in [sorted({p[c] for p in pts})] for a, b in zip(v, v[1:]) if b - a > 0.5]
    size = max(11, min(30, int(min(gaps, default=reach) * (side / 2 - 45) / reach * 0.42)))

    def panel(left, title, cell):
        cx, cy, k = left + side / 2, top + side / 2, (side / 2 - 45) / reach
        d.line((left + 20, cy, left + side - 20, cy), 215, 2)
        d.line((cx, top + 20, cx, top + side - 20), 215, 2)
        for p in pts:
            cell(p, cx + p["x"] * k, cy - p["y"] * k)
        d.text((cx, top + side + 20), title, 60, font(20), anchor="mm")

    def seen(p, x, y):
        d.text((x, y), p["db"], 0, font(size), anchor="mm")

    def deviation(p, x, y):
        v, r = p["dev"], size * 0.95
        box = (x - r, y - r * 0.8, x + r, y + r * 0.8)
        grey = next((g for limit, g in SHADES if p["p"] <= limit), None) if shaded and v is not None and p["p"] else None
        if grey is not None:
            d.rectangle(box, grey)
        elif shaded and v is not None and not p["p"]:
            d.rectangle(box, None, 90, 2)
        d.text((x, y), "?" if v is None else "0" if abs(v) < 0.5 else f"{v:.0f}", 255 if grey is not None and grey < 140 else 0, font(size), anchor="mm")

    panel(20, "Sensitivity, dB", seen)
    if dev:
        panel(770, "Pattern deviation, dB" + (", shaded: in 5, 2, 1, 0.5% of healthy eyes" if shaded else ", not shaded: how rare is not in the file" if percent else ", not shaded: how rare is not clear in the file"), deviation)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()
