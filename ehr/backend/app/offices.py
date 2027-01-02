"""One practice with several offices (migration 090). What belongs to an office: a booking, a visit, a freed time, a box of drugs, a closed day, its opening hours. A patient has ONE chart across all of them.

A clinic with one office has no row here, and nobody there sees anything of this. The office of a booking is the one that was said, else where the doctor is on that weekday by the plan;
it is never guessed: with several offices and nobody who says it, the server refuses (hours.at_office), and the database once more (trigger needs_office).

A PATIENT SENT TO THE WRONG OFFICE, A DRUG TAKEN OUT OF THE WRONG REFRIGERATOR, AND A PATIENT NOBODY SEES BECAUSE THEY STAND UNDER ANOTHER OFFICE ARE THE FAULTS THAT HARM. So a list may be narrowed to one
office on the screen, but no list of the server leaves anybody out by office, and calls, tasks and messages belong to none.
GET/POST /clinic/offices, POST /encounters/{id}/office, PATCH /clinic/offices/{id}, PUT .../hours, POST .../close, PUT /clinic/offices/plan/{provider_id}"""
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import audit, auth, hours
from .main import app, conn_for
from .summary import Details
from .textcheck import required_text

COLUMNS = "office_id, name, address_line, city, state, zip, phone, hours"


class Office(Details):
    name: required_text(1, 40) = None


class NewOffice(Office):
    name: required_text(1, 40)
    present: required_text(1, 40) | None = None      # with the second office the one that was there so far needs a name, too


def open_now(conn, office_id) -> dict | None:
    return conn.execute(f"SELECT {COLUMNS} FROM offices WHERE office_id = %s AND closed_at IS NULL", (office_id,)).fetchone() if office_id else None


def gone():
    raise HTTPException(409, "this office is not on the list any more: load the page again")


def name(conn, office_id) -> str | None:
    return (conn.execute("SELECT name FROM offices WHERE office_id = %s", (office_id,)).fetchone() or {}).get("name")


def _clinic(conn) -> dict:
    """One change of the offices at a time, and no booking, visit or box slips in meanwhile."""
    return conn.execute("SELECT clinic_id, name, address_line, city, state, zip, phone, hours, office_plan FROM clinics WHERE clinic_id = current_clinic() FOR UPDATE").fetchone()


def hold(conn):
    """No office is added or closed until this booking or visit has been moved. Before any other lock."""
    conn.execute("SELECT 1 FROM clinics WHERE clinic_id = current_clinic() FOR KEY SHARE")


def _list(conn) -> dict:
    return {"offices": conn.execute(f"SELECT {COLUMNS} FROM offices WHERE closed_at IS NULL ORDER BY created_at, name").fetchall(),
            "plan": conn.execute("SELECT office_plan FROM clinics WHERE clinic_id = current_clinic()").fetchone()["office_plan"]}


def _mine(conn, office_id) -> dict:
    return open_now(conn, office_id) or gone()


def _free_name(conn, new: str, but=None):
    if conn.execute("SELECT 1 FROM offices WHERE lower(name) = lower(%s) AND closed_at IS NULL AND office_id IS DISTINCT FROM %s", (new, but)).fetchone():
        raise HTTPException(409, f"there is an office called {new} already")


@app.get("/clinic/offices", dependencies=[Depends(auth.current_user)])
def get_offices(conn=conn_for):
    return _list(conn)


@app.post("/clinic/offices", status_code=201, dependencies=[Depends(auth.require_role("admin"))])
def add_office(body: NewOffice, conn=conn_for):
    clinic = _clinic(conn)
    if not conn.execute("SELECT 1 FROM offices WHERE closed_at IS NULL").fetchone():
        if not body.present:
            raise HTTPException(422, "give the office you have so far a name as well, so that everybody can tell them apart")
        _add(conn, {**{k: clinic[k] for k in ("address_line", "city", "state", "zip", "phone")}, "name": body.present})
    _free_name(conn, body.name)
    # whatever has no office yet is where everything was so far. Visits that are over stay as they are: nobody has to go there any more
    first = conn.execute("SELECT office_id, count(*) OVER () AS n FROM offices WHERE closed_at IS NULL ORDER BY created_at, name LIMIT 1").fetchone()
    if first["n"] == 1:
        for table, which in (("appointments", "status IN ('scheduled', 'checked-in')"), ("encounters", "status IN ('queued', 'in-progress')"), ("freed_times", "starts_at > now()"), ("drug_lots", "true")):
            conn.execute(f"UPDATE {table} SET office_id = %s WHERE office_id IS NULL AND {which}", (first["office_id"],))
    _add(conn, body.model_dump(exclude={"present"}))
    return _list(conn)


def _add(conn, o: dict):
    conn.execute("INSERT INTO offices (name, address_line, city, state, zip, phone) VALUES (%(name)s, %(address_line)s, %(city)s, %(state)s, %(zip)s, %(phone)s)", o)


@app.patch("/clinic/offices/{office_id}", dependencies=[Depends(auth.require_role("admin"))])
def set_office(office_id: UUID, body: Office, conn=conn_for):
    _clinic(conn)
    _mine(conn, office_id)
    if not (new := body.model_dump(exclude_unset=True)):
        raise HTTPException(422, "nothing was changed")
    if "name" in new:
        _free_name(conn, new["name"], office_id)
    conn.execute(f"UPDATE offices SET {', '.join(f'{k} = %({k})s' for k in new)} WHERE office_id = %(id)s", {**new, "id": office_id})      # the names are the model's own
    return _list(conn)


class OfficeHours(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: Annotated[list[hours.Span | None], Field(min_length=7, max_length=7)]
    lunch: hours.Span | None = None


class OfficeHoursIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hours: OfficeHours | None      # None: the clinic's hours count here, too
    was: dict | None               # what stood on the screen


@app.put("/clinic/offices/{office_id}/hours", dependencies=[Depends(auth.require_role("admin"))])
def set_office_hours(office_id: UUID, body: OfficeHoursIn, conn=conn_for):
    clinic, o = _clinic(conn), _mine(conn, office_id)
    if o["hours"] != body.was:
        raise HTTPException(409, "somebody else has changed these hours meanwhile: load the page again")
    new = body.hours and body.hours.model_dump(mode="json")
    if new:
        try:      # the lengths of visits are the clinic's: they have to fit here, too
            hours.Hours(**{**{k: v for k, v in (clinic["hours"] or {}).items() if k in ("minutes", "types")}, **new})
        except ValidationError as x:
            raise HTTPException(422, x.errors()[0]["msg"].removeprefix("Value error, ")) from None
    conn.execute("UPDATE offices SET hours = %s WHERE office_id = %s", (new and Jsonb(new), office_id))
    return _list(conn)


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: Annotated[list[UUID | None], Field(min_length=7, max_length=7)] | None      # Sunday first, None: sees nobody that day. No days at all: no plan, the office is asked with every booking
    was: list[UUID | None] | None


@app.put("/clinic/offices/plan/{provider_id}", dependencies=[Depends(auth.require_role("admin"))])
def set_plan(provider_id: UUID, body: Plan, conn=conn_for):
    clinic, pid = _clinic(conn), str(provider_id)
    if not conn.execute("SELECT 1 FROM users WHERE user_id = %s AND role = 'provider'", (provider_id,)).fetchone():
        raise HTTPException(404, "doctor not found")
    old = clinic["office_plan"].get(pid)
    if old != (body.was and [x and str(x) for x in body.was]):
        raise HTTPException(409, "somebody else has changed this plan meanwhile: load the page again")
    if body.days and not any(body.days):
        raise HTTPException(422, "a doctor who sees nobody on any day: leave the plan empty instead")
    for x in {x for x in body.days or [] if x}:
        _mine(conn, x)
    plan = {**{k: v for k, v in clinic["office_plan"].items() if k != pid}, **({pid: [x and str(x) for x in body.days]} if body.days else {})}
    conn.execute("UPDATE clinics SET office_plan = %s WHERE clinic_id = current_clinic()", (Jsonb(plan),))
    audit.event(conn, "ADMIN", "clinics", clinic["clinic_id"], {"office_plan": {"provider_id": pid, "was": old, "now": plan.get(pid)}})
    return _list(conn)


@app.post("/clinic/offices/{office_id}/close")
def close_office(office_id: UUID, user=Depends(auth.require_role("admin")), conn=conn_for):
    """Given up for good. Not while anybody is still booked or sitting there, or drugs lie there: they would be out of everybody's sight."""
    clinic, o = _clinic(conn), _mine(conn, office_id)
    n = conn.execute("SELECT (SELECT count(*) FROM appointments WHERE office_id = %(o)s AND status = 'scheduled' AND starts_at::date >= current_date) AS booked, "
                     "(SELECT count(*) FROM encounters WHERE office_id = %(o)s AND status IN ('queued', 'in-progress')) AS open, "
                     "(SELECT count(*) FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) WHERE l.office_id = %(o)s AND d.status = 'out') AS out", {"o": office_id}).fetchone()
    from . import stock
    left = sum(max(r["left"], 0) for r in stock.lots(conn) if r["office_id"] == office_id)
    still = [f"{n['booked']} booked visit{'s' * (n['booked'] > 1)}" if n["booked"] else "", f"{n['open']} visit{'s' * (n['open'] > 1)} without a signature" if n["open"] else "", f"{left} dose{'s' * (left > 1)} in the drug stock" if left else "",
             f"{n['out']} dose{'s' * (n['out'] > 1)} taken out, and nobody has said what became of {'them' if n['out'] > 1 else 'it'}" if n["out"] else ""]
    if any(still):
        raise HTTPException(409, f"{o['name']} still has {' and '.join(x for x in still if x)}. Settle that or move it to another office first")
    conn.execute("UPDATE offices SET closed_at = clock_timestamp(), closed_by = %s WHERE office_id = %s", (user["sub"], office_id))
    plan = {k: [None if x == str(office_id) else x for x in v] for k, v in clinic["office_plan"].items()}
    conn.execute("UPDATE clinics SET office_plan = %s WHERE clinic_id = current_clinic()", (Jsonb({k: v for k, v in plan.items() if any(v)}),))      # a doctor who was nowhere else has no plan now, and not one that says "sees nobody"
    return _list(conn)


def taken_out(conn, encounter_id, office_id) -> dict | None:
    """A dose that is out for this visit and came from another office than this one."""
    return conn.execute("SELECT l.product, l.lot FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) WHERE d.encounter_id = %s AND d.status = 'out' AND l.office_id IS DISTINCT FROM %s", (encounter_id, office_id)).fetchone()


class Elsewhere(BaseModel):
    model_config = ConfigDict(extra="forbid")
    office_id: UUID
    was: UUID | None      # what stood on the screen


@app.post("/encounters/{encounter_id}/office")
def visit_is_at(encounter_id: UUID, body: Elsewhere, user=Depends(auth.require_role("frontdesk", "technician", "provider", "admin")), conn=conn_for):
    """The patient sits in another office than the one the visit was opened for. Nothing but the place changes: the doctor, the chart and the booking's time stay."""
    hold(conn)
    e = conn.execute("SELECT status, office_id FROM encounters WHERE encounter_id = %s FOR UPDATE", (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "encounter not found")
    to = open_now(conn, body.office_id) or gone()
    if e["status"] not in ("queued", "in-progress"):
        raise HTTPException(409, "this visit is closed: where it was does not change any more")
    if e["office_id"] != body.was:
        raise HTTPException(409, f"this visit is at {name(conn, e['office_id'])} by now: nothing was changed")
    if out := taken_out(conn, encounter_id, to["office_id"]):
        raise HTTPException(409, f"{out['product']}, lot {out['lot']}, was taken out for this visit in the other office: put it back first")
    conn.execute("UPDATE encounters SET office_id = %s WHERE encounter_id = %s", (to["office_id"], encounter_id))
    conn.execute("UPDATE appointments SET office_id = %s WHERE encounter_id = %s", (to["office_id"], encounter_id))
    return {"office_id": to["office_id"], "office": to["name"]}
