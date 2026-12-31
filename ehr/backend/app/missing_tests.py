"""Before the doctor comes in: which tests this patient has had none of for a long time, so that the technician can ask and the test can still be done today.
GET /encounters/{id}/missing-tests (the intake page) and GET /missing-tests (the technician's rows of the patient list)

The rule is watching.py, the same as in the doctor's own box and in "Get me ready for today": hydroxychloroquine, chloroquine, pentosan or vigabatrin on the medication list, glaucoma or diabetes on the
problem list, and no test of its kind for a year and a half. Only its words are shorter here. A line says what is on file, never that a test is due: whether it is done today is the doctor's decision.
It reads only and orders nothing. A test that is ordered already brings no line: the open order stands on the same page (a referral that is under way, or a visit booked for the test, brings none either).
Nothing is said where two people may share a chart, or where a second chart of the patient may hold the test: the page says that itself (components/JoinCharts.tsx).
BEFORE REAL USE an eye doctor must confirm the limits (LATE, FIRST, FIVE in watching.py).
"""
import datetime as dt
import logging
from uuid import UUID

from fastapi import Depends, HTTPException

from . import audit, auth, db, join_charts, logsafe, main, watching
from .main import CLINICAL, app, conn_for

log = logging.getLogger(__name__)
_OPEN = ("queued", "in-progress")
VISIT = "SELECT e.encounter_id, e.patient_id, e.status, e.date_of_service, p.first_name, p.last_name, p.dob FROM encounters e JOIN patients p USING (patient_id, clinic_id)"


def _short(what: str, test: str, last: dict | None, said: dt.date | None) -> dict:
    """text: the test and the newest one that can be counted; why: what brings the line."""
    on = watching._on
    held = "none stored or billed here" if not last else f"the last one here is of {on(last['on'])}" if last["dated"] else f"the last one here has no date, filed {on(last['on'])}"
    return {"text": f"{test[0].upper()}{test[1:]}: {held}" + (f" (an entry of {on(said)} may speak of one)" if said and (not last or said > last["on"]) else ""), "why": what}


def of(conn, e, role: str, today: dt.date) -> list[dict]:
    # the lines first: whether a second chart exists takes longer to find out than all the rest, and most patients have no line
    found = watching.of(conn, e, today, _short) if e["status"] in _OPEN else []
    return [] if not found or join_charts.mixed_up(conn, e["patient_id"], role) or join_charts.others(conn, e, role) else found


@app.get("/encounters/{encounter_id}/missing-tests")
def missing_tests(encounter_id: UUID, user=Depends(auth.require_role(*CLINICAL)), conn=conn_for):
    e = conn.execute(VISIT + " WHERE e.encounter_id = %s", (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "encounter not found")
    return {"tests": of(conn, e, user["role"], db.today(conn))}


@app.get("/missing-tests")
def missing_tests_today(user=Depends(auth.require_role("technician")), conn=conn_for):
    """Those of today's patients who still wait for the technician and have such a line. `failed`: this chart could not be read; the others are answered all the same."""
    conn.execute("SET LOCAL jit = off")
    today, out = db.today(conn), []
    for e in conn.execute(f"{VISIT} WHERE e.date_of_service = current_date AND e.status IN ('queued', 'in-progress') AND e.intake_done_at IS NULL AND NOT {main.LEFT_UNSEEN} ORDER BY e.created_at, e.encounter_id").fetchall():
        tests, failed = [], False
        try:
            with audit.apart(conn):
                tests = of(conn, e, user["role"], today)
        except Exception as exc:
            log.error("missing tests: %s", logsafe.error(exc))
            failed = True
        if tests or failed:
            out.append({"encounter_id": str(e["encounter_id"]), "patient_id": str(e["patient_id"]), "tests": tests, "failed": failed})
    return out
