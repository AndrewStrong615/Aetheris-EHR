"""What a paper from outside says about itself: whose it is, what it is, who sent it. Pure: the words of its pages go in, nothing is looked up and nothing is decided here (app/documents.py).

A PAPER ON THE WRONG CHART IS THE FAULT THAT HARMS, so a person files every paper. What is read here only saves typing: a name counts only behind a label of a form ("Patient:", "RE:") and only
beside a birthday; a name in running text, or a second one, makes the paper a question. To understand more add a label or a whole heading, never a rule that guesses."""
import datetime as dt
import re

KINDS = {"referral": "Referral", "report": "Report", "refill": "Refill request", "insurer": "Insurer's letter", "records": "Request for records", "other": "Something else"}

_GAP = r"(?:^|(?<=[|;\t])|(?<=  )|(?<=, )|(?<=\) ))[ \t]*"      # a label stands at the beginning of a line or behind a gap: "Referring Physician Name:" is no patient
_PATIENT = re.compile(_GAP + r"(?:patient(?:['’]?s)?(?: (?:full )?name)?|pt\.?(?: name)?|name of (?:the )?patient|member(?: name)?|re|regarding|subject|name)[ \t]*(?::|#(?=\D))[ \t]*(?P<v>[^\n]*)", re.I | re.M)
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_DATE = r"(?:(?P<m>\d{1,2})[-/.](?P<d>\d{1,2})[-/.](?P<y>\d{4}|\d{2})|(?P<y2>\d{4})-(?P<m2>\d{1,2})-(?P<d2>\d{1,2})|(?P<w>[A-Z][a-z]{2,8})\.? (?P<d3>\d{1,2})(?:st|nd|rd|th)?,? (?P<y3>\d{4}))(?!\w)"
_BORN = re.compile(r"(?<![A-Za-z])(?:d\.?[ ]?o\.?[ ]?b\.?|date of birth|birth[ ]?date|birthday|born(?: on)?)[ \t]*[:#(]?[ \t]*" + _DATE, re.I)
_ANY_BORN = re.compile(r"(?<![A-Za-z])(?:d\.?[ ]?o\.?[ ]?b\.?|date of birth|birth[ ]?date|birthday|born(?: on)?)(?![A-Za-z])", re.I)
_STOP = re.compile(r"\t| {2,}|[|;(\[]|\d|(?<![A-Za-z])(?:d\.?o\.?b|date of birth|birth|born|sex|gender|phone|tel|mrn|id|age|acct|account|address|ssn|m/f|date|policy|insurance|male|female|hx|home|cell|mobile|work|referring|provider|physician|primary|member|guarantor|and|or|for)(?![a-z])", re.I)
_WORD = r"[^\W\d_](?:[^\W\d_]|['’.-])*"
_NAME = re.compile(rf"{_WORD}(?:[ ,]+{_WORD}){{1,4}}")
_NO_NAME = frozenset("referral refill request report records results result consult consultation consultative note notes letter your our mutual patient the new urgent visit appointment prior authorization approval denial claim "
                     "medical eye eyes exam examination surgery cataract glaucoma retina retinal evaluation follow up lab labs laboratory pathology imaging mri ct scan prescription renewal notice information unknown name "
                     "see attached above below listed various list schedule enclosed fax message please pending none n/a physician doctor provider clinic pharmacy insurance".split())
_TITLE = re.compile(r"^(?:mr|mrs|ms|miss|mx)\b\.?\s*", re.I)
_DEGREE = re.compile(r"(?:^|[\s,])(?:m\.?d|d\.?o|o\.?d|ph\.?d|f\.?a\.?c\.?s|n\.?p|p\.?a(?:-?c)?|r\.?n)\.?(?=$|[\s,])|^\s*dr\b", re.I)
_SUFFIX = re.compile(r"^(?:jr|sr|ii|iii|iv)\.?$", re.I)
_SPOKEN_OF = re.compile(r"(?<![A-Za-z])(?:Mr|Mrs|Ms|Miss|Mx)\.? (?:[A-Z][\w'’-]*\.? ){0,2}(?P<n>[A-Z][\w'’-]+)")


def day(m, today: dt.date) -> dt.date | None:
    """A birthday that can be only one day; 3/4/25 can be 1925 or 2025 and is none."""
    y, mo, d = m["y"] or m["y2"] or m["y3"], m["m"] or m["m2"] or m["w"], m["d"] or m["d2"] or m["d3"]
    if not mo.isdecimal():
        if mo[:3].lower() not in _MONTHS:
            return None
        mo = _MONTHS.index(mo[:3].lower()) + 1
    if len(y) == 2:
        if 2000 + int(y) <= today.year:
            return None
        y = 1900 + int(y)
    try:
        on = dt.date(int(y), int(mo), int(d))
    except ValueError:
        return None
    return on if dt.date(1900, 1, 1) <= on <= today else None


def name(said: str) -> tuple[str, str] | None:
    """("Nora", "Examplewood") out of what stands behind a label, or None when it is no name of a person."""
    said = said.strip()
    if cut := _STOP.search(said):
        said = said[:cut.start()]
    said = re.split(r"\s\S+:", said)[0]      # the next label of the form
    said = _TITLE.sub("", said.strip(" .,-:_*"))
    if _DEGREE.search(said) or not _NAME.fullmatch(said):
        return None
    if said.isupper():      # a form in capitals
        said = re.sub(r"[^\W\d_]+", lambda m: m[0].capitalize(), said)
    words = re.findall(r"[^\s,]+", said)
    if any(w.lower().strip(".") in _NO_NAME for w in words) or not all(w[0].isupper() for w in words):
        return None
    last = ""
    if words and _SUFFIX.match(words[-1]):
        last = " " + words.pop()
    if "," in said and len(words) > 1:
        head = re.findall(r"[^\s,]+", said.split(",")[0])
        if len(head) < len(words):
            return " ".join(words[len(head):]), " ".join(head) + last
    return (" ".join(words[:-1]), words[-1] + last) if len(words) > 1 else None


def _page(text: str, today: dt.date) -> dict:
    names, seen = [], set()
    for m in _PATIENT.finditer(text):
        said = m["v"] if m["v"].strip() else text[m.end():].lstrip("\n").split("\n", 1)[0]      # the value stands below its label
        if (n := name(said)) and (key := " ".join(n).lower()) not in seen:
            seen.add(key)
            names.append(n)
    days = [day(m, today) for m in _BORN.finditer(text)]
    clear = len(days) == len(_ANY_BORN.findall(text))      # a birthday that could not be read may be another one
    return {"names": names, "dobs": sorted({d for d in days if d}), "unread": not clear or None in days, "spoken_of": sorted({m["n"] for m in _SPOKEN_OF.finditer(text)})}


_H = {      # headings and whole phrases that say what a paper is
    "refill": r"refill (?:request|authorization|reminder|renewal)|(?:prescription|rx|medication) (?:renewal|refill)|renewal request|request(?:s|ing)? (?:a |for )?(?:\w+ )?refills?",
    "insurer": r"prior auth(?:orization)? (?:approv\w+|denial|denied|determination|decision|notice|number)|notice of (?:approval|denial|determination|adverse)|authorization (?:number|approval|has been)|explanation of benefits|coverage (?:decision|determination)|adverse determination",
    "records": r"(?:request|authorization) (?:for|to)(?: the)? (?:release|disclos\w+|obtain)(?: of)?|(?:medical )?records? request|request for (?:\w+ ){0,2}records?|release of (?:medical |health |patient )?(?:information|records?)|(?:send|forward|fax|provide)(?: us)? (?:\w+ ){0,4}records?",
    "report": r"(?:consult(?:ation)?|operative|pathology|radiology|laboratory|lab|imaging|mri|ct|progress|procedure|surgical|final|test) (?:report|results?|notes?|letter)|report of (?:consultation|operation)|thank you for (?:referring|the referral|sending|allowing|your referral)|(?:^|\n)[ \t]*(?:impression|findings)[ \t]*:",
    "referral": r"(?:patient |new |specialist |ophthalmology |eye )?referral (?:form|letter|request|order|to ophthalmology)|(?:new )?(?:patient )?referral[ \t]*(?:\n|$)|reason for (?:the )?(?:referral|consult(?:ation)?)|please (?:see|evaluate)|(?:i am|we are|i'm) referring|refer(?:red|ral|ring)? (?:this patient )?to (?:you|your)|kindly (?:see|evaluate)",
}
_H = {k: re.compile(v, re.I) for k, v in _H.items()}
_AD = re.compile(r"(?:to be )?remov(?:ed?|al) from (?:our|this|the|future) (?:fax )?(?:list|faxes|mailings?)|opt[- ]?out of (?:future )?faxes|unsubscribe|limited[- ]time offer|special offer|act now|free quote|% off\b", re.I)
_URGENT = re.compile(r"\b(?:urgent(?:ly)?|stat|asap|as soon as possible|emergent(?:ly)?|emergency|same[- ]day|immediate(?:ly)?)\b", re.I)
_NOT_URGENT = re.compile(r"(?:\b(?:not|non|isn't|no)[- ]*|\[ ?\] ?|☐ ?|\( ?\) ?|□ ?)$", re.I)
_LINE = r"[ \t]*:[ \t]*(?P<v>[^\n]*)"
_REASON = re.compile(r"(?:^|\n|  )[ \t]*(?:reason(?: for (?:the )?(?:referral|visit|consult(?:ation)?))?|chief complaint|clinical question)" + _LINE, re.I)
_DIAGNOSIS = re.compile(r"(?:^|\n|  )[ \t]*(?:diagnos[ie]s|dx)" + _LINE, re.I)
_DRUG = re.compile(r"(?:^|\n|  )[ \t]*(?:medication|drug|prescription|rx|medicine)(?: name)?" + _LINE, re.I)
_FROM = re.compile(r"(?:^|\n|  )[ \t]*(?:referring (?:provider|physician|doctor|clinician)(?: name)?|referred by|from|requesting (?:provider|physician)|pharmacy(?: name)?|sincerely,?|signed(?: by)?|insurance company|health plan)" + _LINE, re.I)
_NAMES = r"[A-Z][\w'’.-]*(?: [A-Z][\w'’.-]*)"
_DOCTOR = re.compile(rf"(?:[Dd][Rr]\.? (?P<n>{_NAMES}{{0,3}})|(?P<m>{_NAMES}{{0,3}}?),? (?:M\.?D|D\.?O|O\.?D)\b)")
_PHONE = re.compile(r"(?:^|\n|  |\t)[ \t]*(?:patient(?:['’]?s)? (?:phone|tel(?:ephone)?|cell|mobile)|(?:home|cell|mobile) ?(?:phone|tel)?|best (?:phone|number))(?: number| no\.?)?[ \t]*:?[ \t]*(?P<v>\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4})(?!\d)", re.I)
_SEX = re.compile(r"(?<![A-Za-z])(?:sex|gender)[ \t]*:[ \t]*(?P<v>female|male|f|m)(?![A-Za-z/])", re.I)
_MEMBER = re.compile(r"(?<![A-Za-z])(?:member|policy|subscriber)(?: id)?(?: number| no\.?| #)?[ \t]*[:#][ \t]*(?P<v>(?=[A-Z0-9-]*\d)[A-Z0-9-]{5,20})(?![A-Z0-9])", re.I)
_INSURANCE = re.compile(r"(?:^|\n|  )[ \t]*(?:(?:primary )?insurance(?: (?:company|plan|carrier))?|payer)" + _LINE, re.I)


def _value(rx, text: str, most=160) -> str | None:
    for m in rx.finditer(text):
        v = re.split(r" {2,}|\t", m["v"].strip())[0] if m["v"].strip() else text[m.end():].lstrip("\n").split("\n", 1)[0].strip()
        if v and len(v) > 1:
            return " ".join(v.split())[:most]
    return None


def _kind(text: str) -> str | None:
    """Only when one kind speaks: the first line with a heading decides, else the whole paper must name one kind alone."""
    for line in [x for x in text.split("\n") if x.strip()][:8]:
        if "fax" in line.lower() and ":" in line:
            continue
        if len(hits := {k for k, rx in _H.items() if rx.search(line)}) == 1 and len(line.split()) < 9:
            return hits.pop()
        if len(hits) > 1:
            return None
    hits = {k for k, rx in _H.items() if rx.search(text)}
    return hits.pop() if len(hits) == 1 else None


def doctor(text: str) -> str | None:
    """"Dr. Ada Lee": whoever is named as the sender and is surely a doctor."""
    for m in _FROM.finditer(text):
        v = m["v"].strip() or text[m.end():].lstrip("\n").split("\n", 1)[0].strip()
        if d := _DOCTOR.match(v):
            return ("Dr. " + re.sub(r",? (?:M\.?D|D\.?O|O\.?D)\.?$", "", d["n"] or d["m"]).strip(" ,."))[:80]
    return None


def read(texts: list[str], today: dt.date) -> dict:
    """{"kind", "pages": [{"names", "dobs", "unread", "spoken_of"}], "readable", and what a form or a task is filled with}. Days as dt.date."""
    texts = [t.replace(" ", " ") for t in texts]
    whole = "\n".join(texts)
    pages = [_page(t, today) for t in texts]
    kind, urgent = _kind(whole), False
    if _AD.search(whole) and not any(p["names"] or p["dobs"] for p in pages) and kind is None:
        kind = "ad"
    for m in _URGENT.finditer(whole):
        urgent = urgent or not _NOT_URGENT.search(whole[max(0, m.start() - 8):m.start()])
    sex, member, phone = _SEX.search(whole), _MEMBER.search(whole), _PHONE.search(whole)
    return {"kind": kind, "pages": pages, "readable": [len(re.findall(r"\w{2,}", t)) > 5 for t in texts], "urgent": urgent and kind != "ad", "doctor": doctor(whole),
            "reason": _value(_REASON, whole) or _value(_DIAGNOSIS, whole), "drug": _value(_DRUG, whole), "from": _value(_FROM, whole, 80),
            "phone": phone and phone["v"], "sex": sex and sex["v"][0].upper(), "member": member and member["v"], "insurance": _value(_INSURANCE, whole, 80)}


def people(pages: list[dict], which: list[int]) -> tuple[dict | None, list[str]]:
    """Who these pages name: ({"first_name", "last_name", "dob"}, []) when it is one person with one birthday, else what is unsure, in plain words."""
    names, dobs, doubts = [], set(), []
    for i in which:
        p = pages[i]
        names += [n for n in p["names"] if not any(same(n, x) for x in names)]
        dobs |= set(p["dobs"])
        if p["unread"]:
            doubts.append(f"Page {i + 1}: a birthday on it cannot be read for certain.")
    if len(names) > 1:
        doubts.append("It names more than one patient: " + ", ".join(f"{a} {b}" for a, b in names[:4]) + ".")
    if len(dobs) > 1:
        doubts.append("It holds more than one birthday: " + ", ".join(f"{d:%m/%d/%Y}" for d in sorted(dobs)[:4]) + ".")
    who = {"first_name": names[0][0], "last_name": names[0][1], "dob": next(iter(dobs)) if len(dobs) == 1 else None} if len(names) == 1 else None
    if who:
        last = {w.lower().strip(".'’") for w in re.findall(r"[^\s-]+", who["last_name"] + " " + who["first_name"])} | {who["last_name"].lower()}
        other = sorted({s for i in which for s in pages[i]["spoken_of"] if s.lower() not in last and not last & set(re.split(r"[-]", s.lower()))})
        if other:
            doubts.append("It also speaks of somebody else: " + ", ".join(other[:4]) + ".")
    return who, doubts


def same(a: tuple, b: tuple) -> bool:
    """One person written twice on one paper: the same last name, and the same first name, with or without what stands behind it."""
    x, y = (re.findall(r"\w+", n[0].lower()) for n in (a, b))
    return re.sub(r"\W", "", a[1].lower()) == re.sub(r"\W", "", b[1].lower()) and x[:1] == y[:1] and (len(x) < 2 or len(y) < 2 or x[1][0] == y[1][0])
