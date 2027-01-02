"""Operations: planned for one eye, written up by the surgeon, and followed by their visits (migration 075, routes: surgery_routes.py). Only rules here, no database.

How it fits in, so that nobody does anything twice:
- an order that is surely a known operation ("Cataract surgery, left eye") becomes a plan when the visit is signed; any other wording stays the ordinary order it always was;
- the front desk sets the day, and the visits afterwards appear as ordinary follow-ups (recalls): booked, missed and overlooked like every other return visit, moved when the day moves;
- what should be ready before the operation is read off the chart (lens plan, medicines, allergies, open orders, those visits) and never ticked by hand;
- the operative note names only facts somebody entered. The lens, the complications and the course are never answered in advance. Signed, it puts the operation on the list of treatments.

NOTHING HERE FORBIDS AN OPERATION, SENDS OR BILLS ANYTHING, and nothing is ever said to be "ready" or "safe". BEFORE REAL USE a surgeon must confirm the days of the visits afterwards, the
list of medicines and the wording of the note: they are ours.
"""
import datetime as dt
import re
from decimal import Decimal, InvalidOperation

from . import drug_labels, lens_plan

EYES, OTHER = lens_plan.EYES, lens_plan.OTHER
ANESTHESIA = {"topical": "topical", "block": "a block", "sedation": "sedation", "general": "general anesthesia"}

# kind -> its name on the chart (lens_plan must know every word of it, or an old lens plan would be in doubt), how an order says it, the days of the visits afterwards.
# A wording that is not here stays an ordinary order, which costs nobody anything: add whole wordings, never a word that may be about something beside the operation.
KINDS = {
    "cataract": ("Cataract surgery", r"cataract (?:surgery|extraction|removal|operation)|phaco(?:emulsification)?|(?:phaco|ce|cataract extraction)(?: ?/ ?| with | and |, )(?:pc)?iol|ceiol", (1, 7, 30)),
    "trabeculectomy": ("Trabeculectomy", r"trabeculectomy|trab surgery", (1, 7, 30)),
    "tube": ("Tube shunt", r"(?:glaucoma )?(?:tube shunt|drainage (?:device|implant))(?: surgery)?|(?:ahmed|baerveldt)(?: (?:valve|tube|implant|shunt))?", (1, 7, 30)),
    "vitrectomy": ("Vitrectomy", r"(?:pars plana )?vitrectomy|ppv", (1, 7, 30)),
    "detachment": ("Retinal detachment repair", r"(?:retinal detachment|rd) (?:repair|surgery)|repair (?:of )?(?:the )?retinal detachment", (1, 7, 30)),
    "cornea": ("Corneal transplant", r"corneal? transplant(?:ation)?|dmek|dsaek|dsek|dalk|penetrating keratoplasty", (1, 7, 30)),
    "pterygium": ("Pterygium removal", r"pterygium (?:excision|removal|surgery)", (1, 7, 30)),
    "lids": ("Blepharoplasty", r"(?:upper (?:lid |eyelid )?)?blepharoplasty", (7, 30)),
    "ptosis": ("Ptosis repair", r"ptosis (?:repair|surgery)", (7, 30)),
    "strabismus": ("Strabismus surgery", r"strabismus (?:surgery|repair)|eye muscle surgery", (1, 30)),
    "other": ("", None, (1, 7, 30)),      # by hand only, with a name of its own
}
_ASKS = r"(?:please )?(?:(?:schedule|plan|book|set up|arrange|proceed with|go ahead with|needs?) )?(?:for )?(?:the )?"
_EYE = r"(?:(?:,|:|-)? ?(?:of |for |in |on )?(?:the |her |his |their )?(?:right|left|both)(?: eyes?)?|(?:,|:|-)? ?(?:od|os|ou|re|le)|,? ?\((?:right|left|both)(?: eyes?)?\))"
# how soon, as far as order_details.order_due reads it: it stands on the plan as `wanted_by`
_SOON = r"(?:,? ?(?:today|tonight|tomorrow|now|asap|stat|urgent(?:ly)?|emergently|this week|within (?:\d+|two|three) (?:hours|days)))"
_ORDER = {k: re.compile(rf"(?:urgent )?{_ASKS}(?:(?:right|left|both|od|os|ou)(?: eyes?)?,? )?(?:{rx}){_EYE}?{_SOON}?[ .]*", re.I) for k, (_, rx, _) in KINDS.items() if rx}


def of_order(title: str, eye: str | None) -> str | None:
    """The kind of operation this order surely asks for, the whole title being a known wording with an eye. "Cardiac clearance for cataract surgery", "Discuss cataract surgery" and the like are none."""
    said = " ".join((title or "").split())
    if eye not in ("OD", "OS", "OU") or any(_SIDE[m.lower()] != eye for m in _SIDES.findall(said)):
        return None
    return next((k for k, rx in _ORDER.items() if rx.fullmatch(said)), None)


_SIDE = {"right": "OD", "left": "OS", "both": "OU", "od": "OD", "os": "OS", "ou": "OU", "re": "OD", "le": "OS"}
_SIDES = re.compile(r"\b(right|left|both|od|os|ou|re|le)\b", re.I)          # in a few words that are surely an order (or a name), every one of them is an eye
# "the right upper lid was marked", "left cornea"; not "left in the capsule", "right-handed"
_PART = re.compile(r"\b(right|left)\b(?!-| (?:in|on|with|at|to|out|behind|intact|untreated|alone|open|for|as|the|away|hand|handed|side(?! of the)|after|over|and then)\b)(?=(?:[ -][\w']+){0,3}?[ -](?:eyes?|lids?|eyelids?|brow|canthus|cornea\w*|lens|cataract|capsul\w*|pupil\w*|"
                   r"orbit\w*|globe|conjunctiva\w*|retina\w*|macula\w*|rect(?:us|i)|oblique|sclera\w*|iris|ptosis|pterygium|levator|limbus|extraction|phaco\w*|vitrectomy|trabeculectomy|tube|graft)\b)", re.I)


def _named(text: str) -> list[str]:
    """The eyes a text names, as OD, OS, OU."""
    out = [{"right": "OD", "left": "OS", "both": "OU"}[m.lower()] for m in re.findall(r"\b(right|left|both)\b(?=(?: \w+)? ?eyes?\b|[ .,)]*$|,? \w+ (?:surgery|extraction))", text, re.I)]
    out += [_SIDE[m.lower()] for m in [*_PART.findall(text), *re.findall(r"\b(RE|LE)\b", text)]]
    return out + [m.upper() for m in re.findall(r"\b(OD|OS|OU|od|os|ou|Od|Os|Ou)\b", text)] + [{"o.d": "OD", "o.s": "OS", "o.u": "OU"}[m.lower()] for m in re.findall(r"\b(o\.d|o\.s|o\.u)\b", text, re.I)]


def names_an_eye(name: str) -> bool:
    return bool(_SIDES.search(name))


_WITH_LENS = re.compile(r"cataract|phaco|\blens\b|\b(?:pc|ac|ce)?iols?\b|lensectomy", re.I)


def has_lens(s: dict) -> bool:
    """An operation in which a lens is put in, or taken out: also one with a name of its own, "Cataract surgery with trabeculectomy"."""
    return s["kind"] == "cataract" or s["kind"] == "other" and bool(_WITH_LENS.search(s["name"]))


def eyes(eye: str) -> tuple[str, ...]:
    return ("OD", "OS") if eye == "OU" else (eye,)


def called(s: dict) -> str:
    """"cataract surgery, left eye", also inside a sentence. "DMEK" keeps its capitals."""
    n = s["name"]
    return f"{n if n[1:2].isupper() else n[0].lower() + n[1:]}, {EYES[s['eye']]}"


def day_words(d: dt.date) -> str:
    return f"{d:%b} {d.day}, {d.year}"


def visit_name(n: int) -> str:
    return f"Month {n // 30}" if n % 30 == 0 else f"Week {n // 7}" if n % 7 == 0 else f"Day {n}"


def visit_reason(s: dict, n: int) -> str:
    return f"{visit_name(n)} after {called(s)}"


def grace(n: int) -> int:
    """Days such a visit can wait: a quarter of the time since the operation, as for every ordered return (main.LATE_AFTER)."""
    return min(30, n // 4)


def fits(n: int, day: dt.date | None, at: dt.date) -> bool:
    """Is a visit on this day the one `n` days after an operation? Never another day for the first day's visit, and always after the operation."""
    return bool(day) and day < at and abs((at - day).days - n) <= grace(n)


def steps(s: dict, day: dt.date | None, visits: list[dict], today: dt.date) -> dict:
    """What becomes of the visits afterwards when the operation is on `day` (None: on no day). visits: its recalls, with `booked` = the day of the live appointment, `seen_on` = of the visit that completed it.
    {"add": [(n, due_on)], "move": [(recall_id, due_on)], "close": [recall_id], "tell": [lines for the front desk], "over": [n]}: a booked visit is never touched, somebody has to call the patient.
    over: days that had gone by already when the operation was written up, so nobody is asked to book them."""
    out, seen = {"add": [], "move": [], "close": [], "tell": [], "over": []}, set()
    for v in visits:
        n = v["after_days"]
        # a visit BEFORE the operation (it was put off, the patient came all the same) is not the one after it
        if v["status"] in ("due", "scheduled") or v["status"] == "done" and not (day and v["seen_on"] and v["seen_on"] <= day):
            seen.add(n)
        if v["status"] not in ("due", "scheduled") or v.get("also"):      # also: at the same time the return a physician ordered, on that physician's day
            continue
        due = day + dt.timedelta(days=n) if day and n in s["after_days"] else None
        if v["status"] == "due":
            out["move" if due else "close"].append((v["recall_id"], due) if due else v["recall_id"])
        else:
            if due:
                out["move"].append((v["recall_id"], due))
            if v["booked"] and v["booked"] >= today and not (due and day < v["booked"] <= due + dt.timedelta(days=grace(n)) and (due - v["booked"]).days <= grace(n)):
                out["tell"].append(f"{visit_name(n)} is booked for {day_words(v['booked'])}" + (f" and belongs on {day_words(due)}." if due else ": ask whether that visit is still needed."))
    for n in s["after_days"] if day else ():
        if n not in seen:
            due = day + dt.timedelta(days=n)
            if due + dt.timedelta(days=grace(n)) >= today:
                out["add"].append((n, due))
            else:
                out["over"].append(n)
    return out


def same_visit(visits: list[dict], dos: dt.date, day: dt.date) -> dict | None:
    """The visit after an operation that this ordered return surely is ("return in 1 week" at the first day's visit): one visit, not two. visits: open recalls of operations of this patient, with `operated` = its day.
    Said at a visit before the operation it is another one, and a visit after an operation never moves out of its own time: it would be seen too late."""
    there = [v for v in visits if v["operated"] and dos >= v["operated"] and (at := v["booked"] if v["status"] == "scheduled" else v["due_on"]) and fits(v["after_days"], v["operated"], day) and abs((at - day).days) <= grace(v["after_days"])]
    return min(there, key=lambda v: abs((v["due_on"] - day).days)) if there else None


# ---------- before the operation ----------

_THINNER = re.compile(r"\b(?:warfarin|coumadin|jantoven|eliquis|apixaban|xarelto|rivaroxaban|pradaxa|dabigatran|plavix|clopidogrel|brilinta|ticagrelor|aspirin|asa|ecotrin|heparin|lovenox|enoxaparin|effient|prasugrel|savaysa|"
                      r"edoxaban|aggrenox|dipyridamole|cilostazol|pletal|dalteparin|fragmin|fondaparinux|arixtra|tinzaparin|ticlopidine|ticlid|vorapaxar|zontivity|cangrelor|acetylsalicylic(?: acid)?|bayer|bufferin|excedrin|durlaza|yosprala|anacin|alka-?seltzer|blood thinners?|anticoagulants?)\b", re.I)
_IRIS = re.compile(r"\b(?:" + "|".join(drug_labels.FLOPPY_IRIS[0]) + r"|flomax|uroxatral|rapaflo|cardura|hytrin|minipress|jalyn|prostate medicine)\b", re.I)
# as people spell them: a name that is nearly one of these, and no other medicine we know
_NEARLY = {"warfarin": "warfrin warfarn warfren warafin coumadine", "aspirin": "asprin aspirine asprine aspiran", "apixaban": "elequis eloquis eliquist elaquis apixiban", "rivaroxaban": "xeralto xaralto zarelto zarelta", "clopidogrel": "plavics clopidigrel clopidegrel",
           "tamsulosin": "tamsulosine tamsulosan tamsulison tamsolosin tamsulozin flowmax"}
_RIGHT = {w: k for k, v in _NEARLY.items() for w in v.split()}


def _said_right(words: str) -> str:
    return re.sub(r"[a-z]+", lambda m: f"{m[0]} {_RIGHT[m[0].lower()]}" if m[0].lower() in _RIGHT else m[0], words, flags=re.I)


_PREPARES = re.compile(r"clear(?:ance|ed)?\b|pre-? ?op|biometr\w*|a-? ?scan|iol ?-?master|lenstar|iol calc\w*|lens calc\w*|ekg|ecg|h ?(?:&|and|/) ?p\b|blood work|inr\b|topograph\w*|surg\w*|operation", re.I)


def before(s: dict, d: dict) -> list[dict]:
    """What the chart holds about this operation, one line each: {"what", "text", "level": "" | look | stop, "go": lens | None}. Facts with their day, never "ready".
    d: lens {eye: {state, label, aim, why, check}}, facts {eye: [lens_plan.operated]}, allergies, no_allergies, medications, tasks, surgeries, charts, today."""
    out, eye = [], s["eye"]
    line = lambda what, text, level="", go=None: out.append({"what": what, "text": text, "level": level, "go": go})      # noqa: E731
    if s["charts"] != d["charts"]:
        line("This patient", "Two charts were joined or separated after this was planned. The surgeon has to say whose operation it is.", "stop", "mine")
    if has_lens(s):
        for x in d["facts"].get(eye) or []:
            line("This eye", x, "stop")
        p = d["lens"].get(eye) or {"state": "none"}
        if p["state"] == "stands":
            c = p.get("check")
            line("Lens", f"{p['label']}, target {p['aim']}", "", "lens")
            if c:
                line("Lens box", {"same": "compared, the same as the plan", "backup": "compared, this is the BACKUP lens"}.get(c["result"], "compared, NOT this plan") + f" ({day_words(c['on'])}{', ' + c['by'] if c.get('by') else ''})", "" if c["result"] == "same" else "stop", "lens")
        else:
            line("Lens", "no lens planned yet" if p["state"] == "none" else f"the plan from before does not count any more. {p.get('why') or ''}".strip(), "look", "lens")
    there = [x for x in d["surgeries"] if x["surgery_id"] != s["surgery_id"] and x["status"] == "planned" and x["planned_on"] and s["planned_on"] and abs((x["planned_on"] - s["planned_on"]).days) < 7]
    for x in there:
        line("Also planned", f"{called(x)}, {day_words(x['planned_on'])}", "look" if x["eye"] != eye else "")
    for x in d["said_allergies"]:
        line("Allergies", f"{x}: said, and not on the list of the chart yet", "look")
    if d["allergies"]:
        line("Allergies", "; ".join(a["substance"] + (f" ({a['reaction']})" if a.get("reaction") else "") for a in d["allergies"]), "look")
    elif d["no_allergies"] or not d["said_allergies"]:
        line("Allergies", "the patient said that there are none" if d["no_allergies"] else "nobody has asked yet", "" if d["no_allergies"] else "look")
    # what stands on the list, what was said and is not on it yet, and an alpha blocker that was stopped: its effect on the iris stays
    takes = [(f"{m['name']} {m.get('sig') or ''}", m["name"], ", on the medication list") for m in d["medications"]] + [(w, f"\u201c{w}\u201d", f", said on {day_words(on)} and not on the medication list yet") for on, w in d["said_medicines"]]
    for words, name, where in takes:
        if _THINNER.search(_said_right(words)):
            line("Blood thinner", name + where, "look")
    for words, name, where in takes + [(m["name"], m["name"], ", stopped" + (f" on {day_words(m['stopped_on'])}" if m["stopped_on"] else "")) for m in d["stopped"]]:
        if has_lens(s) and _IRIS.search(_said_right(words)):
            line("Floppy iris", f"{name}{where}: {drug_labels.FLOPPY_IRIS[1]}", "look")
    own = {x["task_id"] for x in [s, *d["surgeries"]]}      # the orders that stand here as operations of their own
    for t in d["tasks"]:
        if t["status"] == "open" and t["kind"] in ("order", "referral") and t["task_id"] not in own and _PREPARES.search(t["title"]) and (t.get("eye") or "OU") in (eye, "OU"):
            line("Still open", t["title"], "look")
    return out


# ---------- the operative note ----------

_LENS_POWER = re.compile(r"(?<![\d.])([+-]? ?\d{1,2}(?:\.\d{1,2})?) ?(?:D\b|diopters?\b)", re.I)
_LENS_MODEL = re.compile(r"\b(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z]{2})[A-Z][A-Z0-9]{4,11}\b")
_WENT_WRONG = re.compile(r"ruptur\w*|vitreous loss|vitreous (?:prolapse|presented|came)|anterior vitrectomy|dropped|fell (?:in|on)to|fragments?|zonul\w+ (?:dialysis|loss|dehiscence|weakness)|dialysis|capsul\w* (?:tear|break|rent|defect)|\bPCR\b|\b(?:PC|posterior capsul\w*) (?:tear|rent|hole|open\w*)|\btorn\b|\btore\b|"
                         r"(?:tear|torn|rent|hole|break) (?:in|of|through) the|radializ\w*|converted to|sulcus|suprachoroidal|expulsive|iris prolapse|hyphema|descemet\S* (?:membrane )?(?:detach\w*|tear)|wound (?:burn|leak)|choroidal (?:hemorrhage|effusion)|retained (?:lens|nucle\w*|cort\w*)", re.I)
# "no capsular tear or vitreous loss": only names of such things may stand between the "no" and the words; "was not easy and the capsule ruptured" says that it did
_DENIES = re.compile(r"\b(?:no|without|never(?: any)?|nor|denies|free of|no evidence of|no signs? of)(?: (?:any|evidence|signs?|of|or|and|intraoperative|posterior|anterior|capsul\w*|PC|tears?|rupture|vitreous|loss|prolapse|zonul\w*|dialysis|dehiscence|iris|wound|leak|burn|nucle\w*|lens|retained|dropped|"
                     r"hyphema|hemorrhage|choroidal|suprachoroidal|descemet\S*|membrane|detachment|break|rent|other),?)* $", re.I)
_GAP = re.compile(r"\[[A-Z]{2,}\]")            # what another patient's name or day left behind in "my last text" (surgery_routes.my_text)


def implant_label(x: dict | None) -> str:
    return lens_plan.label(x) if x else "no lens was put in"


def problems(s: dict, c: dict, today: dt.date) -> list[str]:
    """What keeps an operative note from being signed: a box that says nothing."""
    out = []
    if c["day"] > today:
        out.append("The day of the operation is still to come.")
    if m := next((m for m in _GAP.finditer(c["description"])), None):
        out.append(f"In the text stands {m[0]}, where your last text named another patient or a day. Write what is right, or take it out.")
    if has_lens(s) and not c["implant"] and not c["no_implant"]:
        out.append("Say which lens was put in, or that none was.")
    if c["implant"] and c["no_implant"]:
        out.append("The note names a lens and says that none was put in.")
    if c["implant"]:
        x = {"cylinder": None, "axis": None, **c["implant"], "target": 0}
        try:
            x["model"] = c["implant"]["model"] = lens_plan.tidy(x["model"])
            out += lens_plan.problems(x)
        except (ValueError, InvalidOperation) as wrong:
            out.append(str(wrong))
    if c["no_complications"] == bool(c["complications"]):
        out.append("Say that there were no complications, or write down what happened.")
    return out


def look_again(s: dict, c: dict, d: dict, other_days: list[dt.date], today: dt.date, over: list[int] = ()) -> list[str]:
    """What the surgeon reads once more before signing: places where a text from another operation, another eye or another lens gives itself away. None of it is surely a mistake."""
    out, eye, text = [], s["eye"], f"{c['description']}\n{c['complications'] or ''}\n{c['after'] or ''}"
    if [x for x in _named(f"{c['diagnosis']}\n{c['diagnosis_after'] or ''}") if x not in (eye, "OU")]:
        out.append(f"The diagnosis names the {EYES[OTHER[eye]]}. This is the note of the {EYES[eye]}.")
    if [x for x in _named(text) if x not in (eye, "OU")]:
        out.append(f"The text names the {EYES[OTHER[eye]]}. This is the note of the {EYES[eye]}.")
    x, plan = c["implant"], d["lens"].get(eye) or {}
    if x:
        powers = {Decimal(p.replace(" ", "")) for p in _LENS_POWER.findall(c["description"])}
        if wrong := sorted(p for p in powers if p != Decimal(x["power"]) and p != Decimal(x.get("cylinder") or 0)):
            out.append(f"The text says {', '.join(lens_plan.signed(p) for p in wrong)} D, and the lens of this note has {lens_plan.signed(x['power'])} D.")
        if models := sorted({m for m in _LENS_MODEL.findall(c["description"]) if not lens_plan.same_model(m, x["power"], x["model"], x["power"])}):
            out.append(f"The text names {', '.join(models)}, and the lens of this note is {x['model']}.")
        if plan.get("state") in ("stands", "done") and plan.get("label") and (any(Decimal(plan.get(k) or 0) != Decimal(x.get(k) or 0) for k in ("power", "cylinder", "axis")) or not lens_plan.same_model(x["model"], x["power"], plan["model"], plan["power"])):
            out.append(f"Planned was {plan['label']}, and the note says {lens_plan.label(x)}.")
        if (k := plan.get("check")) and plan.get("state") in ("stands", "done") and k["label"] != lens_plan.label({**x, "axis": None}):
            out.append(f"The lens box compared on {day_words(k['on'])} was {k['label']}, and the note says {lens_plan.label(x)}.")
    if c["no_complications"] and (m := next((m for m in _WENT_WRONG.finditer(text) if not _DENIES.search(re.split(r"[.;\n]", text[:m.start()])[-1])), None)):
        out.append(f"The note says \u201cno complications\u201d, and the text speaks of \u201c{m[0]}\u201d.")
    if s["planned_on"] and c["day"] != s["planned_on"]:
        out.append(f"The operation was planned for {day_words(s['planned_on'])}, and the note says {day_words(c['day'])}.")
    elif not s["planned_on"] and (today - c["day"]).days > 30:
        out.append(f"The day of the operation, {day_words(c['day'])}, was {(today - c['day']).days} days ago. Look at the year as well.")
    if over:
        out.append(f"{' and '.join(visit_name(n) for n in over)} after this operation {'is' if len(over) == 1 else 'are'} over already, and no visit here since then is signed: nobody is asked to book {'it' if len(over) == 1 else 'them'}.")
    if c["day"] in other_days:
        out.append(f"There is another operative note of this patient for {day_words(c['day'])}.")
    if has_lens(s) and s["status"] == "planned":
        out += d["facts"].get(eye) or []
    return out


def lines(c: dict) -> list[tuple[str, str]]:
    """A signed note as it is read, printed and found again: (label, words). What nobody wrote is left out."""
    out = [("Operation", f"{c['name']}, {EYES[c['eye']]}"), ("Day", day_words(dt.date.fromisoformat(str(c["day"])))), ("Surgeon", c["surgeon"]), ("Assistant", c.get("assistant")), ("Place", c.get("place")),
           ("Diagnosis before", c["diagnosis"]), ("Diagnosis after", c.get("diagnosis_after") or "the same"), ("Anesthesia", c["anesthesia"]),
           ("Lens", implant_label(c["implant"]) + (f", serial number {c['implant']['serial']}" if c["implant"].get("serial") else "") if c["implant"] else "no lens was put in" if c["no_implant"] else None),
           ("What was done", c["description"]), ("Complications", "none" if c["no_complications"] else c["complications"]), ("Blood loss", c.get("blood_loss")), ("Specimens", c.get("specimens")), ("Plan", c.get("after"))]
    return [(k, str(v)) for k, v in out if v]
