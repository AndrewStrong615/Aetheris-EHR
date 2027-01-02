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

_CODES = {"66821": "yag", "66761": "lpi", "65855": "slt", "67210": "retina_laser", "67228": "retina_laser", "67145": "retina_laser", "66984": "cataract", "66982": "cataract", "66991": "cataract", "66989": "cataract", "66987": "cataract", "66988": "cataract"}
_STEROID = re.compile(r"dexamethasone|fluocinolone|triamcinolone|ozurdex|iluvien|yutiq|triesence|kenalog|xipere", re.I)
_ATROPHY = re.compile(r"pegcetacoplan|avacincaptad|syfovre|izervay", re.I)
_VEGF = re.compile(r"aflibercept|faricimab|bevacizumab|ranibizumab|brolucizumab|eylea|vabysmo|avastin|lucentis|beovu|byooviz|cimerli|pavblu|yesafili|opuviz|ahzantive|enzeevu|anti-?\s?vegf", re.I)
_NAMES = [("lpi", r"lpi|(?:yag|laser|peripheral)[\s-]+(?:pi\b|iridotom\w+)|iridotom\w+"), ("yag", r"yag\b(?![\s-]+(?:pi\b|(?:(?:laser|peripheral)[\s-]+)*iridotom))|capsulotom\w+"),
          ("slt", r"slt|(?:laser )?trabeculoplast\w+"), ("retina_laser", r"prp|pan-?\s?retinal(?: laser| photocoagulation)?|(?:focal|grid|barrier|retinal?)[\s-]+laser|laser (?:retinopexy|barricade|demarcation|(?:to|of) (?:the )?retina)|photocoagulation"),
          ("cataract", r"cataract (?:surg\w+|extract\w+|operation|removal)|phaco\w*|ce\s?/\s?(?:pc)?iol|ce (?:with|and) iol|lens (?:replacement|exchange)")]
_NAMES = [(form, re.compile(rf"\b(?:{words})", re.I)) for form, words in _NAMES]
_NEEDLE = re.compile(r"\b(?:intra-?vitreal|ivi|eye injection|injection (?:into|in) the eye)\b", re.I)
# What is only talked about, over, or not wanted is not offered. A missed one costs one press under "Another form"; the line is never a question and holds nothing up.
_NOT_NOW = re.compile(r"\b(?:no|not|never|without|hold|held|on hold|declin\w*|refus\w*|stop\w*|cancel\w*|post[\s-]?op\w*|s\s?/\s?p|status post|after|since|following|follow[\s-]?up|f\s?/\s?u|last|previous\w*|prior|history|hx|had|"
                      r"discuss\w*|consider\w*|consult\w*|eval\w*|if|maybe|possibl\w*|instead|fail\w*|check)\b", re.I)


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
    return of_drug(drug) or next(iter(found["form"] for found in named(name or "", strict=False)), None)


def named(text: str, eye: str | None = None, strict: bool = True) -> list[dict]:
    """The treatments with a form of their own that an order, a booking or the reason of the visit names: [{"form", "eye"}], eye None when nobody said which."""
    out = []
    for a, b in sr.clauses(text or ""):
        part = text[a:b]
        if strict and _NOT_NOW.search(part):
            continue
        said = sr.sides(part) or sr.sides(text)
        side = "OU" if len(said) == 2 else next(iter(said), eye if eye in ("OD", "OS", "OU") else None)
        found = [f for f, rx in _NAMES if rx.search(part)]
        found += [f for drug in tr.heard(part) if (f := of_drug(drug))] or (["injection" if _VEGF.search(part) else "injection?"] if _VEGF.search(part) or _NEEDLE.search(part) else [])
        out += [{"form": f, "eye": side} for f in dict.fromkeys(found)]
    return out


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
    row: consent row with signed_on (the clinic's day). treatments: {code, name, drug, eye, done_on, encounter_id} of this chart."""
    f, on = FORMS.get(row["form"]), row["signed_on"]
    day = f"{on:%b} {on.day}, {on.year}" if on else ""
    if row["ended_at"]:
        return f"The one of {day} was withdrawn." if row["ended_kind"] == "withdrawn" else ""
    if not on or not f or not _is(row["form"], form):
        return ""
    if eye != row["eye"] and row["eye"] not in ("OU", "NA"):
        return f"Signed for the {EYES[row['eye']]} only ({day})."
    if (today - on).days > f["good_days"]:
        return f"The last one is from {day}."
    if f["once"]:
        for t in treatments:
            if t["eye"] in (eye, "OU") and str(t["encounter_id"]) != str(visit) and t["done_on"] >= on and of_treatment(t["code"], t["name"], t["drug"]) == row["form"]:
                return f"The one of {day} was for the treatment done on {t['done_on']:%b} {t['done_on'].day}."
    return None


def lines(needs, rows, treatments, today: dt.date, visit, mixed: bool = False) -> list[dict]:
    """One line per form this visit needs or has: {form, eye, title, state: missing | waiting | question | signed, id, on, note}. rows: the patient's consents, the newest first.
    mixed: two people may share this chart, so a signature on it may be the other one's: nothing counts as signed."""
    out, used = [], set()
    line = lambda form, eye, state, row=None, note="": {"form": form.rstrip("?"), "eye": eye, "title": row["title"] if row else FORMS[form.rstrip("?")]["title"], "state": state,      # noqa: E731
                                                        "id": row["consent_id"] if row else None, "on": row["signed_on"] if row else None, "note": note}
    here = [r for r in rows if str(r["encounter_id"]) == str(visit)]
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
                out.append(line(good["form"], good["eye"], "signed", good))
                used.add((good["form"], good["eye"]))
            continue
        out.append(line(form, eye, "missing", None, "Two people may share this chart: a signed form on it may be the other one's." if mixed and good else next((w for w in why.values() if w), "")))
    for r in here:                                       # signed today, whatever was named
        if r["signed_on"] and not r["ended_at"] and (r["form"], r["eye"]) not in used and r["form"] != "general":
            out.append(line(r["form"], r["eye"], "signed", r))
            used.add((r["form"], r["eye"]))
    two = [(a, b) for a in out for b in out if a["state"] == b["state"] == "missing" and a["form"] == b["form"] and a["note"] == b["note"] == "" and (a["eye"], b["eye"]) == ("OD", "OS") and FORMS[a["form"]]["sides"] == "any"]
    for a, b in two:                                     # both eyes: one line, one form
        a["eye"] = "OU"
        out.remove(b)
    return out


def unsigned(found) -> list[str]:
    """The quiet line of the signing window, for what was done today."""
    return [(f"{x['title']}{', ' + EYES[x['eye']] if x['eye'] in ('OD', 'OS', 'OU') else ''}: " + {"missing": "no signed form on file.", "waiting": "asked for, not signed yet.", "question": "the patient wanted to ask something first."}[x["state"]]
             + (f" {x['note']}" if x["note"] else "")) for x in found if x["state"] != "signed" and x["form"] != "general"]


# ---------- on the tablet ----------

def mark(row) -> str:
    """How the tablet names a form: every word that stood on the screen, this row and this eye. It tells nothing and finds nothing but a form of this very check-in."""
    return hashlib.sha256("\n".join(("consent", str(row["consent_id"]), row["eye"], row["title"], row["sheet"], row["statement"], row["doctor"])).encode()).hexdigest()[:32]


def on_tablet(rows) -> list[dict]:
    """What is still to be read and signed, in the order it was asked for; the general form first."""
    todo = sorted((r for r in rows if not r["signed_at"] and not r["ended_at"] and not r["question_at"]), key=lambda r: (r["form"] != "general", r["asked_at"], str(r["consent_id"])))
    return [{"mark": mark(r), **{k: r[k] for k in ("title", "eye", "sheet", "statement", "example", "doctor")}} for r in todo]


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
