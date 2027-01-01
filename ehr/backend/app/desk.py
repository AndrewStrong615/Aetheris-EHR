"""The front desk agent (migration 067): fixed rules, no AI. The worker runs it every ten minutes for every clinic that has it switched on. It does two things the staff did by hand:
 - it asks the insurer about everybody booked in the next days, so that a plan that is not active is known while there is time to call;
 - after a clinic day it marks who never came as missed, so that they stand on the follow-up list again.
It never books, cancels, calls, writes to a patient or moves money. Each thing it did is a row of `desk_actions`, shown under the patient list, and a missed visit can be taken back.
WHEN UNSURE IT LEAVES IT TO A PERSON: a booking it does not touch stands where it always stood ("Never checked in"). When things look wrong as a whole (the insurer does not answer, most
plans come back as not active, half a day without a check-in) it stops and says so."""
import datetime as dt
from uuid import UUID

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from . import audit, auth, config, db, hours, logsafe
from .main import COPAY_DUE, SEEN_WITHOUT_DESK, AppointmentStatus, app, appointment_status, check_eligibility, conn_for, list_recalls

DESK = ("frontdesk", "admin")
EVERY = "10 minutes"
AHEAD = 3            # days: insurance is asked this long before the visit; the check-in asks once more on the day itself
AT_ONCE = 50         # insurance checks in one pass
ODD = 5              # from so many checks a day on: more than half "not active" is no news about the patients but about the connection
LOOK_BACK = 7        # days: older bookings without an outcome were there before the agent, a person decides about them
MISSED = {"sub": None, "role": "frontdesk"}      # nobody's name stands on it: who did it is said by desk_actions

# The newest insurance check of patient p that asked about the plan on the chart now.
PLAN = ("LATERAL (SELECT x.active, x.checked_at FROM eligibility_checks x WHERE x.patient_id = p.patient_id AND x.payer_id IS NOT DISTINCT FROM p.insurance_payer_id "
        "AND x.member_id IS NOT DISTINCT FROM p.insurance_member_id ORDER BY x.checked_at DESC LIMIT 1) k")


# ---------- the work

def run(clinic_id, url=None) -> dict:
    """One pass for one clinic. Each step is a transaction of its own: what is done stays done when the next one fails."""
    missed = one = checked = 0
    with db.scoped(clinic_id, "", url) as conn:      # switched off a moment ago: nothing more
        if not conn.execute("UPDATE clinics SET desk_agent_ran = now() WHERE clinic_id = current_clinic() AND desk_agent RETURNING 1").fetchone():
            return {"missed": 0, "checked": 0}
    trouble = None
    with db.scoped(clinic_id, "", url) as conn:
        never = _never_came(conn)
    for a in never:
        with db.scoped(clinic_id, "", url) as conn:
            missed += _mark(conn, a)
    try:
        while checked < AT_ONCE:
            with db.scoped(clinic_id, "", url) as conn:
                if trouble := _odd(conn):
                    break
                one = _check_next(conn)
            if not one:
                break
            checked += 1
    except Exception as exc:      # the insurer's line is down: everything not asked yet stays as it was, the check-in asks as always
        trouble = "The insurers could not be reached, so nobody's insurance was checked ahead since then. It is checked at check-in as always."
        print("desk agent:", logsafe.error(exc))
    with db.scoped(clinic_id, "", url) as conn:
        conn.execute("UPDATE clinics SET desk_agent_trouble = %s WHERE clinic_id = current_clinic()", (trouble,))
    return {"missed": missed, "checked": checked}


def run_due() -> int:
    """Called by the worker: as ehr_worker it learns which clinics are due, the work itself runs inside each clinic with the rights of the API."""
    with db.connect(config.WORKER_DATABASE_URL) as conn, conn.transaction():
        due = [r["clinic_id"] for r in conn.execute("SELECT clinic_id FROM desk_agent_due(%s::interval)", (EVERY,)).fetchall()]
    n = 0
    for clinic in due:
        try:
            n += sum(run(clinic).values())
        except Exception as exc:      # one clinic's trouble does not stop the others
            print("desk agent failed for one clinic, will retry:", logsafe.error(exc))
    return n


def _never_came(conn) -> list[dict]:
    """Bookings of the last days that surely were missed. Left to a person: a day on which nobody was checked in, or on which more than half have no outcome (a holiday, a day on paper,
    the computers were down); a time at which the doctor was not there; a patient who was here that day all the same, or whose phone call rests on this booking."""
    rows = conn.execute(
        "WITH days AS (SELECT starts_at::date AS day, count(*) FILTER (WHERE status = 'scheduled') AS open, count(*) FILTER (WHERE status IN ('scheduled', 'checked-in', 'left')) AS booked, "
        "  bool_or(status = 'checked-in') AS worked FROM appointments WHERE starts_at::date BETWEEN current_date - %(back)s AND current_date - 1 GROUP BY 1) "
        "SELECT a.appointment_id, a.patient_id, a.provider_id, a.starts_at, a.starts_at::timestamp AS at FROM appointments a JOIN days d ON d.day = a.starts_at::date "
        "WHERE a.status = 'scheduled' AND d.worked AND 2 * d.open <= d.booked "
        f"AND NOT EXISTS (SELECT 1 FROM desk_actions x WHERE x.appointment_id = a.appointment_id AND x.kind = 'missed') AND NOT EXISTS (SELECT 1 FROM encounters e WHERE {SEEN_WITHOUT_DESK}) "
        "AND NOT EXISTS (SELECT 1 FROM encounters e WHERE e.patient_id = a.patient_id AND e.date_of_service >= a.starts_at::date AND e.status <> 'cancelled') "
        "AND NOT EXISTS (SELECT 1 FROM appointments o WHERE o.patient_id = a.patient_id AND o.starts_at::date = a.starts_at::date AND o.status IN ('checked-in', 'left')) "
        "AND NOT EXISTS (SELECT 1 FROM patient_calls c WHERE c.patient_id = a.patient_id AND c.taken_at > a.starts_at - interval '30 days') "
        # nobody was there to see them (asked here: hours.load knows only closures that are not over)
        "AND NOT EXISTS (SELECT 1 FROM closures k WHERE k.removed_at IS NULL AND a.starts_at::date BETWEEN k.from_day AND k.to_day AND (k.provider_id IS NULL OR k.provider_id = a.provider_id)) "
        "ORDER BY a.starts_at", {"back": LOOK_BACK}).fetchall()
    known = hours.load(conn)
    return [a for a in rows if not hours.odd(known, a["at"], a["provider_id"])[0]]


def _mark(conn, a: dict) -> int:
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (a["patient_id"],))      # as every change of a booking
    was = conn.execute("SELECT a.recall_id, r.status FROM appointments a LEFT JOIN recalls r USING (recall_id, clinic_id) WHERE appointment_id = %s AND a.status = 'scheduled' "
                       "AND a.starts_at = %s FOR UPDATE OF a", (a["appointment_id"], a["starts_at"])).fetchone()
    if not was:      # somebody was faster, or moved it
        return 0
    appointment_status(a["appointment_id"], AppointmentStatus(status="no-show"), MISSED, conn)
    made = was["status"] not in ("due", "scheduled")
    conn.execute("INSERT INTO desk_actions (patient_id, appointment_id, kind, result, made_recall, was_recall) VALUES (%s, %s, 'missed', 'no-show', %s, %s)",
                 (a["patient_id"], a["appointment_id"], made, was["recall_id"] if made else None))
    return 1


def _check_next(conn) -> bool:
    """Ask about one booking; False: there is none left. Nothing on file to ask about = nothing asked."""
    a = conn.execute(f"SELECT a.appointment_id, p.patient_id FROM appointments a JOIN patients p USING (patient_id, clinic_id) LEFT JOIN {PLAN} ON true "
                     "WHERE a.status = 'scheduled' AND a.starts_at::date BETWEEN current_date + 1 AND current_date + %(n)s AND btrim(coalesce(p.insurance_payer_id, '')) <> '' "
                     "AND (k.checked_at IS NULL OR k.checked_at::date < a.starts_at::date - %(n)s) ORDER BY a.starts_at, a.appointment_id LIMIT 1 FOR UPDATE OF a SKIP LOCKED", {"n": AHEAD}).fetchone()
    if not a:
        return False
    r = check_eligibility(conn, a["patient_id"])
    conn.execute("INSERT INTO desk_actions (patient_id, appointment_id, kind, result) VALUES (%s, %s, 'insurance', %s)", (a["patient_id"], a["appointment_id"], "active" if r["active"] else "inactive"))
    return True


def _odd(conn) -> str | None:
    n = conn.execute("SELECT count(*) AS n, count(*) FILTER (WHERE result = 'inactive') AS bad FROM desk_actions WHERE kind = 'insurance' AND done_at::date = current_date").fetchone()
    return (f"{n['bad']} of {n['n']} insurance checks today came back as not active. That is unusual, so no more were made: check one patient's insurance yourself before you call anybody."
            if n["n"] >= ODD and 2 * n["bad"] > n["n"] else None)


# ---------- what the front desk sees

def _agent(conn) -> dict:
    return conn.execute("SELECT desk_agent AS on, desk_agent_ran AS ran, desk_agent_trouble AS trouble FROM clinics WHERE clinic_id = current_clinic()").fetchone()


@app.get("/desk/done", dependencies=[Depends(auth.require_role(*DESK))])
def done_today(conn=conn_for):
    """The record of today, newest first. can_undo: still as the agent left it."""
    rows = conn.execute("SELECT d.action_id, d.patient_id, d.kind, d.result, d.done_at, d.over_at, u.full_name AS over_by, a.starts_at, p.first_name, p.last_name, "
                        "d.kind = 'missed' AND d.over_at IS NULL AND a.status = 'no-show' AND r.status = 'due' AS can_undo "
                        "FROM desk_actions d JOIN patients p USING (patient_id, clinic_id) JOIN appointments a USING (appointment_id, clinic_id) LEFT JOIN recalls r ON r.recall_id = a.recall_id "
                        "LEFT JOIN users u ON u.user_id = d.over_by WHERE d.done_at::date = current_date ORDER BY d.kind DESC, d.result DESC, a.starts_at, p.last_name, d.action_id").fetchall()
    return {**_agent(conn), "rows": audit.read(conn, "patients", rows, "patient_id")}


@app.get("/desk/insurance", dependencies=[Depends(auth.require_role(*DESK))])
def not_active(conn=conn_for):
    """Who comes in the next days with a plan that is not active: one row per patient, the earliest visit. Worked out from the newest check of the plan that is on the chart now: a new card takes
    the row away at once. "The patient knows" ends it for this booking."""
    rows = conn.execute("SELECT DISTINCT ON (p.patient_id) a.appointment_id, a.starts_at, p.patient_id, p.first_name, p.last_name, p.dob, p.phone, p.language, p.needs_interpreter, p.insurance_payer_id AS payer "
                        f"FROM appointments a JOIN patients p USING (patient_id, clinic_id) JOIN {PLAN} ON true "
                        "WHERE a.status = 'scheduled' AND a.starts_at::date BETWEEN current_date + 1 AND current_date + %s AND NOT k.active AND btrim(coalesce(p.insurance_payer_id, '')) <> '' "
                        "AND EXISTS (SELECT 1 FROM desk_actions d WHERE d.appointment_id = a.appointment_id AND d.kind = 'insurance') "
                        "AND NOT EXISTS (SELECT 1 FROM desk_actions d WHERE d.appointment_id = a.appointment_id AND d.kind = 'insurance' AND d.over_at > k.checked_at) "
                        "ORDER BY p.patient_id, a.starts_at", (AHEAD,)).fetchall()
    return audit.read(conn, "patients", sorted(rows, key=lambda r: r["starts_at"]), "patient_id")


@app.post("/desk/insurance/{appointment_id}/known", dependencies=[Depends(auth.require_role(*DESK))])
def patient_knows(appointment_id: UUID, user=Depends(auth.current_user), conn=conn_for):
    if not conn.execute("UPDATE desk_actions SET over_at = now(), over_by = %s WHERE appointment_id = %s AND kind = 'insurance' RETURNING 1", (user["sub"], appointment_id)).fetchone():
        raise HTTPException(404, "no insurance check of this booking")
    return {"ok": True}


@app.post("/desk/actions/{action_id}/undo", dependencies=[Depends(auth.require_role(*DESK))])
def undo(action_id: UUID, user=Depends(auth.current_user), conn=conn_for):
    """The patient was here after all, or it was settled otherwise: the booking is as it was, without an outcome, and a person says what became of it. Too late once the follow-up is booked or closed."""
    a = conn.execute("SELECT d.*, a.recall_id FROM desk_actions d JOIN appointments a USING (appointment_id, clinic_id) WHERE action_id = %s AND kind = 'missed'", (action_id,)).fetchone()
    if not a:
        raise HTTPException(404, "nothing to take back")
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (a["patient_id"],))
    back = conn.execute("UPDATE appointments a SET status = 'scheduled', recall_id = CASE WHEN %(made)s THEN %(was)s ELSE recall_id END WHERE appointment_id = %(a)s AND status = 'no-show' "
                        "AND EXISTS (SELECT 1 FROM desk_actions d WHERE d.action_id = %(d)s AND d.over_at IS NULL) AND EXISTS (SELECT 1 FROM recalls r WHERE r.recall_id = a.recall_id AND r.status = 'due') RETURNING 1",
                        {"made": a["made_recall"], "was": a["was_recall"], "a": a["appointment_id"], "d": action_id}).fetchone()
    if not back:
        raise HTTPException(409, "this cannot be taken back any more: the follow-up was booked or closed meanwhile")
    if a["made_recall"]:
        conn.execute("UPDATE recalls SET status = 'closed', closed_reason = 'the missed visit was taken back', done_at = now(), done_by = %s WHERE recall_id = %s", (user["sub"], a["recall_id"]))
    else:
        conn.execute("UPDATE recalls SET status = 'scheduled' WHERE recall_id = %s", (a["recall_id"],))
    conn.execute("UPDATE desk_actions SET over_at = now(), over_by = %s WHERE action_id = %s", (user["sub"], action_id))
    return {"ok": True}


class Switch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool


@app.put("/desk/agent", dependencies=[Depends(auth.require_role("admin"))])
def switch(body: Switch, conn=conn_for):
    """Off: nothing is done by itself any more, and everything stands where the staff did it before. What was done stays."""
    r = conn.execute("UPDATE clinics SET desk_agent = %s, desk_agent_trouble = NULL WHERE clinic_id = current_clinic() RETURNING clinic_id", (body.on,)).fetchone()
    audit.event(conn, "ADMIN", "clinics", r["clinic_id"], {"desk_agent": body.on})
    return _agent(conn)


# ---------- check out: one card with everything that is left to do

@app.get("/encounters/{encounter_id}/checkout", dependencies=[Depends(auth.require_role(*DESK))])
def checkout(encounter_id: UUID, user=Depends(auth.current_user), conn=conn_for):
    """Beside the take-home page (summary.py): the return visits to book, and the copay if it is still to be taken."""
    e = conn.execute("SELECT e.encounter_id, e.patient_id, e.provider_id, e.status, "
                     f"(SELECT {COPAY_DUE} FROM patients p WHERE p.patient_id = e.patient_id) AS copay_due FROM encounters e WHERE encounter_id = %s", (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "encounter not found")
    audit.read(conn, "encounters", [e], "encounter_id")
    return {**e, "returns": [r for r in list_recalls("due", e["patient_id"], user, conn) if r["due_on"] <= db.today(conn) + dt.timedelta(days=800)]}
