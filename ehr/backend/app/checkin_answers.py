"""What a patient answered on the clinic's tablet (tablet.py), read against the chart. Pure: no database, so the public demo runs the same code.

  rows(answers, chart)      what the chart does not say yet, one line each, in plain words: the technician unticks what is not right and puts the rest onto the chart with one press
  spoken(answers)           the same answers as sentences for the drug checks, from the moment they are saved until somebody has looked at them (said_risks.py, drug_check.py)
  merged(was, answers, kept) the history record after that press
  lines(said)               the history in words, for every screen and paper

NOTHING A PATIENT TYPED IS EVER TURNED INTO SOMETHING ELSE: a name stays as it was written, no dose is worked out, and what contradicts the chart ("no allergies" beside penicillin) is a line to
ask about, never a change. A question nobody answered is "not asked", never "no".
The questions stand in coding_data/checkin_questions.json (the web app holds the same file; a test compares them). BEFORE REAL USE an eye doctor must confirm the list and its wording."""
import hashlib
import json
import pathlib
import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from . import diseases, told_meds

Q = json.loads((pathlib.Path(__file__).parent / "coding_data" / "checkin_questions.json").read_text(encoding="utf-8"))
HEALTH, EYES = dict(Q["health"]) | {Q["pregnant"][0]: Q["pregnant"][1]}, dict(Q["eyes"])
NAMES = HEALTH | EYES
OPERATIONS, FAMILY, RELATIVES = dict(Q["operations"]), dict(Q["family"]), dict(Q["relatives"])
SOCIAL = {k: dict(v[1]) for k, v in Q["social"].items()}
SIDE = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}
MOST = 25

# Does the problem list say it already? Then the ticked disease needs no line of its own. Only by its code, or when the line says nothing but this disease: "No asthma", "Mother had asthma", "Kidney
# stones" and "Prediabetes" hold the word and are something else, and a disease taken for one of them would vanish from the drug checks with the press. To know more, add a whole wording.
ON_LIST = {"diabetes": (r"E0[89]|E1[013]", "diabetes|dm|t1dm|t2dm|iddm|niddm|diabetic retinopathy|diabetic macular edema"), "pressure": (r"I1[0-6]", "high blood pressure|hypertension|htn|arterial hypertension|systemic hypertension|elevated blood pressure"),
           "slow": (r"I44|I45|R00\.1|I49\.5", "slow heartbeat or heart block|slow heartbeat|bradycardia|sinus bradycardia|heart block|complete heart block|av block|sick sinus syndrome|sick sinus"),
           "failure": (r"I50", "heart failure|chf|congestive heart failure"), "heart": (r"I2[0-5]|I4[2-9]", "other heart|heart|coronary artery|coronary heart|cad|atrial fibrillation|afib|a fib|heart attack|myocardial infarction|irregular heartbeat|arrhythmia"),
           "stroke": (r"I6[0-9]|Z86\.73|G45", "stroke|cva|tia|ischemic stroke"), "lung": (r"J4[3-7]", "asthma or copd|asthma|copd|emphysema|obstructive pulmonary"), "kidney": (r"N1[7-9]", "kidney|ckd|kidney failure|renal failure|renal|renal insufficiency|end renal|esrd"),
           "liver": (r"K7[0-7]|B18", "liver|cirrhosis|liver cirrhosis|hepatitis|hepatitis b|hepatitis c|fatty liver"), "thyroid": (r"E0[0-7]", "thyroid|hypothyroidism|hyperthyroidism|hypothyroid|hyperthyroid|graves|thyroid eye"),
           "joints": (r"M0[5-9]|M3[245]|M45", "rheumatoid arthritis lupus or similar|rheumatoid arthritis|ra|lupus|sle|systemic lupus erythematosus|ankylosing spondylitis|sarcoidosis|sjogren syndrome|sjogrens syndrome|sj\u00f6gren syndrome"), "apnea": (r"G47\.3", "sleep apnea|obstructive sleep apnea|osa"),
           "cancer": (r"C\d\d|Z85", "cancer|breast cancer|prostate cancer|lung cancer|colon cancer|skin cancer|thyroid cancer|melanoma|lymphoma|leukemia"), "pregnant": (r"O\d\d|Z3[34]", "pregnant|pregnancy"),
           "glaucoma": (r"H40\.[1-6]|H42", "glaucoma|open angle glaucoma|poag|normal tension glaucoma|ntg|angle closure glaucoma|pseudoexfoliation glaucoma|pigmentary glaucoma"), "macula": (r"H35\.3[0-2]", "macular degeneration|age related macular degeneration|amd|armd|dry amd|wet amd|nonexudative amd|exudative amd|dry macular degeneration|wet macular degeneration"),
           "retina": (r"H33", "retinal tear or detachment|retinal tear|retinal detachment|retinal break|retinal hole"), "cataract": (r"H2[56]", "cataract|cataracts|nuclear sclerosis|nuclear cataract|nuclear sclerotic cataract"),
           "dry": (r"H04\.12|M35\.01|H16\.22", "dry|dry syndrome|keratoconjunctivitis sicca|meibomian gland dysfunction"), "iritis": (r"H20|H44\.1", "iritis or uveitis|iritis|uveitis|anterior uveitis|iridocyclitis"),
           "herpes": (r"B00\.5|B02\.3", "herpes infection|herpes keratitis|herpes simplex keratitis|hsv keratitis|herpes zoster ophthalmicus|hzo"), "lazy": (r"H53\.0", "lazy|amblyopia|refractive amblyopia|strabismic amblyopia")}
SMALL = frozenset("type 1 2 3 4 5 i ii mellitus essential primary chronic mild moderate severe stage advanced early disease of the in eye eyes right left both od os ou bilateral".split())      # said beside a disease, and it is the same one
_SAID_ON = re.compile(r"\s*\(said [^)]*\)$")
# "none", "NKDA" in a box for a name: nothing is there, and nobody is allergic to it (main._a_real_entry says the same to the staff)
_NOTHING = frozenset("no none nil na nka nkda nkfa nkma denies nothing not dont never zero".split())
_ABOUT_NOTHING = _NOTHING | frozenset("i have do any known current currently reported food drug drugs environmental other and or to med meds medication medications medicine medicines allergy allergies allergic that of am im take taking patient pt else aware know thing things problem problems disease diseases".split())
# beside a disease in the patient's own words: it may not be there, or not be theirs, so somebody asks. It only ever takes the tick away
_NOT_SURE = re.compile(r"\b(?:no|not|none|never|don'?t|doesn'?t|didn'?t|without|used to|had|was|were|maybe|perhaps|think|unsure|possibl[ey]|might|may|could|border\w*|pre\w*|mother|mom|father|dad|brother|sister|son|daughter|wife|husband|parents?|aunt|uncle|grand\w+|cousin|family|ago|cured|gone|over|just|only)\b|\?", re.I)


def _line(lo: int, hi: int):
    """One line of typed text: trimmed, no line breaks, nothing invisible."""
    def check(v: str) -> str:
        v = " ".join("".join(c if c.isprintable() else " " for c in v).split())
        if len(v) < lo:
            raise ValueError("is empty")
        if len(v) > hi:
            raise ValueError(f"is longer than {hi} characters")
        return v
    return Annotated[str, AfterValidator(check)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Med(_In):
    name: _line(1, 120)
    how: _line(0, 200) = ""
    eye: Literal["OD", "OS", "OU", "NA"] | None = None        # None: nobody said


class Allergy(_In):
    substance: _line(1, 120)
    reaction: _line(0, 200) = ""


class Operation(_In):
    what: Literal[*OPERATIONS]
    eye: Literal["OD", "OS", "OU", "NA"] = "NA"


class Relative(_In):
    what: Literal[*FAMILY]
    who: list[Literal[*RELATIVES]] = Field([], max_length=5)


class Social(_In):
    smoking: Literal[*SOCIAL["smoking"]] | None = None
    alcohol: Literal[*SOCIAL["alcohol"]] | None = None
    driving: Literal[*SOCIAL["driving"]] | None = None


class Said(_In):
    """The history record. Every question has three answers: something, "none" (asked, nothing), or nobody asked."""
    health: list[Literal[*HEALTH]] = Field([], max_length=40)
    health_none: bool = False                 # "None of these": what was not ticked was denied
    eyes: list[Literal[*EYES]] = Field([], max_length=40)
    eyes_none: bool = False
    operations: list[Operation] = Field([], max_length=20)
    operations_other: _line(0, 300) = ""
    operations_none: bool = False
    family: list[Relative] = Field([], max_length=20)
    family_none: bool = False
    social: Social = Social()
    other: _line(0, 300) = ""                 # another disease, in the patient's own words


CONTACT = {"phone": "Phone", "email": "E-mail", "address_line": "Street address", "city": "City", "state": "State", "zip": "ZIP code", "emergency_contact": "Emergency contact", "language": "Language"}


class Contact(_In):
    phone: _line(0, 40) = ""
    email: _line(0, 120) = ""
    address_line: _line(0, 200) = ""
    city: _line(0, 80) = ""
    state: _line(0, 2) = ""                   # the same lengths as main.Demographics
    zip: _line(0, 10) = ""
    emergency_contact: _line(0, 200) = ""
    language: _line(0, 60) = ""
    needs_interpreter: bool | None = None


class Answers(_In):
    contact: Contact = Contact()
    insurance: Literal["same", "changed", "none"] | None = None
    reason: _line(0, 300) = ""
    meds_added: list[Med] = Field([], max_length=MOST)
    meds_off: list[UUID] = Field([], max_length=100)           # lines of the list he says he does not take any more
    meds_right: bool = False                                   # "This is right", or "I take nothing" beside an empty list
    allergies_added: list[Allergy] = Field([], max_length=MOST)
    allergies_wrong: list[UUID] = Field([], max_length=100)    # lines of the list he says are not his: asked about, never taken off
    allergies_right: bool = False                              # "Nothing else", or "I have no allergies" beside an empty list
    history: Said = Said()


def _has(key: str, problems: list[dict]) -> list[dict]:
    """The lines of the problem list that say this disease already, and say it to the drug checks as loudly as the patient did."""
    code, words = ON_LIST[key]
    alone = lambda p: " ".join(w for w in _plain(_SAID_ON.sub("", p.get("description") or "")).split() if w not in SMALL)      # noqa: E731
    risks = lambda p: {g.split(",")[0] for g in diseases.groups(p)}      # noqa: E731
    mine = risks({"description": NAMES[key]})
    return [p for p in problems if (re.match(code, (p.get("code") or "").upper()) or alone(p) in words.split("|")) and mine <= risks(p)]


def _eye(e) -> str:
    return f", {SIDE[e]}" if e in SIDE else ""


def _plain(x: str) -> str:
    return " ".join(re.sub(r"[^\w%.]+|\.(?!\d)", " ", (x or "").casefold()).split())


def _nothing(x: str) -> bool:
    w = set(_plain(x.replace("'", "").replace("\u2019", "").replace("/", "").replace(".", "")).split())
    return not w or bool(w & _NOTHING) and w <= _ABOUT_NOTHING


def _denies(x: str) -> bool:
    """"no blood thinners", "not allergic to sulfa": the words begin with a no. Nobody can put that onto a list."""
    return _nothing(x) or _plain(x.replace("'", "").replace("\u2019", "")).split()[0] in _NOTHING | {"without"}


def eye_missing(m: dict) -> bool:
    """A drop without its eye."""
    return m.get("eye") is None and any(r.get("ask_eye") for r in told_meds.compare(told_meds.read(f"He takes {m['name']}."), []))


def med_words(m: dict) -> str:
    return f"{m['name']}{' (eye not said)' if eye_missing(m) else _eye(m.get('eye'))}{': ' + m['how'] if m.get('how') else ''}"


def _once(a: Answers) -> tuple[list[Allergy], list[Med]]:
    """What was typed twice is one line ("sulfa", "Sulfa"); two reactions of it stand in it both, and the same medicine with other directions stays a line of its own."""
    al, me = {}, {}
    for x in a.allergies_added:
        if was := al.get(_plain(x.substance)):
            x = Allergy(substance=was.substance, reaction="; ".join(dict.fromkeys(y for y in (was.reaction, x.reaction) if y))[:200])
        al[_plain(x.substance)] = x
    for m in a.meds_added:
        me.setdefault((_plain(m.name), m.eye, _plain(m.how)), m)
    return list(al.values()), list(me.values())


def _stop(x: str) -> str:
    return x if x.endswith((".", "!", "?")) else x + "."


def spoken(answers: dict | None) -> dict:
    """What the drug checks read beside the chart, in sentences: {"allergies", "problems", "reason": [...], "taken": [...]}. Everything that was typed is in it, a disease in the box for operations too."""
    a = Answers(**(answers or {}))
    s, (al, me) = a.history, _once(a)
    return {"allergies": [_stop(x.substance) if _denies(x.substance) else f"Allergic to {x.substance}{f' ({x.reaction})' if x.reaction else ''}." for x in al if not _nothing(x.substance)],
            "problems": [f"Patient is {NAMES[k].lower()}." if k == "pregnant" else f"Patient has {NAMES[k]}." for k in (*s.health, *s.eyes)] + [_stop(x) for x in (s.other, s.operations_other) if x and not _nothing(x)],
            "reason": [_stop(a.reason)] if a.reason else [], "taken": [f"He takes {m.name}{', ' + m.how if m.how else ''}." for m in me if not _denies(m.name)]}


def reason_known(typed: str, on_visit: str | None) -> bool:
    """Is it what the visit says already? "eye pain" is not in "no eye pain"."""
    return _plain(typed) in {_plain(on_visit), _plain((on_visit or "").split("; booked for: ")[0])}


def rows(answers: dict | None, chart: dict) -> list[dict]:
    """[{id, kind, text}]. kind: "reason" | "allergy" | "med" | "again" | "off" | "has" | "history" can be put onto the chart; "ask" cannot: somebody has to ask, and change the chart by hand.
    The id says what the line is about, so that an unticked line stays the same one while the patient goes on typing.
    chart: allergies, medications, problems (the active ones), said (the newest history or None) and said_at, reason (of the visit), open (the visit), shown (what stood on the tablet)."""
    a, out = Answers(**(answers or {})), []
    s, was, (al, me) = a.history, Said(**(chart.get("said") or {})), _once(a)

    def add(i, kind, text, **what):
        n = sum(r["id"].split("#")[0] == i for r in out)
        out.append({"id": f"{i}#{n + 1}" if n else i, "kind": kind, "text": text, **what})
    if a.reason and chart.get("open") and not reason_known(a.reason, chart.get("reason")):
        add("reason", "reason", f"Comes for: \u201c{a.reason}\u201d")
    have = {str(x["allergy_id"]): x for x in chart["allergies"]}
    for x in al:
        if _nothing(x.substance):
            if not a.allergies_right:
                add("nothing:allergies", "ask", f"Wrote \u201c{x.substance}\u201d under allergies")
        elif _denies(x.substance):
            add(f"allergy:{_plain(x.substance)}", "ask", f"Wrote under allergies: \u201c{x.substance}\u201d")
        elif same := [y for y in have.values() if _plain(y["substance"]) == _plain(x.substance)]:
            if x.reaction and _plain(x.reaction) not in {_plain(y.get("reaction")) for y in same}:
                add(f"reaction:{_plain(x.substance)}", "ask", f"Allergy to {x.substance}: writes \u201c{x.reaction}\u201d, the list says {same[0].get('reaction') or 'nothing about what happened'}")
        else:
            add(f"allergy:{_plain(x.substance)}", "allergy", f"Allergic to {x.substance}{f' ({x.reaction})' if x.reaction else ''}", put={"substance": x.substance, "reaction": x.reaction or None})
    for i in a.allergies_wrong:
        if str(i) in have:
            add(f"not:{i}", "ask", f"Says this is not right: allergy to {have[str(i)]['substance']}")
    seen = chart.get("shown") or {}
    if a.allergies_right and not al and have and not seen.get("allergies"):      # the list was not on the tablet (two charts that may be one person)
        add("no-allergies", "ask", f"Says there are no allergies. The list has: {', '.join(x['substance'] for x in have.values())}")
    meds = {str(m["med_id"]): m for m in chart["medications"]}
    if a.meds_right and not me and meds and not seen.get("medications"):
        add("no-meds", "ask", f"Says the patient takes no medicines. The list has: {', '.join(m['name'] for m in meds.values())}")
    for m in me:
        i = f"{_plain(m.name)}:{m.eye or ''}"
        if _nothing(m.name):
            if not a.meds_right:
                add("nothing:medicines", "ask", f"Wrote \u201c{m.name}\u201d under medicines")
        elif _denies(m.name):
            add(f"med:{i}", "ask", f"Wrote under medicines: \u201c{m.name}\u201d")
        elif same := [y for y in meds.values() if _plain(m.name) == _plain(y["name"]) and (m.eye in (None, "NA") or m.eye == y.get("eye"))]:
            if stopped := [y for y in same if y.get("use_kind") == "not using"]:
                if len(stopped) == len(same):
                    add(f"again:{stopped[0]['med_id']}", "again", f"Takes again: {stopped[0]['name']}{_eye(stopped[0].get('eye'))}{': ' + m.how if m.how else ''}", put=str(stopped[0]["med_id"]))
            if m.how and _plain(m.how) not in {_plain(y.get("sig")) for y in same}:
                add(f"how:{i}", "ask", f"{m.name}{_eye(m.eye)}: writes \u201c{m.how}\u201d, the list says {same[0].get('sig') or 'nothing about how'}")
        else:
            add(f"med:{i}", "med", f"Takes {med_words(m.model_dump())}", put={"name": m.name, "eye": m.eye or "NA", "sig": ("; ".join(x for x in (m.how, "eye not said") if x) if eye_missing(m.model_dump()) else m.how) or None})
    for i in a.meds_off:
        if str(i) in meds and meds[str(i)].get("use_kind") != "not using":
            m = meds[str(i)]
            add(f"off:{i}", "off", f"Does not take any more: {m['name']}{_eye(m.get('eye'))}", put=str(i))
    for k in (*s.health, *s.eyes):
        if not _has(k, chart["problems"]):
            add(f"has:{k}", "has", NAMES[k], put=NAMES[k])
    if s.other and not _nothing(s.other) and not any(_plain(s.other) == _plain(p.get("description")) for p in chart["problems"]):
        sure = not _NOT_SURE.search(s.other.replace("\u2019", "'"))
        add(f"other:{_plain(s.other)}", "has" if sure else "ask", s.other if sure else f"Wrote under other diseases: \u201c{s.other}\u201d", **({"put": s.other} if sure else {}))
    for none, group, had, had_none, had_had in ((s.health_none, HEALTH, s.health, was.health_none, was.health), (s.eyes_none, EYES, s.eyes, was.eyes_none, was.eyes)):
        for k in group if none else ():
            # said no to it before, and somebody has looked at that since the disease came onto the list: not again at every visit
            for p in [] if k in had or k == "pregnant" else _has(k, chart["problems"]):
                if not (had_none and k not in had_had and chart.get("said_at") and p["recorded_at"] <= chart["said_at"]):
                    add(f"no:{k}", "ask", f"Says no to {_low(NAMES[k])}. The list has: {p['description']}")
    old, new = dict(lines(was.model_dump())), dict(lines(s.model_dump()))
    for label, text in new.items():
        if old.get(label) != text:
            add(f"history:{label}", "history", f"{label}: {text}")
    return out


def _low(x: str) -> str:
    return x[0].lower() + x[1:] if x[1:2].islower() else x


OFF = "Said at check-in: does not take it any more"


def press(answers: dict, chart: dict, keep: set[str], today) -> dict:
    """One press: what the ticked lines put onto the chart, as said by the patient (tablet.review stores it, and the public demo). Nothing is ever taken off a list."""
    a, found = Answers(**answers), rows(answers, chart)
    kept = [r for r in found if r["kind"] != "ask" and r["id"] in keep]
    at = lambda kind: [r["put"] for r in kept if r["kind"] == kind]      # noqa: E731
    booked, asked_no = chart.get("reason"), any(r["id"].startswith("no:") for r in found)
    said = merged(chart["said"], answers, {r["id"] for r in kept}, {r["id"] for r in found if r["kind"] != "ask"})
    return {"kept": sorted(r["id"] for r in kept), "reason": (a.reason + (f"; booked for: {booked}" if booked else ""))[:1000] if any(r["kind"] == "reason" for r in kept) else None,
            "allergies": at("allergy"), "medications": at("med"), "off": at("off"), "again": at("again"), "problems": [f"Pregnant (said {today:%b} {today.day}, {today.year})" if x == NAMES["pregnant"] else x for x in at("has")],
            "reviews": _gone_through(a, chart, found, {r["id"] for r in kept}), "said": said if asked_no or said != Said(**(chart["said"] or {})).model_dump() else None}


def _gone_through(a: Answers, chart: dict, found: list[dict], kept: set[str]) -> list[dict]:
    """"That is everything" on the tablet, and somebody of ours has looked at it: the list was gone through with the patient today (main.asked). Only for the very list that stood on the tablet, and
    only when nothing about it was unticked or has to be asked. An empty list then means "none"."""
    out, shown = [], chart.get("shown") or {}
    for name, key, right, kinds, asks in (("allergies", "allergy_id", a.allergies_right, ("allergy",), ("not:", "no-allergies", "nothing:allergies", "allergy:", "reaction:")),
                                          ("medications", "med_id", a.meds_right, ("med", "off", "again"), ("no-meds", "nothing:medicines", "med:", "how:"))):
        mine = {str(x[key]) for x in chart[name] if x.get("use_kind") != "not using"}
        if right and name in shown and mine == set(shown[name]) and not any(r["kind"] in kinds and r["id"] not in kept or r["kind"] == "ask" and r["id"].startswith(asks) for r in found):
            out.append({"list": name, "none": not (chart[name] or any(r["kind"] in kinds and r["kind"] != "off" for r in found))})
    return out


PARTS = {"Eye operations": ("operations", "operations_other", "operations_none"), "Family": ("family", "family_none"), "Smoking": ("smoking",), "Alcohol": ("alcohol",), "Driving": ("driving",)}


def lines(said: dict | None) -> list[tuple[str, str]]:
    """[(label, text)]. Diseases stand on the problem list; what was asked and denied stands here."""
    if not said:
        return []
    s, out = Said(**said), []
    ops = [f"{OPERATIONS[o.what][0].lower() if not OPERATIONS[o.what].startswith('LASIK') else 'L'}{OPERATIONS[o.what][1:]}{_eye(o.eye)}" for o in s.operations] + ([s.operations_other] if s.operations_other else [])
    if ops or s.operations_none:
        out.append(("Eye operations", "; ".join(ops) or "none"))
    if s.family or s.family_none:
        out.append(("Family", "; ".join(f"{FAMILY[f.what][0].lower()}{FAMILY[f.what][1:]}{' (' + ', '.join(RELATIVES[w].lower() for w in f.who) + ')' if f.who else ''}" for f in s.family) or "none of the eye diseases asked about"))
    for k in SOCIAL:
        if v := getattr(s.social, k):
            out.append(({"smoking": "Smoking", "alcohol": "Alcohol", "driving": "Driving"}[k], SOCIAL[k][v].lower()))
    denied = [_low(NAMES[k]) for none, group, had in ((s.health_none, HEALTH, s.health), (s.eyes_none, EYES, s.eyes)) if none for k in group if k not in had and k != "pregnant"]
    if denied:
        out.append(("Denied", ", ".join(denied)))
    return out


def merged(was: dict | None, answers: dict, kept: set[str], offered: set[str]) -> dict:
    """The newest history with what was ticked in it. A part that was unticked, or not asked this time, stays as it was.
    offered: the lines that stood there. health, eyes: what the patient ticked; what of it is so stands on the problem list."""
    new, out = Answers(**answers).history, Said(**(was or {})).model_dump()
    for part in ("health", "eyes"):
        said, none = getattr(new, part), getattr(new, part + "_none")
        if said or none:
            out[part] = said      # also one that was unticked: it is not on the problem list, and nobody denied it either
            out[part + "_none"] = none and ("history:Denied" in kept or "history:Denied" not in offered)
    if any(k.startswith("other:") for k in kept):
        out["other"] = new.other
    for label, parts in PARTS.items():
        if f"history:{label}" in kept:
            for p in parts:
                if p in SOCIAL:
                    out["social"][p] = getattr(new.social, p)
                else:
                    out[p] = new.model_dump()[p]
    return out


def contact_changes(answers: dict | None, patient: dict, shown: dict | None = None) -> list[dict]:
    """[{key, label, was, new}] of what the patient wrote differently. A box left empty changes nothing. shown: what stood in the boxes; what the patient left as it was is not news, even when the
    front desk has changed it on the chart meanwhile."""
    c, shown = Answers(**(answers or {})).contact, shown or {}
    bare = lambda k, v: re.sub(r"\D", "", v or "")[-10:] if k == "phone" else _plain(v)      # noqa: E731
    new = lambda k: getattr(c, k) and bare(k, getattr(c, k)) not in (bare(k, patient.get(k)), bare(k, shown.get(k)))      # noqa: E731
    out = [{"key": k, "label": label, "was": patient.get(k), "new": getattr(c, k)} for k, label in CONTACT.items() if new(k)]
    want, was = c.needs_interpreter, patient.get("needs_interpreter")
    if want is not None and want != was and want != shown.get("needs_interpreter") and (want or was is not None or "language" in {x["key"] for x in out}):
        out.append({"key": "needs_interpreter", "label": "Needs an interpreter", "was": {True: "yes", False: "no"}.get(was), "new": "yes" if want else "no"})
    return out


def state(found: list[dict]) -> str:
    """What the person saw: the press is refused when the lines are others by now."""
    return hashlib.sha256(json.dumps(found, sort_keys=True).encode()).hexdigest()[:24]
