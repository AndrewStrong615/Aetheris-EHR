"""What a paper from outside says about itself: whose it is, what it is, who sent it. Pure: the words of its pages go in, nothing is looked up and nothing is decided here (app/documents.py).

A PAPER ON THE WRONG CHART IS THE FAULT THAT HARMS, so a person files every paper. What is read here only saves typing, and it is turned round: whatever speaks of people and is NOT understood is said
(`odd`). "Sure" is a name only behind a label that says "patient"; "Name:", "RE:", "Member:" may be the mother, the insured or the sender. A word for another person (guardian, spouse, donor), a label whose
name could not be read, a date nobody explains, a page that names nobody: each one is a sentence that a person ticks. A first version listed what may be wrong and a reviewer walked past it with 43 of 56
papers about two people. To understand more add a label or a whole heading, never a rule that guesses."""
import datetime as dt
import re
import unicodedata

from . import call_words

KINDS = {"referral": "Referral", "report": "Report", "refill": "Refill request", "insurer": "Insurer's letter", "records": "Request for records", "other": "Something else"}
CUT = "\u241e not read to its end"      # pdf_pages.py puts it behind a page that holds too many words

_GAP = r"(?:^|(?<=[|;\t*•])|(?<=  )|(?<=, )|(?<=\) )|(?<=\* ))[ \t]*"      # a label stands at the beginning of a line or behind a gap: "Referring Physician Name:" is no patient
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_DATE = r"(?:(?P<m>\d{1,2})[-/. ](?P<d>\d{1,2})[-/. ](?P<y>\d{4}|\d{2})|(?P<y2>\d{4})-(?P<m2>\d{1,2})-(?P<d2>\d{1,2})|(?P<w>[A-Z][A-Za-z]{2,8})\.? (?P<d3>\d{1,2})(?:st|nd|rd|th)?,? (?P<y3>\d{4})|(?P<d4>\d{1,2})(?:st|nd|rd|th)?[- ](?P<w4>[A-Z][A-Za-z]{2,8})\.?,?[- ](?P<y4>\d{4}))(?!\w)"
_BIRTH = r"(?<![A-Za-z])(?:d\.?[ ]?[o0]\.?[ ]?b\.?|date of birth|birth[ ]?date|birthday|birth|born(?: on)?|y\.?o\.?b\.?)(?![A-Za-z])"
_BORN = re.compile(_BIRTH + r"(?:[ \t]*(?:[/&][ \t]*(?:age|sex)|\([^)\n\d]{1,16}\)))?[ \t]*[-:;#(]*[ \t]*" + _DATE, re.I)
_ANY_BORN, _ANY_DATE = re.compile(_BIRTH, re.I), re.compile(r"(?<![\w/.-])" + _DATE)
_KNOWN_DATE = re.compile(r"(?i)\b(?:surg\w*|operat\w*|visit\w*|seen|dates?|since|collected|onset|admi\w+|discharge\w*|diagnos\w*|started|stopped|service|exam\w*|last|first|printed|effective|expires?|reported|removed|completed|scan\w*|mri|ct|oct|x-?ray|iop|"
                         r"injection\w*|laser|filled|written|ordered|refill\w*|received|signed|sent|from|until|through|history|hx|s/p|policy|issued|rx|lab\w*|results?|test\w*|in|on|phone|tel|fax)\b")
_STOP = re.compile(r"\t| {2,}|[|;(\[]|\d|(?<![A-Za-z])(?:d\.?[o0]\.?b|date of birth|birth|born|sex|gender|phone|tel|mrn|id|age|acct|account|address|ssn|m/f|date|policy|insurance|male|female|hx|home|cell|mobile|work|referring|provider|physician|primary|member|guarantor|patient|first name|mi|and|or|for)(?![a-z])", re.I)
_WORD = r"[^\W\d_](?:[^\W\d_]|['’.-])*"
_NAME = re.compile(rf"{_WORD}(?:[ ,]+{_WORD}){{1,4}}")
_SMALL = frozenset("is an a was were has had have with of in on to at by from who whose this that these his her she he they it not no will may should would can could must presents reports states denies seen complains old year years "
                   "here there when if but because please was our we i as be been are also".split())
_NO_NAME = _SMALL | frozenset("referral referrals refill request report records results result consult consultation consultative note notes letter your our mutual patient patients the new urgent visit appointment prior authorization approval denial claim "
                     "medical eye eyes exam examination surgery cataract glaucoma retina retinal evaluation follow up lab labs laboratory pathology imaging mri ct scan prescription renewal notice information unknown name "
                     "see attached above below listed various list schedule enclosed fax message pending none n/a physician doctor provider clinic pharmacy insurance information demographics demographic education history care portal "
                     "services details data instructions consent summary record chart case diagnosis treatment plan safety experience satisfaction financial".split())
_TITLE = re.compile(r"^(?:mr|mrs|ms|miss|mx)\b\.?\s*", re.I)
_DEGREE = re.compile(r"(?:^|[\s,])(?:m\.?d|d\.?o|o\.?d|ph\.?d|f\.?a\.?c\.?s|n\.?p|p\.?a(?:-?c)?|r\.?n)\.?(?=$|[\s,])|^\s*dr\b", re.I)
_SUFFIX = re.compile(r"^(?:jr|sr|ii|iii|iv)\.?$", re.I)
_PARTICLE = frozenset("de la del los las van von der den di da dos do du le el bin al y ter zu".split())
_SPOKEN_OF = re.compile(r"(?<![A-Za-z])(?P<t>Mr|Mrs|Ms|Miss|Mx)\.? (?:[A-Z][\w'’-]*\.? ){0,2}(?P<n>[A-Z][\w'’-]+)")
# A word for somebody beside the patient. "Subscriber ID: 12" and "Relationship to patient: self" are none; a family's diseases are left out before (_FAMILY).
_ROLE = re.compile(r"(?<![A-Za-z])(?:guardians?|parents?|mother|father|mom|dad|spouse|wife|husband|child|daughter|sons?|dependents?|dependants?|subscriber|policy[ -]?holder|cardholder|guarantor|resident|donor|responsible part(?:y|ies)|responsible person|emergency contacts?|"
                   r"power of attorney|poa|picked up by|relationship|relation to|insured|caregiver|caretaker|sisters?|brothers?|siblings?|twins?|baby|newborn|infant|next of kin|beneficiary|recipient|claimant|client|on behalf of|grand\w+|aunt|uncle|cousin|niece|nephew)"
                   r"(?![A-Za-z])(?!['’]?s? *(?:id\b|#|number|no\.|group))(?! *(?:to (?:the )?patient)? *: *self\b)", re.I)
_FAMILY = re.compile(r"(?im)^[ \t]*(?:family (?:ocular |eye |medical )?history|fhx?|fam hx)\b[^\n]*$")
# Every place where a paper may say whose it is. The value is read behind it; what cannot be read is said.
_PERSON = re.compile(r"(?<![A-Za-z])(?P<w>p[a4]t[il1!|][e3]n[tl]s?|pts?|pacientes?|client|resident|beneficiary|recipient|claimant|baby|child)(?P<x>['’]?s)?(?![A-Za-z'’])", re.I)
_TAIL = re.compile(r"(?P<name>[ \t]+(?:full |legal )?names?)?(?P<both>[ \t]*[/&][ \t]*[A-Za-z]+)?(?P<n>[ \t]*#?\d{1,2}(?=[ \t]*[:.)]))?(?:[ \t]*\([^)\n]{1,40}\))?[ \t]*(?P<sep>[:;#]|[-–](?=[ \t]))?", re.I)
_ABOUT_THEM = re.compile(r"[ \t]*(?:first|last|middle|phone|tele?\w*|cell|mobile|home|address|id|ident\w*|number|no|dob|d\.o|date|birth\w*|sex|gender|age|information|info|demographics?|details|data|portal|education|instructions?|care|referral|history|account|acct|mrn|e-?mail|signature|consent|"
                         r"insurance|language|preferred|initials|weight|height|status|type|services?|relations|safety|satisfaction|experience|summary|records?|chart|visit|class|location|complaint|needs|instructed|request|contact)\b", re.I)
_OTHER_LABEL = re.compile(_GAP + r"(?P<w>name of (?:the )?patient|member(?: name)?|re|regarding|subject|(?:full |legal )?name|name of (?:the )?\w+)[ \t]*(?:\([^)\n]{1,40}\))?[ \t]*:[ \t]*(?P<v>[^\n]*)", re.I | re.M)
_PROSE_BEFORE = re.compile(r"(?:this|your|the|our|my|each|every|a|an|new|pleasant|said|mutual|former|for|of|to|by|with|as|other|any|all|no)[ \t]+$", re.I)
_FIRST, _LAST = (re.compile(rf"(?:^|(?<=\n)|(?<=\t)|(?<=  ))[ \t]*(?:patient(?:['’]?s)?[ \t]+)?{w}(?:[ \t]+name)?[ \t]*:[ \t]*(?P<v>[^\n\t]*?)(?=[ ]{{2,}}|[ \t]*\b(?:first|last|middle|mi)\b(?: name)?[ \t]*:|\t|\n|$)", re.I) for w in ("(?:first|given)", "(?:last|family|sur)"))


def day(m, today: dt.date) -> dt.date | None:
    """A birthday that can be only one day; 3/4/25 can be 1925 or 2025 and is none."""
    y, mo, d = m["y"] or m["y2"] or m["y3"] or m["y4"], m["m"] or m["m2"] or m["w"] or m["w4"], m["d"] or m["d2"] or m["d3"] or m["d4"]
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
    for rx, short in ((r"2nd", "II"), (r"3rd", "III"), (r"junior", "Jr"), (r"senior", "Sr")):
        said = re.sub(rf"(?<=[A-Za-z,] ){rx}(?![A-Za-z])", short, said, flags=re.I)
    said = said.strip()
    if cut := _STOP.search(said):
        said = said[:cut.start()]
    said = re.split(r"\s\S+:|[/&+]", said)[0]      # the next label of the form, or a second person
    said = _TITLE.sub("", said.strip(" .,-:_*"))
    if _DEGREE.search(said) or not _NAME.fullmatch(said):
        return None
    if said.isupper():      # a form in capitals
        said = re.sub(r"[^\W\d_]+", lambda m: m[0].capitalize(), said)
    words = re.findall(r"[^\s,]+", said)
    if any(w.lower().strip(".") in _NO_NAME for w in words) or not all(w[0].isupper() or w in _PARTICLE for w in words) or not words[-1][0].isupper():
        return None
    last = ""
    if words and _SUFFIX.match(words[-1]):
        last = " " + words.pop()
    if "," in said and len(words) > 1:
        head = re.findall(r"[^\s,]+", said.split(",")[0])
        if len(head) < len(words):
            return " ".join(words[len(head):]), " ".join(head) + last
    at = next((i for i, w in enumerate(words) if i and w in _PARTICLE), len(words) - 1)      # Maria | de la Cruz
    return (" ".join(words[:at]), " ".join(words[at:]) + last) if len(words) > 1 else None


def _second(said: str) -> bool:
    """"Nora Examplewood and Otto Beispiel", "... / Otto Beispiel": somebody else behind the first name."""
    return any(name(x) for x in re.split(r"\band\b|[/&+;]", said)[1:])


def _looks_like(said: str) -> bool:
    return sum(w[0].isupper() and w.lower().strip(".,") not in _NO_NAME for w in re.findall(rf"{_WORD}", said)) > 1


def _below(text: str, at: int) -> str:
    return text[at:at + 500].lstrip("\n\t ").split("\n", 1)[0]


def _page(text: str, today: dt.date) -> dict:
    """{"names", "sure" = those behind a label that says patient, "dobs", "dates" = days that may be a birthday, "odd" = what speaks of people and was not understood, "spoken_of", "sex", "top" = lines where a name may stand by itself}"""
    names, sure, odd = [], [], []

    def add(n, certain=False):
        if n not in names:
            names.append(n)
        if certain and n not in sure:
            sure.append(n)

    def say(x):
        if x not in odd:
            odd.append(x)
    unread = "a patient's name on it could not be read"
    for m in _PERSON.finditer(text):
        t = _TAIL.match(text, m.end())
        rest, sep, word = text[t.end():t.end() + 300].split("\n", 1)[0], t["sep"], m["w"].lower()
        patient = word in ("patient", "pt")
        before = text[max(0, m.start() - 200):m.start()].rsplit("\n", 1)[-1]
        gap = not before.strip() or bool(re.search(r"(?:[|;\t*•]|  |, |\) )[ \t]*$", before))
        if not t["name"] and not sep and _ABOUT_THEM.match(text, t.end()) or sep == "#" and re.match(r"[ \t]*[A-Z]{0,3}\d", rest):      # "Patient phone", "Patient # 123"
            continue
        if re.search(r"relation(?:ship)? to (?:the )?$", before, re.I):      # said as a role
            continue
        if not rest.strip():
            if not sep and not t["name"] and not gap:      # the word ends a line of a sentence
                continue
            below = _below(text, t.end())
            if n := name(below):
                add(n, patient and gap and sep == ":" and not (t["both"] or t["n"]))
            elif sep or t["name"] or _looks_like(below) and ":" not in below:
                say(unread)
            continue
        if n := name(rest):
            add(n, patient and gap and sep == ":" and not (t["both"] or t["n"] or m["x"] and not t["name"]))
            if _second(rest):
                say("it names a second person beside the patient")
        elif (sep or t["name"]) and not (_PROSE_BEFORE.search(before) and rest.lstrip()[:1].islower()) or not sep and _looks_like(rest[:40]):
            say(unread)
    for m in _OTHER_LABEL.finditer(text):
        if re.match(r"name of (?:the )?(?!patient)", m["w"], re.I) and not name(m["v"]):
            continue
        v = m["v"] if m["v"].strip() else _below(text, m.end())      # the value stands below its label
        if n := name(v):
            add(n, "patient" in m["w"].lower())
            if _second(v):
                say("it names a second person beside the patient")
        elif _looks_like(v) and not _DEGREE.search(v):
            say(f"what stands behind “{m['w']}” could not be read for certain")
    first, last = ([m["v"].strip() for m in rx.finditer(text) if m["v"].strip()] for rx in (_FIRST, _LAST))
    if first or last:
        if len(first) == len(last) == 1 and (n := name(f"{last[0]}, {first[0]}")):
            add(n, True)
        else:
            say(unread)
    days = []
    for m in _BORN.finditer(text):
        days.append(day(m, today))
        if n := name(text[max(0, m.start() - 200):m.start()].rsplit("\n", 1)[-1].strip(" \t(,-")):      # "Examplewood, Nora  DOB 3/4/1950"
            add(n)
    if len(days) != len(_ANY_BORN.findall(text)) or None in days:      # it may be another one
        say("a birthday on it cannot be read for certain")
    dates = set()      # an old day that nothing explains: "Otto Beispiel 3/4/1950", "DOB: 3/4/1950 and 5/6/1960"
    t = _BORN.sub(" ", text)
    for m in _ANY_DATE.finditer(t):
        line = t[max(0, m.start() - 80):m.start()].rsplit("\n", 1)[-1] + " " + t[m.end():m.end() + 80].split("\n", 1)[0]
        if (on := day(m, today)) and on < today - dt.timedelta(days=730) and not _KNOWN_DATE.search(line):
            dates.add(on)
    own = _FAMILY.sub(" ", text)
    if roles := sorted({" ".join(m[0].lower().split()) for m in _ROLE.finditer(own)}):
        say("it also speaks of somebody else (" + ", ".join(roles[:4]) + ")")
    if text.endswith(CUT):
        say("it holds so many words that it was not read to its end")
    lines = [x.strip() for x in text.split("\n") if x.strip()]
    sex = {m["v"][0].upper() for m in _SEX.finditer(text)}
    return {"names": names, "sure": sure, "dobs": sorted({d for d in days if d}), "dates": sorted(dates - {d for d in days if d}), "odd": odd, "sex": sorted(sex), "top": lines[:3] + lines[-2:],
            "spoken_of": sorted({(m["n"], {"mr": "M", "mx": ""}.get(m["t"].lower(), "F")) for m in _SPOKEN_OF.finditer(text)}), "readable": len(re.findall(r"\w{2,}", text)) > 5}


_H = {      # headings and whole phrases that say what a paper is
    "refill": r"refill (?:request|authorization|reminder|renewal)|(?:prescription|rx|medication) (?:renewal|refill)|renewal request|request(?:s|ing)? (?:a |for )?(?:\w+ )?refills?",
    "insurer": r"prior auth(?:orization)? (?:approv\w+|denial|denied|determination|decision|notice|number)|notice of (?:approval|denial|determination|adverse)|authorization (?:number|approval|has been)|explanation of benefits|coverage (?:decision|determination)|adverse determination",
    "records": r"(?:request|authorization) (?:for|to)(?: the)? (?:release|disclos\w+|obtain)(?: of)?|(?:medical )?records? request|request for (?:\w+ ){0,2}records?|release of (?:medical |health |patient )?(?:information|records?)|(?:send|forward|fax|provide)(?: us)? (?:\w+ ){0,4}records?",
    "report": r"(?:consult(?:ation)?|operative|pathology|radiology|laboratory|lab|imaging|mri|ct|progress|procedure|surgical|final|test) (?:report|results?|notes?|letter)|report of (?:consultation|operation)|thank you for (?:referring|the referral|sending|allowing|your referral)|(?:^|\n)[ \t]*(?:impression|findings)[ \t]*:",
    "referral": r"(?:patient |new |specialist |ophthalmology |eye )?referral (?:form|letter|request|order|to ophthalmology)|(?:new )?(?:patient )?referral[ \t]*(?:\n|$)|reason for (?:the )?(?:referral|consult(?:ation)?)|please (?:see|evaluate)|(?:i am|we are|i'm) referring|refer(?:red|ral|ring)? (?:this patient )?to (?:you|your)|kindly (?:see|evaluate)",
}
_H = {k: re.compile(v, re.I) for k, v in _H.items()}
_RESULT = re.compile(_H["report"].pattern + r"|\b(?:impression|findings|biopsy|pathology|(?:mri|ct|lab|test)\b[^\n]{0,20}:)", re.I)
_AD = re.compile(r"(?:to be )?remov(?:ed?|al) from (?:our|this|the|future) (?:fax )?(?:list|faxes|mailings?)|opt[- ]?out of (?:future )?faxes|unsubscribe|limited[- ]time offer|special offer|act now|free quote|% off\b", re.I)
_URGENT = re.compile(r"\b(?:urgent(?:ly)?|stat|asap|as soon as possible|emergent(?:ly)?|emergency|same[- ]day|immediate(?:ly)?)\b", re.I)
_NO_ALARM = re.compile(r"(?i:emergency (?:contact|phone|name|number))|(?:Emergency|EMERGENCY) (?i:department|dept|room|medicine|physicians?|services)\b|(?<=[A-Za-z] )(?:Urgent Care|URGENT CARE)\b")      # a form's label, the name of a practice
_SPEED = re.compile(r"\b(?:routine|urgent|stat|emergent|asap|standard|normal|elective|non-urgent|emergency)\b", re.I)
_LINE = r"[ \t]*:[ \t]*(?P<v>[^\n]*)"
_REASON = re.compile(r"(?:^|\n|  )[ \t]*(?:reason(?: for (?:the )?(?:referral|visit|consult(?:ation)?))?|chief complaint|clinical question)" + _LINE, re.I)
_DIAGNOSIS = re.compile(r"(?:^|\n|  )[ \t]*(?:diagnos[ie]s|dx)" + _LINE, re.I)
_DRUG = re.compile(r"(?:^|\n|  )[ \t]*(?:medications?|drugs?|prescriptions?|rx|medicines?)(?: names?| requested)?(?: ?#?\d)?" + _LINE, re.I)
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
            kind = hits.pop()      # "Records request fulfilled", and then the MRI: filed as a request, no doctor would ever read it
            return None if kind in ("records", "insurer", "refill") and _RESULT.search(text) else kind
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


def _urgent(text: str) -> bool:
    """A word that says it is urgent, unless it surely does not: "not urgent", an empty box beside it, the name of a practice."""
    for m in _URGENT.finditer(text):
        start, end = text.rfind("\n", 0, m.start()) + 1, text.find("\n", m.end())
        line, before, after = text[start:end if end > 0 else len(text)], text[max(start, m.start() - 80):m.start()], text[m.end():end if end > 0 else len(text)]      # only what stands right before the word counts: a page of boxes is one long line
        if _NO_ALARM.match(text, m.start()) or re.search(r"\b(?:not|non|isn['’]t|no)[- ](?:an? )?$", before, re.I):
            continue
        box, word = re.search(r"\[[ xX✓]?\]|\([ xX✓]?\)|[☐☒☑□]", line), _SPEED.search(line)
        if box and word:
            mark = re.match(r"[ \t]*(\[[ xX✓]?\]|\([ xX✓]?\)|[☐☒☑□])", after) if word.start() < box.start() else re.search(r"(\[[ xX✓]?\]|\([ xX✓]?\)|[☐☒☑□])[ \t]*$", before)
            if mark and not re.search(r"[xX✓☒☑]", mark[1]):
                continue
        return True
    return False


def alarming(text: str) -> list[str]:
    """What a doctor must hear of today, wherever it stands on the paper (app/call_words.py), sentence by sentence."""
    out = []
    for part in re.split(r"(?<=[.!?])\s+|\n\s*\n|\n(?=[^\n:]{1,40}:)", text):
        part = " ".join(part.split())
        for at in range(0, len(part), 400):      # a page without a full stop, in pieces that overlap
            out += [w for w in call_words.strongest(part[max(0, at - 100):at + 400]) if w not in out]
    return out


def _drugs(text: str) -> str | None:
    """Every medicine of a request, also a list below the label: a second one left out would never be refilled."""
    found = []
    for m in _DRUG.finditer(text):
        v = [re.split(r" {2,}|\t", m["v"].strip())[0]] if m["v"].strip() else []
        for line in [] if v else text[m.end():].lstrip("\n").split("\n"):
            if not line.strip() or re.match(r"[ \t]*[A-Za-z ]{2,30}:", line) or v and not re.match(r"[ \t]*(?:\d{1,2}[.)]|[-*•])", line):
                break
            v.append(re.sub(r"^[ \t]*(?:\d{1,2}[.)]|[-*•])[ \t]*", "", line))
        found += [x for x in (" ".join(x.split()) for x in v) if len(x) > 1 and x not in found]
    said = "; ".join(found)
    return (said if len(said) <= 250 else said[:210].rsplit(";", 1)[0] + "; and more: read the paper") if found else None


def read(texts: list[str], today: dt.date) -> dict:
    """{"kind", "pages" (_page), "readable", and what a form or a task is filled with}. Days as dt.date."""
    texts = [unicodedata.normalize("NFC", t).replace("\u00a0", " ") for t in texts]
    whole = "\n".join(texts)
    pages = [_page(t, today) for t in texts]
    kind, urgent, reason = _kind(whole), _urgent(whole), _value(_REASON, whole) or _value(_DIAGNOSIS, whole)
    words = alarming(whole) if kind in ("referral", "report", None) else []
    if _AD.search(whole) and not any(p["names"] or p["dobs"] or p["odd"] for p in pages) and kind is None and not words and not urgent:
        kind = "ad"
    sex, member, phone = _SEX.search(whole), _MEMBER.search(whole), _PHONE.search(whole)
    return {"kind": kind, "pages": pages, "readable": [p["readable"] for p in pages], "urgent": urgent, "words": words, "doctor": doctor(whole), "reason": reason, "drug": _drugs(whole), "from": _value(_FROM, whole, 80),
            "phone": phone and phone["v"], "sex": sex and sex["v"][0].upper(), "member": member and member["v"], "insurance": _value(_INSURANCE, whole, 80)}


def bare(pages: list[dict], which: list[int]) -> list[int]:
    """The pages among these that name nobody, beside ones that do. The patient's own name as a line of its own at the top or the bottom ("Nora Examplewood, page 2") names them."""
    own = {" ".join(re.findall(r"\w+", x.lower())) for i in which for a, b in pages[i]["names"] for x in (f"{a} {b}", f"{b} {a}")}
    return [i for i in which if not pages[i]["names"] and not any((t := " ".join(re.findall(r"\w+", line.lower()))) == x or t.startswith(x + " ") for line in pages[i]["top"] for x in own)]


def people(pages: list[dict], which: list[int]) -> tuple[dict | None, list[str]]:
    """Who these pages name: {"first_name", "last_name", "dob", "sure"} when it is one person, and everything that is unsure about it, in plain words. Pages that name nobody: bare()."""
    names, dobs, doubts = [], set(), []
    for i in which:
        p = pages[i]
        names += [n for n in p["names"] if not any(same(n, x) for x in names)]
        dobs |= set(p["dobs"])
        doubts += [f"Page {i + 1}: {x}." for x in p["odd"]]
    for i in which:
        doubts += [f"Page {i + 1}: nothing says whose day {d:%m/%d/%Y} is. Is it somebody else's birthday?" for d in pages[i]["dates"] if d not in dobs][:2]
    if len(names) > 1:
        doubts.append("It names more than one patient: " + ", ".join(f"{a} {b}" for a, b in names[:4]) + ".")
    if len(dobs) > 1:
        doubts.append("It holds more than one birthday: " + ", ".join(f"{d:%m/%d/%Y}" for d in sorted(dobs)[:4]) + ".")
    who = {"first_name": names[0][0], "last_name": names[0][1], "dob": next(iter(dobs)) if len(dobs) == 1 else None} if len(names) == 1 else None
    if who:
        last = {w.lower().strip(".'’") for w in re.findall(r"[^\s-]+", who["last_name"] + " " + who["first_name"])} | {who["last_name"].lower()}
        mine = lambda s: s.lower() in last or last & set(s.lower().split("-"))      # noqa: E731
        spoken = [(s, x) for i in which for s, x in pages[i]["spoken_of"]]
        if other := sorted({s for s, _ in spoken if not mine(s)}):
            doubts.append("It also speaks of somebody else: " + ", ".join(other[:4]) + ".")
        if len({x for s, x in spoken if mine(s) and x}) > 1:
            doubts.append(f"It speaks of Mr. and of Mrs. or Ms. {who['last_name']}.")
    return who, doubts


def sure(pages: list[dict], which: list[int]) -> bool:
    """Somewhere a label says "patient" in front of the name."""
    return any(pages[i]["sure"] for i in which)


def sexes(pages: list[dict], which: list[int], last_name: str) -> set[str]:
    return {x for i in which for x in pages[i]["sex"]} | {x for i in which for s, x in pages[i]["spoken_of"] if x and s.lower() in last_name.lower().split()}


def same(a: tuple, b: tuple) -> bool:
    """One person written twice on one paper: the same last name, and the same first name, with or without what stands behind it."""
    x, y = (re.findall(r"\w+", n[0].lower()) for n in (a, b))
    return re.sub(r"\W", "", a[1].lower()) == re.sub(r"\W", "", b[1].lower()) and x[:1] == y[:1] and (len(x) < 2 or len(y) < 2 or x[1][0] == y[1][0])
