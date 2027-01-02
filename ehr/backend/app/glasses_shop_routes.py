"""The clinic's own glasses shop (app/glasses_shop.py has the rules; migration 085). For the front desk, the technicians and administrators; doctors see nothing of it.
GET /clinic/glasses-shop, PUT (administrator): switched on or not
GET /glasses-shop (all pairs), /glasses-shop/open (those somebody has to do something about), /patients/{id}/glasses
POST /encounters/{id}/glasses-orders, /glasses-orders/{id}/steps
GET, PUT /clinic/glasses-prices; POST /glasses-orders/{id}/price, /glasses-orders/{id}/payments (app/glasses_money.py, migration 088): recorded by hand, no card is charged and no vision insurer hears of it
GET /frames, POST /frames/receive, /frames/{id}/count, /frames/{id}/correct"""
import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid5

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from . import audit, auth, db, glasses, glasses_money, join_charts
from . import glasses_shop as shop
from .main import app, conn_for
from .payments import Money, _record, lock_sale
from .stock import day
from .textcheck import required_text, trim

SHOP = ("frontdesk", "technician", "admin")
shop_only = Depends(auth.require_role(*SHOP))
MIXED = "This chart may hold things of another person. Settle that first: glasses of somebody else could be made or given out."


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- switched on or not

def is_on(conn) -> bool:
    return conn.execute("SELECT glasses_shop FROM clinics WHERE clinic_id = current_clinic()").fetchone()["glasses_shop"]


def _on(conn) -> None:
    if not is_on(conn):
        raise HTTPException(409, "the glasses shop is switched off in Settings")


@app.get("/clinic/glasses-shop", dependencies=[shop_only])
def switch(conn=conn_for):
    return {"on": is_on(conn), "open": conn.execute("SELECT count(*) AS n FROM glasses_orders WHERE state IN ('lab', 'came', 'told')").fetchone()["n"]}


class Wants(Strict):
    on: bool


@app.put("/clinic/glasses-shop", dependencies=[Depends(auth.require_role("admin"))])
def set_switch(body: Wants, conn=conn_for):
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('glasses ' || current_clinic()))")
    now = switch(conn)
    if not body.on and now["open"]:                # nobody would follow them any more
        raise HTTPException(409, f"{now['open']} {'pair is' if now['open'] == 1 else 'pairs are'} still open. Finish or cancel them first, or nobody would follow them.")
    worn = [] if body.on or not now["on"] else orders(conn, f"({_NEWS}) OR ({_APART})", {}, news=True)
    if worn:
        raise HTTPException(409, f"order {worn[0]['number']} is not settled: {worn[0]['todo']['says']}")
    owed = None if body.on else conn.execute("SELECT o.number FROM glasses_bills b JOIN glasses_orders o USING (order_id) WHERE b.left_to_pay <> 0 ORDER BY o.number LIMIT 1").fetchone()
    if owed:
        raise HTTPException(409, f"the money of order {owed['number']} is not settled yet: take what is left to pay, or give back what is too much")
    c = conn.execute("UPDATE clinics SET glasses_shop = %s WHERE clinic_id = current_clinic() RETURNING clinic_id", (body.on,)).fetchone()
    audit.event(conn, "ADMIN", "clinics", c["clinic_id"], {"glasses_shop": body.on})
    return switch(conn)


# ---------------------------------------------------------------- what things cost

Price = Annotated[Decimal, Field(ge=0, le=9999, decimal_places=2)]


class Prices(Strict):
    """Empty: nobody has said. That is never 0."""
    prices: dict[Literal[*glasses_money.LENSES, *glasses_money.MATERIALS, *glasses_money.EXTRAS], Price]
    tax: Annotated[Decimal, Field(ge=0, le=25, decimal_places=3)] | None = None
    was: dict[str, str] | None = None                     # the list as it stood on the screen: what somebody else has entered since is never written over


def _listed(conn) -> dict:
    """{key: amount, "tax": percent}: what the clinic has entered."""
    return conn.execute("SELECT glasses_prices FROM clinics WHERE clinic_id = current_clinic()").fetchone()["glasses_prices"] or {}


@app.get("/clinic/glasses-prices", dependencies=[shop_only])
def prices(conn=conn_for):
    return _listed(conn)


@app.put("/clinic/glasses-prices", dependencies=[Depends(auth.require_role("admin"))])
def set_prices(body: Prices, conn=conn_for):
    """For orders from now on: what was agreed for a pair stays."""
    new = {k: glasses_money.text(glasses_money.cents(v)) for k, v in body.prices.items()} | ({"tax": f"{body.tax.normalize():f}"} if body.tax is not None else {})
    old = conn.execute("SELECT clinic_id, glasses_prices FROM clinics WHERE clinic_id = current_clinic() FOR UPDATE").fetchone()
    if body.was is not None and body.was != (old["glasses_prices"] or {}):
        raise HTTPException(409, "somebody has changed the prices meanwhile. Load the page again and look at them")
    conn.execute("UPDATE clinics SET glasses_prices = %s WHERE clinic_id = current_clinic()", (Jsonb(new) if new else None,))
    was = old["glasses_prices"] or {}
    audit.event(conn, "ADMIN", "clinics", old["clinic_id"], {"glasses_prices": {k: [was.get(k), new.get(k)] for k in {*was, *new} if was.get(k) != new.get(k)}})
    return new


class Item(Strict):
    what: required_text(2, 80)
    amount: Price


class Ask(Strict):
    """What a person adds to the price list for one pair, and the sum that stood on the screen."""
    typed: dict[Annotated[str, Field(max_length=20)], Price] = Field({}, max_length=12)          # lines the price list says nothing about
    items: list[Item] = Field([], max_length=8)
    discount: Price = Decimal(0)
    why: required_text(3, 120) | None = None
    plan: required_text(2, 80) | None = None
    plan_pays: Price = Decimal(0)
    pays: Annotated[Decimal, Field(ge=0, le=99_999, decimal_places=2)]


def _bill(conn, o: dict, was: dict | None, ask: Ask) -> dict:
    """The price of this pair, worked out here. Another sum than the one that was agreed on at the desk is never stored."""
    frame = next(iter(_frames(conn, o["frame_id"])), None) if o["frame_id"] else None
    listed = _listed(conn) | ({"frame": frame["price"]} if frame and frame["price"] is not None else {})
    try:
        b = glasses_money.price(glasses_money.parts(o["use"], o["material"], o["extras"], frame), listed, was, ask.model_dump() | {"items": [(i.what, i.amount) for i in ask.items]})
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if "missing" in b:
        raise HTTPException(422, f"no price yet for: {', '.join(b['missing'])}")
    if Decimal(b["pays"]) != ask.pays:
        raise HTTPException(409, f"the prices were changed meanwhile: it is ${b['pays']} now, not ${ask.pays}. Look at the price again")
    return b


# ---------------------------------------------------------------- the orders

_DOWN = "down AS (SELECT %s UNION SELECT r.order_id FROM glasses_orders r JOIN down ON r.instead_of = down.order_id)"          # an order and all that were made in its place
_ROWS = f"""SELECT o.*, e.patient_id, e.date_of_service, p.first_name, p.last_name, p.dob, p.phone, p.language, p.needs_interpreter, d.full_name AS doctor, x.expires_on, f.brand, f.model, f.colour, f.size,
    n.number AS replaced_by, n.state AS replaced_state, a.number AS apart, w.number AS in_way, w.worn AS in_way_worn, (SELECT r.number FROM glasses_orders r JOIN encounters v USING (encounter_id, clinic_id) WHERE r.order_id = o.instead_of AND v.patient_id = e.patient_id) AS instead_of_number, {shop.MAY} AS may, b.bill, b.paid, b.due AS bill_due, b.left_to_pay
  FROM glasses_orders o JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p USING (patient_id) JOIN prescriptions x USING (rx_id) LEFT JOIN users d ON d.user_id = x.written_by LEFT JOIN frames f ON f.frame_id = o.frame_id 
  LEFT JOIN LATERAL (SELECT * FROM glasses_bills g WHERE g.bill = coalesce(o.bill_id, o.order_id) AND g.patient_id = e.patient_id) b ON b.order_id = o.order_id
  LEFT JOIN LATERAL (WITH RECURSIVE {_DOWN % "o.order_id"} SELECT r.number, r.state FROM down JOIN glasses_orders r USING (order_id) JOIN encounters v USING (encounter_id, clinic_id) WHERE o.state IN ('picked', 'cancelled') AND r.order_id <> o.order_id AND r.state <> 'cancelled' AND v.patient_id = e.patient_id ORDER BY r.number LIMIT 1) n ON true
  LEFT JOIN LATERAL (WITH RECURSIVE {_DOWN % "o.order_id"} SELECT r.number FROM down JOIN glasses_orders r USING (order_id) JOIN encounters v USING (encounter_id, clinic_id) WHERE o.state = 'cancelled' AND r.state <> 'cancelled' AND v.patient_id <> e.patient_id ORDER BY r.number LIMIT 1) a ON true
  LEFT JOIN LATERAL (WITH RECURSIVE up AS (SELECT o.order_id, o.instead_of UNION SELECT r.order_id, r.instead_of FROM glasses_orders r JOIN up ON r.order_id = up.instead_of), {_DOWN % "order_id FROM up"}
    SELECT r.number, r.state NOT IN ('lab', 'came', 'told') AS worn FROM down JOIN glasses_orders r USING (order_id) JOIN encounters v USING (encounter_id, clinic_id) WHERE o.state = 'cancelled' AND r.order_id <> o.order_id AND v.patient_id = e.patient_id AND (r.state IN ('lab', 'came', 'told')
      OR coalesce(r.bill_id, r.order_id) = coalesce(o.bill_id, o.order_id) AND (r.state = 'picked' OR (SELECT s.kind FROM glasses_order_steps s WHERE s.order_id = r.order_id AND s.kind IN ('cancelled', 'returned') ORDER BY s.n DESC LIMIT 1) = 'returned')) ORDER BY r.number DESC LIMIT 1) w ON true"""
# b: the money, only at the order that carries the bill. n: the order that took its place, or the place of the one that did, and so on. One that was cancelled did not, nor does one that belongs to another patient since two charts were separated (a).
# w: why this cancelled order cannot come back: another pair is being made in its place, or this sale has had its pair already (one sale, one pair, one purse: two reviews of the money each found a way to have two).
_PICK = ("order_id", "number", "encounter_id", "rx_id", "patient_id", "first_name", "last_name", "dob", "phone", "language", "needs_interpreter", "doctor", "date_of_service", "expires_on", "use", "material", "extras", "frame_id", "own_frame", "note",
         "state", "due", "frame_back", "ordered_at", "instead_of", "instead_of_number", "replaced_by", "replaced_state", "apart")


def frame_name(r: dict) -> str:
    return " ".join(x for x in (r["brand"], r["model"], r["colour"], r["size"]) if x)


def orders(conn, where: str, args: dict, news: bool = False) -> list[dict]:
    """The newest first. where: over o (the order), e (its visit), x (its prescription). news: only those somebody has to do something about; only what is shown counts as looked at."""
    ids = [x["order_id"] for x in conn.execute(f"SELECT o.order_id FROM glasses_orders o JOIN encounters e USING (encounter_id, clinic_id) JOIN prescriptions x USING (rx_id) WHERE {where}", args).fetchall()]          # which ones first, then all about them: old orders cost nothing
    rows = conn.execute(f"{_ROWS} WHERE o.order_id = ANY(%s) ORDER BY o.ordered_at DESC, o.order_id", (ids,)).fetchall()
    steps: dict = {r["order_id"]: [] for r in rows}
    for s in conn.execute("SELECT s.order_id, s.n, s.kind, s.due, s.reason, s.facts, s.done_at, s.done_at::date AS day, u.full_name AS by FROM glasses_order_steps s LEFT JOIN users u ON u.user_id = s.done_by WHERE s.order_id = ANY(%s) ORDER BY s.n", (list(steps),)):
        steps[s["order_id"]].append(s)
    paid: dict = {}
    for y in conn.execute("SELECT coalesce(o.bill_id, o.order_id) AS bill, y.patient_id, y.payment_id, y.kind, y.amount, y.method, y.taken_at::date AS day, u.full_name AS by FROM patient_payments y JOIN glasses_orders o ON o.order_id = y.for_order LEFT JOIN users u ON u.user_id = y.taken_by "
                          "WHERE coalesce(o.bill_id, o.order_id) = ANY(%s) AND y.kind <> 'void' AND NOT EXISTS (SELECT 1 FROM patient_payments v WHERE v.voids = y.payment_id) ORDER BY y.taken_at", ([r["bill"] for r in rows if r["bill"]],)):
        paid.setdefault((y["bill"], y["patient_id"]), []).append({"payment_id": y["payment_id"], "kind": y["kind"], "amount": glasses_money.text(glasses_money.cents(abs(y["amount"]))), "method": y["method"], "day": y["day"], "by": y["by"]})
    today, out = db.today(conn), []
    for r in rows:
        at = shop.fold(steps[r["order_id"]])
        o = {**{k: r[k] for k in _PICK}, **{k: float(r[k]) if r[k] is not None else None for k in ("pd_od", "pd_os", "height_od", "height_os")}, "frame": frame_name(r) if r["frame_id"] else r["own_frame"],
             "in_way": r["in_way"] and (f"the patient has had order {r['in_way']} instead. Order anew for another pair" if r["in_way_worn"] else f"order {r['in_way']} is made in its place by now: cancel that one first"),
             "od": glasses.line(r["od"]), "os": glasses.line(r["os"]), "right": str(shop.made(r["od"], r["use"])), "left": str(shop.made(r["os"], r["use"])), "cells": [["Right eye (OD)", *glasses._cells(r["od"])], ["Left eye (OS)", *glasses._cells(r["os"])]],
             "since": at["last"]["day"], "steps": [{k: s[k] for k in ("n", "kind", "due", "reason", "facts", "done_at", "by")} for s in steps[r["order_id"]]], "can_go_back": at["live"] > 1 and not r["replaced_by"] and not r["in_way"],
             "came": at["came"] and at["came"]["facts"], "kept": {m: {"reason": s["reason"], "by": s["by"], "on": s["day"]} for m, s in at["kept"].items()},
             "changed": shop.changed(conn, r, today) if r["may"] and r["state"] != "cancelled" else None}
        # holds: this order carries the bill. left: still to pay; less than 0: to give back; None: no price yet
        o["money"] = {"holds": bool(r["bill"]), "price": at["price"] and at["price"]["facts"], **{k: None if r[x] is None else float(r[x]) for k, x in (("paid", "paid"), ("due", "bill_due"), ("left", "left_to_pay"))}, "payments": paid.get((r["bill"], r["patient_id"]), [])}
        o["over"] = {"returned": "returned", "cancelled": "cancelled"}.get(at["last"]["kind"])
        o["todo"] = shop.todo(o, today)
        if o["todo"] or not news:
            out.append(o)
    return audit.read(conn, "glasses_orders", out, "order_id")


# picked up long ago: only those whose prescription was written about since can still be news
_NEWS = "(o.state = 'picked' AND o.ordered_at > now() - interval '1 year' AND EXISTS (SELECT 1 FROM prescriptions r WHERE r.encounter_id = o.encounter_id AND r.kind = 'glasses' AND r.created_at > x.created_at))"

_APART = f"(o.state = 'cancelled' AND EXISTS (WITH RECURSIVE {_DOWN % 'o.order_id'} SELECT 1 FROM down JOIN glasses_orders r USING (order_id) JOIN encounters v USING (encounter_id, clinic_id) WHERE r.state <> 'cancelled' AND v.patient_id <> e.patient_id))"
_MONEY = "(o.state IN ('picked', 'cancelled') AND o.order_id IN (SELECT g.order_id FROM glasses_bills g WHERE g.left_to_pay <> 0))"          # over, but somebody still owes something


@app.get("/glasses-shop", dependencies=[shop_only])
def shop_page(order: UUID | None = None, conn=conn_for):
    """Every pair that is not picked up yet, and the 40 that were finished last. order: this one, too, however old it is."""
    if not is_on(conn):
        return {"on": False, "clinic": None, "today": db.today(conn), "open": [], "done": []}
    now = orders(conn, f"o.state IN ('lab', 'came', 'told') OR {_NEWS} OR {_APART} OR {_MONEY}", {})
    last = [x["order_id"] for x in conn.execute("SELECT o.order_id FROM glasses_orders o WHERE o.state IN ('picked', 'cancelled') AND NOT o.order_id = ANY(%s) ORDER BY o.order_id IS NOT DISTINCT FROM %s DESC, (SELECT max(s.done_at) FROM glasses_order_steps s WHERE s.order_id = o.order_id) DESC LIMIT 40",
                                                ([o["order_id"] for o in now if o["todo"] or o["money"]["left"]], order)).fetchall()]          # only these are worked out
    return {"on": True, "clinic": conn.execute("SELECT name, address_line, city, state, zip, phone FROM clinics WHERE clinic_id = current_clinic()").fetchone(), "today": db.today(conn), "prices": _listed(conn), "open": [o for o in now if o["state"] not in ("picked", "cancelled") or o["todo"] or o["money"]["left"]], "done": sorted(orders(conn, "o.order_id = ANY(%(last)s)", {"last": last}), key=lambda o: last.index(o["order_id"]))}


@app.get("/glasses-shop/open", dependencies=[shop_only])
def open_rows(conn=conn_for):
    """For the patient list: only the pairs somebody has to do something about now."""
    if not is_on(conn):
        return {"on": False, "rows": [], "open": 0}
    rows = orders(conn, f"(o.state IN ('came', 'told') OR o.state = 'lab' AND (o.due < %(today)s OR {shop.MAY})) OR {_NEWS} OR {_APART} OR {_MONEY}", {"today": db.today(conn)}, news=True)
    return {"on": True, "rows": rows, "open": switch(conn)["open"]}


def _rx(conn, patient_id) -> dict | None:
    """The prescription glasses would be ordered from: the newest one that stands, as on the page for the patient. None stands: the newest one, and `why` none can be ordered from it, in words."""
    visits = conn.execute("SELECT e.encounter_id, e.patient_id, e.date_of_service, e.signed_at FROM encounters e WHERE e.patient_id = %s AND e.status IN ('signed', 'billed') AND EXISTS (SELECT 1 FROM prescriptions r WHERE r.encounter_id = e.encounter_id AND r.kind = 'glasses') "
                     "ORDER BY e.date_of_service DESC, e.signed_at DESC LIMIT 8", (patient_id,)).fetchall()
    if not visits:
        return None
    all_ = [(e, glasses.of_visit(conn, e["encounter_id"])) for e in visits]
    e, row = next((x for x in all_ if not glasses.standing(conn, *x, db.today(conn))["state"]), all_[0])
    audit.read(conn, "prescriptions", [row], "rx_id")
    return {"encounter_id": e["encounter_id"], "rx_id": row["rx_id"], "on": e["date_of_service"], "until": row["expires_on"], **_stands(conn, e, row)}


def _stands(conn, e, row) -> dict:
    now = glasses.standing(conn, e, row, db.today(conn))
    if now["state"]:                                # numbers that must not be used stand nowhere
        return {"why": shop.SAYS.get(now["state"], "It expired on {on}.").format(on=now["on"] and day(now["on"])), "od": None, "os": None, "uses": []}
    return {"why": None, "od": glasses.line(row["od"]), "os": glasses.line(row["os"]), "uses": [u for u in shop.USES if not shop.impossible(row["od"], row["os"], u)]}


def _age(born: dt.date | None, on: dt.date) -> int | None:
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day)) if born else None


@app.get("/patients/{patient_id}/glasses", dependencies=[shop_only])
def of_patient(patient_id: UUID, user=Depends(auth.current_user), conn=conn_for):
    p = conn.execute("SELECT first_name, last_name, dob FROM patients WHERE patient_id = %s", (patient_id,)).fetchone()
    if not p:
        raise HTTPException(404, "patient not found")
    if not is_on(conn):
        return {"on": False}
    return {"on": True, **p, "prices": _listed(conn), "age": _age(p["dob"], db.today(conn)), "mixed": bool(join_charts.mixed_up(conn, patient_id, user["role"])), "rx": _rx(conn, patient_id), "orders": orders(conn, "e.patient_id = %(p)s", {"p": patient_id})}


def _half(v: Decimal | None) -> Decimal | None:
    if v is not None and v * 2 % 1:
        raise ValueError("measure in steps of half a millimetre")
    return v


class Order(Strict):
    rx_id: UUID                                         # the prescription whose numbers stood on the screen
    use: Literal["distance", "reading", "bifocal", "progressive"]
    material: Literal["plastic", "polycarbonate", "trivex", "high index"]
    extras: list[Literal["anti-reflective", "light-adaptive", "tinted", "polarized"]] = Field([], max_length=4)
    pd_od: Decimal = Field(ge=20, le=40)
    pd_os: Decimal = Field(ge=20, le=40)
    height_od: Decimal | None = Field(None, ge=8, le=40)
    height_os: Decimal | None = Field(None, ge=8, le=40)
    frame_id: UUID | None = None
    own_frame: required_text(2, 120) | None = None
    note: required_text(1, 300) | None = None
    due: dt.date
    instead_of: UUID | None = None                      # the order this one takes the place of
    instead_step: int | None = None                     # its newest step on the screen
    frame_back: bool = False                            # the frame of that one is on the shelf again
    looked: list[str] = Field([], max_length=12)        # the remarks that were read
    price: Ask | None = None                            # None: nobody has said one yet

    @model_validator(mode="after")
    def _whole(self):
        for v in (self.pd_od, self.pd_os, self.height_od, self.height_os):
            _half(v)
        if (self.frame_id is None) == (self.own_frame is None):
            raise ValueError("choose one of our frames, or say which frame it is")
        if self.use in ("bifocal", "progressive"):
            if self.height_od is None or self.height_os is None:
                raise ValueError(f"{self.use} lenses need the height for each eye")
        elif self.height_od is not None or self.height_os is not None:
            raise ValueError("a height belongs to bifocal and progressive lenses only")
        return self


def _step(conn, order_id, n: int, kind: str, due=None, reason=None, facts=None) -> None:
    conn.execute("INSERT INTO glasses_order_steps (order_id, n, kind, due, reason, facts) VALUES (%s, %s, %s, %s, %s, %s)", (order_id, n, kind, due, reason, Jsonb(facts or {})))
    at = shop.fold(conn.execute("SELECT kind, due, facts FROM glasses_order_steps WHERE order_id = %s ORDER BY n", (order_id,)).fetchall())
    conn.execute("UPDATE glasses_orders SET state = %s, due = %s, frame_back = %s WHERE order_id = %s", (at["state"], at["due"], at["frame_back"], order_id))


def _purse(conn, order_id, patient_id) -> Decimal:
    """What was paid for the sale this order belongs to, less what went back."""
    return conn.execute(f"SELECT coalesce(sum(y.amount), 0) AS n {_BOOK}", (patient_id, order_id)).fetchone()["n"]


_BOOK = "FROM patient_payments y JOIN glasses_orders b ON b.order_id = y.for_order WHERE y.patient_id = %s AND coalesce(b.bill_id, b.order_id) = (SELECT coalesce(bill_id, order_id) FROM glasses_orders WHERE order_id = %s)"


def _numbers(payment_id: UUID) -> list[UUID]:
    """The numbers of the rows one press may write."""
    return [payment_id, *(uuid5(payment_id, str(i)) for i in range(1, 20))]


def _give_back(conn, o: dict, payment_id, amount: Decimal, method: str, note: str) -> None:
    """Written at the order the money came in for, the newest first: when two joined charts are separated again, both belong to the same person. So one press may be two rows."""
    came = conn.execute(f"SELECT b.order_id, sum(y.amount) AS n {_BOOK} GROUP BY b.order_id, b.number HAVING sum(y.amount) > 0 ORDER BY b.number DESC LIMIT 20", (o["patient_id"], o["order_id"])).fetchall()
    for i, c in enumerate(came):
        part = min(amount, c["n"]) if i < len(came) - 1 else amount          # more than there is: the database refuses it
        if part:
            _record(conn, o["patient_id"], _numbers(payment_id)[i], "refund", -part, method, note, for_order=c["order_id"])
        amount -= part


def _locked(conn, order_id, step: int | None) -> dict:
    lock_sale(conn, order_id)
    o = orders(conn, "o.order_id = %(o)s", {"o": order_id})[0]
    if o["steps"][-1]["n"] != step:
        raise HTTPException(409, f"order {o['number']} was changed by {o['steps'][-1]['by'] or 'somebody'} meanwhile. Look at it again")
    return o


def _due(conn, d: dt.date) -> dt.date:
    today = db.today(conn)
    if not today <= d <= today + dt.timedelta(days=180):
        raise HTTPException(422, "the day they are expected lies in the past, or more than half a year ahead")
    return d


@app.post("/encounters/{encounter_id}/glasses-orders", status_code=201)
def order(encounter_id: UUID, body: Order, user=shop_only, conn=conn_for):
    """A new pair from the signed prescription of this visit. Nothing is sent: the sheet for the lab is printed."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('glasses ' || current_clinic()))")      # one after the other: the number, and "another one is open"
    _on(conn)
    e = conn.execute("SELECT e.encounter_id, e.patient_id, e.date_of_service, e.signed_at, e.status, p.dob FROM encounters e JOIN patients p USING (patient_id) WHERE e.encounter_id = %s", (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "encounter not found")
    if join_charts.mixed_up(conn, e["patient_id"], user["role"]):
        raise HTTPException(409, MIXED)
    row = glasses.of_visit(conn, encounter_id) if e["status"] in ("signed", "billed") else None
    if not row:
        raise HTTPException(409, "this visit has no signed glasses prescription")
    audit.read(conn, "prescriptions", [row], "rx_id")
    why = _stands(conn, e, row)["why"]
    if why:
        raise HTTPException(409, f"No glasses can be ordered from this prescription. {why}")
    if row["rx_id"] != body.rx_id:
        raise HTTPException(409, "the doctor has changed this prescription meanwhile. Look at the numbers again")
    wrong = shop.impossible(row["od"], row["os"], body.use)
    if wrong:
        raise HTTPException(422, wrong)
    due, old, frame = _due(conn, body.due), None, None
    if body.instead_of:
        old = _locked(conn, body.instead_of, body.instead_step)
        if old["patient_id"] != e["patient_id"]:
            raise HTTPException(409, f"order {old['number']} is on another patient's chart")
        if old["state"] == "cancelled" or old["replaced_by"]:
            raise HTTPException(409, f"order {old['number']} is over already, so nothing can take its place")
        if not body.price and old["state"] != "picked" and old["money"]["paid"]:          # it goes over, and would lie there without anybody hearing of it
            raise HTTPException(409, f"${old['money']['paid']:.2f} was paid for order {old['number']} and goes over to the new one: enter its price")
    if body.frame_id:
        conn.execute("SELECT 1 FROM frames WHERE frame_id = %s FOR UPDATE", (body.frame_id,))
        frame = next(iter(_frames(conn, body.frame_id)), None)
        if not frame:
            raise HTTPException(404, "this frame is not on the list")
    same = bool(old and old["frame_id"] and old["frame_id"] == body.frame_id and old["state"] != "picked")      # the frame goes over from the old order to the new one
    others = [r["number"] for r in conn.execute("SELECT o.number FROM glasses_orders o JOIN encounters v USING (encounter_id, clinic_id) WHERE v.patient_id = %s AND o.state IN ('lab', 'came', 'told') AND o.order_id IS DISTINCT FROM %s ORDER BY o.number", (e["patient_id"], body.instead_of))]
    lines = shop.look_again(row["od"], row["os"], body, _age(e["dob"], db.today(conn)), frame and frame["left"] + same, others)
    if [x for x in lines if x not in body.looked]:
        raise HTTPException(409, {"code": "look", "message": "Please read this again before it is ordered.", "lines": lines})
    number = conn.execute("SELECT coalesce(max(number), 1000) + 1 AS n FROM glasses_orders").fetchone()["n"]
    new = conn.execute("INSERT INTO glasses_orders (number, encounter_id, rx_id, od, os, use, material, extras, pd_od, pd_os, height_od, height_os, frame_id, own_frame, note, instead_of, due, bill_id) "
                       "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING order_id",
                       (number, encounter_id, row["rx_id"], Jsonb(row["od"]), Jsonb(row["os"]), body.use, body.material, sorted(set(body.extras)), body.pd_od, body.pd_os, body.height_od, body.height_os, body.frame_id, body.own_frame, body.note, body.instead_of, due,
                        conn.execute("SELECT coalesce(bill_id, order_id) AS b FROM glasses_orders WHERE order_id = %s", (old["order_id"],)).fetchone()["b"] if old and old["state"] != "picked" else None)).fetchone()          # what was paid for the old order goes over
    _step(conn, new["order_id"], 1, "lab", due=due)
    if body.price:
        _step(conn, new["order_id"], 2, "price", facts=_bill(conn, {"frame_id": body.frame_id, "use": body.use, "material": body.material, "extras": body.extras}, None, body.price))
    if old and old["state"] != "picked":                 # those that were picked up stay what they are: the patient has them
        _step(conn, old["order_id"], body.instead_step + 1, "cancelled", reason=f"Ordered anew as {number}", facts={"frame_back": bool(old["frame_id"]) and (same or body.frame_back)})
    return orders(conn, "o.order_id = %(o)s", {"o": new["order_id"]})[0]


class Step(Strict):
    step: int                                            # the newest step on the screen
    kind: Literal["later", "came", "again", "told", "picked", "kept", "cancelled", "returned", "back"]
    due: dt.date | None = None                           # later, again
    reason: required_text(3, 300) | None = None
    right: required_text(1, 80) | None = None             # came: what the lensmeter reads
    left: required_text(1, 80) | None = None
    unmeasured: bool = False                             # came: nobody could measure them
    frame_back: bool | None = None                       # cancelled, returned: is our frame on the shelf again?
    unpaid: str | None = Field(None, max_length=120)      # picked: what stood there about the money, and they go out all the same
    paid: Decimal | None = None                          # cancelled, returned, and something was paid: what stood on the screen,
    give_back: Annotated[Decimal, Field(ge=0, le=99_999, decimal_places=2)] | None = None          # what goes back of it (the rest the clinic keeps),
    method: Literal["cash", "card", "check", "other"] | None = None                                # and how; None: it will be given back later
    payment_id: UUID | None = None
    about: str | None = Field(None, max_length=250)       # kept: the change that stood on the screen


def _arrived(o: dict, row: dict, body: Step) -> dict:
    """What the lensmeter read, compared with the order. Lenses that differ are never filed as fine: sent back, or kept with a reason."""
    if body.unmeasured:
        if body.right or body.left:
            raise HTTPException(422, "either the two readings, or not measured")
        if not body.reason:
            raise HTTPException(422, "say why they were not measured")
        return {"measured": False}
    got = {}
    for k, typed in (("od", body.right), ("os", body.left)):
        if shop.lens(row[k]).balance:
            got[k] = shop.Lens(0.0, balance=True)
            continue
        if not typed:
            raise HTTPException(422, f"type what the lensmeter reads for the {shop.EYES[k]} lens")
        try:
            got[k] = shop.reading(typed)
        except ValueError as exc:
            raise HTTPException(422, f"{shop.EYES[k]} lens: {exc}") from None
    wrong = shop.compare(row["od"], row["os"], o["use"], got["od"], got["os"])
    never = bool(wrong) and shop.never(row["od"], row["os"], o["use"], got["od"], got["os"])
    if wrong and not body.reason:
        raise HTTPException(409, {"code": "differs", "message": "These are not the lenses that were ordered.", "lines": wrong, "never": never})
    if never:
        raise HTTPException(409, {"code": "differs", "message": "These lenses are too far from the order to be kept: send them back, or order anew.", "lines": wrong, "never": True})
    return {"measured": True, "right": str(got["od"]), "left": str(got["os"]), "wrong": wrong}


@app.post("/glasses-orders/{order_id}/steps")
def step(order_id: UUID, body: Step, user=shop_only, conn=conn_for):
    """One step of a pair. What was pressed on an old screen does nothing."""
    o = _locked(conn, order_id, body.step)
    row = conn.execute("SELECT od, os FROM glasses_orders WHERE order_id = %s", (order_id,)).fetchone()
    c, n, facts, due = o["changed"], body.step + 1, {}, None
    settled = not c or c["mark"] in o["kept"] and not c["firm"]
    if body.kind == "back":
        if not o["can_go_back"]:
            raise HTTPException(409, f"order {o['replaced_by']} took the place of this one" if o["replaced_by"] else o["in_way"] or "there is nothing to take back: cancel the order instead")
        if o["state"] == "cancelled" and not o["money"]["price"] and (had := _purse(conn, order_id, o["patient_id"])):          # what was paid for the sale would lie at a pair without a price
            raise HTTPException(409, f"this order has no price, and ${had:.2f} was paid for these glasses: order anew, with the price")
        _step(conn, order_id, n, "back", reason=body.reason)
        return orders(conn, "o.order_id = %(o)s", {"o": order_id})[0]
    if body.kind == "kept":
        t = o["todo"]
        if not t or not t["about"] or t["about"] != body.about:
            raise HTTPException(409, "this has changed once more meanwhile. Look at it again")
        if t["what"] == "changed" and c["firm"] and o["state"] != "picked":
            raise HTTPException(409, f"{c['says']} Only the doctor can say that these glasses are right: ask, then order anew or cancel")
        facts = {"about": t["about"], "says": t["says"]}
    elif o["replaced_by"] and body.kind != "returned":          # a pair that was made once more can come back all the same, with its money
        raise HTTPException(409, f"order {o['replaced_by']} took the place of this one")
    elif body.kind not in shop.NEXT[o["state"]]:
        raise HTTPException(409, f"this cannot be done with order {o['number']} now: it is {SAID[o['state']]}")
    if body.kind in ("kept", "again", "cancelled", "returned") and not body.reason:
        raise HTTPException(422, "say why, in a few words")
    if body.kind in ("again", "told", "picked"):          # nobody gets glasses, or has them made once more, from numbers that may be wrong
        if not settled:
            raise HTTPException(409, f"Stop: {c['says']} " + ("Order anew with the right numbers, or cancel." if c["firm"] else "Order anew, or say why these are right."))
        if join_charts.mixed_up(conn, o["patient_id"], user["role"]):
            raise HTTPException(409, MIXED)
    if body.kind in ("later", "again"):
        if not body.due:
            raise HTTPException(422, "on which day are they expected?")
        due = _due(conn, body.due)
    if body.kind == "came":
        facts = _arrived(o, row, body)
    if body.kind == "picked" and (why := _unpaid(conn, o)) and body.unpaid != why:
        raise HTTPException(409, {"code": "unpaid", "message": why})
    if body.kind in ("cancelled", "returned"):
        if o["frame_id"] and body.frame_back is None:
            raise HTTPException(422, "say whether our frame is on the shelf again")
        facts = {"frame_back": bool(o["frame_id"] and body.frame_back), **_given_back(o, body)}
    _step(conn, order_id, n, body.kind, due=due, reason=body.reason, facts=facts)
    if body.kind in ("cancelled", "returned") and body.give_back and body.method:
        if conn.execute("SELECT 1 FROM patient_payments WHERE payment_id = %s", (body.payment_id,)).fetchone():
            raise HTTPException(409, "this payment number is already used; reload the page")
        _give_back(conn, o, body.payment_id, body.give_back, body.method, f"Glasses order {o['number']} {body.kind}")
    return orders(conn, "o.order_id = %(o)s", {"o": order_id})[0]


def _unpaid(conn, o: dict) -> str | None:
    """Said once to whoever hands the glasses out. A clinic that has entered no prices hears nothing of it."""
    m = o["money"]
    return f"${m['left']:.2f} is left to pay." if (m["left"] or 0) > 0 else f"${-m['left']:.2f} goes back to the patient: too much was paid." if (m["left"] or 0) < 0 else "Nobody has entered a price for these glasses." if m["due"] is None and _listed(conn) else None


def _given_back(o: dict, body: Step) -> dict:
    """What the clinic keeps of the money of a pair that is cancelled or came back. Chosen by a person, never filled in."""
    paid = Decimal(str(o["money"]["paid"] or 0))
    if body.paid is None and not paid:
        return {"keeps": "0.00"}
    if body.paid != paid:
        raise HTTPException(409, f"${paid:.2f} was paid for these glasses by now. Say again what goes back")
    if body.give_back is None:
        raise HTTPException(422, "say how much goes back to the patient")
    if body.give_back > paid:
        raise HTTPException(422, f"only ${paid:.2f} was paid for these glasses")
    if body.give_back and body.method and not body.payment_id:
        raise HTTPException(422, "the payment needs its number")
    return {"keeps": glasses_money.text(glasses_money.cents(paid - body.give_back))}


class NewPrice(Ask):
    step: int


@app.post("/glasses-orders/{order_id}/price")
def set_price(order_id: UUID, body: NewPrice, user=shop_only, conn=conn_for):
    """The price, or another one. What was paid stays: the page then says what is left, or what goes back."""
    o = _locked(conn, order_id, body.step)
    if o["state"] == "cancelled" or not o["money"]["holds"]:
        raise HTTPException(409, f"order {o['number']} is over: it has no price any more")
    _step(conn, order_id, body.step + 1, "price", facts=_bill(conn, o, o["money"]["price"], body))
    return orders(conn, "o.order_id = %(o)s", {"o": order_id})[0]


class Paid(Strict):
    payment_id: UUID                                     # made by the page: pressed twice, it is one payment
    kind: Literal["payment", "refund"]
    amount: Decimal = Money
    method: Literal["cash", "card", "check", "other"]
    left: Decimal                                        # what was left to pay on the screen (less than 0: to give back)


@app.post("/glasses-orders/{order_id}/payments", status_code=201)
def pay(order_id: UUID, body: Paid, user=shop_only, conn=conn_for):
    """Recorded, not charged. Never more than is left to pay, and never more back than is too much: to give back more, change the price first."""
    lock_sale(conn, order_id)
    o = orders(conn, "o.order_id = %(o)s", {"o": order_id})[0]
    if not conn.execute("SELECT 1 FROM patient_payments WHERE payment_id = %s", (body.payment_id,)).fetchone():          # the same press again is answered by _record
        left = o["money"]["left"]
        if left is None:
            raise HTTPException(409, "enter the price first" if o["money"]["holds"] else f"order {o['replaced_by'] or o['apart'] or o['number']} carries the bill by now. Look at it again")
        left = Decimal(str(left))
        if left != body.left:
            raise HTTPException(409, f"{f'${left:.2f} is left to pay' if left > 0 else f'${-left:.2f} is to be given back' if left else 'nothing is left to pay'} by now: somebody has changed it meanwhile. Look again")
        if body.amount > (left if body.kind == "payment" else -left):
            raise HTTPException(422, f"only ${abs(left):.2f} is {'left to pay' if body.kind == 'payment' else 'too much'}" if (left > 0) == (body.kind == "payment") and left else "nothing is left to pay" if body.kind == "payment" else "nothing is to be given back: change the price first")
    elif body.kind == "refund":
        same = conn.execute("SELECT coalesce(sum(amount), 0) AS n FROM patient_payments WHERE payment_id = ANY(%s) AND kind = 'refund' AND method = %s AND patient_id = %s", (_numbers(body.payment_id), body.method, o["patient_id"])).fetchone()["n"]
        if same != -body.amount:
            raise HTTPException(409, "this payment number is already used; reload the page")
        return o
    if body.kind == "refund":
        _give_back(conn, o, body.payment_id, body.amount, body.method, f"Glasses order {o['number']}")
    else:
        _record(conn, o["patient_id"], body.payment_id, "payment", body.amount, body.method, f"Glasses order {o['number']}", for_order=order_id)
    return orders(conn, "o.order_id = %(o)s", {"o": order_id})[0]


SAID = {"lab": "at the lab", "came": "here and ready", "told": "here, and the patient was told", "picked": "picked up", "cancelled": "cancelled"}


# ---------------------------------------------------------------- frames

def _frames(conn, one=None) -> list[dict]:
    rows = conn.execute("SELECT f.frame_id, f.brand, f.model, f.colour, f.size, f.barcode, f.price, coalesce((SELECT sum(c.change) FROM frame_counts c WHERE c.frame_id = f.frame_id), 0)::int - (SELECT count(*) FROM glasses_orders o WHERE o.frame_id = f.frame_id AND NOT o.frame_back)::int AS left, "
                        "(SELECT count(*) FROM glasses_orders o WHERE o.frame_id = f.frame_id AND NOT o.frame_back)::int AS used FROM frames f WHERE %(f)s::uuid IS NULL OR f.frame_id = %(f)s ORDER BY lower(f.brand), lower(f.model), lower(f.colour), f.size, f.frame_id", {"f": one}).fetchall()
    return [{**r, "price": None if r["price"] is None else float(r["price"]), "name": frame_name(r)} for r in rows]


@app.get("/frames", dependencies=[shop_only])
def frames(conn=conn_for):
    return _frames(conn)


class Frame(Strict):
    brand: required_text(1, 60)
    model: required_text(1, 60)
    colour: Annotated[str, AfterValidator(trim)] = Field("", max_length=40)
    size: Annotated[str, AfterValidator(trim)] = Field("", max_length=20)
    barcode: required_text(3, 40) | None = None
    price: Decimal | None = Field(None, ge=0, le=9999, decimal_places=2)


class Receive(Frame):
    count: int = Field(ge=1, le=200)


def _free(conn, body: Frame, but=None) -> None:
    x = body.barcode and conn.execute("SELECT brand, model, colour, size FROM frames WHERE barcode = %s AND frame_id IS DISTINCT FROM %s", (body.barcode, but)).fetchone()
    if x:
        raise HTTPException(409, f"this barcode belongs to {frame_name(x)} on the list. Look at the frame again, or correct that one first")


def _named(conn, body: Frame) -> dict | None:
    return conn.execute("SELECT * FROM frames WHERE lower(brand) = lower(%s) AND lower(model) = lower(%s) AND lower(colour) = lower(%s) AND lower(size) = lower(%s) FOR UPDATE", (body.brand, body.model, body.colour, body.size)).fetchone()


@app.post("/frames/receive", status_code=201, dependencies=[shop_only])
def receive(body: Receive, conn=conn_for):
    """Frames that came. More of one that is on the list are added to it."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext('glasses ' || current_clinic()))")
    _on(conn)
    row = _named(conn, body)
    _free(conn, body, row and row["frame_id"])
    if row:
        if body.price is not None and row["price"] is not None and row["price"] != body.price:
            raise HTTPException(409, f"{frame_name(row)} costs ${row['price']} on the list, not ${body.price}. Correct the price there first, or leave it out here")
        if body.barcode and row["barcode"] and row["barcode"] != body.barcode:
            raise HTTPException(409, f"{frame_name(row)} has another barcode on the list. Look at colour and size again")
        conn.execute("UPDATE frames SET barcode = coalesce(barcode, %s), price = coalesce(price, %s) WHERE frame_id = %s", (body.barcode, body.price, row["frame_id"]))
    else:
        row = conn.execute("INSERT INTO frames (brand, model, colour, size, barcode, price) VALUES (%s, %s, %s, %s, %s, %s) RETURNING frame_id", (body.brand, body.model, body.colour, body.size, body.barcode, body.price)).fetchone()
    conn.execute("INSERT INTO frame_counts (frame_id, change) VALUES (%s, %s)", (row["frame_id"], body.count))
    return _frames(conn, row["frame_id"])[0]


def _frame(conn, frame_id) -> dict:
    if not conn.execute("SELECT 1 FROM frames WHERE frame_id = %s FOR UPDATE", (frame_id,)).fetchone():
        raise HTTPException(404, "this frame is not on the list")
    return _frames(conn, frame_id)[0]


class Count(Strict):
    left: int = Field(ge=0, le=1000)
    shown: int                                           # the number that stood on the screen
    reason: required_text(3, 200)


@app.post("/frames/{frame_id}/count", dependencies=[shop_only])
def count(frame_id: UUID, body: Count, conn=conn_for):
    now = _frame(conn, frame_id)["left"]
    if now != body.shown:
        raise HTTPException(409, f"the list says {now} by now, not {body.shown}: somebody has changed it meanwhile. Count once more")
    if now != body.left:
        conn.execute("INSERT INTO frame_counts (frame_id, change, reason) VALUES (%s, %s, %s)", (frame_id, body.left - now, body.reason))
    return _frames(conn, frame_id)[0]


class Correct(Frame):
    shown: Frame                                         # what stood on the screen


@app.post("/frames/{frame_id}/correct", dependencies=[shop_only])
def correct(frame_id: UUID, body: Correct, conn=conn_for):
    """Something was misread, or the price is another one now. Orders show the frame as it is named here."""
    now, was = _frame(conn, frame_id), body.shown
    if [now[k] for k in ("brand", "model", "colour", "size", "barcode", "price")] != [was.brand, was.model, was.colour, was.size, was.barcode, None if was.price is None else float(was.price)]:
        raise HTTPException(409, "somebody has corrected this frame meanwhile. Look at it again")
    _free(conn, body, frame_id)
    other = _named(conn, body)
    if other and other["frame_id"] != frame_id:
        raise HTTPException(409, "that frame stands on the list already: set the count of this one to 0 and count them there")
    conn.execute("UPDATE frames SET brand = %s, model = %s, colour = %s, size = %s, barcode = %s, price = %s WHERE frame_id = %s", (body.brand, body.model, body.colour, body.size, body.barcode, body.price, frame_id))
    return _frames(conn, frame_id)[0]
