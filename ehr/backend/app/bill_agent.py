"""The billing agent (migration 069): fixed rules, no AI. The worker runs it every ten minutes for every clinic that has it switched on. It does three things the biller did by hand, claim by claim:
 - it reads the insurers' answers and records them (the same work as the button "Read the insurer's answer": main.post_answer, second_claims.post_answer);
 - it asks about a claim that got no answer for 30 days, and looks again in two weeks when the insurer is still working on it;
 - it sends a refused claim again, ONCE, when it was refused for the patient's member number and the chart has another one since, which the insurer calls active. Not in a clinic that looks at every claim,
   not for a visit of another year (that year's card may have had another number), and not while somebody has another question about the claim.
It never changes a code, an amount or a claim, writes nothing off, bills no patient and takes nothing back. Each thing it did is a row of `bill_actions`, shown under the claims.
WHEN UNSURE IT LEAVES IT TO A PERSON: an answer whose sums are wrong is not recorded but shown; a denial is never answered by the agent. When one reason refuses most of a day's claims it
sends nothing again and says so."""
import datetime as dt

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from . import audit, auth, clearinghouse, config, db, logsafe, second_claims
from .claims import SECOND_TASKS
from .main import _task, app, check_eligibility, conn_for, post_answer, send_again

BILLING = ("biller", "admin")
EVERY = "10 minutes"
AT_ONCE = 300        # claims looked at in one pass
WAIT = 14            # days until a claim that is still being worked on is asked about again
LATEST = 90          # days after the VISIT: insurers' deadlines are often this long and count from there, so from here on a person decides
ODD = 5              # from so many refusals for one reason in a day on: no news about the patients but about the clinic's claims
GIVE_UP = 5          # so many questions in a row without an answer: the line to the insurers is down
MEMBER = "(^|:)164\\M"       # refused for the member number: the CODE of the 277CA alone (A7:164). Its words also name the member when the visit was billed twice or the day was wrong
REFUSED = "Claim rejected by clearinghouse"      # the task of an ordinary refusal (worker.py); any other open one is a question about this claim


class Odd(Exception):
    """An answer a person should see before it is recorded."""


def sums(claim, r) -> None:
    """What the insurer paid, left to the patient and took off must be what was charged. A second insurer is asked for what the first one left."""
    if r.status != "paid":
        if float(r.paid_amount or 0):
            raise Odd(f"it says denied, and paid ${float(r.paid_amount):.2f}")
        return
    if claim.get("frequency_code") == "8":      # taken back: there is nothing to pay or to owe any more
        if any(float(x or 0) for x in (r.paid_amount, r.patient_responsibility)):
            raise Odd(f"it should take the payment back, and says: paid ${float(r.paid_amount or 0):.2f}, left ${float(r.patient_responsibility or 0):.2f} to the patient")
        return
    asked, paid, left, off = (round(float(x or 0), 2) for x in (claim["first_left"] if "first_left" in claim else claim["total_charges"], r.paid_amount, r.patient_responsibility, r.adjustment))
    parts = f"paid ${paid:.2f}, left ${left:.2f} to the patient and took ${off:.2f} off"
    if min(paid, left) < 0 or paid > asked or left > asked:
        raise Odd(f"it {parts}, for a claim of ${asked:.2f}")
    if abs(paid + left + off - asked) > 0.01:
        raise Odd(f"it {parts}. Together that is ${paid + left + off:.2f}, and the claim was ${asked:.2f}")
    if asked and not paid and not left:
        raise Odd("it says paid, and paid nothing")


# ---------- the work

def run(clinic_id, url=None, every="0") -> dict:
    """One pass for one clinic. Each claim is a transaction of its own: what is done stays done when the next one fails."""
    did = {"answers": 0, "asked": 0, "resent": 0}
    with db.scoped(clinic_id, "", url) as conn:      # switched off a moment ago: nothing more
        if not conn.execute("UPDATE clinics SET bill_agent_ran = now() WHERE clinic_id = current_clinic() AND bill_agent AND (bill_agent_ran IS NULL OR bill_agent_ran <= now() - %s::interval) RETURNING 1", (every,)).fetchone():      # two workers: only one of them
            return did
        out = conn.execute("SELECT * FROM (SELECT claim_id, NULL::uuid AS second_id, patient_id FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) WHERE clearinghouse_status IN ('submitted', 'accepted') "
                           "AND NOT EXISTS (SELECT 1 FROM bill_actions a WHERE a.claim_id = b.claim_id AND a.second_id IS NULL AND a.kind = 'odd' AND a.done_at > coalesce(b.last_attempt_at, b.created_at)) UNION ALL SELECT s.claim_id, s.second_id, e.patient_id FROM second_claims s JOIN encounters e USING (encounter_id) "
                           "WHERE s.status IN ('submitted', 'accepted', 'forwarded', 'closed') AND s.sent_at IS NOT NULL AND s.posted_at IS NULL "
                           "AND NOT EXISTS (SELECT 1 FROM bill_actions a WHERE a.second_id = s.second_id AND a.kind = 'odd' AND a.done_at > s.sent_at)) x ORDER BY random() LIMIT %s", (AT_ONCE,)).fetchall()
    down, heard, failed = 0, 0, []
    for c in out:
        n = _step(clinic_id, url, _answer, c)
        down = down + 1 if n is None else 0
        failed, heard = (failed + [c["claim_id"]], heard) if n is None else (failed, heard + 1)
        did["answers"] += n or 0
        if down >= GIVE_UP:
            break
    dead = lambda: down >= GIVE_UP or bool(failed) and not heard      # noqa: E731   # a small clinic has fewer claims out than GIVE_UP
    if not dead():
        with db.scoped(clinic_id, "", url) as conn:
            late = conn.execute("SELECT claim_id, patient_id FROM billing_claims b JOIN encounters USING (encounter_id, clinic_id) WHERE claim_overdue(b) AND closed_at IS NULL AND claim_found(b) IS NULL "
                                "AND date_of_service > current_date - %s AND NOT b.claim_id = ANY(%s) ORDER BY submitted_at LIMIT %s", (LATEST, failed, AT_ONCE)).fetchall()      # failed: there may be an answer that could not be stored, so it is not put off
        for c in late:
            n = _step(clinic_id, url, _ask, c)
            down = down + 1 if n is None else 0
            heard += n is not None
            did["asked"] += n or 0
            if down >= GIVE_UP:
                break
    with db.scoped(clinic_id, "", url) as conn:
        trouble = _odd(conn)
        again = [] if trouble or dead() else _fixed(conn)
    for c in again:
        did["resent"] += _step(clinic_id, url, _again, c) or 0
    if dead():
        trouble = "The insurers could not be reached, so no answers were read since then. It is tried again every ten minutes."
    with db.scoped(clinic_id, "", url) as conn:
        conn.execute("UPDATE clinics SET bill_agent_trouble = %s WHERE clinic_id = current_clinic()", (trouble,))
    return did


def _step(clinic_id, url, what, c) -> int | None:
    """None: it failed. The claim stays where it is, and a person still has every button."""
    try:
        with db.scoped(clinic_id, "", url) as conn:
            if not conn.execute("SELECT 1 FROM clinics WHERE clinic_id = current_clinic() AND bill_agent").fetchone():      # switched off in the middle of a pass
                return 0
            return what(conn, c)
    except HTTPException as exc:      # somebody was faster, no answer yet, or a check of the same work by hand says no. 501: there is no line to the insurer
        return 0 if exc.status_code != 501 else None
    except Odd as odd:
        with db.scoped(clinic_id, "", url) as conn:
            _did(conn, c, "odd", "sum", detail=str(odd))
            old = conn.execute("SELECT b.encounter_id, CASE WHEN s.second_id IS NULL THEN b.superseded_at IS NOT NULL OR b.closed_at IS NOT NULL ELSE s.status = 'closed' OR NOT " + second_claims.STANDS + " END AS old "
                               "FROM billing_claims b LEFT JOIN second_claims s ON s.second_id = %s WHERE b.claim_id = %s", (c["second_id"], c["claim_id"])).fetchone()
            if old["old"]:      # it stands on no list of claims any more
                _task(conn, c["patient_id"], old["encounter_id"], "claim-rejected", SECOND_TASKS[-1], "NA", "biller", detail=f"The insurer's answer was not recorded: {odd}. Open the claim and read the answer there, or call the insurer.")
        return 0
    except Exception as exc:
        print("billing agent:", what.__name__, logsafe.error(exc))
        return None


def _did(conn, c, kind, result, amount=None, detail=None) -> None:
    conn.execute("INSERT INTO bill_actions (patient_id, claim_id, second_id, kind, result, amount, detail) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                 (c["patient_id"], c["claim_id"], c.get("second_id"), kind, result, amount, detail))


def _answer(conn, c) -> int:
    if c["second_id"]:
        r = second_claims.post_answer(conn, c["second_id"], sums)
        result = "denied" if r["denial_code"] else "paid"
    else:
        r = post_answer(conn, c["claim_id"], None, sums)
        result = "taken back" if r["frequency_code"] == "8" and r["clearinghouse_status"] == "paid" else r["clearinghouse_status"]
    _did(conn, c, "answer", result, r["paid_amount"], r["denial_code"])
    return 1


def _ask(conn, c) -> int:
    b = conn.execute("SELECT b.*, (SELECT date_of_service FROM encounters e WHERE e.encounter_id = b.encounter_id) AS visit FROM billing_claims b WHERE claim_id = %s AND claim_overdue(b) AND closed_at IS NULL AND claim_found(b) IS NULL FOR UPDATE", (c["claim_id"],)).fetchone()
    if not b:      # answered or replaced meanwhile
        return 0
    try:
        r = clearinghouse.get().claim_status(b)
    except NotImplementedError as exc:
        raise HTTPException(501, str(exc))
    if r is None:
        return 0
    if r.known:
        on = min(db.today(conn) + dt.timedelta(days=WAIT), max(b["visit"] + dt.timedelta(days=LATEST), db.today(conn) + dt.timedelta(days=1)))
        conn.execute("UPDATE billing_claims SET check_on = %s, status_detail = concat_ws(E'\n', status_detail, concat(current_date, ' asked by itself: ', %s::text)) WHERE claim_id = %s", (on, r.detail[:300], c["claim_id"]))
    _did(conn, c, "asked", "open" if r.known else "unknown", detail=r.detail[:300])
    return 1


def _fixed(conn) -> list[dict]:
    """Claims the clearinghouse refused for the member number, never tried again by itself, whose patient has another number at the SAME insurer now. Whether that one is right is asked first."""
    return conn.execute("SELECT b.claim_id, e.patient_id, b.last_attempt_at FROM billing_claims b JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p USING (patient_id, clinic_id) "
                        "WHERE clearinghouse_status = 'rejected' AND superseded_at IS NULL AND closed_at IS NULL AND paid_amount IS NULL AND frequency_code <> '8' AND last_attempt_at IS NOT NULL "
                        "AND payer_key(p.insurance_payer_id) = payer_key(b.payer_id) AND btrim(coalesce(p.insurance_member_id, '')) <> '' "
                        "AND upper(btrim(p.insurance_member_id)) IS DISTINCT FROM upper(btrim(coalesce(b.member_id, ''))) "
                        "AND NOT EXISTS (SELECT 1 FROM bill_actions a WHERE a.claim_id = b.claim_id AND a.kind = 'resent') AND b.ack_277ca ~ %s AND date_trunc('year', e.date_of_service) = date_trunc('year', current_date) "
                        "AND (SELECT auto_submit_clean_claims FROM clinics WHERE clinic_id = current_clinic()) "
                        "AND NOT EXISTS (SELECT 1 FROM tasks t WHERE t.encounter_id = b.encounter_id AND t.status = 'open' AND t.kind = 'claim-rejected' AND t.title <> %s) "
                        "ORDER BY b.last_attempt_at LIMIT 50", (MEMBER, REFUSED)).fetchall()


def _again(conn, c) -> int:
    sure = "SELECT x.active FROM eligibility_checks x JOIN patients p USING (patient_id, clinic_id) WHERE x.patient_id = %s AND x.payer_id IS NOT DISTINCT FROM p.insurance_payer_id " \
           "AND x.member_id IS NOT DISTINCT FROM p.insurance_member_id AND x.checked_at > %s ORDER BY x.checked_at DESC LIMIT 1"
    k = conn.execute(sure, (c["patient_id"], c["last_attempt_at"])).fetchone() or check_eligibility(conn, c["patient_id"])
    if not k["active"]:      # the new number is wrong too: the claim stays with a person, and the front desk sees the insurance as it is
        return 0
    send_again(conn, c["claim_id"], None)
    _did(conn, c, "resent", "sent", detail="it had been refused for the member number, and the chart has another one since")
    return 1


def _odd(conn) -> str | None:
    """One reason behind most of a day's refusals: something is wrong with the clinic's claims as a whole (an expired registration, a code no insurer takes any more)."""
    r = conn.execute("WITH day AS (SELECT coalesce(denial_code, '') AS why FROM billing_claims WHERE posted_at::date = current_date UNION ALL "
                     "SELECT 'refused ' || coalesce(ack_277ca, '') FROM billing_claims WHERE clearinghouse_status = 'rejected' AND submitted_at::date = current_date) "
                     "SELECT why, count(*) AS n, (SELECT count(*) FROM day) AS of FROM day WHERE why <> '' GROUP BY why ORDER BY n DESC, why LIMIT 1").fetchone()
    return f"{r['n']} of today's {r['of']} answers say no for the same reason ({r['why']}). Look at one of these claims first: the same may be wrong with all of them. Nothing is sent again by itself today." \
        if r and r["n"] >= ODD and 2 * r["n"] > r["of"] else None


def run_due() -> int:
    """Called by the worker, as desk.run_due."""
    with db.connect(config.WORKER_DATABASE_URL) as conn, conn.transaction():
        due = [r["clinic_id"] for r in conn.execute("SELECT clinic_id FROM bill_agent_due(%s::interval)", (EVERY,)).fetchall()]
    n = 0
    for clinic in due:
        try:
            n += sum(run(clinic, every=EVERY).values())
        except Exception as exc:      # one clinic's trouble does not stop the others
            print("billing agent failed for one clinic, will retry:", logsafe.error(exc))
    return n


# ---------- what the biller sees

def _agent(conn) -> dict:
    """ran NULL: it has never run here (no worker, or switched on a moment ago). Once it has run, standing still for an hour is trouble like any other."""
    a = conn.execute("SELECT bill_agent AS on, bill_agent_ran AS ran, bill_agent_trouble AS trouble, bill_agent AND bill_agent_ran < now() - interval '1 hour' AS still, to_char(bill_agent_ran, 'FMMonth FMDD, FMHH12:MI AM') AS at "
                     "FROM clinics WHERE clinic_id = current_clinic()").fetchone()
    still, at = a.pop("still"), a.pop("at")
    return {**a, "trouble": f"The agent has not run since {at}: no answers were read by itself since then. Tell whoever runs the server." if still else a["trouble"]}


@app.get("/billing/done", dependencies=[Depends(auth.require_role(*BILLING))])
def done(conn=conn_for):
    """The record of today and of the last working days (a week), newest day first."""
    rows = conn.execute("SELECT a.action_id, e.patient_id, a.claim_id, a.kind, a.result, a.amount, a.detail, a.done_at, a.done_at::date = current_date AS today, a.second_id IS NOT NULL AS second, e.date_of_service, p.first_name, p.last_name "
                        "FROM bill_actions a JOIN billing_claims b USING (claim_id) JOIN encounters e ON e.encounter_id = b.encounter_id JOIN patients p ON p.patient_id = e.patient_id "      # the visit's patient: two charts may have been separated since
                        "WHERE a.done_at > now() - interval '8 days' ORDER BY a.done_at DESC, a.action_id LIMIT 500").fetchall()
    return {**_agent(conn), "rows": audit.read(conn, "patients", rows, "patient_id")}


class Switch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool


@app.put("/billing/agent", dependencies=[Depends(auth.require_role("admin"))])
def switch(body: Switch, conn=conn_for):
    """Off: answers are read by hand again, claim by claim. What was done stays."""
    r = conn.execute("UPDATE clinics SET bill_agent = %s, bill_agent_trouble = NULL WHERE clinic_id = current_clinic() RETURNING clinic_id", (body.on,)).fetchone()
    audit.event(conn, "ADMIN", "clinics", r["clinic_id"], {"bill_agent": body.on})
    return _agent(conn)
