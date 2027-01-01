"""Insurer approvals (prior authorizations): what the letter says is typed in once, the number goes on the right claim, and somebody hears in time that one runs out.
GET/POST /patients/{id}/approvals, GET /approvals (the front desk's and biller's rows of the patient list), POST /approvals/{id}/asked, .../not-needed, .../remove

Everything here is worked out anew at every look, from the approvals and the treatments on the chart: nothing is stored that could be out of date.
Two directions, and they are strict in opposite ways:
- A NUMBER GOES ON A CLAIM only for the drug, eye, day and insurer it was given for (`for_claim`). Before, procedure code and eye were enough, so an Eylea number went out with Vabysmo.
- A WARNING IS DROPPED only when it is surely not needed (`_over`): another approval holds, somebody pressed "Not needed any more", the operation is done, the drug was replaced or stopped.
It says what is on file and what was counted, never that a treatment "is approved" or "will be paid". Nothing is sent to an insurer: the clinic asks, as before.
BEFORE REAL USE a biller must confirm the limits below.
"""
import datetime as dt
import functools
import re
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, cds, charges, clearinghouse, db, insured, join_charts, papers, treatments as tr
from .main import _task, app, conn_for
from .textcheck import required_text

SOON = 30                    # days before the end: an insurer's answer to a renewal takes one to two weeks
STALE, UNUSED = 90, 180      # ended so many days ago, and the drug not given for so long: nobody is reminded any more
AGAIN = 7                    # "asked the insurer": looked at again after so many days, unless another day is chosen
DESK = ("frontdesk", "biller", "admin")
EVERYBODY = (*DESK, "provider", "technician")
EYES = {"OD": "right eye", "OS": "left eye", "OU": "both eyes", None: "either eye"}
_ALSO = {"slt": "65855", "laser trabeculoplasty": "65855", "yag": "66821", "yag laser": "66821", "prp": "67228", "panretinal laser": "67228", "focal laser": "67210", "lpi": "66761", "laser iridotomy": "66761",
         "selective laser trabeculoplasty": "65855", "slt laser": "65855", "yag capsulotomy": "66821", "yag laser capsulotomy": "66821", "capsulotomy": "66821", "prp laser": "67228", "peripheral iridotomy": "66761",
         "laser peripheral iridotomy": "66761", "iridotomy": "66761", "cataract": "66984", "cataract surgery": "66984", "cataract surgery with iol": "66984", "cataract extraction": "66984", "phaco": "66984", "phacoemulsification": "66984",
         "complex cataract surgery": "66982", "injection": "67028"}
_KIN = {"66984": "66982", "66982": "66984"}                 # one operation; which of the two it was is known only afterwards
_PROCEDURES = {**{name.lower(): code for code, name in tr.NAMES.items()}, **_ALSO}


def day(d: dt.date) -> str:
    return f"{d:%b} {d.day}, {d.year}"


_NAMES_EYE = re.compile(r"\b(?:(?:right|left|both|either) eyes?|od|os|ou|rt|lt)\b")


def procedure(words: str | None) -> str | None:
    """The code of a treatment that is named without a drug: "SLT", "Cataract surgery right eye"."""
    said = (words or "").lower()
    return _PROCEDURES.get(" ".join(said.split())) or _PROCEDURES.get(" ".join(_NAMES_EYE.sub(" ", said).split()).strip(" ,;:-"))


@functools.lru_cache(4096)
def product(name: str) -> tuple[str | None, bool | None]:
    """(the product that is named, is it the high dose of aflibercept). Letters say "Eylea PFS", "Eylea (aflibercept) injection x 6", "aflibercept J0178". Two different products, or none that is known: (None, None).
    Aflibercept is sold in two strengths that insurers approve apart; None: this name does not tell which."""
    known = {**cds.NAMES, **{" ".join(cds._words(k)): cds.NAMES.get(v, frozenset()) for k, v in papers._ONE_BRAND.items()}}
    words, found, i = cds._words(name), {}, 0
    brand = {" ".join(cds._words(k)): v for k, v in papers._ONE_BRAND.items()}
    read = papers._product(name)
    if read in cds.NAMES or read in papers._ONE_BRAND.values() or read == "eylea hd":
        found = {read: cds.NAMES.get(read) or cds.read(read).ingredients}
    else:
        while i < len(words):
            n = next((n for n in (4, 3, 2, 1) if i + n <= len(words) and known.get(" ".join(words[i:i + n]))), 0)
            if n:
                said = " ".join(words[i:i + n])
                found[brand.get(said, said)] = known[said]
            i += n or 1
    # "Eylea (aflibercept)": the substance beside its own brand says nothing more
    found = {k: v for k, v in found.items() if not (papers._generic(k) and any(o != k and w == v and not papers._generic(o) for o, w in found.items()))}
    if len(found) != 1:
        return None, None
    [(it, made)] = found.items()
    if made != cds.NAMES["aflibercept"]:
        return it, None
    said = " ".join(re.findall(r"[a-z]+|\d+", name.lower()))
    if it == "eylea hd" or re.search(r"\bhd\b|\b8 mg\b|\bj 0177\b", said):
        return ("eylea hd" if it in ("eylea hd", "eylea", "aflibercept") else it), True
    return it, None if it == "aflibercept" and not re.search(r"\b2 mg\b|\bj 0178\b", said) else False


def differ(a: str, b: str) -> str:
    """Are these two drugs? "yes" | "perhaps" (one of them does not say which strength) | "no"."""
    (x, hx), (y, hy) = product(a), product(b)
    if hx is not None and hy is not None and hx != hy:
        return "yes"
    if x and y and {hx, hy} == {True, None} and cds.read(x).ingredients == cds.read(y).ingredients:
        return "perhaps"
    if x == y == "aflibercept" or not x or not y:           # two names that nobody can read are one drug only if they are written alike
        return "yes" if papers.another(a, b) else "no"
    return "yes" if papers.another(x, y) else "no"


def injected(drug: str) -> bool:
    """Is it given in the clinic?"""
    return bool(cds.read(drug).ingredients & (papers._RETINA | papers._named("durysta", "idose")))


def once(drug: str) -> bool:
    """An implant that is put in once: when it is in, nobody needs a new approval."""
    return product(drug)[0] in ("durysta", "idose", "idose tr")


def same_family(a: str, b: str) -> bool:
    """Can one take the place of the other in one eye? Only then does the new one mean that the old one is over: a patient may get Syfovre and Eylea side by side, or a steroid between two injections."""
    x, y = cds.read(a).ingredients, cds.read(b).ingredients
    return any(x & f and y & f for f in (papers._named("anti vegf"), papers._named("pegcetacoplan", "avacincaptad")))


def _drug(a) -> str | None:
    """The drug this approval was given for, readable or not. None: it is for a procedure."""
    name = a["drug"]
    if not name or not cds.read(name).ingredients and not product(name)[0] and a["cpt_code"] and (a["cpt_code"] not in tr.NEEDS_DRUG or procedure(name) == a["cpt_code"]):
        return None
    return name


def name_of(a) -> str:
    return a["drug"] or tr.NAMES.get(a["cpt_code"]) or f"Code {a['cpt_code']}"


def label(a, eyes=None) -> str:
    return f"{name_of(a)}, {EYES[a['eye'] if eyes is None or len(eyes) != 1 else eyes[0]]}"


def fits(a, g) -> str:
    """Is this treatment ({code, name, eye, drug}) what the approval was given for? "yes" | "maybe" (the drug or the eye was not written down) | "no"."""
    if a["eye"] in ("OD", "OS") and g["eye"] in ("OD", "OS") and a["eye"] != g["eye"] or a["cpt_code"] and g["code"] and a["cpt_code"] != g["code"]:
        return "no"
    sure = "yes" if a["eye"] not in ("OD", "OS") or g["eye"] in ("OD", "OS") else "maybe"
    drug = _drug(a)
    if not drug:
        return sure if g["code"] == a["cpt_code"] or not g["code"] and procedure(g.get("name")) == a["cpt_code"] else "no"
    if g["drug"]:
        return {"yes": "no", "perhaps": "maybe", "no": sure}[differ(drug, g["drug"])]
    if a["cpt_code"] and a["cpt_code"] == g["code"]:
        return "maybe" if g["code"] in tr.NEEDS_DRUG else sure
    injection = g["code"] in tr.NEEDS_DRUG if g["code"] else re.search(r"inject|implant", g.get("name") or "", re.I)
    return "maybe" if injection and injected(drug) else "no"


def start(a) -> dt.date:
    """Without a first day (rows from before migration 064) it counts from the day it was entered."""
    return a["valid_from"] or a["entered"]


def used(a, treatments) -> tuple[int, int]:
    """(surely, perhaps as well) given under this approval: counted on this chart."""
    found = [fits(a, g) for g in treatments if start(a) <= g["done_on"] <= a["valid_until"]]
    return found.count("yes"), found.count("maybe")


def _of_payer(a, payer, plans) -> bool:
    """Was it given by this insurer? An approval that names none may have been. Both plans of a patient can be with one insurer: then the member ID says which."""
    if not a["payer_id"] or not payer:
        return True
    if insured.key(a["payer_id"]) != insured.key(payer):
        return False
    return not (len(plans) == 2 and plans[0]["payer"] == plans[1]["payer"] and insured.key(a["member_id"]) == insured.key(plans[1]["member"]))


_APPROVED = "SELECT a.*, a.created_at::date AS entered FROM prior_auths a WHERE a.status = 'approved' AND a.auth_number IS NOT NULL AND a.valid_until IS NOT NULL AND a.removed_at IS NULL"
_GIVEN = "SELECT treatment_id, patient_id, encounter_id, code, name, eye, drug, done_on FROM treatments WHERE removed_at IS NULL"


# ---------- the claim ----------

def for_claim(conn, patient_id, dos, lines, encounter_id=None, payer=None, keep=None) -> tuple[str | None, str | None]:
    """The number that belongs on a claim with these codes, and why a person should look before it goes. encounter_id: the visit, whose treatments say which drug it was. payer: who gets the claim (else the chart's
    insurer). keep: the number the claim has: it stays while its approval still fits, also when a newer one is on file."""
    dos = dt.date.fromisoformat(str(dos)[:10])
    plans = insured.plans(insured.chart(conn, patient_id))
    payer = payer or (plans[0]["payer"] if plans else None)
    given = conn.execute(f"{_GIVEN} AND patient_id = %s AND done_on <= %s", (patient_id, dos)).fetchall()       # what came later took nothing from this visit's approval
    here = [g for g in given if encounter_id and str(g["encounter_id"]) == str(encounter_id)]
    parts = [(n, x["code"], eye) for n, x in enumerate(lines) for eye in next((tr.EYES[m] for m in x["modifiers"] if m in tr.EYES), ["NA"])]      # a line for both eyes has two

    def level(a, code, eye):
        found = {fits(a, g) for g in here if (g["code"], g["eye"]) == (code, eye)} or {fits(a, {"code": code, "eye": eye, "drug": None})}
        return next(x for x in ("yes", "maybe", "no") if x in found)
    good, wrong = [], []                                       # approvals that hold for something on this claim; what does not hold: (which part, how weak a reason, why)
    for a in conn.execute(f"{_APPROVED} AND a.patient_id = %s ORDER BY a.created_at DESC, a.auth_id", (patient_id,)).fetchall():
        fit = {p: level(a, *p[1:]) for p in parts}
        # an old approval without a first day has none on file: it held for every earlier visit as well
        mine, in_time = _of_payer(a, payer, plans), (a["valid_from"] is None or a["valid_from"] <= dos) and dos <= a["valid_until"]
        # a letter that names the drug alone never goes with an injection whose drug nobody wrote down: it gets the number once somebody has
        takes = {p for p, x in fit.items() if x == "yes" or x == "maybe" and a["cpt_code"]}
        if mine and in_time and takes:
            good.append((a, takes, any(fit[p] == "yes" for p in takes), used(a, given)[0]))
        elif mine and in_time:
            wrong += [(p, 2, f"approval {a['auth_number']} is for {label(a)}, and that name does not tell which strength: ask the insurer before sending") for p, x in fit.items()
                      if x == "maybe" and any(g["drug"] and (g["code"], g["eye"]) == p[1:] for g in here)]
            wrong += [(p, 2, f"approval {a['auth_number']} is for {label(a)} (code {a['cpt_code']}), and this claim has {p[1]}: ask the insurer before sending") for p in parts
                      if _KIN.get(a["cpt_code"]) == p[1] and fits(a, {"code": a["cpt_code"], "eye": p[2], "drug": None}) == "yes"]
        # one from the patient's other insurer is that one's business
        elif not a["closed_at"] and (dos - a["valid_until"]).days <= 365 and (mine or insured.key(a["payer_id"]) not in [x["payer"] for x in plans]):
            why = f"was given by {a['payer_id']}" if not mine else f"ended {day(a['valid_until'])}" if a["valid_until"] < dos else f"begins {day(a['valid_from'])}"
            wrong += [(p, 1, f"no insurer approval on file covers this visit: the one for {label(a)} {why}. Enter the new one on the patient's page (Insurer approvals), or approve this claim if none is needed")
                      for p, x in fit.items() if x == "yes"]
    best, over = None, None
    ranked = [(not sure, bool(a["treatments_allowed"] and n > a["treatments_allowed"]), a["auth_number"] != keep, k, a, takes, n) for k, (a, takes, sure, n) in enumerate(good)
              if any({p for p in parts if p[0] == x} <= takes for x in range(len(lines)))]
    if ranked:
        _, too_many, _, _, best, taken, n = min(ranked, key=lambda r: r[:4])
        over = too_many and f"approval {best['auth_number']} ({label(best)}) is for {best['treatments_allowed']} treatment{'s' * (best['treatments_allowed'] > 1)}, and {n} are counted since {day(start(best))}: ask the insurer before sending"
    number, open_ = best and best["auth_number"], set(parts) - (taken if best else set())
    others = {a["auth_number"]: a for a, takes, _, _ in good if takes & open_ and a["auth_number"] != number}
    if over:
        return number, over
    if len(others) + bool(best) > 1:
        said = " and ".join(f"{a['auth_number']} ({label(a)})" for a in ([best] if best else []) + list(others.values()))
        return number, f"this visit has more than one approval, {said}, and a claim carries one number: ask the insurer how it wants them"
    open_ -= {p for a, takes, _, _ in good for p in takes}
    # what the insurer was asked about electronically, and wants no approval for, or has not approved (ask_insurer.py)
    none, asked = ask_insurer.on_claim(conn, patient_id, {p: [g for g in here if (g["code"], g["eye"]) == p[1:]] or [{"code": p[1], "name": None, "eye": p[2], "drug": None}] for p in open_}, payer, dos) if open_ else (set(), [])
    open_ -= none
    wrong += [(p, 0, why) for p, why in asked]
    # what is not covered, the nearest approval first
    left = [(k, why) for p, k, why in wrong if p in open_]
    if not left and not best and others:                       # a line for both eyes, and the letter names one
        left = [(1, f"approval {a['auth_number']} is for {label(a)} only, and this claim has both eyes on one line: ask the insurer before sending") for a in others.values()]
    return number, min(left, key=lambda x: x[0])[1] if left and payer else None


# ---------- what runs out ----------

def _same(a, b) -> bool:
    """Are two approvals for one thing?"""
    x, y = _drug(a), _drug(b)
    return differ(x, y) == "no" if x and y else x == y and a["cpt_code"] == b["cpt_code"]


def _instead(b, a) -> bool:
    """Does approval b do for what a was for? Also one that names only the injection."""
    return _same(a, b) or not _drug(b) and b["cpt_code"] in tr.NEEDS_DRUG and bool(_drug(a)) and injected(_drug(a)) and a["cpt_code"] in (None, b["cpt_code"])


def _covers(b, eye) -> bool:
    return b["eye"] in (None, "OU") or b["eye"] == eye


def _over(a, eye, rows, today) -> bool:
    """Surely nobody needs a new one."""
    drug, late = _drug(a), (today - a["valid_until"]).days
    mine = [g for g in rows["treatments"] if (fits(a, g) != "no" or _KIN.get(a["cpt_code"]) == g["code"] is not None and g["eye"] == eye) and (eye is None or g["eye"] in (eye, "NA"))]
    done = sum(g["done_on"] >= start(a) for g in mine)
    if once(drug) if drug else a["cpt_code"] not in tr.NEEDS_DRUG:       # an operation, a laser, an implant that stays: done
        return done >= (a["treatments_allowed"] or 1) or late > STALE
    last = max((g["done_on"] for g in mine), default=None)
    if late > STALE and (last is None or (today - last).days > UNUSED):
        return True
    if not drug:
        return False

    def replaced(e):
        """Another one of its family was given twice in this eye since, and this one not again. Once may have been an extra one."""
        ended = max((g["done_on"] for g in mine if g["eye"] == e), default=None)
        return ended and sum(g["eye"] == e and g["done_on"] > ended and bool(g["drug"]) and same_family(drug, g["drug"]) and differ(drug, g["drug"]) == "yes" for g in rows["treatments"]) >= 2
    eyes = [eye] if eye else sorted({g["eye"] for g in mine})
    if eyes and all(replaced(e) for e in eyes):
        return True
    listed = [m for m in rows["meds"] if cds.read(m["name"]).ingredients and differ(drug, m["name"]) != "yes" and (eye is None or m["eye"] in (eye, "OU", "NA", None))]
    return bool(listed) and all(m["status"] != "active" for m in listed) and not mine


def _state(a, rows, today, by) -> tuple[str, str] | None:
    """What is wrong with this approval up to the day `by`, in words, or None. Without the days: they are looked at for all approvals of one drug together (`_holds`)."""
    payers = [p["payer"] for p in rows["plans"]]
    if a["payer_id"] and payers and insured.key(a["payer_id"]) not in payers:
        return "insurer", f"was given by {a['payer_id']}, and the insurer on the chart is now {payers[0]}"
    allowed, (sure, maybe) = a["treatments_allowed"], used(a, rows["treatments"])
    if not allowed or allowed == 1 and not sure + maybe or not _drug(a) and a["cpt_code"] not in tr.NEEDS_DRUG:       # an operation is not a series
        return None
    left, unsure = allowed - sure - maybe, f" ({maybe} of them without a drug or eye written down)" if maybe else ""
    counted = f"{sure + maybe} of {allowed} treatments counted since {day(start(a))}{unsure}"
    return ("used up", f"is used up: {counted}") if left < 1 else ("one left", f"has one treatment left: {counted}") if left == 1 and by > today else None


def _holds(a, on) -> bool:
    return start(a) <= on <= a["valid_until"]


def watch(rows, today: dt.date, now: bool = False) -> list[dict]:
    """The approvals of one patient that somebody has to do something about; one entry per letter. `rows`: approvals, treatments, meds, visits (days that are booked), plans.
    now: only what does not hold TODAY, for the page of a visit; else also what ends or is used up soon."""
    live = [a for a in rows["approvals"] if not a["closed_at"]]
    if not live or not rows["plans"]:                      # no insurer on the chart: nobody to ask, and the claim says so itself
        return []
    by = today if now else today + dt.timedelta(days=SOON)
    days = [today] if now else sorted({v for v in rows["visits"] if today <= v <= by})
    state = {a["auth_id"]: _state(a, rows, today, by) for a in live}
    out = {}
    for a in live:
        for eye in ("OD", "OS") if a["eye"] == "OU" else (a["eye"],):
            if not ask_insurer.seconds(rows, a) and any(ask_insurer.stopped(r, rows, eye, today) and ask_insurer.same(r, a) for r in rows.get("requests", ())):
                continue
            same = [b for b in live if _instead(b, a) and _covers(b, eye)]
            # on the day of a visit one treatment that is left is enough; and at the end of the next 30 days one must still hold that is not nearly used up
            at = lambda d: any(_holds(b, d) and (not (x := state[b["auth_id"]]) or x[0] == "one left") for b in same)       # noqa: E731
            if all(at(d) for d in days) and (now or any(not state[b["auth_id"]] and b["valid_until"] >= by for b in same)) \
                    or max(same, key=lambda b: (b["valid_until"], b["created_at"], str(b["auth_id"]))) is not a or _over(a, eye, rows, today):
                continue
            out.setdefault(a["auth_id"], (a, [], []))
            out[a["auth_id"]][1].append(eye)
            out[a["auth_id"]][2].append(at)
    ahead = min((v for v in rows["visits"] if v >= today), default=None)
    found = []
    for a, eyes, at in out.values():
        left = (a["valid_until"] - today).days
        kind, words = ("ended", f"ended {day(a['valid_until'])}") if left < 0 else state[a["auth_id"]] or (
            ("begins", f"begins only on {day(start(a))}") if start(a) > today else ("ends", f"ends {'today' if not left else 'tomorrow' if left == 1 else f'on {day(a['valid_until'])}, in {left} days'}"))
        found.append({"auth_id": a["auth_id"], "patient_id": a["patient_id"], "drug": name_of(a), "eye": eyes[0] if len(eyes) == 1 else "OU", "for": label(a, eyes), "kind": kind, "text": words, "number": a["auth_number"], "until": a["valid_until"], "next_visit": ahead, "second": ask_insurer.seconds(rows, a),
                      "too_late": bool(ahead) and not all(f(ahead) for f in at), "asked_on": a["asked_on"], "look_again_on": a["look_again_on"]})
    return sorted(found, key=lambda f: (f["until"], f["for"], str(f["auth_id"])))


def load(conn, ids=None) -> dict:
    """Per patient the rows that `watch` needs. ids: these patients; None: everybody with an approval that may have to be renewed."""
    if ids is None:
        ids = [r["patient_id"] for r in conn.execute("SELECT DISTINCT patient_id FROM prior_auths WHERE status = 'approved' AND removed_at IS NULL AND closed_at IS NULL AND valid_until IS NOT NULL").fetchall()]
    out = {i: {"approvals": [], "treatments": [], "meds": [], "visits": [], "plans": [], "requests": [], "last_visit": None} for i in ids}
    for key, q in (("approvals", f"{_APPROVED} AND a.patient_id = ANY(%s) ORDER BY a.valid_until DESC, a.created_at DESC, a.auth_id"), ("treatments", f"{_GIVEN} AND patient_id = ANY(%s) ORDER BY done_on, treatment_id"),
                   ("meds", "SELECT patient_id, name, eye, status FROM medications WHERE patient_id = ANY(%s) ORDER BY med_id"),
                   ("visits", "SELECT patient_id, starts_at::date AS day FROM appointments WHERE patient_id = ANY(%s) AND status = 'scheduled' AND starts_at >= current_date ORDER BY starts_at")):
        for r in conn.execute(q, (list(ids),)).fetchall():
            out[r["patient_id"]][key].append(r["day"] if key == "visits" else r)
    for r in conn.execute(f"SELECT patient_id, {', '.join(insured.FIELDS)} FROM patients WHERE patient_id = ANY(%s)", (list(ids),)).fetchall():
        out[r["patient_id"]]["plans"] = insured.plans(r)
    for r in ask_insurer.requests(conn, list(ids)):
        out[r["patient_id"]]["requests"].append(r)
    for r in conn.execute("SELECT DISTINCT ON (e.patient_id) e.patient_id, e.encounter_id, e.date_of_service AS day FROM encounters e WHERE e.patient_id = ANY(%s) "
                          "AND e.status IN ('signed', 'billed') ORDER BY e.patient_id, e.date_of_service DESC, e.signed_at DESC", (list(ids),)).fetchall():
        out[r["patient_id"]]["last_visit"] = r
    return out


def of_visit(conn, e, today: dt.date) -> list[dict]:
    """For the technician and the physician, before the needle: what is given in the clinic and whose approval does not hold today."""
    if e["status"] not in ("queued", "in-progress") or not conn.execute("SELECT 1 FROM prior_auths WHERE patient_id = %(p)s AND status = 'approved' UNION ALL SELECT 1 FROM approval_requests WHERE patient_id = %(p)s LIMIT 1", {"p": e["patient_id"]}).fetchone():
        return []
    rows = load(conn, [e["patient_id"]])[e["patient_id"]]
    here = {a["auth_id"] for a in rows["approvals"] if not (d := _drug(a)) or injected(d)}
    found = [f for f in watch(rows, today, now=True) if f["auth_id"] in here]
    asked = ask_insurer.of_visit(rows, found, today)
    # a chart that may hold two people: whose approval it is, nobody knows (join_charts.py)
    if (found or asked) and join_charts.mixed_up(conn, e["patient_id"], "provider"):
        return []
    return audit.read(conn, "prior_auths", found, "auth_id") + audit.read(conn, "approval_requests", asked, "auth_id")


@app.get("/approvals", dependencies=[Depends(auth.require_role(*DESK))])
def approvals_running_out(conn=conn_for):
    today, found = db.today(conn), []
    for rows in load(conn).values():
        found += [{**f, "can_ask": ask_insurer.can_ask(rows, f["drug"], f["eye"]) and not f["second"]} for f in watch(rows, today)
                  if (not f["look_again_on"] or f["look_again_on"] <= today) and (f["second"] or not ask_insurer.under_way(rows, f["drug"], f["eye"], today))]
    who = {p["patient_id"]: p for p in conn.execute("SELECT patient_id, first_name, last_name, dob, phone FROM patients WHERE patient_id = ANY(%s)", ([f["patient_id"] for f in found],)).fetchall()}
    audit.read(conn, "patients", list(who.values()), "patient_id")
    return audit.read(conn, "prior_auths", [{**who[f["patient_id"]], **f} for f in sorted(found, key=lambda f: (f["until"], str(f["auth_id"])))], "auth_id")


# ---------- the patient's page ----------

def _patient(conn, patient_id):
    if not (p := conn.execute(f"SELECT patient_id, {', '.join(insured.FIELDS)} FROM patients WHERE patient_id = %s", (patient_id,)).fetchone()):
        raise HTTPException(404, "patient not found")
    return p


def _awaited(conn, patient_id) -> list[dict]:
    """A sheet of facts went to the insurer (papers.py), and the front desk still waits for the answer."""
    return conn.execute("SELECT task_id, title, eye, created_at::date AS since FROM tasks WHERE patient_id = %s AND kind = 'clinical' AND status = 'open' AND starts_with(title, %s) ORDER BY created_at", (patient_id, papers.ANSWER)).fetchall()


def _asked_for(task) -> str:
    return re.sub(r", (?:right eye|left eye|both eyes)$", "", task["title"].removeprefix(papers.ANSWER))


@app.get("/patients/{patient_id}/approvals", dependencies=[Depends(auth.require_role(*EVERYBODY))])
def patient_approvals(patient_id: UUID, conn=conn_for):
    p, today = _patient(conn, patient_id), db.today(conn)
    rows = load(conn, [patient_id])[patient_id]
    needs = {f["auth_id"]: f for f in watch(rows, today)}
    out = []
    for a in rows["approvals"]:
        sure, maybe = used(a, rows["treatments"])
        drug = _drug(a)
        out.append({k: a[k] for k in ("auth_id", "auth_number", "eye", "valid_from", "valid_until", "treatments_allowed", "payer_id", "asked_on", "look_again_on", "closed_at")}
                   | {"name": name_of(a), "for": label(a), "used": sure, "perhaps": maybe, "over": a["valid_until"] < today, "needs": (f := needs.get(a["auth_id"])),
                      "can_ask": bool(f) and not f["second"] and not ask_insurer.under_way(rows, f["drug"], f["eye"], today) and ask_insurer.can_ask(rows, f["drug"], f["eye"]),
                      # neither a drug we know nor one of our treatments: nothing can be counted, only the last day is watched
                      "unknown": bool(drug and not product(drug)[0] or not drug and a["cpt_code"] not in tr.NAMES)})
    audit.read(conn, "prior_auths", out, "auth_id")
    asked = ask_insurer.shown(conn, rows, today)
    waits = {r["task_id"] for r in rows["requests"] if r["task_id"] and r["status"] != "stopped"}      # one that an approval ended, and that was opened again when this was a mistake, is awaited like any other
    return {"approvals": out, "requests": asked, "electronic": bool(rows["plans"] and rows["last_visit"]) and clearinghouse.can_ask(rows["plans"][0]["payer"]), "test": clearinghouse.environment() == "test", "plans": [{"payer": x["payer"], "member": x["member"]} for x in insured.plans(p)],
            "awaited": [{"drug": _asked_for(t), "eye": t["eye"]} for t in audit.read(conn, "tasks", _awaited(conn, patient_id), "task_id") if t["task_id"] not in waits]}


class ApprovalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    drug: required_text(2, 80)                                  # as the letter says it: a drug, a treatment, or its code
    eye: Literal["OD", "OS", "OU"] | None                       # None: the letter names no eye
    auth_number: str = Field(max_length=50, pattern=r"^[A-Za-z0-9][A-Za-z0-9 .\-]*$")      # what an 837 can carry (claims.CorrectIn)
    valid_from: dt.date
    valid_until: dt.date
    treatments_allowed: int | None = Field(None, ge=1, le=99)
    plan: Literal[1, 2] | None = None                           # which of the patient's two insurers gave it
    payer: str | None = Field(None, max_length=80)              # that insurer as the page showed it: another desk may have changed it since


def _read_name(words: str) -> tuple[str, str | None]:
    """"Eylea (67028)" -> the drug and its code; "66984" -> the treatment of that code. The number of a package ("61755-005-02") is no code."""
    code = re.search(r"(?<![\w.-])(\d{5})(?:[- ](?:LT|RT|50))?(?![\w.-])", words, re.I)
    name = " ".join(re.sub(r"\(\s*\)", " ", re.sub(r"\b(?:cpt|code)\b", " ", words.replace(code[0], " "), flags=re.I)).split()).strip(" ,;:-") if code else words
    code = code and code[1] or procedure(name)
    return name or tr.NAMES.get(code) or f"Code {code}", code


def _follow(conn, patient_id) -> None:
    """The claims of this patient that wait for the biller take the number that is right now."""
    for c in conn.execute("SELECT claim_id FROM billing_claims JOIN encounters e USING (encounter_id, clinic_id) WHERE e.patient_id = %s AND clearinghouse_status = 'review' AND superseded_at IS NULL AND closed_at IS NULL "
                          "AND last_attempt_at IS NULL AND replaces_claim_id IS NULL ORDER BY claim_id", (patient_id,)).fetchall():
        charges.refresh(conn, c["claim_id"])


@app.post("/patients/{patient_id}/approvals", status_code=201)
def enter_approval(patient_id: UUID, body: ApprovalIn, user=Depends(auth.require_role(*EVERYBODY)), conn=conn_for):
    """Type in what the insurer's letter says."""
    plans = insured.plans(_patient(conn, patient_id))
    if not plans:
        raise HTTPException(422, "no insurer is on this chart: enter the insurance first, so that the approval belongs to one")
    if body.plan == 2 and len(plans) < 2 or body.plan is None and len(plans) == 2:
        raise HTTPException(422, "this patient has two insurers: choose which one gave the approval" if len(plans) == 2 else "this patient has no second insurer on file")
    if body.valid_until < body.valid_from:
        raise HTTPException(422, "the last day is before the first day")
    if (body.valid_until - body.valid_from).days > 3 * 366 or abs((body.valid_from - db.today(conn)).days) > 3 * 366:
        raise HTTPException(422, "check the years: these days are more than three years apart, or away from today")
    ask_insurer.hold(conn, patient_id)                         # the insurer's own answer may be arriving at this moment
    name, code = _read_name(body.drug)
    plan = plans[(body.plan or 1) - 1]
    if body.payer is not None and insured.key(body.payer) != plan["payer"]:
        raise HTTPException(409, f"the insurance on this chart was changed meanwhile: it is {plan['payer']} now, not {body.payer}. Look at the letter again")
    a = {"drug": name, "cpt_code": code, "eye": body.eye}
    for b in conn.execute(f"{_APPROVED} AND a.patient_id = %s AND a.auth_number = %s", (patient_id, body.auth_number)).fetchall():
        if _same(a, b) and b["eye"] == body.eye and b["valid_until"] == body.valid_until:
            raise HTTPException(409, f"approval {body.auth_number} for {label(b)} until {day(b['valid_until'])} is on file already. If something in it is wrong, take it off first")
    row = conn.execute("INSERT INTO prior_auths (clinic_id, patient_id, cpt_code, drug, eye, status, auth_number, valid_from, valid_until, treatments_allowed, payer_id, member_id, entered_by) "
                       "VALUES (current_clinic(), %s, %s, %s, %s, 'approved', %s, %s, %s, %s, %s, %s, %s) RETURNING *",
                       (patient_id, code, name, body.eye, body.auth_number, body.valid_from, body.valid_until, body.treatments_allowed, plan["payer"], plan["member"], user["sub"])).fetchone()
    arrived(conn, user["sub"], patient_id, row)
    return row


def arrived(conn, who, patient_id, row) -> None:
    """A new approval is on file, typed in or from the insurer itself (ask_insurer.py; who None): what waited for it goes on."""
    ask_insurer.arrived(conn, who, patient_id, row)
    mine = conn.execute(f"{_APPROVED} AND a.patient_id = %s", (patient_id,)).fetchall()
    theirs = {r["task_id"] for r in ask_insurer.requests(conn, [patient_id])}      # these were looked at by ask_insurer.arrived
    for t in [t for t in _awaited(conn, patient_id) if t["task_id"] not in theirs]:      # what the front desk was waiting for has come: asked for both eyes, the answer may be two letters
        asked = {"drug": _asked_for(t), "cpt_code": procedure(_asked_for(t))}
        eyes = {b["eye"] for b in mine if b["entered"] >= t["since"] and _same(b, asked)}
        if _same(row, asked) and (not t["eye"] or eyes & {None, "OU", t["eye"]} or t["eye"] == "OU" and eyes >= {"OD", "OS"}):
            conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE task_id = %s", (who, f"Approved, number {row['auth_number']}, until {day(row['valid_until'])}", t["task_id"]))
    _follow(conn, patient_id)


def _one(conn, auth_id):
    if not (a := conn.execute(f"{_APPROVED} AND a.auth_id = %s FOR UPDATE", (auth_id,)).fetchone()):
        raise HTTPException(409, "this approval was taken off meanwhile")
    return a


class AskedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    look_again_on: dt.date | None = None


@app.post("/approvals/{auth_id}/asked")
def asked_insurer(auth_id: UUID, body: AskedIn, user=Depends(auth.require_role(*DESK)), conn=conn_for):
    """The insurer was asked for a new one: off the list until the day it is looked at again."""
    today = db.today(conn)
    when = body.look_again_on or today + dt.timedelta(days=AGAIN)
    if not 0 < (when - today).days <= 60:
        raise HTTPException(422, "choose a day within the next 60 days")
    _one(conn, auth_id)
    return conn.execute("UPDATE prior_auths SET asked_on = %s, asked_by = %s, look_again_on = %s WHERE auth_id = %s RETURNING auth_id, asked_on, look_again_on", (today, user["sub"], when, auth_id)).fetchone()


@app.post("/approvals/{auth_id}/not-needed")
def not_needed(auth_id: UUID, user=Depends(auth.require_role(*DESK)), conn=conn_for):
    """No new one is wanted (the drug was stopped, the insurer asks for none any more). Also the older ones for the same, or each would come up in turn. They still count for the visits of their time."""
    ask_insurer.hold(conn, auth_id=auth_id)
    a = _one(conn, auth_id)
    if start(a) > db.today(conn):                              # the row was about the days before it begins
        raise HTTPException(409, f"this approval begins only on {day(start(a))}: nobody would hear when it ends. If it is wrong, take it off")
    both = [b["auth_id"] for b in conn.execute(f"{_APPROVED} AND a.patient_id = %s AND a.closed_at IS NULL", (a["patient_id"],)).fetchall()
            if _same(a, b) and (a["eye"] in (None, "OU") or b["eye"] == a["eye"]) and b["valid_until"] <= a["valid_until"]]
    conn.execute("UPDATE prior_auths SET closed_at = now(), closed_by = %s WHERE auth_id = ANY(%s)", (user["sub"], both))
    ask_insurer.unwanted(conn, user["sub"], both, "Not needed any more.")
    return {"closed": both}


class RemoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 300)


@app.post("/approvals/{auth_id}/remove")
def remove_approval(auth_id: UUID, body: RemoveIn, user=Depends(auth.require_role(*EVERYBODY)), conn=conn_for):
    """Entered by mistake. The row stays on file; it counts for nothing, and a claim that waits loses its number. One that went out with it is the biller's to look at."""
    ask_insurer.hold(conn, auth_id=auth_id)
    a = _one(conn, auth_id)
    conn.execute("UPDATE prior_auths SET removed_at = now(), removed_by = %s, removed_reason = %s WHERE auth_id = %s", (user["sub"], body.reason, auth_id))
    ask_insurer.unwanted(conn, user["sub"], [auth_id], "The approval it was about was entered by mistake.")
    ask_insurer.open_again(conn, a)
    _follow(conn, a["patient_id"])
    # one that waits or was not sent yet follows (worker.py looks again before sending); of what went out the biller hears, unless another approval with this number covers it
    for c in conn.execute("SELECT b.*, e.date_of_service AS dos FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) WHERE e.patient_id = %s AND b.prior_auth_number = %s AND b.superseded_at IS NULL "
                          "AND b.clearinghouse_status NOT IN ('review', 'pending', 'queued') ORDER BY e.date_of_service", (a["patient_id"], a["auth_number"])).fetchall():
        if for_claim(conn, a["patient_id"], c["dos"], c["cpt_codes"], c["encounter_id"], c["payer_id"], c["prior_auth_number"])[0] != c["prior_auth_number"]:
            _task(conn, a["patient_id"], c["encounter_id"], "claim-review", "This claim has an approval number that was entered by mistake", None, "biller",
                  detail=f"Visit of {day(c['dos'])}, approval {a['auth_number']} ({label(a)}): {body.reason}. Correct the claim if it needs another number.")
    return {"auth_id": auth_id}


from . import ask_insurer  # noqa: E402   # the requests to the insurer (migration 068); it builds on this module
