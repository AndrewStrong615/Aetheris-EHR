"""Medicare's quality measures (MIPS), shown to the clinic: how it stands on eight that fit eye care, worked out from charts that are signed anyway (web: app/reports/quality/page.tsx, behind Reports).

NOTHING IS SENT to Medicare or to a registry, nobody is asked to enter anything, and it is no certified calculation: it shows early which patients a measure is still waiting for.

A SCORE THAT LOOKS BETTER THAN IT IS, IS THE FAULT THAT HARMS: the clinic would find out a year later, in its payments. So every case stands in exactly one group:
  met    the chart surely shows what the measure asks for
  not    it surely does not (in a running year: not yet)
  look   nobody can tell from the chart without reading it. It counts as NOT met in the percentage
  time   an operation whose 90 days are not over: not counted yet
  out    the measure leaves this case out, or it may: not counted, with the reason
A case of which only its PLACE in the measure is unclear (an eye disease beside the cataract, a visit without a visit code) is left out when it went well and is `look` when it did not (`_place`): the
percentage can then be too low, never too high. WORDS COUNT ONLY WHEN EVERY ONE OF THEM IS KNOWN (`_disc`, `_plans`, `_ordered`, `_seen`): a first version listed the words that speak against a case, and its reviewer walked past that
with 120 of 294 ordinary wordings ("poor view, 0.5 pink", "IOP stable for 3 months", "dilate next visit"). To understand more, add harmless words; never let an unknown one pass.

The definitions are those of the performance year 2026: measure descriptions, collection types and national averages from CMS's own data files (npm qpp-measures-data 12.0.0, December 2026: measures/2026,
benchmarks/2026, the codes of measure 141 from claims-related/data/qpp-single-source-2025). Medicare had not published its 2027 file there yet. The lists of diagnoses that take a cataract operation out
of 191 and 389 could not be read in full: `_BESIDE` is ours and wide on purpose.
"""
import datetime as dt
import re
from typing import Literal

from fastapi import Depends, Query

from . import ask_all, audit, auth, db, glance, join_charts, refraction, returns, said_findings, urgent
from .main import app, conn_for

DEFINED = 2026
LIMIT = 200
EYE = {"OD": "right eye", "OS": "left eye"}
GROUPS = ("met", "not", "look", "time", "out")

# id: the nationwide averages Medicare publishes (benchmark year 2024), one per way of reporting, because they are far apart. None published for 389.
_HEALTH, _REGISTRY = "from health records", "through registries"
MEASURES = {
    "012": [(76.2, _HEALTH)],
    "141": [(93.6, "on claims"), (98.2, _REGISTRY)],
    "117": [(62.1, _HEALTH), (91.8, _REGISTRY)],
    "019": [(86.7, _HEALTH)],
    "191": [(95.5, _HEALTH), (97.8, _REGISTRY)],
    "389": [],
    "130": [(87.1, _HEALTH), (92.3, _REGISTRY)],
    "374": [(46.4, _HEALTH), (89.5, _REGISTRY)],
}

_POAG = re.compile(r"H40(?:1[12][123][1-4]|15[123])")                     # primary open-angle and low-tension glaucoma with eye and stage, residual stage
_POAG_VAGUE = re.compile(r"H40(?:10|1[125])")                             # the same disease in a code without an eye or a stage: whether it counts is unclear
_POAG_EYE = re.compile(r"H40(?:1[12][123]\d|15[123])")                     # names an eye, with or without a stage
_RETINOPATHY = re.compile(r"E(?:08|09|10|11|13)3[1-5]")
_DIABETES, _DIABETES_VAGUE = re.compile(r"E1[013]|O24[0-3]"), re.compile(r"E0[89]")      # E08, E09: diabetes from another illness or a drug
VISIT = re.compile(r"920[01][24]|992(?:0[2-5]|1[2-5])")
CATARACT = {"66840", "66850", "66852", "66920", "66930", "66940", "66983", "66984"}
_COMPLEX = {"66982", "66987", "66988", "66989", "66991"}
_BY_NAME = re.compile(r"cataract|phaco|\bce ?/? ?iol\b|\biol\b|lens (?:implant|extraction|exchange)", re.I)
# other diseases that may keep an eye from seeing 20/40 whatever the operation did: cornea, iritis, retina, glaucoma, optic nerve, amblyopia, low vision, injuries
_BESIDE = re.compile(r"H1[5-8]|H2[01]|H252|H26[1-3]|H27|H3[0-6]|H4[0-24-8]|H43(?!39|81)|H53[0-4]|H5[45]|H59|S05|T85|E(?:08|09|10|11|13)3[1-5]|Q1[0-5]|C69|A185|B0[05]|B58")
_BESIDE_WORDS = re.compile(r"macul|retin|glaucom|corne|kerat|uveit|irit|optic|amblyop|strab|nystag|detach|occlusion|fuchs|dystroph|vitre|low vision|blind|\ba?rmd\b|\bamd\b|\bn?pdr\b|\b[cd]me\b|lazy eye|trauma|injur|subluxat|pseudoexfol", re.I)      # the same in a line without a code


def _plain(code) -> str:
    return str(code or "").upper().replace(".", "")


def _on(d: dt.date) -> str:
    return f"{d:%b} {d.day}, {d.year}"


def _age(born: dt.date | None, on: dt.date) -> int | None:
    return None if born is None else on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def _eyes(codes, pattern) -> set[str]:
    """The eyes that the codes themselves name (sixth character: 1 right, 2 left, 3 both)."""
    return {e for c in codes if pattern.fullmatch(c) for e in {"1": ("OD",), "2": ("OS",), "3": ("OD", "OS")}[c[5]]}


def _ordinary(v) -> bool:
    return any(VISIT.fullmatch(c) for c in v["cpt"])


NO_VISIT, MISTAKE = "No ordinary visit code on the bill, so it may not count", "This diagnosis was taken off the problem list as a mistake"


def _lines(d, p, year) -> list[dict]:
    """A line of the problem list counts while it stood there in the year: one taken off before, or written down after it, does not."""
    return [x for x in d["problems"].get(p, []) if x["recorded"] <= dt.date(year, 12, 31) and (x["ended"] is None or x["ended"] >= dt.date(year, 1, 1))]


def _which(eyes) -> str:
    return "both eyes" if set(eyes) == {"OD", "OS"} else EYE[min(eyes)]


def _row(group, patient_id, words, on=None, doctor=None, read=()) -> dict:
    return {"group": group, "patient_id": patient_id, "on": on, "doctor": doctor, "words": words, "read": list(read)}


def _place(row: dict, doubt: str | None) -> dict:
    """It is not clear that this case belongs to the measure at all."""
    if doubt and row["group"] != "out":
        row = {**row, "group": "out" if row["group"] in ("met", "time") else "look", "words": f"{doubt}. {row['words']}"}
    return row


# ---------- glaucoma ----------

_DISC = re.compile(r"\b(?:rims?|notch\w*|hemorrhage|drance|pallor|pale|pink|healthy|sharp|margins?|flat|thin\w*|sloping|atrophy|ppa|laminar|intact|normal|tilted|bayoneting|perfused|full|defect|wedge|cupping|isnt)\b")
_SAME = ((r"\bs/f/p\b", "sharp flat pink"), (r"\bp ?& ?s\b", "pink sharp"), (r"\bw/", "with "), (r"[;/&+](?=\s|[a-z])(?<!c/)", " , "), (r"\bwnl\b", "normal"), (r"\b(?:heme|hemorrhages|hem)\b", "hemorrhage"), (r"\bthin\w*|\bthinner\b", "thin"), (r"\bsup\b", "superior"), (r"\binf\b", "inferior"),
         (r"\bcupped\b|\bexcavated\b", "cupping"), (r"\b(?:at |x )?(?:1[0-2]|[1-9])(?: ?o['’]?clock)(?![\w.])|\bat (?:1[0-2]|[1-9])(?![\w.])|\b360(?! ?mic)\b", " "), (r"\bc:d\b|\bc to d\b|\bcup[ -]to[ -]dis[ck]\b", "c/d"), (r"(?<![\d.])(0?\.\d{1,2}) ?[/x] ?0?\.\d{1,2}(?![\d.])", r"\1"))      # "0.75 x 0.7": the vertical one


def _disc(box, eye: str | None = None) -> str | None:
    """What the box of the optic nerve lacks: None = the size of the cup AND a look at the disc itself are there, and every word of the box is known (glance.py reads the cup)."""
    text = " ".join(str(box or "").lower().split())
    if not text:
        return "nothing is written"
    for a, b in _SAME:
        text = re.sub(a, b, text)
    known = glance._WORDS["optic_nerve"] - {"oct", "rnfl"} | {"total", "respected", "isnt", "rule"}
    strange = re.search(r"[^a-z\d\s,;.:()/+-]", text) or any(w not in known | {"c", "d", "cdr", "cup", "ratio"} | (glance._OWN[eye] if eye else set()) for w in re.findall(r"[a-z]+", text))
    if strange:
        return f"“{str(box).strip()[:80]}”"
    cup = glance.numbers("optic_nerve", ("cup",), re.sub(r"\b(?:total|respected|isnt|rule)\b", " ", text), eye)
    if not cup and re.search(r"\d", text):
        return f"“{str(box).strip()[:80]}”"
    disc = _DISC.search(text)
    return None if cup and disc else "no size of the cup" if disc else "only the size of the cup, nothing about the disc itself" if cup else f"“{str(box).strip()[:80]}”"


def _glaucoma(d, year, today):
    """(patient, signed visits of the year with the diagnosis in day order, the eyes it names, doubt) for both glaucoma measures."""
    for p, all_ in d["visits"].items():
        here = [v for v in all_ if v["on"].year == year]
        if not here or (_age(d["people"][p]["dob"], dt.date(year, 1, 1)) or 0) < 18:
            continue
        wrong = d["mistakes"].get(p, set())
        mine = [v for v in here if any(_POAG.fullmatch(c) or _POAG_VAGUE.match(c) for c in v["icd"])]
        # every step: the visits about which nothing is unclear, else those with one doubt less, and that doubt
        billed = [v for v in mine if _eyes(v["icd"], _POAG)]
        right = [v for v in billed if _eyes(v["icd"] - wrong, _POAG)]
        if sure := [v for v in right if _ordinary(v)]:
            yield p, sure, set().union(*(_eyes(v["icd"] - wrong, _POAG) for v in sure)), None
        elif mine:
            eyes = set().union(*(_eyes(v["icd"], _POAG_EYE) for v in mine)) or {"OD", "OS"}
            yield p, right or billed or mine, eyes, NO_VISIT if right else MISTAKE if billed else "The glaucoma code names no eye or no stage, so it may not count for Medicare"
        elif lines := [x for x in _lines(d, p, year) if _POAG_VAGUE.match(_plain(x["code"]))]:
            yield p, here, _eyes({_plain(x["code"]) for x in lines}, _POAG_EYE) or {"OD", "OS"}, "Glaucoma stands on the problem list and on no bill of this year"


def _nerve(d, year, today):
    for p, visits, eyes, doubt in _glaucoma(d, year, today):
        done, later, lacks = {}, {}, {}
        for v in visits:
            for e in eyes:
                missing = _disc(v[f"optic_nerve_{e.lower()}"], e)
                if missing is None:
                    (later if v["corrected"] else done).setdefault(e, v)
                elif missing != "nothing is written" or e not in lacks:
                    lacks[e] = (missing, v)
        last = visits[-1]
        if set(done) == eyes:
            v = max(done.values(), key=lambda v: v["on"])
            row = _row("met", p, f"Cup and disc of the {_which(eyes)} described", v["on"], v["doctor"], [v["id"]])
        elif set(done) | set(later) == eyes:
            row = _row("look", p, "Described in a note that was corrected later", last["on"], last["doctor"], [last["id"]])
        else:
            left = sorted(eyes - set(done) - set(later))
            what = [f"{EYE[e]}: {lacks[e][0]}" for e in left]
            vague = any(lacks[e][0].startswith("“") for e in left) or done or later
            row = _row("look" if vague else "not", p, "Optic nerve, " + "; ".join(what), last["on"], last["doctor"], [last["id"]])
        yield _place(row, doubt)


# a plan for the pressure, in one sentence with its time: "Return in 3 months for an IOP check". Every word of the sentence is one of these, and nothing around it takes it back
_ABOUT = re.compile(r"\b(?:iop|(?:eye |intraocular )?pressure|tonometry|glaucoma|visual fields?|vf|hvf|oct (?:of )?(?:the )?(?:optic )?(?:nerves?|discs?|rnfl)|rnfl|gonioscopy|gonio)\b")
_PLAN = set("""a an the and or with for in of at to on her his him them me please we will plan repeat recheck rechecks check checks checked return returns rtc rto fu follow followup up see seen back come visit appointment appt again exam dilated dilation dfe
    iop iops pressure pressures eye eyes intraocular tonometry glaucoma visual field fields vf hvf humphrey oct optic nerve nerves disc discs rnfl gonioscopy gonio pachymetry test testing tests both right left od os ou
    day days wk wks week weeks mo mos month months year years yr yrs one two three four five six eight twelve next continue same current drops drop latanoprost timolol dorzolamide brimonidine bimatoprost travoprost q every""".split())
_BACK = re.compile(r"\b(?:declin\w*|refus\w*|cancel\w*|hold off|on hold|defer\w*|postpon\w*|skip\w*|instead|actually|sorry|scratch|disregard|not needed|no need|will think|wants? to wait|prefers? to|elsewhere|unless|only (?:if|when))\b", re.I)
_TESTS = re.compile(r"(?:(?:humphrey )?visual fields?|h?vf)(?: testing| test)?(?: (?:24-2|30-2))?|oct (?:of )?(?:the )?(?:optic )?(?:nerves?|discs?|rnfl|nerve fiber layer)(?: (?:and )?(?:rnfl|disc|nerve))?|(?:optic )?(?:nerve|disc|rnfl) oct|gonioscopy|pachymetry|central corneal thickness|slt|(?:selective )?laser trabeculoplasty|trabeculectomy|tube shunt|"
                    r"(?:refer|referral) to (?:a |the |our )?glaucoma(?: (?:specialist|service|surgeon|clinic))?|iop check|pressure check")
_WHEN = re.compile(r",? ?\b(?:(?:both|right|left|each) eyes?|o[dsu]|(?:at the )?next visit|(?:in|within) (?:a |an |one |two |three |four |six |\d{1,2}(?: ?- ?\d{1,2})? )(?:days?|weeks?|months?|years?)|today)(?=$|[ ,])")


def _ordered(title) -> bool:
    """A title that is, as a whole, a test or step for glaucoma."""
    text = " ".join(str(title or "").lower().split()).strip(" .")
    return bool(_TESTS.fullmatch(_WHEN.sub("", text).strip(" ,")))


def _plans(v) -> str | None:
    """A plan of care for the pressure that surely stands in this signed note, or None."""
    words = f"{v['follow_up'] or ''}\n{v['plan_text'] or ''}"
    if _BACK.search(words):
        return None
    for o in v["orders"] or []:
        if _ordered(o.get("title")):
            return f"ordered: {o['title'][:80]}"
    for s in re.split(r"[.;\n]+", words):
        text = re.sub(r"\bw/", "with ", re.sub(r"\bf/u\b", "followup", s.lower()))
        known = all(w in _PLAN for w in re.findall(r"[a-z]+", text)) and not re.search(r"[^\w\s,()/:-]", text)
        # "for 3 months" is how long something goes on, not when somebody comes back
        if known and _ABOUT.search(text) and not re.search(r"\bfor (?:a |an |\d[\d -]*|one |two |three |four |five |six |eight |twelve )(?:day|week|wk|month|mo|year|yr)", text) and returns.return_days(s, None):
            return f"“{' '.join(s.split())[:120]}”"
    return None


def _pressure(d, year, today):
    for p, visits, eyes, doubt in _glaucoma(d, year, today):
        measured = {e: [v for v in d["visits"][p] if v["on"].year == year and v[f"iop_{e.lower()}"] is not None] for e in eyes}
        last, plan = visits[-1], _plans(visits[-1])
        if none := sorted(e for e in eyes if not measured[e]):
            row = _row("not", p, f"No pressure measured this year, {_which(none)}", last["on"], last["doctor"], [last["id"]])
        elif plan:
            row = _row("look" if last["corrected"] else "met", p, ("In a note that was corrected later: " if last["corrected"] else "Plan at the last visit, ") + plan, last["on"], last["doctor"], [last["id"]])
        else:
            # Was it lowered by a fifth? Nobody writes down which pressure was the one before treatment, so the numbers are shown and a person decides
            told = []
            for e in sorted(eyes):
                now, top = measured[e][-1], max((v for v in d["visits"][p] if v[f"iop_{e.lower()}"] is not None and v["on"] <= measured[e][-1]["on"]), key=lambda v: v[f"iop_{e.lower()}"])
                told.append(f"{EYE[e]} {now[f'iop_{e.lower()}']} last, {top[f'iop_{e.lower()}']} the highest since {_on(dt.date(year - 1, 1, 1))}")
            row = _row("look", p, f"The plan of the last visit names no pressure check, test or referral with its time. {'; '.join(told)[:1].upper()}{'; '.join(told)[1:]}", last["on"], last["doctor"], [last["id"]])
        yield _place(row, doubt)


# ---------- diabetes ----------

_FILLER = set("a an and the of in at is are with no not o both all to on few mild moderate severe trace small large stable unchanged superior inferior nasal temporal central peripheral periphery macula macular retina retinal vessel vessels fovea foveal eye eyes right left od os ou "
              "scattered rare occasional some amount a worse improved cuff clock caliber red dark limited blocked change changes oct".split())
_KNOWN = {w for k in ("macula", "optic_nerve") for w in glance._WORDS[k]} | {w.lower() for w in said_findings.KNOWN} | set("nl wnl normal flat dry attached microaneurysm microaneurysms fluid intermediate geographic exudative dot blot horseshoe operculated subretinal intraretinal ma mas dbh dbhs cws irma nvd nve npdr pdr csme dme cme erm rpe av nicking attenuated attenuation tortuous lattice scar scars scars laser prp hole tear tears retinopathy exudates hemes heme pvd cobblestone crossing".split())
_STRANGE = {"red", "dark", "oct", "limited", "blocked", "open", "closed"}      # known words of an exam, and none of them says that the retina was seen


def _seen(box) -> bool:
    """Words that surely describe a retina somebody looked at: every one is known, and one of them is a finding."""
    text = str(box or "").lower()
    words = re.findall(r"[a-z]+", text)
    return bool(words) and "?" not in text and all(w in _KNOWN | _FILLER for w in words) and bool(set(words) - _FILLER - {"reflex"}) and not _STRANGE & set(words) and not re.search(r"\bnot\b|(?:19|20)\d\d", text)


def _retina(v) -> bool | None:
    """True: surely examined. None: something is written that nobody can count without reading it."""
    return True if any(map(_seen, v["retina"])) else None if any(re.search(r"\w", x or "") and not ask_all._NOT_LOOKED.search(x) for x in v["retina"]) else False


_RETINOPATHY_WORDS = re.compile(r"retinopath|\bn?pdr\b|macular edema|\b[cd]s?me\b", re.I)


def _diabetes(d, year, today):
    for p, visits in d["visits"].items():
        here = [v for v in visits if v["on"].year == year]
        age = _age(d["people"][p]["dob"], dt.date(year, 12, 31))
        if not here or age is None or not 18 <= age <= 75:
            continue
        lines, wrong = _lines(d, p, year), d["mistakes"].get(p, set())
        codes = {c for v in here for c in v["icd"]} | {_plain(x["code"]) for x in lines}
        sure, billed = any(_DIABETES.match(c) for c in codes - wrong), any(_DIABETES.match(c) for c in codes)
        words = None if billed else next((x["description"] for x in lines if not x["code"] and ask_all.has_problem("diabetes", x) is not False), None)
        if not billed and not words and not any(_DIABETES_VAGUE.match(c) for c in codes):
            continue
        doubt = (None if any(map(_ordinary, here)) else NO_VISIT) if sure else MISTAKE if billed else f"“{words[:80]}” stands on the problem list without a code" if words else "Diabetes from another illness or a medicine may not count for Medicare"
        sick = any(_RETINOPATHY.match(c) for c in codes) or any(_RETINOPATHY_WORDS.search(x["description"] or "") for x in lines)
        past = [v for v in visits if v["on"].year == year - 1]
        before = [] if sick or any(_RETINOPATHY.match(c) for v in past for c in v["icd"]) else past      # with retinopathy only this year counts
        photos = [s for s in d["photos"].get(p, []) if s["on"].year == year]
        last, put = here[-1], lambda g, w, v: _row(g, p, w, v["on"], v["doctor"], [v["id"]])      # noqa: E731
        good = lambda vs: [v for v in vs if _retina(v) and not v["corrected"]]      # noqa: E731
        if g := good(here):
            row = put("met", "Retina examined", g[-1])
        elif g := [s for s in photos if _seen(s["words"])]:
            row = _row("met", p, "Photo of the retina read", g[-1]["on"])
        elif g := good(before):
            row = put("met", "Retina examined the year before, no retinopathy", g[-1])
        elif g := [v for v in here + before if _retina(v)]:
            row = put("look", "Retina examined, in a note that was corrected later", g[-1])
        elif photos:
            row = _row("look", p, f"Photo of the retina, read as “{photos[-1]['words'].strip()[:90]}”", photos[-1]["on"])
        elif g := [v for v in here + before if _retina(v) is None]:
            row = put("look", "Was the retina seen? “" + next(x.strip()[:90] for x in g[-1]["retina"] if x and not _seen(x)) + "”", g[-1])
        elif g := [v for v in here if v["dilated"]]:
            row = put("look", "Dilating drops were given, and nothing is written about the retina", g[-1])
        else:
            row = put("not", "No exam or photo of the retina" + (" this year, and there is retinopathy" if sick else ""), last)
        yield _place(row, doubt)


def _told(d, year, today):
    for p, visits in d["visits"].items():
        here = [v for v in visits if v["on"].year == year]
        if not here or (_age(d["people"][p]["dob"], dt.date(year, 1, 1)) or 0) < 18:
            continue
        wrong, has = d["mistakes"].get(p, set()), lambda codes: any(_RETINOPATHY.match(c) for c in codes)      # noqa: E731
        sick, doubt = [v for v in here if has(v["icd"] - wrong)], None
        if sick:
            sick, doubt = ([v for v in sick if _ordinary(v)], None) if any(map(_ordinary, sick)) else (sick, NO_VISIT)
        elif sick := [v for v in here if has(v["icd"])]:
            doubt = MISTAKE
        elif has({_plain(x["code"]) for x in _lines(d, p, year)}):
            sick, doubt = here, "Retinopathy stands on the problem list and on no bill of this year"
        else:
            continue
        looked = [v for v in sick if _retina(v) is not False]
        if not looked:
            yield _row("out", p, "Diabetic retinopathy, and no exam of the retina written down at those visits", sick[-1]["on"], sick[-1]["doctor"], [sick[-1]["id"]])
            continue
        mail = [(v, x) for v in looked for x in d["letters"].get(v["id"], [])]
        gone = [(v, x) for v, x in mail if x["sent"] and x["sent"].year == year]
        put = lambda g, w, on, v: _row(g, p, w, on, v["doctor"], [v["id"]])      # noqa: E731
        sure = [(v, x) for v, x in gone if x["recipient"] == "primary care" and x["how"] in ("mailed", "faxed") and _retina(v) and (v["amended"] is None or x["at"] >= v["amended"])]
        if sure:
            v, x = sure[-1]
            row = put("met", f"Letter to primary care, {x['how']}", x["sent"], v)
        elif gone:
            v, x = gone[-1]
            row = put("look", f"Letter to {x['to_name'] or x['label']}, {x['how']}" + (": is this the doctor who treats the diabetes?" if x["recipient"] != "primary care" else ". The note was corrected after it had gone" if v["amended"] and x["at"] < v["amended"] else ": did the doctor get it, and was the retina seen?"), x["sent"], v)
        elif late := [(v, x) for v, x in mail if x["sent"]]:
            row = put("not", f"The letter went out after the end of {year}", late[-1][1]["sent"], late[-1][0])
        else:
            row = put("not", "The letter is written and has not gone out" if mail else "No letter about the exam to the doctor who treats the diabetes", looked[-1]["on"], looked[-1])
        yield _place(row, doubt)


# ---------- cataract surgery ----------

def _operations(d, year, today):
    """One per eye and day, January to September: (operation, doubt about its place, last day that counts)."""
    seen = {}      # the same operation may stand there twice, signed and typed in, a day or two apart
    for t in d["operations"]:
        if not (dt.date(year, 1, 1) <= t["on"] <= dt.date(year, 9, 30)) or (_age(d["people"][t["patient_id"]]["dob"], dt.date(year, 1, 1)) or 0) < 18:
            continue
        ours = t["code"] in CATARACT or t["kind"] == "cataract"
        if not ours and t["code"] not in _COMPLEX and not (not t["code"] and _BY_NAME.search(t["name"] or "")):
            continue
        doubt = None if ours else "Complex or combined cataract surgery" if t["code"] else f"“{t['name'][:60]}”, {t['source']}: it may not have been done here, or was more than cataract surgery"
        for e in ("OD", "OS") if t["eye"] == "OU" else (t["eye"],):
            key = next((k for k in seen if k[:2] == (t["patient_id"], e) and abs((k[2] - t["on"]).days) <= 7), (t["patient_id"], e, t["on"]))
            if key not in seen or seen[key][1] and not doubt:
                seen[key] = (t, doubt)
    for (p, e, on), (t, doubt) in sorted(seen.items(), key=lambda x: (x[0][2], str(x[0][0]), str(x[0][1]))):
        if not doubt:
            lines = [(x["code"], x["eye"], x["description"]) for x in d["problems"].get(p, [])] + [x for v in d["visits"].get(p, []) for x in v["dx"]]
            other = next((w or c for c, eye, w in lines if (_BESIDE.match(_plain(c)) if c else _BESIDE_WORDS.search(w or "")) and eye in (e, "OU", "NA", None)), None)
            doubt = other and f"{other[:90]}: another disease of the eye may take the operation out of this measure"
        yield {"patient_id": p, "eye": e, "on": t["on"], "doctor": t["doctor"]}, doubt, t["on"] + dt.timedelta(days=90)


def _after(d, o, until):
    return [v for v in d["visits"].get(o["patient_id"], []) if o["on"] < v["on"] <= until]


def _sight(d, year, today):
    for o, doubt, until in _operations(d, year, today):
        put = lambda g, w, v=None, o=o: _row(g, o["patient_id"], w, o["on"], o["doctor"], [v["id"]] if v else [])      # noqa: E731
        if o["eye"] not in EYE:
            yield put("look", "Nobody wrote down which eye was operated on")
            continue
        e, best = o["eye"].lower(), []
        for v in _after(d, o, until):
            for k in ("va_cc", "va_sc", "refraction"):
                seen = v[f"{k}_{e}"]
                if k == "refraction" and seen:
                    try:
                        seen = refraction.parse(seen).va
                    except ValueError:
                        seen = None
                if (low := urgent._logmar(seen)) is not None:
                    best.append((round(low, 3), bool(re.search(r" -\d", seen)), v["corrected"] or k == "refraction" and v["glasses"], v["on"], seen, v))
        good = [b for b in best if b[0] < .3 or b[0] <= .302 and not b[1]]      # "20/40 -2" misses letters of that line: a person decides
        name = EYE[o["eye"]]
        if clean := [b for b in good if not b[2]]:
            b = min(clean, key=lambda b: b[:4])
            row = put("met", f"{b[4]} in the {name} on {_on(b[3])}", b[5])
        elif today <= until and not good:
            row = put("time", f"{min(best, key=lambda b: b[:4])[4] if best else 'No vision'} in the {name} so far, until {_on(until)}")
        elif good or best and min(best, key=lambda b: b[:4])[0] <= .302:
            b = min(good or best, key=lambda b: b[:4])
            row = put("look", f"{b[4]} in the {name} on {_on(b[3])}" + (", in a note that was corrected later" if b[2] else ": is that 20/40?"), b[5])
        elif best:
            b = min(best, key=lambda b: b[:4])
            row = put("not", f"Best within 90 days: {b[4]} in the {name} on {_on(b[3])}", b[5])
        else:
            row = put("not", f"No vision of the {name} on file within 90 days")
        yield _place(row, doubt)


def _power(v, e):
    return refraction.parse(v[f"refraction_{e}"])


def _target(d, year, today):
    for o, doubt, until in _operations(d, year, today):
        put = lambda g, w, v=None, o=o: _row(g, o["patient_id"], w, o["on"], o["doctor"], [v["id"]] if v else [])      # noqa: E731
        if o["eye"] not in EYE:
            yield put("look", "Nobody wrote down which eye was operated on")
            continue
        e, name = o["eye"].lower(), EYE[o["eye"]]
        plans = [x for x in d["plans"].get(o["patient_id"], []) if x["eye"] == o["eye"] and x["on"] <= o["on"]]
        plan = plans[-1] if plans else None      # the newest row counts, also when it takes the plan back
        old = plan and (o["on"] - plan["on"]).days > 90
        found = [v for v in _after(d, o, until) if v[f"refraction_{e}"]]
        if not plan or plan["target"] is None or plan["moved"]:
            row = put("look", f"No planned glasses number for the {name} in the lens plan before the operation" if not plan or not plan["moved"] else f"The lens plan of the {name} was made before two charts were joined or separated")
        elif not found:
            row = put("time" if today <= until else "not", f"No glasses measurement of the {name} {'yet, until ' + _on(until) if today <= until else 'within 90 days'}")
        else:
            v = found[-1]
            changed = v["corrected"] or v["glasses"]
            try:
                x = _power(v, e)
                got = None if x.balance else x.sphere + (x.cyl or 0) / 2
            except ValueError:
                got = None
            if got is None:
                row = put("look", f"The glasses measurement of {_on(v['on'])} cannot be read as a number: “{v[f'refraction_{e}'][:60]}”", v)
            else:
                near = abs(got - float(plan["target"])) <= 1 + 1e-9
                row = put("look" if near and (changed or old) else "met" if near else "time" if today <= until else "not",
                          f"Planned {float(plan['target']):+.2f}, measured {got:+.2f} in the {name} on {_on(v['on'])}" + (", in a note that was corrected later" if near and changed else ". The plan was more than 90 days old" if near and old else ""), v)
        yield _place(row, doubt)


# ---------- every visit, and referrals ----------

def _medicines(d, year, today):
    for p, visits in d["visits"].items():
        child = (_age(d["people"][p]["dob"], dt.date(year, 1, 1)) or 0) < 18
        for v in visits:
            if v["on"].year == year:
                who = d["asked"].get(p, {}).get(v["on"])      # None: nobody; False: only the front desk, and Medicare speaks of the clinician
                row = _row("met" if who else "look" if who is False else "not", p, "The medication list was gone through with the patient" + (", by the front desk" if who is False else "") if who is not None else "No record that the medication list was gone through that day", v["on"], v["doctor"], [v["id"]])
                yield _place(row, "A child's visit may not count" if child else None if _ordinary(v) else NO_VISIT)


_CAME = re.compile(r"\b(?:report|letter|note|notes|consult\w*|results?)\b.{0,40}\b(?:back|received|arrived|came|here|in|filed|scanned|reviewed|on file)\b|\b(?:received|got|have|scanned|filed|reviewed)\b.{0,30}\b(?:report|letter|notes?|consult\w*)\b", re.I)
_CAME_NOT = re.compile(r"\b(?:no|not|never|without|waiting|pending|request\w*|asked|sent|send|went|will|when|until|duplicate|cancel\w*|closing|booked|scheduled)\b|n['’]t\b|\?", re.I)


def _reports(d, year, today):
    for p, all_ in d["referrals"].items():
        first = next((t for t in all_ if t["on"].year == year), None)      # only the first one of the year counts
        if not first or first["on"] > dt.date(year, 10, 31) or not any(v["on"].year == year for v in d["visits"].get(p, [])):
            continue
        what = first["title"][:90]
        if first["status"] == "done":
            inside = first["done"] and first["done"].year == year
            sure = first["filed"] or _CAME.search(first["resolution"] or "") and not _CAME_NOT.search(first["resolution"])
            yield _row("not" if not inside else "met" if sure else "look", p, f"{what}: " + (f"closed after the end of {year}" if not inside else "the report is back" if sure else f"closed as done. Is the report back? “{(first['resolution'] or '')[:90]}”"), first["on"])
        elif first["status"] == "cancelled":
            yield _row("look", p, f"{what}: closed without a report. {(first['resolution'] or '')[:90]}".strip(), first["on"])
        else:
            yield _row("not", p, f"{what}: no report yet", first["on"])


RULES = {"012": _nerve, "141": _pressure, "117": _diabetes, "019": _told, "191": _sight, "389": _target, "130": _medicines, "374": _reports}


def work_out(measure: str, d: dict, year: int, today: dt.date) -> list[dict]:
    """Every case of one measure, in one group each."""
    rows = []
    for r in RULES[measure](d, year, today):
        if r["patient_id"] in d["mixed"] and r["group"] != "out":      # a chart that may hold two people shows nothing for sure
            r = {**r, "group": "look", "words": "This chart may hold entries of two people. " + r["words"]}
        rows.append(r)
    return rows


def score(rows: list[dict]) -> dict:
    n = {g: sum(r["group"] == g for r in rows) for g in GROUPS}
    return {**n, "of": n["met"] + n["not"] + n["look"]}


# ---------- the rows on the server ----------

_RETINA = ", ".join(f"f.{b}_{s}" for b in ("macula", "vessels", "periphery") for s in ("od", "os"))
_BOXES = [f"{b}_{s}" for b in ("optic_nerve", "iop", "va_cc", "va_sc", "refraction") for s in ("od", "os")]


def load(conn, year: int) -> dict:
    """Two years of signed visits (an eye exam of the year before may count) and what stands beside them, by patient."""
    conn.execute("SET LOCAL jit = off")      # as owner.py: compiling takes longer than reading
    span = {"a": dt.date(year - 1, 1, 1), "b": dt.date(year, 12, 31)}
    d = {k: {} for k in ("visits", "problems", "mistakes", "letters", "photos", "plans", "asked", "referrals")}
    for v in conn.execute(
            f"""SELECT e.encounter_id AS id, e.patient_id, e.date_of_service AS on, e.provider_id AS doctor, f.dilation_time IS NOT NULL AS dilated, ARRAY[{_RETINA}] AS retina, {', '.join('f.' + b for b in _BOXES)}, f.plan_text,
                {ask_all.CORRECTED} AS corrected, (SELECT max(n.created_at) FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind = 'amendment' AND n.content->'glasses' IS NULL AND n.content->'billing_codes' IS NULL) AS amended,
                EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = e.encounter_id AND n.kind = 'amendment' AND n.content->'glasses' IS NOT NULL) AS glasses, coalesce(c.icd10_codes, n.content->'billing'->'icd10_codes', '[]') AS codes, coalesce(c.cpt_codes, jsonb_build_array(n.content->'billing'->'visit_code'), '[]') AS cpt, x.follow_up, x.orders
                FROM encounters e LEFT JOIN clinical_findings f USING (encounter_id)
                LEFT JOIN LATERAL (SELECT b.icd10_codes, b.cpt_codes FROM billing_claims b WHERE b.encounter_id = e.encounter_id AND b.superseded_at IS NULL ORDER BY b.created_at DESC LIMIT 1) c ON true
                LEFT JOIN LATERAL (SELECT s.content FROM notes s WHERE s.encounter_id = e.encounter_id AND s.kind = 'signed' ORDER BY s.version DESC LIMIT 1) n ON true
                LEFT JOIN LATERAL (SELECT n.content->>'follow_up' AS follow_up, coalesce(n.content->'orders', '[]') AS orders WHERE coalesce(c.icd10_codes, n.content->'billing'->'icd10_codes')::text ~* 'H40' OR e.patient_id IN (SELECT patient_id FROM problems WHERE code ~* '^H40')) x ON true      -- notes are large, and only the plan for glaucoma is read
                WHERE {ask_all.SIGNED} AND e.date_of_service BETWEEN %(a)s AND %(b)s ORDER BY e.date_of_service, e.created_at, e.encounter_id""", span).fetchall():
        codes = v.pop("codes")
        v["icd"] = {_plain(c.get("code")) for c in codes if c}
        v["dx"] = [(c.get("code"), c.get("eye"), c.get("description") or c.get("code")) for c in codes if c]
        v["cpt"] = [_plain(c.get("code")) for c in v["cpt"] if c]
        d["visits"].setdefault(v["patient_id"], []).append(v)

    def group(into, sql):
        for r in conn.execute(sql, span).fetchall():
            d[into].setdefault(r.pop("key"), []).append(r)
    kept = "patient_id IN (SELECT patient_id FROM patients)"      # of a joined chart nothing stays behind but doubles (ask_all.py)
    group("problems", f"SELECT patient_id AS key, code, description, eye, recorded_at::date AS recorded, ended_at::date AS ended FROM problems WHERE status <> 'mistake' AND {kept} ORDER BY recorded_at, problem_id")
    group("mistakes", f"SELECT patient_id AS key, code FROM problems WHERE status = 'mistake' AND code IS NOT NULL AND {kept}")
    d["mistakes"] = {p: {_plain(r["code"]) for r in rows} - {_plain(x["code"]) for x in d["problems"].get(p, [])} for p, rows in d["mistakes"].items()}      # written down again since: it stands
    group("letters", "SELECT encounter_id AS key, recipient, label, to_name, how, sent_at AS at, sent_at::date AS sent FROM letters WHERE created_at::date >= %(a)s ORDER BY created_at, letter_id")
    # a photo counts once a physician has read it, and the read still stands for the pictures that are there
    group("photos", "SELECT s.patient_id AS key, coalesce(s.study_local::date, s.study_at::date, e.date_of_service) AS on, coalesce(s.interpretation, '') AS words FROM imaging_studies s LEFT JOIN encounters e ON e.encounter_id = s.encounter_id "
                    "WHERE s.kind = 'fundus_photo' AND s.reviewed_at IS NOT NULL AND s.read_outdated_at IS NULL AND coalesce(s.study_local::date, s.study_at::date, e.date_of_service) BETWEEN %(a)s AND %(b)s "
                    "AND EXISTS (SELECT 1 FROM imaging_instances i WHERE i.study_id = s.study_id AND i.status = 'stored') ORDER BY 2, s.study_id")
    group("plans", "SELECT l.patient_id AS key, l.eye, l.target, l.set_at::date AS on, l.charts <> (SELECT coalesce(md5(string_agg(j.join_id::text || (j.undone_at IS NOT NULL)::text, ',' ORDER BY j.join_id)), '') FROM chart_joins j WHERE l.patient_id IN (j.kept, j.other)) AS moved "
                   "FROM lens_plans l ORDER BY l.set_at, l.plan_id")
    group("asked", "SELECT r.patient_id AS key, r.reviewed_at::date AS on, coalesce(u.role, '') <> 'frontdesk' AS clinical FROM chart_reviews r LEFT JOIN users u ON u.user_id = r.reviewed_by WHERE list = 'medications' AND reviewed_at::date BETWEEN %(a)s AND %(b)s ORDER BY clinical")
    d["asked"] = {p: {r["on"]: r["clinical"] for r in rows} for p, rows in d["asked"].items()}      # the clinical one counts when there are two
    group("referrals", "SELECT t.patient_id AS key, least(t.created_at::date, e.date_of_service) AS on, t.title, t.status, t.done_at::date AS done, t.resolution, t.report_study_id IS NOT NULL AS filed FROM tasks t LEFT JOIN encounters e ON e.encounter_id = t.encounter_id "
                       "WHERE t.kind = 'referral' AND t.patient_id IS NOT NULL AND least(t.created_at::date, e.date_of_service) BETWEEN %(a)s AND %(b)s ORDER BY 2, t.created_at, t.task_id")
    d["operations"] = conn.execute("SELECT t.patient_id, t.code, t.name, t.eye, t.done_on AS on, t.source, coalesce(e.provider_id, s.surgeon) AS doctor, s.kind FROM treatments t LEFT JOIN encounters e ON e.encounter_id = t.encounter_id LEFT JOIN surgeries s ON s.surgery_id = t.surgery_id "
                                   "WHERE t.removed_at IS NULL AND t.done_on BETWEEN %(a)s AND %(b)s ORDER BY t.done_on, t.recorded_at, t.treatment_id", span).fetchall()
    d["people"] = {r["patient_id"]: r for r in conn.execute("SELECT patient_id, first_name, last_name, dob FROM patients").fetchall()}
    for k in ("visits", "problems", "referrals"):
        d[k] = {p: rows for p, rows in d[k].items() if p in d["people"]}
    d["operations"] = [t for t in d["operations"] if t["patient_id"] in d["people"]]
    d["mixed"] = {r["patient_id"] for r in join_charts.shared(conn)}
    return d


def first_year(today: dt.date) -> int:
    """Medicare takes the numbers of a year until the end of March of the next one: until then that year is the one to look at."""
    return today.year - 1 if today.month <= 3 else today.year


_YEAR = Query(None, ge=2000, le=2100)


@app.get("/reports/quality", dependencies=[Depends(auth.require_role("admin"))])
def quality(year: int | None = _YEAR, conn=conn_for):
    """How many cases stand in which group, per measure. No patient in it."""
    today = db.today(conn)
    year = year or first_year(today)
    d = load(conn, year)
    audit.event(conn, "ADMIN", "reports", "quality")
    return {"today": today, "year": year, "years": [today.year - 1, today.year], "defined": DEFINED, "measures": [{"id": k, "averages": m, **score(work_out(k, d, year, today))} for k, m in MEASURES.items()]}


@app.get("/reports/quality/rows", dependencies=[Depends(auth.require_role("admin"))])
def quality_rows(measure: Literal[tuple(MEASURES)], group: Literal[GROUPS], year: int | None = _YEAR, conn=conn_for):
    """The patients of one group: the same rules, the same rows. What a person can still do something about comes first: the newest."""
    today = db.today(conn)
    d = load(conn, year or first_year(today))
    rows = [r for r in work_out(measure, d, year or first_year(today), today) if r["group"] == group]
    rows = sorted(rows, key=lambda r: (-(r["on"] or dt.date.min).toordinal(), d["people"][r["patient_id"]]["last_name"], d["people"][r["patient_id"]]["first_name"], str(r["patient_id"]), r["words"]))[:LIMIT]
    audit.read(conn, "patients", [{"patient_id": r["patient_id"]} for r in rows], "patient_id")
    audit.read(conn, "encounters", [{"encounter_id": e, "patient_id": r["patient_id"]} for r in rows for e in r["read"]], "encounter_id")      # words of that visit stand in the row
    names = {u["user_id"]: u["full_name"] for u in conn.execute("SELECT user_id, full_name FROM users").fetchall()}
    return [{"patient_id": r["patient_id"], "first_name": d["people"][r["patient_id"]]["first_name"], "last_name": d["people"][r["patient_id"]]["last_name"], "on": r["on"], "doctor": names.get(r["doctor"]), "words": r["words"]} for r in rows]
