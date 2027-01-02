"""The week at a glance, and the waiting list (migration 075). Nobody waits without a booking: whoever would like to come sooner says so when they are booked, and
the booking keeps it. When somebody cancels or moves, the database remembers the time they gave back (freed_times). Here that is put together: which of these
times are free now and for how long, and who waits. WHO IS OFFERED WHAT is worked out in web/lib/waiting.ts, for the real EHR and the demo alike. Nothing moves
by itself and nobody is messaged: the front desk calls, and one press gives the time.
A return visit is never offered before the day the doctor wanted it (`not_before`; also when it was booked without the follow-up it is for), and nobody whose eye gets injections within
four weeks of another one, given or only booked (`not_before`, `other_days`): a kind that was never said, or is wrong, must not open that door. Only a complaint does."""
import datetime as dt
import re
from uuid import UUID

from fastapi import Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict

from . import audit, auth, call_words, hours
from .main import FRONT, RETURN_OF, MoveIn, Sooner, app, conn_for, move_appointment

SINCE = "CASE WHEN %s THEN now() END, %s"      # sooner_since, sooner_note of a new booking
NOTICE = dt.timedelta(hours=2)                 # a time sooner than this is offered to nobody: they have to get here
INJECTIONS_APART = 28                          # days; ours, an eye doctor must confirm it. A return visit has the doctor's own day anyway
# an injection into the eye, in the reason of a booking or the name of a treatment (the same names as in web/lib/visitTypes.ts)
SHOT = (r"\y(injections?|injected|inj|shots?|ivt|intravitreal|implant|anti-?vegf|eylea|avastin|lucentis|vabysmo|beovu|byooviz|cimerli|pavblu|susvimo|syfovre|izervay|ozurdex|iluvien|yutiq|triesence|"
        r"aflibercept|bevacizumab|ranibizumab|faricimab|brolucizumab|pegcetacoplan|avacincaptad|dexamethasone|fluocinolone|triamcinolone)\y")
_SHOT = re.compile(SHOT.replace(r"\y", r"\b"), re.I)
OTHER_KINDS = ("glasses", "testing", "laser")  # surely no injection, when the reason names none


def wants(sooner: str | None) -> tuple[bool, str | None]:
    return sooner is not None, sooner or None


def mark(conn, appointment_id, sooner: str | None) -> dict | None:
    """On the waiting list, or off it. Whoever waits already keeps the place in the line."""
    on, note = wants(sooner)
    return conn.execute("UPDATE appointments SET sooner_since = CASE WHEN %s THEN coalesce(sooner_since, now()) END, sooner_note = %s, sooner_no = CASE WHEN %s THEN sooner_no ELSE '{}' END "
                        "WHERE appointment_id = %s AND status = 'scheduled' RETURNING *", (on, note, on, appointment_id)).fetchone()


def free(conn, known: dict, only: UUID | None = None) -> list[dict]:
    """The times that were given back and that nobody has taken since, with the minutes until the next booking, lunch or the end of the day (`room`)."""
    rows = conn.execute("SELECT f.freed_id, f.provider_id, f.office_id, f.starts_at, f.starts_at::timestamp AS at, f.starts_at::date AS day, u.full_name AS provider FROM freed_times f "
                        "JOIN users u ON u.user_id = f.provider_id AND u.role = 'provider' AND u.disabled_at IS NULL WHERE f.starts_at > now() + %s "
                        "AND f.freed_id = coalesce(%s, f.freed_id) ORDER BY f.starts_at, f.freed_id", (NOTICE, only)).fetchall()
    booked = conn.execute("SELECT provider_id, starts_at::timestamp AS at, minutes FROM appointments WHERE status IN ('scheduled', 'checked-in') AND starts_at::date = ANY(%s)",
                          (list({r["day"] for r in rows}),)).fetchall() if rows else []
    out = []
    for r in rows:
        at = r.pop("at")
        if (hours.several(known) or r["office_id"]) and not hours.office(known, r["office_id"]) or hours.odd(known, at, r["provider_id"], 5, r["office_id"])[1]:      # closed, away, lunch, at another office that day, or the clinic has other hours by now
            continue
        others = [(b["at"], b["at"] + dt.timedelta(minutes=b["minutes"] or hours.minutes(known, r["provider_id"]))) for b in booked if b["provider_id"] == r["provider_id"]]
        if any(a <= at < b for a, b in others):
            continue
        h = hours.here(known, r["provider_id"], at.date(), r["office_id"]) or hours.USUAL
        ends = [dt.datetime.combine(at.date(), dt.time.fromisoformat(t)) for t in (h["days"][at.isoweekday() % 7][1], *(h.get("lunch") or [])[:1])]
        out.append({**r, "office": (hours.office(known, r["office_id"]) or {}).get("name") if hours.several(known) else None, "room": int((min(x for x in [*ends, *(a for a, _ in others)] if x > at) - at).total_seconds() // 60)})
    return out


def line(conn, known: dict, only: UUID | None = None) -> list[dict]:
    """Whoever waits: until when (`starts_at`, `day` = their booking), not before which day, and on which other days not (they are here anyway, or too near another injection)."""
    rows = conn.execute(
        f"SELECT a.appointment_id, a.patient_id, a.provider_id, a.office_id, a.starts_at, a.starts_at::date AS day, a.reason, a.visit_type, a.sooner_since, a.sooner_note, a.sooner_no, {RETURN_OF}, "
        "p.first_name, p.last_name, p.dob, p.phone, p.language, p.needs_interpreter, u.full_name AS provider, "
        "(SELECT max(t.done_on) FROM treatments t WHERE t.patient_id = a.patient_id AND t.removed_at IS NULL AND (t.code = '67028' OR concat_ws(' ', t.name, t.drug) ~* %s)) AS injected_on, "
        # booked without the follow-up it is for ("+ Book"): the doctor's day counts all the same
        "(SELECT max(r.due_on) FROM recalls r WHERE r.patient_id = a.patient_id AND r.encounter_id IS NOT NULL AND r.status = 'due' AND a.recall_id IS DISTINCT FROM r.recall_id AND r.due_on <= a.starts_at::date) AS wanted_on, "
        "(SELECT coalesce(json_agg(json_build_object('day', x.starts_at::date, 'kind', x.visit_type, 'reason', x.reason)), '[]') FROM appointments x WHERE x.patient_id = a.patient_id "
        "AND x.appointment_id <> a.appointment_id AND x.status IN ('scheduled', 'checked-in') AND x.starts_at::date >= current_date) AS others "
        "FROM appointments a JOIN patients p USING (patient_id, clinic_id) JOIN users u ON u.user_id = a.provider_id "
        "WHERE a.status = 'scheduled' AND a.sooner_since IS NOT NULL AND a.starts_at > now() AND a.appointment_id = coalesce(%s, a.appointment_id) ORDER BY a.sooner_since, a.appointment_id", (SHOT, only)).fetchall()
    for r in rows:
        last, wanted, others, apart = r.pop("injected_on"), r.pop("wanted_on"), r.pop("others"), dt.timedelta(days=INJECTIONS_APART)      # the front desk's chart has no treatments: it hears the day, not why
        r["minutes"] = hours.length(known, r["provider_id"], r["visit_type"]) or hours.minutes(known, r["provider_id"])      # as long as it will be booked there, not as it once was
        days = {dt.date.fromisoformat(x["day"]) for x in others}
        if r["visit_type"] != "injection" and call_words.worrying(r["reason"], True, True):      # something is wrong with the eye, and it is no injection: nothing but the day of their own follow-up holds them back
            last = wanted = None
        elif r["visit_type"] not in OTHER_KINDS or _SHOT.search(r["reason"] or ""):
            shots = {dt.date.fromisoformat(x["day"]) for x in others if x["kind"] == "injection" or _SHOT.search(x["reason"] or "")}
            days |= {d + dt.timedelta(days=n) for d in shots for n in range(1 - INJECTIONS_APART, INJECTIONS_APART)}
        else:
            last = None
        r["not_before"] = max((d for d in (r["due_on"], wanted, last and last + apart) if d), default=None)
        r["other_days"] = sorted(days)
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
def week(day: dt.date = Query(ge=dt.date(2000, 1, 1), le=dt.date(2100, 1, 1)), user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Every booking of the week (Sunday to Saturday, as the calendar on the wall) of this day: as much as a calendar needs, and the form to move one that is dragged."""
    first = day - dt.timedelta(days=day.isoweekday() % 7)
    rows = conn.execute(f"SELECT a.appointment_id, a.patient_id, a.provider_id, a.office_id, a.starts_at, a.minutes, a.visit_type, a.reason, a.status, a.confirmed_at, a.sooner_since, a.sooner_note, a.recall_id, {RETURN_OF}, e.status AS visit_status, "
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
    conn.execute("SELECT 1 FROM patients WHERE patient_id = (SELECT patient_id FROM appointments WHERE appointment_id = %s) FOR NO KEY UPDATE", (body.appointment_id,))      # as move_appointment: the patient first
    hours.one_by_one(conn, (conn.execute("SELECT provider_id FROM freed_times WHERE freed_id = %s", (freed_id,)).fetchone() or {}).get("provider_id"))
    known = hours.load(conn)
    spot, who = next(iter(free(conn, known, freed_id)), None), next(iter(line(conn, known, body.appointment_id)), None)
    if not who or who["starts_at"] != body.starts_at:
        raise HTTPException(409, "this booking was changed meanwhile: nothing was moved. Look at the list again")
    if not spot or spot["room"] < who["minutes"]:
        raise HTTPException(409, "this time is taken by now: nothing was moved")
    if who["not_before"] and spot["day"] < who["not_before"]:
        raise HTTPException(409, f"this visit is not wanted before {who['not_before']:%b %-d}: nothing was moved")
    # the same rules as web/lib/waiting.ts `suits`: the list may be half a minute old
    if spot["provider_id"] != who["provider_id"] or spot["office_id"] != who["office_id"] or spot["day"] >= who["day"] or spot["day"] in who["other_days"] or freed_id in who["sooner_no"]:
        raise HTTPException(409, "this time does not suit this patient any more, another booking was made or changed meanwhile: nothing was moved. Look at the list again")
    return move_appointment(body.appointment_id, MoveIn(starts_at=spot["starts_at"], provider_id=spot["provider_id"], office_id=spot["office_id"], sooner=None), user, conn)


@app.post("/freed-times/{freed_id}/no")
def declined(freed_id: UUID, body: GiveIn, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """They were asked and did not want this time: the next one in the line is offered it. They go on waiting for another."""
    a = conn.execute("UPDATE appointments SET sooner_no = ARRAY(SELECT DISTINCT unnest(sooner_no || %s::uuid)) WHERE appointment_id = %s AND sooner_since IS NOT NULL "
                     "AND status = 'scheduled' AND EXISTS (SELECT 1 FROM freed_times WHERE freed_id = %s) RETURNING *", (freed_id, body.appointment_id, freed_id)).fetchone()
    if not a:
        raise HTTPException(404, "not on the waiting list any more")
    return a
