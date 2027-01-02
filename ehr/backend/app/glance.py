"""Glaucoma and retina on one screen (components/encounter/Glance.tsx): what the physician wrote about the optic nerve, the field and the retina at each signed
visit, the scans, and the few numbers in those words that can be drawn over time. It stands beside over_time.py (pressure, vision, drops, treatments) and is
served by the same two routes.

It arranges what is on file and concludes nothing: never better, worse, stable or due.

A WRONG NUMBER ON A CURVE IS THE FAULT THAT HARMS, a missing one costs a glance: the words themselves always stand in the day's panel. So a number is drawn only
when its box is read as a whole: one value of that kind, and every other word of the box is on the list of ordinary words of that box. "0.6, was 0.4 last year",
"MD 4.2" (a loss without its sign), "left 0.7" in the right eye's box, "about 300" are shown as words, not drawn. To understand more, add a harmless WORD; never
let an unknown word pass. A box that was taken over from an earlier exam ("exam unchanged") was not measured that day and gives no number.
"""
import datetime as dt
import re

from . import audit, over_time, story

# the boxes of the exam that are shown, with the kinds of number each may hold
BOXES = {"optic_nerve": ("cup", "rnfl"), "visual_fields": ("md",), "macula": ("cst",), "vessels": (), "periphery": (), "vitreous": ()}
# what a physician's read of a scan may hold (one eye only: in a read of both eyes nobody can tell whose number it is)
READS = {"visual_field": ("md",), "oct_macula": ("cst",), "oct_nerve": ("rnfl",)}
LIMITS = {"cup": (0.05, 1.0), "rnfl": (30, 150), "md": (-35, 3), "cst": (100, 1200)}

_UM = r"(?: ?(?:µm|μm|um|microns?))?"
_IS = r"(?: thickness)?(?: is)?\s?[:=]?\s?"
_KINDS = {
    "cup": re.compile(r"(?<![\w.%-])(?:(?:c ?/ ?d|cup(?:[ -]to[ -]dis[ck])?|cdr)(?: ratio)?(?: of)? ?[:=]? ?)?(0?\.\d{1,2}|1\.0)(?: ?(?:c ?/ ?d|cup(?:[ -]to[ -]dis[ck])?)(?: ratio)?)?(?!\.\d|[\w%/-]| ?[x%])"),
    # only the average: "inferior RNFL 62" is one sector
    "rnfl": re.compile(rf"(?<![\w.])(?:(?:average|avg\.?|mean|global) rnfl{_IS}|rnfl(?: thickness)? ?[,:]? ?(?:average|avg\.?|mean|global) ?[:=]? ?)(\d{{2,3}}){_UM}(?!\.\d|[\w%/-]| ?[x%])"),
    # the sign is the meaning: without one nobody knows whether it was left out. "MD - 4.2" may be a dash.
    "md": re.compile(r"(?<![\w.])(?:md|mean deviation)(?: of| is)?\s?[:=]?\s?(?<=[\s:=])([-−–+]\d{1,2}(?:\.\d{1,2})?)(?: ?db)?(?: ?\(?p ?< ?\d+(?:\.\d+)? ?%\)?)?(?!\.\d|[\w%/-])"),
    "cst": re.compile(rf"(?<![\w.])(?:cst|cmt|crt|cft|central (?:(?:macular|subfield|retinal|foveal) thickness|subfield)){_IS}(\d{{3,4}}){_UM}(?!\.\d|[\w%/-]| ?[x%])"),
}
_TEST = re.compile(r"(?<![\w-])(24-2|30-2|10-2)(?![\w-])")
# other results of a field test that may stand beside its mean deviation
_BESIDE = re.compile(r"(?<![\w.])(?:(?:psd|pattern standard deviation)\s?[:=]?\s?\+?\d{1,2}(?:\.\d{1,2})?(?: ?db)?(?: ?\(?p ?< ?\d+(?:\.\d+)? ?%\)?)?|vfi\s?[:=]?\s?\d{1,3} ?%?|ght\s?[:=]?\s?(?:outside|within) normal limits)(?!\.\d|[\w%-])")
_GRADE = re.compile(r"(?<![\w.])[1-4]\+(?![\w.])")
_COMMON = set("a an and are with of the at is has no or good fair reliable reliability stable unchanged mild moderate severe early advanced trace few small large "
              "superior superiorly inferior inferiorly nasal nasally temporal temporally superotemporal superotemporally inferotemporal inferotemporally superonasal inferonasal central centrally diffuse focal".split())
_WORDS = {
    "optic_nerve": _COMMON | set("disc disk nerve rim rims healthy pink intact sharp margins margin flat full perfused notch notched notching thin thinned thinning pallor pale sloping vertical vertically cupping "
                                 "peripapillary atrophy ppa hemorrhage drance laminar dots bayoneting vessels tilted oct rnfl thinning defect wedge".split()),
    "visual_fields": _COMMON | set("hvf humphrey field visual sita fast faster standard full to confrontation arcuate step defect defects scotoma scotomas paracentral altitudinal hemifield dense deep shallow depressed depression "
                                   "generalized constricted constriction threatening fixation db".split()),
    "macula": _COMMON | set("oct macula macular fovea foveal dry flat drusen soft hard srf irf fluid subretinal intraretinal edema cystoid cysts ped pigment epithelial detachment rpe mottling changes atrophy geographic scar "
                            "hemorrhage hemorrhages exudate exudates erm epiretinal membrane contour normal reflex resolved persistent cnv fibrosis thickening".split()),
}
_WORDS["oct_macula"], _WORDS["oct_nerve"], _WORDS["visual_field"] = _WORDS["macula"], _WORDS["optic_nerve"], _WORDS["visual_fields"]
_SECTOR = re.compile(r"\b(?:superior|inferior|nasal|temporal|supero|infero|hemifield|sectoral|quadrant)")
# "0.7, inferior notch" is a cup. "thin rim 0.1" and "0.3 disc hemorrhage" are not: a bare number counts only behind words that describe the whole disc, and not in front of a part of it
_WHOLE, _PART = set("stable unchanged disc disk nerve the is pink healthy sharp flat full and good".split()), re.compile(r" ?(?:thin|rim|notch|ppa|peripapillary|atroph|dis[ck]|hemorrhage|drance|defect|wedge|pallor|laminar)")
# what names a measurement: with a number beside it that was not taken, the page says that it stands in words only
_NAMED = {"cup": re.compile(r"\b(?:c ?/ ?d|cup|cdr)\b|^\W*0?\.\d"), "rnfl": re.compile(r"\brnfl\b"), "md": re.compile(r"\bmd\b|mean deviation"), "cst": re.compile(r"\b(?:cst|cmt|crt|cft)\b|central (?:macular|subfield|retinal|foveal)|thickness")}
_OWN = {"OD": {"od", "right", "eye"}, "OS": {"os", "left", "eye"}}


def numbers(box: str, kinds, words, eye: str | None = None) -> dict:
    """{kind: value as written, "test": "24-2"} of one box, or {} when any word of it is not known: then it is for a person to read."""
    text = " ".join(str(words or "").lower().split())
    if not text or not kinds:
        return {}
    out, rest = {}, text
    if "md" in kinds:
        tests = set(_TEST.findall(rest))
        if len(tests) > 1:
            return {}
        rest = _BESIDE.sub(" , ", rest)
    for kind in kinds:
        found = list(_KINDS[kind].finditer(rest))
        if len(found) > 1:
            return {}
        if found:
            m = found[0]
            value, (low, high) = m[1].replace("−", "-").replace("–", "-"), LIMITS[kind]
            if not low <= float(value) <= high or re.search(r"\bno\W*$", rest[:m.start()]):
                return {}
            before, after = re.split(r"[,;.]", rest[:m.start()])[-1], rest[m.end():]
            if kind == "cup" and not re.search(r"c|/", m[0]) and (_PART.match(after) or any(w not in _WHOLE | (_OWN[eye] if eye else set()) for w in re.findall(r"[a-z]+", rest[:m.start()]))):
                return {}
            # one sector or half of the field is not the average: "inferior average RNFL 62", "CMT 410 temporal", "superior hemifield MD -9.1"
            if kind in ("rnfl", "cst") and (_SECTOR.search(before) or _SECTOR.search(re.split(r"[,;.]", after)[0])) or kind == "md" and (_SECTOR.search(" ".join(before.split()[-1:])) or "hemifield" in before + re.split(r"[,;.]", after)[0]):
                return {}
            if kind == "md" and re.search(r"\bno (?:good|reliable)\b", rest):
                return {}
            out[kind] = value
            rest = rest[:m.start()] + " , " + rest[m.end():]
    if "md" in out:
        test = _TEST.search(rest)
        out["test"] = test[1] if test else None
        rest = _TEST.sub(" , ", rest)
    rest = _GRADE.sub(" ", rest)
    if not out or re.search(r"[^a-z ,;.:()/-]", rest):      # another number, a question mark, "<", "~", another script
        return {}
    known = _WORDS[box] | (_OWN[eye] if eye else set())
    return out if all(w in known for w in re.findall(r"[a-z]+", rest)) else {}


def _point(on, kind, got, source, corrected=False) -> dict:
    return {"on": str(on), "value": float(got[kind]), "raw": "0" + got[kind] if got[kind].startswith(".") else got[kind], "test": got.get("test") if kind == "md" else None, "source": source, "corrected": corrected}


def _exams(chart, eye) -> list[dict]:
    """The signed visits that described something of the back of this eye, oldest first, as they were signed."""
    out, side = [], eye.lower()
    for v in chart["encounters"]:
        notes = [n for n in chart["notes"] if n["encounter_id"] == v["encounter_id"]]
        signed = [n for n in notes if n["kind"] == "signed"]
        if v["status"] not in ("signed", "billed") or not signed:
            continue
        content = max(signed, key=lambda n: n["version"])["content"]
        f, older = content.get("findings") or {}, content.get("unchanged") or {}
        words = {k: w for k in BOXES if (w := " ".join(str(f.get(f"{k}_{side}") if f.get(f"{k}_{side}") is not None else "").split()))}
        if words:
            out.append({"on": v["date_of_service"], "visit": str(v["encounter_id"]), "words": words, "from": {k: str(d) for k in words if (d := older.get(f"{k}_{side}"))}, "corrected": over_time._corrected(notes), "at": str(v.get("created_at") or "")})
    return sorted(out, key=lambda r: (r["on"], r["at"], r["visit"]))


def _of_both(chart) -> dict:
    """What belongs to no single eye: the words under "Tests" (one text for both eyes, never drawn), and the corrections written after a visit was signed."""
    tests, fixes = [], []
    for v in sorted(chart["encounters"], key=lambda v: (v["date_of_service"], str(v.get("created_at") or ""))):
        notes = sorted((n for n in chart["notes"] if n["encounter_id"] == v["encounter_id"]), key=lambda n: n["version"])
        signed = [n for n in notes if n["kind"] == "signed"]
        if v["status"] not in ("signed", "billed") or not signed:
            continue
        on, visit = str(v["date_of_service"]), str(v["encounter_id"])
        if said := " ".join(str((signed[-1]["content"].get("findings") or {}).get("test_results") or "").split()):
            tests.append({"on": on, "visit": visit, "text": said, "corrected": over_time._corrected(notes)})
        fixes += [{"on": on, "visit": visit, "text": t} for n in notes if n["kind"] == "amendment" and not n["content"].get("glasses") and (t := " ".join(str(n["content"].get("text") or "").split()))]
    return {"tests": tests, "fixes": fixes}


def _scans(chart, eye) -> list[dict]:
    """The studies of this eye that hold a picture. One that names no eye is listed for both, and says so."""
    days, out = {v["encounter_id"]: v["date_of_service"] for v in chart["encounters"]}, []
    for s in chart.get("imaging") or []:
        if s.get("no_images_left") or s.get("has_images") is False or s["eye"] not in (eye, "OU", "NA", "unknown", None):
            continue
        on, _ = story._taken(s, days)
        out.append({"on": on, "study": str(s.get("study_id") or ""), "kind": s["kind"], "eye": s["eye"] if s["eye"] in ("OD", "OS", "OU") else None, "read": (s["interpretation"] or None) if not s["read_outdated_at"] else None,
                    "outdated": bool(s["read_outdated_at"]), "dated": bool(s.get("study_local") or s.get("study_at"))})
    return sorted(out, key=lambda r: (r["on"], r["kind"], r["study"]))


def _series(exams, scans, files, eye) -> dict:
    """Every number that can be drawn, oldest first. The same value of one day, written in the note and standing in the scan's read or in the machine's file, is one.
    "unread" = the days on which a measurement is named with a number that nobody here could take for certain: the page says so, else a curve would just end, or an eye would look unmeasured."""
    out, unread = {k: [] for k in LIMITS}, []
    left = lambda on, kinds, words, got: unread.extend({"on": str(on), "kind": k} for k in kinds if k not in got and re.search(r"\d", str(words or "")) and _NAMED[k].search(" ".join(str(words or "").lower().split())))      # noqa: E731
    for e in exams:
        for box, kinds in BOXES.items():
            got = {} if box in e["from"] else numbers(box, kinds, e["words"].get(box), eye)
            if box not in e["from"]:
                left(e["on"], kinds, e["words"].get(box), got)
            for kind in kinds:
                if kind in got:
                    out[kind].append(_point(e["on"], kind, got, "note", e["corrected"]))
    for s in scans:
        got = numbers(s["kind"], READS.get(s["kind"], ()), s["read"], eye) if s["eye"] == eye and s["dated"] else {}
        left(s["on"], READS.get(s["kind"], ()), s["read"], got)
        for kind in READS.get(s["kind"], ()):
            if kind in got:
                out[kind].append(_point(s["on"], kind, got, "read"))
    for f in files:
        if f["eye"] != eye:
            continue
        m, test = re.search(r"(?:^|[:,.]) ?MD (-?\d{1,2}(?:\.\d+)?) dB", f["line"]), _TEST.match(f["line"])
        if not m:
            continue
        if "not fully read" in f["line"] or not LIMITS["md"][0] <= float(m[1]) <= LIMITS["md"][1] or not (test or f["line"].startswith("MD")):      # another pattern, or blue on yellow: another measurement
            unread.append({"on": str(f["on"]), "kind": "md"})
        else:
            out["md"].append(_point(f["on"], "md", {"md": m[1], "test": test[1] if test else None}, "file"))
    for kind, points in out.items():
        kept: list[dict] = []
        for p in points:      # the note first, then the read, then the file
            near = 0.06 if kind == "md" else 1e-9
            if not any(q["on"] == p["on"] and abs(q["value"] - p["value"]) < near and (q["test"] == p["test"] or None in (q["test"], p["test"])) for q in kept):
                kept.append(p)
        out[kind] = sorted(kept, key=lambda p: p["on"])
    have = {(k, p["on"]) for k, points in out.items() for p in points}      # the same day's number from another place is enough
    return {**out, "unread": [dict(t) for t in sorted({tuple(sorted(u.items())) for u in unread if (u["kind"], u["on"]) not in have}, key=lambda t: dict(t)["on"])]}


def build(chart: dict, today: dt.date, files=()) -> dict:
    """over_time.build, and for each eye {"exams", "scans", "cup", "rnfl", "md", "cst", "unread"}, and for both {"tests", "fixes"}. files: [{"eye", "on", "line"}] = results the field machine itself wrote."""
    data = over_time.build(chart, today)
    for eye in over_time.EYES:
        exams, scans = _exams(chart, eye), _scans(chart, eye)
        data[eye] |= {"exams": [{**{k: e[k] for k in ("visit", "words", "from", "corrected")}, "on": str(e["on"])} for e in exams],
                      "scans": [{**{k: s[k] for k in ("study", "kind", "eye", "read", "outdated", "dated")}, "on": str(s["on"])} for s in scans], **_series(exams, scans, files, eye)}
    return data | _of_both(chart)


def field_files(conn, patient_id) -> list[dict]:
    """What visual field machines wrote into their own files (visual_field.line), only from pictures that are this patient's beyond doubt and name their eye and day."""
    rows = conn.execute(
        "SELECT i.instance_id, i.laterality AS eye, coalesce(i.acquired_local::date, s.study_local::date, s.study_at::date) AS on, i.metadata->>'VisualField' AS line FROM imaging_instances i JOIN imaging_studies s USING (study_id, clinic_id) "
        "WHERE s.patient_id = %s AND s.kind = 'visual_field' AND i.status = 'stored' AND i.identity_check = 'match' AND i.laterality IN ('OD', 'OS') AND i.laterality_source = 'file' AND coalesce(i.acquired_local::date, s.study_local::date, s.study_at::date) IS NOT NULL "
        "AND coalesce(i.metadata->>'VisualField', '') <> '' ORDER BY 2, i.instance_id", (patient_id,)).fetchall()
    return audit.read(conn, "imaging_instances", rows, "instance_id")
