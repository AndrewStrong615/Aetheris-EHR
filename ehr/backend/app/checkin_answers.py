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

Q = json.loads((pathlib.Path(__file__).parent / "coding_data" / "checkin_questions.json").read_text(encoding="utf-8"))
HEALTH, EYES = dict(Q["health"]) | {Q["pregnant"][0]: Q["pregnant"][1]}, dict(Q["eyes"])
NAMES = HEALTH | EYES
OPERATIONS, FAMILY, RELATIVES = dict(Q["operations"]), dict(Q["family"]), dict(Q["relatives"])
SOCIAL = {k: dict(v[1]) for k, v in Q["social"].items()}
SIDE = {"OD": "right eye", "OS": "left eye", "OU": "both eyes"}
MOST = 25

# Does the problem list say it already? By code or by words; "ocular hypertension" is no high blood pressure.
ON_LIST = {"diabetes": (r"E0[89]|E1[013]", r"diabet"), "pressure": (r"I1[0-6]", r"(?<!ocular )(?<!intraocular )hypertension|high blood pressure|\bhtn\b"), "slow": (r"I44|I45|R00\.1|I49\.5", r"bradycard|slow heart|heart block|sick sinus"),
           "failure": (r"I50", r"heart failure|\bchf\b"), "heart": (r"I2[0-5]|I4[2-9]", r"coronary|heart (?:disease|attack)|atrial fib|\bcad\b|\bafib\b"), "stroke": (r"I6[0-9]|Z86\.73|G45", r"stroke|\btia\b|\bcva\b"),
           "lung": (r"J4[3-7]", r"asthma|\bcopd\b|emphysema"), "kidney": (r"N1[7-9]", r"kidney|renal|dialysis"), "liver": (r"K7[0-7]|B18", r"liver|cirrhosis|hepatitis"), "thyroid": (r"E0[0-7]", r"thyroid|graves"),
           "joints": (r"M0[5-9]|M3[245]|M45", r"rheumatoid|lupus|sjogren|sjögren|ankylosing|sarcoid"), "apnea": (r"G47\.3", r"sleep apn"), "cancer": (r"C\d\d|Z85", r"cancer|carcinoma|melanoma|lymphoma|leukemia"),
           "pregnant": (r"O\d\d|Z3[34]", r"pregnan"), "glaucoma": (r"H40\.[1-6]|H42", r"glaucoma(?! suspect)"), "macula": (r"H35\.3[0-2]", r"macular degeneration|\bamd\b|\barmd\b"), "retina": (r"H33", r"retinal (?:tear|detachment|break|hole)"),
           "cataract": (r"H2[56]", r"cataract"), "dry": (r"H04\.12|M35\.01|H16\.22", r"dry eye|keratoconjunctivitis sicca|meibomian"), "iritis": (r"H20|H44\.1", r"iritis|uveitis|iridocyclitis"), "herpes": (r"B00\.5|B02\.3", r"herpe|\bhsv\b|\bhzo\b|shingles"),
           "lazy": (r"H53\.0|H50", r"amblyop|lazy eye|strabism")}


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
    eye: Literal["OD", "OS", "OU", "NA"] = "NA"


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


def _has(key: str, problems: list[dict]) -> bool:
    code, words = ON_LIST[key]
    return any(re.match(code, p.get("code") or "") or re.search(words, p.get("description") or "", re.I) for p in problems)


def _eye(e) -> str:
    return f", {SIDE[e]}" if e in SIDE else ""


def _plain(x: str) -> str:
    return " ".join(re.sub(r"[^\w%.]+", " ", (x or "").casefold()).split())


def med_words(m: dict) -> str:
    return f"{m['name']}{_eye(m.get('eye'))}{': ' + m['how'] if m.get('how') else ''}"


def spoken(answers: dict | None, name=lambda med_id: None) -> dict:
    """{"words": [...], "taken": [...]}: what the drug checks read beside the chart. Everything that was typed is in it, a disease in the box for operations too."""
    a = Answers(**(answers or {}))
    s = a.history
    words = [f"Allergic to {x.substance}{f' ({x.reaction})' if x.reaction else ''}." for x in a.allergies_added]
    words += [f"Patient is {NAMES[k].lower()}." if k == "pregnant" else f"Patient has {NAMES[k]}." for k in (*s.health, *s.eyes)]
    words += [x if x.endswith((".", "!", "?")) else x + "." for x in (a.reason, s.other, s.operations_other) if x]
    return {"words": words, "taken": [f"He takes {m.name}{', ' + m.how if m.how else ''}." for m in a.meds_added]}


def rows(answers: dict | None, chart: dict) -> list[dict]:
    """[{id, kind, text, warn}]. kind: "reason" | "allergy" | "med" | "off" | "has" | "history" can be put onto the chart; "ask" cannot: somebody has to ask, and change the chart by hand.
    chart: allergies, medications, problems (the active ones), said (the newest history or None), reason (of the visit, or None when the visit is closed)."""
    a, out = Answers(**(answers or {})), []
    s, was = a.history, Said(**(chart.get("said") or {}))
    add = lambda i, kind, text: out.append({"id": i, "kind": kind, "text": text})      # noqa: E731
    if a.reason and chart.get("open") and _plain(a.reason) not in _plain(chart.get("reason") or ""):
        add("reason", "reason", f"Comes for: \u201c{a.reason}\u201d")
    have = {str(x["allergy_id"]): x["substance"] for x in chart["allergies"]}
    for i, x in enumerate(a.allergies_added):
        if _plain(x.substance) not in {_plain(y) for y in have.values()}:
            add(f"allergy:{i}", "allergy", f"Allergic to {x.substance}{f' ({x.reaction})' if x.reaction else ''}")
    for i in a.allergies_wrong:
        if str(i) in have:
            add(f"not:{i}", "ask", f"Says this is not right: allergy to {have[str(i)]}")
    if a.allergies_right and not a.allergies_added and have and not (chart.get("shown") or {}).get("allergies"):      # the list was not on the tablet (two charts that may be one person)
        add("no-allergies", "ask", f"Says there are no allergies. The list has: {', '.join(have.values())}")
    meds = {str(m["med_id"]): m for m in chart["medications"]}
    if a.meds_right and not a.meds_added and meds and not (chart.get("shown") or {}).get("medications"):
        add("no-meds", "ask", f"Says he takes no medicines. The list has: {', '.join(m['name'] for m in meds.values())}".replace("he takes", "the patient takes"))
    for i, m in enumerate(a.meds_added):
        if not any(_plain(m.name) == _plain(y["name"]) and (m.eye == "NA" or m.eye == y.get("eye")) for y in meds.values()):
            add(f"med:{i}", "med", f"Takes {med_words(m.model_dump())}")
    for i in a.meds_off:
        if str(i) in meds and meds[str(i)].get("use_kind") != "not using":
            m = meds[str(i)]
            add(f"off:{i}", "off", f"Does not take any more: {m['name']}{_eye(m.get('eye'))}")
    for k in (*s.health, *s.eyes):
        if not _has(k, chart["problems"]):
            add(f"has:{k}", "has", NAMES[k])
    if s.other and not any(_plain(s.other) == _plain(p.get("description")) for p in chart["problems"]):
        add("other", "has", s.other)
    old, new = dict(lines(was.model_dump())), dict(lines(s.model_dump()))
    for label, text in new.items():
        if label != "Denied" and old.get(label) != text:
            add(f"history:{label}", "history", f"{label}: {text}")
    return out


OFF = "Said at check-in: does not take it any more"


def press(answers: dict, chart: dict, keep: set[str], today) -> dict:
    """One press: what the ticked lines put onto the chart, as said by the patient (tablet.review stores it, and the public demo). Nothing is ever taken off a list."""
    a, found = Answers(**answers), rows(answers, chart)
    offered = {r["id"] for r in found if r["kind"] != "ask"}
    kept = [r for r in found if r["id"] in offered & keep]
    at = lambda kind: [r["id"].split(":", 1)[-1] for r in kept if r["kind"] == kind]      # noqa: E731
    booked = chart.get("reason")
    said = merged(chart["said"], answers, {r["id"] for r in kept}, offered)
    return {"kept": sorted(r["id"] for r in kept), "reason": (a.reason + (f"; booked for: {booked}" if booked else ""))[:1000] if at("reason") else None,
            "allergies": [{"substance": x.substance, "reaction": x.reaction or None} for x in (a.allergies_added[int(i)] for i in at("allergy"))],
            "medications": [{"name": x.name, "eye": x.eye, "sig": x.how or None} for x in (a.meds_added[int(i)] for i in at("med"))], "off": at("off"),
            "problems": [f"Pregnant (said {today:%b} {today.day}, {today.year})" if r["id"] == "has:pregnant" else r["text"] for r in kept if r["kind"] == "has"],
            "reviews": _gone_through(a, chart, found, {r["id"] for r in kept}), "said": said if said != Said(**(chart["said"] or {})).model_dump() else None}


def _gone_through(a: Answers, chart: dict, found: list[dict], kept: set[str]) -> list[dict]:
    """"This is right" on the tablet, and somebody of ours has looked at it: the list was gone through with the patient today (main.asked). Only for the very list that stood on the tablet, and
    only when nothing about it was unticked or has to be asked. An empty list then means "none"."""
    out, shown = [], chart.get("shown") or {}
    for name, key, right, kinds, asks in (("allergies", "allergy_id", a.allergies_right or a.allergies_added, ("allergy",), ("not:", "no-allergies")), ("medications", "med_id", a.meds_right or a.meds_added or a.meds_off, ("med", "off"), ("no-meds",))):
        mine = {str(x[key]) for x in chart[name] if x.get("use_kind") != "not using"}
        if right and name in shown and mine == set(shown[name]) and not any(r["kind"] in kinds and r["id"] not in kept or r["id"].startswith(asks) for r in found):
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
    denied = [NAMES[k].lower() if NAMES[k][1:2].islower() else NAMES[k] for none, group, had in ((s.health_none, HEALTH, s.health), (s.eyes_none, EYES, s.eyes)) if none for k in group if k not in had and k != "pregnant"]
    if denied:
        out.append(("Denied", ", ".join(denied)))
    return out


def merged(was: dict | None, answers: dict, kept: set[str], offered: set[str]) -> dict:
    """The newest history with what was ticked in it. A part that was unticked, or not asked this time, stays as it was.
    offered: the lines that stood there; a disease without a line is on the problem list already."""
    new, out = Answers(**answers).history, Said(**(was or {})).model_dump()
    for part in ("health", "eyes"):
        said, none = getattr(new, part), getattr(new, part + "_none")
        if said or none:
            out[part] = [k for k in said if f"has:{k}" in kept or f"has:{k}" not in offered]
            out[part + "_none"] = none and len(out[part]) == len(said)      # one was unticked: then "none of the others" is not sure either
    if "other" in kept:
        out["other"] = new.other
    for label, parts in PARTS.items():
        if f"history:{label}" in kept:
            for p in parts:
                if p in SOCIAL:
                    out["social"][p] = getattr(new.social, p)
                else:
                    out[p] = new.model_dump()[p]
    return out


def contact_changes(answers: dict | None, patient: dict) -> list[dict]:
    """[{key, label, was, new}] of what the patient wrote differently. A box left empty changes nothing."""
    c = Answers(**(answers or {})).contact
    bare = lambda k, v: re.sub(r"\D", "", v or "")[-10:] if k == "phone" else _plain(v)      # noqa: E731
    out = [{"key": k, "label": label, "was": patient.get(k), "new": getattr(c, k)} for k, label in CONTACT.items() if getattr(c, k) and bare(k, getattr(c, k)) != bare(k, patient.get(k))]
    if c.needs_interpreter is not None and c.needs_interpreter != patient.get("needs_interpreter") and (c.needs_interpreter or patient.get("needs_interpreter") is not None or "language" in {x["key"] for x in out}):
        out.append({"key": "needs_interpreter", "label": "Needs an interpreter", "was": {True: "yes", False: "no"}.get(patient.get("needs_interpreter")), "new": "yes" if c.needs_interpreter else "no"})
    return out


def state(found: list[dict]) -> str:
    """What the person saw: the press is refused when the lines are others by now."""
    return hashlib.sha256(json.dumps(found, sort_keys=True).encode()).hexdigest()[:24]
