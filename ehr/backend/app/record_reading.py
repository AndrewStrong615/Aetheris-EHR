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
TEMPLATES = {"2.16.840.1.113883.10.20.22.2.6": "allergies", "2.16.840.1.113883.10.20.22.2.6.1": "allergies", "2.16.840.1.113883.10.20.1.2": "allergies", "2.16.840.1.113883.10.20.22.2.1": "medications", "2.16.840.1.113883.10.20.22.2.1.1": "medications",
             "2.16.840.1.113883.10.20.1.8": "medications", "2.16.840.1.113883.10.20.22.2.5": "problems", "2.16.840.1.113883.10.20.22.2.5.1": "problems", "2.16.840.1.113883.10.20.1.11": "problems", "2.16.840.1.113883.10.20.22.2.20": "past"}
ACTIVE, INACTIVE = {"55561003"}, {"73425007", "413322009", "421139008"}      # SNOMED: active; inactive, resolved, on hold is asked about anyway
BESIDE = {"SEV", "33999-4", "11323-3", "82606-5", "2.16.840.1.113883.10.20.22.4.8", "2.16.840.1.113883.10.20.22.4.145", "2.16.840.1.113883.10.20.22.4.64", "2.16.840.1.113883.10.20.22.4.19", "2.16.840.1.113883.10.20.22.4.113"}
NO_NAME = re.compile(r"(?:coded )?(?:\w+ ){0,3}(?:not available|not coded|unavailable|unspecified|unknown)|unknown(?: \w+)?|clinical finding|other|free text|see (?:text|comments?)")      # written where no name was known: another name beside it is the real one
NOTHING_KNOWN = re.compile(r"(?:the patient (?:said|says) that there are )?no (?:known )?(?:current |active |relevant )?(?:(?:drug|medication|medicine|food|environmental|latex)(?:,| and| or)? ?)*(?:allerg(?:y|ies)(?: (?:and|or) (?:adverse reactions|intolerances))?|medications?|medicines?|problems?|conditions?|disorders?)(?: known| on file)?|nkd?a|patient denies (?:any )?(?:known )?(?:drug )?allergies")
EMPTY = re.compile(r"(?:none|none are written down|none on file|no (?:information|data|entries|records?)(?: (?:available|on file|found|recorded))?|not (?:asked|available|on file|recorded)|unknown|n a|nil|nobody has written .*|no coded entry.*)")
NOT_SO = set("no not none allergy allergic to known denies denied patient of or disease diagnosis this name entered in error by mistake ruled out refuted taken reaction never had has is the a".split())      # all that may stand beside a denied name in a line nobody needs to read again
AGAINST = re.compile(r"\b(?:error|mistake\w*|not|never|no longer|denie[sd]|resolved|stopped|discontinued|dc'?d|inactive|cancell?ed|refuted|ruled out|ended|completed|past|former|old|mother|father|brother|sister|family|history of|h/o|suspected|possible|probable)\b|\?", re.I)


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


def said_day(d: dt.date) -> str:
    return f"{d:%B} {d.day}, {d.year}"


def eye_of(sites: list[tuple[set[str], list[str]]]) -> str | None:
    """The eye of an entry's body sites, each with its codes and its names. None: none is named. "?": one site whose code and name speak against each other."""
    seen = set()
    for codes, words in sites:
        code = {"OD" for c in codes if c == RIGHT} | {"OS" for c in codes if c == LEFT}
        said = set()
        for w in map(plain, words):
            both = re.search(r"\b(?:both|bilateral|each)\b.*\beyes?\b|\beyes?\b.*\b(?:both|bilateral)\b|\bou\b", w)
            said |= {"OD", "OS"} if both else {e for e, n in (("OD", "right"), ("OS", "left")) if re.search(rf"\b{n}\b.*\beye\b|\beye\b.*\b{n}\b", w)}
        if code and said and code != said:
            return "?"
        seen |= code | said
    return "OU" if len(seen) == 2 else next(iter(seen), None)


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

    def add(self, kind, what, state, why=None, **more):
        """what: every name the entry has. The first is the one that is shown; another name that says something else stands beside it."""
        names = list({plain(n): n for n in (one(w, 200) for w in what) if plain(n)}.values())
        names.sort(key=lambda n: bool(NO_NAME.fullmatch(plain(n))))
        if any(nothing_known(n) for n in names[:1]) and kind != "medications" or kind == "medications" and names and nothing_known(names[0]):
            if state != "over":
                self.none[kind] = names[0]
            return
        if not names:
            names, state, why = ["an entry without a name"], "unsure", "the file gives it no name"
        if NO_NAME.fullmatch(plain(names[0])) and state == "now":
            state, why = "unsure", "the file gives it no real name"
        also = [n for n in names[1:] if plain(n) not in plain(names[0]) and plain(names[0]) not in plain(n) and not NO_NAME.fullmatch(plain(n)) and not (more.get("how") and plain(n) in plain(more["how"]))]
        if more.get("eye") == "?":
            more["eye"] = None
            if state != "over":
                state, why = "unsure", why or "its code names another eye than its words"
        item = {"what": names[0], "also": also[:3], "state": state, "why": why, **more}
        if item not in self.lists[kind]:
            self.lists[kind].append(item)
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


def laid_out(text: Node | None) -> list[tuple[str, str, set[str]]]:
    """A section's words as lines: [(kind, words, the IDs in it)]. kind: "h" heading, "p", "row" (of a list or a table)."""
    out = []

    def ids(n):
        return {n.attrs[k] for k in ("ID", "id") if k in n.attrs}.union(*(ids(k) for k in n.kids()))

    def put(kind, x, i):
        if x := tidy(x):
            out.append((kind, x, i))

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
            put("row", " \u00b7 ".join(f"{h}: {s}" if h and labelled else s for h, s in zip(head if labelled else said, said) if s), ids(r))
        if head and not any(k == "row" for k, _, _ in out[-len(rows):]):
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
    def __init__(self, top: Node):
        self.f, self.top, self.today = Found("C-CDA"), top, dt.date.today()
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
        text = laid_out(s.at("text"))
        if s.attrs.get("negationInd") == "true":
            f.unsure(f"The section “{title}” is marked as not true there")
        f.lines.append(("h", title))
        f.lines += [("h" if k == "h" else "p", x) for k, x, _ in text] or [("p", "No words stand in this section.")]
        entries, self.near = s.kids("entry"), text
        if any(True for _ in s.all("observationMedia")):
            f.leave(f"a picture or attachment in “{title}”")
        if kind:
            self.used = set()
            before = {k: len(v) for k, v in f.lists.items()}
            for e in entries:
                self.entry(e, kind)
            self.compare(kind, title, text, before)
        elif entries and not text:
            f.leave(f"coded entries in “{title}” that no words stand for")
        for c in s.kids("component"):
            for x in c.kids("section"):
                self.section(x, level + 1)

    def refer(self, n: Node | None) -> str:
        """The words a reference points at, in the same section. Two places with one ID are no place."""
        if n is None or not (r := (n.get("value") or "").lstrip("#")):
            return ""
        hits = [x for x in self.near if r in x[2]]
        self.used.add(r)
        exact = [k for s in [self.top] for k in self._by_id(s, r)]
        return tidy(words(exact[0])) if len(hits) == 1 and len(exact) == 1 else ""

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
        own = tidy(words(o)) or self.refer(o.at("reference")) if o else ""
        official = one(cd.get("displayName") or "", 200)
        # words behind a reference may be a whole row, or the wrong cell: the official name goes first
        out = [official, own] if official and (plain(official) in plain(own) or not words(o).strip()) else [own, official]
        out = [x for x in out if x]
        return out or [one(t.get("displayName") or words(t.at("originalText")), 200) for t in cd.kids("translation")][:1]

    @staticmethod
    def icd(*cds) -> list[str]:
        return list(dict.fromkeys(c.get("code").strip().upper() for cd in cds if cd for c in (cd, *cd.kids("translation")) if c.get("codeSystem") == ICD10[0] and c.get("code")))

    def sites(self, n: Node) -> str | None:
        s = [x for k in ("targetSiteCode", "approachSiteCode") for x in n.kids(k)]
        return eye_of([({y.get("code") for y in (x, *x.kids("qualifier"), *(v for q in x.kids("qualifier") for v in q.kids("value")))}, [*self.names(x), *(v.get("displayName") or "" for q in x.kids("qualifier") for v in q.kids("value"))]) for x in s])

    def times(self, n: Node | None) -> tuple[dt.date | None, bool]:
        """(the day it ended, an end is named without a day)"""
        for t in n.kids("effectiveTime") if n else []:
            if (h := t.at("high")) is not None:
                return date(h.get("value")), not h.get("value") and h.get("nullFlavor") in ("UNK", "ASKU", "NAV")
        return None, False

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
        past, status = bool(end and end < self.today), (act.get("code", "statusCode") if act else None) or ""
        said = self.status_of(o)
        ended = f"its end is {said_day(end)}" if end else "no day of its end is known"
        if said == "now":
            return ("unsure", f"called active there, and {ended}") if past else ("now", None)
        if said == "over":
            return ("unsure", "called over in one place there and active in another") if status == "active" and not past else ("over", ended)
        if said:
            return "unsure", "the file does not plainly say whether it is active"
        if status == "active":
            return ("unsure", f"open there, and {ended}") if past else ("now", None)
        if status in ("completed", "aborted", "cancelled", "obsolete") and (end and end <= self.today or hidden):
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
        # an entry may say itself which words it stands for
        for r in e.all("reference"):
            if (r.get("value") or "").startswith("#"):
                self.used.add(r.get("value")[1:])

    def observation(self, act, o: Node, kind: str):
        f, no = self.f, o.get("negationInd") == "true"
        past = kind == "past"
        kind = "problems" if past else kind
        if o.get("code", "code") in BESIDE or any(t.get("root") in BESIDE for t in o.kids("templateId")):
            return None      # how bad, or how things stand: it belongs to the entry beside it
        if kind == "medications":
            return f.leave("a coded entry (observation) in the list of medications")
        state, why = self.state(act, o)
        if o.get("code", "statusCode") in ("aborted", "cancelled", "nullified") or act and act.get("code", "statusCode") == "nullified":
            return f.denied.append(f"{'; '.join(self.names(o.at('value'))) or 'An entry'}: taken back there")
        value = o.at("value")
        if kind == "allergies":
            things = [q for p in o.kids("participant") for r in p.kids("participantRole") for q in r.kids("playingEntity")]
            what = [w for q in things for w in (*self.names(q.at("code")), one(words(q.at("name")), 200)) if w]
            sort = self.names(value)
            if not what:
                what = [w for w in sort if not re.search(r"^(?:\w+ )*(?:allergy|intolerance|hypersensitivity|propensity|adverse reactions?|reaction)(?: to)?(?: (?:substance|drug|food|medication)s?)?(?: \(\w+\))?$", plain(w))] if not no else []
            if no:
                if what:
                    f.not_so += what
                    f.denied.append(f"No allergy to {what[0]}, it says")
                elif state != "over":
                    f.none[kind] = "No known " + ("food " if any("food" in plain(s) for s in sort) else "drug " if any(re.search("drug|medic", plain(s)) for s in sort) else "") + "allergies"
                return
            reactions, severe = self.reactions(o)
            return f.add(kind, what, state, why, how="; ".join(reactions)[:200], severity=severe)
        if value is not None and value.get(TYPE, None) and not value.get(TYPE).endswith(("CD", "CE", "CV")):
            return f.add(kind, [tidy(words(value))], "unsure", "written in an unusual way there", eye=None, code=None)
        what, codes = self.names(value), self.icd(value)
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
        f.add(kind, what or codes, "unsure" if len(codes) > 1 and state == "now" else state, "the file gives it more than one diagnosis code" if len(codes) > 1 and state == "now" else why, eye=self.sites(o), code=codes[0] if len(codes) == 1 else None)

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
        what = [w for w in what if w] or [w for w in (tidy(words(x.at("text"))) or self.refer(x.at("text/reference")),) if w]
        if x.get("negationInd") == "true":
            if what and not nothing_known(what[0]):
                f.not_so += what
                f.denied.append(f"Not taken, it says: {what[0]}")
            else:
                f.none["medications"] = "No medicines"
            return
        status, (end, _) = x.get("code", "statusCode") or "", self.times(x)
        past = bool(end and end < self.today)
        said = self.status_of(x)
        if status in ("aborted", "cancelled", "nullified", "obsolete") or said == "over" or status == "completed" and end and end <= self.today:
            state, why = "over", f"its end is {said_day(end)}" if end else "stopped there"
        elif status == "active" and not past or said == "now" and not past:
            state, why = "now", None
        else:
            state, why = "unsure", f"its end is {said_day(end)}" if past else "on hold there" if status in ("suspended", "held") else "the file does not plainly say whether it is still taken"
        if state == "now" and x.get("moodCode") not in ("EVN", "INT"):
            state, why = "unsure", "the file does not say that it was given or prescribed"
        f.add("medications", what, state, why, how=self.directions(x), eye=self.sites(x), code=None)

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

    def compare(self, kind, title, text, before):
        compare(self.f, kind, title, text, before, self.used)


def compare(f: Found, kind, title, text, before, used=frozenset()):
    """The words of a list beside its entries: a line of words that no entry stands for is quoted, and an entry whose own words speak against it is unsure."""
    kind = "problems" if kind == "past" else kind
    mine = f.lists[kind][before[kind]:]
    for k, x, ids in text:
        p = plain(x)
        if k == "h" or EMPTY.fullmatch(p):
            continue
        if nothing_known(x):
            if not mine:
                f.none.setdefault(kind, x[:120])
            continue
        hits = [i for i in mine if any(w and w in p for w in map(plain, (i["what"], *i["also"])))]
        for i in hits:
            if i["state"] == "now" and (m := AGAINST.search(x)) and not AGAINST.search(i["what"] + " " + (i.get("how") or "")) and len([y for y in text if plain(i["what"]) in plain(y[1])]) == 1:
                i["state"], i["why"] = "unsure", f"the words there say “{m[0]}”: {one(x, 160)}"
        if not hits and not ids & used and not any(p in plain(d) for d in f.denied) and not any(w and w in p and set(p.replace(w, " ").split()) <= NOT_SO for w in map(plain, f.not_so)):
            if (q := f"{one(x, 300)}") not in f.quoted[kind]:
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
    def __init__(self, b: dict):
        self.f, self.today = Found("FHIR"), dt.date.today()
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
        before = {k: 0 for k in self.f.lists}
        for r in self.all:
            self.resource(r)
        for s in self.seq(c.get("section")):
            self.section(s, before)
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
        return list(dict.fromkeys(str(x["code"]).strip() for x in self.seq((c or {}).get("coding")) if x.get("system") == system and x.get("code")))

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
        here = {"AllergyIntolerance": self.allergy, "Condition": self.problem, "MedicationStatement": self.medicine, "MedicationRequest": self.medicine}.get(kind)
        if not owned and here:
            f.unsure("Entries in it do not say whose they are")
        if here:
            here(r, "the file does not say whose it is" if not owned else "it holds a mark that is not known here" if self.odd_rules(r) else None)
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
        ended = [k for k in r if k.startswith("abatement")]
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
        f.add("allergies", what, state, why, how="; ".join(h for h in how if h)[:200], severity=severe)

    def problem(self, r, doubt):
        what = self.concept(r.get("code"))
        if (sure := self.verified(r, what)) is False:
            return
        codes = [c.upper() for c in self.codes(r.get("code"), ICD10[1])]
        state, why = self.settle(self.clinical(r), sure, doubt or ("the file gives it more than one diagnosis code" if len(codes) > 1 else None))
        self.f.add("problems", what or codes, state, why, eye=self.sites(r.get("bodySite")), code=codes[0] if len(codes) == 1 else None)

    def medicine(self, r, doubt):
        f, m = self.f, self.find(r.get("medicationReference"), r)
        what = self.concept(r.get("medicationCodeableConcept")) or self.concept((m or {}).get("code")) or [w for w in (one((r.get("medicationReference") or {}).get("display") or "", 200) if isinstance(r.get("medicationReference"), dict) else "",) if w]
        if self.verified(r, what) is False:
            return None
        status = r.get("status")
        if r.get("doNotPerform") is True or status == "not-taken":
            f.not_so += what
            return f.denied.append(f"Not taken, it says: {(what or ['an entry without a name'])[0]}")
        span = r.get("effectivePeriod") if isinstance(r.get("effectivePeriod"), dict) else {}
        end = date(span.get("end") if isinstance(span.get("end"), str) else None)
        past = bool(end and end < self.today)
        state = "over" if status in ("stopped", "cancelled") or status == "completed" and (end and end <= self.today or r.get("resourceType") == "MedicationRequest") else "now" if status == "active" and not past else "unsure"
        why = doubt or ("it is only a plan there" if r.get("intent") in ("proposal", "plan") else f"its end is {said_day(end)}" if past else "on hold there" if status == "on-hold" else "the file does not plainly say whether it is still taken" if state == "unsure" else None)
        dosage = self.seq(r.get("dosage")) or self.seq(r.get("dosageInstruction"))
        how = "; ".join(w for d in dosage if (w := one(d.get("text") or d.get("patientInstruction") or self.flat({k: v for k, v in d.items() if k not in ("site", "sequence")}), 200)))
        return f.add("medications", what, "unsure" if state == "now" and why else state, why if state != "over" else None, how=how[:300], eye=self.sites([d["site"] for d in dosage if isinstance(d.get("site"), dict)]), code=None)

    def section(self, s: dict, before, depth=0):
        f, title = self.f, one(s.get("title") or next(iter(self.concept(s.get("code"))), "Section without a title"), 120)
        div, text = (s.get("text") or {}).get("div") if isinstance(s.get("text"), dict) else None, []
        if isinstance(div, str) and div.strip():
            try:
                text = laid_out(Node("x", {})) if not (n := tree(div.encode("utf-8", "replace"))) else laid_out(n)
            except Refused:
                f.leave(f"the words of the section “{title}”, which cannot be read")
        f.lines.append(("h", title))
        f.lines += [("h" if k == "h" else "p", x) for k, x, _ in text] or [("p", "No words stand in this section.")]
        kind = next((LISTS[c] for c in self.codes(s.get("code"), "http://loinc.org") if c in LISTS), None)
        if kind:
            compare(f, kind, title, text, before)
        if depth < 20:
            for x in self.seq(s.get("section")):
                self.section(x, before, depth + 1)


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


def understood(data: bytes) -> Found | None:
    """None: a file of another kind."""
    if len(data) > MOST_BYTES:
        raise Refused("this file is larger than any record of one patient")
    if form(data) == "json":
        try:
            b = json.loads(data.decode("utf-8-sig"), object_pairs_hook=no_twins, parse_constant=lambda _: 1 / 0)
        except (ValueError, ZeroDivisionError):
            raise Refused("this file is damaged or incomplete") from None
        except RecursionError:
            raise Refused("this file is deeper than any record of one patient") from None
        return Fhir(b).f if isinstance(b, dict) and b.get("resourceType") == "Bundle" else None
    top = tree(data)
    return Cda(top).f if top.tag == "ClinicalDocument" else None


def unpacked(data: bytes) -> Found:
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
                f = understood(x)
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


def main(data: bytes) -> dict:
    try:
        f = unpacked(data) if form(data) == "zip" else understood(data)
        if f is None:
            raise Refused("this file is no record in one of the two standard forms (C-CDA or FHIR)")
        pages = drawn(f)
    except Refused as why:
        return {"refused": str(why)}
    except RecursionError:
        return {"refused": "this file is deeper than any record of one patient"}
    except (AttributeError, TypeError, KeyError, IndexError, ValueError):      # laid out like a record, with something else in a place where a list or a word must stand
        return {"refused": "this file is not laid out the way the standard says, so nothing was read"}
    return {"pages": pages, "record": {"form": f.form, "from": f.source, "made": f.made, "title": f.title, "who": f.who, "odd": f.odd, **f.lists, "none": f.none, "denied": f.denied, "quoted": f.quoted, "left": f.left}}


if __name__ == "__main__":
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
        resource.setrlimit(resource.RLIMIT_CPU, (60, 60))
    except (ImportError, ValueError, OSError):
        pass      # not on this system: the time limit of the caller stands
    sys.stdout.write(json.dumps(main(sys.stdin.buffer.read())))
