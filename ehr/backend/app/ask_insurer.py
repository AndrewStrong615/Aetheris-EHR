"""Asking an insurer for an approval (prior authorization) electronically, and following it until there is an answer (migration 068).
POST /patients/{id}/approvals/ask, POST /papers/{id}/send; the rest happens by itself, in the billing worker (`process`, `renew`).

BUILT AND TESTED AGAINST A TEST INSURER ONLY (clearinghouse.StubClearinghouse: files in the outbox, made-up rules). Nothing leaves the building. A real one needs andrew's yes, a contract and a BAA, and a
biller's word on the service types, units and limits below.

It adds no second place for anything:
- What goes out is the sheet of facts that exists already (papers.py: rows of the signed chart, no argument), worked out anew right before it is sent, with the 278 request around it.
- What comes back approved becomes an ordinary approval (approvals.py), so the number on the claim, the count of treatments and the warning before the end work as for a letter somebody typed in.
- Waiting is the front desk's task "Insurer's answer: ..." that a printed sheet makes as well. It is hidden while there is nothing to do (`QUIET`).

When a request begins: the physician asked for it, or ordered a drug that is given here and has no approval (one line in the signing window, which can be taken off); an approval is about to run out (`renew`); or
somebody pressed "Ask the insurer". When a person hears of it: refused (the physicians), wants more or does not know the patient (front desk), no answer for a week, or it could not be sent: then the sheet is
printed, as before. AN ANSWER COUNTS ONLY WHEN IT SURELY IS THE ANSWER to this request: our own number, the member, every code and the eye, one approval number, a first and a last day. Anything else is read
by a person (`_unlike`).

Sending twice: the request carries our number, and the insurer is asked for that number before anything is sent again (`process`).
"""
import datetime as dt
import logging
import re
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict

from . import approvals as ap, audit, auth, cds, charges, clearinghouse, db, drop_plan, insured, join_charts, logsafe, papers, returns, scribe_review as sr, worker, x12
from .main import FRONT, _task, app, conn_for
from .textcheck import required_text

log = logging.getLogger("ehr.ask_insurer")
LATE, LATE_URGENT = 7, 3                     # days without an answer: then the front desk calls. Insurers of public plans owe an answer within 7 days, 72 hours when it is urgent
LOOK_SECONDS = (3600, 12 * 3600)             # a request without an answer is looked at every hour at first, later twice a day, until there is one or the front desk closes its task
ONGOING = 120                                # an approval is renewed by itself only for a drug that was given within so many days
ONCE_IN = 60                                 # ... and never twice within so many days
FRESH = 180                                  # ... from the facts of a signed visit that is not older
LIVE = ("ready", "sending", "waiting")
LOOK = "The insurer's answer needs a person: "

# Tasks nobody has to do anything about (GET /tasks): the sheet goes by itself within minutes, or the insurer has the request and its time is not over
QUIET = ("EXISTS (SELECT 1 FROM approval_requests r JOIN papers x USING (paper_id) WHERE x.task_id = t.task_id AND r.status IN ('ready', 'sending') AND r.created_at > now() - interval '15 minutes') "
         "OR EXISTS (SELECT 1 FROM approval_requests r WHERE r.task_id = t.task_id AND r.status = 'waiting' AND t.due_on > current_date)")


def codes(drug: str, eye: str | None = None) -> list[tuple[str, int]] | None:
    """What is asked for, with units: an injected drug whose code is certain and the injection, or a treatment. None: this cannot be asked for electronically (drops, a drug without a certain code)."""
    if p := charges.product(drug):
        return [(p[2], p[3] * (2 if eye == "OU" else 1)), ("67028", 1)]
    code = None if cds.read(drug).ingredients else ap.procedure(drug)
    return [(code, 1)] if code else None


def possible(plans, drug: str, eye: str | None) -> bool:
    return bool(plans and eye in ("OD", "OS", "OU") and codes(drug) and clearinghouse.can_ask(plans[0]["payer"]))


def same(a, b) -> bool:
    """One drug or treatment? {drug, cpt_code}, as approvals._same."""
    return ap._same({"cpt_code": ap.procedure(a["drug"]), **a}, {"cpt_code": ap.procedure(b["drug"]), **b})


def _covers(eye, other) -> bool:
    return eye in (None, "OU") or eye == other


def can_ask(rows, drug: str, eye: str | None) -> bool:
    """For the buttons: there is a signed visit whose facts can go along. rows: as approvals.load."""
    return bool(rows["last_visit"]) and possible(rows["plans"], drug, eye)


def requests(conn, ids: list) -> list[dict]:
    """Every request of these patients, the newest first."""
    return conn.execute("SELECT r.*, t.status AS task_status, t.due_on, r.created_at::date AS made_on, r.sent_at::date AS sent_on, r.answered_at::date AS answered_on, x.status AS paper_task, x.title LIKE 'Ask the physician first: %%' AS held "
                        "FROM approval_requests r JOIN papers p USING (paper_id) JOIN tasks x ON x.task_id = p.task_id LEFT JOIN tasks t ON t.task_id = r.task_id "
                        "WHERE r.patient_id = ANY(%s) ORDER BY r.created_at DESC, r.request_id", (ids,)).fetchall()


def label(r) -> str:
    return f"{r['drug']}, {ap.EYES[r['eye']]}"


def seconds(rows, a) -> bool:
    """Is this approval the patient's second insurer's? Requests go to the first one only."""
    plans = rows["plans"]
    return len(plans) == 2 and bool(a["payer_id"]) and insured.key(a["payer_id"]) == plans[1]["payer"] and not ap._of_payer(a, plans[0]["payer"], plans)


def _answered(r, rows, today: dt.date) -> bool:
    """An approval of this insurer for the same came after this request, for every eye it asked about, and its days are not over (an old letter typed in for the file answers nothing)."""
    since = [a for a in rows["approvals"] if a["created_at"] > r["created_at"] and a["valid_until"] >= today and ap._of_payer(a, r["payer_id"], rows["plans"]) and same(a, r)]
    return all(any(_covers(a["eye"], e) for a in since) for e in (("OD", "OS") if r["eye"] == "OU" else (r["eye"],)))


def standing(rows: dict, today: dt.date) -> list[dict]:
    """What stands between this patient and an approval: per drug and eye the newest request, unless it led to an approval, was ended by a person, or an approval came since. One that could not be sent counts
    until its sheet was printed: then the front desk's task for the answer says the rest."""
    out, seen = [], []
    for r in rows["requests"]:
        if any(same(r, s) and _covers(s["eye"], r["eye"]) for s in seen):
            continue
        seen.append(r)
        if r["status"] not in ("stopped", "approved") and (today - r["made_on"]).days <= 365 and not (r["status"] == "failed" and r["paper_task"] != "open") and not _answered(r, rows, today):
            out.append(r)
    return out


def words(r, today: dt.date) -> str:
    """Where it stands, for the patient's page, the visit and the claim."""
    on = r["sent_on"] and ap.day(r["sent_on"])
    said = f": “{r['status_detail'].rstrip('.')}”" if r["status_detail"] else ""
    return {"ready": "is being sent to the insurer", "sending": "is being sent to the insurer", "waiting": f"the insurer was asked on {on} and " + (f"has not decided yet{said}" if said and not _PENDING.fullmatch(r["status_detail"]) else "has not answered yet"),
            "not needed": f"the insurer said on {ap.day(r['answered_on'] or today)} that no approval is needed", "denied": f"the insurer refused it on {ap.day(r['answered_on'] or today)}{said}",
            "asks": f"the insurer's answer of {ap.day(r['answered_on'] or today)} needs a person{said}", "refused": f"the insurer did not take the request of {on}{said}",
            "failed": f"could not be sent electronically{said}: print it instead"}[r["status"]]


def stopped(r, rows, eye, today: dt.date) -> bool:
    """The insurer on the chart said in the last year, for the member number on the chart, that no approval is needed, and has given none since (then it does want them)."""
    return r["status"] == "not needed" and bool(rows["plans"]) and (r["payer_id"], insured.key(r["member_id"])) == (rows["plans"][0]["payer"], insured.key(rows["plans"][0]["member"])) and _covers(r["eye"], eye) \
        and (today - r["made_on"]).days <= 365 and not any(a["created_at"] > r["created_at"] and same(a, r) and ap._of_payer(a, r["payer_id"], rows["plans"]) for a in rows["approvals"])


def under_way(rows, drug, eye, today: dt.date) -> dict | None:
    """Somebody is at it already: the insurer has the request, or an open task speaks of its answer. Then the patient list does not say so a second time."""
    return next((r for r in standing(rows, today) if same(r, {"drug": drug}) and _covers(r["eye"], eye) and (r["status"] in (*LIVE, "failed") or r["task_status"] == "open")), None)


def of_visit(rows, found, today: dt.date) -> list[dict]:
    """Before the needle: a drug the insurer was asked about and has not approved, when no row speaks of it yet."""
    return [{"auth_id": r["request_id"], "patient_id": r["patient_id"], "for": label(r), "asked": words(r, today)} for r in standing(rows, today)
            if r["status"] in ("ready", "sending", "waiting", "denied", "asks", "refused") and ap.injected(r["drug"]) and not any(same(r, f) for f in found)]


def on_claim(conn, patient_id, given: dict, payer, dos: dt.date) -> tuple[set, list]:
    """For approvals.for_claim: of these parts of a claim ({part: {code, name, eye, drug}}), those the insurer wants no approval for, and [(part, why)] for those it was asked about and has not approved."""
    none, why, mine = set(), [], [r for r in requests(conn, [patient_id]) if r["payer_id"] == payer and r["status"] not in ("stopped", "failed", "approved") and abs((dos - r["made_on"]).days) <= 365]
    if not mine:
        return none, why
    rows, today = ap.load(conn, [patient_id])[patient_id], db.today(conn)
    for p, treatments in given.items():
        # one line may stand for two drugs: each has an answer of its own
        found = [next((r for r in mine if ap.fits({"drug": r["drug"], "cpt_code": ap.procedure(r["drug"]), "eye": r["eye"]}, g) == "yes"), None) for g in treatments]
        if all(r and stopped(r, rows, g["eye"], today) for r, g in zip(found, treatments, strict=True)):
            none.add(p)
        why += [(p, f"no insurer approval for {label(r)}: {words(r, today)}. Wait for it, or approve this claim if it should go without one") for r in found if r and r["status"] != "not needed"]
    return none, why


# ---------- a request begins ----------

def by_itself(conn) -> bool:
    """The clinic's word that what is complete may leave without a person (the same as for its claims). Off after a restore from a backup, which may not know what was asked since (backup.py)."""
    return conn.execute("SELECT auto_submit_clean_claims AS yes FROM clinics WHERE clinic_id = current_clinic()").fetchone()["yes"]


def start(conn, paper_id) -> str | None:
    """Send this sheet to the insurer. Returns why not, or None when the worker has it now. The sheet's own task stays open until it has really gone."""
    p = conn.execute("SELECT p.*, t.status AS task_status, t.title, t.urgent FROM papers p JOIN tasks t USING (task_id) WHERE p.paper_id = %s AND p.kind = 'insurer' FOR UPDATE OF p", (paper_id,)).fetchone()
    if not p:
        return "This is no sheet for an insurer."
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('ask insurer ' || %s))", (str(p["patient_id"]),))      # two presses, or the worker and a person, at one moment
    if p["given_at"] or p["task_status"] != "open":
        return "This paper has already gone or was closed."
    if p["title"].startswith(papers.ASK) or p["eye"] not in ("OD", "OS", "OU"):
        return "Ask the physician first, and write down what they said."
    plans = insured.plans(insured.chart(conn, p["patient_id"]))
    if not possible(plans, p["drug"], p["eye"]):
        return "No insurer is on this chart." if not plans else "This cannot be asked for electronically. Print it, and fill in the insurer's own form from it."
    if join_charts.mixed_up(conn, p["patient_id"], "frontdesk"):
        return papers.BLOCKED
    if any(r["status"] in LIVE and same(r, p) and (_covers(r["eye"], p["eye"]) or _covers(p["eye"], r["eye"])) for r in requests(conn, [p["patient_id"]])):
        return f"The insurer has been asked for {papers.label(p).removeprefix('Facts for the insurer: ')} already, and the answer is awaited."
    # the approval that runs out, so that the insurer can find it: the newest from this insurer
    old = next((a for a in conn.execute(f"{ap._APPROVED} AND a.patient_id = %s ORDER BY a.valid_until DESC, a.created_at DESC", (p["patient_id"],)).fetchall()
                if ap._same(a, {"drug": p["drug"], "cpt_code": ap.procedure(p["drug"])}) and _covers(a["eye"], p["eye"]) and insured.key(a["payer_id"]) == plans[0]["payer"]), None)
    conn.execute("INSERT INTO approval_requests (clinic_id, patient_id, encounter_id, paper_id, renews, drug, eye, codes, urgent, payer_id, member_id) VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                 (p["patient_id"], p["encounter_id"], paper_id, old and old["auth_id"], p["drug"], p["eye"], [c for c, _ in codes(p["drug"])], p["urgent"], plans[0]["payer"], plans[0]["member"]))
    return None


def at_signing(conn, encounter_id) -> None:
    """The visit is signed: its complete sheets go by themselves. Whatever goes wrong here costs the electronic way, never the signature: the front desk then prints the sheet."""
    for p in conn.execute("SELECT p.paper_id FROM papers p JOIN tasks t USING (task_id) WHERE p.encounter_id = %s AND p.kind = 'insurer' AND p.corrects IS NULL AND t.status = 'open' ORDER BY p.created_at", (encounter_id,)).fetchall() if by_itself(conn) else []:
        try:
            with conn.transaction():
                start(conn, p["paper_id"])
        except Exception as exc:
            log.error("approval not asked for at signing: %s", logsafe.error(exc))


# An order that is nothing but "this drug, this eye, some time from now". One other word, and the physician has to ask for the approval in words. Never "today": then it was given.
_ORDERED = re.compile(r"\b(?:start|begin|plan(?:ned)?|schedule(?:d)?|give|inject|switch to|change to|intravitreal|injections?|inj|of|for|with|the|an?|her|his|in|at|next|visit|appointment|then|monthly|loading|doses?|series|"
                      r"(?:once|when|after|pending) (?:insurance |insurer )?(?:approv(?:ed|al)|auth(?:orization)?|authorized)|(?:right|left) eye|od|os|(?:one|two|three|four|five|six|eight|\d{1,2}) (?:days?|weeks?|months?))\b|[.,;:+x-]", re.I)


def ordered(title: str) -> str | None:
    """"Start Eylea left eye next visit" -> "Eylea"."""
    left = " ".join(_ORDERED.sub(" ", title or "").split())
    p = charges.product(left) if left else None
    return p and p[0]


def first_time(conn, patient_id, orders, today: dt.date, encounter_id=None) -> list[dict]:
    """For the signing window: ordered here, no approval that holds, and the insurer was not asked lately."""
    wanted = {(d, o.eye): o.title for o in orders if o.eye in ("OD", "OS") and (d := ordered(o.title)) and not re.search(r"\btoday\b", o.title, re.I) and not sr.sides(o.title) - {o.eye}}
    plans = insured.plans(insured.chart(conn, patient_id)) if wanted else []
    wanted = {k: v for k, v in wanted.items() if possible(plans, *k)}
    if not wanted or join_charts.mixed_up(conn, patient_id, "provider"):
        return []
    rows = ap.load(conn, [patient_id])[patient_id]
    # the window does not know yet what is written down with the signature: today's injection counts at neither place, or the two would never agree and the visit could not be signed
    rows["treatments"] = [g for g in rows["treatments"] if g["encounter_id"] != encounter_id]
    payer, out = rows["plans"][0]["payer"], []
    for (drug, eye), title in wanted.items():
        x = {"drug": drug, "cpt_code": None}
        have = [a for a in rows["approvals"] if (ap._same(a, x) or ap._instead(a, x)) and _covers(a["eye"], eye) and ap._of_payer(a, payer, rows["plans"]) and a["valid_until"] >= today]
        known = [r for r in rows["requests"] if same(r, x) and _covers(r["eye"], eye) and r["payer_id"] == payer and (stopped(r, rows, eye, today) if r["status"] == "not needed" else r["status"] not in ("stopped", "failed") and (today - r["made_on"]).days <= ONCE_IN)]
        if not known and not any((s := ap._state(a, rows, today, today)) is None or s[0] != "used up" for a in have):
            out.append({"drug": drug, "eye": eye, "said": title})
    return out


# ---------- the worker ----------

def text(c: dict) -> str:
    """The sheet of facts as plain text, in the order of the printed page. What is NOT on the chart is for the staff and is not in it."""
    short = papers._short
    out = [c["clinic"], c["clinic_address"], f"Facts from the record about {c['drug']}" + (f", {c['eye']}" if c["eye"] else ""),
           f"Patient: {c['patient']}, born {c['dob']}. Insurer: {c['insurer']}, member number {c['member']}. Physician: {c['physician']}, NPI {c['npi']}.",
           f"Visit of {short(c['visit'])}. As the record stood on {short(c['as_of'])}."]
    for e in c["eyes"]:
        out += ["", e["eye"].upper()]
        for title, rows in (("Diagnoses in signed notes", [f"{d['code']} {d['name']}, {short(d['first'])} to {short(d['last'])}" for d in e["diagnoses"]]),
                            ("Vision and pressure", [f"{short(m['day'])}{'*' if m['corrected'] else ''}: " + ", ".join(x for x in (m["cc"] and f"{m['cc']} with correction", m["sc"] and f"{m['sc']} without", m["iop"] and f"pressure {m['iop']}") if x) for m in e["measured"]]),
                            ("Treatments given", [f"{short(t['day'])}: {t['text']}" for t in e["treatments"]]),
                            (f"Other {c['purpose']}, and those of the same kind on the medication list" if c["purpose"] else f"{c['drug']} on the medication list",
                             [f"{'' if t['first_known'] else 'before '}{short(t['first'])} to {short(t['last']) if t['last'] else 'still listed'}: {t['text']}" + (f" (reason written: {t['why']})" if t["why"] else "") for t in e["tried"]]),
                            ("What the signed notes say about how it went", [f"{short(s['day'])}: “{s['text']}”" + (" (names no eye)" if s.get("no_eye") else "") for s in e["said"]]),
                            ("Reads of scans", [f"{short(r['day'])}, {r['what']}: “{r['text']}”" for r in e["reads"]])):
            out += [f"{title}:", *(f"- {x}" for x in rows)] if rows else []
    if c["corrections"]:
        out += ["", "Corrections written to signed notes:", *(f"- visit of {short(x['day'])}, written {short(x['written'])}: {x['text']}" for x in c["corrections"])]
    if any(m["corrected"] for e in c["eyes"] for m in e["measured"]):
        out.append("* the note of that day was corrected later: see the corrections.")
    return "\n".join([*out, "", "Taken from the clinic's own record. It states what is on file and draws no conclusion."])


def _put(conn, r, status, detail=None, wait=0, **more):
    sets = {"status": status, "status_detail": (detail or None) and detail[:1000], "lease_until": None, **more}
    conn.execute(f"UPDATE approval_requests SET {', '.join(f'{k} = %({k})s' for k in sets)}, next_at = now() + make_interval(secs => %(wait)s) WHERE request_id = %(id)s", {**sets, "wait": wait, "id": r["request_id"]})
    return status


def _by_hand(conn, r, why: str) -> str:
    """It did not go: the front desk has the sheet to print, with the reason."""
    conn.execute("UPDATE tasks SET detail = concat_ws(E'\n', detail, %s::text) WHERE task_id = (SELECT task_id FROM papers WHERE paper_id = %s) AND status = 'open'", (f"Not sent electronically: {why}", r["paper_id"]))
    return _put(conn, r, "failed", why)


def _lacks(r, c: dict, plans, clinic_npi) -> str | None:
    """What an insurer needs in any case and the chart does not have."""
    if not plans or plans[0]["payer"] != r["payer_id"] or insured.key(plans[0]["member"]) != insured.key(r["member_id"]):
        return "the insurance on the chart was changed after this was written"
    none = [e["eye"] for e in c["eyes"] if not e["diagnoses"]]
    return ("no member number is on file" if not insured.key(r["member_id"]) else f"no NPI is on file for {c['physician']}" if not c["npi"] else "no NPI is on file for the clinic" if not clinic_npi else
            f"no signed diagnosis names the {' and the '.join(none)}" if none else None)


def process(clinic_id, request_id, house=None) -> str | None:
    """One step of one request. Three short parts, as worker.process: lease, talk to the insurer with nothing locked, record. Returns the new status, or None if there was nothing to do.
    'ready' is sent. 'sending' whose lease is over may have arrived (a worker died, no answer came): the insurer is asked for its number first. 'waiting' is looked at again."""
    with db.scoped(clinic_id, "") as conn:
        hold(conn, request_id=request_id)
        r = _lock(conn, request_id)
        if not r or not (r["over"] if r["status"] == "sending" else r["status"] in ("ready", "waiting") and r["due"]):
            return None
        before, edi, facts = r["status"], None, None
        if before == "waiting" and r["task_status"] != "open":                         # the front desk closed it with an answer they heard by phone
            _put(conn, r, "stopped", "The front desk closed it.")
            ap._follow(conn, r["patient_id"])
            return "stopped"
        if before == "ready":
            made = _make(conn, r)
            if isinstance(made, str):
                ap._follow(conn, r["patient_id"])                                      # a claim may have waited with "is being sent"
                return made
            c, edi = made
            facts = text(c)
            conn.execute("UPDATE approval_requests SET sheet = %s WHERE request_id = %s", (Jsonb(c), request_id))
        attempt = r["attempts"] + (before != "waiting")
        if before != "waiting":
            conn.execute("UPDATE approval_requests SET status = 'sending', attempts = %s, lease_until = now() + make_interval(secs => %s) WHERE request_id = %s", (attempt, worker.LEASE_SECONDS, request_id))

    got = retry = unsure = None
    try:
        h = house or clearinghouse.get()
        got = h.ask(r["request_id"].hex, edi, facts) if before == "ready" else h.answer(r["request_id"].hex)
    except clearinghouse.NotSent as exc:
        retry = str(exc)[:300] or "not sent"
    except Exception as exc:
        unsure = logsafe.error(exc)[:300]

    with db.scoped(clinic_id, "") as conn:
        hold(conn, request_id=request_id)
        r = _lock(conn, request_id)
        if not r or r["status"] != ("waiting" if before == "waiting" else "sending") or r["attempts"] != attempt:
            return None                                                                # somebody was quicker
        if not got:
            return _not_heard(conn, r, before, attempt, retry, unsure)
        status = _recorded(conn, r, got)
    if r["sent_at"] is None:                                                           # a birthday or name corrected while it was on its way: what has gone is compared with the chart (papers.py)
        papers.look(clinic_id, "", r["patient_id"], name_only=r["title"].startswith(papers.ASK))      # what the correction of the note may change, the front desk is asking already
    return status


def hold(conn, patient_id=None, request_id=None, auth_id=None) -> None:
    """The patient's visits are locked before the papers and the requests, as a correction of the note does: what is approved changes claims, and a person may type it in at this very moment."""
    conn.execute("SELECT 1 FROM encounters WHERE patient_id = COALESCE(%s::uuid, (SELECT patient_id FROM approval_requests WHERE request_id = %s::uuid), (SELECT patient_id FROM prior_auths WHERE auth_id = %s::uuid)) "
                 "ORDER BY encounter_id FOR NO KEY UPDATE", (patient_id, request_id, auth_id))


def _recorded(conn, r, edi: str) -> str:
    """Write the answer down. Should that fail, a person hears that there is one: else the request would stand still for ever, and its sheet could neither be sent nor printed."""
    for text in (edi, ""):
        try:
            with conn.transaction():
                return record(conn, dict(r), text)
        except Exception as exc:
            log.error("answer about an approval not recorded: %s", logsafe.error(exc))
    return _by_hand(conn, r, f"the insurer has answered, and it could not be written down. Ask the insurer about request number {r['request_id'].hex} before the paper goes")


def _not_heard(conn, r, before, attempt, retry, unsure) -> str:
    """No answer this time."""
    if before == "waiting":                                                        # not reached, or not found: looked at again, and the front desk's task comes up on its day
        return _put(conn, r, "waiting", r["status_detail"], _wait(r))
    wait = worker.BACKOFF_SECONDS * 2 ** (min(attempt, 8) - 1)
    arrived_perhaps = unsure or before == "sending" and retry
    if attempt >= worker.MAX_ATTEMPTS:
        return _by_hand(conn, r, f"it may have arrived all the same ({retry or unsure}). Ask the insurer for request number {r['request_id'].hex} before the paper goes" if arrived_perhaps else
                        f"the insurer was not reached after {attempt} attempts ({retry or 'it has no such request'})")
    if arrived_perhaps:
        conn.execute("UPDATE approval_requests SET lease_until = now() + make_interval(secs => %s), status_detail = %s WHERE request_id = %s", (wait, retry or unsure, r["request_id"]))
        return "sending"
    return _put(conn, r, "ready", retry, wait if retry else 0)                     # surely not there


def _make(conn, r):
    """(the facts, the 278), or the status it ended with because it cannot or must not go."""
    if r["given_at"] or r["paper_task"] != "open" or r["title"].startswith(papers.ASK):
        return _put(conn, r, "stopped", "The sheet was closed, went out by hand or waits for the physician.")
    if r["renews"] and r["said"] is None and unwanted(conn, None, [r["renews"]], "The approval it was about was closed or taken off.", only=r):
        return "stopped"
    old = r["renews"] and conn.execute("SELECT auth_number, closed_at, removed_at FROM prior_auths WHERE auth_id = %s", (r["renews"],)).fetchone()
    c = papers.compose(conn, {**r, "kind": "insurer"})
    if not c:
        return _by_hand(conn, r, "this chart may hold two people")
    clinic = conn.execute("SELECT npi FROM clinics WHERE clinic_id = current_clinic()").fetchone()["npi"]
    chart = conn.execute("SELECT first_name, last_name, dob, sex FROM patients WHERE patient_id = %s", (r["patient_id"],)).fetchone()
    plans = insured.plans(insured.chart(conn, r["patient_id"]))
    if why := _lacks(r, c, plans, clinic):
        return _by_hand(conn, r, why)
    return c, x12.build_278({"trace": r["request_id"].hex, "payer": r["payer_id"], "member": r["member_id"], "holder": plans[0]["holder"], "patient": chart, "clinic": {"name": c["clinic"], "npi": clinic},
                             "physician": {"name": c["physician"], "npi": c["npi"]}, "diagnoses": list(dict.fromkeys(d["code"] for e in c["eyes"] for d in e["diagnoses"])), "codes": codes(r["drug"], r["eye"]),
                             "eye": r["eye"], "urgent": r["urgent"], "renews": old and not old["removed_at"] and old["auth_number"], "day": db.today(conn)},
                            conn.execute("SELECT nextval('x12_control_seq') AS n").fetchone()["n"])


def _wait(r) -> float:
    """Seconds until a request without an answer is looked at again."""
    return min(max((dt.datetime.now(dt.timezone.utc) - r["sent_at"]).total_seconds(), LOOK_SECONDS[0]), LOOK_SECONDS[1]) if r["sent_at"] else LOOK_SECONDS[0]


def _lock(conn, request_id):
    """The request with its paper locked (the paper first, as everywhere)."""
    conn.execute("SELECT 1 FROM papers WHERE paper_id = (SELECT paper_id FROM approval_requests WHERE request_id = %s) FOR UPDATE", (request_id,))
    r = conn.execute("SELECT r.*, r.next_at <= now() AS due, r.lease_until < now() AS over FROM approval_requests r WHERE request_id = %s FOR UPDATE", (request_id,)).fetchone()
    return r and {**conn.execute("SELECT p.given_at, p.said, x.status AS paper_task, x.title, t.status AS task_status FROM papers p JOIN tasks x ON x.task_id = p.task_id LEFT JOIN tasks t ON t.task_id = %s WHERE p.paper_id = %s",
                                 (r["task_id"], r["paper_id"])).fetchone(), **r}


def _whose(conn, r, a: dict) -> str | None:
    """Why an answer, whatever it says, may not be about this patient and this request, or None."""
    return ("it is for another member number" if insured.key(a["member"]) != insured.key(r["member_id"]) else
            "it does not name exactly what was asked for" if sorted(a["codes"]) != sorted(r["codes"]) or a["eyes"] != {r["eye"]} else
            "the insurance on the chart was changed meanwhile" if not any(p["payer"] == r["payer_id"] and insured.key(p["member"]) == insured.key(r["member_id"]) for p in insured.plans(insured.chart(conn, r["patient_id"]))[:1]) else
            "this chart may hold two people" if join_charts.mixed_up(conn, r["patient_id"], "frontdesk") else None)


def _unlike(a: dict, today: dt.date) -> str | None:
    """Why this approval is not taken over by itself, or None."""
    return ("parts of it were changed or left out" if set(a["actions"]) != {"A1"} or a["reasons"] else
            "it names no approval number, or more than one" if len(a["numbers"]) != 1 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .\-]{0,49}", a["numbers"][0]) else
            "it does not say from when until when" if not a["starts"] or not a["ends"] else
            "its days cannot be right" if not a["starts"] <= a["ends"] or a["ends"] < today or (a["ends"] - a["starts"]).days > 3 * 366 or abs((a["starts"] - today).days) > 366 else
            "its number of treatments cannot be right" if a["count"] is not None and not 1 <= a["count"] <= 99 else None)


# What an insurer may write beside its answer without a person having to read it: whole sentences. Anything else may be a condition ("only from our pharmacy") or a question, so somebody reads it. Add sentences.
_PENDING = re.compile(r"(?:(?:(?:the|your|this) )?(?:request|case|it) (?:is|has been) (?:being looked at|being reviewed|in review|under review|pended|pending|received)(?: (?:for|and is under) (?:medical |clinical )?review)?|pended|pending|in review|under review)\.?", re.I)
_FINE = re.compile(r"(?:(?:approved|certified)(?: in total| as requested)?|(?:this )?(?:approval|authorization|certification) (?:is not|does not) (?:a )?guarantee(?: of)? payment|"
                   r"no (?:prior )?(?:approval|authorization|certification)(?: is)? (?:required|needed)(?: for this (?:service|drug|request|treatment))?)\.?", re.I)


def _plain_words(said: list[str], known) -> bool:
    return all(known.fullmatch(s.strip()) for w in said for s in re.split(r"(?<=\.)\s+", w) if s.strip())


def record(conn, r, edi: str) -> str:
    """The insurer has the request, and this is what it says now."""
    try:
        a = x12.parse_278(edi)
        if a["trace"] != r["request_id"].hex:
            raise ValueError("it answers another request")
    except Exception as exc:
        a = {"unread": str(exc)[:200] if isinstance(exc, ValueError) else "it could not be read"}
    first, held, today = r["sent_at"] is None, None, db.today(conn)
    if first:
        # the sheet has gone: what it said stays on file, and the front desk waits for the answer, as after a printed one
        if not r["given_at"]:
            sheet = conn.execute("SELECT t.task_id, t.status, t.title, t.detail, t.resolution FROM papers p JOIN tasks t USING (task_id) WHERE p.paper_id = %s", (r["paper_id"],)).fetchone()
            if sheet["title"].startswith(papers.ASK):            # the note was corrected, or somebody closed the sheet, in the seconds it was on its way
                held = sheet["detail"] or "The note was corrected, and the physician has to say what the sheet should say."
            elif sheet["status"] != "open":
                held = f"The sheet was closed: “{sheet['resolution'] or 'no reason was given'}”."
            conn.execute("UPDATE papers SET given_at = now(), how = 'sent electronically', content = %s WHERE paper_id = %s", (Jsonb(r["sheet"]), r["paper_id"]))
            conn.execute("UPDATE tasks SET status = 'done', done_at = now(), resolution = 'Sent electronically.' WHERE task_id = %s AND status = 'open'", (sheet["task_id"],))
        r["task_id"] = _task(conn, r["patient_id"], r["encounter_id"], "clinical", papers.ANSWER + label(r), r["eye"], "frontdesk", due=today + dt.timedelta(days=LATE_URGENT if r["urgent"] else LATE),
                             urgent=r["urgent"], detail=f"Sent electronically on {ap.day(today)}, request number {r['request_id'].hex}.\nThe insurer's answer comes by itself. None by this day: call them. An approval they tell you is entered on the patient's page "
                                                        "under Insurer approvals: that closes this. Any other answer: close this with it.")
    now = {"task_id": r["task_id"], **({"sent_at": dt.datetime.now(dt.timezone.utc)} if first else {})}
    done = {**now, "answered_at": dt.datetime.now(dt.timezone.utc)}
    said = " ".join(a.get("words") or [])[:600]
    acts = set(a.get("actions") or [])
    quoted = f" “{said}”" if said else ""

    def close(how):
        conn.execute("UPDATE tasks SET status = 'done', done_at = now(), resolution = %s, detail = split_part(detail, E'\n', 1) WHERE task_id = %s AND status = 'open'", (how[:1000], r["task_id"]))   # what was to be done is over

    def today_for_the_desk(why):
        conn.execute("UPDATE tasks SET due_on = current_date, detail = concat_ws(E'\n', split_part(detail, E'\n', 1), %s::text) WHERE task_id = %s", (why.replace(".”.", ".”"), r["task_id"]))

    def ended(status, detail, **more):
        status = _put(conn, r, status, detail, **done, **more)
        ap._follow(conn, r["patient_id"])                      # a claim that waits says where it stands now
        return status

    def person(status, why):
        """The front desk reads it today."""
        today_for_the_desk(why)
        return ended(status, said or why)
    lacking = [m for m in r["sheet"]["missing"]][:6]
    also = f" What the record did not hold when it was sent: {' '.join(lacking)}" if lacking else ""
    if "unread" in a:
        return person("asks", f"{LOOK}{a['unread']}. Call the insurer and ask about request number {r['request_id'].hex}." + (f" {held} Ask the physician whether the request should stand." if held else ""))
    if any(k == "AAA" for k, _ in a["reasons"]):
        return person("refused", f"The insurer did not take the request{f': “{said}”' if said else ''}. Check the insurance on the patient's chart, then press Ask again under Insurer approvals there." + (f" But first: {held}" if held else ""))
    if held:
        answer = f"it approved it, number {', '.join(a['numbers']) or 'not given'}" if acts == {"A1"} else "it refused it" if acts == {"A3"} else "no approval is needed" if acts == {"NA"} else "it has not decided"
        return person("asks", f"This had already gone when the sheet was changed here. {held} The insurer says: {answer}.{quoted} Ask the physician whether the request should stand, and tell the insurer.")
    if acts == {"A4"}:
        if a["wants"]:
            return person("asks", f"The insurer wants more{f': “{said}”' if said else ''}.{also} When it stands on the chart, press Ask again on the patient's page, under Insurer approvals.")
        if said and not _plain_words(a["words"], _PENDING) and said != r["status_detail"]:                                   # it says something: somebody reads it, and the answer is still awaited
            today_for_the_desk(f"The insurer has not decided yet, and says:{quoted} Do what it asks for. Its answer still comes by itself.")
        return _put(conn, r, "waiting", said or (None if first else r["status_detail"]), _wait(r), **now)
    why = _whose(conn, r, a)
    if acts == {"NA"} and not why:
        why = None if _plain_words(a["words"], _FINE) else "it says that no approval is needed, and something else beside it"
        if not why:
            close(f"The insurer says that no approval is needed.{quoted}")
            return ended("not needed", said)
    if acts == {"A3"} and not why:
        close(f"Refused: {said or 'no reason was given'}")
        r["task_id"] = done["task_id"] = _task(conn, r["patient_id"], r["encounter_id"], "clinical", f"The insurer refused {label(r)}", r["eye"], "provider", urgent=r["urgent"],
                                               detail=f"The insurer's words: “{said or 'no reason was given'}”{also} Another treatment, something to add to the record (then press Ask again on the patient's page, under Insurer approvals), or a call with the insurer's physician? "
                                                      "Close this with what you decided.")
        return ended("denied", said)
    why = why or _unlike(a, today) or (None if _plain_words(a["words"], _FINE) else "it is approved, and something is written beside it that may be a condition")
    if why:
        return person("asks", f"{LOOK}{why}.{quoted} " + (f"Number {', '.join(a['numbers'])}. " if a["numbers"] else "") + "Ask the insurer, and enter the approval on the patient's page under Insurer approvals.")
    row = conn.execute("INSERT INTO prior_auths (clinic_id, patient_id, cpt_code, drug, eye, status, auth_number, valid_from, valid_until, treatments_allowed, payer_id, member_id) "
                       "VALUES (current_clinic(), %s, %s, %s, %s, 'approved', %s, %s, %s, %s, %s, %s) RETURNING *, created_at::date AS entered",
                       (r["patient_id"], None if charges.product(r["drug"]) else r["codes"][0], r["drug"], r["eye"], a["numbers"][0], a["starts"], a["ends"], a["count"], r["payer_id"], r["member_id"])).fetchone()
    status = _put(conn, r, "approved", said, **{**done, "auth_id": row["auth_id"]})
    ap.arrived(conn, None, r["patient_id"], row)
    return status


def _resolved(a) -> str:
    return f"Approved, number {a['auth_number']}, until {ap.day(a['valid_until'])}"


def arrived(conn, who, patient_id, row) -> None:
    """An approval is on file, typed in or from the insurer: what was under way for the same is over, and nobody has to read a refusal of it any more. Not for an old letter, another insurer's, or one eye of two."""
    rows, today = ap.load(conn, [patient_id])[patient_id], db.today(conn)
    for r in rows["requests"]:
        if r["created_at"] > row["created_at"] or not same(r, row) or not _answered(r, rows, today):
            continue
        if r["status"] in LIVE:
            _put(conn, r, "stopped", "An approval was entered.")
        conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s, detail = CASE WHEN starts_with(detail, 'Sent electronically on ') THEN split_part(detail, E'\n', 1) ELSE detail END WHERE status = 'open' AND (task_id = %s OR %s AND task_id = (SELECT task_id FROM papers WHERE paper_id = %s AND given_at IS NULL))",
                     (who, _resolved(row), r["task_id"], r["status"] in LIVE, r["paper_id"]))


def open_again(conn, a) -> None:
    """This approval was entered by mistake: what it closed is open again, or nobody would hear of the insurer's answer."""
    conn.execute("UPDATE tasks SET status = 'open', done_at = NULL, done_by = NULL, resolution = NULL, due_on = current_date, detail = concat_ws(E'\n', detail, %s::text) WHERE patient_id = %s AND status = 'done' AND resolution = %s",
                 (f"It was closed by approval {a['auth_number']}, which was entered by mistake. Ask the insurer where it stands.", a["patient_id"], _resolved(a)))


def unwanted(conn, who, auths: list, why: str, only=None) -> bool:
    """These approvals were closed as not needed any more, or taken off: what was to be asked because they run out is not asked. What the physician asked for in the note is, and so is what a person pressed after
    taking a wrong one off. only: this one request (the worker, right before it sends)."""
    found = conn.execute("SELECT r.request_id, p.task_id FROM approval_requests r JOIN papers p USING (paper_id) JOIN prior_auths a ON a.auth_id = r.renews WHERE r.status = 'ready' AND r.renews = ANY(%s) AND p.said IS NULL "
                         "AND (a.closed_at IS NOT NULL OR a.removed_at IS NOT NULL AND r.created_by IS NULL) AND (%s::uuid IS NULL OR r.request_id = %s) ORDER BY r.request_id FOR UPDATE OF p, r",
                         (auths, only and only["request_id"], only and only["request_id"])).fetchall()
    for r in found:
        _put(conn, r, "stopped", why)
        conn.execute("UPDATE tasks SET status = 'cancelled', done_at = now(), done_by = %s, resolution = %s WHERE task_id = %s AND status = 'open'", (who, why, r["task_id"]))
    return bool(found)


def renew(clinic_id) -> int:
    """Approvals of this clinic that run out, for a drug that was given at the last visit: the insurer is asked for the next one before anybody has to think of it. Strict, because nobody presses anything: everything else
    stays on the front desk's list with a button."""
    n = 0
    with db.scoped(clinic_id, "") as conn:
        today = db.today(conn)
        due = [(pid, f) for pid, rows in ap.load(conn).items() for f in ap.watch(rows, today) if _plain(conn, rows, f, today)] if by_itself(conn) else []
    for pid, f in due:                                                                 # each in a transaction of its own: a fault costs one, and the front desk has its row
        try:
            with db.scoped(clinic_id, "") as conn:
                n += ask(conn, pid, f["drug"], f["eye"], db.today(conn) - dt.timedelta(days=FRESH)) is None
        except _Not:                                                                   # nothing was written; the front desk has its row
            pass
        except Exception as exc:
            log.error("approval not renewed: %s", logsafe.error(exc))
    return n


# Nobody presses anything for a renewal, so the last visit must say in every word that this very drug goes on: an unknown word, and the front desk has its row with the button. Add words that say nothing about ending,
# changing or doubting a treatment; never "no", "not", "last", "other", "consider", "if" or another drug.
_SOON = r"(?:\d{1,2}(?: ?(?:-|to) ?\d{1,2})?|one|two|three|four|five|six|eight|ten|twelve) (?:days?|weeks?|months?)"
_GOES_ON = re.compile(rf"\b(?:{_SOON}|continue|cont|repeat|intravitreal|injections?|anti-vegf|treatment|(?:given|done) today|tolerated well|without complications?|return|rtc|follow[ -]?up|f/?u|come back|"
                      r"see (?:her|him|them)(?: back| again)?|visit|monthly|every|at|in|for|with|and|of|the|her|his|oct|macula|photos?|dilat(?:ed?|ion)|exam|as (?:planned|before)|next|again|plan|(?:right|left|both) eyes?|od|os|ou)\b|[.,;:()+/-]", re.I)
_QUIET_NOW = re.compile(r"\b(?:inactive|scar\w*|resol\w+|regress\w*|atroph\w*|end[ -]?stage|burn\w*|old|history)\b", re.I)      # names of diseases that may mean: nothing to treat any more


def _goes_on(conn, rows, drug: str, eyes: tuple) -> bool:
    """Does the last signed visit, in every word, go on with this drug in this eye, with a date to come back?"""
    v = rows["last_visit"] and rows["last_visit"]["encounter_id"]
    notes = conn.execute("SELECT kind, content FROM notes WHERE encounter_id = %s AND kind IN ('signed', 'amendment')", (v,)).fetchall() if v else []
    if [n["kind"] for n in notes] != ["signed"]:               # corrected later: a person reads it
        return False
    c, name = notes[0]["content"], charges.product(drug)[0]
    f, orders = c.get("findings") or {}, c.get("orders") or []
    plan, back = f.get("plan_text") or "", c.get("follow_up") or ""

    def calm(text):
        return not _GOES_ON.sub(" ", re.sub(rf"\b{re.escape(name)}\b", " ", text, flags=re.I)).strip() and not sr.sides(text) - set(eyes)
    days = returns.return_days(back, plan)
    return bool(days) and min(days) <= ONGOING and calm(plan) and calm(back) and not c.get("papers_off") and \
        all(drop_plan.names_diseases(s) and not _QUIET_NOW.search(s) for s in re.split(r"(?<=[.;])\s+|\n+", f.get("assessment_text") or "") if s.strip()) and \
        all(o.get("kind") != "referral" and (calm(o.get("title") or "") or ordered(o.get("title")) == name) for o in orders) and not any(ap.injected(m.get("name") or "") for m in c.get("medications") or [])


def _plain(conn, rows, f, today: dt.date) -> bool:
    """May the next approval be asked for without a person?"""
    a = next(x for x in rows["approvals"] if x["auth_id"] == f["auth_id"])
    drug, eyes = ap._drug(a), ("OD", "OS") if f["eye"] == "OU" else (f["eye"],)
    if not drug or f["eye"] is None or f["kind"] in ("begins", "insurer") or f["second"] or not ap.injected(drug) or ap.once(drug) or not charges.product(drug) or a["asked_on"] and (today - a["asked_on"]).days < ONCE_IN:
        return False
    touches = lambda x: any(_covers(x["eye"], e) for e in eyes)                        # noqa: E731
    if any(same(r, {"drug": drug}) and touches(r) and (today - r["made_on"]).days < ONCE_IN for r in rows["requests"]):
        return False
    # another drug for this eye is approved, or was asked for since this one was: which of them goes on, a person says
    if any(ap._drug(b) and ap.injected(ap._drug(b)) and not ap._same(a, b) and touches(b) and not b["closed_at"] and b["valid_until"] >= today for b in rows["approvals"]) or \
            any(ap.injected(r["drug"]) and not same(r, {"drug": drug}) and touches(r) and r["status"] not in ("stopped", "failed") and r["created_at"] > a["created_at"] for r in rows["requests"]):
        return False
    for eye in eyes:                                                                   # the last injection of this eye was this very drug, at the last visit, and not long ago
        mine = [g for g in rows["treatments"] if g["eye"] in (eye, "NA") and g["code"] in ap.tr.NEEDS_DRUG]
        last = max((g["done_on"] for g in mine), default=None)
        if not last or not rows["last_visit"] or last < rows["last_visit"]["day"] or (today - last).days > ONGOING or any(ap.fits({**a, "eye": eye}, g) != "yes" for g in mine if g["done_on"] == last):
            return False
    # a visit that is open now may decide otherwise, and so may what a booking was made for
    if conn.execute("SELECT 1 FROM encounters WHERE patient_id = %s AND status IN ('queued', 'in-progress') LIMIT 1", (a["patient_id"],)).fetchone():
        return False
    own = cds.read(drug).ingredients
    if any(cds.read(b["reason"] or "").ingredients - own for b in conn.execute("SELECT reason FROM appointments WHERE patient_id = %s AND status = 'scheduled' AND starts_at >= current_date", (a["patient_id"],)).fetchall()):
        return False
    return _goes_on(conn, rows, drug, eyes)


def ask(conn, patient_id, drug: str, eye: str, since: dt.date | None = None) -> str | None:
    """Ask the insurer about this drug and eye with the facts of the last signed visit: its open sheet if there is one, else a new one. Returns why not."""
    e = conn.execute("SELECT encounter_id, date_of_service FROM encounters WHERE patient_id = %s AND status IN ('signed', 'billed') ORDER BY date_of_service DESC, signed_at DESC LIMIT 1", (patient_id,)).fetchone()
    if not e or since and e["date_of_service"] < since:
        return "There is no signed visit whose facts could go along."
    if not possible(insured.plans(insured.chart(conn, patient_id)), drug, eye):
        return "This cannot be asked for electronically."
    mine = [p for p in conn.execute("SELECT p.paper_id, p.encounter_id, p.drug, p.eye, starts_with(t.title, %s) AS held, t.detail FROM papers p JOIN tasks t USING (task_id) WHERE p.patient_id = %s AND p.kind = 'insurer' AND t.status = 'open' AND p.given_at IS NULL ORDER BY p.created_at DESC",
                                    (papers.ASK, patient_id)).fetchall() if same(p, {"drug": drug})]
    if held := next((p for p in mine if p["held"]), None):     # the note was corrected, or named no eye: a second sheet would go out past that question
        return f"The physician has to be asked first. {held['detail'] or ''}".strip()
    paper = next((p["paper_id"] for p in mine if p["encounter_id"] == e["encounter_id"] and p["eye"] == eye), None)
    with conn.transaction():
        if not paper:
            task = papers.write(conn, patient_id, e["encounter_id"], {"kind": "insurer", "whom": None, "days": None, "starts": None, "ends": None, "limits": [], "drug": drug, "eye": eye, "asked": "To ask the insurer for a new approval."})
            paper = conn.execute("SELECT paper_id FROM papers WHERE task_id = %s", (task,)).fetchone()["paper_id"]
        if why := start(conn, paper):
            raise _Not(why) from None
    return None


class _Not(Exception):
    """Nothing was asked, and the sheet written for it is taken back."""


# ---------- the pages ----------

class AskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    drug: required_text(2, 80)
    eye: Literal["OD", "OS", "OU"]


@app.post("/patients/{patient_id}/approvals/ask")
def ask_insurer(patient_id: UUID, body: AskIn, user=Depends(auth.require_role(*ap.DESK, "provider")), conn=conn_for):
    """"Ask the insurer", "Ask again": with the facts of the last signed visit as the chart holds them now."""
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s", (patient_id,)).fetchone():
        raise HTTPException(404, "patient not found")
    try:
        why = ask(conn, patient_id, body.drug, body.eye)
    except _Not as exc:
        why = str(exc)
    if why:
        raise HTTPException(409, why)
    old = [r for r in requests(conn, [patient_id]) if r["status"] not in LIVE and r["task_status"] == "open" and same(r, body.model_dump()) and _covers(body.eye, r["eye"])]
    conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = 'The insurer was asked again.' WHERE task_id = ANY(%s) AND status = 'open'", (user["sub"], [r["task_id"] for r in old]))
    return {"status": "ready"}


@app.post("/papers/{paper_id}/send")
def send_paper(paper_id: UUID, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """The sheet on the screen goes to the insurer instead of the printer."""
    if why := start(conn, paper_id):
        raise HTTPException(409, why)
    return {"status": "ready"}


def of_paper(conn, p) -> dict:
    """For the page of one sheet: can it be sent, and where does its request stand."""
    r = conn.execute("SELECT status, status_detail FROM approval_requests WHERE paper_id = %s ORDER BY created_at DESC LIMIT 1", (p["paper_id"],)).fetchone()
    if p["kind"] != "insurer" or p["given_at"]:
        return {"request": r, "can_send": False}
    live = any(x["status"] in LIVE and same(x, p) and _covers(x["eye"], p["eye"]) for x in requests(conn, [p["patient_id"]]))
    return {"request": r, "can_send": not live and possible(insured.plans(insured.chart(conn, p["patient_id"])), p["drug"], p["eye"])}


def by_hand(conn, paper_id) -> None:
    """The printed sheet went out: nothing is sent a second time."""
    r = conn.execute("SELECT request_id, status, created_at < now() - interval '15 minutes' AS stuck FROM approval_requests WHERE paper_id = %s AND status IN ('ready', 'sending') FOR UPDATE", (paper_id,)).fetchone()
    if r and r["status"] == "sending" and not r["stuck"]:      # as long as the task is hidden (QUIET); later the insurer does not answer, and the paper is the way
        raise HTTPException(409, "this sheet is on its way to the insurer electronically at this moment: look again in a minute")
    if r:
        _put(conn, r, "stopped", "The sheet went out by hand.")


def shown(conn, rows, today: dt.date) -> list[dict]:
    """For the patient's page."""
    return [{"request_id": r["request_id"], "drug": r["drug"], "eye": r["eye"], "for": label(r), "status": r["status"], "text": words(r, today), "paper_id": r["paper_id"], "sent": r["sent_at"] is not None,
             "late": r["status"] == "waiting" and r["due_on"] is not None and r["due_on"] <= today, "can_ask": r["status"] not in (*LIVE, "not needed") and can_ask(rows, r["drug"], r["eye"])}
            for r in audit.read(conn, "approval_requests", standing(rows, today), "request_id")]
