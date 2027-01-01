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
import statistics
from xml.parsers import expat

from . import dicom

MAX_BYTES, MAX_DEPTH, MAX_ELEMENTS, MAX_READINGS = 2_000_000, 50, 20_000, 20
EYES = {"R": "OD", "L": "OS"}
IN_MMHG = {"pa": 1 / 133.322, "hpa": 1 / 1.33322, "kpa": 1 / 0.133322}
TYPE_IT = "Type the numbers instead."


class Refused(ValueError):
    """Nothing is taken from the file. The message names no patient."""


class Node:
    """One element. Names without their prefix ("nsTM:TM" -> "TM"); text = its own words (a list while the file is read: adding to one long string for every piece took 12 s on a hostile file)."""
    __slots__ = ("tag", "attrs", "text", "kids")

    def __init__(self, tag, attrs):
        self.tag, self.attrs, self.text, self.kids = tag.split(":")[-1], {k.lower(): v for k, v in attrs.items()}, [], []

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
        open_[-1].text.append(s)

    def end(_):
        n = open_.pop()
        n.text = "".join(n.text)

    def no(*_):
        raise Refused(f"This file holds a document type or an entity, which no machine's file needs, so it was not read. {TYPE_IT}")

    p = expat.ParserCreate()
    p.buffer_text = True
    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = begin, end, words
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


def _in_mmhg(*nodes):
    """Whatever of these says a unit (however the attribute is spelled) has to say mmHg."""
    for n in nodes:
        for a, v in n.attrs.items():
            if "unit" in a and v.strip().lower() != "mmhg":
                raise Refused(f"The pressure in this file is given in {_plain(v, 12) or 'an unknown unit'}, not in mmHg, so nothing was read. {TYPE_IT}")


def _agree(v, there, unit):
    """The same pressure twice: the one in pascals checks the one in mmHg."""
    there = there.strip().replace(",", ".")
    if not there or re.fullmatch(r"0*\.?0*", there):
        return
    if not re.fullmatch(r"[0-9]{1,5}(\.[0-9]{1,4})?", there) or unit not in IN_MMHG or abs(float(there) * IN_MMHG[unit] - v) > 1:
        raise Refused(f"The pressure in mmHg and the one in pascals do not agree in this file, so nothing was read. {TYPE_IT}")


def _mmhg(box: Node, mm="IOP_mmHg", pa="IOP_Pa"):
    """One reading -> the number, None (nothing measured) or the words that stand there instead of a number."""
    k = box.one(mm)
    said = k.text.strip() if k else ""
    _in_mmhg(box, *([k] if k else []))
    other = box.one(pa)
    there = other.text.strip() if other else ""
    if not said:
        if re.search(r"[1-9]", there):
            raise Refused(f"This file gives the pressure in pascals only, not in mmHg, so nothing was read. Set the machine to mmHg. {TYPE_IT}")
        return None
    if not re.fullmatch(r"[0-9]{1,3}(\.[0-9]{1,4})?", said):
        return _plain(said, 12) or "?"
    v = float(said)
    if other:
        _agree(v, there, other.attrs.get("unit", "").strip().lower())
    return v or None


def _num(v):
    return f"{v:.2f}".rstrip("0").rstrip(".")


MARKED = re.compile(r"(err|reliab|confid|qualit|flag|status|warn)", re.I)
MARK_WORDS = set("low high medium poor bad good ok ng no yes normal abnormal unreliable reliable error err blink blk covr cover apl alm align alignment over under out of range retry warning".split())


def _marks(box):
    """What the machine wrote about the readings of one eye ("Error COVR", "Reliability Low"): said beside the number, never judged. Only boxes made for that, and only known
    words: any other word may be somebody's name ("Operator"), and this line stays in the chart. A number is told only as an error's (a confidence index is none)."""
    bad, rest = [], []
    for name, text in [(x.tag, x.text) for x in box.walk()] + [(a, v) for x in box.walk() for a, v in x.attrs.items()]:
        text, error = _plain(text, 20), name.lower().startswith("err")
        if not MARKED.match(name) or not re.search(r"[^\W_]", text) or re.fullmatch(r"[0.]+", text) or not (error or re.search(r"[^\W\d_]", text)):
            continue
        known = all(w in MARK_WORDS or error and re.fullmatch(r"[a-z]?[0-9]{1,4}", w) for w in re.findall(r"[^\W_]+", text.lower()))
        (bad if error else rest).append(f"{'Error' if error else _plain(name, 14).capitalize()} {text if known else '(see the machine)'}")
    return list(dict.fromkeys(bad + rest))[:4]


def _eye(readings, average, failed=()):
    """What one eye gives: {"value": whole mmHg or None, "text": how it came about, for the chart, "doubt": ...}, or None when nothing was measured."""
    readings = [r for r in readings if r is not None]
    if len(readings) > MAX_READINGS:
        raise Refused(f"This file holds an unusual number of readings for one eye, so nothing was read. {TYPE_IT}")
    said = ", ".join(r if isinstance(r, str) else _num(r) for r in readings)
    odd = [x for x in [*readings, average] if isinstance(x, str)]
    if odd:
        return {"value": None, "text": f"{said or average}: not a number"}
    if not readings and average is None:
        return {"value": None, "text": f"no reading ({', '.join(failed)})"} if failed else None
    doubt = ""
    if average is None:
        exact, how = sum(readings) / len(readings), "" if len(readings) == 1 else ", worked out average "
        if abs(exact - statistics.median(readings)) > 1.5:
            doubt = f"The readings of one eye are far apart ({said})."
    else:
        exact, how = average, ", average " if readings else "average "
        if readings and not min(readings) - 0.5 <= average <= max(readings) + 0.5:
            raise Refused(f"The average in this file does not fit its readings, so nothing was read. {TYPE_IT}")
        if readings and min(abs(average - sum(readings) / len(readings)), abs(average - statistics.median(readings))) > 1.5:
            doubt = f"The machine's average ({_num(average)}) is far from its readings ({said})."
    value = math.floor(exact + 0.5)
    if not 1 <= value <= 99:
        return {"value": None, "text": f"{said or _num(exact)}: not a possible pressure"}
    return {"value": value, "text": said + (how + _num(round(exact, 2)) if how else "") + (f"; also {', '.join(failed)}" if failed else "")} | ({"doubt": doubt} if doubt else {})


def _both(side: Node, read):
    return {eye: read(k) if (k := side.one(tag)) else None for tag, eye in EYES.items()}


def _joia(top: Node):
    blocks = [b for m in top.all("Measure") for b in m.all("TM")]
    _in_mmhg(top, *(m for m in top.all("Measure") if m.all("TM")))
    if len(blocks) > 1:
        raise Refused(f"This file holds more than one pressure measurement, so nothing was read. {TYPE_IT}")
    if not blocks:
        return None

    def read(k):
        _in_mmhg(blocks[0], k)
        avg = k.one("Average")
        return _eye([_mmhg(r) for r in k.all("List")], _mmhg(avg) if avg else None, _marks(k))
    return _both(blocks[0], read)


def _nidek(top: Node):
    def read(k):
        nt = k.one("NT")
        if not nt:
            return None
        avg = nt.one("NTAverage")
        _in_mmhg(top, k, nt, *nt.all("NTList"), *([avg] if avg else []))
        rows = [m for lst in nt.all("NTList") for m in lst.kids if m.tag == "mmHg"]
        mm = [_mmhg(_wrap(m), "mmHg") for m in rows]
        for box in (*nt.all("NTList"), *([avg] if avg else [])):      # the readings in order, and the same ones in pascals
            here = [_mmhg(_wrap(m), "mmHg") for m in box.all("mmHg")]
            for unit in ("kPa", "hPa", "Pa"):
                there = [x.text for x in box.all(unit)]
                if there and len(there) != len(here):
                    raise Refused(f"The pressure in mmHg and the one in pascals do not agree in this file, so nothing was read. {TYPE_IT}")
                for v, x in zip(here, there):
                    if isinstance(v, float):
                        _agree(v, x, unit.lower())
                    elif v is None and re.search("[1-9]", x):
                        raise Refused(f"One reading in this file is given in pascals only, not in mmHg, so nothing was read. {TYPE_IT}")
        if not rows and any(x.tag in ("kPa", "hPa", "Pa") and re.search("[1-9]", x.text) for x in nt.walk()):
            raise Refused(f"This file gives the pressure in pascals only, not in mmHg, so nothing was read. Set the machine to mmHg. {TYPE_IT}")
        return _eye(mm, _mmhg(avg, "mmHg") if avg else None, _marks(nt))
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


def _births(s):
    """Every day the words may mean: "12/25/1990" is one, "03/04/1957" two, "14.3.57" none."""
    s = re.sub(r"[T ][0-9]{2}:[0-9]{2}.*$", "", s.strip())
    if d := _day(s):
        return [d]
    m = re.fullmatch(r"([0-9]{1,2})([-/.])([0-9]{1,2})\2([0-9]{4})", s)
    return sorted({d for a, b in ((m[1], m[3]), (m[3], m[1])) if (d := _day(f"{m[4]}-{a}-{b}"))}) if m else []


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
    """The pressures of a file: {device, day, time, eyes {OD, OS}, other, ident, number, print}. ident = what whose() compares with the chart, to be thrown away
    after that; number = the patient number somebody typed into the machine, "" when its box holds words: those may be somebody's name."""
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
    if any(n.tag == "Patient" and n is not p and any(x.text.strip() for x in n.walk()) for n in top.walk()):
        raise Refused(f"This file holds more than one patient, so nothing was read. {TYPE_IT}")
    numbers = [x for x in (_plain(p.word(t), 30) for t in ("ID", "No.", "No")) if x]
    # shown only if it surely is a number: no word that may be a name, no birthday
    number = next((x for x in numbers if re.fullmatch(r"[A-Za-z]{0,3}[-. ]?[0-9][0-9./-]*", x) and not _births(x)), "")
    words = [x for x in numbers if not re.fullmatch(r"\S*[0-9]\S*|[A-Za-z]{0,3}[-. ]?[0-9]\S*", x)]
    day, time = _day(who.word("Date")), _clock(who.word("Time"))
    device = _plain(" ".join(filter(None, (who.word("Company"), who.word("ModelName")))).replace(":", " "), 60) or "Pressure machine"
    # one file = one measurement: the same one saved twice by the machine is still the same. Without a time only the very same bytes are.
    mark = repr((device, who.word("MachineNo"), day, time, sorted((e, x and x["text"]) for e, x in eyes.items()))).encode() if day and time else data
    return {"device": device, "day": day, "time": time, "eyes": eyes, "other": sorted({OTHER[t] for t in tags & set(OTHER)}),
            "ident": {"first": p.word("FirstName"), "last": p.word("LastName"), "births": _births(p.word("DOB")), "dob_present": bool(p.word("DOB")),
                      # other boxes that may hold a name: <Name>, <NameJ1> (Japanese letters), and words in the box for the number
                      "elsewhere": [x.text.strip() for x in p.kids if "name" in x.tag.lower() and x.tag not in ("FirstName", "LastName", "MiddleName") and x.text.strip()] + words, "middle": p.word("MiddleName")},
            "number": number, "print": hashlib.sha256(mark).hexdigest()}


def whose(ident: dict, first: str, last: str, dob) -> tuple[bool, str]:
    """(surely this patient, what is not sure). Refused when the file names somebody else: it gives no number then, whoever confirms it."""
    f, g, births = ident["last"], ident["first"], ident["births"]
    if bool(f) != bool(g) and dicom._words(f or g) in (dicom._words(f"{last} {first}"), dicom._words(f"{first} {last}")):
        f, g = last, first      # the whole name typed into one box of the machine
    born = births[0] if births and dob not in births else dob if births == [dob] else None      # "03/04/1957" may be the chart's day or not: no agreement, no conflict
    status, d = dicom.identity({"names": [(f or None, g or None)] if f or g else [], "dob": born and born.isoformat(), "dob_present": ident["dob_present"]}, first, last, dob)
    say = lambda fields: " and ".join(dicom.FIELD_WORDS[x] for x in fields)      # noqa: E731
    if d["conflict"]:
        raise Refused(f"This file names another patient: the {say(d['conflict'])} in it {'is' if len(d['conflict']) == 1 else 'are'} not this patient's. Nothing was read. Choose this patient's file, or type the numbers.")
    there = {"family_name": f, "given_name": g, "birth_date": ident["dob_present"]}      # in the file, but not to be compared: never called "missing"
    unread, missing = [x for x in d["missing"] if there[x]], [x for x in d["missing"] if not there[x]]
    ours = set(dicom._words(f"{first} {last} {ident['middle']}"))
    strange = [x for x in ident["elsewhere"] if not {w for w in dicom._words(x) if len(w) > 1 or not w.isascii()} <= ours or not ours & set(dicom._words(x))]      # a relative has the same family name: every word counts
    if status == "match" and not strange:
        return True, ""
    if status == "not_in_file":
        return False, "The file does not say whose measurement it is" + (", or says it in a box or in letters that are not compared here: look at the machine." if ident["elsewhere"] else ".")
    parts = (d["uncertain"] and f"the {say(d['uncertain'])} in the file is spelled differently", unread and f"the {say(unread)} in the file could not be compared", missing and f"the file holds no {say(missing)}",
             strange and "another box of the file holds words that are not this patient's name")
    return False, (x := "; ".join(filter(None, parts)))[0].upper() + x[1:] + "."
