"""The clinic's own glasses shop, the rules (migration 085; routes in glasses_shop_routes.py): a signed glasses prescription becomes an order, the order is followed until the pick-up.

THE FAULT THAT HARMS IS A WRONG LENS IN FRONT OF AN EYE. So the numbers are never typed here: they are copied from the signed prescription, and only from one that prints (glasses.standing).
When the lenses come, what the lensmeter reads is compared with the order, and the two lenses with each other. And a prescription that the doctor corrects, withdraws or doubts while the
glasses are made stops them: `changed` says so until somebody has decided. Nothing here is sent anywhere.

The tolerances are those of ANSI Z80.1 as we understand them, the other limits are ours: an optician must confirm both before real use.
"""
import datetime as dt
import math
import re

from . import glasses, refraction
from .stock import day
from .refraction import Lens

USES = {"distance": "distance", "reading": "reading only", "bifocal": "bifocal", "progressive": "progressive"}
EXTRAS = ("anti-reflective", "light-adaptive", "tinted", "polarized")
TOUGH = ("polycarbonate", "trivex")          # hard to break: for children, and for somebody who sees with one eye
EYES = {"od": "right", "os": "left"}
NEXT = {"lab": ("later", "came", "again", "cancelled"), "came": ("told", "picked", "again", "cancelled"), "told": ("told", "picked", "again", "cancelled"), "picked": ("again", "returned"), "cancelled": ()}      # what may follow; 'kept', 'back' and 'price' have rules of their own
LEADS = {"lab": "lab", "came": "came", "again": "lab", "told": "told", "picked": "picked", "cancelled": "cancelled", "returned": "cancelled"}


def lens(e: dict) -> Lens:
    """The stored numbers of one eye."""
    return Lens(0.0, balance=True) if e.get("balance") else Lens(float(e["sph"]), float(e.get("cyl") or 0), e.get("axis"), e.get("add"), tuple((float(a), b) for a, b in e.get("prism") or []))


def made(e: dict, use: str) -> Lens:
    """What the lens itself is to hold: reading glasses have the add in them, distance glasses go without it."""
    x = lens(e)
    if x.balance:
        return x
    return Lens(x.sphere + (x.add or 0 if use == "reading" else 0), x.cyl, x.axis, x.add if use in ("bifocal", "progressive") else None, x.prism)


def impossible(od: dict, os: dict, use: str) -> str | None:
    a, b = lens(od), lens(os)
    if a.balance and b.balance:
        return "the prescription holds no power for either eye"
    if use != "distance":
        without = [EYES[k] for k, x in (("od", a), ("os", b)) if not x.balance and not x.add]
        if without:
            return f"the prescription has no add for the {' and the '.join(without)} eye: {USES[use]} glasses cannot be made from it. Ask the physician"
    return None


def look_again(od: dict, os: dict, body, age: int | None, frame_left: int | None, others: list[int]) -> list[str]:
    """What is unusual about an order: read once more, never refused."""
    out, a, b = [], lens(od), lens(os)
    if others:
        out.append(f"Order {' and '.join(str(n) for n in others)} of this patient is still open. This would be another pair.")
    if body.material not in TOUGH:
        if age is not None and age < 18:
            out.append(f"The patient is {age}. Children usually get polycarbonate or Trivex, which are hard to break.")
        if a.balance or b.balance:
            out.append("One eye has a balance lens, so the patient sees with the other one alone. Polycarbonate or Trivex protects it.")
    if abs(body.pd_od - body.pd_os) > 3:
        out.append(f"The two sides of the pupil distance differ by {abs(body.pd_od - body.pd_os):g} mm. Measure again.")
    if age is not None and age >= 16 and not 54 <= body.pd_od + body.pd_os <= 74:
        out.append(f"A pupil distance of {body.pd_od + body.pd_os:g} mm is unusual for an adult.")
    if body.height_od and abs(body.height_od - body.height_os) > 3:
        out.append(f"The two heights differ by {abs(body.height_od - body.height_os):g} mm. Measure again.")
    if not (a.balance or b.balance) and body.use != "distance" and a.add != b.add:
        out.append(f"The adds differ: right {a.add:+.2f}, left {b.add:+.2f}.")
    if frame_left is not None and frame_left < 1:
        out.append("The list says that none of this frame is left.")
    if body.note and (glasses.POWERS.search(body.note) or re.search(r"(?i)\b(?:add|axis|sphere|cylinder|prism|sph|cyl|o[ds])\b", body.note)):
        out.append("The note to the lab speaks of lens numbers. The lab may follow it instead of the prescription.")
    return out


# ---------------------------------------------------------------- the lensmeter

_N = r"([+-]?\d{1,2}(?:\.\d{1,2})?|[+-]?\.\d{1,2})"
_READ = re.compile(rf"^(?:{_N}|(?:pl|plano))(?: ?(?:sph|sphere|ds))?(?: {_N} ?x ?(\d{{1,3}}))?(?: add {_N})?(?: (?:prism )?(\d{{1,2}}(?:\.\d{{1,2}})?) ?(bi|bo|bu|bd)(?: (\d{{1,2}}(?:\.\d{{1,2}})?) ?(bi|bo|bu|bd))?)?$")
# how opticians and printouts write the same thing
_FORMS = [(re.compile(a), b) for a, b in ((r"[,/|]", " "), (r"\b(?:axis|ax)\b\.?|[@*]|(?<![a-z])a(?![a-z])", " x "), (r"base (in|out|up|down)\b", lambda m: "b" + m[1][0]), (r"(?<![a-z])(?:sphere|sph|cylinder|cyl|s|c)(?![a-z]):?(?= ?[+-]?[\d.])", " "), (r"(?<=\d) ?d(?:pt|s|sph)?(?![a-z])", " "),
                                          (r"(\.\d\d)0(?!\d)", r"\1"), (r"(?<=[\da-z])(?=[+-])", " "), (r"(?<=\d) ?x ?", " x "))]
HOW = "type it like -2.25 -0.50 x 90 add +2.00"


def reading(typed: str) -> Lens:
    """What the lensmeter says about one lens. Its steps are finer than a prescription's (0.01 to 0.12), so this is not refraction.parse. ValueError says what is wrong."""
    t = typed.lower().translate({0x2212: "-", 0x2013: "-", 0xD7: "x", 0xB0: " "})
    for old, new in _FORMS:
        t = old.sub(new, t)
    t = " ".join(t.split()).rstrip(" .;")
    t = re.sub(r"([+-]) (?=[\d.])", r"\1", t)
    t = re.sub(rf"^({_N[1:-1]}|pl|plano) ([+-][\d.]+) (\d{{1,3}})(?= |$)", r"\1 \2 x \3", t)
    t = re.sub(r"^(\S+) [+-]?0?\.?0+(?: x ?\d{1,3})?(?= |$)", r"\1", t)          # printouts name what is not there: cylinder 0.00, add 0.00
    t = re.sub(r" add [+-]?0?\.?0+(?= |$)", "", t)
    m = _READ.match(t)
    if not m:
        raise ValueError(HOW)
    sph, cyl, axis, add, p1, b1, p2, b2 = m.groups()
    if any(v and v[0] not in "+-" and float(v) for v in (sph, cyl)):
        raise ValueError("say plus or minus before the power, like -2.25")
    x = Lens(float(sph or 0), float(cyl or 0), int(axis) if axis and float(cyl) else None, float(add) if add else None, tuple((float(p), b.upper()) for p, b in ((p1, b1), (p2, b2)) if p and float(p)))
    if abs(x.sphere) > 30 or abs(x.cyl) > 10 or x.axis is not None and not 0 <= x.axis <= 180 or x.add is not None and not 0 < x.add <= 6:
        raise ValueError("these numbers are not possible: " + HOW)
    return x


def _way(x: Lens, minus: bool) -> tuple[float, float, int | None]:
    """The same lens with its cylinder written as minus, or as plus."""
    return (x.sphere, x.cyl, x.axis) if not x.cyl or (x.cyl < 0) == minus else (x.sphere + x.cyl, -x.cyl, ((x.axis or 0) + 89) % 180 + 1)


def off(want: Lens, got: Lens, progressive: bool = False) -> list[str]:
    """In which of its numbers the lens is further from the order than ANSI Z80.1 allows. [] = it fits."""
    say, close = [], 1e-6
    minus = want.cyl <= 0
    (ws, wc, wa), (gs, gc, ga) = _way(want, minus), _way(got, minus)
    strong, here = max(((ws, gs), (ws + wc, gs + gc)), key=lambda x: abs(x[0]))        # the stronger of its two meridians counts
    edge, least = (8.0, 0.16) if progressive else (6.5, 0.13)
    if abs(here - strong) > (least if abs(strong) <= edge else abs(strong) * 0.02) + close:
        say.append("power")
    most = ((0.16 if abs(wc) <= 2 else 0.18 if abs(wc) <= 3.5 else abs(wc) * 0.05) if progressive else 0.13 if abs(wc) <= 2 else 0.15 if abs(wc) <= 4.5 else abs(wc) * 0.04)
    if abs(gc - wc) > most + close:
        say.append("cylinder")
    if wc and gc:
        d = abs(ga - wa) % 180
        if min(d, 180 - d) > (14 if abs(wc) <= 0.25 else 7 if abs(wc) <= 0.5 else 5 if abs(wc) <= 0.75 else 3 if abs(wc) <= 1.5 else 2):
            say.append("axis")
    if abs((got.add or 0) - (want.add or 0)) > (0.12 if (want.add or 0) <= 4 else 0.18) + close:
        say.append("add" if got.add or not want.add else "add (not read)")
    a, b = _prism(want), _prism(got)
    if any(abs(a.get(k, 0) - b.get(k, 0)) > 0.33 + close for k in {*a, *b}):
        say.append("prism" if got.prism else "prism (not read)")
    return say


def _prism(x: Lens) -> dict[str, float]:
    """Sideways (out is plus) and up and down (up is plus)."""
    out: dict[str, float] = {}
    for p, d in x.prism:
        k, s = ("side", 1 if d == "BO" else -1) if d in ("BO", "BI") else ("up", 1 if d == "BU" else -1)
        out[k] = out.get(k, 0) + s * p
    return {k: v for k, v in out.items() if v}


def compare(od: dict, os: dict, use: str, right: Lens, left: Lens) -> list[str]:
    """The two lenses that came, as the lensmeter reads them, against the order. [] = both fit. A balance lens has no number to compare."""
    want, got, pro = {"od": made(od, use), "os": made(os, use)}, {"od": right, "os": left}, use == "progressive"
    wrong = {k: [] if want[k].balance else off(want[k], got[k], pro) for k in EYES}
    if any(wrong.values()) and not any(w.balance for w in want.values()) and not off(want["od"], left, pro) and not off(want["os"], right, pro):
        return ["The two lenses are exchanged: the right one fits the left eye, and the left one the right eye."]
    return [f"{EYES[k].capitalize()} lens: {' and '.join(v)} off. It reads {got[k]}, ordered is {want[k]}." for k, v in wrong.items() if v]


def _vector(x: Lens) -> tuple[float, float, float]:
    t = math.radians(2 * (x.axis or 0))
    return x.sphere + x.cyl / 2, -x.cyl / 2 * math.cos(t), -x.cyl / 2 * math.sin(t)


def never(od: dict, os: dict, use: str, right: Lens, left: Lens) -> bool:
    """So far from the order that no reason makes them right: exchanged, or more than half a dioptre off in some direction (or in the add that was read)."""
    far = False
    for e, got in ((od, right), (os, left)):
        want = made(e, use)
        if not want.balance:
            (a, b, c), (x, y, z) = _vector(want), _vector(got)
            far |= abs(a - x) + math.hypot(b - y, c - z) > 0.5 + 1e-6 or bool(got.add) and abs(got.add - (want.add or 0)) > 0.5
    return far or "exchanged" in " ".join(compare(od, os, use, right, left))


# ---------------------------------------------------------------- the steps

def fold(steps: list[dict]) -> dict:
    """Where a pair stands after its steps, oldest first: {"state", "due", "frame_back", "last" (the step that counts), "came" (the newest arrival), "kept" {mark: step}, "price" (the newest one)}.
    A price says nothing about where the pair is, so 'back' never takes one back: it is corrected with a new one."""
    live: list[dict] = []
    price = None
    for s in steps:
        if s["kind"] == "price":
            price = s
        elif s["kind"] == "back":
            live.pop()
        else:
            live.append(s)
    state, due, came, kept, last = "lab", None, None, {}, None
    for s in live:
        if s["kind"] in LEADS:
            state, last = LEADS[s["kind"]], s
        due = s["due"] or due
        came = s if s["kind"] == "came" else None if s["kind"] == "again" else came
        if s["kind"] == "kept":
            kept[s["facts"]["about"]] = s
    return {"state": state, "due": due, "frame_back": state == "cancelled" and bool(last["facts"].get("frame_back")), "last": last, "price": price, "live": len(live), "came": came, "kept": kept}


def differs(order: dict, row: dict) -> bool:
    """Would this pair be made with other lenses from the numbers of `row`? Only what goes into these lenses counts: a corrected add is nothing to distance glasses. A cylinder may be written either way round."""
    for k in ("od", "os"):
        a, b = made(order[k], order["use"]), made(row[k], order["use"])
        if not refraction.same(a, b) or (a.add or 0) != (b.add or 0) or _prism(a) != _prism(b):
            return True
    return False


WORN, WAITS, OWES = ("withdrawn", "corrected"), 14, 7          # glasses that were picked up already: only these are news; days after which somebody who was told is reminded; days after the pick-up until money that is left to pay is asked for

_ASK = "Ask the doctor to open that visit and press \u201cStill right\u201d, or to correct the prescription."
SAYS = {"withdrawn": "The doctor withdrew this prescription on {on}.", "corrected": "The doctor corrected this prescription on {on}.", "newer": "There is a newer prescription, of {on}, with other numbers.",
        "again": "Glasses were measured again on {on}, and no prescription from that visit stands.", "held": "The note of that visit was corrected, and the doctor has not said whether the prescription still stands. " + _ASK,
        "newer held": "There is a newer prescription, of {on}. The note of that visit was corrected, and the doctor has not said whether it still stands. " + _ASK,
        "unsigned": "Nobody has signed this prescription. Ask the doctor."}


def changed(conn, order: dict, today: dt.date) -> dict | None:
    """What became of the prescription since this pair was ordered: {"what", "on", "says", "mark", "firm"}, None: nothing that matters for it. An expired one is none: it was good when the glasses were ordered.
    firm: the doctor's own word about THIS prescription, no one in the shop can put it aside before the glasses are handed over. It is asked first: a later visit must never hide it."""
    e = conn.execute("SELECT encounter_id, patient_id, date_of_service, signed_at FROM encounters WHERE encounter_id = %s", (order["encounter_id"],)).fetchone()
    row = glasses.of_visit(conn, order["encounter_id"])
    on, firm = row["created_at"].date(), True
    if row["withdrawn"]:
        what, of = "withdrawn", row["rx_id"]
    elif differs(order, row):
        what, of = "corrected", " / ".join(str(made(row[k], order["use"])) for k in ("od", "os"))      # the numbers, not the row: "still right" afterwards is no news
    elif row["note_version"] is None or glasses.held(conn, row):
        what, of = "unsigned" if row["note_version"] is None else "held", conn.execute("SELECT max(version) AS v FROM notes WHERE encounter_id = %s", (order["encounter_id"],)).fetchone()["v"]
    else:
        now = glasses.standing(conn, e, row, min(today, row["expires_on"]))                # never "expired"
        what, on, of, firm = now["state"], now["on"], now["visit"], False
        if what == "newer":
            later = glasses.of_visit(conn, now["visit"])
            what, of = "newer" if differs(order, later) else "newer held" if glasses.held(conn, later) else None, later["rx_id"]
    return what and {"what": what, "on": on, "says": SAYS[what].format(on=on and day(on)), "mark": f"{what} {of}"[:200], "firm": firm}


# Only these can have changed: something was written about the visit's prescription since, or a later visit of the patient measured glasses. It saves the questions of `changed` for all others.
MAY = """(EXISTS (SELECT 1 FROM prescriptions r WHERE r.encounter_id = o.encounter_id AND r.kind = 'glasses' AND r.created_at > x.created_at)
  OR EXISTS (SELECT 1 FROM notes n WHERE n.encounter_id = o.encounter_id AND n.kind = 'amendment' AND n.version > coalesce(x.note_version, 0))
  OR EXISTS (SELECT 1 FROM encounters v LEFT JOIN clinical_findings f USING (encounter_id) WHERE v.patient_id = e.patient_id AND v.encounter_id <> e.encounter_id AND v.status IN ('signed', 'billed') AND v.date_of_service >= e.date_of_service
    AND (f.refraction_od IS NOT NULL OR f.refraction_os IS NOT NULL OR EXISTS (SELECT 1 FROM prescriptions r WHERE r.encounter_id = v.encounter_id AND r.kind = 'glasses'))))"""


def todo(o: dict, today: dt.date) -> dict | None:
    """What somebody has to do about this pair now: {"what", "says", "hot", "about"}. None: nothing. about: what "kept" answers."""
    c, state, told = o["changed"], o["state"], f" The patient was told on {day(o['since'])} that they are ready: call them."
    if c and c["mark"] not in o["kept"]:
        wait = {"lab": " The lab is making them: call the lab." if c["firm"] else " The lab is still making these.", "came": " Do not give these out yet.", "told": " Do not give these out yet." + told}.get(state)
        if state == "picked" and c["what"] in WORN and o["replaced_state"] not in ("told", "picked"):          # until they know, or have the new pair
            wait = " The patient wears glasses made from the old one" + (f", and order {o['replaced_by']} is on its way: tell them." if o["replaced_by"] else ": call them.")
        if wait:
            return {"what": "changed", "says": c["says"] + wait, "hot": True, "about": c["mark"]}
    if o["apart"] and state == "cancelled" and f"apart {o['apart']}" not in o["kept"]:
        return {"what": "apart", "says": f"Order {o['apart']} took the place of this one while two charts were joined by mistake, and belongs to the other patient now. Ask whether this patient still waits for glasses.", "hot": True, "about": f"apart {o['apart']}"}
    if state == "lab" and o["due"] < today:
        return {"what": "late", "says": f"They were expected on {day(o['due'])}.", "hot": False, "about": None}
    if state == "came":
        but = "" if not o["came"] else " They were not measured." if not o["came"]["measured"] else " They were kept although they differ. " + " ".join(o["came"]["wrong"]) if o["came"]["wrong"] else ""
        return {"what": "tell", "says": f"They are here.{but} Tell the patient{f", and that ${o['money']['left']:.2f} is left to pay" if (o["money"]["left"] or 0) > 0 else f", and that ${-o['money']['left']:.2f} goes back to them" if (o["money"]["left"] or 0) < 0 else ""}.", "hot": False, "about": None}
    if state == "told" and (today - o["since"]).days >= WAITS:
        return {"what": "waiting", "says": f"The patient was told on {day(o['since'])} and has not picked them up.", "hot": False, "about": None}
    m = o["money"]
    if m["left"] and m["left"] < 0 and state != "lab":          # too much came in: the price was lowered, or the pair is back
        return {"what": "give", "says": f"${-m['left']:.2f} of what was paid for {'this pair' if state != 'cancelled' else 'glasses that are ' + o['over']} belongs to the patient: give it back.", "hot": False, "about": None}
    if m["left"] and m["left"] > 0 and state == "picked" and (today - o["since"]).days >= OWES:
        return {"what": "owes", "says": f"The glasses were picked up on {day(o['since'])}, and ${m['left']:.2f} is left to pay.", "hot": False, "about": None}
    return None
