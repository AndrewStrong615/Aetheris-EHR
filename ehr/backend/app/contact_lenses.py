"""Contact lenses: fitted, tried and prescribed on the visit (migration 075).

The physician types what the lens box says, eye by eye. Nothing is ever taken out of a dictation, copied from the glasses or copied from the other eye's power: a wrong eye or a wrong sign is the fault that
harms. What is impossible is refused by name; what is only unusual ("the eyes look exchanged", "this lens is not made with that base curve") is read once more before it is saved (`look_again`).

Rows are never changed. The newest row of a visit counts: trial lenses, then the prescription, then a corrected or withdrawn one. TRIAL LENSES ARE NO PRESCRIPTION: nothing prints that a shop would take.
THE LENS LIST AND THE LIMITS ARE OURS: an eye doctor must confirm them before real use."""
import datetime as dt
import math
import re
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field

from . import refraction
from .textcheck import trim

EYES = {"od": "right eye", "os": "left eye"}
REPLACED = {"day": "every day", "2 weeks": "every 2 weeks", "month": "every month", "quarter": "every 3 months", "year": "once a year"}
FINAL_WITHIN = 180                # trial lenses become a prescription without a new visit for so many days

# What a few common lenses are made with, as their makers publish it: (base curves, diameters, how often replaced, "" | "toric" | "multifocal"). It fills in two boxes and asks when they do not fit;
# it is no list of what may be prescribed, and a lens that is not here is typed by hand without a question.
LENSES = {
    "Acuvue Oasys 2-Week": (("8.4", "8.8"), ("14.0",), "2 weeks", ""),
    "Acuvue Oasys for Astigmatism": (("8.6",), ("14.5",), "2 weeks", "toric"),
    "Acuvue Oasys for Presbyopia": (("8.4",), ("14.3",), "2 weeks", "multifocal"),
    "Acuvue Oasys 1-Day": (("8.5", "9.0"), ("14.3",), "day", ""),
    "1-Day Acuvue Moist": (("8.5", "9.0"), ("14.2",), "day", ""),
    "Air Optix plus HydraGlyde": (("8.6",), ("14.2",), "month", ""),
    "Biofinity": (("8.6",), ("14.0",), "month", ""),
    "Biofinity Toric": (("8.7",), ("14.5",), "month", "toric"),
    "Biotrue ONEday": (("8.6",), ("14.2",), "day", ""),
    "clariti 1 day": (("8.6",), ("14.1",), "day", ""),
    "clariti 1 day toric": (("8.6",), ("14.3",), "day", "toric"),
    "Dailies Total1": (("8.5",), ("14.1",), "day", ""),
    "Infuse One-Day": (("8.6",), ("14.2",), "day", ""),
    "MyDay": (("8.4",), ("14.2",), "day", ""),
    "MyDay toric": (("8.6",), ("14.5",), "day", "toric"),
    "Ultra": (("8.5",), ("14.2",), "month", ""),
}
_KNOWN = {k.casefold(): (k, *v) for k, v in LENSES.items()}


class Eye(BaseModel):
    """One eye as it was typed: read or refused here, by name."""
    model_config = ConfigDict(extra="forbid")
    brand: str = Field("", max_length=80)
    bc: str = Field("", max_length=20)
    dia: str = Field("", max_length=20)
    sph: str = Field("", max_length=20)
    cyl: str = Field("", max_length=20)
    axis: str = Field("", max_length=20)
    add: str = Field("", max_length=20)

    def empty(self) -> bool:
        return not any(trim(v) for v in self.model_dump().values())


_MINUS = str.maketrans({"\u2212": "-", "\u2013": "-", "\u2014": "-", "\uff0b": "+", ",": "."})


def _number(typed: str) -> Decimal:
    if not re.fullmatch(r"(?a)[+-]?(?:\d{1,3}(?:\.\d{1,2})?|\.\d{1,2})", typed):
        raise InvalidOperation
    return Decimal(typed)


def _power(typed: str, name: str, like: str) -> float:
    t = re.sub(r"^([+-]) ", r"\1", trim(typed).translate(_MINUS))
    if re.fullmatch(r"(?i)pl|plano|[+-]?0(?:\.0{0,2})?", t):
        return 0.0
    try:
        v = _number(t)
    except InvalidOperation:
        raise ValueError(f'{name} "{trim(typed)}" cannot be read: write it like {like}') from None
    if t[0] not in "+-":
        raise ValueError(f'{name} "{trim(typed)}": say plus or minus, like {like}')
    if v % Decimal("0.25"):
        raise ValueError(f'{name} "{trim(typed)}": powers go in steps of 0.25')
    if abs(v) >= 15 and "." not in t:
        raise ValueError(f"{name}: write a power this strong with its decimals, like {t}.00")
    return float(v)


def read(eye: Eye, side: str) -> dict:
    """The stored form of one eye. ValueError: everything that is wrong with it, for the person who typed it."""
    out, wrong = {}, []
    who = EYES[side].capitalize()
    t = {k: trim(v) for k, v in eye.model_dump().items()}
    def take(read_it):
        try:
            return read_it()
        except ValueError as exc:
            wrong.append(str(exc))
    brand = " ".join(t["brand"].split())
    if len(brand) < 2 or not re.search(r"[^\W\d_]", brand) or len(brand) > 60 or any(ord(c) < 32 for c in brand):
        wrong.append("the name of the lens is missing" if len(brand) < 2 else f'"{brand[:60]}" is no name of a lens')
    out["brand"] = _KNOWN[brand.casefold()][0] if brand.casefold() in _KNOWN else brand
    for k, name, lo, hi, like in (("bc", "base curve", "5", "10.5", "8.6"), ("dia", "diameter", "7", "24", "14.2")):
        def size():
            if not t[k]:
                raise ValueError(f"the {name} is missing")
            try:
                v = _number(re.sub(r"(?i) ?mm$", "", t[k]).translate(_MINUS))
            except InvalidOperation:
                raise ValueError(f'{name} "{t[k]}" cannot be read: write it like {like}') from None
            if not Decimal(lo) <= v <= Decimal(hi):
                raise ValueError(f'{name} "{t[k]}": it is {lo} to {hi} mm, like {like}')
            return float(v)
        out[k] = take(size)
    def sphere():
        if not t["sph"]:
            raise ValueError("the power is missing (write plano for none)")
        v = _power(t["sph"], "power", "-2.25")
        if abs(v) > 30:
            raise ValueError(f"power {v:+.2f}: more than 30 is not possible")
        return v
    out["sph"] = take(sphere)
    if t["cyl"]:
        def cylinder():
            v = _power(t["cyl"], "cylinder", "-0.75")
            if v > 0:
                raise ValueError(f"cylinder {v:+.2f}: contact lenses are written with a minus cylinder")
            if v < -10:
                raise ValueError(f"cylinder {v:+.2f}: more than 10 is not possible")
            return v
        cyl = take(cylinder)
        if cyl:
            out["cyl"] = cyl
            if not re.fullmatch(r"(?a)\d{1,3}", t["axis"]) or not 1 <= int(t["axis"]) <= 180:
                wrong.append("a cylinder needs its axis, 1 to 180" + (f' ("{t["axis"]}" is none)' if t["axis"] else ""))
            else:
                out["axis"] = int(t["axis"])
    if t["axis"] and not out.get("cyl") and not (t["cyl"] and wrong):
        wrong.append("an axis needs a cylinder")
    if t["add"]:
        m = re.fullmatch(r"(?ia)(low|lo|med|mid|medium|high|hi|\+?(?:\d(?:\.\d{1,2})?|\.\d{1,2}))(?: ?[(]?([dn])[)]?)?", t["add"].replace(",", "."))
        word = m and {"lo": "low", "hi": "high", "mid": "medium", "med": "medium"}.get(m[1].lower(), m[1].lower())
        if not m or word not in ("low", "medium", "high") and not (0.25 <= float(word) <= 4 and float(word) * 4 % 1 == 0):
            wrong.append(f'add "{t["add"]}" cannot be read: write it like +2.00, low, medium or high, with D or N behind it if the lens has one')
        else:
            out["add"] = word if word in ("low", "medium", "high") else float(word)
            if m[2]:
                out["zone"] = m[2].upper()
    if wrong:
        raise ValueError(f"{who}: {'; '.join(wrong)}.")
    return out


def none(e: dict | None) -> bool:
    return not e or "none" in e


def numbers(e: dict) -> str:
    """The powers of one eye, the way they are typed: -2.25 -0.75 x 180 add +2.00 N."""
    add = e.get("add")
    return " ".join(x for x in ("plano" if not e.get("sph") else f"{e['sph']:+.2f}", f"{e['cyl']:+.2f} x {int(e['axis']):03d}" if e.get("cyl") and e.get("axis") else "",
                                f"add {add if isinstance(add, str) else f'{add:+.2f}'}" if add else "", e.get("zone") or "") if x)


def _mm(v) -> str:
    return f"{v:.1f}" if round(v * 10) == round(v * 10, 6) else f"{v:.2f}"


def line(e: dict | None) -> str:
    """One eye in one line, for every place outside of the prescription's own table."""
    if none(e):
        return "no lens"
    return ", ".join(x for x in (e.get("brand") or "", numbers(e), f"base curve {_mm(e['bc'])}" if e.get("bc") else "", f"diameter {_mm(e['dia'])}" if e.get("dia") else "") if x)


def typed(e: dict | None) -> dict | None:
    """The stored numbers as they would be typed: for the form, and the table of the sheet."""
    if none(e):
        return None
    add = e.get("add")
    return {"brand": e.get("brand") or "", "bc": _mm(e["bc"]) if e.get("bc") else "", "dia": _mm(e["dia"]) if e.get("dia") else "", "sph": "plano" if not e.get("sph") else f"{e['sph']:+.2f}",
            "cyl": f"{e['cyl']:+.2f}" if e.get("cyl") else "", "axis": f"{int(e['axis']):03d}" if e.get("cyl") and e.get("axis") else "",
            "add": " ".join(x for x in ("" if not add else add if isinstance(add, str) else f"{add:+.2f}", e.get("zone") or "") if x)}


# ---------------------------------------------------------------- what is read once more

def _at_the_eye(power: float) -> float:
    """A glasses power, 12 mm in front of the eye, as a contact lens needs it."""
    return power / (1 - 0.012 * power)


def _whole(e: dict) -> float:
    return e["sph"] + (e.get("cyl") or 0) / 2


def _cross(cyl: float, axis: int | None) -> tuple[float, float]:
    """A cylinder as two numbers that can be subtracted: the same for a plus and a minus cylinder, and 178 is near 2."""
    a = math.radians(2 * (axis or 0))
    return (-cyl / 2 * math.cos(a), -cyl / 2 * math.sin(a))


def _all(e: dict) -> tuple[float, float, float]:
    return (_whole(e), *_cross(e.get("cyl") or 0, e.get("axis")))


def _apart(a: tuple, b: tuple) -> float:
    return abs(a[0] - b[0]) + math.hypot(a[1] - b[1], a[2] - b[2])


def _axis(c: tuple) -> float:
    return math.degrees(math.atan2(c[2], c[1])) / 2 % 180


def _glasses(text: str | None) -> tuple | None:
    """What a soft lens would need for these glasses: the spherical equivalent and the cylinder. None: nothing that can be read."""
    try:
        x = refraction.parse(text) if (text or "").strip() else None
    except ValueError:
        return None
    return None if not x or x.balance else ((_at_the_eye(x.sphere) + _at_the_eye(x.sphere + x.cyl)) / 2, *_cross(_at_the_eye(x.sphere + x.cyl) - _at_the_eye(x.sphere), x.axis))


def _soft(e: dict) -> bool:
    return 13 <= e["dia"] <= 15.5 and e["bc"] >= 7.8


def look_again(od: dict, os: dict, glasses: dict | None, before: dict | None, replacement: str | None = None) -> list[str]:
    """What is unusual about these lenses, in words. Nothing of it forbids anything. `glasses`: {"od", "os", "on"}, the newest measured glasses powers; `before`: the same of the last contact lenses (stored form)."""
    out, pair = [], {"od": od, "os": os}
    have = {k: e for k, e in pair.items() if not none(e)}
    for k, e in have.items():
        if known := _KNOWN.get(e["brand"].casefold()):
            name, curves, sizes, schedule, kind = known
            if replacement and replacement != schedule:
                out.append(f"{EYES[k].capitalize()}: {name} is a lens to change {REPLACED[schedule]}, as far as this program knows. You wrote {REPLACED[replacement]}.")
            if _mm(e["bc"]) not in curves or _mm(e["dia"]) not in sizes:
                out.append(f"{EYES[k].capitalize()}: {name} is made with base curve {' or '.join(curves)} and diameter {' or '.join(sizes)}, as far as this program knows. You wrote {_mm(e['bc'])} and {_mm(e['dia'])}.")
            if kind == "toric" and not e.get("cyl"):
                out.append(f"{EYES[k].capitalize()}: {name} is a lens for astigmatism, and no cylinder is written.")
            if kind != "toric" and e.get("cyl"):
                out.append(f"{EYES[k].capitalize()}: {name} is made without a cylinder, and {e['cyl']:+.2f} is written.")
            if kind == "multifocal" and not e.get("add"):
                out.append(f"{EYES[k].capitalize()}: {name} has an add, and none is written.")
    if len(have) == 2 and od["sph"] * os["sph"] < 0:
        out.append(f"One eye is plus and the other minus: right eye {od['sph']:+.2f}, left eye {os['sph']:+.2f}.")
    last = {k: e for k in EYES if not none(e := (before or {}).get(k))}
    for k, e in have.items():      # -22.5 for -2.25 has nothing to be compared with at a first fitting
        if abs(e["sph"]) > 10 and not (k in last and abs(_whole(e) - _whole(last[k])) <= 1):
            out.append(f"{EYES[k].capitalize()}: {e['sph']:+.2f} is a very strong lens.")
        if e.get("zone") == "D" and not any(x.get("zone") == "N" for x in have.values()):
            out.append(f"{EYES[k].capitalize()}: the D behind the add stands for the D (distance) design of the lens, not for diopters.")
    if len(have) == 2 and od["sph"] * os["sph"] >= 0 and abs(_whole(od) - _whole(os)) > 3 and not (len(last) == 2 and abs(_whole(od) - _whole(last["od"])) <= 1 and abs(_whole(os) - _whole(last["os"])) <= 1):
        out.append(f"The two eyes are far apart: right eye {od['sph']:+.2f}, left eye {os['sph']:+.2f}.")
    for what, other, far in (("the glasses numbers", {k: _glasses((glasses or {}).get(k)) for k in EYES}, 1.5),
                             ("the last contact lenses", {k: _all(last[k]) if k in last else None for k in EYES}, 1.0)):
        on = ((glasses if far == 1.5 else before) or {}).get("on")
        was = {k: v for k, v in other.items() if v is not None and k in have and (far != 1.5 or _soft(have[k]))}
        on = f" of {on:%b} {on.day}, {on.year}" if on else ""
        flat = lambda k, v: v if have[k].get("cyl") else (v[0], 0, 0)      # noqa: E731   # a lens without a cylinder leaves it out on purpose
        if len(was) == 2 and (a := sum(_apart(_all(have[k]), flat(k, was[o])) for k, o in (("od", "os"), ("os", "od")))) <= 1 and a + 0.75 <= sum(_apart(_all(have[k]), flat(k, was[k])) for k in EYES):
            out.append(f"Right and left look exchanged when compared with {what}{on}: right eye {numbers(od)}, left eye {numbers(os)}.")
            continue
        for k, v in was.items():
            d = _whole(have[k]) - v[0]
            if d < -far or d > (2.75 if far == 1.5 else far):      # one eye set for reading is plus 1 to 2.5 stronger on purpose
                out.append(f"{EYES[k].capitalize()}: {have[k]['sph']:+.2f} is {abs(d):.1f} D {'more plus' if d > 0 else 'more minus'} than {what}{on} would suggest.")
            mine, size = _all(have[k]), 2 * math.hypot(v[1], v[2])
            if have[k].get("cyl") and size >= 0.7 and 20 < (turn := abs(_axis(mine) - _axis(v))) < 160:
                out.append(f"{EYES[k].capitalize()}: axis {have[k]['axis']:03d} is {round(min(turn, 180 - turn))} degrees from {what}{on}.")
    return out


# ---------------------------------------------------------------- does it count?

def a_year_from(day: dt.date) -> dt.date:
    try:
        return day.replace(year=day.year + 1)
    except ValueError:      # 29 February
        return dt.date(day.year + 1, 3, 1)


def counts(rows: list[dict]) -> list[dict]:
    """Of each visit the newest row; what it replaced is left out. Rows of the old route (final NULL) all stay: nobody said that one replaces another. `rows`: newest first.
    What the left out ones still say: `stood` = the last day of the prescription of that visit that was last in force (None: none ever was), `wrote` = when these numbers were written ("Still right" is no writing)."""
    seen, out, of = set(), [], {}
    for r in rows:
        of.setdefault(r["encounter_id"], []).append(r)
    for r in rows:
        mine = [x for x in of[r["encounter_id"]] if x["final"] is not None]
        before = next((x for x in mine if x["note_version"] is None), None)      # the one that the signature made valid
        r["stood"] = next((x["expires_on"] for x in mine if x["final"] and not x["withdrawn"] and (x["note_version"] is not None or x is before)), None) if r["signed_at"] else None
        k = mine.index(r) if r in mine else 0
        r["wrote"] = next((x["created_at"] for x in mine[k:] if not (x["reason"] or "").startswith(STILL)), r["created_at"])
        if r["encounter_id"] not in seen:
            out.append(r)
        if r["final"] is not None:
            seen.add(r["encounter_id"])
    return out


def title(r: dict) -> str:
    return "Contact lens prescription" if r["final"] is not False else "Contact lenses to try"


STILL = "Still right."
WHY = {"open": "counts once the visit is signed", "trial": "trial lenses, no prescription", "withdrawn": "withdrawn", "back": "taken back before it was a prescription", "newer": "there is a newer one", "expired": "expired",
       "again": "a later one was withdrawn", "held": "the note was corrected later", "unsigned": "nobody confirmed it"}


def standing(r: dict, rows: list[dict], amended: set, today: dt.date) -> dict:
    """Does this prescription count, and if not, why: {"state", "on", "visit"}. state None: it prints. `rows`: counts() of the patient, each with date_of_service, signed_at; `amended`: (encounter_id, version) of every later
    correction of a note."""
    key = lambda x: (x["date_of_service"], x["signed_at"])      # noqa: E731
    after = [x for x in rows if r["signed_at"] and x["signed_at"] and x["encounter_id"] != r["encounter_id"] and key(x) > key(r) and x["final"] is not None]
    newer = next((x for x in after if x["final"] and not x["withdrawn"]), None)
    # a later prescription that was in force and is no more, or later lenses stopped after the signature: nobody has said that the older ones are right again. Taken back before the signature = nothing happened there
    gone = next((x for x in after if x["created_at"] > r["created_at"] and (x["withdrawn"] and x["note_version"] is not None or x["stood"] and not x["final"])), None)
    state, x = (("withdrawn" if r["stood"] else "back", None) if r["withdrawn"] else ("open" if r["final"] is not False else "trial", None) if not r["signed_at"] else ("unsigned", None) if r["final"] is None else ("newer", newer) if newer else ("trial", None) if not r["final"]
                else ("expired", None) if r["expires_on"] < today else ("again", gone) if gone
                else ("held", None) if any(e == r["encounter_id"] and v > (r["note_version"] or 0) for e, v in amended) else (None, None))
    return {"state": state, "on": x["date_of_service"] if x else None, "visit": x["encounter_id"] if x else None}
