"""The lens a surgeon has chosen for a cataract operation, in one place, and compared with the lens box on the day of surgery (migration 066, routes: lens_plan_routes.py).

It calculates and recommends NOTHING: no lens power, no formula, no "fits". The surgeon types the choice; no number is ever taken out of a note, the surgeon's own signed words about it only stand
beside it. On the day of surgery somebody types what the BOX says before the plan is shown, and the two are compared letter by letter. "Same" means exactly that the typed words are those of the
plan. Everything that is not surely the same is "stop": a needless look at the box costs seconds.

BEFORE REAL USE a cataract surgeon must confirm the whole design and the limits below: they are ours.
"""
import re
import unicodedata
from decimal import Decimal

from . import audit, each_eye, treatments

EYES = {"OD": "right eye", "OS": "left eye"}
OTHER = {"OD": "OS", "OS": "OD"}
USUAL = (Decimal(10), Decimal(30))            # powers outside are read again once
AIM = (Decimal(-3), Decimal("0.5"))           # so are targets outside
APART = Decimal(3)                            # and powers of the two eyes that are further apart

# Words around the model that say nothing the model does not: "AcrySof IQ Toric SN6AT4" is SN6AT4. Never add a word that tells two lenses of one maker apart when the model's letters do not.
_NOISE = re.compile(r"(?<![A-Z0-9.+-])(?:FINEVISION|ASPIRE|ENVY|ACRYSOF(?:IQ)?|IQ|NATURAL|CLAREON|AUTONOME|TECNIS|EYHANCE|SYMFONY|SYNERGY|PURESEE|SIMPLICITY|OPTIBLUE|ENVISTA|PANOPTIX(?: PRO)?|VIVITY|RESTOR|ALCON|ZEISS|CT LUCIA|LUCIA|HOYA|VIVINEX|ISERT|RAYNER|RAYONE|SENSAR|SOFPORT|CRYSTALENS|SULCOFLEX|"
                    r"BAUSCH ?(?:\+|AND)? ?LOMB|B ?\+ ?L|J ?\+ ?J|JOHNSON (?:AND )?JOHNSON|AMO|TORIC(?: II)?|ASPHERIC|AKREOS|ODYSSEY|ULTRASERT|PRELOADED|(?:1|3|ONE|THREE)[ -]PIECE|[13]PC|\d[.,]\d ?MM|(?:PC|AC)?IOL|MODEL|REF|LENS)(?![A-Z0-9])")
# a model without any digit: the letter O for the zeros (ZCBOO, CNAOTO), or one of these
_LETTERS = re.compile(r"[A-Z]{3,4}O(?:O|TO)[A-Z]?|RXLAL|SOFTEC ?(?:HD|HDO|HDY)|E[AEN]|ET[AN]|POD ?FT?(?: ?GF)?|MINI ?WELL")
# a number behind the model that can only be a power: with a decimal point, a sign or the D. "SN60WF 21.5", "MA60MA -2.0 D", "SN6AT4 21.0 SE"
_POWER = re.compile(r"(?:^|[ .]*)(?:(?<![A-Z0-9])|(?=[+-]))((?:[+-] ?)?\d{1,2}[.,]\d{1,2}|\+ ?\d{1,2}|(?<![A-Z0-9])- ?\d{1,2}|\d{1,2}(?= ?D\b)) ?(?:D|DPT|DIOPTERS?)?(?: ?SE)?$")
_CATALOGUE = re.compile(r"\.(\d{3,4})$")       # SN60WF.215

# An operation that puts a lens in or takes one out, by its code or its name. Missing one is the worst mistake here (the old plan would still be "the same"), so names of other operations are known too, and one
# that is in neither list makes the plan doubtful.
_CODES = each_eye.SURGERIES | {"66825", "66840", "66850", "66852", "66920", "66930", "66940", "66985", "66986"}
_SURGERY = re.compile(r"cataract|\bcat\.? ?(?:sx|surg\w*|ext\w*)|phaco|\b(?:ecce|icce|ceiol|ce|rle|clear lens|flacs|femto(?!-?lasik)\w*(?! ?lasik)|pciol|aciol|iols?|lensectomy)\b|capsulotomy|(?:intraocular |artificial |crystalline )?lens (?:implant\w*|exchange|extraction|removal|insertion|placement|surgery|operation)|"
                      r"(?:implant\w*|exchange|extraction|removal|insertion|placement) (?:of )?(?:an? |the )?(?:intraocular |artificial |crystalline )?lens|intraocular lens|lens replacement|pseudophak", re.I)
_PHAKIC = re.compile(r"(?<!pseudo)(?<!a)\bphakic(?: (?:intraocular lens|iols?|lens))?(?: implant\w*)?|\b(?:evo )?icl\b|(?:implantable )?collamer lens|contact lens\w*|cataract (?:eval\w*|consult\w*|screening)", re.I)
# Other treatments. They leave the plan alone only if EVERY word of the name is known: "DMEK triple", "Vitrectomy with secondary lens" and "Cat/iStent" put a lens in, too.
_OTHER = re.compile(r"\b(?:inject\w*|intravitreal|subtenon\w*|avastin|bevacizumab\w*|eylea|aflibercept\w*|pavblu|vabysmo|faricimab\w*|lucentis|ranibizumab\w*|cimerli|byooviz|susvimo|beovu|brolucizumab\w*|syfovre|pegcetacoplan|izervay|avacincaptad|"
                    r"(?:ozurdex|iluvien|yutiq|dexamethasone|durysta|bimatoprost|idose|travoprost|fluocinolone)(?: (?:intravitreal )?implant)?|triesence|triamcinolone|kenalog|xipere|dextenza|dexycu|botox|botulinum|steroids?|lasers?|yag|argon|diode|slt|alt|lpi|prp|iridotom\w*|iridoplasty|"
                    r"trabeculoplasty|photocoag\w*|pdt|photodynamic|cryo\w*|retinopexy|pneumatic|vitrectom\w*|ppv|erm|ilm|membrane|rd|retinal|scleral|buckl\w*|trabeculectom\w*|trab|tube|shunt|ahmed|baerveldt|valve|i-?stent|hydrus|xen|goniotom\w*|gatt|canaloplasty|bleb|plugs?|epilation|"
                    r"chalazi\w*|stye|lids?|eyelids?|bleph\w*|ptosis|entropion|ectropion|biops\w*|pterygi\w*|corneal?|foreign|debridement|cross-?link\w*|cxl|grafts?|amniotic|keratoplast\w*|pkp?|dmek|dsaek|strabismus|muscle|(?:femto-? ?)?lasik|prk|ptk|dcr|lacrimal|punct\w*|enucleation|"
                    r"evisceration|sutures?|bandage|drainage)\b", re.I)
_SMALL = re.compile(r"\b(?:hd|pegol|toxin|pi|peripheral|selective|focal|grid|panretinal|therapy|pars|plana|peel\w*|detachment|tear|oil|mmc|mitomycin|gel|needling|revision|upper|lower|body|transplant\w*|surger\w*|probing|irrigation|contact|incision|repair|removal|removed|excision|operation|procedure|"
                    r"treatment|done|of|for|the|to|and|with|without|in|at|by|dr|right|left|both|eyes?|od|os|ou|re|le|no|number|first|second|third|dose|sample|mg|ml|mcg|units?|cc|\d+(?:mg|ml|mcg)?)\b|[\W_]+", re.I)
# a signed note that may speak of the chosen lens
SPEAKS = re.compile(r"\b(?:iols?|intraocular lens\w*|lens implant\w*|toric|multifocal|trifocal|monofocal|edof|monovision|phaco\w*|cataract (?:surgery|extraction|removal|operation)|emmetropia)\b", re.I)


def every(conn, pid) -> list[dict]:
    """Every row of both eyes, newest first."""
    return audit.read(conn, "lens_plans", conn.execute("SELECT p.*, u.full_name AS by FROM lens_plans p JOIN users u ON u.user_id = p.set_by WHERE p.patient_id = %s ORDER BY p.set_at DESC", (pid,)).fetchall(), "plan_id")


def current(conn, pid) -> dict:
    """{eye: the newest row}, also one that takes the plan away."""
    return {p["eye"]: p for p in reversed(every(conn, pid))}


def live(conn, pid) -> dict:
    """{eye: its plan}, only those somebody still counts on."""
    now = current(conn, pid)
    given, mark = (treatments.history(conn, pid), charts(conn, pid)) if now else ([], "")
    return {eye: p for eye, p in now.items() if standing(p, given, mark)["state"] in ("stands", "doubt")}


def charts(conn, pid) -> str:
    """A mark of every time this chart was joined with another one or separated. A plan keeps the mark of its moment; a different one today means that it may be another patient's. No clock: a plan saved while somebody separates the charts is caught too."""
    return conn.execute("SELECT coalesce(md5(string_agg(join_id::text || (undone_at IS NOT NULL)::text, ',' ORDER BY join_id)), '') AS mark FROM chart_joins WHERE %s IN (kept, other)", (pid,)).fetchone()["mark"]


def told(conn, pid) -> list[dict]:
    """Every row as it is told outside of its own page (look_up.py, since.py, record_copy.py): {"eye", "set_at", "by", "newest", "words"}, newest first. A plan that does not count any more says why."""
    rows, out = every(conn, pid), []
    if not rows:
        return []
    given, joined = treatments.history(conn, pid), charts(conn, pid)
    for p in rows:
        newest = not any(x["eye"] == p["eye"] for x in out)
        words = "taken away" if p["model"] is None else f"{label(p)}, target {signed(p['target'])}" + (f", backup lens {label(backup(p))}" if p["backup_model"] else "")
        out.append({"eye": p["eye"], "set_at": p["set_at"], "by": p["by"], "newest": newest, "words": words + (f". {why}" if newest and (why := standing(p, given, joined)["why"]) else "")})
    return out


def signed(n) -> str:
    """A number with its sign, as every lens power and target is written here: +21.5, -2.0, 0."""
    n = Decimal(n).normalize()
    return "0" if n == 0 else f"{n:+f}" if n.as_tuple().exponent < 0 else f"{n:+f}.0"


def tidy(model: str) -> str:
    """The model as it is kept: capitals, single spaces. ValueError says what is wrong with it."""
    m = re.sub(r"[\u2122\u00ae\u00a9]|\((?:TM|R)\)", " ", model, flags=re.I)
    m = re.sub(r"\s+", " ", re.sub(r"[:()/]", " ", unicodedata.normalize("NFKC", m).replace("\u2013", "-").replace("\u2212", "-"))).strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9 .,+-]{0,38}[A-Z0-9]", m):
        raise ValueError("Write the model as it is printed on the box, for example SN60WF: letters and digits only.")
    bare = re.sub(r"[ .,+-]", "", core := _POWER.sub("", _core(m)))
    if not (re.search(r"[A-Z]\w*\d|\d{3}|\d[A-Z]{2}", bare) or _LETTERS.fullmatch(core) or _LETTERS.fullmatch(m)):
        raise ValueError(f"{m} is a brand name, and a brand has several lenses. Write the model as it is printed on the box, for example SN60WF.")
    return m


def _core(m: str) -> str:
    return re.sub(r"\s+", " ", _NOISE.sub(" ", m)).strip(" .,-")


def power_in(m: str, power) -> str | None:
    """The power somebody typed behind the model ("SN60WF 21.5", "SN60WF.215"), if it is NOT the power typed beside it: then nobody knows which one is meant."""
    core = _core(m)
    if at := _POWER.search(core):
        return at[1] if Decimal(at[1].replace(",", ".").replace(" ", "")) != Decimal(power) else None
    if at := _CATALOGUE.search(core):
        return at[1] if at[1] not in _written(power) else None
    return None


def _written(power) -> set[str]:
    """A power as catalogue numbers write it: +21.5 is 215, 0215 or 2150. Nothing for a minus power: they have no sign there."""
    n = Decimal(power) * 100
    return {f"{int(n):04d}"} | ({f"{int(n / 10):03d}", f"{int(n / 10):04d}"} if n % 10 == 0 else set()) if n > 0 else set()


def same_model(a: str, a_power, b: str, b_power) -> bool:
    """One model, however it is spaced, with the letter O for a zero, with brand names around it, or with the same power behind it as on the box or in a catalogue number."""
    def keys(m, power):
        bare = lambda s: re.sub(r"[ .,+-]", "", s).replace("O", "0")      # noqa: E731
        core = _core(m)
        out = {bare(core)}
        if (at := _POWER.search(core)) and power_in(m, power) is None:
            out = {bare(core[:at.start()])}
        elif power > 0 and (at := re.search(r"[ .]+(\d{2,4})$", core)) and at[1] in _written(power) | {f"{power.normalize():f}"}:
            out.add(bare(core[:at.start()]))
        elif power >= 5:
            # without anything between them: DCB00V0215. What is left has to hold a digit of its own, or ZCT150 would be a ZCT of 15 D
            out |= {bare(x[1]) for n in (3, 4) if (x := re.fullmatch(rf"(.*\d.*)(\d{{{n}}})", core)) and x[2] in _written(power)}
        return out
    return bool(keys(a, Decimal(a_power)) & keys(b, Decimal(b_power)))


def label(p: dict) -> str:
    """"SN60WF +21.5 D, cylinder 1.5 at 90°"."""
    toric = f", cylinder {Decimal(p['cylinder']).normalize():f}" + (f" at {p['axis']}°" if p.get("axis") else "") if p.get("cylinder") else ""
    return f"{p['model']} {signed(p['power'])} D{toric}"


def backup(p: dict) -> dict | None:
    return {"model": p["backup_model"], "power": p["backup_power"]} if p and p.get("backup_model") else None


def problems(x: dict) -> list[str]:
    """What keeps a plan from being stored, in words. `x` has a tidy model. The database refuses the same."""
    out, step = [], lambda n: Decimal(n) % Decimal("0.25") == 0      # noqa: E731
    for p, name in ((x["power"], "power"), (x.get("backup_power"), "power of the backup lens")):
        if p is not None and not (-20 <= p <= 60 and step(p)):
            out.append(f"The {name}, {signed(p)} D, is no lens power: they go from -20 to +60 in steps of 0.25 or more.")
        if p is not None and (m := x.get("model" if name == "power" else "backup_model")) and (said := power_in(m, p)):
            out.append(f"Behind the model stands {said}, and the {name} typed is {signed(p)} D. Write only the model there, and the power in its own box.")
    if (x.get("cylinder") is None) != (x.get("axis") is None):
        out.append("A toric lens needs both: its cylinder and the axis.")
    if x.get("cylinder") is not None and not (Decimal("0.25") <= x["cylinder"] <= 15 and step(x["cylinder"])):
        out.append("The cylinder is the number on the lens box, from 0.25 to 15, without a sign.")
    if x.get("axis") is not None and not 1 <= x["axis"] <= 180:
        out.append("The axis is a whole number from 1 to 180.")
    if not -10 <= x["target"] <= 5:
        out.append(f"The target {signed(x['target'])} is outside of what we know: from -10 to +5.")
    if (x.get("backup_model") is None) != (x.get("backup_power") is None):
        out.append("The backup lens needs its model and its power.")
    return out


def look_again(eye: str, x: dict, other: dict | None, used: list[str], facts: list[str]) -> list[str]:
    """What the surgeon reads once more before this is stored. None of it is a mistake, each is where mix-ups happen. `used` = the models planned in this clinic before, `facts` = operated()."""
    out = list(facts)
    for p, name in ((x["power"], "The power"), (x.get("backup_power"), "The power of the backup lens")):
        if p is not None and not USUAL[0] <= p <= USUAL[1]:
            out.append(f"{name} is {'a minus power, ' if p < 0 else ''}{signed(p)} D: outside of the usual +10 to +30.")
    if not AIM[0] <= x["target"] <= AIM[1]:
        out.append(f"The target is {signed(x['target'])}: {'plus is farsighted' if x['target'] > 0 else 'strongly nearsighted'}.")
    if other and other.get("model") and abs(Decimal(other["power"]) - x["power"]) > APART:
        out.append(f"The {EYES[OTHER[eye]]} has {label(other)}: the two eyes are {abs(Decimal(other['power']) - x['power']).normalize():f} D apart.")
    if x.get("cylinder") is None and re.search(r"TORIC|ZC[TU]\d|DIU\d|SN6AT\d|CN[AW][A-Z0]*T[2-9]|MX60E?T|TFNT[2-9]|ZXT\d|DFW\d|^ETN?A?$", x["model"].replace("O", "0").replace("T0RIC", "TORIC")):
        out.append(f"{x['model']} looks like a toric lens, and no cylinder and axis were typed.")
    for m in filter(None, (x["model"], x.get("backup_model"))):
        if used and not any(same_model(m, 0, u, 0) for u in used):
            out.append(f"{m} was never planned in this clinic before: compare its letters with the box or the catalogue.")
    return out


def operated(eye: str, rows: dict) -> list[str]:
    """What the chart holds against an operation with a new lens in this eye. rows: treatments (HISTORY), lens (what the newest signed exam says of the lens: words, day)."""
    side, on = EYES[eye], lambda d: f"{d:%b} {d.day}, {d.year}"      # noqa: E731
    done = [t for t in rows["treatments"] if surgery(t) and t["eye"] in (eye, "OU")]
    if done:
        return [f"{done[0]['name']} is on file already for the {side}, {on(done[0]['done_on'])}."]
    if (words := (rows["lens"].get(eye) or {}).get("words")) and each_eye.lens(words) == "implant":
        return [f"The {side} has an artificial lens already: \u201c{words}\u201d, exam of {on(rows['lens'][eye]['on'])}."]
    return []


def remarks(eye: str, rows: dict) -> list[str]:
    """What is only said, because it does not speak surely of this eye: an operation with a lens whose eye nobody wrote down (as a stop it would hold up the second eye for good), and an open order that names only the other eye."""
    orders, lost = rows["orders"], next((t for t in rows["treatments"] if surgery(t) and t["eye"] in ("NA", None)), None)
    out = [f"{lost['name']} is on file already for an eye nobody wrote down, {lost['done_on']:%b} {lost['done_on'].day}, {lost['done_on'].year}."] if lost else []
    wanted = {e for o in orders if o["eye"] in ("OD", "OS", "OU") for e in (EYES if o["eye"] == "OU" else (o["eye"],))}
    return out + ([f"The open order is for the other eye: \u201c{next(o for o in orders if o['eye'] == OTHER[eye])['title']}\u201d."] if wanted and eye not in wanted else [])


def surgery(t: dict) -> bool:
    """A treatment row that put a lens in or took one out, or that is only done behind an artificial one (YAG capsulotomy)."""
    return t.get("code") in _CODES or bool(_SURGERY.search(_PHAKIC.sub(" ", t["name"] or "")))


def _another(name: str) -> bool:
    """Surely some other treatment: it is named, and no word of it is unknown. "Surgery, right eye" names none."""
    name, said = _PHAKIC.subn(" ", name)
    return bool(said or _OTHER.search(name)) and not _SMALL.sub("", _OTHER.sub(" ", name))


def standing(plan: dict | None, treatments: list[dict], charts: str) -> dict:
    """Does this plan still count? {"state": none | stands | done | doubt, "why"}. `plan` = the newest row of the eye, `charts` = charts()."""
    if not plan or plan["model"] is None:
        return {"state": "none", "why": None}
    since = [t for t in treatments if t["eye"] in (plan["eye"], "OU", "NA", None) and t["recorded_at"] > plan["set_at"]]
    told = lambda t: f"\u201c{t['name']}\u201d of {t['done_on']:%b} {t['done_on'].day}, {t['done_on'].year} was written down after this plan was made"      # noqa: E731
    for t in since:
        if surgery(t) and t["eye"] in (plan["eye"], "OU"):
            return {"state": "done", "why": told(t) + "."}
    if plan["charts"] != charts:
        return {"state": "doubt", "why": "Two charts were joined or separated after this plan was made, so it may be another patient's. The surgeon has to make it again."}
    for t in since:
        if surgery(t):
            return {"state": "doubt", "why": told(t) + ", without its eye. The surgeon has to make the plan again if it still counts."}
        if not t.get("code") and not _another(t["name"] or ""):
            return {"state": "doubt", "why": told(t) + ", and its name does not say whether a lens was put in. The surgeon has to make the plan again if it still counts."}
    return {"state": "stands", "why": None}


def _fields(box: dict, p: dict) -> list[str]:
    """What is not the same, one line each."""
    out = []
    if not same_model(box["model"], box["power"], p["model"], p["power"]):
        out.append(f"Model: the box says {box['model']}, the plan says {p['model']}.")
    elif "TORIC" in box["model"] and box.get("cylinder") is None and p.get("cylinder") is None:
        out.append("The box says TORIC, the plan has no cylinder.")      # "toric" is no part of the model's letters, so it would be lost
    if Decimal(box["power"]) != Decimal(p["power"]):
        out.append(f"Power: the box says {signed(box['power'])} D, the plan says {signed(p['power'])} D.")
    a, b = box.get("cylinder"), p.get("cylinder")
    if (a is None) != (b is None) or a is not None and Decimal(a) != Decimal(b):
        say = lambda n: "no cylinder" if n is None else f"cylinder {Decimal(n).normalize():f}"      # noqa: E731
        out.append(f"Cylinder: {say(a)} was typed from the box, the plan has {say(b)}.")
    return out


def compare(eye: str, box: dict, plans: dict, states: dict, against: list[str] = (), notes: list[str] = ()) -> tuple[str, list[str]]:
    """(same | backup | stop, the lines for the screen). plans / states: {eye: the newest plan / standing()}. Only a plan that stands can be "same", and only if the chart holds nothing `against` an
    operation on this eye (operated()). `notes` (remarks()) are said, and do not change the answer: an order is often closed before the day."""
    p, side, far = plans.get(eye), EYES[eye], EYES[OTHER[eye]]
    o, theirs, over = plans.get(OTHER[eye]), "", states[OTHER[eye]]["state"] == "done"
    if states[OTHER[eye]]["state"] != "none":
        kind = "lens" if not _fields(box, o) else "backup lens" if backup(o) and not _fields(box, backup(o)) else ""
        theirs = kind and f"This {'was' if over else 'is'} the {kind} planned for the {far.upper()}{', which was operated on since' if over else ''}."
    if states[eye]["state"] == "none":
        return "stop", [*filter(None, [theirs]), f"No lens is planned for the {side}.", *against, *notes]
    wrong = _fields(box, p)
    spare = bool(wrong and backup(p) and not _fields(box, backup(p)))
    if states[eye]["state"] != "stands" or against:
        over = states[eye]["state"] == "done"      # said once
        return "stop", [*filter(None, [states[eye]["why"], theirs if wrong else ""]), *([] if over else against), *(["This is the BACKUP lens of that plan."] if spare else wrong), *notes]
    if not wrong:
        # nothing typed here can show a wrong eye then, so the screen must not look as if it did
        return "same", [*([f"The same lens is planned for the {far} too: this cannot tell the two eyes apart."] if theirs and not over else []), *notes]
    if spare:
        return "backup", [*filter(None, [theirs]), f"This is the BACKUP lens for the {side}. The first choice is {label(p)}.", *notes]
    return "stop", [*filter(None, [theirs]), *wrong, *notes]
