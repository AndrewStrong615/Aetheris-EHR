"""Injection drug stock: boxes come in, one is taken out for one eye of one visit, and what nobody has settled is asked (app/stock.py has the rules).
GET /stock (what is there), /stock/open (the technician's rows of the patient list), /stock/given (who got a lot; bought doses on no claim)
POST /stock/receive, /stock/{id}/count, /stock/{id}/correct, /stock/{id}/send, /encounters/{id}/draws, /draws/{id}/end, /treatments/{id}/box"""
import datetime as dt
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, db, hours, offices, stock, treatments
from .main import CLINICAL, _task, app, conn_for
from .textcheck import required_text
from .treatment_routes import lot_known

KEEPERS = ("technician", "provider", "admin")
EYE = treatments.EYE


@app.get("/stock")
def get_stock(user=Depends(auth.require_role(*KEEPERS, "biller")), conn=conn_for):
    """`unbilled`: doses the clinic bought that are on no claim, a number for those who look after claims."""
    return {"products": stock.shelf(conn), "unbilled": sum(r["amiss"] for r in stock.uses(conn)) if user["role"] in ("biller", "admin") else 0}


@app.get("/stock/given")
def get_given(lot_id: UUID | None = None, user=Depends(auth.require_role(*KEEPERS, "biller")), conn=conn_for):
    """Who got a dose of this lot, for a recall by the maker; without a lot, the bought ones on no claim."""
    return audit.read(conn, "drug_draws", [r for r in stock.uses(conn, lot_id) if lot_id or r["amiss"]], "draw_id") + (audit.read(conn, "treatments", stock.typed(conn, lot_id), "treatment_id") if lot_id else [])


@app.get("/stock/open")
def get_open(user=Depends(auth.require_role(*KEEPERS)), conn=conn_for):
    several = hours.several(hours.load(conn))
    return {"boxes": stock.boxes(conn), "unused": stock.unused(conn), "news": [f"{p['product']}{' in ' + p['office'] if several else ''}: {n}" for p in stock.shelf(conn) for n in p["news"]]}


class Receive(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product: required_text(2, 120)
    lot: required_text(1, 40)
    expires_on: dt.date
    count: int = Field(ge=1, le=500)
    source: Literal["bought", "sample", "pharmacy"]
    gtin: str | None = Field(None, pattern="^[0-9]{14}$")
    office_id: UUID | None = None                # several offices: whose shelf


@app.post("/stock/receive", status_code=201)
def receive(body: Receive, user=Depends(auth.require_role(*KEEPERS)), conn=conn_for):
    """Boxes that came. More of a lot that is here already are added to it, but its last day has to be the same: one of the two is misread otherwise."""
    if not stock.key(body.lot):
        raise HTTPException(422, "the lot number needs plain letters or digits, as on the box")
    if body.expires_on < db.today(conn):
        raise HTTPException(422, f"these could be used until {stock.day(body.expires_on)}: they are over, do not put them on the shelf")
    if body.expires_on.year > db.today(conn).year + 10:
        raise HTTPException(422, f"the last day is in the year {body.expires_on.year}: check it on the box")
    at = hours.at_office(hours.load(conn), None, db.today(conn), body.office_id)
    body.product = stock.called(conn, body.product)
    if body.gtin:
        known = [r["product"] for r in conn.execute("SELECT DISTINCT product FROM drug_lots WHERE gtin = %s ORDER BY product", (body.gtin,))]
        if known and body.product not in known:
            raise HTTPException(409, f"this barcode belongs to {known[0]} on the list so far, not {body.product}. Look at the box again. If the list is wrong, correct the drug of that lot first")
    new = conn.execute("INSERT INTO drug_lots (product, lot, lot_key, expires_on, source, gtin, office_id) VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (clinic_id, office_id, lower(product), lot_key, source) DO NOTHING RETURNING *",
                       (body.product, body.lot, stock.key(body.lot), body.expires_on, body.source, body.gtin, at)).fetchone()
    row = new or conn.execute("SELECT * FROM drug_lots WHERE lower(product) = lower(%s) AND lot_key = %s AND source = %s AND office_id IS NOT DISTINCT FROM %s FOR UPDATE", (body.product, stock.key(body.lot), body.source, at)).fetchone()
    if other := conn.execute("SELECT l.lot, l.expires_on, o.name FROM drug_lots l JOIN offices o USING (office_id, clinic_id) WHERE lower(l.product) = lower(%s) AND l.lot_key = %s AND l.expires_on <> %s AND l.lot_id <> %s",
                             (body.product, stock.key(body.lot), body.expires_on, row["lot_id"])).fetchone():
        raise HTTPException(409, f"lot {other['lot']} is in {other['name']} already and ends on {stock.day(other['expires_on'])}, not {stock.day(body.expires_on)}. Look at the box again, or correct the last day there first")
    if row["expires_on"] != body.expires_on:
        raise HTTPException(409, f"lot {row['lot']} is here already and ends on {stock.day(row['expires_on'])}, not {stock.day(body.expires_on)}. Look at the box again, or correct the last day of the lot first")
    if body.gtin and not row["gtin"]:                            # typed the first time, scanned now: the next scan knows it
        conn.execute("UPDATE drug_lots SET gtin = %s WHERE lot_id = %s", (body.gtin, row["lot_id"]))
    conn.execute("INSERT INTO drug_counts (lot_id, change) VALUES (%s, %s)", (row["lot_id"], body.count))
    return _one(conn, row["lot_id"])


def _one(conn, lot_id) -> dict:
    return next(r for r in stock.lots(conn) if r["lot_id"] == lot_id)


def _locked(conn, lot_id) -> dict:
    if not conn.execute("SELECT 1 FROM drug_lots WHERE lot_id = %s FOR UPDATE", (lot_id,)).fetchone():
        raise HTTPException(404, "this lot is not in the stock")
    return _one(conn, lot_id)


class Count(BaseModel):
    model_config = ConfigDict(extra="forbid")
    left: int = Field(ge=0, le=1000)
    shown: int                                   # the number that stood on the screen: somebody may have taken one out meanwhile
    reason: required_text(3, 200)


@app.post("/stock/{lot_id}/count")
def count(lot_id: UUID, body: Count, user=Depends(auth.require_role(*KEEPERS)), conn=conn_for):
    now = _locked(conn, lot_id)["left"]
    if now != body.shown:
        raise HTTPException(409, f"the list says {now} by now, not {body.shown}: somebody has changed it meanwhile. Count once more")
    if body.left != now:
        conn.execute("INSERT INTO drug_counts (lot_id, change, reason) VALUES (%s, %s, %s)", (lot_id, body.left - now, body.reason))
    return _one(conn, lot_id)


class Correct(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expires_on: dt.date
    source: Literal["bought", "sample", "pharmacy"]
    product: required_text(2, 120) | None = None
    lot: required_text(1, 40) | None = None


@app.post("/stock/{lot_id}/correct")
def correct(lot_id: UUID, body: Correct, user=Depends(auth.require_role(*KEEPERS)), conn=conn_for):
    """Something was misread, or the clinic did not pay for it after all. What was given from this lot is looked at again: its claim, whether it was over by then, and whether it is the drug of the note."""
    shelves = _delivery(conn, lot_id)      # boxes of it that went to another office: the same box was misread, so their row is corrected with this one, or a free sample is billed there
    old = _locked(conn, lot_id)
    product, lot = stock.called(conn, body.product) if body.product and body.product != old["product"] else old["product"], body.lot or old["lot"]
    if not stock.key(lot):
        raise HTTPException(422, "the lot number needs plain letters or digits, as on the box")
    if stock.key(lot) != old["lot_key"] and any(_one(conn, x)["used"] for x in shelves):
        raise HTTPException(409, "doses of this lot are on charts already, so its number stays. Set the count to 0 and receive the boxes under the right number")
    also = [o["office"] for x in shelves if x != lot_id and (o := _correct(conn, x, body, product, lot))]
    return {**(_correct(conn, lot_id, body, product, lot) or old), "also": sorted(also)}


def _delivery(conn, lot_id) -> list:
    """This lot and those it was sent to or came from, over every office; all locked, always in the same order."""
    ids = [r["lot_id"] for r in conn.execute("WITH RECURSIVE one AS (SELECT %s::uuid AS lot_id UNION SELECT CASE WHEN c.lot_id = one.lot_id THEN c.other_lot_id ELSE c.lot_id END FROM one JOIN drug_counts c ON c.other_lot_id IS NOT NULL AND one.lot_id IN (c.lot_id, c.other_lot_id)) "
                                             "SELECT lot_id FROM one ORDER BY lot_id", (lot_id,)).fetchall()]
    conn.execute("SELECT 1 FROM drug_lots WHERE lot_id = ANY(%s) ORDER BY lot_id FOR UPDATE", (ids,))
    return ids


def _correct(conn, lot_id, body: Correct, product: str, lot: str) -> dict | None:
    """One shelf of it. None: it stands there that way already."""
    old = _one(conn, lot_id)
    if (old["expires_on"], old["source"], old["product"], old["lot"]) == (body.expires_on, body.source, product, lot):
        return None
    if conn.execute("SELECT 1 FROM drug_lots WHERE lower(product) = lower(%s) AND lot_key = %s AND source = %s AND lot_id <> %s AND office_id IS NOT DISTINCT FROM %s", (product, stock.key(lot), body.source, lot_id, old["office_id"])).fetchone():
        raise HTTPException(409, f"the same lot stands on the list that way already{' in ' + old['office'] if old['office'] else ''}: set the count of this one to 0 and count them there")
    conn.execute("UPDATE drug_lots SET expires_on = %s, source = %s, product = %s, lot = %s, lot_key = %s WHERE lot_id = %s", (body.expires_on, body.source, product, lot, stock.key(lot), lot_id))
    new = _one(conn, lot_id)
    for d in conn.execute("SELECT d.draw_id, d.treatment_id, d.encounter_id, d.eye, e.patient_id, e.date_of_service AS done_on, coalesce(t.drug, l.product) AS drug FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) "
                          "JOIN encounters e USING (encounter_id, clinic_id) LEFT JOIN treatments t USING (treatment_id) WHERE d.lot_id = %s AND d.status = 'given' AND t.removed_at IS NULL ORDER BY d.taken_at", (lot_id,)).fetchall():
        other = d["treatment_id"] is not None and stock.another(d["drug"], product)
        conn.execute("UPDATE drug_draws SET another = %s WHERE draw_id = %s AND another <> %s", (other, d["draw_id"], other))
        if old["expires_on"] >= d["done_on"] > body.expires_on or other and old["product"] != product:      # news, not what somebody was told already
            stock.in_date(conn, d, new)
        if d["treatment_id"] and (old["source"], old["product"]) != (body.source, product):
            t = conn.execute("SELECT * FROM treatments WHERE treatment_id = %s", (d["treatment_id"],)).fetchone()
            lot_known(conn, t)
            if body.source == "bought" != old["source"] and any(u["draw_id"] == d["draw_id"] and u["claim"].startswith("not billed") for u in stock.uses(conn, lot_id)):
                _task(conn, t["patient_id"], t["encounter_id"], "claim-review", f"The clinic paid for a drug that was not billed: {t['drug']}", t["eye"] if t["eye"] != "NA" else None, "biller",
                      detail=f"Lot {lot} stood in the stock as not paid for by the clinic; that was wrong. If the drug of {stock.day(t['done_on'])} should be billed, correct the claim.")
    return new


class Send(BaseModel):
    model_config = ConfigDict(extra="forbid")
    office_id: UUID
    count: int = Field(ge=1, le=500)
    shown: int                                   # as in Count


@app.post("/stock/{lot_id}/send")
def send(lot_id: UUID, body: Send, user=Depends(auth.require_role(*KEEPERS)), conn=conn_for):
    """Boxes go to another office: out of the one shelf and into the other in one step. The lot keeps the day it came, its last day and who paid."""
    to = offices.open_now(conn, body.office_id) or offices.gone()
    # every shelf of this lot is locked first and in one order: two offices may be sending it to each other
    conn.execute("SELECT 1 FROM drug_lots WHERE (lower(product), lot_key) = (SELECT lower(product), lot_key FROM drug_lots WHERE lot_id = %s) ORDER BY lot_id FOR UPDATE", (lot_id,))
    lot = _locked(conn, lot_id)
    if lot["office_id"] == to["office_id"]:
        raise HTTPException(422, f"lot {lot['lot']} is in {to['name']} already")
    if lot["left"] != body.shown or body.count > lot["left"]:
        raise HTTPException(409, f"the list says {lot['left']} by now: look at the shelf once more")
    there = "lower(product) = lower(%s) AND lot_key = %s AND source = %s AND office_id = %s"
    conn.execute("INSERT INTO drug_lots (product, lot, lot_key, expires_on, source, gtin, office_id, received_at) SELECT product, lot, lot_key, expires_on, source, gtin, %s, received_at FROM drug_lots WHERE lot_id = %s "
                 "ON CONFLICT (clinic_id, office_id, lower(product), lot_key, source) DO NOTHING", (to["office_id"], lot_id))
    new = conn.execute(f"SELECT lot_id, expires_on FROM drug_lots WHERE {there} FOR UPDATE", (lot["product"], lot["lot_key"], lot["source"], to["office_id"])).fetchone()
    if new["expires_on"] != lot["expires_on"]:
        raise HTTPException(409, f"lot {lot['lot']} ends on {stock.day(new['expires_on'])} in {to['name']} and on {stock.day(lot['expires_on'])} here: look at the box and correct the wrong one first")
    conn.execute("INSERT INTO drug_counts (lot_id, change, reason, other_lot_id) VALUES (%s, %s, %s, %s), (%s, %s, %s, %s)", (lot_id, -body.count, f"Sent to {to['name']}", new["lot_id"], new["lot_id"], body.count, f"Came from {lot['office']}", lot_id))
    return _one(conn, new["lot_id"])


class Draw(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lot_id: UUID
    eye: Literal["OD", "OS"]


@app.post("/encounters/{encounter_id}/draws", status_code=201)
def draw(encounter_id: UUID, body: Draw, user=Depends(auth.require_role(*KEEPERS)), conn=conn_for):
    """One dose is taken out for one eye. Whether it is given, and that it is this drug, the physician says at signing."""
    e = conn.execute("SELECT status, office_id FROM encounters WHERE encounter_id = %s FOR SHARE", (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "encounter not found")
    if e["status"] not in ("queued", "in-progress"):
        raise HTTPException(409, "this visit is closed: nothing can be taken out for it")
    lot = _locked(conn, body.lot_id)
    if e["office_id"] and lot["office_id"] and e["office_id"] != lot["office_id"]:
        raise HTTPException(409, f"lot {lot['lot']} is in {lot['office']}, this visit is in {offices.name(conn, e['office_id'])}: take one that lies here")
    if lot["expires_on"] < db.today(conn):
        raise HTTPException(409, f"lot {lot['lot']} could be used until {stock.day(lot['expires_on'])}: take another one")
    if conn.execute("SELECT 1 FROM drug_draws WHERE encounter_id = %s AND eye = %s AND lot_id = %s AND status = 'out'", (encounter_id, body.eye, body.lot_id)).fetchone():
        raise HTTPException(409, f"one of lot {lot['lot']} is out for the {EYE[body.eye]} already")
    return conn.execute("INSERT INTO drug_draws (encounter_id, eye, lot_id, status) VALUES (%s, %s, %s, 'out') RETURNING draw_id, encounter_id, eye, lot_id", (encounter_id, body.eye, body.lot_id)).fetchone()


class End(BaseModel):
    model_config = ConfigDict(extra="forbid")
    how: Literal["back", "wasted", "given"]


@app.post("/draws/{draw_id}/end")
def end(draw_id: UUID, body: End, user=Depends(auth.require_role(*KEEPERS)), conn=conn_for):
    """Back on the shelf, thrown away, or it was given although the closed visit does not say so: then the physician has to look at the note at once."""
    d = conn.execute("SELECT d.draw_id, d.encounter_id, d.eye, l.product, l.lot, l.expires_on, l.source, e.patient_id, e.status, e.date_of_service AS done_on FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) JOIN encounters e USING (encounter_id, clinic_id) "
                     "WHERE d.draw_id = %s AND d.status = 'out' FOR UPDATE OF d", (draw_id,)).fetchone()
    if not d:
        raise HTTPException(409, "this one is settled already")
    if body.how == "given":
        if d["status"] in ("queued", "in-progress"):
            raise HTTPException(409, "the visit is not signed yet: the physician says there what was given")
        _task(conn, d["patient_id"], d["encounter_id"], "clinical", f"Check the note: {d['product']} was given", d["eye"], "provider", urgent=True,
              detail=f"The technician says that {d['product']}, lot {d['lot']}, was given in the {EYE.get(d['eye'], 'eye')} at this visit. The closed visit does not say so. Add it to the note, or correct the eye or the drug.")
        stock.in_date(conn, {**d, "drug": d["product"]}, d)
    conn.execute("UPDATE drug_draws SET status = %s, ended_by = %s, ended_at = now() WHERE draw_id = %s", (body.how, user["sub"], draw_id))
    for t in conn.execute("SELECT * FROM treatments WHERE encounter_id = %s AND removed_at IS NULL AND drug IS NOT NULL ORDER BY recorded_at LIMIT 1", (d["encounter_id"],)).fetchall():
        lot_known(conn, t, f"{d['product']}, lot {d['lot']}, not paid for by the clinic" if body.how == "given" and d["source"] != "bought" else None)      # a free sample that was given, or went back: what the biller is asked changes with it
    return {"draw_id": draw_id, "status": body.how}


class Box(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lot_id: UUID | None                          # None: it came from none of the lots here


@app.post("/treatments/{treatment_id}/box")
def box(treatment_id: UUID, body: Box, user=Depends(auth.require_role(*KEEPERS)), conn=conn_for):
    """A signed injection of a drug we stock: which box was it?"""
    t = conn.execute("SELECT * FROM treatments WHERE treatment_id = %s AND removed_at IS NULL AND encounter_id IS NOT NULL FOR UPDATE", (treatment_id,)).fetchone()
    if not t or not t["drug"]:
        raise HTTPException(409, "this treatment is not on the chart any more, or its drug is not recorded yet")
    if conn.execute("SELECT 1 FROM drug_draws WHERE treatment_id = %s", (treatment_id,)).fetchone():
        raise HTTPException(409, "somebody has answered that already")
    lot = _locked(conn, body.lot_id) if body.lot_id else None
    if lot and not stock.may(t["drug"], lot["product"]):
        raise HTTPException(422, f"the chart says {t['drug']}: {lot['product']} is another drug. If the chart is wrong, tell the physician")
    if lot and not t["lot"] and not stock.another(t["drug"], lot["product"]):
        t = conn.execute("UPDATE treatments SET lot = %s, filled_by = %s, filled_at = now() WHERE treatment_id = %s RETURNING *", (lot["lot"], user["sub"], treatment_id)).fetchone()
    elif lot and t["lot"] and stock.key(t["lot"]) != lot["lot_key"]:
        _task(conn, t["patient_id"], t["encounter_id"], "clinical", f"Two lot numbers for one injection: {t['drug']}", t["eye"] if t["eye"] != "NA" else None, "provider",
              detail=f"The chart says lot {t['lot']}, the box that was used is lot {lot['lot']}. If the chart is wrong, take the treatment off with a reason and enter it again.")
    stock.boxed(conn, user, t, lot) if lot else stock.given(conn, user, t, None)
    lot_known(conn, t)                               # also when it was none of these: then the biller is not asked about our samples any more
    return t
