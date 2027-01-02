"""A record from another practice's computer -> its pages in plain words and its lists. Runs as a program of its own (documents.pages_of), like pdf_pages.py, because the file comes from outside.
In: a C-CDA document (XML), a FHIR R4 Bundle (JSON), or a zip with one of them (or with both forms of ONE record, as our own copy has it). Out: JSON {"pages": [{"png", "text"}], "record": {...}} or {"refused": why}.

What it must never do: read entries of two people into one list, turn "no allergy to sulfa" or "entered by mistake" into an allergy, or leave something out in silence. So:
  - a document type, an entity, a key that stands there twice, a second patient, or an entry of somebody else = the file is refused as a whole;
  - every entry has a state: "now", "over", or "unsure" with the reason in words. Whatever does not plainly say that it is so now, or that it is over, is unsure;
  - denied and mistaken entries are named apart (`denied`) and never stand in a list;
  - a list is also compared with the words above it: a line of words that no entry stands for is quoted (`quoted`);
  - what is not shown is named (`left`).
Nothing here decides anything about a chart: outside_records.py compares, and a person presses."""
import base64
import datetime as dt
import io
import json
import pathlib
import re
import sys
import unicodedata
import zipfile
from xml.parsers import expat

MOST_BYTES, MOST_NODES, MOST_DEPTH, MOST_ENTRIES, MOST_ITEMS = 30_000_000, 400_000, 90, 20_000, 400
PAGES, LINES, WIDTH, HEIGHT = 60, 62, 1300, 1700
V3, XHTML = "urn:hl7-org:v3", "http://www.w3.org/1999/xhtml"
TYPE, SDTC = "http://www.w3.org/2001/XMLSchema-instance type", "urn:hl7-org:sdtc "
ICD10 = ("2.16.840.1.113883.6.90", "http://hl7.org/fhir/sid/icd-10-cm")
RIGHT, LEFT = "18944008", "8966001"
LISTS = {"48765-2": "allergies", "10160-0": "medications", "11450-4": "problems", "11348-0": "past"}
ASIDE = {"10183-2": "medications", "75311-1": "medications", "42346-7": "medications", "29549-3": "medications", "46240-8": "problems", "29308-4": "problems", "51848-0": "problems", "11535-2": "problems", "78375-3": "problems", "46241-6": "problems"}      # medicines and diagnoses outside the lists: never simply "now"
TEMPLATES = {"2.16.840.1.113883.10.20.22.2.6": "allergies", "2.16.840.1.113883.10.20.22.2.6.1": "allergies", "2.16.840.1.113883.10.20.1.2": "allergies", "2.16.840.1.113883.10.20.22.2.1": "medications", "2.16.840.1.113883.10.20.22.2.1.1": "medications",
             "2.16.840.1.113883.10.20.1.8": "medications", "2.16.840.1.113883.10.20.22.2.5": "problems", "2.16.840.1.113883.10.20.22.2.5.1": "problems", "2.16.840.1.113883.10.20.1.11": "problems", "2.16.840.1.113883.10.20.22.2.20": "past"}
ACTIVE, INACTIVE = {"55561003"}, {"73425007", "413322009", "421139008"}      # SNOMED: active; inactive, resolved, on hold is asked about anyway
BESIDE = {"SEV", "33999-4", "11323-3", "82606-5", "2.16.840.1.113883.10.20.22.4.8", "2.16.840.1.113883.10.20.22.4.145", "2.16.840.1.113883.10.20.22.4.64", "2.16.840.1.113883.10.20.22.4.19", "2.16.840.1.113883.10.20.22.4.113"}
NO_NAME = re.compile(r"(?:coded )?(?:\w+ ){0,3}(?:not available|not coded|unavailable|unspecified|unknown)|unknown(?: \w+)?|clinical finding|other|free text|see (?:text|comments?)")      # written where no name was known: another name beside it is the real one
NOTHING_KNOWN = re.compile(r"(?:the patient (?:said|says) that there are )?no (?:known )?(?:current |active |relevant )?(?:(?:drug|medication|medicine|food|environmental)(?:,| and| or)? ?)*(?:allerg(?:y|ies)(?: (?:and|or) (?:adverse reactions|intolerances))?|medications?|medicines?|problems?|conditions?|disorders?)(?: known| on file)?|nkd?a|patient denies (?:any )?(?:known )?(?:drug )?allergies|(?:the )?patient (?:is )?(?:not (?:currently )?(?:taking|on)|takes no|on no|denies taking) (?:any )?(?:current )?(?:medications?|medicines?)")
EMPTY = re.compile(r"(?:none|none are written down|none on file|no (?:information|data|entries|records?)(?: (?:available|on file|found|recorded))?|not (?:asked|available|on file|recorded)|unknown|n a|nil|nobody has written .*|no coded entry.*)")
GENERIC = set("drug drugs food substance substances medication medications medicine environmental propensity to adverse reaction reactions allergy allergic intolerance hypersensitivity disposition non and or finding disorder event allergen class assertion unknown other".split())
NOT_SO = set("no not none allergy allergic to known denies denied patient of or disease diagnosis this name entered in error by mistake ruled out refuted taken reaction never had has is the a".split())      # all that may stand beside a denied name in a line nobody needs to read again
NOT_FILLED = re.compile(r"\bnot (?:available|specified|recorded|known|coded|applicable|on file|reported|documented|provided|given|asked|entered|stated|listed|found|assessed|determined)\b|\bcoded \w+ name not available\b", re.I)
AGAINST = re.compile(r"\b(?:errors?|erroneous|mistake\w*|taken out there|not|never|no longer|no (?=\w+ allergy)|denie[sd]|tolerat\w+|outgrown|resolved|remission|stopped|stop|discontinued?|dc'?d|d/c'?d?|(?:on )?hold|held|paused|suspended|expired|inactive|cancell?ed|refuted"
                     r"|ruled out|rule out|r/o|ended|completed|past|former|formerly|old|removed|replaced|changed to|switched to|mother|father|brother|sister|son|daughter|aunt|uncle|grand\w+|family|fh|history of|h/o|hx of|suspected|suspicion|possible|possibly|probable|probably|likely|questionable|concern for|risk (?:of|for)"
                     r"|at risk|screening|differential|vs\.?|versus)(?!\w)|\?", re.I)
AGAINST_HOW = re.compile(r"\b(?:entered in error|mistake\w*|not allergic|no allergy|no longer|tolerat\w+|stopped|discontinued?|dc'?d|d/c'?d?|(?:on )?hold|held|paused|suspended|expired|inactive|refuted|ruled out|ended|not (?:taking|using|settled)|denie[sd]|wrong(?:ly)?|(?:does|do|did) not (?:take|use))(?!\w)", re.I)      # directions and reactions say "not" and "stop" for other reasons
NAMING = re.compile(r"substance|allerg|agent|medic|drug|product|problem|condition|diagnos|disease|disorder|\bname|descri|\bitem|entry|ingredient", re.I)      # a column that holds names
REMARK, DIRECTING, REACTING = re.compile(r"comment|note|remark|detail|information", re.I), re.compile(r"\bsig\b|direction|instruction|dosage|\bdose|how to|frequency|\buse\b", re.I), re.compile(r"reaction|manifest|symptom", re.I)
# what stands in lists beside the names. A word that is not here, and in no entry, may be a name that nobody has read: its line is quoted
ORDINARY = set("""earlier previous previously a an the of to in on at by for from with and or as is are was were be been has have had his her their this that it its per since until up no known not none other unknown unspecified
 status active current ongoing chronic confirmed verified unverified entered recorded reported documented updated reviewed noted onset start started begin began date dates day days month months year years week weeks time last first end ended resolved
 inactive completed stopped discontinued comment comments note notes source patient provider author clinician physician doctor dr md od os ou np pa rn nurse pharmacy practice clinic hospital
 allergy allergies allergen allergens allergic adverse reaction reactions intolerance hypersensitivity propensity substance substances drug drugs food medication medications medicine medicines environmental alert alerts type category class severity criticality severe moderate mild low high fatal life threatening
 problem problems condition conditions diagnosis diagnoses diagnosed disease diseases disorder disorders finding list history summary name names description code codes coded icd icd9 icd10 snomed rxnorm ndc cm ct concern concerns
 prescription prescriptions prescribed rx sig direction directions instruction instructions dose dosage route frequency quantity qty refill refills dispense dispensed supply form strength unit units taking take takes taken use uses used using instill place put apply inject inhale give given
 tablet tablets tab tabs capsule capsules cap caps pill pills drop drops gtt gtts solution suspension ointment gel cream emulsion ophthalmic ophth oral orally mouth po topical subcutaneous injection spray puff puffs mg mcg g ml l iu meq mmol percent hr hrs hour hours
 once twice three four five six times daily every each morning evening night nightly bedtime noon meals food needed prn qd bid tid qid qhs qam qpm q right left both eye eyes one two half 
 january february march april may june july august september october november december jan feb mar apr jun jul aug sep sept oct nov dec effective authored resolution age available indication indications fill generic substitution allowed
 present absent yes n y oral product details more info additional information see text data section table column row entry entries item items following below above and/or via""".split())
DIRECTION = set("""take takes taking instill place put apply inject inhale give use one two three four five six half a an the drop drops gtt gtts tablet tablets tab tabs capsule capsules cap caps pill pills puff puffs unit units ml mg mcg g in into to on at by of and or with for as
 once twice times daily every each day days morning evening night nightly bedtime noon meals food needed prn po mouth orally oral qd bid tid qid qhs qam qpm q hr hrs hour hours week weeks weekly month monthly od os ou right left both eye eyes affected before after""".split())


class Refused(Exception):
    """Said to the person who chose the file."""


# ---------- words ----------

def clean(x) -> str:
    """Printable, in one normal form, without the signs that turn or hide letters."""
    return "".join(c if c.isprintable() or c == "\n" else " " if c in "\t\u00a0" or unicodedata.category(c) == "Zs" else "" for c in unicodedata.normalize("NFC", str(x)))


def one(x, most=400) -> str:
    x = " ".join(clean(x).split())
    return x if len(x) <= most else x[:most - 1] + "\u2026"


def plain(x) -> str:
    return " ".join(re.sub(r"[^\w%.]+|\.(?!\d)", " ", (x or "").casefold()).split())


def date(x) -> dt.date | None:
    """A whole day, as both standards write it. A year or a month alone is no day."""
    m = re.match(r"(\d{4})-?(\d\d)-?(\d\d)(?!\d-)", x or "")
    try:
        return dt.date(int(m[1]), int(m[2]), int(m[3])) if m else None
    except ValueError:
        return None


def until(x, today: dt.date) -> tuple[bool, bool, str] | None:
    """An end, which may be a year or a month alone: (it is surely over, it may be over, its words). None: no end is named."""
    x = x.strip() if isinstance(x, str) else ""
    if not x:
        return None
    if d := date(x):
        return d < today, d < today, said_day(d)
    m = re.fullmatch(r"(\d{4})(?:-?(0[1-9]|1[0-2]))?", x)
    if not m:
        return False, True, f"written as “{one(x, 30)}”"
    y, mo = int(m[1]), int(m[2] or 12)
    last, first = dt.date(y + mo // 12, mo % 12 + 1, 1) - dt.timedelta(1) if 0 < y < 9999 else dt.date.max, dt.date(max(y, 1), int(m[2] or 1), 1)
    return last < today, first <= today, f"{first:%B} {y}" if m[2] else str(y)


def said_day(d: dt.date) -> str:
    return f"{d:%B} {d.day}, {d.year}"


PLACE = r"(?:eyes?|retina|retinal|cornea|corneal|macula|macular|optic|lens|iris|conjunctiva|vitreous|eyelids?|lids?)"


def eye_of(sites: list[tuple[set[str], list[str]]]) -> str | None:
    """The eye of an entry's body sites, each with its codes and its names. None: none is named. "?": one site whose code and name speak against each other."""
    seen = set()
    for codes, words in sites:
        code = {"OD" for c in codes if c == RIGHT} | {"OS" for c in codes if c == LEFT}
        said = set()
        for w in map(plain, words):
            both = re.search(rf"\b(?:both|bilateral|each)\b.*\b{PLACE}\b|\b{PLACE}\b.*\b(?:both|bilateral)\b|\bou\b", w)
            said |= {"OD", "OS"} if both else {e for e, n in (("OD", "right"), ("OS", "left")) if re.search(rf"\b{n}\b.*\b{PLACE}\b|\b{PLACE}\b.*\b{n}\b", w)}
        if code and said and code != said:
            return "?"
        seen |= code | said
    return "OU" if len(seen) == 2 else next(iter(seen), None)


def eye_in(x: str) -> str | None:
    """The eye that free words name, or None. "OD" counts in capitals only; it may still be "once a day", so this only raises a question."""
    seen = set()
    for m in re.finditer(r"\b(O\.?[DSU])\b\.?|\b(right|left|both|bilateral|each|[Rr]\.?|[Ll]\.?) (?:eyes?|eyelids?)\b|\b(bilateral)\b", x):
        w = (m[1] or m[2] or m[3]).replace(".", "").lower()
        seen |= {"od": {"OD"}, "os": {"OS"}, "right": {"OD"}, "r": {"OD"}, "left": {"OS"}, "l": {"OS"}}.get(w, {"OD", "OS"})
    return "OU" if len(seen) == 2 else next(iter(seen), None)


def against(x: str, rx=AGAINST) -> str | None:
    m = rx.search(NOT_FILLED.sub(" ", x))
    return m and m[0].strip()


def nothing_known(x: str) -> bool:
    return bool(NOTHING_KNOWN.fullmatch(plain(x)))


class Found:
    """What one file holds."""

    def __init__(self, form):
        self.form, self.source, self.made, self.title = form, None, None, None
        self.who, self.odd = {}, []
        self.lists = {"allergies": [], "medications": [], "problems": []}
        self.not_so = []      # the names in `denied`
        self.none, self.denied, self.quoted, self.left = {}, [], {"allergies": [], "medications": [], "problems": []}, []
        self.lines = []       # [("h" | "p", words)]: the pages

    def add(self, kind, what, state, why=None, refs=(), notes="", number=None, **more):
        """what: every name the entry has. The first is the one that is shown; another name that says something else stands beside it. refs: the IDs of the words it stands for; notes: what else is written beside it."""
        names = list({plain(n): n for n in (one(w, 200) for w in what) if plain(n)}.values())
        names.sort(key=lambda n: bool(NO_NAME.fullmatch(plain(n))))
        if any(nothing_known(n) for n in names[:1]) and kind != "medications" or kind == "medications" and names and nothing_known(names[0]):
            if state != "over":
                self.none[kind] = names[0]
            return
        if names and re.fullmatch(r"no information(?: (?:about|on|available).*)?", plain(names[0])):
            return
        if not names:
            names, state, why = ["an entry without a name" + (f" (code {one(number, 30)})" if number else "")], "unsure" if state != "over" else state, "the file gives it no name"
        if NO_NAME.fullmatch(plain(names[0])) and state == "now":
            state, why = "unsure", "the file gives it no real name"
        also = [n for n in names[1:] if plain(n) not in plain(names[0]) and plain(names[0]) not in plain(n) and not NO_NAME.fullmatch(plain(n)) and not (more.get("how") and plain(n) in plain(more["how"]))]
        if more.get("eye") == "?":
            more["eye"] = None
            if state != "over":
                state, why = "unsure", why or "its code names another eye than its words"
        if state == "now" and (m := against("; ".join(n for n in names if not NO_NAME.fullmatch(plain(n)))) or against(notes) or against(more.get("how") or "", AGAINST_HOW)):
            state, why = "unsure", f"its own words there say “{m}”" + (f": {one(notes, 160)}" if notes and not against("; ".join(names)) else "")
        item = {"what": names[0], "also": also[:3], "state": state, "why": why, **more}
        twin = next((i for i in self.lists[kind] if {k: v for k, v in i.items() if k != "refs"} == item and (not refs or not i["refs"] or i["refs"] == set(refs))), None)      # two rows may say more than their two entries
        if twin:
            twin["refs"] |= set(refs)
        else:
            self.lists[kind].append({**item, "refs": set(refs)})
        if len(self.lists[kind]) > MOST_ITEMS:
            raise Refused(f"this file holds more than {MOST_ITEMS} {kind}, which is no record of one patient")

    def unsure(self, x: str):
        if x not in self.odd:
            self.odd.append(x)

    def leave(self, x: str):
        if x not in self.left:
            self.left.append(x)


# ---------- C-CDA ----------

class Node:
    __slots__ = ("tag", "attrs", "inside")

    def __init__(self, tag, attrs):
        self.tag, self.attrs, self.inside = tag, attrs, []      # inside: words and nodes, in their order

    def kids(self, tag=None):
        return [x for x in self.inside if isinstance(x, Node) and (tag is None or x.tag == tag)]

    def at(self, path):
        """The first node on this path, or None."""
        found = [self]
        for tag in path.split("/"):
            found = [k for n in found for k in n.kids(tag)]
        return found[0] if found else None

    def all(self, tag):
        for k in self.kids():
            if k.tag == tag:
                yield k
            yield from k.all(tag)

    def get(self, name, path=None):
        n = self.at(path) if path else self
        return n.attrs.get(name) if n else None


def tree(data: bytes) -> Node:
    top, open_, count = None, [], 0

    def begin(tag, attrs):
        nonlocal top, count
        count += 1
        if count > MOST_NODES or len(open_) >= MOST_DEPTH:
            raise Refused("this file is larger or deeper than any record of one patient")
        uri, _, name = tag.rpartition(" ")
        n = Node(name if uri in (V3, XHTML) else tag, attrs)
        if open_:
            open_[-1].inside.append(n)
        else:
            top = n
        open_.append(n)

    def no(*_):
        raise Refused("this file holds a document type or an entity, which no record needs, so it was not read")

    p = expat.ParserCreate(namespace_separator=" ")
    p.buffer_text = True
    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = begin, lambda _: open_.pop(), lambda s: open_[-1].inside.append(s)
    p.StartDoctypeDeclHandler = p.EntityDeclHandler = no
    try:
        p.Parse(data, True)
    except (expat.ExpatError, ValueError, LookupError):
        raise Refused("this file is damaged or incomplete") from None
    return top


BLOCK = {"paragraph", "p", "list", "ul", "ol", "table", "item", "li", "caption", "div", "tr", "br", "section", "h1", "h2", "h3", "h4", "h5", "h6", "dt", "dd", "title"}


def words(n: Node | None) -> str:
    """All words of a node. What its own file marks as deleted says so."""
    if n is None:
        return ""
    if n.tag in ("renderMultiMedia", "img"):
        return " [picture] "
    out = "".join(x if isinstance(x, str) else ("\n" + words(x) + "\n" if x.tag in BLOCK else " " + words(x) + " | " if x.tag in ("td", "th") else words(x)) for x in n.inside)
    return f" [taken out there: {' '.join(out.split())}] " if n.attrs.get("revised") == "delete" and out.strip() else out


def tidy(x: str) -> str:
    return re.sub(r"(?:\s*\|)+\s*$", "", re.sub(r"\|\s*(?=\|)", "", one(x, 4000)))


def laid_out(text: Node | None) -> list[tuple[str, str, set[str], list | None]]:
    """A section's words as lines: [(kind, words, the IDs in it, the cells of a table whose columns have names: [(column, words)])]. kind: "h" heading, "p", "row" (of a list or a table)."""
    out = []

    def ids(n):
        return {n.attrs[k] for k in ("ID", "id") if k in n.attrs}.union(*(ids(k) for k in n.kids()))

    def put(kind, x, i, cells=None):
        if x := tidy(x):
            out.append((kind, x, i, cells))

    def table(t):
        rows = [r for r in t.all("tr") if not any(r in k.all("tr") for c in t.all("td") for k in c.all("table"))]
        plain_table = not any(c.attrs.get("colspan", "1") != "1" or c.attrs.get("rowspan", "1") != "1" for r in rows for c in r.kids())
        head = []
        for r in rows:
            cells = [c for c in r.kids() if c.tag in ("td", "th")]
            said = [tidy(words(c)) for c in cells]
            if cells and all(c.tag == "th" for c in cells):
                head = said
                continue
            labelled = plain_table and len(head) == len(said)
            put("row", " \u00b7 ".join(f"{h}: {s}" if h and labelled else s for h, s in zip(head if labelled else said, said) if s), ids(r), [(h, s) for h, s in zip(head, said) if s] if labelled and any(head) else None)
        if head and not any(k[0] == "row" for k in out[-len(rows):]):
            put("p", " | ".join(head), set())

    def go(n):
        loose, mine = [], set()

        def flush():
            put("p", "".join(loose), ids(n) if not n.kids() else set(mine))
            loose.clear()
            mine.clear()
        for x in n.inside:
            if isinstance(x, str) or x.tag not in BLOCK:
                loose.append(x if isinstance(x, str) else words(Node("x", {}) if x.tag in ("colgroup", "col", "style", "script") else x))
                if isinstance(x, Node):
                    mine |= ids(x)
                continue
            flush()
            if x.tag == "table":
                for c in x.kids("caption"):
                    put("h", words(c), ids(c))
                table(x)
            elif x.tag in ("item", "li") and not any(k.tag in ("list", "ul", "ol", "table") for k in x.kids()):
                put("row", words(x), ids(x))
            elif x.tag in ("caption", "h1", "h2", "h3", "h4", "h5", "h6", "title"):
                put("h", words(x), ids(x))
            elif x.tag in ("paragraph", "p", "dt", "dd") and not any(k.tag in BLOCK - {"br"} for k in x.kids()):
                only = [k for k in x.inside if not isinstance(k, str) or k.strip()]
                bold = len(only) == 1 and isinstance(only[0], Node) and (only[0].tag in ("b", "strong") or only[0].attrs.get("styleCode") == "Bold")
                put("h" if bold else "p", words(x), ids(x))
            elif x.tag != "br":
                go(x)
        flush()
    if text is not None:
        go(text)
    return out


class Cda:
    def __init__(self, top: Node, today: dt.date | None = None):
        self.f, self.top, self.today = Found("C-CDA"), top, today or dt.date.today()
        self.person()
        self.f.made = str(d) if (d := date(top.get("value", "effectiveTime"))) else None
        self.f.title = one(words(top.at("title")), 120) or None
        self.f.source = one(words(top.at("custodian/assignedCustodian/representedCustodianOrganization/name")) or words(top.at("author/assignedAuthor/representedOrganization/name")), 120) or None
        body = top.at("component/structuredBody")
        if body is None:
            raise Refused("this file only wraps another document (a PDF or a letter). Save that document by itself and add it here" if top.at("component/nonXMLBody") else "this file holds no record: it has no sections")
        for c in body.kids("component"):
            for s in c.kids("section"):
                self.section(s)

    # --- who ---
    def person(self):
        f, t = self.f, self.top.kids("recordTarget")
        roles = [r for x in t for r in x.kids("patientRole")]
        if len(t) > 1 or len(roles) > 1:
            raise Refused("this file holds the records of more than one patient")
        p = roles[0].at("patient") if roles else None
        names = [n for x in (p.kids("name") if p else []) if (n := self.name(x))]
        if not names:
            raise Refused("this file does not say whose record it is")
        birth = p.get("value", "birthTime")
        tel = next((x.get("value") for x in roles[0].kids("telecom") if (x.get("value") or "").lower().startswith(("tel:", "+", "(")) or re.fullmatch(r"[\d() .-]{7,}", x.get("value") or "")), None)
        f.who = {"first_name": names[0][0], "last_name": names[0][1], "former": names[1:], "dob": str(d) if (d := date(birth)) else None, "sex": p.get("code", "administrativeGenderCode"), "phone": one(re.sub(r"^tel:", "", tel or ""), 40) or None}
        if (p.get("value", SDTC + "deceasedInd") or "").lower() in ("true", "1") or p.at(SDTC + "deceasedTime"):
            f.unsure("It says that this patient has died")

    def name(self, n: Node):
        given, family = (" ".join(one(words(x), 80) for x in n.kids(k) if "nullFlavor" not in x.attrs and words(x).strip()) for k in ("given", "family"))
        if not given and not family and len(all_ := one(words(n), 160).split()) > 1:
            self.f.unsure("The patient's name is written in one piece there")
            given, family = " ".join(all_[:-1]), all_[-1]
        return (given, family) if given and family else None

    # --- sections ---
    def section(self, s: Node, level=0):
        f, code = self.f, s.at("code")
        title = one(words(s.at("title")), 120) or one(code and code.get("displayName") or "Section without a title", 120)
        kind = LISTS.get(code.get("code") if code else None) or next((TEMPLATES[t.get("root")] for t in s.kids("templateId") if t.get("root") in TEMPLATES), None)
        aside = not kind and ASIDE.get(code.get("code") if code else None)
        text = laid_out(s.at("text"))
        if s.attrs.get("negationInd") == "true":
            f.unsure(f"The section “{title}” is marked as not true there")
        f.lines.append(("h", title))
        f.lines += [("h" if k == "h" else "p", x) for k, x, *_ in text] or [("p", "No words stand in this section.")]
        entries, self.near = s.kids("entry"), text
        if any(True for _ in s.all("observationMedia")):
            f.leave(f"a picture or attachment in “{title}”")
        if kind:
            before = len(f.lists["problems" if kind == "past" else kind])
            for e in entries:
                self.entry(e, kind)
            compare(f, kind, text, f.lists["problems" if kind == "past" else kind][before:])
        elif aside:      # a visit's diagnoses, the medicines on leaving a hospital: they count, and nobody has said that they are so now
            before = len(f.lists[aside])
            for e in entries:
                for x in e.all("substanceAdministration") if aside == "medications" else e.all("observation"):
                    if aside == "medications" and x.at("consumable/manufacturedProduct") is not None and not any(t.get("root") == "2.16.840.1.113883.10.20.22.4.147" for t in x.kids("templateId")):
                        self.medicine(x)
                    elif aside == "problems" and any(t.get("root") == "2.16.840.1.113883.10.20.22.4.4" for t in x.kids("templateId")):
                        self.observation(None, x, "problems")
            for i in f.lists[aside][before:]:
                if i["state"] != "over" and not i["why"]:
                    i["state"], i["why"] = "unsure", f"it stands under “{title}” there"
            f.lists[aside][before:] = [i for i in f.lists[aside][before:] if not any(plain(i["what"]) == plain(o["what"]) and i.get("eye") == o.get("eye") and o["state"] != "over" for o in f.lists[aside][:before])]
            if text and len(f.lists[aside]) == before and (code.get("code") not in ("46240-8", "51848-0") or re.search("diagnos", " ".join(x for _, x, *_ in text), re.I)) and not all(EMPTY.fullmatch(plain(x)) or nothing_known(x) for k, x, *_ in text if k != "h"):
                f.leave(f"what “{title}” says about {'medicines' if aside == 'medications' else 'diagnoses'} (read its page)")
        elif entries and not text:
            f.leave(f"coded entries in “{title}” that no words stand for")
        for c in s.kids("component"):
            for x in c.kids("section"):
                self.section(x, level + 1)

    def refer(self, n: Node | None, name=False) -> str:
        """The words a reference points at, in the same section. Two places with one ID are no place. name: of a whole row, only what its column of names says, or its first cell."""
        if n is None or not (r := (n.get("value") or "").lstrip("#")):
            return ""
        hits, exact = [x for x in self.near if r in x[2]], self._by_id(self.top, r)
        if len(hits) != 1 or len(exact) != 1:
            return ""
        said = tidy(words(exact[0]))
        if not name or " | " not in said:
            return said
        return next((w for h, w in hits[0][3] or [] if NAMING.search(h) and not REMARK.search(h)), None) or next((w for w in said.split(" | ") if not re.fullmatch(r"[\d/ .:-]*", w)), "")

    def _by_id(self, n, r):
        if not hasattr(self, "ids"):
            self.ids, todo = {}, [n]
            while todo:
                x = todo.pop()
                for k in ("ID", "id"):
                    if k in x.attrs:
                        self.ids.setdefault(x.attrs[k], []).append(x)
                todo += x.kids()
        return self.ids.get(r, [])

    def names(self, cd: Node | None) -> list[str]:
        """What a code is called: in the other practice's words, and by its official name."""
        if cd is None:
            return []
        o = cd.at("originalText")
        own = tidy(words(o)) or self.refer(o.at("reference"), True) if o else ""
        official = one(cd.get("displayName") or "", 200)
        # words behind a reference may be a whole row, or the wrong cell: the official name goes first
        out = [official, own] if official and (plain(official) in plain(own) or not words(o).strip()) else [own, official]
        out = [x for x in out if x]
        return out or [w for t in cd.kids("translation") if (w := one(t.get("displayName") or words(t.at("originalText")), 200))][:1]

    @staticmethod
    def icd(*cds) -> list[str]:
        return list(dict.fromkeys(c.get("code").strip().upper() for cd in cds if cd for c in (cd, *cd.kids("translation")) if c.get("codeSystem") == ICD10[0] and c.get("code")))

    def sites(self, n: Node) -> str | None:
        out = []
        for x in (x for k in ("targetSiteCode", "approachSiteCode") for x in n.kids(k)):
            half = [v for q in x.kids("qualifier") for v in q.kids("value")]
            side = " ".join(one(v.get("displayName") or {"24028007": "right", "7771000": "left", "51440002": "both"}.get(v.get("code"), ""), 60) for v in half)
            names = self.names(x) or (["eye"] if x.get("code") in ("81745001", "244486005") else [])
            out.append(({x.get("code"), *(v.get("code") for v in half)}, [f"{w} {side}" for w in names]))
        return eye_of(out)

    def times(self, n: Node | None) -> tuple[tuple[bool, bool, str] | None, bool]:
        """(the end as until() reads it, an end is named without a day)"""
        hidden = False
        for t in n.kids("effectiveTime") if n else []:
            if (h := t.at("high")) is not None:
                if end := until(h.get("value"), self.today):
                    return end, False
                hidden = hidden or h.get("nullFlavor") in ("UNK", "ASKU", "NAV")
        return None, hidden

    def status_of(self, o: Node) -> str | None:
        """An older document says "active" in an observation of its own."""
        for r in o.kids("entryRelationship"):
            s = r.at("observation")
            if s and s.get("code", "code") in ("33999-4", "11323-3") and (v := s.at("value")):
                c, w = v.get("code"), plain(" ".join(self.names(v)))
                return "now" if c in ACTIVE or w in ("active", "chronic", "recurrent") else "over" if c in INACTIVE or w in ("inactive", "resolved") else "unsure"
        return None

    def state(self, act: Node | None, o: Node) -> tuple[str, str | None]:
        end, hidden = self.times(o)
        past, maybe, status = bool(end and end[0]), bool(end and end[1]), (act.get("code", "statusCode") if act else None) or ""
        said = self.status_of(o)
        ended = f"its end is {end[2]}" if end else "no day of its end is known"
        if said == "now":
            return ("unsure", f"called active there, and {ended}") if maybe else ("now", None)
        if said == "over":
            return ("unsure", "called over in one place there and active in another") if status == "active" and not past else ("over", ended)
        if said:
            return "unsure", "the file does not plainly say whether it is active"
        if status == "active":
            return ("unsure", f"open there, and {ended}") if maybe else ("now", None)
        if status in ("completed", "aborted", "cancelled", "obsolete") and (maybe or end and end[2] == said_day(self.today) or hidden):
            return "over", ended
        return ("over", ended) if past else ("unsure", "the file does not plainly say whether it is active")

    def other_person(self, n: Node) -> bool:
        return any(True for _ in n.all("subject"))

    def entry(self, e: Node, kind: str):
        f = self.f
        for x in e.kids():
            if x.tag in ("act", "observation", "substanceAdministration", "organizer") and self.other_person(x):
                f.denied.append(f"{tidy(words(x.at('text'))) or 'An entry'} in the list of {kind} is about somebody else there")
            elif x.tag == "act":
                for r in x.kids("entryRelationship"):
                    for o in r.kids("observation"):
                        self.observation(x, o, kind)
            elif x.tag == "observation":
                self.observation(None, x, kind)
            elif x.tag == "organizer":
                for c in x.kids("component"):
                    for o in c.kids("observation"):
                        self.observation(x, o, kind)
            elif x.tag == "substanceAdministration" and kind == "medications":
                self.medicine(x)
            elif x.tag not in ("templateId",):
                f.leave(f"a coded entry ({x.tag}) in the list of {kind}")

    @staticmethod
    def refs(act, o: Node) -> set[str]:
        """The words an entry says itself that it stands for."""
        alone = act is not None and sum(1 for r in act.kids("entryRelationship") for _ in r.kids("observation")) == 1
        found = [*(act if alone else o).all("reference"), *([r] if act is not None and (r := act.at("text/reference")) is not None else [])]
        return {v[1:] for r in found if (v := r.get("value") or "").startswith("#")}

    def observation(self, act, o: Node, kind: str):
        f, no = self.f, o.get("negationInd") == "true"
        past = kind == "past"
        kind = "problems" if past else kind
        if o.get("code", "code") in BESIDE or any(t.get("root") in BESIDE for t in o.kids("templateId")):
            return None      # how bad, or how things stand: it belongs to the entry beside it
        if kind == "medications":
            return f.leave("a coded entry (observation) in the list of medications")
        (state, why), refs = self.state(act, o), self.refs(act, o)
        if o.get("code", "statusCode") in ("aborted", "cancelled", "nullified") or act and act.get("code", "statusCode") == "nullified":
            return f.denied.append(f"{'; '.join(self.names(o.at('value'))) or 'An entry'}: taken back there")
        value = o.at("value")
        if kind == "allergies":
            things = [q for p in o.kids("participant") for r in p.kids("participantRole") for q in r.kids("playingEntity")]
            what = [w for q in things for w in (*self.names(q.at("code")), one(words(q.at("name")), 200)) if w]
            sort = [re.sub(r"^allergy to (?=\w)|(?<=\w) allergy$", "", w, flags=re.I) for w in self.names(value) if set(plain(w).split()) - GENERIC]      # "Penicillin allergy" names a thing, "Drug allergy" only a sort
            own = self.refer(o.at("text/reference"), True) or tidy(words(o.at("text"))) or (self.refer(act.at("text/reference"), True) if act else "")
            what = what or sort or ([own] if own and len(own) <= 200 else [])
            if no:
                if what and not nothing_known(what[0]):
                    f.not_so += what
                    f.denied.append(f"No allergy to {what[0]}, it says")
                elif state != "over":
                    kinds = plain(" ".join(self.names(value)))
                    f.none[kind] = "No known " + ("food " if "food" in kinds else "drug " if re.search("drug|medic", kinds) else "") + "allergies"
                return
            reactions, severe = self.reactions(o)
            return f.add(kind, what, state, why, refs, how="; ".join(reactions)[:200], severity=severe, number=next((c.get("code") for q in things if (c := q.at("code")) and c.get("code")), None))
        if value is not None and value.get(TYPE, None) and not value.get(TYPE).endswith(("CD", "CE", "CV")):
            return f.add(kind, [self.refer(value.at("reference"), True) or tidy(words(value))], "over" if state == "over" else "unsure", "written in an unusual way there", refs, eye=None, code=None)
        own = self.refer(o.at("text/reference"), True) or tidy(words(o.at("text")))
        what, codes = self.names(value) or ([own] if own and len(own) <= 200 else []), self.icd(value)
        if no:
            if nothing_known(what[0]) if what else not codes:
                return None
            if not what or re.fullmatch(r"(?:problem|disease|disorder|condition)s?", plain(what[0])):
                f.none[kind] = "No known problems"
                return None
            f.not_so += what
            return f.denied.append(f"Not so, it says: {what[0]}")
        if past and state == "now":
            state, why = "unsure", "it stands under past illnesses there"
        f.add(kind, what or codes, "unsure" if len(codes) > 1 and state == "now" else state, "the file gives it more than one diagnosis code" if len(codes) > 1 and state == "now" else why, refs, eye=self.sites(o), code=codes[0] if len(codes) == 1 else None, number=value.get("code") if value is not None else None)

    def reactions(self, o: Node):
        out, severe = [], None
        for r in o.kids("entryRelationship"):
            x = r.at("observation")
            if x is None:
                continue
            if r.get("typeCode") == "MFST" and x.get("negationInd") != "true":
                out += (self.names(x.at("value")) or [tidy(words(x.at("text")))])[:1]
                severe = severe or self.reactions(x)[1]
            elif x.get("code", "code") == "SEV":
                w = plain(" ".join(self.names(x.at("value"))))
                severe = {"255604002": "mild", "6736007": "moderate", "24484000": "severe"}.get(x.get("code", "value")) or next((s for s in ("severe", "moderate", "mild") if s in w.split()), None)
        return [x for x in out if x], severe

    def medicine(self, x: Node):
        f, product = self.f, x.at("consumable/manufacturedProduct")
        material = product and (product.at("manufacturedMaterial") or product.at("manufacturedLabeledDrug"))
        what = [*self.names(material.at("code") if material else None), one(words(material.at("name")) if material else "", 200)]
        real = lambda ws: [w for w in ws if w and not {t for t in plain(w).split() if not re.search(r"\d", t)} <= DIRECTION]      # noqa: E731   # "1 tab BID" is no name
        row = next((w for r in self.refs(None, x) for k in self.near if r in k[2] for h, w in k[3] or [] if NAMING.search(h) and not REMARK.search(h)), "")
        what = real(what) or real([tidy(words(x.at("text"))), self.refer(x.at("text/reference"), True)][:2])[:1] or real([row])
        if x.get("negationInd") == "true":
            if what and not nothing_known(what[0]):
                f.not_so += what
                f.denied.append(f"Not taken, it says: {what[0]}")
            else:
                f.none["medications"] = "No medicines"
            return
        status, (end, _) = x.get("code", "statusCode") or "", self.times(x)
        past = bool(end and end[1])
        said = self.status_of(x)
        if status in ("aborted", "cancelled", "nullified", "obsolete") or said == "over" or status == "completed" and end and (past or end[2] == said_day(self.today)):
            state, why = "over", f"its end is {end[2]}" if end else "stopped there"
        elif status == "active" and not past or said == "now" and not past:
            state, why = "now", None
        else:
            state, why = "unsure", f"its end is {end[2]}" if past else "on hold there" if status in ("suspended", "held") else "the file does not plainly say whether it is still taken"
        if state == "now" and x.get("moodCode") not in ("EVN", "INT"):
            state, why = "unsure", "the file does not say that it was given or prescribed"
        f.add("medications", what, state, why, self.refs(None, x), how=self.directions(x), eye=self.sites(x), code=None, number=material.get("code", "code") if material else None)

    def directions(self, x: Node) -> str:
        """The free words when there are any, else what the coded directions plainly say."""
        for r in x.kids("entryRelationship"):
            for s in r.kids():
                if s.get("code", "code") == "76662-6" or any(t.get("root") in ("2.16.840.1.113883.10.20.22.4.147", "2.16.840.1.113883.10.20.22.4.20") for t in s.kids("templateId")):
                    if w := tidy(words(s.at("text"))) or self.refer(s.at("text/reference")):
                        return w[:300]
        out, dose = [], x.at("doseQuantity")
        if dose is not None and dose.get("value"):
            out.append(f"{one(dose.get('value'), 20)} {one(dose.get('unit') or '', 30) if dose.get('unit') != '1' else ''}".strip())
        if (route := x.at("routeCode")) is not None:
            out += self.names(route)[:1]
        for t in x.kids("effectiveTime"):
            if (p := t.at("period")) is not None and p.get("value"):
                unit = {"h": "hours", "d": "days", "wk": "weeks", "mo": "months", "min": "minutes"}.get(p.get("unit"), one(p.get("unit") or "", 20))
                out.append(f"every {one(p.get('value'), 20)} {unit}" + (" (not exactly)" if t.get("institutionSpecified") == "true" else ""))
            elif t.get(TYPE, None) and t.get(TYPE).endswith("EIVL_TS"):
                out.append(f"at {one(t.get('code', 'event') or 'a time the file names by a code', 30)}")
        if x.at("precondition") is not None:
            out.append("as needed" + (f" ({w})" if (w := tidy(words(x.at("precondition/criterion/text"))) or "; ".join(self.names(x.at("precondition/criterion/value"))[:1])) else ""))
        return ", ".join(x for x in out if x)[:300]


def _same(w: str) -> str:
    return w[:-1] if len(w) > 4 and w.endswith("s") else w


def talk_of(cells, x: str) -> str:
    return " \u00b7 ".join(w for h, w in cells if not DIRECTING.search(h) and not REACTING.search(h)) if cells else x


def compare(f: Found, kind, text, mine: list[dict]):
    """The words of a list beside its entries (mine). Every word of a line must belong to an entry it stands for, or be one of the words that stand in any list: else the line is quoted, or, when the line is surely that
    entry's own, its fuller name is put beside the entry's. An entry whose own line speaks against it, or names another eye, is unsure."""
    kind = "problems" if kind == "past" else kind
    named = {id(i): [n for n in map(plain, (i["what"], *i["also"])) if n and not n.startswith("an entry without a name")] for i in mine}
    wanted = [(n, i) for i in mine for n in named[id(i)]]
    denied, no_words, heading = [plain(d) for d in f.denied], [n for n in map(plain, f.not_so) if n], ""
    for k, x, ids, cells in text:
        p = plain(x)
        if EMPTY.fullmatch(p):
            continue
        if nothing_known(x):
            if not mine and k != "h":
                f.none.setdefault(kind, x[:120])
            continue
        own = [i for i in mine if i["refs"] & ids]
        hits = own or [i for n, i in wanted if n in p]
        values = " \u00b7 ".join(w for _, w in cells) if cells else x
        side = eye_in(values)
        if not own and side and any(i.get("eye") == side for i in hits):      # the line of the other eye
            hits = [i for i in hits if i.get("eye") == side]
        for i in hits:
            if i["state"] == "over" and own and re.search(r"(?<!in)(?<!not )\b(?:still )?active\b", talk_of(cells, x), re.I) and not against(talk_of(cells, x)):
                i["state"], i["why"] = "unsure", f"its code says that it is over, the words there say “active”: {one(x, 160)}"
            if i["state"] != "now" or not own and any(o["state"] != "now" and named[id(o)][:1] == named[id(i)][:1] for o in mine):
                continue
            how = [w for h, w in cells or [] if DIRECTING.search(h) or REACTING.search(h)] or [i.get("how") or ""]      # "stop if it burns" in directions ends nothing
            talk = " \u00b7 ".join(w for h, w in cells if w not in how) if cells else values.replace(how[0], " ") if how[0] else values
            if m := against(f"{heading}; {talk}") or against("; ".join(how), AGAINST_HOW):
                i["state"], i["why"] = "unsure", f"the words there say “{m}”: {one(x, 160)}"
            elif kind != "allergies" and side and side != (i.get("eye") or eye_in(f"{i['what']}; {i.get('how') or ''}")):
                i["state"], i["why"] = "unsure", f"the words there name {'another' if i.get('eye') else 'an'} eye: {one(x, 160)}"
        if len(own) == 1 and cells and kind != "problems" and not own[0].get("how"):
            own[0]["how"] = one("; ".join(w for h, w in cells if (DIRECTING if kind == "medications" else REACTING).search(h) and not EMPTY.fullmatch(plain(w))), 200)
        if k == "h":
            heading = x
        # which words has nobody accounted for?
        names = [w for h, w in cells or [] if NAMING.search(h) and not REMARK.search(h)]
        parts = [*names, *(w for h, w in cells if REMARK.search(h))] if names else [values]
        known = ORDINARY | {_same(t) for i in hits for t in plain(" ".join((*named[id(i)], i.get("how") or "", i.get("severity") or "", i.get("code") or ""))).split()}
        for n in no_words:
            if n in p:
                known |= {_same(t) for t in n.split()} | NOT_SO
        if hits:
            known |= {t for m in AGAINST.finditer(values) for t in plain(m[0]).split()}
        rest = [w for w in parts if not NO_NAME.fullmatch(plain(w)) and any(_same(t) not in known and t not in known and (len(t) > 1 and not re.search(r"\d", t) or re.fullmatch(r"[a-z]\d\d(\.\w{1,4})?", t)) for t in plain(w).split())]
        if not rest or p in " ; ".join(denied) and p:
            continue
        sure = len(own) == 1 and named[id(own[0])] and len(rest) == 1 and len(rest[0]) <= 120 and (rest[0] in names or not cells) and not re.search(r"[,;/|\u00b7]|\band\b", rest[0]) and len(own[0]["also"]) < 3
        if sure:
            own[0]["also"].append(one(rest[0], 120))
        elif (q := one(x, 300)) not in f.quoted[kind]:
            f.quoted[kind].append(q)


# ---------- FHIR ----------

QUIET = {"Patient", "Composition", "Organization", "Practitioner", "PractitionerRole", "Location", "Provenance", "List", "AuditEvent", "OperationOutcome", "RelatedPerson", "Medication"}
SKIP = {"resourceType", "id", "meta", "implicitRules", "language", "text", "contained", "extension", "modifierExtension", "identifier", "subject", "patient", "url", "system", "reference", "data", "code:code", "profile", "fullUrl"}


def no_twins(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise Refused("this file says something twice in one place, so nobody can know which is meant")
    return out


class Fhir:
    def __init__(self, b: dict, today: dt.date | None = None):
        self.f, self.today = Found("FHIR"), today or dt.date.today()
        entries = b.get("entry") or []
        if not isinstance(entries, list) or len(entries) > MOST_ENTRIES:
            raise Refused("this file is larger than any record of one patient")
        self.all, self.where = [], {}
        for e in entries:
            r = e.get("resource") if isinstance(e, dict) else None
            if not isinstance(r, dict):
                self.f.leave("an entry that holds nothing readable")
                continue
            if r.get("resourceType") == "Bundle":
                raise Refused("this file holds several records, one in the other. Unpack them and add them one by one")
            self.all.append(r)
            for key in {e.get("fullUrl"), f"{r.get('resourceType')}/{r.get('id')}" if r.get("id") else None} - {None}:
                self.where.setdefault(key, []).append(r)
        people = [r for r in self.all if r.get("resourceType") == "Patient"]
        if len(people) != 1:
            raise Refused("this file holds the records of more than one patient" if people else "this file does not say whose record it is")
        self.patient = people[0]
        self.person()
        c = next((r for r in self.all if r.get("resourceType") == "Composition"), {})
        org = self.find(c.get("custodian")) or next((x for a in self.seq(c.get("author")) if (x := self.find(a)) and x.get("resourceType") == "Organization"), None) or next((r for r in self.all if r.get("resourceType") == "Organization"), {})
        said = next((x["display"] for x in (c.get("custodian"), *self.seq(c.get("author"))) if isinstance(x, dict) and isinstance(x.get("display"), str)), "")
        self.f.source, self.f.title = one(org.get("name") or said, 120) or None, one(c.get("title") or "", 120) or None
        self.f.made = str(d) if (d := date(c.get("date") or b.get("timestamp"))) else None
        self.mine(c)
        for r in self.all:
            self.resource(r)
        for s in self.seq(c.get("section")):
            self.section(s)
        self.f.lines += self.listing
        for r in self.all:
            if self.odd_rules(r) and r.get("resourceType") in QUIET - {"List"}:
                self.f.unsure("It holds a mark that changes its meaning and that is not known here")

    @staticmethod
    def seq(x) -> list:
        return [y for y in x if isinstance(y, dict)] if isinstance(x, list) else [x] if isinstance(x, dict) else []

    def find(self, ref, inside=None) -> dict | None:
        r = ref.get("reference") if isinstance(ref, dict) else None
        if not isinstance(r, str):
            return None
        if r.startswith("#"):
            return next((x for x in self.seq((inside or {}).get("contained")) if x.get("id") == r[1:]), None)
        hits = self.where.get(r) or self.where.get("/".join(r.split("/_history/")[0].split("/")[-2:])) or []
        return hits[0] if len(hits) == 1 else None

    def mine(self, r: dict) -> bool:
        """Is this entry about the one patient? One of somebody else refuses the whole file."""
        ref = r.get("subject") or r.get("patient")
        if not isinstance(ref, dict) or not (ref.get("reference") or ref.get("identifier") or ref.get("display")):
            return False
        if ref.get("reference") and self.find(ref, r) is not self.patient:
            raise Refused("this file holds entries of somebody else than the patient it names")
        return bool(ref.get("reference"))

    def person(self):
        p, f = self.patient, self.f
        names = []
        for n in sorted(self.seq(p.get("name")), key=lambda n: ("official", "usual", None, "").index(n.get("use")) if n.get("use") in ("official", "usual", None, "") else 9):
            given, family = " ".join(one(g, 80) for g in n.get("given") or [] if isinstance(g, str)), one(n.get("family") or "", 80)
            if not (given and family) and len(w := one(n.get("text") or "", 160).split()) > 1:
                f.unsure("The patient's name is written in one piece there")
                given, family = " ".join(w[:-1]), w[-1]
            if given and family and (given, family) not in names:
                names.append((given, family))
        if not names:
            raise Refused("this file does not say whose record it is")
        birth = p.get("birthDate")
        f.who = {"first_name": names[0][0], "last_name": names[0][1], "former": names[1:], "dob": str(d) if isinstance(birth, str) and (d := date(birth)) else None, "sex": {"male": "M", "female": "F"}.get(p.get("gender")),
                 "phone": next((one(t.get("value") or "", 40) for t in self.seq(p.get("telecom")) if t.get("system") == "phone" and t.get("value")), None)}
        if p.get("deceasedBoolean") is True or p.get("deceasedDateTime"):
            f.unsure("It says that this patient has died")
        if p.get("active") is False:
            f.unsure("It calls this patient's entry there not in use")
        if any(x.get("type") in ("replaced-by", "refer") for x in self.seq(p.get("link"))):
            f.unsure("It says that another entry there stands for this patient")

    # --- words of values ---
    def concept(self, c) -> list[str]:
        if not isinstance(c, dict):
            return []
        names = [x.get("display") for x in self.seq(c.get("coding")) if isinstance(x.get("display"), str)]
        return [one(x, 200) for x in (c.get("text"), *names[:2]) if isinstance(x, str) and x.strip()]

    def codes(self, c, system) -> list[str]:
        return list(dict.fromkeys(one(x["code"], 40) for x in self.seq((c or {}).get("coding") if isinstance(c, dict) else None) if x.get("system") == system and x.get("code")))

    def sites(self, x) -> str | None:
        s = self.seq(x)
        return eye_of([(set(self.codes(y, "http://snomed.info/sct")), self.concept(y)) for y in s])

    @staticmethod
    def odd_rules(r: dict) -> bool:
        """A mark that may turn the meaning round ("not", "of a relative"): FHIR forbids to read on as if it were not there."""
        def deep(x, n=0):
            return n < 40 and (isinstance(x, dict) and (bool(x.get("modifierExtension")) or any(deep(v, n + 1) for k, v in x.items() if k != "contained")) or isinstance(x, list) and any(deep(v, n + 1) for v in x))
        return bool(r.get("implicitRules")) or deep(r)

    # --- entries ---
    listing: list

    def resource(self, r: dict):
        f, kind = self.f, str(r.get("resourceType"))
        if not hasattr(self, "_began"):
            self._began, self.listing = True, [("h", "Entries of this file")]
        if kind in QUIET:
            return
        if kind in ("Binary", "DocumentReference", "Media"):
            f.leave("an attachment" + (f" (“{t}”)" if (t := one(r.get("description") or next(iter(self.concept(r.get("type"))), ""), 80)) else ""))
        owned = self.mine(r)
        here = {"AllergyIntolerance": self.allergy, "Condition": self.problem, "MedicationStatement": self.medicine, "MedicationRequest": self.medicine, "MedicationDispense": self.medicine, "MedicationAdministration": self.medicine}.get(kind)
        if not owned and here:
            f.unsure("Entries in it do not say whose they are")
        if here:
            here(r, "the file does not say whose it is" if not owned else "it holds a mark that is not known here" if self.odd_rules(r) else self.own_words(r))
        self.listing.append(("p", f"{re.sub(r'(?<!^)(?=[A-Z])', ' ', one(kind, 60))}: {self.flat(r)}"))

    def flat(self, r) -> str:
        """Every word and value of an entry, so that none is left out because nobody thought of it."""
        out = []

        def go(x, key, depth):
            if len(out) > 400 or depth > 30:
                out.append("\u2026") if out[-1:] != ["\u2026"] else None
            elif isinstance(x, dict):
                if "system" in x and "code" in x and "value" not in x:
                    return out.append(f"{key}: {x.get('display') or x['code']}")
                if "value" in x and not isinstance(x["value"], (dict, list)):
                    return out.append(f"{key}: {x.get('comparator') or ''}{x['value']} {x.get('unit') or x.get('code') or ''}".strip())
                for k, v in x.items():
                    if k not in SKIP:
                        go(v, k if k not in ("coding", "text", "display") else key, depth + 1)
                    if k == "text" and isinstance(v, str):
                        out.append(f"{key}: {v}")
            elif isinstance(x, list):
                for v in x:
                    go(v, key, depth + 1)
            elif x is not None:
                out.append(f"{key}: {x}" if len(str(x)) <= 3000 else f"{key}: [a long text or an attachment, not shown here]")
        go({k: v for k, v in r.items() if k != "text"}, "", 0)
        return one("; ".join(dict.fromkeys(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", y.split(":")[0]).lower() + ":" + y.split(":", 1)[1] if ":" in y else y for y in out)), 3000)

    def verified(self, r, what) -> bool | None:
        """True: surely meant. False: taken back there (named). None: not sure."""
        v = [c for y in self.seq(r.get("verificationStatus")) for c in (x.get("code") for x in self.seq(y.get("coding")))] or [plain(w) for w in self.concept(r.get("verificationStatus"))]
        if "entered-in-error" in v or "refuted" in v or r.get("status") == "entered-in-error":
            self.f.not_so += what
            self.f.denied.append(f"{(what or ['An entry'])[0]}: {'ruled out' if 'refuted' in v else 'taken back as a mistake'} there")
            return False
        return None if v and set(v) - {"confirmed"} else True

    def clinical(self, r) -> str:
        c = [x.get("code") for x in self.seq((r.get("clinicalStatus") or {}).get("coding") if isinstance(r.get("clinicalStatus"), dict) else None)] or [plain(w) for w in self.concept(r.get("clinicalStatus"))]
        ended = [k for k in r if k.lstrip("_").startswith("abatement")]
        now, over = bool(set(c) & {"active", "recurrence", "relapse"}), bool(set(c) & {"inactive", "resolved"})
        return "unsure" if now and (over or ended) or not now and not over and not ended or "remission" in c else "now" if now else "over"

    def settle(self, state, sure, doubt):
        why = doubt or ("it is not confirmed there" if sure is None else "the file does not plainly say whether it is active" if state == "unsure" else None)
        return ("unsure" if state == "now" and why else state), why if state != "over" else None

    def allergy(self, r, doubt):
        f, c = self.f, r.get("code")
        what = self.concept(c) or [w for x in self.seq(r.get("reaction")) for w in self.concept(x.get("substance"))]
        none = self.codes(c, "http://snomed.info/sct")
        if (sure := self.verified(r, what)) is False:
            return
        state, why = self.settle(self.clinical(r), sure, doubt)
        if {"716186003", "409137002", "429625007"} & set(none) and state != "over":
            if why:
                f.quoted["allergies"].append(f"{what[0] if what else 'No known allergies'} ({why})")
            else:
                f.none["allergies"] = what[0] if what else "No known allergies"
            return
        how = [w for x in self.seq(r.get("reaction")) for m in x.get("manifestation") or [] for w in self.concept(m)[:1]] + [one(n.get("text") or "", 160) for n in self.seq(r.get("note"))]
        severe = next((x["severity"] for x in self.seq(r.get("reaction")) if x.get("severity") in ("mild", "moderate", "severe")), None)
        f.add("allergies", what, state, why, how="; ".join(h for h in how if h)[:200], severity=severe, number=next((x.get("code") for x in self.seq((c or {}).get("coding") if isinstance(c, dict) else None)), None))

    def problem(self, r, doubt):
        what = self.concept(r.get("code"))
        if (sure := self.verified(r, what)) is False:
            return
        codes = [c.upper() for c in self.codes(r.get("code"), ICD10[1])]
        state, why = self.settle(self.clinical(r), sure, doubt or ("the file gives it more than one diagnosis code" if len(codes) > 1 else None))
        self.f.add("problems", what or codes, state, why, notes=self.notes(r), eye=self.sites(r.get("bodySite")), code=codes[0] if len(codes) == 1 else None)

    def medicine(self, r, doubt):
        f, m = self.f, self.find(r.get("medicationReference"), r)
        what = self.concept(r.get("medicationCodeableConcept")) or self.concept((m or {}).get("code")) or [w for w in (one((r.get("medicationReference") or {}).get("display") or "", 200) if isinstance(r.get("medicationReference"), dict) else "",) if w]
        if self.verified(r, what) is False:
            return None
        status = r.get("status")
        if r.get("doNotPerform") is True or status == "not-taken":
            f.not_so += what
            return f.denied.append(f"Not taken, it says: {(what or ['an entry without a name'])[0]}")
        dosage = self.seq(r.get("dosage")) or self.seq(r.get("dosageInstruction"))
        inner = lambda x, *ks: inner(x.get(ks[0]), *ks[1:]) if ks and isinstance(x, dict) else x      # noqa: E731
        ends = [e for x in (inner(r, "effectivePeriod", "end"), inner(r, "dispenseRequest", "validityPeriod", "end") if r.get("status") != "active" else None, *(inner(d, "timing", "repeat", "boundsPeriod", "end") for d in dosage)) if (e := until(x, self.today))]
        end = next((e for e in ends if e[1]), ends[0] if ends else None)
        past, handed = bool(end and end[1]), r.get("resourceType") in ("MedicationDispense", "MedicationAdministration")
        state = "over" if status in ("stopped", "cancelled") or status == "completed" and not handed and (end and (past or end[2] == said_day(self.today)) or r.get("resourceType") == "MedicationRequest") else "now" if status == "active" and not past and not handed else "unsure"
        why = doubt or ("it is only a plan there" if r.get("intent") in ("proposal", "plan") else "it was handed out or given there once; the file does not say that it is taken now" if handed else f"its end is {end[2]}" if past else "on hold there" if status == "on-hold" else "the file does not plainly say whether it is still taken" if state == "unsure" else None)
        reason = "; ".join(w for x in self.seq(r.get("statusReason")) for w in self.concept(x)[:1])
        notes = "; ".join(w for w in (self.notes(r), reason) if w)
        say = lambda d: one(". ".join(dict.fromkeys(w for w in (d.get("text") or d.get("patientInstruction"), *(y for a in self.seq(d.get("additionalInstruction")) for y in self.concept(a)[:1])) if isinstance(w, str) and w.strip())) if d.get("text") or d.get("patientInstruction")
                            else self.flat({k: v for k, v in d.items() if k not in ("site", "sequence")}), 200)      # noqa: E731
        site = lambda d: self.sites([d["site"]]) if isinstance(d.get("site"), dict) else None      # noqa: E731
        eyes = {site(d) for d in dosage}
        parts = [[d] for d in dosage] if len(eyes) > 1 and len({say(d) for d in dosage}) > 1 else [dosage]      # other directions for the other eye: a line each
        for ds in parts:
            f.add("medications", what, "unsure" if state == "now" and why else state, why if state != "over" else None, notes=notes, how="; ".join(w for d in ds if (w := say(d)))[:300], eye=self.sites([d["site"] for d in ds if isinstance(d.get("site"), dict)]), code=None)
        return None

    def own_words(self, r) -> str | None:
        """An entry of FHIR may carry words of its own for people to read. What speaks against it there is not passed over."""
        div = r["text"].get("div") if isinstance(r.get("text"), dict) else None
        try:
            said = one(words(tree(div.encode("utf-8", "replace"))), 2000) if isinstance(div, str) and div.strip() else ""
        except Refused:
            return "its own words there cannot be read"
        return f"its own words there say \u201c{w}\u201d" if (w := against(said, AGAINST_HOW)) else None

    def notes(self, r) -> str:
        return "; ".join(one(n["text"], 300) for n in self.seq(r.get("note")) if isinstance(n.get("text"), str) and n["text"].strip())

    def section(self, s: dict, depth=0):
        f, title = self.f, one(s.get("title") or next(iter(self.concept(s.get("code"))), "Section without a title"), 120)
        div, text = (s.get("text") or {}).get("div") if isinstance(s.get("text"), dict) else None, []
        if isinstance(div, str) and div.strip():
            try:
                text = laid_out(Node("x", {})) if not (n := tree(div.encode("utf-8", "replace"))) else laid_out(n)
            except Refused:
                f.leave(f"the words of the section “{title}”, which cannot be read")
        f.lines.append(("h", title))
        f.lines += [("h" if k == "h" else "p", x) for k, x, *_ in text] or [("p", "No words stand in this section.")]
        kind = next((LISTS[c] for c in self.codes(s.get("code"), "http://loinc.org") if c in LISTS), None)
        if kind:
            compare(f, kind, text, f.lists["problems" if kind == "past" else kind])
        if depth < 20:
            for x in self.seq(s.get("section")):
                self.section(x, depth + 1)


# ---------- the pages ----------

def as_lists(f: Found) -> list[tuple[str, str]]:
    """The first page: what was understood, before the file's own words."""
    eyes = {"OD": ", right eye", "OS": ", left eye", "OU": ", both eyes"}
    out = [("h", "What this file says in its lists")]
    for kind, title in (("allergies", "Allergies"), ("medications", "Medicines"), ("problems", "Problems")):
        out.append(("h", title))
        if f.none.get(kind):
            out.append(("p", f"It says: {f.none[kind]}"))
        for state, say in (("now", ""), ("unsure", "Not sure: "), ("over", "Over: ")):
            for i in f.lists[kind]:
                if i["state"] == state:
                    out.append(("p", "\u2022 " + say + i["what"] + (f" ({'; '.join(i['also'])})" if i["also"] else "") + eyes.get(i.get("eye"), "") + (f", {i['code']}" if i.get("code") else "") + (f": {i['how']}" if i.get("how") else "")
                                + (f", {i['severity']}" if i.get("severity") else "") + (f" [{i['why']}]" if i["why"] else "")))
        out += [("p", f"\u2022 Only in words there: {q}") for q in f.quoted[kind]]
        if not f.none.get(kind) and not f.lists[kind] and not f.quoted[kind]:
            out.append(("p", "It lists none, and does not say that there are none."))
    if f.denied:
        out += [("h", "Named there as not so"), *(("p", "\u2022 " + d) for d in f.denied)]
    if f.left:
        out += [("h", "In the file, but not shown here"), *(("p", "\u2022 " + x) for x in f.left)]
    return out


def drawn(f: Found) -> list[dict]:
    from PIL import Image, ImageDraw, ImageFont
    font_file = str(pathlib.Path(__file__).parent / "fonts" / "DejaVuSans.ttf")      # the one of Pillow cannot even draw an é
    small, bold = ImageFont.truetype(font_file, 18), ImageFont.truetype(font_file, 22)
    missing, known = bytes(small.getmask("\uffff")), {}

    def can(c):
        if c not in known:
            known[c] = c == " " or ord(c) < 127 or bytes(small.getmask(c)) != missing
        return known[c]
    strange = False
    w = f.who
    born = f", DOB: {dt.date.fromisoformat(w['dob']):%m/%d/%Y}" if w["dob"] else ", date of birth not given"
    head = [f"Patient: {w['first_name']} {w['last_name']}{born}", f"Record from {f.source or 'another practice'}" + (f", made on {said_day(dt.date.fromisoformat(f.made))}" if f.made else "") + f" ({f.form})"]
    lines = []
    for kind, x in as_lists(f) + f.lines:
        font, first = bold if kind == "h" else small, True
        if kind == "h":
            lines.append((small, ""))
        line = ""
        for word in x.split(" "):
            while len(word) > 90:      # no word may run off the page
                lines.append((font, (line + " " + word[:90]).strip()))
                line, word = "", word[90:]
            if line and font.getlength(f"{line} {word}") > WIDTH - 120:
                lines.append((font, line))
                line = "    " + word
            else:
                line = f"{line} {word}" if line else word
            first = False
        lines.append((font, line))
        if len(lines) > PAGES * LINES:
            break
    if len(lines) > (PAGES * LINES) - 2:
        lines = [*lines[:PAGES * LINES - 2], (bold, f"THE FILE GOES ON: only its first {PAGES} pages are shown here.")]
        f.leave(f"everything after the first {PAGES} pages")
    pages = [lines[i:i + LINES] for i in range(0, len(lines), LINES)]
    out = []
    for n, page in enumerate(pages):
        img = Image.new("L", (WIDTH, HEIGHT), 255)
        d = ImageDraw.Draw(img)
        for i, x in enumerate([*head, f"Page {n + 1} of {len(pages)}"]):
            strange |= not all(map(can, x))
            d.text((60, 30 + i * 26), "".join(c if can(c) else "?" for c in x), fill=90, font=small)
        d.line((60, 116, WIDTH - 60, 116), fill=170)
        for i, (font, x) in enumerate(page):
            strange |= not all(map(can, x))
            d.text((60, 130 + i * 25), "".join(c if can(c) else "?" for c in x), fill=20, font=font)
        png = io.BytesIO()
        img.save(png, "PNG")
        out.append({"png": base64.b64encode(png.getvalue()).decode(), "text": "\n".join([*head, *(x for _, x in page)])})
    if strange:
        f.leave("letters that cannot be drawn here (a question mark stands in their place)")
    return out


# ---------- the file ----------

def form(data: bytes) -> str | None:
    """What a file seems to be, from its first letters."""
    head = data[:400].lstrip(b"\xef\xbb\xbf\xff\xfe\x00 \t\r\n").replace(b"\x00", b"")
    return "zip" if data.startswith(b"PK\x03\x04") else "xml" if head.startswith(b"<") else "json" if head.startswith(b"{") else None


def understood(data: bytes, today: dt.date | None = None) -> Found | None:
    """None: a file of another kind. today: the clinic's day, which says what is over."""
    if len(data) > MOST_BYTES:
        raise Refused("this file is larger than any record of one patient")
    if form(data) == "json":
        try:
            b = json.loads(data.decode("utf-8-sig"), object_pairs_hook=no_twins, parse_constant=lambda _: 1 / 0)
        except (ValueError, ZeroDivisionError):
            raise Refused("this file is damaged or incomplete") from None
        except RecursionError:
            raise Refused("this file is deeper than any record of one patient") from None
        return Fhir(b, today).f if isinstance(b, dict) and b.get("resourceType") == "Bundle" else None
    top = tree(data)
    return Cda(top, today).f if top.tag == "ClinicalDocument" else None


def unpacked(data: bytes, today: dt.date | None = None) -> Found:
    found, other, total = [], 0, 0
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = [i for i in z.infolist() if not i.is_dir() and "__MACOSX" not in i.filename]
        if len(infos) > 5000:
            raise Refused("this zip holds too many files")
        for i in infos:
            if not i.filename.lower().endswith((".xml", ".json", ".cda", ".ccd", ".ccda")):
                other += 1
                continue
            if i.flag_bits & 1:
                raise Refused("this zip is locked with a password")
            with z.open(i) as part:
                x = part.read(MOST_BYTES + 1)
            total += len(x)
            if total > 2 * MOST_BYTES:
                raise Refused("this zip holds more than any record of one patient")
            try:
                f = understood(x, today)
            except Refused as why:      # a file beside the record that is no XML at all would hide it; the record itself being damaged must be said
                if b"ClinicalDocument" in x[:5000] or b"Bundle" in x[:5000]:
                    raise
                f, _ = None, why
            if f:
                found.append(f)
            else:
                other += 1
    except (zipfile.BadZipFile, NotImplementedError, EOFError, OSError, RuntimeError, ValueError, zlib_error()):
        raise Refused("this zip is damaged or packed in an unusual way") from None
    if not found:
        raise Refused("no record was found in this zip (only C-CDA and FHIR records are read)")
    who = lambda f: (plain(f.who["first_name"]), plain(f.who["last_name"]), f.who["dob"])      # noqa: E731
    if len(found) > 2 or len(found) == 2 and ({f.form for f in found} != {"C-CDA", "FHIR"} or who(found[0]) != who(found[1])):
        raise Refused(f"this zip holds {len(found)} records. Unpack it and add them one by one")
    f = min(found, key=lambda f: f.form)
    if len(found) == 2:
        f.leave("the same record once more, in the other form")
    if other:
        f.leave(f"{other} more file{'s' if other > 1 else ''} of the zip (pictures, pages). Add those that you need one by one")
    return f


def zlib_error():
    import zlib
    return zlib.error


def main(data: bytes, today: dt.date | None = None) -> dict:
    try:
        f = unpacked(data, today) if form(data) == "zip" else understood(data, today)
        if f is None:
            raise Refused("this file is no record in one of the two standard forms (C-CDA or FHIR)")
        pages = drawn(f)
    except Refused as why:
        return {"refused": str(why)}
    except RecursionError:
        return {"refused": "this file is deeper than any record of one patient"}
    except (AttributeError, TypeError, KeyError, IndexError, ValueError):      # laid out like a record, with something else in a place where a list or a word must stand
        return {"refused": "this file is not laid out the way the standard says, so nothing was read"}
    for i in (i for k in f.lists.values() for i in k):
        del i["refs"]
    return {"pages": pages, "record": safe({"form": f.form, "from": f.source, "made": f.made, "title": f.title, "who": f.who, "odd": f.odd, **f.lists, "none": f.none, "denied": f.denied, "quoted": f.quoted, "left": f.left})}


def safe(x):
    """Half a letter (a lone surrogate) fits into no database: none leaves this program."""
    return {k: safe(v) for k, v in x.items()} if isinstance(x, dict) else [safe(v) for v in x] if isinstance(x, (list, tuple)) else x.encode("utf-8", "ignore").decode() if isinstance(x, str) else x


if __name__ == "__main__":
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
        resource.setrlimit(resource.RLIMIT_CPU, (60, 60))
    except (ImportError, ValueError, OSError):
        pass      # not on this system: the time limit of the caller stands
    sys.stdout.write(json.dumps(main(sys.stdin.buffer.read(), dt.date.fromisoformat(sys.argv[1]) if sys.argv[1:] else None)))
