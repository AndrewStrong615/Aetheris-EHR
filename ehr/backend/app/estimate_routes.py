"""Cost estimates and balances paid in parts (migration 079): the rows around estimates.py and payment_plans.py, which hold the rules.
POST /patients/{id}/estimate/look (what the page says now, stores nothing), POST /patients/{id}/estimates (one press on Print = one row)
POST /patients/{id}/payment-plans, GET /payment-plans/late, GET /payment-plans/{id}/paper, POST /payment-plans/{id}/spoke, .../end"""
import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import audit, auth, charges, db, estimates, payment_plans, statements
from .main import app, conn_for
from .textcheck import required_text

DESK = ("frontdesk", "biller", "admin")
CLINIC = "name, address_line, city, state, zip, phone"
AGAIN = 7      # days until a late payment is on the list again after somebody spoke to the patient


# ---------- the estimate ----------

class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{5}$")]
    units: int = Field(1, ge=1, le=200)


class Look(BaseModel):
    model_config = ConfigDict(extra="forbid")
    appointment_id: UUID | None = None
    kind: Literal["new", "follow-up", "injection", "laser", "post-op", "testing", "glasses"] | None = None      # None: as it was booked
    lines: list[Line] | None = Field(None, max_length=20)      # None: what such a visit usually has


def _facts(conn, patient_id, appointment_id) -> dict:
    today = db.today(conn)
    p = conn.execute("SELECT patient_id, first_name, last_name, dob, language, needs_interpreter, insurance_payer_id, insurance_member_id, second_payer_id, "
                     "EXISTS (SELECT 1 FROM encounters e WHERE e.patient_id = p.patient_id AND e.status IN ('signed', 'billed')) AS known FROM patients p WHERE patient_id = %s", (patient_id,)).fetchall()
    if not p:
        raise HTTPException(404, "patient not found")
    p = audit.read(conn, "patients", p, "patient_id")[0]
    a = None
    if appointment_id:
        a = conn.execute("SELECT appointment_id, starts_at::date AS day, visit_type, provider_id FROM appointments WHERE appointment_id = %s AND patient_id = %s", (appointment_id, patient_id)).fetchone()
        if not a:
            raise HTTPException(404, "appointment not found")
    doctor = conn.execute("SELECT full_name, npi FROM users WHERE user_id = %s", (a["provider_id"],)).fetchone() if a else None
    check = conn.execute("SELECT active, plan_name, copay, deductible_remaining, coinsurance, checked_at::date AS day FROM eligibility_checks WHERE patient_id = %s AND payer_id IS NOT DISTINCT FROM %s "
                         "AND member_id IS NOT DISTINCT FROM %s ORDER BY checked_at DESC LIMIT 1", (patient_id, p["insurance_payer_id"], p["insurance_member_id"])).fetchone()
    last = conn.execute("SELECT c.cpt_codes AS lines, e.date_of_service::text AS day FROM billing_claims c JOIN encounters e USING (encounter_id) WHERE e.patient_id = %s AND e.status IN ('signed', 'billed') AND c.superseded_at IS NULL "
                        "AND c.frequency_code <> '8' AND c.cpt_codes @> %s ORDER BY e.date_of_service DESC, c.created_at DESC LIMIT 1", (patient_id, Jsonb([{"code": estimates.SHOT}]))).fetchone()
    prices = charges.prices(conn, max(a["day"], today) if a else today)
    return {"patient": p, "clinic": conn.execute(f"SELECT {CLINIC}, npi, tax_id FROM clinics WHERE clinic_id = current_clinic()").fetchone(), "provider": doctor, "day": a and a["day"], "booked": a, "prices": prices, "names": {}, "check": check,
            "last": last, "discount": conn.execute("SELECT self_pay_discount AS x FROM clinics WHERE clinic_id = current_clinic()").fetchone()["x"], "today": today}


def _sheet(f, body: Look) -> dict:
    lines = body.lines and [x.model_dump() for x in body.lines] if body.lines is not None else None
    kind = body.kind or (f["booked"] or {}).get("visit_type") or ("follow-up" if f["patient"]["known"] else "new")
    f["names"] = {c: charges.words(c) for c in {*f["prices"], *(x["code"] for x in lines or ()), *(x["code"] for x in (f["last"] or {"lines": ()})["lines"]), *(c for _, codes in estimates.KINDS.values() for c in codes)}}
    return estimates.sheet(f, kind, lines)


@app.post("/patients/{patient_id}/estimate/look", dependencies=[Depends(auth.require_role(*DESK))])
def look_at_estimate(patient_id: UUID, body: Look, conn=conn_for):
    f = _facts(conn, patient_id, body.appointment_id)
    page = _sheet(f, body)
    given = conn.execute("SELECT x.estimate_id, x.appointment_id, x.total, x.part, x.given_at, x.content, u.full_name AS given_by FROM cost_estimates x JOIN users u ON u.user_id = x.given_by WHERE x.patient_id = %s ORDER BY x.given_at DESC LIMIT 10",
                         (patient_id,)).fetchall()
    return {"patient": {k: f["patient"][k] for k in ("patient_id", "first_name", "last_name", "language", "needs_interpreter")}, "page": page, "given": audit.read(conn, "cost_estimates", given, "estimate_id"),
            "choices": [{"code": c, "words": f["names"][c], "price": str(p)} for c, p in sorted(f["prices"].items()) if f["names"][c]], "missing": [k for k in ("address_line", "phone") if not f["clinic"][k]]}


class Give(Look):
    estimate_id: UUID      # made by the page: one press is one row, however often it is sent
    version: str           # of the page on the screen


@app.post("/patients/{patient_id}/estimates", status_code=201, dependencies=[Depends(auth.require_role(*DESK))])
def give_estimate(patient_id: UUID, body: Give, conn=conn_for):
    had = conn.execute("SELECT content, estimate_id FROM cost_estimates WHERE estimate_id = %s AND patient_id = %s", (body.estimate_id, patient_id)).fetchall()
    if had and had[0]["content"]["version"] != body.version:
        raise HTTPException(409, "An estimate was printed already with this press, and the page has changed since. Look at the page again before you print it.")
    if had:      # the same press again
        return audit.read(conn, "cost_estimates", had, "estimate_id")[0]["content"]
    page = _sheet(_facts(conn, patient_id, body.appointment_id), body)
    if page["version"] != body.version:
        raise HTTPException(409, "A price, the insurance or the booking has changed meanwhile. Look at the page again before you print it.")
    if not page["lines"]:
        raise HTTPException(422, "There is nothing on this page yet: add a service first.")
    if not conn.execute("INSERT INTO cost_estimates (estimate_id, patient_id, appointment_id, total, part, content) VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING 1",
                        (body.estimate_id, patient_id, body.appointment_id, page["total"], page["part"], Jsonb(page, dumps=_dumps))).fetchone():
        raise HTTPException(409, "this page number is already used; reload the page")
    return page


def _dumps(x):
    import json
    return json.dumps(x, default=str)


# ---------- a balance paid in parts ----------

PLANS = ("SELECT l.*, u.full_name AS agreed_by_name, "
         f"(SELECT coalesce(jsonb_agg({statements.BILL}), '[]') {statements.BILLS} WHERE s.patient_id = l.patient_id) AS account, "
         "(SELECT coalesce(jsonb_agg(jsonb_build_object('payment_id', y.payment_id, 'kind', y.kind, 'method', y.method, 'amount', y.amount::text, 'taken_at', y.taken_at, 'voids', y.voids)), '[]') FROM patient_payments y WHERE y.patient_id = l.patient_id AND y.for_order IS NULL) AS money "
         "FROM payment_plans l JOIN users u ON u.user_id = l.agreed_by WHERE l.ended_at IS NULL AND (%(p)s::uuid IS NULL OR l.patient_id = %(p)s)")


def standing(conn, patient_id=None) -> dict:
    """patient_id -> the plans that are neither ended nor paid, as they stand today. None: of everybody."""
    by = {}
    for r in audit.read(conn, "payment_plans", conn.execute(PLANS, {"p": patient_id}).fetchall(), "plan_id"):
        by.setdefault(r["patient_id"], []).append(r)
    today = db.today(conn)
    return {p: x for p, rows in by.items() if (x := payment_plans.stand(rows, [_sure(v) for v in rows[0]["account"]], rows[0]["money"], today))}


def _sure(v) -> dict:
    return {**v, "sure": statements._unknown(v) is None}


class PlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: UUID                                     # made by the page: one press is one plan
    balance: Decimal = Field(max_digits=10, decimal_places=2)      # what stood on the screen when it was agreed
    monthly: Decimal = Field(gt=0, le=100_000, max_digits=8, decimal_places=2)
    first_on: dt.date
    instead: list[UUID] = Field([], max_length=5)     # the plans that stood on the screen: this one takes their place


@app.post("/patients/{patient_id}/payment-plans", status_code=201, dependencies=[Depends(auth.require_role(*DESK))])
def agree(patient_id: UUID, body: PlanIn, user=Depends(auth.current_user), conn=conn_for):
    """A plan for everything that is owed today. Another one that still stands ends with it: a change is a new plan."""
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,)).fetchone():
        raise HTTPException(404, "patient not found")
    had = conn.execute("SELECT monthly, first_on FROM payment_plans WHERE plan_id = %s AND patient_id = %s", (body.plan_id, patient_id)).fetchone()
    if had and (had["monthly"], had["first_on"]) != (body.monthly, body.first_on):
        raise HTTPException(409, f"Your first press did arrive: a plan with ${had['monthly']} a month stands. Look at it, then change it if it is not the right one.")
    if not had:
        balance = conn.execute("SELECT balance FROM patient_balances WHERE patient_id = %s", (patient_id,)).fetchone()["balance"]
        if balance != body.balance:
            raise HTTPException(409, "What this patient owes has changed meanwhile. Look at the account again before you agree on a plan.")
        if {p["plan_id"] for p in standing(conn, patient_id).get(patient_id, [])} != {str(i) for i in body.instead}:
            raise HTTPException(409, "Somebody has agreed on a plan with this patient, or ended one, meanwhile. Look at the account again.")
        bills = [r["v"] for r in conn.execute(f"SELECT {statements.BILL} AS v {statements.BILLS} WHERE s.patient_id = %s ORDER BY s.date_of_service", (patient_id,)).fetchall()]
        if open_ := [v["day"] for v in bills if not _sure(v)["sure"] and Decimal(v["share"]) > Decimal(v["written_off"])]:      # nobody promises money that an insurer may still pay
            raise HTTPException(422, f"The bill for the visit of {open_[0]} is being checked again. Agree on a plan once it is decided.")
        if no := payment_plans.refuse(balance, body.monthly, body.first_on, db.today(conn)):
            raise HTTPException(422, no)
        conn.execute("UPDATE payment_plans SET ended_at = now(), ended_by = %s, end_reason = 'replaced by a new plan' WHERE patient_id = %s AND ended_at IS NULL", (user["sub"], patient_id))
        if not conn.execute("INSERT INTO payment_plans (plan_id, patient_id, total, monthly, first_on, visits) SELECT %s, %s, %s, %s, %s, array_agg(encounter_id) FROM visit_shares WHERE patient_id = %s ON CONFLICT DO NOTHING RETURNING 1",
                            (body.plan_id, patient_id, balance, body.monthly, body.first_on, patient_id)).fetchone():
            raise HTTPException(409, "this plan number is already used; reload the page")
    return {"plans": standing(conn, patient_id).get(patient_id, [])}


@app.get("/payment-plans/late", dependencies=[Depends(auth.require_role(*DESK))])
def late_plans(conn=conn_for):
    """Whose payment did not come, for the patient list."""
    today = db.today(conn)
    late = {p: [x for x in xs if payment_plans.overdue(x, today)] for p, xs in standing(conn).items()}
    rows = conn.execute("SELECT patient_id, first_name, last_name, dob, phone, language, needs_interpreter FROM patients WHERE patient_id = ANY (%s)", ([p for p, xs in late.items() if xs],)).fetchall()
    return sorted(({**r, **late[r["patient_id"]][0]} for r in audit.read(conn, "patients", rows, "patient_id")), key=lambda r: (r["late_since"], r["last_name"], str(r["patient_id"])))


def _plan(conn, plan_id, lock=False) -> dict:
    r = conn.execute("SELECT l.*, u.full_name AS agreed_by_name FROM payment_plans l JOIN users u ON u.user_id = l.agreed_by WHERE plan_id = %s" + (" FOR UPDATE OF l" if lock else ""), (plan_id,)).fetchall()
    if not r:
        raise HTTPException(404, "payment plan not found")
    return audit.read(conn, "payment_plans", r, "plan_id")[0]


@app.get("/payment-plans/{payplan_id}/paper", dependencies=[Depends(auth.require_role(*DESK))])
def plan_paper(payplan_id: UUID, conn=conn_for):
    """What was agreed, for the patient to take home; the same words at any time."""
    r = _plan(conn, payplan_id)
    p = conn.execute("SELECT concat_ws(' ', first_name, last_name) AS who FROM patients WHERE patient_id = %s", (r["patient_id"],)).fetchone()
    return paper(r, p["who"], conn.execute(f"SELECT {CLINIC} FROM clinics WHERE clinic_id = current_clinic()").fetchone())


def paper(r: dict, patient: str, clinic: dict) -> dict:
    return {"patient": patient, "clinic": clinic, "day": payment_plans._at(r["agreed_at"]).date().isoformat(), "agreed_by": r["agreed_by_name"], "total": f"{Decimal(str(r['total'])):.2f}", "monthly": f"{Decimal(str(r['monthly'])):.2f}", "ended": bool(r["ended_at"]),
            "payments": payment_plans.schedule(Decimal(str(r["total"])), Decimal(str(r["monthly"])), r["first_on"] if isinstance(r["first_on"], dt.date) else dt.date.fromisoformat(r["first_on"]))}


@app.post("/payment-plans/{payplan_id}/spoke", dependencies=[Depends(auth.require_role(*DESK))])
def spoke(payplan_id: UUID, conn=conn_for):
    """Somebody spoke to the patient about a late payment: on the list again in a week, unless it has come by then."""
    _plan(conn, payplan_id, lock=True)
    return conn.execute("UPDATE payment_plans SET look_again_on = current_date + %s WHERE plan_id = %s RETURNING look_again_on", (AGAIN, payplan_id)).fetchone()


class End(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 300)


@app.post("/payment-plans/{payplan_id}/end", dependencies=[Depends(auth.require_role(*DESK))])
def end(payplan_id: UUID, body: End, user=Depends(auth.current_user), conn=conn_for):
    """Everything that is left is due again, and the statement asks for it."""
    if _plan(conn, payplan_id, lock=True)["ended_at"]:
        raise HTTPException(409, "this plan has ended already")
    conn.execute("UPDATE payment_plans SET ended_at = now(), ended_by = %s, end_reason = %s WHERE plan_id = %s", (user["sub"], body.reason, payplan_id))
    return {"plan_id": payplan_id}
