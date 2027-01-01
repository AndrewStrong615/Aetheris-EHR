"""Eye pressure read from the file that the pressure machine (tonometer) writes, so that nobody retypes it. Pure: no database, nothing is stored.

Two layouts are read, both XML:
- the JOIA layout (ISO/TS 22218-1; Topcon writes it, newer NIDEK machines too): <Ophthalmology><Common>..<Patient>..</Common><Measure type="TM"><TM><R>..
- NIDEK's older one: <Data>..<R><NT><NTList><mmHg>..
Both were learned from a published example file and from two open programs that read such files. NEVER TRIED WITH A REAL MACHINE'S FILE.

The mistakes that would harm are the wrong patient, the wrong eye and the wrong unit, so whatever is not plain is refused with the reason (the number is
then typed, as before) or comes back as a doubt that a person has to answer. Rules:
- The eye is only ever the file's own R or L. The unit is only ever mmHg: a file with pascals alone is refused, never converted; one that gives both must agree.
- The average is the machine's own. Without one it is worked out from the readings, and said so. A reading that is no number ("OVER") = no number for that eye.
- A pressure corrected for the thickness of the cornea is never taken, only mentioned.
- A file that names somebody else gives nothing. No name or birthday of a file ever leaves this module, only which of them differ.
The file is untrusted: no DOCTYPE or entities, limits on size, depth and number of elements, and every word shown from it is short and printable.
"""
import datetime as dt
import hashlib
import math
import re
from xml.parsers import expat

from . import dicom

MAX_BYTES, MAX_DEPTH, MAX_ELEMENTS, MAX_READINGS = 2_000_000, 50, 20_000, 20
EYES = {"R": "OD", "L": "OS"}
IN_MMHG = {"pa": 1 / 133.322, "hpa": 1 / 1.33322, "kpa": 1 / 0.133322}
TYPE_IT = "Type the numbers instead."


class Refused(ValueError):
    """Nothing is taken from the file. The message names no patient."""


class Node:
    """One element. Names without their prefix ("nsTM:TM" -> "TM"); text = its own words."""
    __slots__ = ("tag", "attrs", "text", "kids")

    def __init__(self, tag, attrs):
        self.tag, self.attrs, self.text, self.kids = tag.split(":")[-1], {k.lower(): v for k, v in attrs.items()}, "", []

    def all(self, tag):
        return [k for k in self.kids if k.tag == tag]

    def one(self, tag):
        """The only child of this name, or None. Two of them contradict each other: nobody guesses which one counts."""
        got = self.all(tag)
        if len(got) > 1:
            raise Refused(f"This file holds more than one {_plain(tag, 20)} where only one belongs, so nothing was read. {TYPE_IT}")
        return got[0] if got else None

    def word(self, tag):
        k = self.one(tag)
        return k.text.strip() if k else ""

    def walk(self):
        todo = [self]
        while todo:
            n = todo.pop()
            yield n
            todo += n.kids


def _plain(s, n=40):
    """Words of the file that may be shown: printable, one line, short."""
    return re.sub(r"\s+", " ", "".join(c if c.isprintable() else " " for c in s or "")).strip()[:n]


def _tree(data: bytes) -> Node:
    top, open_, count = None, [], 0

    def begin(tag, attrs):
        nonlocal top, count
        count += 1
        if count > MAX_ELEMENTS or len(open_) >= MAX_DEPTH:
            raise Refused(f"This file is not laid out like a pressure machine's file. {TYPE_IT}")
        n = Node(tag, attrs)
        if open_:
            open_[-1].kids.append(n)
        else:
            top = n
        open_.append(n)

    def words(s):
        open_[-1].text += s

    def no(*_):
        raise Refused(f"This file holds a document type or an entity, which no machine's file needs, so it was not read. {TYPE_IT}")

    p = expat.ParserCreate()
    p.buffer_text = True
    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = begin, lambda _: open_.pop(), words
    p.StartDoctypeDeclHandler = p.EntityDeclHandler = no
    try:
        p.Parse(data, True)
    except Refused:
        raise
    except expat.ExpatError as exc:
        if exc.code == expat.errors.codes[expat.errors.XML_ERROR_UNKNOWN_ENCODING]:
            raise Refused(f"The letters of this file are written in a way that is not read here (only UTF-8 and UTF-16). {TYPE_IT}") from None
        raise Refused(f"This file is damaged or incomplete, so nothing was read. Save it on the machine again, or type the numbers.") from None
    except (ValueError, LookupError):      # an encoding Python itself does not know, or one that has several bytes a letter
        raise Refused(f"The letters of this file are written in a way that is not read here (only UTF-8 and UTF-16). {TYPE_IT}") from None
    return top


def _mmhg(box: Node, mm="IOP_mmHg", pa="IOP_Pa"):
    """One reading -> the number, None (nothing measured) or the words that stand there instead of a number."""
    k = box.one(mm)
    said = k.text.strip() if k else ""
    if k and k.attrs.get("unit", "mmHg").strip().lower() != "mmhg":
        raise Refused(f"The pressure in this file is given in {_plain(k.attrs['unit'], 12) or 'an unknown unit'}, not in mmHg, so nothing was read. {TYPE_IT}")
    other = box.one(pa)
    there = other.text.strip() if other else ""
    if not said:
        if re.search(r"[1-9]", there):
            raise Refused(f"This file gives the pressure in pascals only, not in mmHg, so nothing was read. Set the machine to mmHg. {TYPE_IT}")
        return None
    if not re.fullmatch(r"[0-9]{1,3}(\.[0-9]{1,4})?", said):
        return _plain(said, 12) or "?"
    v = float(said)
    if re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,4})?", there) and float(there):      # the same pressure twice: the second one checks the first
        unit = other.attrs.get("unit", "").strip().lower()
        if unit not in IN_MMHG or abs(float(there) * IN_MMHG[unit] - v) > 1:
            raise Refused(f"The pressure in mmHg and the one in pascals do not agree in this file, so nothing was read. {TYPE_IT}")
    return v or None


def _num(v):
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _eye(readings, average, failed=()):
    """What one eye gives: {"value": whole mmHg or None, "text": how it came about, for the chart}, or None when nothing was measured."""
    readings = [r for r in readings if r is not None]
    if len(readings) > MAX_READINGS:
        raise Refused(f"This file holds an unusual number of readings for one eye, so nothing was read. {TYPE_IT}")
    failed = [_plain(f, 12) for f in failed if f.strip()][:3]
    said = ", ".join(r if isinstance(r, str) else _num(r) for r in readings)
    odd = [x for x in [*readings, average] if isinstance(x, str)]
    if odd:
        return {"value": None, "text": f"{said or average}: not a number"}
    if not readings and average is None:
        return {"value": None, "text": f"no reading ({', '.join(failed)})"} if failed else None
    if average is None:
        exact, how = sum(readings) / len(readings), "" if len(readings) == 1 else ", worked out average "
    else:
        exact, how = average, ", average " if readings else "average "
        if readings and not min(readings) - 0.5 <= average <= max(readings) + 0.5:
            raise Refused(f"The average in this file does not fit its readings, so nothing was read. {TYPE_IT}")
    value = math.floor(exact + 0.5)
    if not 1 <= value <= 99:
        return {"value": None, "text": f"{said or _num(exact)}: not a possible pressure"}
    return {"value": value, "text": said + (how + _num(round(exact, 2)) if how else "") + (f"; also {', '.join(failed)}" if failed else "")}


def _both(side: Node, read):
    return {eye: read(k) if (k := side.one(tag)) else None for tag, eye in EYES.items()}


def _joia(top: Node):
    blocks = [b for m in top.all("Measure") for b in m.all("TM")]
    if len(blocks) > 1:
        raise Refused(f"This file holds more than one pressure measurement, so nothing was read. {TYPE_IT}")
    return _both(blocks[0], lambda k: _eye([_mmhg(r) for r in k.all("List")], _mmhg(a) if (a := k.one("Average")) else None,
                                           [x.text for x in k.walk() if x.tag == "Error"])) if blocks else None


def _nidek(top: Node):
    def read(k):
        nt = k.one("NT")
        if not nt:
            return None
        rows = [m for lst in nt.all("NTList") for m in lst.kids if m.tag == "mmHg"]
        mm = [_mmhg(_wrap(m), "mmHg") for m in rows]
        avg = nt.one("NTAverage")
        if not rows and any(x.tag in ("kPa", "hPa", "Pa") and re.search("[1-9]", x.text) for x in nt.walk()):
            raise Refused(f"This file gives the pressure in pascals only, not in mmHg, so nothing was read. Set the machine to mmHg. {TYPE_IT}")
        return _eye(mm, _mmhg(avg, "mmHg") if avg else None, [x.text for x in nt.walk() if x.tag == "Error"])
    return _both(top, read) if any(s.all("NT") for t in EYES for s in top.all(t)) else None


def _wrap(k):
    n = Node("x", {})
    n.kids = [k]
    return n


def _day(s):
    m = re.fullmatch(r"([0-9]{4})([-/.]?)([0-9]{1,2})\2([0-9]{1,2})", s.strip())
    if not m or (not m[2] and len(s.strip()) != 8):
        return None
    try:
        return dt.date(int(m[1]), int(m[3]), int(m[4]))
    except ValueError:
        return None


def _clock(s):
    m = re.fullmatch(r"([0-9]{1,2})([-:.])([0-9]{2})(?:\2([0-9]{2})(?:\.[0-9]+)?)?|([0-9]{2})([0-9]{2})([0-9]{2})", s.strip())
    try:
        return m and dt.time(int(m[1] or m[5]), int(m[3] or m[6]), int(m[4] or m[7] or 0))
    except ValueError:
        return None


# parts of a file that hold something else: named, so that nobody believes they were taken over as well
OTHER = {"CCT": "thickness of the cornea", "PACHY": "thickness of the cornea", "Thickness": "thickness of the cornea", "CorrectedIOP": "pressure corrected for the cornea's thickness",
         "AR": "glasses measurement (autorefractor)", "REF": "glasses measurement (autorefractor)", "KM": "curve of the cornea (keratometry)"}


def read(data: bytes) -> dict:
    """The pressures of a file: {device, day, time, eyes {OD, OS}, other, ident, number, print}. ident = what dicom.identity compares with the chart, to be thrown away
    after that; number = the patient number somebody typed into the machine, shown only when the file has no name."""
    if not data:
        raise Refused("This file is empty.")
    if len(data) > MAX_BYTES:
        raise Refused(f"This file is too large to be a pressure machine's file. {TYPE_IT}")
    kind = dicom.sniff(data)
    if kind == "application/dicom":
        raise Refused("This is an image file (DICOM), not a pressure machine's file. Add it below under Add images.")
    if kind or b"<" not in data[:200]:
        raise Refused(f"This is not a pressure machine's file (XML). {'Add pictures below under Add images.' if kind else TYPE_IT}")
    top = _tree(data)
    tags = {n.tag for n in top.walk()}
    if tags & {"STATIC_TEST", "FIELD_EXAM", "THRESHOLD_TEST"}:
        raise Refused("This is a visual field file (Humphrey XML), which is not read here. Export it from the machine as DICOM and add it below under Add images.")
    who = top.one("Common") if top.tag == "Ophthalmology" else top if top.tag == "Data" else None
    eyes = who and (_joia(top) if top.tag == "Ophthalmology" else _nidek(top))
    if not eyes:
        raise Refused(f"No eye pressure was found in this file, or it is laid out in a way that is not read here. {TYPE_IT}")
    if not any(eyes.values()):
        raise Refused(f"This file holds no pressure reading. {TYPE_IT}")
    p = who.one("Patient") or Node("Patient", {})
    day, time = _day(who.word("Date")), _clock(who.word("Time"))
    device = _plain(" ".join(filter(None, (who.word("Company"), who.word("ModelName")))).replace(":", " "), 60) or "Pressure machine"
    # one file = one measurement: the same one saved twice by the machine is still the same. Without a time only the very same bytes are.
    mark = repr((device, who.word("MachineNo"), day, time, sorted((e, x and x["text"]) for e, x in eyes.items()))).encode() if day and time else data
    return {"device": device, "day": day, "time": time, "eyes": eyes, "other": sorted({OTHER[t] for t in tags & set(OTHER)}),
            "ident": {"first": p.word("FirstName"), "last": p.word("LastName"), "dob": _day(p.word("DOB")), "dob_present": bool(p.word("DOB")),
                      "other_letters": bool(p.word("NameJ1") or p.word("NameJ2"))},
            "number": _plain(p.word("ID") or p.word("No.") or p.word("No"), 30), "print": hashlib.sha256(mark).hexdigest()}


def whose(ident: dict, first: str, last: str, dob) -> tuple[bool, str]:
    """(surely this patient, what is not sure). Refused when the file names somebody else: it gives no number then, whoever confirms it."""
    f, g = ident["last"], ident["first"]
    if bool(f) != bool(g) and dicom._words(f or g) in (dicom._words(f"{last} {first}"), dicom._words(f"{first} {last}")):
        f, g = last, first      # the whole name typed into one box of the machine
    status, d = dicom.identity({"names": [(f or None, g or None)] if f or g else [], "dob": ident["dob"] and ident["dob"].isoformat(), "dob_present": ident["dob_present"]}, first, last, dob)
    say = lambda fields: " and ".join(dicom.FIELD_WORDS[x] for x in fields)      # noqa: E731
    if d["conflict"]:
        raise Refused(f"This file names another patient: the {say(d['conflict'])} in it {'is' if len(d['conflict']) == 1 else 'are'} not this patient's. Nothing was read. Choose this patient's file, or type the numbers.")
    if status == "match":
        return True, ""
    if status == "not_in_file":
        return False, "The file holds a name in other letters, which was not compared." if ident["other_letters"] else "The file does not say whose measurement it is."
    return False, "; ".join(filter(None, (d["uncertain"] and f"the {say(d['uncertain'])} in the file is spelled differently", d["missing"] and f"the file holds no {say(d['missing'])}"))).capitalize() + "."
