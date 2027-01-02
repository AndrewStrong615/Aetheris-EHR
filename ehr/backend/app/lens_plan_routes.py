"""The cataract lens plan of a patient (app/lens_plan.py): set by a physician, compared with the lens box by a physician or a technician. Every row stays; nothing is blocked and nothing is sent."""
import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, each_eye, lens_plan, treatments
from .main import app, conn_for

CLINICAL = ("provider", "technician")
Number = Annotated[Decimal, Field(max_digits=5, decimal_places=2)]
Eye = Literal["OD", "OS"]


def _rows(conn, pid) -> dict:
    """What else of the chart speaks about an operation (lens_plan.operated, standing)."""
    exams = conn.execute("SELECT e.encounter_id, e.date_of_service AS on, f.lens_od, f.lens_os FROM encounters e JOIN clinical_findings f USING (encounter_id, clinic_id) WHERE e.patient_id = %s AND e.status IN ('signed', 'billed') "
                         "AND coalesce(f.lens_od, f.lens_os) IS NOT NULL ORDER BY e.date_of_service DESC, e.created_at DESC LIMIT 5", (pid,)).fetchall()
    audit.read(conn, "clinical_findings", exams, "encounter_id")
    orders = audit.read(conn, "tasks", conn.execute("SELECT task_id, title, eye FROM tasks WHERE patient_id = %s AND status = 'open' AND kind IN ('order', 'referral') ORDER BY created_at DESC", (pid,)).fetchall(), "task_id")
    # one planned by hand has no order
    orders += [{"task_id": None, "title": s["name"], "eye": s["eye"]} for s in audit.read(conn, "surgeries", conn.execute("SELECT surgery_id, name, eye FROM surgeries WHERE patient_id = %s AND status = 'planned' AND task_id IS NULL ORDER BY created_at DESC", (pid,)).fetchall(), "surgery_id")]
    return {"treatments": treatments.history(conn, pid), "orders": [o for o in orders if each_eye.SURGERY.search(o["title"])],
            "lens": {eye: next(({"words": x[k], "on": x["on"]} for x in exams if x[k]), None) for eye, k in (("OD", "lens_od"), ("OS", "lens_os"))},
            "charts": lens_plan.charts(conn, pid)}


def _words(conn, pid) -> list[dict]:
    """The newest three signed visits that speak of the operation or the lens, assessment and plan in full, each with every correction of that note ("Aim for plano." names no lens: picking sentences lost it). Shown beside the plan, never read for a number."""
    visits = conn.execute("SELECT e.encounter_id, e.date_of_service AS on, u.full_name AS by, concat_ws(E'\n', f.assessment_text, f.plan_text) AS text FROM encounters e JOIN clinical_findings f USING (encounter_id, clinic_id) "
                          "JOIN users u ON u.user_id = e.provider_id WHERE e.patient_id = %s AND e.status IN ('signed', 'billed') ORDER BY e.date_of_service DESC, e.created_at DESC LIMIT 30", (pid,)).fetchall()
    later = conn.execute("SELECT note_id, encounter_id, content->>'text' AS text FROM notes WHERE kind = 'amendment' AND NOT content ? 'glasses' AND encounter_id = ANY(%s) ORDER BY created_at", ([v["encounter_id"] for v in visits],)).fetchall()
    out = []
    for v in visits:
        fixed = [n for n in later if n["encounter_id"] == v["encounter_id"] and (n["text"] or "").strip()]
        if any(lens_plan.SPEAKS.search(t or "") for t in (v["text"], *(n["text"] for n in fixed))):
            audit.read(conn, "clinical_findings", [v], "encounter_id")
            audit.read(conn, "notes", fixed, "note_id")
            out.append({"on": v["on"], "by": v["by"], "words": v["text"], "corrected": [n["text"] for n in fixed]})
        if len(out) == 3:
            break
    return out


@app.get("/patients/{patient_id}/lens-plan")
def get_plan(patient_id: UUID, user=Depends(auth.require_role(*CLINICAL)), conn=conn_for):
    who = conn.execute("SELECT patient_id, first_name, last_name, dob FROM patients WHERE patient_id = %s", (patient_id,)).fetchone()
    if not who:
        raise HTTPException(404, "patient not found")
    audit.read(conn, "patients", [who], "patient_id")
    rows = _rows(conn, patient_id)
    past = lens_plan.every(conn, patient_id)
    now = {p["eye"]: p for p in reversed(past)}
    checks = audit.read(conn, "lens_checks", conn.execute("SELECT c.*, u.full_name AS by FROM lens_checks c JOIN users u ON u.user_id = c.checked_by WHERE c.patient_id = %s ORDER BY c.checked_at DESC", (patient_id,)).fetchall(), "check_id")
    cataract = conn.execute("SELECT problem_id FROM problems WHERE patient_id = %s AND status = 'active' AND (code ~ '^H2[568]' OR (description ~* 'cataract' AND coalesce(code, '') !~ '^Z'))", (patient_id,)).fetchall()
    eyes = {}
    for eye in lens_plan.EYES:
        p = now.get(eye)
        mine = [c for c in checks if c["eye"] == eye]
        last = next((c for c in mine if c["plan_id"]), None)      # a wrong birthday was compared with nothing
        eyes[eye] = {**lens_plan.standing(p, rows["treatments"], rows["charts"]), "plan": p and _out(p), "facts": lens_plan.operated(eye, rows) + lens_plan.remarks(eye, rows),
                     "earlier": [_out(x) for x in past if x["eye"] == eye and (not p or x["plan_id"] != p["plan_id"])],
                     # the newest comparison, if it was made with the plan that counts now
                     "check": last and p and last["plan_id"] == p["plan_id"] and _checked(last) or None, "checks": [_checked(c) for c in mine]}
    return {"patient": who, "eyes": eyes, "charts": rows["charts"], "words": _words(conn, patient_id) if user["role"] == "provider" else [], "offer": bool(cataract or rows["orders"] or past or checks),
            "models": [r["model"] for r in conn.execute("SELECT model FROM lens_plans WHERE model IS NOT NULL GROUP BY model ORDER BY count(*) DESC, model LIMIT 100").fetchall()] if user["role"] == "provider" else []}


def _out(p: dict) -> dict:
    return {k: p[k] for k in ("plan_id", "model", "power", "cylinder", "axis", "target", "backup_model", "backup_power", "set_at", "by")} | {
        "label": p["model"] and lens_plan.label(p), "aim": p["model"] and lens_plan.signed(p["target"]), "backup": p["backup_model"] and lens_plan.label(lens_plan.backup(p))}


def _checked(c: dict) -> dict:
    return {k: c[k] for k in ("check_id", "eye", "result", "why", "checked_at", "by")} | {"label": lens_plan.label({**c, "axis": None})}


class PlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    eye: Eye
    was: UUID | None                                   # the newest row of this eye that stood on the screen
    charts: str = Field(max_length=32)                 # lens_plan.charts() of that screen: joined or separated since then, it may have shown another patient's words
    take_away: Literal[True] | None = None
    model: str | None = Field(None, max_length=60)
    power: Number | None = None
    cylinder: Number | None = None
    axis: Annotated[int, Field(strict=True)] | None = None
    target: Number | None = None
    backup_model: str | None = Field(None, max_length=60)
    backup_power: Number | None = None
    seen: list[str] = Field([], max_length=20)         # the lines of lens_plan.look_again that the surgeon was shown


@app.post("/patients/{patient_id}/lens-plan", status_code=201)
def set_plan(patient_id: UUID, body: PlanIn, user=Depends(auth.require_role("provider")), conn=conn_for):
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,)).fetchone():      # two surgeons at once: one after the other
        raise HTTPException(404, "patient not found")
    now = lens_plan.current(conn, patient_id)
    if (now[body.eye]["plan_id"] if body.eye in now else None) != body.was:
        raise HTTPException(409, {"code": "changed", "message": f"The plan for the {lens_plan.EYES[body.eye]} was changed meanwhile: look at the new one first."})
    if lens_plan.charts(conn, patient_id) != body.charts:
        raise HTTPException(409, {"code": "changed", "message": "Two charts of this patient were joined or separated meanwhile: read the page again and make sure whose lens this is."})
    x = {k: getattr(body, k) for k in ("model", "power", "cylinder", "axis", "target", "backup_model", "backup_power")}
    if body.take_away:
        if any(v is not None for v in x.values()) or body.eye not in now or now[body.eye]["model"] is None:
            raise HTTPException(422, "There is no plan to take away.")
    else:
        if None in (x["model"], x["power"], x["target"]):
            raise HTTPException(422, "A plan needs the model, the power and the target.")
        try:
            x["model"], x["backup_model"] = lens_plan.tidy(x["model"]), lens_plan.tidy(x["backup_model"]) if (x["backup_model"] or "").strip() else None
        except ValueError as wrong:
            raise HTTPException(422, str(wrong))
        if wrong := lens_plan.problems(x):
            raise HTTPException(422, " ".join(wrong))
        rows = _rows(conn, patient_id)
        states = {e: lens_plan.standing(now.get(e), rows["treatments"], rows["charts"])["state"] for e in lens_plan.EYES}
        other = lens_plan.OTHER[body.eye]
        used = [r["model"] for r in conn.execute("SELECT DISTINCT model FROM lens_plans WHERE model IS NOT NULL UNION SELECT DISTINCT backup_model FROM lens_plans WHERE backup_model IS NOT NULL").fetchall()]
        lines = lens_plan.look_again(body.eye, x, now.get(other) if states[other] in ("stands", "done") else None, used, lens_plan.operated(body.eye, rows) + lens_plan.remarks(body.eye, rows))
        if set(lines) - set(body.seen):
            raise HTTPException(409, {"code": "look", "message": "Please read this again before it is saved.", "lines": lines})
    conn.execute("INSERT INTO lens_plans (patient_id, eye, model, power, cylinder, axis, target, backup_model, backup_power, charts) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)", (patient_id, body.eye, *x.values(), body.charts))
    return get_plan(patient_id, user, conn)


class CheckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    birthday: dt.date                                  # from the wristband
    eye: Eye                                           # the one marked for surgery
    model: str = Field(max_length=60)
    power: Number
    cylinder: Number | None = None


@app.post("/patients/{patient_id}/lens-check", status_code=201)
def check_lens(patient_id: UUID, body: CheckIn, user=Depends(auth.require_role(*CLINICAL)), conn=conn_for):
    """What was typed from the lens box against the plan. It is kept whatever comes of it."""
    who = conn.execute("SELECT patient_id, dob FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,)).fetchone()
    if not who:
        raise HTTPException(404, "patient not found")
    audit.read(conn, "patients", [who], "patient_id")
    try:
        box = {"model": lens_plan.tidy(body.model), "power": body.power, "cylinder": body.cylinder}
    except ValueError as wrong:
        raise HTTPException(422, str(wrong))
    if wrong := lens_plan.problems({**box, "axis": box["cylinder"] and 1, "target": 0}):
        raise HTTPException(422, " ".join(wrong))
    now = lens_plan.current(conn, patient_id)
    p = now.get(body.eye)
    if body.birthday != who["dob"]:      # somebody else's birthday is not written down here
        result, why, p = "stop", ["The birthday from the wristband is not the one of this chart. This may be another patient's chart, so the lens was not compared."], None
    else:
        rows = _rows(conn, patient_id)
        result, why = lens_plan.compare(body.eye, box, now, {e: lens_plan.standing(now.get(e), rows["treatments"], rows["charts"]) for e in lens_plan.EYES},
                                        lens_plan.operated(body.eye, rows), lens_plan.remarks(body.eye, rows))
    c = conn.execute("INSERT INTO lens_checks (patient_id, eye, model, power, cylinder, plan_id, result, why) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING *",
                     (patient_id, body.eye, box["model"], box["power"], box["cylinder"], p and p["plan_id"], result, Jsonb(why))).fetchone()
    return _checked({**c, "by": None}) | {"plan": _out(p) if p and p["model"] else None}
