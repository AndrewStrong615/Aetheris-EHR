"""The clinic's numbers for whoever runs it (Reports page, administrators): what came in, what is still owed, what insurers refused, who came and who did not.

ONE SOURCE FOR A NUMBER AND FOR ITS ROWS: every number is a count or a sum over the rows of one query in FACTS, and the list that opens below it is the same query with the same conditions, so
the two cannot disagree. Nothing is stored, nothing is estimated: no forecast, no "should have been". Two kinds of numbers: what happened in a month (BY_MONTH), and how things stand right now.
Days are the clinic's (db.scoped sets the time zone)."""
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Query

from . import audit, auth
from .main import PATIENT_LEFT, app, conn_for

MONTHS = 13      # this month and the twelve before it
LIMIT = 200      # so many rows of one number are shown; the page says when there are more

# What insurers paid, as it came in. An original claim brings its whole amount, also when another insurer, or the same one, pays for that visit, too: both sent money. A claim that replaces another one (7) or
# takes it back (8) changes what its own family of claims has brought, and only by the difference: of each family the newest version counts, also when an older one is answered late. A family is found by the
# insurer's number the later claim names, else by the claim it replaced. What the patient owes follows other rules (view visit_shares): this is what arrived, not what counts for the visit.
def _paid(table, later, parent, is_paid, amount):
    return f"""SELECT x.posted_at, x.encounter_id, x.payer_id, x.claim, x.stood - coalesce(lag(x.stood) OVER (PARTITION BY x.root ORDER BY x.posted_at, x.created_at), 0) AS amount FROM (
      WITH RECURSIVE up AS (SELECT n.*, n.{parent[0]} AS claim, CASE WHEN {later} THEN (SELECT o.{parent[0]} FROM {table} o WHERE o.encounter_id = n.encounter_id AND o.created_at < n.created_at AND ({parent[1]})
                                 ORDER BY (o.payer_claim_number = n.original_ref) IS TRUE DESC, o.created_at DESC LIMIT 1) END AS before FROM {table} n),
        family (claim, root) AS (SELECT claim, claim FROM up WHERE before IS NULL UNION ALL SELECT up.claim, f.root FROM up JOIN family f ON up.before = f.claim)
      SELECT up.posted_at, up.encounter_id, up.payer_id, up.claim, up.created_at, family.root,
             (max(ARRAY[extract(epoch FROM up.created_at), {amount}]::numeric[]) OVER (PARTITION BY family.root ORDER BY up.posted_at, up.created_at))[2] AS stood      -- the newest version so far
        FROM up JOIN family USING (claim) WHERE {is_paid} AND up.posted_at IS NOT NULL) x"""


_FIRST = _paid("billing_claims", "n.frequency_code <> '1'", ("claim_id", "o.payer_claim_number = n.original_ref OR o.claim_id = n.replaces_claim_id"), "up.clearinghouse_status = 'paid'", "CASE WHEN up.frequency_code = '8' THEN 0 ELSE coalesce(up.paid_amount, 0) END")
_SECOND = _paid("second_claims", "n.original_ref IS NOT NULL", ("second_id", "o.payer_claim_number = n.original_ref"), "up.status = 'paid'", "coalesce(up.paid_amount, 0)")
# An insurer has decided this visit and its answer stands: a correction on its way is no new money to wait for.
_DECIDED = "EXISTS (SELECT 1 FROM visit_shares v WHERE v.encounter_id = b.encounter_id AND NOT v.self_pay)"
# The second insurer's claim that counts now (as second_claims.STANDS)
_STANDS = "s.superseded_at IS NULL AND EXISTS (SELECT 1 FROM visit_shares v WHERE v.encounter_id = s.encounter_id AND v.claim_id = s.claim_id AND NOT v.self_pay)"
_INSURER = "coalesce({0}.payer_id, p.insurance_payer_id, 'No insurer named')"
# What became of a refused claim since: a newer one was paid and counts, else how the newest one stands
_SINCE = """CASE WHEN EXISTS (SELECT 1 FROM visit_shares v JOIN billing_claims w USING (claim_id) WHERE v.encounter_id = b.encounter_id AND NOT v.self_pay AND w.created_at > b.created_at) THEN 'Paid since'
    ELSE (SELECT CASE WHEN l.closed_at IS NOT NULL THEN 'Given up' WHEN l.clearinghouse_status = 'paid' AND l.frequency_code = '8' THEN 'Taken back' WHEN l.clearinghouse_status = 'paid' THEN 'Paid since'
                      WHEN l.clearinghouse_status = 'denied' THEN 'Still refused' WHEN l.clearinghouse_status IN ('review', 'rejected', 'error') THEN 'Being corrected' ELSE 'Sent again' END
            FROM billing_claims l WHERE l.encounter_id = b.encounter_id AND l.superseded_at IS NULL) END"""
_SINCE_2 = f"""coalesce((SELECT CASE s.status WHEN 'paid' THEN 'Paid since' WHEN 'denied' THEN 'Still refused' WHEN 'closed' THEN 'Settled by hand' WHEN 'review' THEN 'Being corrected' WHEN 'rejected' THEN 'Being corrected' WHEN 'error' THEN 'Being corrected'
    ELSE 'Sent again' END FROM second_claims s WHERE s.encounter_id = r.encounter_id AND {_STANDS} ORDER BY s.created_at DESC LIMIT 1), 'Settled since')"""
_STUCK = "CASE {0} WHEN 'review' THEN 'Claim not sent' WHEN 'rejected' THEN 'Claim not accepted' WHEN 'denied' THEN 'Claim refused' ELSE 'Not sure the claim arrived' END"
_STOPPED = "b.superseded_at IS NULL AND b.closed_at IS NULL AND b.clearinghouse_status IN ('review', 'rejected', 'error', 'denied')"
_VISIT = "JOIN encounters e ON e.encounter_id = {0}.encounter_id JOIN patients p ON p.patient_id = e.patient_id"

# Every query: day, amount, doctor, payer, why (a word of this row), since (a second one), patient_id
FACTS = {
    "money": f"""SELECT m.posted_at::date AS day, m.amount, e.provider_id AS doctor, {_INSURER.format('m')} AS payer, NULL::text AS why, NULL::text AS since, e.patient_id FROM ({_FIRST}) m {_VISIT.format('m')} WHERE m.amount <> 0
        UNION ALL SELECT m.posted_at::date, m.amount, e.provider_id, m.payer_id, 'as the second insurer', CASE WHEN EXISTS (SELECT 1 FROM second_claims c JOIN second_claims p ON p.second_id = m.claim WHERE c.encounter_id = m.encounter_id AND c.payer_id = p.payer_id AND c.status = 'closed' AND c.created_at > p.created_at) THEN 'settled by hand since' END, e.patient_id FROM ({_SECOND}) m {_VISIT.format('m')} WHERE m.amount <> 0
        UNION ALL SELECT y.taken_at::date, y.amount, NULL, CASE WHEN y.for_order IS NULL THEN 'Patients' ELSE 'Glasses' END, y.method, CASE y.kind WHEN 'refund' THEN 'given back' WHEN 'void' THEN 'entered by mistake' END, y.patient_id FROM patient_payments y WHERE y.method <> 'writeoff'""",
    "refused": f"""SELECT b.posted_at::date AS day, b.total_charges AS amount, e.provider_id AS doctor, {_INSURER.format('b')} AS payer, coalesce(b.denial_code, '') AS why, {_SINCE} AS since, e.patient_id
        FROM billing_claims b {_VISIT.format('b')} WHERE b.clearinghouse_status = 'denied' AND b.frequency_code <> '8' AND b.posted_at IS NOT NULL
        UNION ALL SELECT r.posted_at::date, b.patient_responsibility, e.provider_id, r.payer_id, coalesce(r.denial_code, ''), {_SINCE_2}, e.patient_id
        FROM second_claims r JOIN billing_claims b USING (claim_id) {_VISIT.format('r')} WHERE r.posted_at IS NOT NULL AND (r.status = 'denied' OR r.status = 'closed' AND r.paid_amount IS NULL)""",
    "visits": f"""SELECT e.date_of_service AS day, NULL::numeric AS amount, e.provider_id AS doctor, NULL::text AS payer,
            CASE WHEN EXISTS (SELECT 1 FROM encounters o WHERE o.patient_id = e.patient_id AND o.status <> 'cancelled' AND NOT {PATIENT_LEFT.replace('e.encounter_id', 'o.encounter_id').replace('e.intake', 'o.intake')} AND (o.date_of_service, o.created_at, o.encounter_id) < (e.date_of_service, e.created_at, e.encounter_id)) THEN 'Seen here before' ELSE 'First visit here' END AS why,
            NULL::text AS since, e.patient_id FROM encounters e WHERE e.status <> 'cancelled' AND e.date_of_service <= current_date AND NOT {PATIENT_LEFT}""",
    "missed": """SELECT a.starts_at::date AS day, NULL::numeric AS amount, a.provider_id AS doctor, NULL::text AS payer,
            CASE WHEN EXISTS (SELECT 1 FROM appointments o WHERE o.patient_id = a.patient_id AND o.starts_at > a.starts_at AND (o.status = 'checked-in' OR o.status = 'scheduled' AND o.starts_at::date >= current_date))
                   OR EXISTS (SELECT 1 FROM encounters o WHERE o.patient_id = a.patient_id AND o.date_of_service >= a.starts_at::date AND o.status IN ('signed', 'billed')) THEN 'Booked or seen again' ELSE 'Not booked again' END AS why,
            CASE a.status WHEN 'left' THEN 'left before being seen' ELSE 'did not come' END AS since, a.patient_id FROM appointments a WHERE a.status IN ('no-show', 'left')""",
    "waiting": f"""SELECT e.date_of_service AS day, b.total_charges AS amount, e.provider_id AS doctor, {_INSURER.format('b')} AS payer, NULL::text AS why, NULL::text AS since, e.patient_id
        FROM billing_claims b {_VISIT.format('b')} WHERE b.superseded_at IS NULL AND b.closed_at IS NULL AND b.frequency_code <> '8' AND b.clearinghouse_status IN ('pending', 'queued', 'submitting', 'submitted', 'accepted') AND NOT {_DECIDED}
        UNION ALL SELECT e.date_of_service, b.patient_responsibility, e.provider_id, s.payer_id, 'as the second insurer', NULL, e.patient_id
        FROM second_claims s JOIN billing_claims b USING (claim_id) {_VISIT.format('s')} WHERE s.status IN ('pending', 'submitting', 'submitted', 'accepted', 'forwarded') AND {_STANDS}""",
    "owed": """SELECT coalesce(b.owed_since, current_date) AS day, b.balance AS amount, NULL::uuid AS doctor, NULL::text AS payer, NULL::text AS why, NULL::text AS since, b.patient_id FROM patient_balances b WHERE b.balance > 0""",
    "unbilled": f"""SELECT e.date_of_service AS day, NULL::numeric AS amount, e.provider_id AS doctor, NULL::text AS payer, 'Visit not signed' AS why, NULL::text AS since, e.patient_id
        FROM encounters e WHERE e.status IN ('queued', 'in-progress') AND e.date_of_service < current_date AND NOT {PATIENT_LEFT}
        UNION ALL SELECT e.date_of_service, b.total_charges, e.provider_id, {_INSURER.format('b')}, {_STUCK.format('b.clearinghouse_status')},
            NULL, e.patient_id FROM billing_claims b {_VISIT.format('b')} WHERE {_STOPPED} AND b.frequency_code <> '8' AND NOT {_DECIDED}
        UNION ALL SELECT e.date_of_service, NULL, e.provider_id, {_INSURER.format('b')}, 'Correction not finished', NULL, e.patient_id FROM billing_claims b {_VISIT.format('b')} WHERE {_STOPPED} AND (b.frequency_code = '8' OR {_DECIDED})
        UNION ALL SELECT e.date_of_service, b.patient_responsibility, e.provider_id, s.payer_id, {_STUCK.format('s.status')}, 'as the second insurer', e.patient_id
        FROM second_claims s JOIN billing_claims b USING (claim_id) {_VISIT.format('s')} WHERE s.status IN ('review', 'rejected', 'error', 'denied') AND {_STANDS}""",
}
BY_MONTH = ("money", "refused", "visits", "missed")
# What a share is taken of; these have no list of their own
OF = {"answered": """SELECT posted_at::date AS day FROM billing_claims WHERE clearinghouse_status IN ('paid', 'denied') AND frequency_code <> '8' AND posted_at IS NOT NULL
        UNION ALL SELECT posted_at::date FROM second_claims WHERE posted_at IS NOT NULL""",
      "booked": "SELECT starts_at::date AS day FROM appointments WHERE status IN ('checked-in', 'no-show', 'left')"}
_MONTH, _AGE = "to_char(f.day, 'YYYY-MM')", "(CASE WHEN current_date - f.day <= 30 THEN 0 WHEN current_date - f.day <= 60 THEN 1 WHEN current_date - f.day <= 90 THEN 2 ELSE 3 END)"
ORDER = {"money": "f.day DESC, f.amount DESC", "refused": "(f.since = 'Still refused') DESC, f.amount DESC NULLS LAST", "missed": "(f.why = 'Not booked again') DESC, f.day DESC", "visits": "f.day DESC"}      # the rest: oldest first


@app.get("/reports/owner", dependencies=[Depends(auth.require_role("admin"))])
def owner(conn=conn_for):
    """The numbers of thirteen months and of right now, counted in groups (by doctor, insurer, reason, age); the page adds the groups up. No patient in it."""
    today = conn.execute("SELECT current_date AS d").fetchone()["d"]
    first = today.replace(year=today.year - 1, day=1)      # the same month a year ago
    conn.execute("SET LOCAL jit = off")      # these queries are long but read little: compiling two of them took 4 of the 5 seconds a clinic with 20,000 claims waited
    groups = []
    for kind, facts in FACTS.items():
        when = (f"{_MONTH} AS month, NULL::int AS age", "WHERE f.day >= %s") if kind in BY_MONTH else (f"NULL::text AS month, {_AGE} AS age", "WHERE %s::date IS NOT NULL")
        groups += conn.execute(f"SELECT '{kind}' AS kind, {when[0]}, f.doctor, f.payer, f.why, f.since, count(*) AS n, coalesce(sum(f.amount), 0) AS amount FROM ({facts}) f {when[1]} GROUP BY 1, 2, 3, 4, 5, 6, 7 ORDER BY 2, 3, 4, 5, 6, 7", (first,)).fetchall()
    of = {k: {r["month"]: r["n"] for r in conn.execute(f"SELECT {_MONTH} AS month, count(*) AS n FROM ({q}) f WHERE f.day >= %s GROUP BY 1", (first,)).fetchall()} for k, q in OF.items()}
    doctors = {str(r["user_id"]): r["full_name"] for r in conn.execute("SELECT user_id, full_name FROM users WHERE user_id = ANY(%s)", ([g["doctor"] for g in groups if g["doctor"]],)).fetchall()}
    time = conn.execute(   # active time at the screen (touching and typing, not speaking), as /reports/metrics
        "SELECT to_char(signed_at, 'YYYY-MM') AS month, count(*) AS signed, count(physician_seconds) AS timed, percentile_cont(0.5) WITHIN GROUP (ORDER BY physician_seconds) AS median_seconds, "
        "count(*) FILTER (WHERE physician_seconds < 60) AS under_60s, count(*) FILTER (WHERE uncertain_count > 0) AS with_questions FROM encounters WHERE signed_at >= %s GROUP BY 1", (first,)).fetchall()
    untouched = {r["month"]: r for r in conn.execute(
        "SELECT to_char(created_at, 'YYYY-MM') AS month, count(*) AS n, count(*) FILTER (WHERE approved_by IS NULL AND review_reasons = '[]' AND clearinghouse_status <> 'review') AS untouched "
        "FROM billing_claims WHERE superseded_at IS NULL AND created_at >= %s GROUP BY 1", (first,)).fetchall()}
    audit.event(conn, "ADMIN", "reports", "owner")
    return {"today": today, "months": [f"{first.year + (first.month - 1 + k) // 12}-{(first.month - 1 + k) % 12 + 1:02d}" for k in range(MONTHS)],
            "groups": groups, "of": of, "doctors": doctors, "time": {t["month"]: {**t, "claims": untouched.get(t["month"], {}).get("n", 0), "untouched": untouched.get(t["month"], {}).get("untouched", 0)} for t in time}}


@app.get("/reports/owner/rows", dependencies=[Depends(auth.require_role("admin"))])
def owner_rows(kind: Literal["money", "refused", "visits", "missed", "waiting", "owed", "unbilled"], month: str | None = Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"), doctor: UUID | None = None,
               payer: str | None = Query(None, max_length=200), why: str | None = Query(None, max_length=200), since: str | None = Query(None, max_length=200), age: int | None = Query(None, ge=0, le=3), conn=conn_for):
    """The patients behind one number: the same query, the same conditions."""
    if (kind in BY_MONTH) != (month is not None):
        raise HTTPException(422, "a month belongs to what happened in a month, and only to that")
    asked = [(c, v) for c, v in ((f"{_MONTH} = %s", month), ("f.doctor = %s", doctor), ("f.payer = %s", payer), ("f.why = %s", why), ("f.since = %s", since), (f"{_AGE} = %s", age)) if v is not None]
    conn.execute("SET LOCAL jit = off")      # as above
    rows = conn.execute(f"SELECT f.day, f.amount, f.payer, f.why, f.since, f.patient_id, p.first_name, p.last_name, u.full_name AS doctor_name FROM ({FACTS[kind]}) f JOIN patients p USING (patient_id) "
                        f"LEFT JOIN users u ON u.user_id = f.doctor WHERE {' AND '.join(c for c, _ in asked) or 'true'} ORDER BY {ORDER.get(kind, 'f.day, f.amount DESC NULLS LAST')}, p.last_name, p.first_name, f.patient_id LIMIT {LIMIT}", [v for _, v in asked]).fetchall()
    return audit.read(conn, "patients", rows, "patient_id")
