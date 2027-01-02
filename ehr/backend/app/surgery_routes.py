"""Operations and their notes (app/surgery.py): planned by a physician or by the order of a signed visit, given a day by the front desk, written up by the surgeon. Nothing is sent, billed or forbidden."""
import datetime as dt
from typing import Annotated, Literal
from uuid import UUID

from fastapi import BackgroundTasks, Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, consent_forms, db, deid, join_charts, lens_plan, lens_plan_routes, next_time, said_risks, summary, surgery, tablet, told_meds_routes
from .main import FRONT, _task, app, asked, conn_for
from .textcheck import required_text

READ = (*FRONT, "biller")
DOCTOR = ("provider",)
Eye = Literal["OD", "OS"]
# the order of a visit that is planned as an operation: the front desk sees that row instead (main.list_tasks, overlooked; on the chart it stands under "Surgery")
PLANNED = "EXISTS (SELECT 1 FROM surgeries s WHERE s.task_id = t.task_id AND s.status = 'planned')"
SHOWN = ("SELECT s.*, u.full_name AS surgeon_name, u.disabled_at IS NOT NULL OR u.role <> 'provider' AS surgeon_gone, c.full_name AS changed_by_name FROM surgeries s JOIN users u ON u.user_id = s.surgeon JOIN users c ON c.user_id = s.changed_by ")
NOTES = "SELECT n.*, u.full_name AS by FROM operative_notes n JOIN users u ON u.user_id = n.signed_by "
ALSO = ". Also: "       # behind the reason of a visit after an operation that is at the same time the return a physician ordered for something else
VISITS = (f"SELECT r.recall_id, r.surgery_id, r.after_days, r.due_on, r.status, position('{ALSO}' IN r.reason) > 0 AS also, a.starts_at, a.starts_at::date AS booked, r.fulfilled_by_encounter, v.date_of_service AS seen_on FROM recalls r "
          "LEFT JOIN LATERAL (SELECT starts_at FROM appointments a WHERE a.recall_id = r.recall_id AND a.status IN ('scheduled', 'checked-in') ORDER BY starts_at DESC LIMIT 1) a ON true "
          "LEFT JOIN encounters v ON v.encounter_id = r.fulfilled_by_encounter WHERE r.surgery_id ")


def _visits(conn, ids) -> list[dict]:
    return audit.read(conn, "recalls", conn.execute(VISITS + "= ANY(%s) ORDER BY r.due_on, r.created_at", (list(ids),)).fetchall(), "recall_id")


def _lens(conn, pid) -> dict:
    """{"lens": {eye: ...}, "facts": {eye: [...]}}, as the page of the lens plan has them."""
    rows, now = lens_plan_routes._rows(conn, pid), lens_plan.current(conn, pid)
    boxes = audit.read(conn, "lens_checks", conn.execute("SELECT c.*, c.checked_at::date AS day, u.full_name AS by FROM lens_checks c JOIN users u ON u.user_id = c.checked_by WHERE c.patient_id = %s AND c.plan_id IS NOT NULL ORDER BY c.checked_at DESC", (pid,)).fetchall(), "check_id")
    lens = {}
    for eye in surgery.EYES:
        p = now.get(eye)
        box = next((c for c in boxes if c["eye"] == eye), None)
        lens[eye] = {**lens_plan.standing(p, rows["treatments"], rows["charts"])} | ({} if not p or not p["model"] else {k: p[k] for k in ("model", "power", "cylinder", "axis")} | {"label": lens_plan.label(p), "aim": lens_plan.signed(p["target"]),
                     "check": {"result": box["result"], "on": box["day"], "by": box["by"], "label": lens_plan.label({**box, "axis": None}), **{k: box[k] for k in ("model", "power", "cylinder")}} if box and box["plan_id"] == p["plan_id"] else None})
    return {"lens": lens, "facts": {eye: lens_plan.operated(eye, rows) for eye in surgery.EYES}}


def _holds(conn, pid) -> dict:
    """What of the chart an operation is looked at with (surgery.before, look_again)."""
    lists = {k: audit.read(conn, k, conn.execute(f"SELECT * FROM {k} WHERE patient_id = %s AND {live} ORDER BY recorded_at, {key}", (pid,)).fetchall(), key)
             for k, key, live in (("allergies", "allergy_id", "removed_at IS NULL"), ("medications", "med_id", "status = 'active'"), ("problems", "problem_id", "status = 'active'"))}
    tasks = audit.read(conn, "tasks", conn.execute("SELECT * FROM tasks WHERE patient_id = %s AND status = 'open' AND kind IN ('order', 'referral') ORDER BY created_at, task_id", (pid,)).fetchall(), "task_id")
    # said, typed on the tablet or kept for this visit, and not on the chart yet: as every drug check counts it (main.chart_lists)
    typed = tablet.words(conn, pid)
    told = said_risks.names(lists, ". ".join([*typed["allergies"], *next_time.spoken(conn, pid)]))
    asks = [t["title"].removeprefix(said_risks.ALLERGY_TASK) for t in audit.read(conn, "tasks", conn.execute("SELECT * FROM tasks WHERE patient_id = %s AND status = 'open' AND starts_with(title, %s) ORDER BY created_at, task_id", (pid, said_risks.ALLERGY_TASK)).fetchall(), "task_id")]
    stopped = audit.read(conn, "medications", conn.execute("SELECT m.*, m.stopped_at::date AS stopped_on FROM medications m WHERE patient_id = %s AND status <> 'active' AND NOT mistake AND replaced_by IS NULL ORDER BY stopped_at DESC, med_id", (pid,)).fetchall(), "med_id")
    return {**_lens(conn, pid), **lists, "said_allergies": list(dict.fromkeys([*asks, *told["allergies"], *told["unread"]])), "said_medicines": [*told_meds_routes.unchecked(conn, pid), *typed["taken"]],
            "stopped": [m for m in stopped if m["name"].lower() not in {x["name"].lower() for x in lists["medications"]}], "no_allergies": bool((asked(conn, pid).get("allergies") or {}).get("known_none")), "tasks": tasks, "charts": lens_plan.charts(conn, pid)}


def _consents(conn, pid, ops, today) -> dict:
    """{surgery_id: {state, on, id, note}}: does a signed form cover this operation on its day? By the rules of the consent forms (consents.py), for the one operation there is a form for."""
    from . import consents                                  # it is loaded after this module (main.py)
    want = [s for s in ops if s["status"] == "planned" and s["kind"] in consent_forms.FORMS]
    if not want or not consents._clinic(conn)["consent_forms"]:
        return {}
    found, given, mixed = audit.read(conn, "consents", consents.rows(conn, pid), "consent_id"), consents._treatments(conn, pid), bool(join_charts.mixed_up(conn, pid, "provider"))
    said = lambda s: consent_forms.lines([{"form": s["kind"], "eye": s["eye"]}], found, given, max(today, s["planned_on"] or today), None, mixed)[0]      # noqa: E731
    return {s["surgery_id"]: {k: x[k] for k in ("state", "on", "id", "note")} for s in want for x in [said(s)]}


def _page(conn, pid, user) -> dict:
    who = conn.execute("SELECT patient_id, first_name, last_name, dob, phone, language, needs_interpreter FROM patients WHERE patient_id = %s", (pid,)).fetchone()
    if not who:
        raise HTTPException(404, "patient not found")
    audit.read(conn, "patients", [who], "patient_id")
    medical, doctor = user["role"] in ("provider", "technician"), user["role"] == "provider"
    ops = audit.read(conn, "surgeries", conn.execute(SHOWN + "WHERE s.patient_id = %s ORDER BY s.created_at, s.eye, s.surgery_id", (pid,)).fetchall(), "surgery_id")
    notes = audit.read(conn, "operative_notes", conn.execute(NOTES + "WHERE n.patient_id = %s ORDER BY n.version DESC", (pid,)).fetchall(), "op_note_id") if ops and (medical or user["role"] == "biller") else []
    visits, today = _visits(conn, [s["surgery_id"] for s in ops]), db.today(conn)
    center = surgery_day_routes.of_page(conn, ops) if medical else {}
    d = {**_holds(conn, pid), "surgeries": ops} if medical and any(s["status"] == "planned" for s in ops) else None
    forms = _consents(conn, pid, ops, today) if user["role"] in FRONT else {}
    shown = [_shown(s, [n for n in notes if n["surgery_id"] == s["surgery_id"]], [v for v in visits if v["surgery_id"] == s["surgery_id"]], d) | {"consent": forms.get(s["surgery_id"]), "center": center.get(s["surgery_id"])} for s in ops]
    out = {"patient": who, "today": today, "operations": sorted(shown, key=lambda s: (s["status"] != "planned", -(s["day"] or dt.date.max).toordinal() if s["status"] != "planned" else (s["day"] or dt.date.min).toordinal(), s["eye"])),
           "places": [r["place"] for r in conn.execute("SELECT place FROM surgeries WHERE place IS NOT NULL GROUP BY place ORDER BY count(*) DESC, place LIMIT 20").fetchall()]}
    if doctor:
        out |= {"kinds": [{"kind": k, "name": n} for k, (n, _, _) in surgery.KINDS.items()], "surgeons": conn.execute("SELECT user_id, full_name FROM users WHERE role = 'provider' AND disabled_at IS NULL ORDER BY full_name").fetchall(), "surgery_center": surgery_day_routes.on(conn),
                "facts": d and {"lens": d["lens"], "problems": [{"description": p["description"], "eye": p["eye"]} for p in d["problems"]]}, "texts": [r["kind"] for r in conn.execute("SELECT DISTINCT s.kind " + MINE, (user["sub"],)).fetchall()]}
    return out


MINE = ("FROM operative_notes n JOIN surgeries s USING (surgery_id, clinic_id) WHERE n.signed_by = %s AND s.status = 'done' AND NOT n.withdrawn AND (n.content->>'no_complications')::boolean AND s.kind <> 'other' "
        "AND n.version = (SELECT max(version) FROM operative_notes x WHERE x.surgery_id = n.surgery_id)")


@app.get("/surgeries/my-text/{kind}")
def my_text(kind: str, user=Depends(auth.require_role(*DOCTOR)), conn=conn_for):
    """What this surgeon wrote the last time under "What was done", to begin a new note with, by a press. It is another patient's note: only this text and its day are given, and that it was read stands in that patient's log."""
    rows = audit.read(conn, "operative_notes", conn.execute(f"SELECT n.op_note_id, n.patient_id, n.content->>'description' AS text, n.content->>'day' AS day, (SELECT jsonb_build_object('first', p.first_name, 'last', p.last_name, 'dob', p.dob) FROM (SELECT {deid.NAMES}, p.dob FROM patients p WHERE p.patient_id = n.patient_id) p) AS who " + MINE + " AND s.kind = %s ORDER BY n.signed_at DESC LIMIT 1", (user["sub"], kind)).fetchall(), "op_note_id")
    if not rows:
        raise HTTPException(404, "You have not signed a note of this operation here yet.")
    who = rows[0]["who"]      # a name, a birthday or a number of that patient never reaches this one's note: the mark left in its place has to be filled in (surgery.problems)
    return {"text": deid.mask(rows[0]["text"], who["first"], who["last"], dt.date.fromisoformat(who["dob"]) if who["dob"] else None), "on": rows[0]["day"]}


def _shown(s: dict, notes: list[dict], visits: list[dict], d: dict | None) -> dict:
    now = notes[0] if notes and not notes[0]["withdrawn"] else None
    return {**{k: s[k] for k in ("surgery_id", "encounter_id", "eye", "kind", "name", "wanted_by", "planned_on", "place", "anesthesia", "anesthetist", "surgeon", "surgeon_name", "surgeon_gone", "after_days", "status", "off_reason", "rev", "created_at", "changed_at", "changed_by_name")},
            "called": surgery.called(s), "has_lens": surgery.has_lens(s), "day": dt.date.fromisoformat(now["content"]["day"]) if now else s["planned_on"], "before": surgery.before(s, d) if d and s["status"] == "planned" else [],
            "visits": [{**v, "name": surgery.visit_name(v["after_days"])} for v in visits if v["status"] != "closed"],
            "note": now and _told(now), "earlier": [_told(n) for n in notes if n is not now]}


def _told(n: dict) -> dict:
    return {k: n[k] for k in ("op_note_id", "version", "content", "reason", "withdrawn", "signed_at", "by")} | {"lines": surgery.lines(n["content"])}


@app.get("/patients/{patient_id}/surgeries")
def get_surgeries(patient_id: UUID, user=Depends(auth.require_role(*READ)), conn=conn_for):
    return _page(conn, patient_id, user)


@app.get("/surgeries/open")
def open_surgeries(user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Every planned operation, by day: the patient list takes out of it what this person has to do, the page "Operations" shows all. For a physician and a technician with whether a lens is planned."""
    rows = conn.execute(SHOWN.replace("SELECT s.*,", "SELECT s.*, p.first_name, p.last_name, p.dob, p.phone, p.language, p.needs_interpreter,") + "JOIN patients p ON p.patient_id = s.patient_id WHERE s.status = 'planned' "
                        "ORDER BY s.planned_on NULLS FIRST, s.created_at, s.eye, s.surgery_id").fetchall()
    audit.read(conn, "patients", rows, "patient_id")
    audit.read(conn, "surgeries", rows, "surgery_id")
    lenses = {}
    if user["role"] in ("provider", "technician"):
        for pid in {r["patient_id"] for r in rows if surgery.has_lens(r)}:
            lenses[pid] = _lens(conn, pid)["lens"]
    return {"today": db.today(conn), "days": surgery_day_routes.on_the_list(conn) if user["role"] in ("provider", "technician") else [], "rows": [{**{k: r[k] for k in ("surgery_id", "patient_id", "first_name", "last_name", "dob", "phone", "language", "needs_interpreter", "eye", "kind", "name", "wanted_by", "planned_on", "place", "surgeon", "surgeon_name", "surgeon_gone", "rev", "created_at")},
            "called": surgery.called(r), "ordered_on": r["created_at"].astimezone(conn.info.timezone).date(), "lens": (lambda p: {"state": p["state"], "label": p.get("label")})(lenses[r["patient_id"]][r["eye"]]) if surgery.has_lens(r) and r["patient_id"] in lenses else None} for r in rows]}


# ---------- planning ----------

class PlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str = Field(max_length=30)
    name: required_text(3, 120) | None = None                # for "other" only
    eye: Literal["OD", "OS", "OU"]
    encounter_id: UUID | None = None


def _insert(conn, pid, eid, tid, eye, kind, name, surgeon, wanted=None) -> dict:
    return conn.execute("INSERT INTO surgeries (patient_id, encounter_id, task_id, eye, kind, name, wanted_by, surgeon, after_days, charts) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
                        (pid, eid, tid, eye, kind, name, wanted, surgeon, list(surgery.KINDS[kind][2]), lens_plan.charts(conn, pid))).fetchone()


@app.post("/patients/{patient_id}/surgeries", status_code=201)
def plan_surgery(patient_id: UUID, body: PlanIn, user=Depends(auth.require_role(*DOCTOR)), conn=conn_for):
    """By hand: whatever the order of a visit did not say in a known wording, or an operation that was done and is written up now."""
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,)).fetchone():
        raise HTTPException(404, "patient not found")
    if body.kind not in surgery.KINDS or (body.kind == "other") != (body.name is not None):
        raise HTTPException(422, "Choose the operation, or write its name.")
    if body.name and surgery.names_an_eye(body.name):
        raise HTTPException(422, "Leave the eye out of the name and choose it with the buttons, so that the two cannot differ.")
    if body.encounter_id and not conn.execute("SELECT 1 FROM encounters WHERE encounter_id = %s AND patient_id = %s AND status <> 'cancelled'", (body.encounter_id, patient_id)).fetchone():
        raise HTTPException(422, "that visit is not one of this patient")
    name = body.name or surgery.KINDS[body.kind][0]
    for eye in surgery.eyes(body.eye):
        if conn.execute("SELECT 1 FROM surgeries WHERE patient_id = %s AND eye = %s AND kind = %s AND lower(name) = lower(%s) AND status = 'planned'", (patient_id, eye, body.kind, name)).fetchone():
            raise HTTPException(409, f"{name} is planned for the {surgery.EYES[eye]} already.")
        _insert(conn, patient_id, body.encounter_id, None, eye, body.kind, name, user["sub"])
    return _page(conn, patient_id, user)


def from_order(conn, pid, eid, tid, title, eye, surgeon, wanted) -> bool:
    """main.sign: the order of a signed visit that surely asks for a known operation. True: it is planned, now or already, and the staff see that row instead of the order (`tid` makes it; asked only when it is needed)."""
    kind = surgery.of_order(title, eye)
    if not kind or kind == "cataract" and any(_lens(conn, pid)["facts"][e] for e in surgery.eyes(eye)):      # operated already, says the chart: a person reads that order
        return False
    have = {s["eye"]: s for s in conn.execute("SELECT * FROM surgeries WHERE patient_id = %s AND kind = %s AND status = 'planned' FOR UPDATE", (pid, kind)).fetchall()}
    if any(x["planned_on"] and (x["planned_on"] < db.today(conn) or wanted and x["planned_on"] > wanted) for e, x in have.items() if e in surgery.eyes(eye)):
        return False      # its day is over, or too late for this order: that row would hide what was asked for now
    new = [e for e in surgery.eyes(eye) if e not in have]
    for e in surgery.eyes(eye):
        if e in have and wanted and (have[e]["wanted_by"] or dt.date.max) > wanted:
            conn.execute("UPDATE surgeries SET wanted_by = %s, rev = rev + 1, changed_by = %s, changed_at = now() WHERE surgery_id = %s", (wanted, surgeon, have[e]["surgery_id"]))
    if new:
        task = tid()
        for e in new:
            _insert(conn, pid, eid, task, e, kind, surgery.KINDS[kind][0], surgeon, wanted)
    return True


def visits_to_come(conn, pid) -> bool:
    """main.sign: an operation is planned whose visits afterwards come onto the front desk's list with its day."""
    return bool(conn.execute("SELECT 1 FROM surgeries WHERE patient_id = %s AND status = 'planned' AND cardinality(after_days) > 0", (pid,)).fetchone())


def open_visits(conn, pid) -> list[dict]:
    """main.sign: the visits after an operation of this patient that are still to come."""
    return conn.execute("SELECT r.recall_id, r.due_on, r.status, r.reason, r.after_days, (SELECT s.planned_on FROM surgeries s WHERE s.surgery_id = r.surgery_id AND s.status <> 'off') AS operated, (SELECT max(a.starts_at)::date FROM appointments a WHERE a.recall_id = r.recall_id AND a.status = 'scheduled') AS booked FROM recalls r "
                        "WHERE r.patient_id = %s AND r.surgery_id IS NOT NULL AND r.status IN ('due', 'scheduled') ORDER BY r.due_on FOR UPDATE OF r", (pid,)).fetchall()


def is_visit_after(conn, visits: list[dict], dos, day, reason) -> bool:
    """main.sign: this ordered return is one of them: one visit, with both reasons, on the physician's day unless it is booked already."""
    v = surgery.same_visit(visits, dos, day)
    if not v:
        return False
    visits.remove(v)
    conn.execute("UPDATE recalls SET due_on = CASE WHEN status = 'due' THEN %s ELSE due_on END, reason = left(reason || %s, 300) WHERE recall_id = %s", (day, ALSO + reason, v["recall_id"]))
    return True


def _mine_or_409(conn, surgery_id, rev) -> dict:
    """The operation, locked, as this page saw it. The patient first: signing a visit takes them in the same order."""
    s = conn.execute("SELECT patient_id FROM surgeries WHERE surgery_id = %s", (surgery_id,)).fetchone()
    if not s:
        raise HTTPException(404, "operation not found")
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (s["patient_id"],))
    s = conn.execute("SELECT * FROM surgeries WHERE surgery_id = %s FOR UPDATE", (surgery_id,)).fetchone()
    if s["rev"] != rev:
        raise HTTPException(409, {"code": "changed", "message": "Somebody has changed this operation meanwhile. Look at it again."})
    return s


def _change(conn, user, s: dict, **to) -> dict:
    return conn.execute(f"UPDATE surgeries SET {', '.join(f'{k} = %({k})s' for k in to)}, rev = rev + 1, changed_by = %(by)s, changed_at = now() WHERE surgery_id = %(id)s RETURNING *", {**to, "by": user["sub"], "id": s["surgery_id"]}).fetchone()


MOVED, LATE = "Visits after the operation need another day: ", "Operation booked late (wanted by "


def _tell(conn, s: dict, kind, title, role, detail, urgent=False) -> None:
    """A task about this operation: it knows which one, so that it ends with it, and goes with it when two charts are separated (migration 077)."""
    conn.execute("UPDATE tasks SET surgery_id = %s WHERE task_id = %s", (s["surgery_id"], _task(conn, s["patient_id"], s["encounter_id"], kind, title, s["eye"], role, detail=detail, urgent=urgent)))


def _untell(conn, user, s: dict, begins: str, why: str, status="done") -> None:
    conn.execute("UPDATE tasks SET status = %s, done_at = now(), done_by = %s, resolution = %s WHERE surgery_id = %s AND starts_with(title, %s) AND status = 'open'", (status, user["sub"], f"out of date: {why}"[:500], s["surgery_id"], begins))


def _follow(conn, user, s: dict, day: dt.date | None, why: str) -> None:
    """The visits afterwards, after every step that changes the day. A booked one stays booked: the front desk hears in ONE task, worked out anew, what has to be moved."""
    from .main import _booked_late, _late_booking_over
    visits = _visits(conn, [s["surgery_id"]])
    # one that is also the return a physician ordered stays on that day whatever becomes of the operation, and is this visit only as long as it is in its time
    loose = [v for v in visits if v["also"] and v["status"] in ("due", "scheduled") and not (v["after_days"] in s["after_days"] and surgery.fits(v["after_days"], day, v["booked"] or v["due_on"]))]
    conn.execute("UPDATE recalls SET surgery_id = NULL, after_days = NULL WHERE recall_id = ANY(%s)", ([v["recall_id"] for v in loose],))
    x = surgery.steps(s, day, [v for v in visits if v not in loose], db.today(conn))
    for n, due in x["add"]:
        conn.execute("INSERT INTO recalls (clinic_id, patient_id, encounter_id, surgery_id, after_days, due_on, reason) VALUES (current_clinic(), %s, %s, %s, %s, %s, %s)",
                     (s["patient_id"], s["encounter_id"], s["surgery_id"], n, due, surgery.visit_reason(s, n)))
    booked = {v["recall_id"] for v in visits if v["booked"]}
    for rid, due in x["move"]:
        if rid in booked:
            _late_booking_over(conn, user, rid)            # its task names the old day
        conn.execute("UPDATE recalls SET due_on = %s WHERE recall_id = %s AND due_on <> %s", (due, rid, due))
        for a in conn.execute("SELECT appointment_id FROM appointments WHERE recall_id = %s AND status = 'scheduled'", (rid,)).fetchall() if rid in booked else ():
            _booked_late(conn, user, a)
    for rid in x["close"]:
        conn.execute("UPDATE recalls SET status = 'closed', closed_reason = %s, done_at = now(), done_by = %s WHERE recall_id = %s", (why, user["sub"], rid))
    _untell(conn, user, s, MOVED, "the operation was changed again")
    if x["tell"]:
        _tell(conn, s, "follow-up", MOVED + surgery.called(s), "frontdesk", " ".join([why[0].upper() + why[1:] + ".", *x["tell"], "Call the patient, and move or cancel it on the schedule."]))


def not_needed(conn, user, *recall_ids) -> None:
    """main: a booking has ended without the visit, and its follow-up is due again. Of an operation that was called off, has no day, or does not want this visit any more, nobody needs to book another one."""
    conn.execute("UPDATE recalls r SET status = 'closed', closed_reason = 'the operation was called off or changed, and this visit is not needed', done_at = now(), done_by = %s FROM surgeries s WHERE r.recall_id = ANY(%s) AND r.status = 'due' "
                 "AND s.surgery_id = r.surgery_id AND position(%s IN r.reason) = 0 AND (s.status = 'off' OR s.planned_on IS NULL OR r.after_days <> ALL (s.after_days))", (user["sub"], list(recall_ids), ALSO))


class ChangeIn(BaseModel):
    """Only what was changed is sent."""
    model_config = ConfigDict(extra="forbid")
    rev: int
    planned_on: dt.date | None = None
    place: required_text(2, 120) | None = None
    anesthesia: Literal["topical", "block", "sedation", "general"] | None = None
    surgeon: UUID | None = None
    anesthetist: UUID | None = None                         # only in a clinic with a surgery center (surgery_day.py); None: the surgeon
    after_days: Annotated[list[Annotated[int, Field(strict=True, ge=1, le=365)]], Field(max_length=6)] | None = None
    mine: Literal[True] | None = None                       # charts were joined or separated: it is this patient's all the same


@app.post("/surgeries/{surgery_id}/change")
def change_surgery(surgery_id: UUID, body: ChangeIn, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    s = _mine_or_409(conn, surgery_id, body.rev)
    to = {k: getattr(body, k) for k in body.model_fields_set - {"rev", "mine"}}
    if s["status"] != "planned":
        raise HTTPException(409, "This operation is not planned any more.")
    if not to and not body.mine:
        raise HTTPException(422, "nothing to change")
    if user["role"] != "provider" and (body.mine or set(to) - {"planned_on", "place", "anesthetist"}):
        raise HTTPException(403, "only a physician can change that; the day and the place are yours")
    today = db.today(conn)
    if (day := to.get("planned_on")) and day < today and user["role"] != "provider":
        raise HTTPException(422, "That day is over.")
    if day and abs((day - today).days) > 730:
        raise HTTPException(422, "Look at the year again.")
    for who in {"surgeon", "anesthetist"} & set(to):
        if not (who == "anesthetist" and to[who] is None) and not conn.execute("SELECT 1 FROM users WHERE user_id = %s AND role = 'provider' AND disabled_at IS NULL", (to[who],)).fetchone():
            raise HTTPException(422, "choose a physician of this clinic")
    if "planned_on" in to and to["planned_on"] != s["planned_on"] and surgery_day_routes.still_here(conn, s):
        raise HTTPException(409, "The patient has arrived for this operation and is not written down as gone home. Finish that day first (Day of surgery), then give it another day.")
    if "after_days" in to:
        to["after_days"] = sorted(set(to["after_days"] or []))
    if body.mine:
        to["charts"] = lens_plan.charts(conn, s["patient_id"])
    was, s = s, _change(conn, user, s, **to)
    if was["planned_on"] != s["planned_on"]:
        _untell(conn, user, s, LATE, "the operation has another day")
        if s["wanted_by"] and s["planned_on"] and s["planned_on"] > s["wanted_by"] and user["role"] != "provider":
            _tell(conn, s, "clinical", f"{LATE}{s['wanted_by']}): {surgery.called(s)}", "provider", f"The order asked for it by {surgery.day_words(s['wanted_by'])}, and the front desk has {surgery.day_words(s['planned_on'])}. Decide whether the patient can wait until then; if not, ask for an earlier day.", urgent=True)
    if (was["planned_on"], was["after_days"]) != (s["planned_on"], s["after_days"]):
        _follow(conn, user, s, s["planned_on"], f"the operation is on {surgery.day_words(s['planned_on'])} now" if s["planned_on"] else "the operation has no day now")
    return _page(conn, s["patient_id"], user)


class OffIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rev: int
    reason: required_text(3, 300)


@app.post("/surgeries/{surgery_id}/off")
def call_off(surgery_id: UUID, body: OffIn, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """It will not be done. Said by the staff (the patient does not want it), the physicians decide what comes instead."""
    s = _mine_or_409(conn, surgery_id, body.rev)
    if s["status"] != "planned":
        raise HTTPException(409, "This operation is not planned any more.")
    s = _change(conn, user, s, status="off", off_reason=body.reason)
    _follow(conn, user, s, None, "the operation was called off")
    _order_over(conn, user, s, "cancelled", f"operation called off: {body.reason}"[:500])
    _untell(conn, user, s, LATE, "the operation was called off")
    if user["role"] == "provider":      # the visit that ordered it may have had no return of its own: the ones after the operation were to come (main.sign)
        if not conn.execute("SELECT 1 FROM recalls WHERE patient_id = %(p)s AND status IN ('due', 'scheduled') UNION ALL SELECT 1 FROM appointments WHERE patient_id = %(p)s AND status = 'scheduled' AND starts_at > now() "
                            "UNION ALL SELECT 1 FROM surgeries WHERE patient_id = %(p)s AND status = 'planned' LIMIT 1", {"p": s["patient_id"]}).fetchone():
            _tell(conn, s, "follow-up", f"No return visit after the operation was called off: {surgery.called(s)}", "frontdesk", f"Called off ({body.reason}), and nothing else is booked or due for this patient. Ask the doctor when they should come back; if they need not, close this with that answer.")
    else:
        _tell(conn, s, "clinical", f"Operation called off: {surgery.called(s)}", "provider", f"Reason: {body.reason}. Decide whether the patient needs something else, or plan it again.")
    return _page(conn, s["patient_id"], user)


def _order_over(conn, user, s, status, how) -> None:
    """The order of the visit ends with its last planned operation (one order for both eyes makes two)."""
    if s["task_id"] and not conn.execute("SELECT 1 FROM surgeries WHERE task_id = %s AND status = 'planned'", (s["task_id"],)).fetchone():
        done = conn.execute("SELECT eye FROM surgeries WHERE task_id = %s AND status = 'done'", (s["task_id"],)).fetchall()
        conn.execute("UPDATE tasks SET status = %s, done_at = now(), done_by = %s, resolution = %s WHERE task_id = %s AND status = 'open'", ("done" if done else status, user["sub"], how, s["task_id"]))


# ---------- the operative note ----------

class Implant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(min_length=1, max_length=60)
    power: lens_plan_routes.Number
    cylinder: lens_plan_routes.Number | None = None
    axis: Annotated[int, Field(strict=True)] | None = None
    serial: required_text(1, 60) | None = None


class NoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rev: int
    day: dt.date
    place: required_text(2, 120) | None = None
    assistant: required_text(2, 120) | None = None
    diagnosis: required_text(3, 500)
    diagnosis_after: required_text(3, 500) | None = None    # None: the same
    anesthesia: required_text(3, 200)
    implant: Implant | None = None
    no_implant: bool = False
    description: required_text(20, 20000)
    no_complications: bool = False
    complications: required_text(3, 4000) | None = None
    blood_loss: required_text(1, 200) | None = None
    specimens: required_text(2, 500) | None = None
    after: required_text(2, 4000) | None = None             # the plan: drops, shield, what to call about
    reason: required_text(3, 300) | None = None             # a correction says what it corrects
    corrects: int | None = None                             # the version that stood in the form
    seen: list[str] = Field([], max_length=20)


BILL = "Bill the operation: "


def _that_day(conn, pid, day) -> list:
    return [r["encounter_id"] for r in conn.execute("SELECT encounter_id FROM encounters WHERE patient_id = %s AND date_of_service = %s AND status IN ('signed', 'billed')", (pid, day)).fetchall()]


@app.post("/surgeries/{surgery_id}/note", status_code=201)
def sign_note(surgery_id: UUID, body: NoteIn, background: BackgroundTasks, user=Depends(auth.require_role(*DOCTOR)), conn=conn_for):
    """The surgeon signs the operative note, or a correction of it. The first one makes the operation done: a treatment on the chart, its order closed, the biller told."""
    s = _mine_or_409(conn, surgery_id, body.rev)
    pid = s["patient_id"]
    if s["status"] == "off":
        raise HTTPException(409, "This operation was called off.")
    if str(s["surgeon"]) != user["sub"]:
        raise HTTPException(403, "Only the surgeon signs the operative note. If you have operated, change the surgeon of this operation first.")
    if s["charts"] != lens_plan.charts(conn, pid) and s["status"] == "planned":
        raise HTTPException(409, "Two charts were joined or separated after this was planned. Say first whose operation it is.")
    first = s["status"] == "planned"
    if first == (body.reason is not None) and not (first and conn.execute("SELECT 1 FROM operative_notes WHERE surgery_id = %s", (surgery_id,)).fetchone()):
        raise HTTPException(409 if first else 422, "The note was taken back meanwhile." if first else "Say what is corrected.")
    who = conn.execute("SELECT full_name FROM users WHERE user_id = %s", (user["sub"],)).fetchone()["full_name"]
    c = {**body.model_dump(exclude={"rev", "reason", "corrects", "seen"}), "name": s["name"], "eye": s["eye"], "surgeon": who}
    d = _holds(conn, pid)
    born = conn.execute("SELECT dob FROM patients WHERE patient_id = %s", (pid,)).fetchone()["dob"]
    if wrong := surgery.problems(s, c, db.today(conn)) + (["The day of the operation is before the patient was born."] if born and c["day"] < born else []) + (surgery_day_routes.wrong_day(conn, s, c["day"]) if first else []):
        raise HTTPException(422, {"problems": wrong})
    old = conn.execute("SELECT * FROM operative_notes WHERE surgery_id = %s ORDER BY version DESC LIMIT 1", (surgery_id,)).fetchone()
    if not first and body.corrects != old["version"]:
        raise HTTPException(409, {"code": "changed", "message": "This note was corrected meanwhile. Open the correction again, so that you correct what stands there now."})
    if not first and str(c["day"]) != old["content"]["day"]:
        raise HTTPException(422, {"problems": ["The day of a signed operation is not changed by a correction. If the day is wrong, take the note back and sign it again."]})
    others = [dt.date.fromisoformat(r["day"]) for r in conn.execute("SELECT DISTINCT n.content->>'day' AS day FROM operative_notes n JOIN surgeries o USING (surgery_id, clinic_id) WHERE n.patient_id = %s AND o.status = 'done' AND o.surgery_id <> %s AND NOT n.withdrawn", (pid, surgery_id)).fetchall()]
    today = db.today(conn)
    over = surgery.steps(s, c["day"], [v for v in _visits(conn, [surgery_id])], today)["over"] if first else []
    if over and conn.execute("SELECT 1 FROM encounters WHERE patient_id = %s AND status IN ('signed', 'billed') AND date_of_service > %s LIMIT 1", (pid, c["day"])).fetchone():
        over = []
    lines = surgery.look_again(s, c, d, others, today, over) + surgery_day_routes.for_the_note(conn, s)
    if set(lines) - set(body.seen):
        raise HTTPException(409, {"code": "look", "message": "Please read this again before you sign.", "lines": lines})
    note = conn.execute("INSERT INTO operative_notes (patient_id, encounter_id, surgery_id, version, content, reason) VALUES (%s, %s, %s, %s, %s, %s) RETURNING op_note_id, version",
                        (pid, s["encounter_id"], surgery_id, (old["version"] if old else 0) + 1, Jsonb({**c, "day": str(c["day"]), "implant": c["implant"] and {k: float(v) if k in ("power", "cylinder") and v is not None else v for k, v in c["implant"].items()}}), body.reason)).fetchone()
    s = _change(conn, user, s, **({"status": "done"} if first else {"name": s["name"]}))
    if first:
        # the same operation may stand there already, billed at a visit of that day or typed in by hand: then it is not written down twice
        same = conn.execute("SELECT treatment_id FROM treatments WHERE patient_id = %s AND done_on = %s AND eye = %s AND removed_at IS NULL AND (code = ANY(%s) OR lower(name) = lower(%s))",
                            (pid, c["day"], s["eye"], ["66984", "66982"] if s["kind"] == "cataract" else [], s["name"])).fetchone()
        if not same:
            conn.execute("INSERT INTO treatments (clinic_id, patient_id, name, eye, done_on, source, recorded_by, surgery_id) VALUES (current_clinic(), %s, %s, %s, %s, 'operative note', %s, %s)", (pid, s["name"], s["eye"], c["day"], user["sub"], surgery_id))
        if c["day"] != s["planned_on"]:
            s = _change(conn, user, s, planned_on=c["day"])
        _follow(conn, user, s, c["day"], f"the operation was on {surgery.day_words(c['day'])}")
        _untell(conn, user, s, LATE, "the operation is done")
        _order_over(conn, user, s, "done", f"done on {c['day']}, operative note signed")
        _tell(conn, s, "clinical", f"{BILL}{surgery.called(s)}, {surgery.day_words(c['day'])}", "biller",
              f"Operative note signed by {who}. It stands on the patient's page under Surgery. An operation is no visit, so no claim was made here: bill it where the operation was done, then close this.")
    elif (body.reason and old):
        _tell(conn, s, "clinical", f"Operative note corrected: {surgery.called(s)}", "biller", f"{body.reason}. Look whether the bill of this operation has to change.")
    if first:
        background.add_task(summary.look, user["clinic"], user["sub"], pid, _that_day(conn, pid, c["day"]))      # the page the patient was given lists the treatments
    audit.event(conn, "SIGN", "operative_notes", note["op_note_id"], {"version": note["version"], "read_again": len(lines)})
    return _page(conn, pid, user)


@app.post("/surgeries/{surgery_id}/take-back")
def take_back(surgery_id: UUID, body: OffIn, background: BackgroundTasks, user=Depends(auth.require_role(*DOCTOR)), conn=conn_for):
    """A note on the wrong patient, eye or day. It stays on file as taken back; the operation is only planned again, to be written up rightly or called off."""
    s = _mine_or_409(conn, surgery_id, body.rev)
    if s["status"] != "done":
        raise HTTPException(409, "This operation has no signed note.")
    if str(s["surgeon"]) != user["sub"] and conn.execute("SELECT 1 FROM users WHERE user_id = %s AND role = 'provider' AND disabled_at IS NULL", (s["surgeon"],)).fetchone():
        raise HTTPException(403, "Only the surgeon takes their operative note back.")
    old = conn.execute("SELECT * FROM operative_notes WHERE surgery_id = %s ORDER BY version DESC LIMIT 1", (surgery_id,)).fetchone()
    conn.execute("INSERT INTO operative_notes (patient_id, encounter_id, surgery_id, version, content, reason, withdrawn) VALUES (%s, %s, %s, %s, %s, %s, true)", (s["patient_id"], s["encounter_id"], surgery_id, old["version"] + 1, Jsonb(old["content"]), body.reason))
    s = _change(conn, user, s, status="planned")
    conn.execute("UPDATE treatments SET removed_at = now(), removed_by = %s, removed_reason = %s WHERE surgery_id = %s AND removed_at IS NULL", (user["sub"], f"the operative note was taken back: {body.reason}"[:300], surgery_id))
    conn.execute("UPDATE tasks SET status = 'open', done_at = NULL, done_by = NULL, resolution = NULL WHERE task_id = %s AND status = 'done'", (s["task_id"],))
    _untell(conn, user, s, BILL, "the operative note was taken back", "cancelled")
    _tell(conn, s, "clinical", f"Operative note taken back: {surgery.called(s)}", "biller", f"{body.reason}. If this operation was billed already, the bill is wrong.")
    background.add_task(summary.look, user["clinic"], user["sub"], s["patient_id"], _that_day(conn, s["patient_id"], dt.date.fromisoformat(old["content"]["day"])))
    return _page(conn, s["patient_id"], user)


# ---------- for other parts of the chart ----------

def told(conn, pid) -> list[dict]:
    """Every operation in words (look_up.py, since.py, record_copy.py, chart_sources.py): {"eye", "what", "on" (the day of the operation, of its plan or of calling it off), "written", "words", "by"}, newest first."""
    ops = audit.read(conn, "surgeries", conn.execute(SHOWN + "WHERE s.patient_id = %s ORDER BY s.created_at DESC, s.eye, s.surgery_id", (pid,)).fetchall(), "surgery_id")
    if not ops:
        return []
    notes, zone, out = audit.read(conn, "operative_notes", conn.execute(NOTES + "WHERE n.patient_id = %s ORDER BY n.version DESC", (pid,)).fetchall(), "op_note_id"), conn.info.timezone, []
    for s in ops:
        mine = [n for n in notes if n["surgery_id"] == s["surgery_id"]]
        if s["status"] == "done" and mine:
            n = mine[0]
            out.append({"eye": s["eye"], "what": "Operative note", "on": dt.date.fromisoformat(n["content"]["day"]), "written": n["signed_at"].astimezone(zone).date(), "by": n["by"], "lines": surgery.lines(n["content"]) + ([("Corrected", n["reason"])] if n["reason"] else []), "done": True})
        elif s["status"] == "planned":
            out.append({"eye": s["eye"], "what": "Operation planned", "on": s["planned_on"], "written": s["created_at"].astimezone(zone).date(), "by": s["surgeon_name"], "done": False,
                        "lines": [("Operation", surgery.called(s)), ("Day", surgery.day_words(s["planned_on"]) if s["planned_on"] else "not booked yet"), ("Surgeon", s["surgeon_name"])] + ([("Place", s["place"])] if s["place"] else [])})
        else:
            out.append({"eye": s["eye"], "what": "Operation called off", "on": None, "written": s["changed_at"].astimezone(zone).date(), "by": s["changed_by_name"], "done": False, "lines": [("Operation", surgery.called(s)), ("Why it was called off", s["off_reason"])]})
    out += surgery_day_routes.told(conn, pid, ops)
    return [{**x, "words": ". ".join(f"{k}: {v}" for k, v in x["lines"])} for x in out]


from . import surgery_day_routes  # noqa: E402   # the day itself, in the clinic's own surgery center (migration 087): /surgeries/{id}/day. Each needs the other, this one is loaded first
