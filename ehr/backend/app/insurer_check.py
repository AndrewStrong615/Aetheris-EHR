"""What does the insurer need for Eylea? (the visit assistant; look_up.py calls it).

An insurer wants to see a diagnosis for that eye, numbers, what was tried before and why it was stopped. All of it stands somewhere in the chart, and what is missing was noticed weeks later, by the letter of
refusal. Here the same rows that signing puts on the sheet for the insurer (papers.sheet) are shown while the patient is still there, and first of all what is NOT among them.

It never says that the insurer will pay, that the patient "meets" or "has failed" anything, or that the record is enough: the insurer's rules are not known here, and the page says so. A question counts only
as a whole known wording with ONE drug or treatment we know (add wordings, never let an unknown word pass). Pure: the public demo runs this same code.
"""
import datetime as dt
import re
from itertools import count

from . import cds, letters, paper_words, papers, spelling
from .look_up import _EYE, _day, _on

I = re.I      # noqa: E741
MOST = {"measured": 3, "treatments": 8, "tried": 12, "said": 6, "reads": 4, "corrections": 8}      # on the page; the sheet itself holds every row
_WHO = r"(?:she|he|they|the patient|this patient)"
_HERS = r"(?:the |her |his |their |my |our |a |an |any |this |that )?"
_INS = rf"(?:{_HERS}{paper_words._INS})"
_AUTH = (r"(?:(?:(?:prior|pre)[ -]?)?auth(?:ori[sz]ation)?s?|preauth(?:ori[sz]ation)?s?|pre[ -]?cert(?:ification)?s?|(?:prior |insurance )?approval|pas?|p\.a\.)")
_RULES = r"(?:step[ -]?therapy(?: (?:requirements?|criteria|rules?))?|step edits?|(?:(?:insurance|insurer'?s?|coverage|payer|prior auth(?:orization)?|medical necessity|approval) )?(?:criteria|requirements?|rules)|medical necessity)"
_D = r"(?P<d>[a-z0-9][\w'().%/ -]{1,60}?)"
_OK = r"(?:approved|authori[sz]ed|covered|paid(?: for)?)"
_LATE = r"(?: (?:today|now|yet|again|at all|already|right now|currently|on file|here|this time|next time|please))*"
_FOR_AUTH = rf"{_HERS}{_AUTH}(?: (?:for|of|on) {_D})?"
def _form(w: str) -> re.Pattern:
    """A form may have several places for the drug: each gets a name of its own."""
    n = count()
    return re.compile(rf"(?:{re.sub(r'[(][?]P<d>', lambda m: f'(?P<d{next(n)}>', w)}){_LATE}", I)


FORMS = [_form(w) for w in (
    rf"what(?: else| more| all)? (?:does|do|will|would) {_INS} (?:still )?(?:need|want|require|ask for|look for|want to (?:see|know)|need to (?:see|know))(?: from (?:us|me))?(?: (?:for|about|before|to (?:approve|cover|authori[sz]e|pay for)) {_D})?",
    rf"what(?: else| more| all)? (?:do|does|would|will) (?:we|i|{_INS}) (?:still )?(?:need|have)(?: to (?:have|show|document|write|send|prove|do))? (?:for|to get) (?:{_FOR_AUTH}|{_D}(?: {_AUTH}| {_OK})?)(?: (?:by|from|with) {_INS})?",
    rf"what(?: else)? (?:is|are|was) (?:still )?(?:missing|needed|required|lacking)(?: in the (?:chart|record|note|notes))? (?:for|to get) (?:{_FOR_AUTH}|{_D} (?:{_AUTH}|{_OK}))",
    rf"(?:does|do|did|has|have|would|will|is|can) {_WHO} (?:already |now |still )?(?:meet|met|satisf(?:y|ied)|fulfill?(?:ed)?|pass(?:ed)?|complete[d]?|done|finished|fail(?:ed)?|need|qualif(?:y|ied) (?:for|under)|through|do) {_HERS}{_RULES}(?: (?:for|of|before) {_D})?",
    rf"(?:does|do|would|will|did) {_WHO} (?:now |already )?qualify for {_D}(?: (?:with|under|by|for) {_INS})?",
    rf"what(?: else| all| drugs?| medications?| medicines| drops| treatments?| injections?)? (?:has|have|had|did|does|do) (?:{_WHO}|we) (?:already |ever )?(?:try|tried|fail|failed|tried and failed|try and fail)(?: and failed)? (?:already )?(?:before|prior to) {_D}",
    rf"(?:is|are|was|were) (?:{_HERS}(?:documentation|charting|notes?|charts?|records?|paperwork|chart notes?)) (?:now |already )?(?:good enough|enough|sufficient|complete|ok|okay|adequate|good|fine) (?:for|to get) (?:{_FOR_AUTH}|{_D}(?: {_AUTH}| {_OK})?)",
    rf"(?:do|did) (?:we|i) (?:have|document(?:ed)?|show|write|chart) enough (?:for|to get) (?:{_FOR_AUTH}|{_D}(?: {_AUTH}| {_OK})?)",
    rf"(?:is|are|was|will|would) {_D} (?:be |still |already )?{_OK}(?: (?:by|with|through|under|for) (?:{_INS}|her|him|them))?",
    rf"(?:does|do|will|would|did) {_INS} (?:still |already )?(?:cover|pay for|approve|authori[sz]e) {_D}",
    rf"(?:do we have|have we got|is there|does {_WHO} have|has {_WHO} got|did we get|do i have|was there) {_HERS}{_AUTH} (?:on file |here )?(?:for|of|on) {_D}",
    rf"(?:when|until when) (?:does|did|is|will) {_HERS}{_AUTH} (?:for|of|on) {_D} (?:run out|expire|end|good until|valid until|up)",
    rf"(?:how long|until when) is {_HERS}{_AUTH} (?:for|of|on) {_D} (?:good|valid)(?: for)?",
    rf"(?:is|was|are|did) {_HERS}(?:{_AUTH} (?:for|of|on) {_D}|{_D} {_AUTH}) (?:still |already |ever )?(?:active|valid|good|current|approved|denied|in place|on file|expired|run out|through|done|get approved|come back|go through)",
    rf"(?:does|do|will|would) (?:(?:we|i|{_WHO}) (?:still )?need {_HERS}{_AUTH} (?:for|of|before|to (?:give|start|use|inject)) {_D}|{_D} (?:still )?(?:need|require) {_HERS}(?:{_AUTH}|{_RULES}))",
    rf"(?:{_RULES}|{_HERS}{_AUTH}) (?:for|of) {_D}|{_D} step[ -]?therapy",
    rf"(?:is|are|was) {_HERS}{_RULES} (?:documented|met|shown|fulfilled|clear)(?: (?:for|before) {_D})?",
    rf"why (?:would|did|might|will) {_INS} (?:deny|refuse|reject) {_D}")]
_POLITE = re.compile(r"^(?:(?:hey|ok|okay|and|so|please|well|now|then|can you|could you|just|tell me|show me|check|do you know|do we know|let me know|i need to know|i want to know|if|whether)\b[ ,]*)+|[ ,]*\b(?:please|thanks|thank you)$", I)
_IT = re.compile(r"(?:(?:the|her|his|their|this|that|these|those|today'?s|another|a|an|more|next|the next|her next|his next) )?(?:eye )?(?:injections?|shots?|drugs?|medicines?|medications?|treatments?|implants?|drops?|laser|it|this|that|these|them)(?: today)?", I)


def _thing(d: str) -> str | None:
    """The drug or treatment, if these words are one that we know and nothing else."""
    d = re.sub(r"^(?:(?:the|her|his|their|more|another|a|an|some|generic|starting|continuing|using|giving|getting) )+", "", " ".join(d.split()), flags=I)
    if not (m := paper_words._drug(d, 0)):
        return None
    form = re.match(r" (?:hd|pf|xe)\b| 8 ?mg\b", d[m[2]:], I)
    end = m[2] + (form.end() if form else 0)
    if paper_words._DOSE.match(d, end).end() != len(d):
        return None
    if re.search(r"\b(?:tablets?|pills?|capsules?|oral|by mouth)\b", d, I) and not cds.read(m[0]).ingredients & paper_words._BY_MOUTH:
        return None      # "timolol tablets" are not the drops
    name = spelling.RIGHT.get(m[0].lower(), m[0]) + (form[0] if form else "")
    return name[:1].upper() + name[1:]


_PAPER = re.compile(rf"\b(?:{paper_words._INS}|{_AUTH}|{_RULES}|documentation|charting|notes?|charts?|records?|paperwork)\b", I)      # "Is it covered?" may be the cornea


_ENOUGH = re.compile(r"what\b.* (?:do|does|would|will) (?:we|i|the|her|his|their|my|our)\b.* (?:need|have)\b|(?:do|did) (?:we|i)\b.* enough\b", I)      # "Do we have enough for Eylea today?" asks for the stock, unless it speaks of an insurer or of writing
_WRITING = re.compile(rf"{_PAPER.pattern}|\b(?:document(?:ed)?|show|prove|{_OK})\b", I)
_TAG = re.compile(r",\s*(?:right|correct|yes|no)\s*$|(?<=\w)\s+right\s*$", I)       # "Is Eylea approved, right?" names no eye


def _asked(question: str) -> tuple[str | None, set] | None:
    """What stands where the drug belongs (None: nothing), and the eyes that are named; None = no wording of ours."""
    t = " ".join(re.sub(r"[?.!]+\s*$", "", re.sub(r"[’‘]", "'", question)).replace(" - ", " ").split())
    while (s := _POLITE.sub("", t).strip(" ,")) != t:
        t = s
    if (tag := _TAG.search(t)) and (tag[0].lstrip().startswith(",") or re.match(r"(?:is|are|was|were|do|does|did|has|have|had|will|would|can)\b", t, I)):
        t = t[:tag.start()]
    t = re.sub(r"\b(?:in|on|of|for) (?=(?:both|each|either) eyes?\b)", "", t, flags=I)
    t, eyes = re.sub(r"\b(what|who|when|where|there|insurance|chart|documentation)'s\b", r"\1 is", t, flags=I), set()
    for eye, rx in _EYE:
        if rx.search(t):
            eyes.add(eye)
            t = " ".join(rx.sub(" ", t).split())
    t = re.sub(r"\s*,\s*(?=$)|(?<=\w),(?= )", "", t).strip(" ,")
    for rx in FORMS:
        if m := rx.fullmatch(t):
            d = next((x for x in m.groupdict().values() if x), None)
            if _ENOUGH.match(t) and not _WRITING.search(t):
                return None
            return (d, eyes) if d and not _IT.fullmatch(d.strip()) or _PAPER.search(t) else None
    return None


def understand(question: str) -> tuple[str | None, str | None] | None:
    """(the drug, its eye), either may be None because nobody said it; None = another question."""
    if not (asked := _asked(question)):
        return None
    d, eyes = asked
    eye = next(iter(eyes)) if len(eyes) == 1 else "OU" if eyes else None
    if d is None or _IT.fullmatch(d.strip()):
        return None, eye
    if name := _thing(d):
        return name, None if cds.read(name).ingredients & paper_words._BY_MOUTH else eye
    return None


def _candidates(chart: dict, eye: str | None) -> list[str]:
    """What the question may be about when it named no drug: the drugs injected here, the newest first."""
    out = []
    for t in sorted((t for t in chart["treatments"] if not t.get("removed_at") and t["drug"] and (eye in (None, "OU") or t["eye"] in (eye, "OU"))), key=lambda t: (str(t["done_on"]), str(t["drug"])), reverse=True):
        words = [*re.findall(r"\(([^)]+)\)", t["drug"]), re.sub(r"\([^)]*\)", " ", t["drug"])]
        if (name := next((n for w in words if (n := _thing(w))), None)) and name not in out:
            out.append(name)
    return out[:4]


def _rows(chart: dict) -> dict:
    """The rows of the chart as papers.sheet reads them out of the database."""
    signed = sorted((v for v in chart["encounters"] if v["status"] in ("signed", "billed")), key=lambda v: (v["date_of_service"], str(v.get("created_at") or ""), str(v["encounter_id"])))
    mine = {v["encounter_id"] for v in signed}
    return {"visits": [{"encounter_id": v["encounter_id"], "day": v["date_of_service"]} for v in signed],
            "notes": [{**n, "written": _day(n["created_at"])} for n in sorted(chart["notes"], key=lambda n: (n["version"], str(n.get("note_id")))) if n["encounter_id"] in mine and n["kind"] in ("signed", "amendment")],
            "given": sorted((t for t in chart["treatments"] if not t.get("removed_at")), key=lambda t: (str(t["done_on"]), t["name"], str(t["eye"]))),
            "listed": sorted(({**m, "since": _day(m["recorded_at"]), "until": _day(m.get("stopped_at")), "use_kind": m.get("use_kind"), "use_words": m.get("use_words"), "use_on": m.get("use_on")} for m in chart["medications"] if not m.get("mistake")),
                             key=lambda m: (str(m["recorded_at"]), m["name"], str(m["eye"]))),
            "scans": chart.get("scans") or [],
            "mistakes": [{**p, "ended": _day(p["ended_at"])} for p in sorted((p for p in chart["problems"] if p["status"] == "mistake" and p.get("code") and p.get("ended_at")), key=lambda p: str(p["ended_at"]))]}


def _ago(day: str, today: dt.date) -> str:
    n = (today - dt.date.fromisoformat(day)).days
    return "today" if n == 0 else "1 day ago" if n == 1 else f"{n} days ago"


def _span(first: str, last: str | None) -> str:
    a = _on(dt.date.fromisoformat(first))
    return a if last == first else f"{a} to {_on(dt.date.fromisoformat(last)) if last else 'now'}"


def _approvals(drug: str, eye: str | None, chart: dict, today: dt.date) -> tuple[list[str], list[str]]:
    """What was asked of an insurer, by the drug's NAME (one code is billed for every injection): about this product and eye | everything else on file, so that "nothing here" is never said beside an approval for
    the other eye, one without a drug, or one whose name we cannot read. Also the answers the front desk wrote down when it closed the task of an insurer's sheet."""
    out: tuple[list, list] = ([], [])
    for a in sorted(chart.get("prior_auths") or [], key=lambda a: (str(a["created_at"]), str(a["cpt_code"]), str(a["drug"])), reverse=True):
        name, end, typed = " ".join((a["drug"] or "").split()), a["valid_until"] and _day(a["valid_until"]), a.get("entered_by")
        sent = not typed and a.get("valid_from")               # the insurer's own electronic answer (ask_insurer.py)
        own = name and not papers.another(name, drug) and (eye not in ("OD", "OS") or a["eye"] in (eye, "OU", None))
        n = a.get("treatments_allowed")
        out[0 if own else 1].append(f"{name or 'No drug named'}{f', code {a['cpt_code']}' if a['cpt_code'] else ''}, {papers.EYES.get(a['eye'], 'no eye named')}: {a['status']} ({'letter entered' if typed else 'answered electronically' if sent else 'asked'} {_on(_day(a['created_at']))})"
                                    + (f", number {a['auth_number']}" if a["auth_number"] else "") + (f", by {a['payer_id']}" if (typed or sent) and a.get("payer_id") else "") + (f", for {n} treatment{'s' * (n > 1)}" if n else "")
                                    + (f", valid from {_on(_day(a['valid_from']))}" if a.get("valid_from") else "") + (f"{' until' if a.get('valid_from') else ', valid until'} {_on(end)}" + (", which is over" if end < today else "") if end else ""))
    for t in sorted(chart.get("tasks") or [], key=lambda t: (str(t.get("done_at") or t.get("created_at")), t["title"]), reverse=True):
        if not t["title"].startswith(papers.ANSWER) or t["status"] == "cancelled" and not t.get("resolution"):
            continue
        named = t["title"].removeprefix(papers.ANSWER)
        own = not papers.another(named, drug) and (eye not in ("OD", "OS") or t.get("eye") in (eye, "OU", None))
        last = (t.get("detail") or "").split("\n")[-1]          # an electronic answer that a person has to finish (ask_insurer.record)
        back = last if last.startswith(("The insurer wants more", "The insurer did not take", "The insurer's answer needs")) else None
        out[0 if own else 1].append(f"The insurer's answer about {named}: " + (f"not settled: {back}" if t["status"] == "open" and back else "still awaited" if t["status"] == "open" else f"“{t['resolution']}”, written {_on(_day(t['done_at']))}"))
    return out


def _cut(kind: str, lines: list, newest_last: bool = True) -> tuple[list, int]:
    n = MOST[kind]
    return (lines[-n:][::-1] if newest_last else lines[:n]), max(0, len(lines) - n)


def measured(m: dict) -> str:
    return ", ".join(x for x in (m["cc"] and f"{m['cc']} with correction", m["sc"] and f"{m['sc']} without correction", m["iop"] and f"pressure {m['iop']}") if x) + ("*" if m["corrected"] else "")


def _eye(e: dict, today: dt.date, purpose: str | None, drug: str, empty: bool) -> dict:
    parts = []

    def part(title, kind, rows, tell):
        shown, more = _cut(kind, rows) if kind else (rows, 0)
        if rows:
            parts.append({"title": title, "rows": [{"on": r.get("day"), "text": tell(r)} for r in shown], "more": more})
    part("Diagnoses in signed notes", None, e["diagnoses"], lambda d: f"{d['name']} ({d['code']}), {_span(d['first'], d['last'])}" + (f", {d['visits']} visits" if d["visits"] > 1 else ""))
    # what was tried comes right behind the disease: it is what is asked for most
    part(f"Other {purpose}, and those of the same kind on the medication list" if purpose else f"{drug} on the medication list", "tried", sorted(e["tried"], key=lambda t: (t["first"], t["text"])),
         lambda t: f"{t['text']}, {'' if t['first_known'] else 'before '}{_span(t['first'], t['last'])}" + (f": “{t['why']}”" if t["why"] else ""))
    part("What the signed notes say about how it went", "said", e["said"], lambda s: f"“{s['text']}”" + (" (names no eye)" if s["no_eye"] else ""))
    if e["measured"]:
        # vision and pressure each have a last day of their own; an older line that holds the last vision is shown, however many pressures came after it
        last = {k: next((m for m in reversed(e["measured"]) if any(m[x] for x in of)), None) for k, of in (("vision", ("cc", "sc")), ("pressure", ("iop",)))}
        kept = [m for m in e["measured"] if m in e["measured"][-MOST["measured"]:] or m in last.values()]
        parts.append({"title": "Vision and pressure at signed visits. Last " + ", last ".join(f"{k} {_ago(m['day'], today)}" for k, m in last.items() if m), "more": len(e["measured"]) - len(kept), "rows": []})
        parts[-1]["rows"] = [{"on": m["day"], "text": measured(m)} for m in reversed(kept)]
    folded: dict = {}
    for t in e["treatments"]:
        folded.setdefault(t["text"], []).append(t["day"])
    part("Treatments given", "treatments", sorted(({"text": k, "days": v} for k, v in folded.items()), key=lambda r: r["days"][-1]), lambda t: f"{t['text']}, {_span(t['days'][0], t['days'][-1])}" + (f", {len(t['days'])} times" if len(t["days"]) > 1 else ""))
    part("Reads of scans", "reads", e["reads"], lambda r: f"{r['what']}: “{r['text']}”")
    return {"eye": "OD" if e["eye"] == papers.EYES["OD"] else "OS", "parts": parts, "empty": empty}


def answer(question: str, chart: dict, today: dt.date) -> dict | None:
    """None = another question. `missing`: what the record does not hold, first on the page. `which`: no drug was named, these were injected here."""
    if not (asked := understand(question)):
        return None
    drug, eye = asked
    said = papers.EYES.get(eye)
    out = {"drug": drug, "eye": eye, "title": f"{drug}{', ' + said if said else ''}" if drug else None, "which": [], "mixed": bool(chart.get("mixed")), "missing": [], "eyes": [], "approvals": [], "others": [], "allergies": [], "corrections": [], "star": False}
    if drug is None:
        return out | {"which": _candidates(chart, eye)}
    if out["mixed"]:                             # the lists of two people: nothing is read out of them for an insurer
        return out
    s = papers.sheet(drug, eye, today, today, _rows(chart))
    p, about = chart.get("patient") or {}, [bool(e["diagnoses"] or e["treatments"] or any(not t["text"].endswith("eye not recorded") for t in e["tried"])) for e in s["eyes"]]
    nothing = [len(about) == 2 and any(about) and not x for x in about]
    quiet = [f", {e['eye']}." for e, x in zip(s["eyes"], nothing) if x]      # nobody named an eye, and this one has none of it: one line, not five
    missing = [] if p.get("insurance_payer_id") else ["No insurer is on file."] if p else []
    if p.get("insurance_payer_id") and not p.get("insurance_member_id"):
        missing.append("No member number is on file.")
    for e, x in zip(s["eyes"], nothing):
        if e["measured"] and not x:
            missing += [f"No {k} was measured at a signed visit, {e['eye']}." for k, of in (("vision", ("cc", "sc")), ("pressure", ("iop",))) if not any(m[y] for m in e["measured"] for y in of)]
    missing += [m for m in s["missing"] if not any(m.endswith(q) for q in quiet)]
    right, left = (f", {papers.EYES[e]}." for e in ("OD", "OS"))
    both = {m.removesuffix(left) for m in missing if m.endswith(left)} & {m.removesuffix(right) for m in missing if m.endswith(right)}      # the same is missing for either eye: one line
    missing = [m.replace(right, ", right and left eye.") if m.removesuffix(right) in both else m for m in missing if not (m.endswith(left) and m.removesuffix(left) in both)]
    out["approvals"], out["others"] = _approvals(drug, eye, chart, today)
    family = (papers._purpose(drug) or ("", frozenset()))[1] | cds.read(drug).ingredients
    out["allergies"] = [f"{a['substance']}{': ' + a['reaction'] if a.get('reaction') else ''}" for a in chart["allergies"] if cds.read(a["substance"]).ingredients & family]      # why another one was not tried
    fixes, more = _cut("corrections", sorted(s["corrections"], key=lambda c: (c["day"], c["written"])))
    return out | {"insurer": letters._words(p.get("insurance_payer_id")) or None, "missing": missing, "eyes": [_eye(e, today, s["purpose"], drug, x) for e, x in zip(s["eyes"], nothing)],
                  "corrections": [{"on": c["day"], "text": f"{c['text']} (written {_on(dt.date.fromisoformat(c['written']))})"} for c in fixes], "more_corrections": more, "star": any(m["corrected"] for e in s["eyes"] for m in e["measured"])}
