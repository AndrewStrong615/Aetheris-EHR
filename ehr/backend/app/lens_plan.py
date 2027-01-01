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

# a maker's or brand name in front of the model says nothing that the model does not: "AcrySof IQ SN60WF" is SN60WF
_BRAND = re.compile(r"^(?:(?:ACRYSOF|IQ|CLAREON|TECNIS|EYHANCE|ENVISTA|ALCON|ZEISS|HOYA|RAYNER|RAYONE|SENSAR|MODEL|IOL)[ .:-]+)+")
_SURGERY = re.compile(r"\b(?:cataract (?:surgery|extraction|removal|operation)|phaco\w*|(?:lens|iol) (?:implant\w*|exchange)|intraocular lens|iols?)\b", re.I)
_NOT_THE_LENS = re.compile(r"capsulotomy|phakic", re.I)
# a signed note that may speak of the chosen lens
SPEAKS = re.compile(r"\b(?:iols?|intraocular lens\w*|lens implant\w*|toric|multifocal|trifocal|monofocal|edof|monovision|phaco\w*|cataract (?:surgery|extraction|removal|operation)|emmetropia)\b", re.I)


def every(conn, pid) -> list[dict]:
    """Every row of both eyes, newest first."""
    return audit.read(conn, "lens_plans", conn.execute("SELECT p.*, u.full_name AS by FROM lens_plans p JOIN users u ON u.user_id = p.set_by WHERE p.patient_id = %s ORDER BY p.set_at DESC", (pid,)).fetchall(), "plan_id")


def current(conn, pid) -> dict:
    """{eye: the newest row}, also one that takes the plan away."""
    return {p["eye"]: p for p in reversed(every(conn, pid))}


def joins(conn, pid) -> list[dict]:
    return conn.execute("SELECT joined_at, undone_at FROM chart_joins WHERE %s IN (kept, other)", (pid,)).fetchall()


def told(conn, pid) -> list[dict]:
    """Every row as it is told outside of its own page (look_up.py, since.py, record_copy.py): {"eye", "set_at", "by", "newest", "words"}, newest first. A plan that does not count any more says why."""
    rows, out = every(conn, pid), []
    if not rows:
        return []
    given, joined = treatments.history(conn, pid), joins(conn, pid)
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
    m = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", model).replace("\u2013", "-").replace("\u2212", "-")).strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9 ./+-]{1,38}[A-Z0-9]", m):
        raise ValueError("Write the model as it is printed on the box, for example SN60WF: letters and digits only.")
    if not re.search(r"\d", m):
        raise ValueError(f"{m} is a brand name, and a brand has several lenses. Write the model as it is printed on the box, for example SN60WF.")
    return m


def same_model(a: str, a_power, b: str, b_power) -> bool:
    """One model, however it is spaced, with the letter O for a zero, with the brand in front, or with the power behind it as in a catalogue number (SN60WF.215)."""
    def keys(m, power):
        bare = lambda s: re.sub(r"[ ./+-]", "", s).replace("O", "0")      # noqa: E731
        m, out = _BRAND.sub("", m), set()
        out.add(bare(m))
        code = f"{abs(int(Decimal(power) * 10)):03d}"                    # the power as catalogue numbers write it: 21.5 is 215
        cut = re.fullmatch(rf"(.*\d.*?)[ .+-]+(?:0?{code}|{abs(Decimal(power)):.1f})", m)
        return out | ({bare(cut[1])} if cut else set())
    return bool(keys(a, a_power) & keys(b, b_power))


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
    for m in filter(None, (x["model"], x.get("backup_model"))):
        if used and not any(same_model(m, 0, u, 0) for u in used):
            out.append(f"{m} was never planned in this clinic before: compare its letters with the box or the catalogue.")
    return out


def operated(eye: str, rows: dict) -> list[str]:
    """What the chart holds against an operation with a new lens in this eye. rows: treatments (HISTORY), lens (what the newest signed exam says of the lens: words, day), orders (open ones with their eye)."""
    side, out, on = EYES[eye], [], lambda d: f"{d:%b} {d.day}, {d.year}"      # noqa: E731
    done = [t for t in rows["treatments"] if surgery(t) and t["eye"] in (eye, "OU", None)]
    if done:
        out.append(f"{done[0]['name']} is on file already for {'the ' + side if done[0]['eye'] else 'an eye nobody wrote down'}, {on(done[0]['done_on'])}.")
    elif (words := (rows["lens"].get(eye) or {}).get("words")) and each_eye.lens(words) == "implant":
        out.append(f"The {side} has an artificial lens already: \u201c{words}\u201d, exam of {on(rows['lens'][eye]['on'])}.")
    wanted = {e for o in rows["orders"] if o["eye"] in ("OD", "OS", "OU") for e in (EYES if o["eye"] == "OU" else (o["eye"],))}
    if wanted and eye not in wanted:
        out.append(f"The open order is for the other eye: \u201c{next(o for o in rows['orders'] if o['eye'] == OTHER[eye])['title']}\u201d.")
    return out


def surgery(t: dict) -> bool:
    """A treatment row that put a lens in."""
    return bool(_SURGERY.search(t["name"] or "") and not _NOT_THE_LENS.search(t["name"]))


def standing(plan: dict | None, treatments: list[dict], joins: list[dict]) -> dict:
    """Does this plan still count? {"state": none | stands | done | doubt, "why"}. `plan` = the newest row of the eye."""
    if not plan or plan["model"] is None:
        return {"state": "none", "why": None}
    if any(t > plan["set_at"] for j in joins for t in (j["joined_at"], j["undone_at"]) if t):
        return {"state": "doubt", "why": "Two charts were joined or separated after this plan was made, so it may be another patient's. The surgeon has to make it again."}
    for t in treatments:
        if surgery(t) and t["eye"] in (plan["eye"], "OU", None) and t["recorded_at"] > plan["set_at"]:
            return {"state": "done", "why": f"{t['name']} of {t['done_on']:%b} {t['done_on'].day}, {t['done_on'].year} was written down after this plan was made."}
    return {"state": "stands", "why": None}


def _fields(box: dict, p: dict) -> list[str]:
    """What is not the same, one line each."""
    out = []
    if not same_model(box["model"], box["power"], p["model"], p["power"]):
        out.append(f"Model: the box says {box['model']}, the plan says {p['model']}.")
    if Decimal(box["power"]) != Decimal(p["power"]):
        out.append(f"Power: the box says {signed(box['power'])} D, the plan says {signed(p['power'])} D.")
    a, b = box.get("cylinder"), p.get("cylinder")
    if (a is None) != (b is None) or a is not None and Decimal(a) != Decimal(b):
        say = lambda n: "no cylinder" if n is None else f"cylinder {Decimal(n).normalize():f}"      # noqa: E731
        out.append(f"Cylinder: {say(a)} was typed from the box, the plan has {say(b)}.")
    return out


def compare(eye: str, box: dict, plans: dict, states: dict) -> tuple[str, list[str]]:
    """(same | backup | stop, the lines for the screen). plans / states: {eye: the newest plan / standing()}. Only a plan that stands can be "same"."""
    p, side = plans.get(eye), EYES[eye]
    # whose lens it is instead: said whenever it is the other eye's and not this one's
    o, theirs = plans.get(OTHER[eye]), []
    if states[OTHER[eye]]["state"] != "none":
        if not _fields(box, o):
            theirs = [f"This is the lens planned for the {EYES[OTHER[eye]].upper()}."]
        elif backup(o) and not _fields(box, backup(o)):
            theirs = [f"This is the backup lens planned for the {EYES[OTHER[eye]].upper()}."]
    if states[eye]["state"] == "none":
        return "stop", [*theirs, f"No lens is planned for the {side}."]
    wrong = _fields(box, p)
    if states[eye]["state"] != "stands":
        return "stop", [states[eye]["why"], *(theirs if wrong else []), *wrong]
    if not wrong:
        # nothing typed here can show a wrong eye then, so the screen must not look as if it did
        return "same", [f"The same lens is planned for the {EYES[OTHER[eye]]}: this cannot tell the two eyes apart."] if theirs else []
    if backup(p) and not _fields(box, backup(p)):
        return "backup", [f"This is the BACKUP lens for the {side}. The first choice is {label(p)}."]
    return "stop", [*theirs, *wrong]
