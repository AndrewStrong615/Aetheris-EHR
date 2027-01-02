"""What patients owe and have paid (migration 023), write-offs and the clinic's billing rules (037). Payments are recorded by hand: no card is charged here and nothing is
sent to anyone. Routes are registered on main.app, as in claims.py."""
from decimal import Decimal
from typing import Literal
from uuid import UUID

import psycopg
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth
from .main import COPAY_DUE, app, conn_for
from .second_claims import could_go_to
from .textcheck import required_text

DESK = ("frontdesk", "biller", "admin")
Money = Field(gt=0, le=100_000, max_digits=8, decimal_places=2)


@app.get("/balances", dependencies=[Depends(auth.require_role(*DESK))])
def balances(conn=conn_for):
    """Every patient who owes the clinic (oldest first), then those who paid ahead or are due money back."""
    rows = conn.execute("SELECT b.*, p.first_name, p.last_name, p.phone, p.language, p.needs_interpreter FROM patient_balances b JOIN patients p USING (patient_id) "
                        "WHERE balance <> 0 ORDER BY balance < 0, owed_since, p.last_name").fetchall()
    from .estimate_routes import standing
    plans = standing(conn)
    return audit.read(conn, "patients", [{**r, "plans": plans.get(r["patient_id"], [])} for r in rows], "patient_id")


@app.get("/patients/{patient_id}/account", dependencies=[Depends(auth.require_role(*DESK))])
def account(patient_id: UUID, conn=conn_for):
    b = conn.execute("SELECT * FROM patient_balances WHERE patient_id = %s", (patient_id,)).fetchone()
    if not b:
        raise HTTPException(404, "patient not found")
    audit.read(conn, "patients", [b], "patient_id")
    from .estimate_routes import standing      # it needs this module's neighbours first
    # what is open for glasses stands beside the balance, never in it (migration 088)
    glasses = conn.execute("SELECT o.number, b.left_to_pay FROM glasses_bills b JOIN glasses_orders o USING (order_id) WHERE b.patient_id = %s AND b.left_to_pay <> 0 ORDER BY o.number", (patient_id,)).fetchall()
    return {**b, "glasses": glasses, "plans": standing(conn, patient_id).get(patient_id, []), "visits": could_go_to(conn, patient_id, audit.read(conn, "billing_claims", conn.execute(
                "SELECT * FROM visit_shares WHERE patient_id = %s ORDER BY date_of_service DESC", (patient_id,)).fetchall(), "claim_id")),
            "payments": audit.read(conn, "patient_payments", conn.execute(
                "SELECT y.*, u.full_name AS taken_by_name, EXISTS (SELECT 1 FROM patient_payments v WHERE v.voids = y.payment_id) AS voided, "
                "for_claim IS NOT NULL AND NOT EXISTS (SELECT 1 FROM visit_shares s JOIN billing_claims b USING (claim_id) WHERE s.patient_id = y.patient_id AND s.claim_id = y.for_claim AND writeoff_counts(y, b)) AS lapsed, "
                "(SELECT o.number FROM glasses_orders o WHERE o.order_id = y.for_order) AS order_number "
                "FROM patient_payments y JOIN users u ON u.user_id = y.taken_by WHERE patient_id = %s ORDER BY taken_at DESC",
                (patient_id,)).fetchall(), "payment_id")}


def lock_sale(conn, order_id) -> None:
    """One desk at a time at the money of a pair of glasses. Always before the patient (the rules of the book lock them): the other way round a payment and a void stop each other."""
    for o in ("(SELECT coalesce(bill_id, order_id) FROM glasses_orders WHERE order_id = %s)", "%s"):          # the sale, then the order
        if not conn.execute(f"SELECT 1 FROM glasses_orders WHERE order_id = {o} FOR UPDATE", (order_id,)).fetchone():
            raise HTTPException(404, "this order is not on file")


def _record(conn, patient_id, payment_id, kind, amount, method, note, voids=None, for_claim=None, for_order=None):
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s", (patient_id,)).fetchone():
        raise HTTPException(404, "patient not found")
    if for_claim:   # the claim before the patient, as /remit locks them: the other way round the two can deadlock
        conn.execute("SELECT 1 FROM billing_claims WHERE claim_id = %s FOR KEY SHARE", (for_claim,))
    row, refused = None, "this payment number is already used; reload the page"
    try:
        with conn.transaction():
            row = conn.execute("INSERT INTO patient_payments (payment_id, patient_id, kind, amount, method, note, voids, for_claim, for_order) VALUES "
                               "(%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (payment_id) DO NOTHING RETURNING *",
                               (payment_id, patient_id, kind, amount, method, note, voids, for_claim, for_order)).fetchone()
    except psycopg.errors.CheckViolation as exc:
        refused = exc.diag.message_primary
    except psycopg.errors.ForeignKeyViolation:
        raise HTTPException(404, "visit not found")
    except psycopg.errors.UniqueViolation:
        refused = "this payment was already voided"
    if row:
        return row
    # The same save again (double click, retry after a lost answer) is already recorded, once. Asked after a refusal too:
    # the money rules run first, so a repeated refund or void looks like a second one to them.
    same = conn.execute("SELECT * FROM patient_payments WHERE payment_id = %s AND patient_id = %s AND kind = %s AND amount = %s "
                        "AND method = %s AND voids IS NOT DISTINCT FROM %s AND for_claim IS NOT DISTINCT FROM %s AND for_order IS NOT DISTINCT FROM %s AND note IS NOT DISTINCT FROM %s",
                        (payment_id, patient_id, kind, amount, method, voids, for_claim, for_order, note)).fetchall()
    if not same:
        raise HTTPException(409, refused)
    return audit.read(conn, "patient_payments", same, "payment_id")[0]


class PaymentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payment_id: UUID
    kind: Literal["payment", "refund"] = "payment"
    amount: Decimal = Money
    method: Literal["cash", "card", "check", "other"]
    note: required_text(3, 300) | None = None
    copay_of: UUID | None = None   # the visit whose copay this is, taken with one press: only while exactly this is still due


@app.post("/patients/{patient_id}/payments", status_code=201, dependencies=[Depends(auth.require_role(*DESK))])
def record_payment(patient_id: UUID, body: PaymentIn, conn=conn_for):
    if body.kind == "refund" and not body.note:
        raise HTTPException(422, "a refund needs a reason")
    if body.copay_of:      # two desks with the same patient on the screen: the second one hears of the first
        conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,))
        if not conn.execute("SELECT 1 FROM patient_payments WHERE payment_id = %s", (body.payment_id,)).fetchone():      # the same press again is answered below
            due = conn.execute(f"SELECT {COPAY_DUE} AS due FROM encounters e JOIN patients p USING (patient_id, clinic_id) WHERE e.encounter_id = %s AND p.patient_id = %s", (body.copay_of, patient_id)).fetchone()
            if not due or due["due"] != body.amount:
                raise HTTPException(409, "This copay is not open any more: somebody has taken it, or the insurance or the account has changed. Look at the payments of this patient.")
    return _record(conn, patient_id, body.payment_id, body.kind, body.amount if body.kind == "payment" else -body.amount,
                   body.method, body.note)


class WriteOffIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payment_id: UUID
    claim_id: UUID   # the visit's charge that is forgiven (visits[].claim_id of the account)
    amount: Decimal = Money
    reason: required_text(3, 300)


@app.post("/patients/{patient_id}/write-offs", status_code=201, dependencies=[Depends(auth.require_role("biller", "admin"))])
def write_off(patient_id: UUID, body: WriteOffIn, conn=conn_for):
    """The clinic forgives part of what the patient owes for one visit. No money moves; the limits are in the trigger, under the patient's lock."""
    return _record(conn, patient_id, body.payment_id, "writeoff", body.amount, "writeoff", body.reason, for_claim=body.claim_id)


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    writeoff_limit: Decimal = Field(ge=0, le=100_000, max_digits=8, decimal_places=2)
    self_pay_discount: int = Field(ge=0, le=90)


@app.get("/clinic/billing-rules", dependencies=[Depends(auth.require_role(*DESK))])
def billing_rules(conn=conn_for):
    return conn.execute("SELECT writeoff_limit, self_pay_discount FROM clinics WHERE clinic_id = current_clinic()").fetchone()


@app.put("/clinic/billing-rules", dependencies=[Depends(auth.require_role("admin"))])
def set_billing_rules(body: Rules, conn=conn_for):
    """For decisions from now on: visits already billed to a patient keep their amount."""
    old = conn.execute("SELECT clinic_id, writeoff_limit, self_pay_discount FROM clinics WHERE clinic_id = current_clinic() FOR UPDATE").fetchone()
    new = conn.execute("UPDATE clinics SET writeoff_limit = %s, self_pay_discount = %s WHERE clinic_id = current_clinic() "
                       "RETURNING writeoff_limit, self_pay_discount", (body.writeoff_limit, body.self_pay_discount)).fetchone()
    audit.event(conn, "ADMIN", "clinics", old["clinic_id"], {k: [str(old[k]), str(new[k])] for k in new})
    return new


class VoidIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payment_id: UUID   # of the void itself
    reason: required_text(3, 300)


@app.post("/payments/{payment_id}/void", status_code=201, dependencies=[Depends(auth.require_role(*DESK, "technician"))])
def void_payment(payment_id: UUID, body: VoidIn, user=Depends(auth.current_user), conn=conn_for):
    """Recorded by mistake: a second row cancels it, and both stay on file."""
    p = conn.execute("SELECT * FROM patient_payments WHERE payment_id = %s AND kind <> 'void'", (payment_id,)).fetchone()
    if not p or user["role"] == "technician" and not p["for_order"]:          # the technicians work in the glasses shop, and see no other money
        raise HTTPException(404, "payment not found")
    if p["kind"] == "writeoff" and user["role"] not in ("biller", "admin"):
        raise HTTPException(403, "only a biller or an administrator can take back a write-off")
    if p["for_order"]:
        if not conn.execute("SELECT glasses_shop FROM clinics WHERE clinic_id = current_clinic()").fetchone()["glasses_shop"]:          # the money would be open again, and nobody would hear of it
            raise HTTPException(409, "the glasses shop is switched off in Settings: switch it on first, or nobody would follow what is left to pay")
        lock_sale(conn, p["for_order"])
    return _record(conn, p["patient_id"], body.payment_id, "void", -p["amount"], p["method"], body.reason, payment_id, p["for_claim"], p["for_order"])
