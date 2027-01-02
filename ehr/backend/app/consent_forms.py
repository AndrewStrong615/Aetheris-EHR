"""Consent forms: which ones there are, which one a visit needs, and whether one that was signed still counts. Pure: no database, so the public demo runs the same code (consents.py = the routes).

The wording in coding_data/consent_forms.json is OURS AND AN EXAMPLE: a doctor and a lawyer have to approve it before it is used for a real patient, and production refuses it until then.
Nothing is ever asked of a patient by itself except the general form at the check-in on the tablet: everything `named` and `needs` find is only offered to the staff, who press.
A form counts only for its own eye, its own kind of treatment and its own time (`stands`): "signed" beside a form that does not cover today's treatment is the fault that harms. good_days are our choice."""
import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from . import scribe_review as sr, treatments as tr
from .textcheck import trim

FORMS = {f["form"]: f for f in json.loads((Path(__file__).parent / "coding_data" / "consent_forms.json").read_text(encoding="utf-8"))}
INJECTIONS = ("injection", "injection_ga", "injection_steroid")
EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes", "NA": ""}

_CODES = {"66821": "yag", "66761": "lpi", "65855": "slt", "67210": "retina_laser", "67228": "retina_laser", "67145": "retina_laser", "67105": "retina_laser", "66984": "cataract", "66982": "cataract", "66991": "cataract", "66989": "cataract", "66987": "cataract", "66988": "cataract"}
_STEROID = re.compile(r"dexamethasone|fluocinolone|triamcinolone|ozurdex|iluvien|yutiq|triesence|kenalog|xipere", re.I)
_ATROPHY = re.compile(r"pegcetacoplan|avacincaptad|syfovre|izervay", re.I)
_VEGF = re.compile(r"aflibercept|faricimab|bevacizumab|ranibizumab|brolucizumab|eylea|vabysmo|avastin|lucentis|beovu|byooviz|cimerli|pavblu|yesafili|opuviz|ahzantive|enzeevu|anti-?\s?vegf", re.I)
_NAMES = [("lpi", r"lpi|(?:yag|laser|peripheral)[\s-]+(?:pi\b|iridotom\w+)|iridotom\w+"), ("yag", r"yag\b(?![\s-]+(?:pi\b|(?:(?:laser|peripheral)[\s-]+)*iridotom))|capsulotom\w+"),
          ("slt", r"slt|(?:laser )?trabeculoplast\w+"), ("retina_laser", r"prp|pan-?\s?retinal(?: laser| photocoagulation)?|(?:focal|grid|barrier|retinal?)[\s-]+laser|laser (?:retinopexy|barricade|demarcation|(?:to|of) (?:the )?retina)|photocoagulation"),
          ("cataract", r"cataract (?:surg\w+|extract\w+|operation|removal)|phaco\w*|ce\s?/\s?(?:pc)?iol|ce (?:with|and) iol|lens (?:replacement|exchange)")]
_NAMES = [(form, re.compile(rf"\b(?:{words})", re.I)) for form, words in _NAMES]
# What somebody types for a cataract operation that is over. Only for treatments that were done: in the reason of a visit "PCIOL" is the lens the patient has.
_DONE = re.compile(r"\b(?:ce\s?iol|pc\s?iol|cat(?:aract)?s? (?:sx|surg\w*|removed|out)|flacs|femto\w*[\w\s-]*cataract|(?:iol|lens) (?:implant\w*|insert\w*))", re.I)
_NEEDLE = re.compile(r"\b(?:intra-?vitreal|ivi|eye injection|injection (?:into|in) the eye|injection (?:visit|appointment|day|only)|(?:amd|dme|macular edema|crvo|brvo|retina|monthly) injections?|for (?:an? |the |his |her )?injections?)\b", re.I)
# What is only talked about, over, or not wanted is not offered. A missed one costs one press under "Another form"; the line is never a question and holds nothing up.
_NOT_NOW = re.compile(r"\b(?:no|not|never|without|hold|held|on hold|declin\w*|refus\w*|stop\w*|cancel\w*|post[\s-]?op\w*|s\s?/\s?p|status post|after|since|following|follow[\s-]?up|f\s?/\s?u|last|previous\w*|prior|history|hx|had|"
                      r"discuss\w*|consider\w*|consult\w*|eval\w*|if|maybe|possibl\w*|instead|fail\w*|check|wife|husband|spouse|mother|father|mom|dad|sister|brother|son|daughter|friend)\b", re.I)
# "post-op day 1, cataract surgery OD": the comma cuts the words apart, but they name the operation that is over. Only as the WHOLE reason: one more word ("Monday", "book", "left eye in one week") and it may be the one still to come.
_OVER = re.compile(r"\s*(?:(?:\d+|one|two|three|four|six)[\s-]*(?:day|week|wk|month|mo)s?\s+)?(?:post[\s-]?op(?:erative)?(?:\s+(?:visit|check|exam))?|pod)\s*(?:#?\d+|(?:day|week|wk|month)\s*#?\s*(?:\d+|one|two|three|four))?\s*[,:;-]\s*(?:cataract (?:surgery|operation|extraction)|phaco)(?:,?\s*(?:OD|OS|right eye|left eye))?[\s.]*", re.I)
_PAIR = re.compile(r"\b(?:od|right(?: eye)?)\s*(?:and|&|\+|/)\s*(?:os|left(?: eyes?)?)\s*(?=$|[,.;])|\b(?:os|left(?: eye)?)\s*(?:and|&|\+|/)\s*(?:od|right(?: eyes?)?)\s*(?=$|[,.;])", re.I)
_ONLY_BOTH = re.compile(r"\s*(?:in |to )?(?:both(?: eyes)?|ou|bilateral(?:ly)?)\s*", re.I)
_ONE = r"\b(?:od|os|right|left)\b"
_BOTH = re.compile(r"\b(?:both|ou|bilateral\w*)\b|\bo\.u\.", re.I)


def of_drug(drug: str | None) -> str | None:
    """The form of an injection. None: nobody said which medicine, or one that has no form here (an antibiotic into an infected eye)."""
    return next((f for rx, f in ((_ATROPHY, "injection_ga"), (_STEROID, "injection_steroid"), (_VEGF, "injection")) if rx.search(drug or "")), None)


def of_treatment(code: str | None, name: str | None, drug: str | None) -> str | None:
    """The form that belongs to a treatment that was done. An injection whose medicine nobody wrote down is "injection?"."""
    if code in _CODES:
        return _CODES[code]
    if code in ("67028", "67027"):
        return of_drug(drug) or ("injection?" if not drug else None)
    if code:
        return None
    return of_drug(drug) or next(iter(found["form"] for found in named(name or "", strict=False)), None) or ("cataract" if _DONE.search(name or "") else None)


def named(text: str, eye: str | None = None, strict: bool = True) -> list[dict]:
    """The treatments with a form of their own that an order, a booking or the reason of the visit names: [{"form", "eye"}], eye None when it is not sure which: then the staff pick it.
    THE WRONG EYE IS THE FAULT THAT HARMS, so the eye has to stand with the treatment. "Both" only where somebody wrote both ("right eye, the left one next week" is one eye); an eye from elsewhere in the text counts only
    if the text names one eye and one treatment. eye: the one an order is stored with; words that name another one make it unsure."""
    if strict and _OVER.fullmatch(text or ""):
        return []
    text, out = _joined(text or ""), []
    parts = [(text[a:b], bool(_NOT_NOW.search(text[a:b]))) for a, b in sr.clauses(text)]
    kinds = {f for part, _ in parts for f in _kinds(part)}
    for part, off in parts:
        if strict and off:
            continue
        said = sr.sides(part)
        if not said and len(kinds) == 1 and not any(no and sr.sides(x) for x, no in parts):
            elsewhere = [x for x, _ in parts if sr.sides(x)]
            part_of = elsewhere[0] if len(elsewhere) == 1 else ""
            said = sr.sides(part_of) if len(sr.sides(part_of)) == 1 or _ONLY_BOTH.fullmatch(part_of) else set()
            both = len(said) == 2
        else:
            both = len(said) == 2 and bool(_BOTH.search(part)) and not re.search(_ONE, part, re.I)
        side = "OU" if both else next(iter(said)) if len(said) == 1 else None
        if eye in ("OD", "OS", "OU"):
            side = eye if side in (None, eye) else None
        out += [{"form": f, "eye": side} for f in _kinds(part)]
    return out


def _kinds(part: str) -> list[str]:
    found = [f for f, rx in _NAMES if rx.search(part)]
    found += [f for drug in tr.heard(part) if (f := of_drug(drug))] or (["injection" if _VEGF.search(part) else "injection?"] if _VEGF.search(part) or _NEEDLE.search(part) else [])
    return list(dict.fromkeys(found))


def _joined(text: str) -> str:
    """"OD and OS" at the end of a part is both eyes; otherwise it would be cut in two."""
    return _PAIR.sub("both eyes", text)


def of_visit(reason: str | None, booked) -> list[dict]:
    """What the reason of the visit names. The booking's own words count only until somebody has written a reason that names a treatment (also one that is not wanted): a corrected eye must not stand beside the old one."""
    if (reason or "").strip() and any(_kinds(reason[a:b]) for a, b in sr.clauses(reason)):
        return named(reason)
    return [n for words in dict.fromkeys(w for w in booked if w) for n in named(words)]


def of_note(procedures, details, last_drugs=None) -> list[dict]:
    """What the note bills as done today. `last_drugs`: {eye: medicine} of the last injections, when today's is not chosen yet."""
    details = details or []
    drug = lambda r: next((d.drug for d in details if (d.code, d.eye) == (r["code"], r["eye"]) and d.drug), None) or (last_drugs or {}).get(r["eye"])      # noqa: E731
    return [{"form": f, "eye": r["eye"] if r["eye"] != "NA" else None} for r in tr.done(procedures) if (f := of_treatment(r["code"], r["name"], drug(r)))]


def _each(needs) -> list[tuple[str, str | None]]:
    """One (form, eye) for every eye, once, in order. An eye nobody named is left out when the same form has an eye already."""
    flat = [(n["form"], x) for n in needs for x in (("OD", "OS") if n["eye"] == "OU" else (n["eye"],))]
    kinds = {(f, x) for f, x in flat}
    return [(f, x) for f, x in dict.fromkeys(flat) if not (x is None and any(g == f or f == "injection?" and g in INJECTIONS for g, y in kinds if y)) and not (f == "injection?" and any((g, x) in kinds for g in INJECTIONS))]


def _is(form, want) -> bool:
    return form == want or want == "injection?" and form in INJECTIONS


def stands(row, form, eye, today: dt.date, treatments, visit) -> str | None:
    """None: this signed form covers this treatment of this eye today. Else why not, in words for the staff.
    row: consent row with signed_on (the clinic's day), cancelled (the visit it was signed at), others_name (the name on it was never this patient's: two charts were joined). treatments: {code, name, drug, eye, done_on, encounter_id} of this chart."""
    f, on = FORMS.get(row["form"]), row["signed_on"]
    day = f"{on:%b} {on.day}, {on.year}" if on else ""
    if row["ended_at"]:
        return f"The one of {day} was withdrawn." if row["ended_kind"] == "withdrawn" else ""
    if not on or not f or not _is(row["form"], form):
        return ""
    if row.get("others_name"):
        return f"The one of {day} was signed under another person's name."
    if row.get("cancelled"):
        return f"The one of {day} was signed at a visit that was cancelled."
    if eye != row["eye"] and row["eye"] not in ("OU", "NA"):
        return f"Signed for the {EYES[row['eye']]} only ({day})."
    if (today - on).days > f["good_days"]:
        return f"The last one is from {day}."
    if f["once"]:
        for t in treatments:
            if t["eye"] not in (eye, "OU") or str(t["encounter_id"]) == str(visit) or t["done_on"] < on:
                continue
            kind = of_treatment(t["code"], t["name"], t["drug"])
            if kind is None and not t["code"] and not t["drug"]:
                return f"Since the one of {day} a treatment was written down that could be this one: {t['name']}, {t['done_on']:%b} {t['done_on'].day}. Please check."
            if kind == row["form"]:
                return f"The one of {day} was for the treatment done on {t['done_on']:%b} {t['done_on'].day}."
    return None


def lines(needs, rows, treatments, today: dt.date, visit, mixed: bool = False) -> list[dict]:
    """One line per form this visit needs or has: {form, eye, title, state: missing | waiting | question | signed, id, on, note}. rows: the patient's consents, the newest first.
    mixed: two people may share this chart, so a signature on it may be the other one's: nothing counts as signed."""
    out, used = [], set()
    line = lambda form, eye, state, row=None, note="": {"form": form.rstrip("?"), "eye": eye, "title": row["title"] if row else FORMS[form.rstrip("?")]["title"], "state": state,      # noqa: E731
                                                        "id": row["consent_id"] if row else None, "on": row["signed_on"] if row else None, "note": note}
    here = [r for r in rows if str(r["encounter_id"]) == str(visit)]
    both = {n["form"] for n in needs if n["eye"] == "OU"}
    for r in here:
        if not r["signed_on"] and not r["ended_at"]:
            out.append(line(r["form"], r["eye"], "question" if r["question_at"] else "waiting", r))
            used.add((r["form"], r["eye"]))
    for form, eye in _each(needs):
        if any(_is(f, form) and (x in (eye, "OU") or eye is None) for f, x in used):
            continue
        why = {}
        for r in rows:
            for x in ((eye,) if eye else ("OD", "OS")):
                why[r["consent_id"]] = stands(r, form, x, today, treatments, visit)
                if why[r["consent_id"]] is None:
                    break
            if why[r["consent_id"]] is None:
                break
        good = next((r for r in rows if r["consent_id"] in why and why[r["consent_id"]] is None), None)
        if good and not mixed:
            if (good["form"], good["eye"]) not in used:
                out.append(line(good["form"], good["eye"], "signed", good, "Signed for this kind of medicine only: nobody has written down yet which one is given." if form == "injection?" else "Nobody has written down which eye is treated today." if eye is None and FORMS[form]["sides"] else ""))
                used.add((good["form"], good["eye"]))
            continue
        kind = "Which medicine is not written down yet." if form == "injection?" else ""
        out.append(line(form, eye, "missing", None, "Two people may share this chart: a signed form on it may be the other one's." if mixed and good else next((w for w in why.values() if w), kind)))
    for r in here:                                       # signed today, whatever was named
        if not mixed and not r.get("others_name") and r["signed_on"] and not r["ended_at"] and (r["form"], r["eye"]) not in used and r["form"] != "general":
            out.append(line(r["form"], r["eye"], "signed", r))
            used.add((r["form"], r["eye"]))
    two = [(a, b) for a in out for b in out if a["state"] == b["state"] == "missing" and a["form"] == b["form"] and a["form"] in both and a["note"] == b["note"] == "" and (a["eye"], b["eye"]) == ("OD", "OS") and FORMS[a["form"]]["sides"] == "any"]
    for a, b in two:                                     # both eyes: one line, one form
        a["eye"] = "OU"
        out.remove(b)
    return out


def unsigned(found) -> list[str]:
    """The quiet line of the signing window, for what was done today."""
    return [(f"{x['title']}{', ' + EYES[x['eye']] if x['eye'] in ('OD', 'OS', 'OU') else ''}: " + {"missing": "no signed form on file.", "waiting": "asked for, not signed yet.", "question": "the patient wanted to ask something first.", "signed": "signed."}[x["state"]]
             + (f" {x['note']}" if x["note"] else "")) for x in found if (x["state"] != "signed" or x["note"]) and x["form"] != "general"]


# ---------- on the tablet ----------

def mark(row, name: str) -> str:
    """How the tablet names a form: every word that stood on the screen, the patient's name, this row and this eye. It tells nothing and finds nothing but a form of this very check-in."""
    return hashlib.sha256("\n".join(("consent", str(row["consent_id"]), row["eye"], row["title"], row["sheet"], row["statement"], row["doctor"], name)).encode()).hexdigest()[:32]


def on_tablet(rows, name: str) -> list[dict]:
    """What is still to be read and signed, in the order it was asked for; the general form first."""
    todo = sorted((r for r in rows if not r["signed_at"] and not r["ended_at"] and not r["question_at"]), key=lambda r: (r["form"] != "general", r["asked_at"], str(r["consent_id"])))
    return [{"mark": mark(r, name), "name": name, **{k: r[k] for k in ("title", "eye", "sheet", "statement", "example", "doctor")}} for r in todo]


def _words(lo, hi):
    def check(v):
        v = trim(v or "")
        if "\0" in v or len(v) > hi or len(v) < lo:
            raise ValueError("please write it out" if len(v) < lo else "is too long")
        return v
    return AfterValidator(check)


def _ink(strokes):
    """A signature, not a dot: strokes of whole numbers on a field of 1000 x 400."""
    points = [p for s in strokes for p in s]
    if len(points) > 4000 or any(len(p) != 2 or not (0 <= p[0] <= 1000 and 0 <= p[1] <= 400) for p in points):
        raise ValueError("is no signature")
    if sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for s in strokes for a, b in zip(s, s[1:])) < 100:
        raise ValueError("Please sign in the box.")
    return strokes


Ink = Annotated[list[Annotated[list[list[int]], Field(max_length=4000)]], Field(max_length=100), AfterValidator(_ink)]


class SignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mark: str = Field(max_length=32)
    signer_is: Literal["patient", "representative"]
    signer: Annotated[str, Field(max_length=200), _words(0, 120)] = ""            # the representative's name; a patient's is the one on the chart
    relation: Annotated[str, Field(max_length=200), _words(0, 80)] = ""
    interpreter: Annotated[str, Field(max_length=200), _words(0, 120)] = ""
    ink: Ink


def refused(body: SignIn, minor: bool, interpreter: bool) -> str | None:
    """Why this signature is not taken."""
    if minor and body.signer_is == "patient":
        return "A parent or guardian has to sign for somebody under 18."
    if body.signer_is == "representative" and (len(body.signer) < 3 or len(body.relation) < 3):
        return "Please write your name and who you are to the patient."
    if interpreter and len(body.interpreter) < 3:
        return "Please write the name of the person who translated this page for you. If nobody did, ask the staff."
    return None


def drawn(ink) -> str:
    """The signature as the path of a picture (only whole numbers, checked when it was signed)."""
    return " ".join("M" + " L".join(f"{int(x)} {int(y)}" for x, y in s) for s in ink or [] if s)
