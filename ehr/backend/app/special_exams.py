"""Measurements of the special exams that are neither the technician's numbers nor a finding with a box: how the eyes stand ("ET 25 at distance, 30 near"), how a small
child looks ("fixes and follows"), the eyelids, and the numbers before laser vision correction. Until 2027-01-02 most of them vanished from the note without a question.

- found(sentence) only says which words of a sentence are such a measurement. What happens with them is test_results.py's: ONE question, the exact words, one press. Nothing
  is written down by itself, and a sentence without such words is read as before.
- "Right gaze", "left gaze", "head tilt right" say where the patient looks. They are NEVER an eye (`eyes`).
- It judges nothing. `odd` names only numbers that no eye has; those limits are ours and an eye doctor must confirm them.
"""
import re

from . import refraction
from . import scribe_review as sr

I = re.I
N = rf"(?:\d{{1,3}}(?:\.\d+)?|{refraction._NW}(?:[ -]{refraction._NW})*)"      # digits, or a number in words
# ---- how the eyes stand. The short forms count in capitals only: "et", "ht" are other words.
SHORT = r"(?<![\w(])(?:[LRA]?\(?[EX]\(?T\)?'?|[LR]\(?HO?\(?T\)?|[LR]HYPOT|DVD|E\(?P\)?'?|XP'?)(?![\w)])(?! ?\d+ ?mg)"
LONG_NAME = r"(?i:\b(?:eso|exo|hyper|hypo)(?:tropi[ac]|phori[ac]|deviations?)\b|\bortho(?:tropi[ac]|phori[ac])?\b(?!\w))"
# "Eso 25 at distance", "X 6 near", "X' 10": one letter counts only with a number behind it and a direction or the mark for near
TURN = re.compile(rf"{SHORT}|{LONG_NAME}|(?i:\b(?:eso|exo)(?= \d))|(?<![\w/(])[EX]'(?= ?\d)|(?<![\w/(])[EX](?= \d{{1,2}}(?!\d)(?:.* )?(?:at |@ ?)?(?:distance|near|D|N|cc|sc)(?!\w))")
NO_TURN = re.compile(r"\bortho[- ]?k\b|\bortho(?:pedics?|paedics?)?(?= (?:appointment|surgeon|clinic|consult|doctor|visit|referral|dept|department))|\b(?:motility|eoms?|versions|ductions)\b.*\bortho|\bortho.*\b(?:motility|eoms?|versions|ductions)\b", I)
LOOKS = r"(?:(?:right|left|up|down|lateral|side|primary|extreme|reading)[- ]?(?:gazes?|position)|(?:up|down)gaze|primary|head[- ]tilt(?: to)?(?: the)? (?:right|left)|(?:right|left) head[- ]tilt|tilt(?: to)?(?: the)? (?:right|left)|(?:right|left) tilt|gazes? (?:to (?:the )?)?(?:right|left|up|down))"
GAZE = re.compile(rf"\b{LOOKS}\b", I)
WHERE = re.compile(rf"\b(?:distance|near|(?:with|without) (?:correction|glasses)|{LOOKS})\b|(?<![\w'])(?:D|N|sc|cc)(?![\w'])|\bprisms?\b|\bpd\b|∆|Δ", I)
WHERE_ONLY = re.compile(rf"^\W*(?:(?:and|at|in|on|by|is|was|the|testing|measured|measures?|shows?|alternate|prism|simultaneous|cover|uncover|cover-uncover|tests?|krimsky|hirschberg|alignment|strabismus|sensorimotor|exam|today|with|without|correction|glasses|sc|cc|distance|near|d|n|{LOOKS}|far|hyperopic|full|plus|add|bifocal)\b\W*)+$", I)
TIMES = re.compile(rf"\b(?:age|since|aged|in|until|from) (?:about )?{N}\b(?! ?(?:pd|prism|at|in|on|distance|near))|\b{N}[- ]?(?:days?|weeks?|wks?|months?|mos?|years?|yrs?|hours?|hrs?|times|minutes?|%|percent|am|pm)\b(?:[- ]old)?|\b(?:19|20)\d\d\b|\b20/\d+", I)
TILT = re.compile(rf"\bhead[- ]tilt\b(?! tests? (?:is |was )?(?:positive|negative))", I)
# ---- the others: kind -> (names, does the eye have to be known, must a number stand with it)
KINDS = {
    "fixation": (r"fix(?:es|ated?|ing)?(?: (?:and|&) follow\w*(?: (?:objects?|faces?|light|toys?))?)(?: well| poorly)?|F ?& ?F|CSNM|CSUM|CSM|CNSNM|UCUSUM|CUSUM|central,? steady,?(?: (?:and|but|not))*(?: (?:un)?maintained)|(?:holds|maintains|does not (?:hold|maintain)|will not (?:hold|maintain)) fixation(?: through (?:a )?blink\w*)?|(?:strong |mild |no )?fixation preference", "eye", False),
    "oblique": (r"(?:(?:right|left|bilateral) )?(?:inferior|superior) obliques? (?:over|under)[- ]?(?:action|acting|acts?)|[IS]O (?:over|under)[- ]?action|[IS]OOA|[IS]OUA|(?:dissociated vertical deviation)", "eye", False),
    "pattern": (r"(?<![\w-])[AVXY](?: |-)patterns?", "", False),
    "lid position": (r"(?:eyelid |lid )creases?(?: height)?|lagophthalmos|(?:brow|eyebrow) (?:height|ptosis)|(?:inferior |superior )?scleral show", "eye", True),
    "surface grade": (r"oxford(?: (?:staining|grad(?:e|ing)|score|scale))*|nei (?:staining |corneal )?(?:score|grade|scale)", "eye", True),
    "laser plan": (r"(?:lasik |corneal )?flap(?: thickness)?|cap thickness|lenticule(?: thickness)?|ablation(?: depth| zone)?|residual (?:stromal )?(?:bed|thickness)|rsb|stromal bed|(?:percent|percentage) tissue altered|pta(?= (?:of |is )?\d)", "eye", True),
    "optical zone": (r"(?:treatment |ablation )?optical zone|oz(?= \d)|(?:scotopic|mesopic|dark|dim light|photopic) pupils?(?: size)?|pupils? (?=(?:\d|\w+ )*(?:in (?:the )?dark|scotopic|mesopic))", "", True),
    "dominance": (r"(?:right|left) eye (?:is )?(?:the )?domina(?:nt|te)|(?:right|left) (?:ocular |eye )?dominan(?:t|ce)|dominant eye(?: is)?(?: the)? (?:right|left)|(?:ocular|eye) dominance(?: is)?(?: the)? (?:right|left)", "", False),
    "contacts out": (rf"(?:soft |hard |rigid |toric |rgp )?(?:contacts|contact lens(?:es)?|lenses) (?:have been |has been |were |are |left |kept )?(?:out|stopped|discontinued)(?: of (?:the )?eyes?)? (?:for|since|x) (?:about |over |at least )?{N} (?:days?|weeks?|months?)", "", False),
}
RX = {k: re.compile(rf"(?<!\w)(?:{v[0]})(?!\w)", I) for k, v in KINDS.items()}
NAMES = re.compile("|".join(rf"(?<!\w)(?:{v[0]})(?!\w)" for v in KINDS.values()), I)
# A micron or millimeter number: "flap" alone may be a flap of the retina or the conjunctiva, "ablation" one of the heart
OTHER_FLAP = re.compile(r"\b(?:conjunctival|scleral|retinal|skin|horseshoe|cardiac|endometrial|iris|bleb|trabeculectomy|atrial|tear|lifted|dislocated|dislocation|striae|slipped)\b", I)
COUNT = re.compile(rf"(?<![\w/])(?:{N}|\.\d+)(?![\w/]*/)", I)
NONE_OF_IT = re.compile(r"\b(?:no|none|absent|without)\b", I)
# What goes on with a measurement behind a comma: eyes, numbers, and harmless words. One other word and it has ended.
ON = set("""right left both eye eyes od os ou each and the a an of in on at to is are was were with by from than for about approximately only same equal equally symmetric plus minus grade microns micron um mm millimeters millimeter pd prism prisms diopter diopters
    distance near far primary position gaze gazes up down upgaze downgaze lateral side head tilt tilted correction glasses without sc cc comitant concomitant incomitant intermittent intermittently constant alternating alternates alternate freely well poorly good fair poor control controlled
    flick small large residual consecutive mild moderate severe trace none no central centrally steady steadily maintained unmaintained not but follows follow fixes fixing fixates fixation prefers preference strong holds maintains briefly through blink blinks it also measures measured measuring total percent bed stromal
    reading add straight full versus vs thickness depth zone size high low lid crease upper lower nasal nasally temporal temporally closure gentle forced sleep worse better on over hyperopic bifocal pattern superior inferior oblique""".split())
WORD = re.compile(r"[a-z]+(?:'[a-z]+)?", I)


def _numbers(t: str) -> bool:
    return bool(COUNT.search(TIMES.sub(" ", t)))


def _turn(p: str, before: bool) -> bool:
    """Is this part of a sentence a measurement of how the eyes stand? "Esotropia since age 2" is none, "ET 25", "orthotropic at near" and "left gaze 30" are."""
    bare = TIMES.sub(" ", p)
    if NO_TURN.search(bare) and not (_numbers(bare) and WHERE.search(bare)):
        return False
    if TURN.search(bare):
        return _numbers(re.sub(r"\b(?:status post|s/p)\b.*", " ", bare, flags=I)) or bool(WHERE.search(TURN.sub(" ", bare))) or bool(re.search(r"\bortho", bare, I) and len(WORD.findall(bare)) < 7)
    if GAZE.search(bare) and not re.search(r"\b(?:iop|pressure|motility|nystagmus|diplopia|double|pain|palsy|paresis|deficit|restrict\w*|limit\w*|full|vision)\b", bare, I):
        return _numbers(bare) or bool(before and re.search(r"\b(?:same|none|flick|straight|unchanged)\b", bare, I)) or bool(TILT.search(bare) and before and _goes_on(bare))
    return before and bool(re.search(r"\b(?:distance|near|correction|glasses)\b|(?<![\w'])(?:D|N|sc|cc)(?![\w'])", bare, I)) and _numbers(bare) and _goes_on(bare)


def _goes_on(p: str) -> bool:
    rest = TURN.sub(" ", TIMES.sub(" ", p))
    return bool(rest.strip(" ,;.")) and all(w.lower() in ON or re.fullmatch(refraction._NW, w, I) for w in WORD.findall(NAMES.sub(" ", rest)))


def _kind(p: str) -> str | None:
    bare = TIMES.sub(" ", p)
    for k, rx in RX.items():
        m = rx.search(p if k == "contacts out" else bare)
        if not m or k == "laser plan" and OTHER_FLAP.search(p) or k == "fixation" and re.search(r"\bf ?& ?f,? (?:x|for|since)\b|\b(?:oct|signal|fields?|hvf|humphrey|scans?|losses|photos?|monitor)\b", p, I):
            continue
        if not KINDS[k][2] or _numbers(bare) or k == "lid position" and NONE_OF_IT.search(bare):
            return k
    return None


def found(sentence: str) -> list[tuple[str, str]]:
    """(kind, the words) for every measurement of this sentence, in its order; "alignment" is how the eyes stand. The words are cut out as they were said."""
    if re.search(r"\b(?:iop|pressures?|tonometry|applanation)\b", sentence, I) and not TURN.search(sentence):      # "IOP 20 right, 18 left, upgaze 26": the pressure of the eye
        return []
    parts = [p for p in re.split(r"(?<=[,;])\s+|(?<=\w) (?=(?:with|without) (?:glasses|correction),? )", sentence) if p.strip()] if "," in sentence or ";" in sentence else [sentence]
    central = re.search(r"\bcentral, steady,?", sentence, I)      # "central, steady, and maintained" is one word of three
    if central:
        parts = [p for p in re.split(r"(?<=[,;])\s+(?!steady|(?:and |but |not )*(?:un)?maintained)", sentence, flags=I) if p.strip()]
    out, k = [], 0
    while k < len(parts):
        kind = "alignment" if _turn(parts[k], False) else _kind(parts[k])
        if not kind:
            k += 1
            continue
        a, b = k, k + 1
        while a and WHERE_ONLY.match(parts[a - 1]) and (not out or a - 1 >= out[-1][2]):      # "With glasses, ET 20 at distance"
            a -= 1
        while a and kind != "alignment" and sr.sides(parts[a - 1]) and re.fullmatch(r"\W*(?:(?:in|on|the|and|right|left|both|eyes?|od|os|ou)\b\W*)+", parts[a - 1], I) and (not out or a - 1 >= out[-1][2]):
            a -= 1                # "Right eye, fixes and follows"
        while b < len(parts):
            if kind == "alignment":
                more = _turn(parts[b], True) or bool(WHERE_ONLY.match(parts[b])) and b + 1 < len(parts) and _turn(parts[b + 1], True) or _goes_on(parts[b]) and not _kind(parts[b])
            else:
                here = _kind(parts[b])
                more = not _turn(parts[b], False) and (here in (kind, None) or {here, kind} <= {"laser plan", "optical zone"}) and _goes_on(parts[b])
            if not more:
                break
            b += 1
        out.append((kind, " ".join(parts[a:b]).strip(" ,;"), b))
        k = b
    return [(kind, words) for kind, words, _ in out]


def eyes(kind: str, words: str) -> frozenset:
    """The eyes these words name. Where the patient looks is none of them."""
    return frozenset() if kind in ("alignment", "pattern") else frozenset(sr.sides(GAZE.sub(" ", words)))


def pick(kind: str, words: str) -> bool:
    """Has somebody to say which eye is meant?"""
    return kind in KINDS and KINDS[kind][1] == "eye" and not eyes(kind, words) and len(COUNT.findall(TIMES.sub(" ", words))) <= max(1, len(NAMES.findall(words)))


_TOKEN = re.compile(rf"{TURN.pattern}|(?P<n>\d+(?:\.\d+)?|\.\d+)|(?i:\b(?P<w>right|left|both|od|os|ou|distance|near|up|down|upgaze|downgaze|primary|with|without|cc|sc|minus)\b)")
_SAME = {"od": "right", "os": "left", "ou": "both", "upgaze": "up", "downgaze": "down", "cc": "with", "sc": "without"}


def _tokens(t: str) -> list[str]:
    """Numbers, eyes, directions and deviations in their order: what may not be exchanged."""
    return [m["n"] or _SAME.get(w := m[0].lower(), w) for m in _TOKEN.finditer(t)]


def typed(kind: str, words: str, box: str) -> bool:
    """Did the physician write this down in words of their own? The same numbers with the same eyes, directions and deviations, in the same order, beside a name of its kind.
    "MRD1 4 right, 1 left" does not answer for "MRD1 1 right, 4 left"."""
    says, there = _tokens(words), _tokens(box)
    named = TURN.search(box) or GAZE.search(box) if kind == "alignment" else RX[kind].search(box) if kind in RX else True
    return bool(named) and any(c.isdigit() for t in says for c in t) and any(there[i:i + len(says)] == says for i in range(len(there) - len(says) + 1))


# What no eye has: (a name, from, to, its unit). OURS, to be confirmed by an eye doctor.
LIMITS = (("MRD1", r"mrd\W?1", -6, 9), ("levator function", r"levator(?: function| excursion)?", 0, 22), ("lid crease", r"(?:lid )?crease", 0, 20), ("lagophthalmos", "lagophthalmos", 0, 15),
          ("flap thickness", r"flap(?: thickness)?", 60, 220), ("ablation depth", r"ablation depth", 1, 250), ("residual bed", r"residual (?:stromal )?bed|rsb", 100, 700), ("optical zone", r"optical zone", 3, 10))


_UNIT = r"(?:mm|millimeters?|microns?|um|µm)"
_EYE = r"(?:(?:the |in the )?(?:right|left|both)(?: eyes?| side)?|od|os|ou)"
_VALUE = re.compile(rf"\W*(?:and |is |of )*(?P<lead>{_EYE}\W+)?(?P<v>[-−]?(?:\d+(?:\.\d+)?|\.\d+))(?![\d/])\W*(?:{_UNIT}\b)?\W*(?:{_EYE}\b)?", I)


def _behind(s: str, at: int) -> list[float]:
    """The numbers that stand behind a name: the first one, and those that surely go on with it ("14 right, 12 left"). "Flap 110 microns, 6.5 mm optical zone" has one."""
    out, tail = [], s[at:at + 120]
    while m := _VALUE.match(tail):
        if out and (not re.search(rf"\b{_EYE}\b", m[0], I) or re.match(r"[^,;]*[a-z]", tail[m.end():], I) and not re.match(r"\W*and\b", tail[m.end():], I)):
            break
        out.append(float(m["v"].replace("−", "-")))
        tail = tail[m.end("v") if m["lead"] else m.end():]
    return out


def odd(box: str) -> list[str]:
    """Numbers in the note that cannot be right: "Flap 1100 microns", "ET 250"."""
    out = []
    for s in re.split(r"(?<=[.!?])\s+|\n+", box):
        wrong = [f"{name} {v:g}" for name, rx, low, high in LIMITS for m in re.finditer(rf"\b(?:{rx})(?![\w])", s, I) for v in _behind(s, m.end()) if not low <= v <= high and not (high > 100 and v < 1)]      # a flap of 0.11 mm
        wrong += [f"{v} prism diopters" for k, w in found(s) if k == "alignment" for v in re.findall(r"(?<![\d./])\d+(?:\.\d+)?", TIMES.sub(" ", w)) if float(v) > 120]
        out += [f'"{s.strip()[:200]}" cannot be right ({x})' for x in wrong]
    return list(dict.fromkeys(out))
