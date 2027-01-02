"""What this doctor usually writes: their own words, offered while they write (web/components/encounter/Usual.tsx).

  GET /usual-choices      directions per medicine, return visits, lines of the plan

It is a list of phrases counted in the doctor's OWN signed notes of the last year, made anew at every look. Nothing is learned, scored or stored, and nothing is ever
chosen for a patient: no diagnosis, finding or age is looked at, and the page fills in nothing without a press.

Rules. What three patients were told may still be wrong for the fourth, so every kind of phrase is a CLOSED form (a separate reviewer got 200 harmful lines past a list of general words: "No retinal
tear.", "Stop all drops.", "Take 500 mg twice a day."). To offer more, add a whole form or a word to its list; never let an unknown word pass.
- A phrase counts only when the same words stand in the signed notes of at least three patients (`PATIENTS`).
- Lines of the plan: advice that is true of anybody and changes no treatment (`_LINE`): lid care, tears, sunglasses, whom to call for what. Never a drug, a stop, a finding, a patch, or a talk that was held.
  A sentence whose neighbour may turn it round ("Not yet.", "Left eye.", `_TURNS`) or that stands behind a heading ("Do not:") is not counted.
- Return visits: the interval alone. "if worse", "for the laser" is this patient's.
- Directions: with a frequency, of exactly the medicine they were signed for, and for the eye or not for the eye: a tablet's directions never stand beside a drop. Refills do not count: they repeat the list.
- A note that was corrected later does not count: nobody can say here which of its words the correction took back.
- Only counts leave this module, no patient, visit or day: like the numbers on the Reports page, no single chart is named in the access log for it.
"""
import functools
import re
from collections import Counter, defaultdict

from fastapi import Depends

from . import auth, own_plans, own_words, returns, told
from . import scribe_review as sr
from .main import app, conn_for
from .own_plans import _eye_trouble, _without_eye, Row

PATIENTS, NOTES = 3, 3000
A_DRUG, RETURNS, LINES = 3, 6, 200      # how many at most: directions of one medicine, return visits, plan lines
I = re.I  # noqa: E741
_NOBODY = {"first_name": "", "last_name": "", "dob": None}

# ---------- a line of the plan ----------
_THING = (r"(?:preservative[- ]free )?(?:artificial |lubricating )?tears|lubricating drops|(?:warm|cool|cold) compress(?:es)?|lid (?:scrubs?|hygiene|massage|wipes)|eyelid (?:scrubs?|hygiene|massage)|"
          r"areds ?2?(?: vitamins?| supplements?)?|omega[- ]3(?: supplements?)?|fish oil|(?:a )?humidifier|(?:uv[- ]blocking )?sunglasses|(?:polycarbonate |safety |protective )+(?:glasses|lenses|eyewear)|(?:the )?amsler grid")
_N = r"(?:once|twice|two times|three times|four times|[1-4] times)"
_HOW = (rf"{_N} (?:a|per|each) (?:day|week)|{_N} daily|daily|weekly|every (?:day|morning|evening|night|week)|each (?:day|eye)|at (?:bedtime|night)|in the (?:morning|evening)|morning and (?:night|evening)|as needed|"
        r"for (?:five|ten|\d{1,2}|5 to 10|5-10) minutes|for (?:comfort|dryness|sports|yard work)|regularly|often|outdoors|outside|at home|in the bedroom|while reading|at the computer")
_SIGN = (r"(?:(?:any|new|severe|sudden|increased|increasing|more|worse|worsening|decreased|loss of|a|an) )*(?:eye )?(?:pain|redness|vision(?: loss| changes?)?|flashes|floaters|curtain|shadow|light sensitivity|"
         r"sensitivity to light|discharge|swelling|problems|concerns|questions)")
_LINE = re.compile(
    rf"(?:(?:continue|use|do|wear|check|take|apply|start|recommend|keep using) )?(?:{_THING})(?:,? (?:and|or|then|followed by) (?:{_THING}))*(?:,? (?:{_HOW})){{0,3}}|"
    rf"(?:(?:please )?(?:call|return|come back|come in|call or return|return or call|call or come in))(?: (?:us|the office|the clinic|right away|immediately|at once|promptly|sooner|same day))* (?:for|with|if there is|if there are) "
    rf"{_SIGN}(?:(?:,| and| or|, and|, or) {_SIGN})*|"
    r"(?:avoid|no|do not|don't) (?:rub(?:bing)?|eye rubbing)(?: (?:the |your )?eyes?)?|blink (?:often|more|fully)(?: (?:at the computer|while reading))?|(?:take )?(?:regular |frequent )?(?:screen|computer) breaks|"
    r"(?:follow (?:the )?)?20[-/ ]20[-/ ]20 rule|bring (?:all )?(?:your )?(?:eye )?(?:drops|bottles|medications|medicines|glasses)(?: and glasses)? to (?:every|each|the next) visit|"
    r"wash (?:your )?hands(?: (?:often|well))?(?: before (?:using|putting in) (?:the )?drops| before touching (?:the |your )?eyes)?|do not share towels|don't share towels|"
    r"stop smoking|(?:smoking|tobacco) cessation(?: advised| encouraged)?|(?:keep )?good blood (?:sugar|pressure) control|good control of blood (?:sugar|pressure)(?: and blood (?:sugar|pressure))?", I)
# beside such a sentence nobody knows here whether the advice stood, or for which eye
_TURNS = re.compile(r"\b(?:not|no|never|don't|stop\w*|hold|held|declin\w*|refus\w*|unless|until|once (?!a\b|daily|per\b|weekly)|when|if|after|instead|except|only|following|this|that|these|those|it|same|below|above|cancel\w*|sorry|wrong|correction)\b|n't\b", I)

# ---------- directions ----------
_ODD = re.compile(r"[()/\[\]?]|\b(?:increase|decrease|reduce|taper from|change|switch|start|stop|wait|off|hold|resume|restart|again|same|until \d)\b|\bonce\b(?! (?:a|per|every|each|daily|weekly|in the|at)\b)", I)
_TIMES = re.compile(r"\b(?:every (?:other )?(?:day|morning|evening|night)|in the (?:morning|evening))\b", I)
_TABLET = re.compile(r"\d\s?(?:mg|mcg|g|grams?|milligrams?|units?)\b(?!/)|\b(?:tablets?|pills?|capsules?|by mouth|po|oral\w*|with (?:food|meals?|water))\b", I)
_BARE_RETURN = re.compile(r"(?:in )?(?:\d{1,2}|an?|one|two|three|four|five|six|seven|eight|nine|ten|twelve) (?:day|week|month|year)s?", I)
_RETURN = frozenset("return returns rtc follow follow-up followup up f/u fu back come see patient the clinic".split())


@functools.lru_cache(4000)
def _usable(name: str, sig: str, eye: bool) -> bool:
    """Directions somebody could follow: how often is said, and every word is true of anybody."""
    if not (_TIMES.search(sig) or any(f.lastgroup not in ("dur", "dn", "du", "dose", "don") for f in sr.FREQ.finditer(sig))) or _ODD.search(sig) or eye and _TABLET.search(f"{name} {sig}"):
        return False
    try:
        r = Row(list="medications", name=name, sig=sig)
    except ValueError:
        return False
    return not own_plans.why_not(r, _NOBODY) and not own_plans.unknown(r)


def _returning(text: str) -> tuple[int, str] | None:
    """"RTC 4 weeks": (28, the words). None when more than the interval stands there."""
    days, left = returns.return_days(text, None) or [], " ".join(w for w in _same(text).split() if w not in _RETURN)
    if len(days) != 1 or not _BARE_RETURN.fullmatch(left):
        return None
    say = text.rstrip(" .")
    return days[0], say if [(r["list"], r["text"]) for r in told.rows(say) or ()] == [("follow_up", say)] else f"Return in {left.removeprefix('in ')}"


def _advice(plan: str):
    """The sentences of this plan that are advice for anybody and surely stood as they are."""
    text = re.sub(r"^\s*plan\s*:\s*", "", plan, flags=I)
    if ":" in text:      # "Do not:", "Left eye:": what stands behind a heading belongs to it, and nobody knows where it ends
        text = text[:text.index(":")].rpartition("\n")[0]
    said = [s for x in text.split("\n") for s in told.plan_sentences(re.sub(r"^\s*(?:[-*\u2022\u2013]|\d{1,2}[.)])\s+", "", x).strip()) if re.search(r"\w", s)]
    good = [bool(_LINE.fullmatch(s.strip(" ."))) for s in said]
    turns = [not g and (bool(_TURNS.search(s)) or len(sr.words(s)) < 3 or bool(sr.sides(s)) and not own_words.drugs_said(s)) for s, g in zip(said, good)]
    for k, s in enumerate(said):
        if good[k] and not any(turns[max(0, k - 1):k + 2]):
            yield s


def _same(text: str) -> str:
    """One phrase however it is written: capitals, full stops and spaces do not count, every number, sign and "%" does."""
    return " ".join(re.findall(r"[^\s,;:()]+", text.casefold())).rstrip(" .")


class _Count:
    """{key: patients}, and how the phrase is written most often."""
    def __init__(self):
        self.who, self.written = defaultdict(set), defaultdict(Counter)

    def add(self, key, patient, text):
        self.who[key].add(str(patient))
        self.written[key][text] += 1

    def often(self):
        """(key, text, patients), the most frequent first."""
        full = [(k, min(self.written[k], key=lambda t: (-self.written[k][t], t)), len(p)) for k, p in self.who.items() if len(p) >= PATIENTS]
        return sorted(full, key=lambda x: (-x[2], x[1]))


def of(rows) -> dict:
    """rows: the doctor's signed notes, each with its patient_id, medications, follow_up and plan."""
    sigs, back, lines = _Count(), _Count(), _Count()
    for n in rows:
        for m in n["medications"] or ():
            name, sig, eye = (m.get("name") or "").strip(), (m.get("sig") or "").strip(), m.get("eye") or "NA"
            if m.get("refill") or not name or _eye_trouble(f"{name} {sig}", eye, bool(own_words._oral(f"{name} {sig}"))):
                continue
            name, sig = _without_eye(name), _without_eye(sig).rstrip(" .")
            if _usable(name, sig, eye != "NA"):
                sigs.add((_same(name), eye != "NA", _same(sig)), n["patient_id"], (name, sig))
        if got := _returning(n["follow_up"] or ""):
            back.add(got[0], n["patient_id"], got[1])
        for s in _advice(n["plan"] or ""):
            lines.add(_same(s), n["patient_id"], s.strip(" .")[:1].upper() + s.strip(" .")[1:] + ".")
    directions, each = [], Counter()
    for (drug, eye, _), (name, sig), k in sigs.often():
        if each[drug, eye] < A_DRUG:
            each[drug, eye] += 1
            directions.append({"name": name, "eye": eye, "sig": sig, "patients": k})
    returning = [{"text": t, "days": days, "patients": k} for days, t, k in back.often()[:RETURNS]]
    return {"directions": directions, "returns": sorted(returning, key=lambda x: (x["days"], x["text"])), "lines": [{"text": t, "patients": k} for _, t, k in lines.often()[:LINES]]}


@app.get("/usual-choices")
def usual_choices(user=Depends(auth.require_role("provider")), conn=conn_for):
    return of(conn.execute(
        "SELECT e.patient_id, n.content->'medications' AS medications, n.content->>'follow_up' AS follow_up, n.content->'findings'->>'plan_text' AS plan "
        "FROM encounters e JOIN notes n ON n.encounter_id = e.encounter_id AND n.kind = 'signed' "
        "WHERE e.provider_id = %s AND e.status IN ('signed', 'billed') AND e.date_of_service > current_date - 365 "
        # an answer to the biller or new glasses numbers take nothing back
        "AND NOT EXISTS (SELECT 1 FROM notes a WHERE a.encounter_id = e.encounter_id AND a.kind = 'amendment' AND NOT a.content ?| array['glasses', 'billing_codes']) "
        "ORDER BY e.date_of_service DESC, e.encounter_id LIMIT %s", (user["sub"], NOTES)).fetchall())
