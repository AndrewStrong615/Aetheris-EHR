"""The large sheet "Your eye drops" behind the take-home page: which bottle, which eye, morning, midday, evening, bedtime.

It says nothing that the list of medicines on the page does not say: it is made from that list and from nothing else, and only beside a plan that says nothing else either (drop_plan.py). A mark under "Morning" is a promise that the doctor meant the morning, so it is
set only when EVERY word of the directions is known (`read`). Whatever else the directions say is printed in the doctor's own words, without a mark; whatever is open, missing or said twice is "ask us before
you leave". To understand more wordings add a whole form to `_TOKENS`; never let an unknown word pass: "four times a day until Friday" is not "four times a day".

OURS, AND AN EYE DOCTOR MUST CONFIRM THEM BEFORE REAL USE: which times of the day stand for "twice", "three times" and "four times a day" (`_TIMES`), and the minutes between two drops (on the sheet itself).
"""
import re

from app import cds, drug_labels

TIMES = ("Morning", "Midday", "Evening", "Bedtime")
_TIMES = {2: (0, 2), 3: (0, 1, 3), 4: (0, 1, 2, 3)}      # three times: about eight hours apart
_COUNT = {w: n for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())} | {"a": 1, "once": 1, "twice": 2}
_N = r"\d{1,2}|a|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
_DAY = r"(?:(?:a|per|each) day|daily)"
_AT_NIGHT = r"(?:at (?:bedtime|night)|(?:every|each) night(?: at bedtime)?|nightly(?: at bedtime)?|before bed(?:time)?)"
_ONCE = rf"(?:(?:once|1 time|one time) {_DAY} )?"
# The whole language of the sheet. Directions that hold one word outside it get no marks.
_TOKENS = [(kind, re.compile(rf"(?:{form})(?![\w%/-])")) for kind, form in (
    ("then", r"and then|then|after that"),
    ("stop", r"stop"),
    # a time of day that was said. "twice a day, morning and evening" says it twice, and has to agree with itself
    ("at02", rf"(?:(?:twice|2 times|two times) {_DAY},? )?(?:(?:every|each|in the) )?morning and (?:(?:every|each|in the) )?evening"),
    ("at03", rf"(?:(?:twice|2 times|two times) {_DAY},? )?(?:(?:every|each|in the) )?morning and {_AT_NIGHT}"),
    ("at3", _ONCE + _AT_NIGHT),
    ("at0", _ONCE + r"(?:every|each|in the) morning"),
    ("at2", _ONCE + r"(?:every|each|in the) evening"),
    ("often", rf"(?P<often>twice|(?:2|3|4|two|three|four) times) {_DAY}(?: while awake)?|(?P<twelve>every 12 hours)"),
    # known, but no time of day was said
    ("words", rf"(?:once|1 time|one time) {_DAY}|daily|every day|every other day|every hour(?: while awake| around the clock| day and night)?|every (?:[2-8]|10) hours(?: while awake)?|(?:5|6|8|five|six|eight) times {_DAY}|once a week"),
    ("length", rf"for (?P<n>{_N}) (?P<unit>day|week|month)s?"),
    ("dose", r"(?:(?:1|one|a) drop|(?:a )?(?:thin|small|1/2[- ]inch|1/4[- ]inch|1 cm) (?:ribbon|strip|amount))(?: of (?:the )?ointment)?"),
    ("eye", r"(?:(?:in|into|to) )?(?:the |your )?(?P<side>(?:right|left|both|each) eyes?|od|os|ou)"),
    ("verb", r"instill|apply|place|put|use"),
    ("", r"[,;.]"))]
_SIDES = {"right eye": "right eye", "left eye": "left eye", "both eyes": "both eyes", "each eye": "both eyes", "od": "right eye", "os": "left eye", "ou": "both eyes"}


def read(how: str, eye: str | None) -> list[dict] | None:
    """The directions (already in plain words) as steps: [{"when": "First, for 1 week", "times": [0, 2], "how": "twice a day"}, ...]. `times` None: no time of day was said, "how" says what was.
    None when one word is not understood, when two things compete, when a step has no end although another follows, or when the eye is not the line's (`eye` None: any eye)."""
    text, steps, now, at, implied = re.sub(r"\s+", " ", how.lower()).strip(), [], {}, 0, False
    while at < len(text):
        if text[at] == " ":
            at += 1
            continue
        kind, m = next(((k, m) for k, form in _TOKENS if (m := form.match(text, at))), (None, None))
        if kind is None:
            return None
        at = m.end()
        if kind in ("then", "stop"):
            if now:
                steps.append(now)
            elif not steps:
                return None                                                  # "then twice a day": what stood in front of it is lost
            now = {}
            if kind == "stop":
                if not steps or not steps[-1].get("length") or text[at:].strip(" ."):
                    return None
                steps.append({"stop": True})
        elif kind == "eye":
            if eye and _SIDES.get(m["side"]) != eye:
                return None
        elif kind == "length":
            if "length" in now or not (n := int(m["n"]) if m["n"].isdigit() else _COUNT[m["n"]]):
                return None
            now["length"] = f"for {n} {m['unit']}{'' if n == 1 else 's'}"
        elif kind in ("dose", "verb", ""):
            if kind and now.get(kind):
                return None
            if kind:
                now[kind] = True
        else:
            if "how" in now:
                if "length" not in now or now.get("length_first"):           # "twice a day four times a day"; "for 1 week twice a day for 1 week daily": which belongs to which?
                    return None
                steps.append(now)
                now, implied = {}, True                                      # "four times a day for 1 week, twice a day for 1 week"
            now["length_first"] = "length" in now
            now["how"] = m[0]
            now["times"] = None if kind == "words" else [int(x) for x in kind[2:]] if kind.startswith("at") else list(_TIMES[2 if m["twelve"] else int(m["often"][0]) if m["often"][0].isdigit() else _COUNT[m["often"].split()[0]]])
    if now or not steps or "stop" not in steps[-1]:                          # an empty last one: "twice a day, then ..." and nothing behind it
        steps.append(now)
    if any("how" not in s and not s.get("stop") for s in steps):
        return None
    real = [s for s in steps if not s.get("stop")]
    if any("length" not in s for s in real[:-1]) or implied and "length" not in real[-1]:
        return None
    out = []
    for i, s in enumerate(steps):
        word = "First" if not i else "Then"
        if s.get("stop"):
            out.append({"when": "Then stop", "times": [], "how": ""})
        else:
            when = (f"{word}, {s['length']}" if len(steps) > 1 else s["length"][0].upper() + s["length"][1:]) if "length" in s else "After that" if i else None
            out.append({"when": when, "times": s["times"], "how": s["how"]})
    return out


_PER_ML = re.compile(r"(?:\d[\d.,]*\s*(?:mg|mcg)\b[\s-]*(?:[a-z]+[\s-]+){0,2})*\d[\d.,]*\s*(?:mg|mcg)\s*(?:/|per )\s*[\d.]*\s*(?:ml|gm?|gram)\b", re.I)      # a strength of drops or ointment: "3.5 mg/g", "22.3 mg-timolol 6.8 mg/mL"
_BODY = re.compile(r"(?:\b|\d)(?:mg|mcg)\b|\b(?:oral\w*|po|by mouth|tab(?:let)?s?|cap(?:sule)?s?|pills?|inhaler|puffs?|injections?|areds|vitamins?|omega|fish oil|supplements?)\b", re.I)
_SWALLOWED = re.compile(r"\b(?:by mouth|orally|tablets?|tabs?|capsules?|pills?|puffs?)\b", re.I)
_LAST = re.compile(r"\b(?:ointment|oint|ung|xe|gfs|gel)\b", re.I)
_OINTMENT = re.compile(r"\b(?:ointment|oint|ung)\b", re.I)
TODAY = ("New", "Prescribed today", "Changed")
ASK = "Ask us before you leave"
# A name may hold directions or a remark ("latanoprost (hold)", "Pred Forte weekends", "moxifloxacin - start after surgery"): every word of it has to be part of a name.
_FORMS = set("""ophthalmic eye drop drops solution suspension emulsion ointment oint ung gel forming gel-forming xe gfs pf preservative free preservative-free p z u ls acetate phosphate sodium maleate hydrochloride hcl tartrate hemihydrate besylate etabonate
mesylate dimesylate tromethamine fumarate sulfate and in ext extended generic otc brand percent sol soln susp opth ophth tears artificial lubricant lubricating lubricant sterile hydrate bromide nitrate nf usp mg ml g gram mcg per units iu""".split())
_NO_DROP = set("lid lids scrub scrubs wipes shampoo compress compresses warm cold cool hygiene contact lens lenses shield patch plug plugs wash eyewash mask bruder grid amsler balanced salt areds vitamin vitamins omega fish baby".split())
_NAMES = {w for n in [*cds.NAMES, *re.split(r",\s*", drug_labels.OTHER)] for w in re.findall(r"[a-z]{2,}", n.lower())} - _NO_DROP


_NUMBERS = re.compile(r"\b\d*\.?\d+\s?%|\b128\b|\b\d*\.\d+\b|\b[\d,]+ units\b(?:\s?(?:/|per )\s?(?:g|gram|ml)\b)?|\b\d+(?:\.\d+)?\s?ml\b")


def plain_name(name: str) -> bool:
    """Only a name, its strength and its form. Any other number may be how often or how long: "latanoprost x 7", "Pred Forte 4-3-2-1"."""
    bare = _NUMBERS.sub(" ", _PER_ML.sub(" ", name.lower()))
    return all(w in _NAMES or w in _FORMS for w in re.findall(r"[a-z]+", bare)) and not re.search(r"[\d:;?!]", bare)


def sheet(medicines: list[dict], twice, elsewhere_, unsure=frozenset(), others=(), visit=None) -> tuple[dict | None, list[str]]:
    """(the sheet or None, what the desk has to know). `medicines`: the page's table. `twice(a, b)`: do both bottles hold the same drug, or two of one kind? `elsewhere_(name, eye)`: no drop for home (a tablet, an injection of the clinic).
    `unsure`: names of lines the patient uses differently than the list says. `others`: what the page lists without a table ("Artificial tears"): named, so that nobody takes the sheet for all they have. `visit`: its day."""
    rows, stop, elsewhere, tell = [], [], [], []
    for m in medicines:
        name, eye = m["name"], m["eye"]
        if m["status"] == "Stop":
            stop.append(name + (f", {eye}" if eye else ""))
            continue
        open_ = m["status"] in ("Ask us", "Read this")
        if _BODY.search(_PER_ML.sub(" ", name)) or _SWALLOWED.search(m["how"]) or elsewhere_(name, eye) or not eye and not open_:
            elsewhere.append(name)                                           # a tablet stays a tablet, also when it was written down for "both eyes"
            continue
        row = {"name": name, "eye": eye if eye in _SIDES.values() else "", "how": m["how"], "ask": None, "since": None, "steps": None}
        rows.append(row)
        if open_:
            row["ask"] = None if "ask us" in m["how"].lower() else ASK
        elif not row["eye"]:
            row["ask"] = f"Which eye? {ASK}"
        elif "ask us" in m["how"]:
            pass                                                             # no directions on file: the line itself says so
        elif name in unsure:
            row["ask"] = f"You told us that you use it differently. {ASK}"
        elif not plain_name(name):
            row["ask"] = ASK
            tell.append(f"{name}: the name on the list holds more than a name, so the eye drop sheet sets no times for it. Ask the physician how it is used, and correct the line.")
        elif re.search(r"\btaper", m["how"], re.I):
            row["ask"] = f"{ASK} on which day to use fewer drops"
            tell.append(f"{name}: the directions say \u201ctaper\u201d and not when. Ask the physician for the steps and write them on the eye drop sheet.")
        else:
            steps = read(m["how"], eye)
            if steps and len(steps) > 1 and m["status"] not in TODAY:
                row["ask"] = f"{ASK} at which step you are now"
                tell.append(f"{name}: a course in steps that began before this visit ({m['how']}). Ask the physician at which step the patient is, and write it on the eye drop sheet.")
            else:
                row["steps"] = steps
                if steps and steps[0]["when"]:                              # the page may be printed days later, or hang there for weeks
                    row["since"] = m["was"] if m["status"] not in TODAY else visit and f"Prescribed on {visit}"
    form, ointment = lambda r: bool(_LAST.search(r["name"])), lambda r: bool(_OINTMENT.search(r["name"]))
    sides = lambda r: {"right eye", "left eye"} if r["eye"] in ("both eyes", "") else {r["eye"]}
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            if sides(a) & sides(b) and ointment(a) == ointment(b) and twice(a["name"], b["name"]) and (a["steps"] or b["steps"]):
                tell.append(f"{a['name']} and {b['name']} are the same medicine, or two of one kind, for the same eye, so the eye drop sheet sets no times for them. Ask the physician whether the patient uses both.")
                for r in (a, b):
                    r["steps"] = None
                    if "ask us" not in r["how"].lower():
                        r["ask"] = r["ask"] or f"Two bottles of one kind of medicine. {ASK} whether to use both"
    if not any(s["times"] for r in rows for s in r["steps"] or []) and not any("step" in (r["ask"] or "") or "fewer" in (r["ask"] or "") for r in rows):
        return None, []                                                      # nothing that the first page does not say better. A course under way has its row all the same: the step is written in by hand
    rows.sort(key=form)                                                      # drops first, ointments and gels last: the order of use
    if any(len(r["steps"] or []) > 1 for r in rows):
        tell.append("Write the dates of each step on the eye drop sheet: the page does not know on which day the patient begins.")
    return {"times": list(TIMES), "rows": rows, "stop": stop, "elsewhere": [*elsewhere, *others], "last": [r["name"] for r in rows if form(r)]}, tell
