"""The week at a glance, and the waiting list (migration 075). Nobody waits without a booking: whoever would like to come sooner says so when they are booked, and
the booking keeps it. When somebody cancels or moves, the database remembers the time they gave back (freed_times). Here that is put together: which of these
times are free now and for how long, and who waits. WHO IS OFFERED WHAT is worked out in web/lib/waiting.ts, for the real EHR and the demo alike. Nothing moves
by itself and nobody is messaged: the front desk calls, and one press gives the time.
A return visit is never offered before the day the doctor wanted it, an injection not within four weeks of the last one (`not_before`)."""
import datetime as dt
from uuid import UUID

from fastapi import Depends, HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict

from . import audit, auth, hours
from .main import FRONT, RETURN_OF, MoveIn, Sooner, app, conn_for, move_appointment

SINCE = "CASE WHEN %s THEN now() END, %s"      # sooner_since, sooner_note of a new booking
NOTICE = dt.timedelta(hours=2)                 # a time sooner than this is offered to nobody: they have to get here
INJECTIONS_APART = 28                          # days; ours, an eye doctor must confirm it. A return visit has the doctor's own day anyway


def wants(sooner: str | None) -> tuple[bool, str | None]:
    return sooner is not None, sooner or None


def mark(conn, appointment_id, sooner: str | None) -> dict | None:
    """On the waiting list, or off it. Whoever waits already keeps the place in the line."""
    on, note = wants(sooner)
    return conn.execute("UPDATE appointments SET sooner_since = CASE WHEN %s THEN coalesce(sooner_since, now()) END, sooner_note = %s, sooner_no = CASE WHEN %s THEN sooner_no ELSE '{}' END "
                        "WHERE appointment_id = %s AND status = 'scheduled' RETURNING *", (on, note, on, appointment_id)).fetchone()


def free(conn, known: dict, only: UUID | None = None) -> list[dict]:
    """The times that were given back and that nobody has taken since, with the minutes until the next booking, lunch or the end of the day (`room`)."""
    rows = conn.execute("SELECT f.freed_id, f.provider_id, f.starts_at, f.starts_at::timestamp AS at, f.starts_at::date AS day, u.full_name AS provider FROM freed_times f "
                        "JOIN users u ON u.user_id = f.provider_id AND u.role = 'provider' AND u.disabled_at IS NULL WHERE f.starts_at > now() + %s "
                        "AND f.freed_id = coalesce(%s, f.freed_id) ORDER BY f.starts_at, f.freed_id", (NOTICE, only)).fetchall()
    booked = conn.execute("SELECT provider_id, starts_at::timestamp AS at, minutes FROM appointments WHERE status IN ('scheduled', 'checked-in') AND starts_at::date = ANY(%s)",
                          (list({r["day"] for r in rows}),)).fetchall() if rows else []
    out = []
    for r in rows:
        at = r.pop("at")
        if hours.odd(known, at, r["provider_id"], 5)[1]:      # closed, away, lunch, or the clinic has other hours by now
            continue
        others = [(b["at"], b["at"] + dt.timedelta(minutes=b["minutes"] or hours.minutes(known, r["provider_id"]))) for b in booked if b["provider_id"] == r["provider_id"]]
        if any(a <= at < b for a, b in others):
            continue
        h = known["hours"] or hours.USUAL
        ends = [dt.datetime.combine(at.date(), dt.time.fromisoformat(t)) for t in (h["days"][at.isoweekday() % 7][1], *(h.get("lunch") or [])[:1])]
        out.append({**r, "room": int((min(x for x in [*ends, *(a for a, _ in others)] if x > at) - at).total_seconds() // 60)})
    return out


def line(conn, known: dict, only: UUID | None = None) -> list[dict]:
    """Whoever waits: until when (`starts_at`, `day` = their booking), not before which day, and on which other days they are here anyway."""
    rows = conn.execute(
        f"SELECT a.appointment_id, a.patient_id, a.provider_id, a.starts_at, a.starts_at::date AS day, a.reason, a.visit_type, a.minutes, a.sooner_since, a.sooner_note, a.sooner_no, {RETURN_OF}, "
        "p.first_name, p.last_name, p.dob, p.phone, p.language, p.needs_interpreter, u.full_name AS provider, "
        "(SELECT max(t.done_on) FROM treatments t WHERE t.patient_id = a.patient_id AND (t.code = '67028' OR t.name ILIKE '%%injection%%') AND t.removed_at IS NULL AND a.visit_type = 'injection') AS injected_on, "
        "ARRAY(SELECT DISTINCT x.starts_at::date FROM appointments x WHERE x.patient_id = a.patient_id AND x.appointment_id <> a.appointment_id AND x.status IN ('scheduled', 'checked-in')) AS other_days "
        "FROM appointments a JOIN patients p USING (patient_id, clinic_id) JOIN users u ON u.user_id = a.provider_id "
        "WHERE a.status = 'scheduled' AND a.sooner_since IS NOT NULL AND a.starts_at > now() AND a.appointment_id = coalesce(%s, a.appointment_id) ORDER BY a.sooner_since, a.appointment_id", (only,)).fetchall()
    for r in rows:
        last = r.pop("injected_on")      # the front desk's chart has no treatments: it hears the day, not why
        r["minutes"] = r["minutes"] or hours.minutes(known, r["provider_id"])
        r["not_before"] = max((d for d in (r["due_on"], last and last + dt.timedelta(days=INJECTIONS_APART)) if d), default=None)
        r["late"] = bool(r["late_after"]) and r["day"] > r["late_after"]      # the doctor wanted this visit before: they come first
    return rows


class SoonerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sooner: Sooner | None


class GiveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    appointment_id: UUID
    starts_at: AwareDatetime      # the booking as it stood on the screen


@app.get("/appointments/week")
def week(day: dt.date, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Every booking of the week (Sunday to Saturday, as the calendar on the wall) of this day: as much as a calendar needs."""
    first = day - dt.timedelta(days=day.isoweekday() % 7)
    rows = conn.execute("SELECT a.appointment_id, a.patient_id, a.provider_id, a.starts_at, a.minutes, a.visit_type, a.reason, a.status, a.sooner_since IS NOT NULL AS sooner, e.status AS visit_status, "
                        "p.first_name, p.last_name, u.full_name AS provider FROM appointments a JOIN patients p USING (patient_id, clinic_id) JOIN users u ON u.user_id = a.provider_id "
                        "LEFT JOIN encounters e ON e.encounter_id = a.encounter_id WHERE a.starts_at >= %s::date AND a.starts_at < %s::date ORDER BY a.starts_at, a.appointment_id",
                        (first, first + dt.timedelta(days=7))).fetchall()
    audit.read(conn, "patients", rows, "patient_id")
    return audit.read(conn, "appointments", rows, "appointment_id")


@app.get("/waiting")
def waiting_list(user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    known = hours.load(conn)
    rows = line(conn, known)
    audit.read(conn, "patients", rows, "patient_id")
    return {"free": free(conn, known) if rows else [], "waiting": audit.read(conn, "appointments", rows, "appointment_id")}


@app.post("/appointments/{appointment_id}/sooner")
def sooner(appointment_id: UUID, body: SoonerIn, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    a = mark(conn, appointment_id, body.sooner)
    if not a:
        raise HTTPException(404, "not an open appointment")
    return a


@app.post("/freed-times/{freed_id}/give")
def give(freed_id: UUID, body: GiveIn, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """The patient was called and comes at the freed time. Two desks on the phone with two patients: the second one hears that it is taken."""
    conn.execute("SELECT 1 FROM freed_times WHERE freed_id = %s FOR UPDATE", (freed_id,))
    known = hours.load(conn)
    spot, who = next(iter(free(conn, known, freed_id)), None), next(iter(line(conn, known, body.appointment_id)), None)
    if not who or who["starts_at"] != body.starts_at:
        raise HTTPException(409, "this booking was changed meanwhile: nothing was moved. Look at the list again")
    if not spot or spot["room"] < who["minutes"]:
        raise HTTPException(409, "this time is taken by now: nothing was moved")
    if who["not_before"] and spot["day"] < who["not_before"]:
        raise HTTPException(409, f"this visit is not wanted before {who['not_before']:%b %-d}: nothing was moved")
    return move_appointment(body.appointment_id, MoveIn(starts_at=spot["starts_at"], provider_id=spot["provider_id"], sooner=None), user, conn)


@app.post("/freed-times/{freed_id}/no")
def declined(freed_id: UUID, body: GiveIn, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """They were asked and did not want this time: the next one in the line is offered it. They go on waiting for another."""
    a = conn.execute("UPDATE appointments SET sooner_no = ARRAY(SELECT DISTINCT unnest(sooner_no || %s::uuid)) WHERE appointment_id = %s AND sooner_since IS NOT NULL "
                     "AND status = 'scheduled' AND EXISTS (SELECT 1 FROM freed_times WHERE freed_id = %s) RETURNING *", (freed_id, body.appointment_id, freed_id)).fetchone()
    if not a:
        raise HTTPException(404, "not on the waiting list any more")
    return a
