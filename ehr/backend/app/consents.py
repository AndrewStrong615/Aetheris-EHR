"""Consent forms read and signed on the clinic's tablet (migration 074). Switched on per clinic in Settings. The rules are in consent_forms.py.

  GET  /patients/{id}/consents        what today's visit needs, what waits on the tablet (with its code), everything that was signed
  POST /patients/{id}/consents        "Have it signed": one row with every word of the form, and a code if none is in use
  POST /consents/{id}/paper, /end     signed on paper; not needed, withdrawn or a mistake
  GET  /consents/{id}                 one form with its signature, to read or print
  POST /tablet/sign, /tablet/question the patient's two answers, with the key of the check-in (tablet.py)
  GET/PUT /clinic/consents, GET /consent-forms, PUT /consent-forms/{form}     Settings

THE TABLET NAMES A FORM ONLY BY THE MARK OF ITS WORDS (`consent_forms.mark`), looked up among the forms of its own check-in: no number of a patient, a visit or a form, and a form whose words, eye or row
changed while somebody was reading cannot be signed. What was signed never changes (trigger consent_rules). Nothing here holds up a treatment or the signature of a note: the staff are told, they decide."""
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, config, consent_forms as cf, db, join_charts, physician_drafts, tablet
from .main import CLINICAL, FRONT, _patient_exists, app, conn_for
from .textcheck import required_text

CLOSED = ("signed", "billed")
NOT_APPROVED = "The wording of this form is only our example. An administrator enters the wording your doctor and lawyer approved, in Settings."
GONE = "This form has changed meanwhile. Please ask the staff."


def _clinic(conn) -> dict:
    return conn.execute("SELECT consent_forms, tablet_checkin FROM clinics WHERE clinic_id = current_clinic()").fetchone()


def _texts(conn) -> dict:
    """{form: {title, sheet, statement, example, approved_by, sides, ...}}: the clinic's own wording where there is one."""
    own = {t["form"]: t for t in conn.execute("SELECT DISTINCT ON (form) * FROM consent_texts ORDER BY form, saved_at DESC, text_id").fetchall()}
    return {k: {**f, **({"sheet": own[k]["sheet"], "statement": own[k]["statement"], "approved_by": own[k]["approved_by"], "saved_at": own[k]["saved_at"], "example": False} if k in own
                        else {"approved_by": None, "saved_at": None, "example": True})} for k, f in cf.FORMS.items()}


def rows(conn, pid) -> list[dict]:
    return conn.execute("SELECT c.*, c.signed_at::date AS signed_on, v.status = 'cancelled' AS cancelled, c.patient_name IS NOT NULL AND c.patient_name <> p.first_name || ' ' || p.last_name "
                        "AND NOT EXISTS (SELECT 1 FROM former_identities f WHERE f.patient_id = c.patient_id AND f.first_name || ' ' || f.last_name = c.patient_name) AS others_name, u.full_name AS asked_name, r.full_name AS recorded_name, x.full_name AS ended_name FROM consents c JOIN patients p ON p.patient_id = c.patient_id JOIN encounters v ON v.encounter_id = c.encounter_id JOIN users u ON u.user_id = c.asked_by LEFT JOIN users r ON r.user_id = c.recorded_by "
                        "LEFT JOIN users x ON x.user_id = c.ended_by WHERE c.patient_id = %s ORDER BY c.asked_at DESC, c.consent_id", (pid,)).fetchall()


def _treatments(conn, pid) -> list[dict]:
    return conn.execute("SELECT code, name, drug, eye, done_on, encounter_id FROM treatments WHERE patient_id = %s AND removed_at IS NULL ORDER BY done_on DESC, treatment_id", (pid,)).fetchall()


def _of_note(conn, e, given, orders=True) -> list[dict]:
    """What today's note bills (and orders), from the newest working copy, else the draft."""
    d = physician_drafts._latest_rev(conn, e["encounter_id"]) or conn.execute("SELECT content FROM notes WHERE encounter_id = %s AND kind IN ('ai_draft', 'signed') ORDER BY version DESC LIMIT 1", (e["encounter_id"],)).fetchone()
    if not d:
        return []
    c, last = d["content"], {}
    for t in given:
        if t["code"] in (None, "67028") and t["drug"] and t["done_on"] < e["date_of_service"]:
            last.setdefault(t["eye"], t["drug"])
    return cf.of_note([_Code(**{k: p.get(k) for k in ("code", "description", "modifiers")}) for p in (c.get("billing") or {}).get("procedures") or []], [_Given(**{k: x.get(k) for k in ("code", "eye", "drug")}) for x in c.get("treatments") or []], last) + \
        [n for o in (c.get("orders") or [] if orders else []) if o.get("kind") == "procedure" for n in cf.named(o.get("title") or "", o.get("eye"))]


class _Code(BaseModel):
    code: str
    description: str | None = ""
    modifiers: list[str] | None = []


class _Given(BaseModel):
    code: str
    eye: str
    drug: str | None = None


def _needs(conn, e, given) -> list[dict]:
    """What today is about: the note, orders that are still open, the reason of the visit and of its booking. Only ever offered."""
    out = _of_note(conn, e, given)
    for t in conn.execute("SELECT title, eye FROM tasks WHERE patient_id = %s AND kind = 'order' AND status = 'open' ORDER BY created_at, task_id", (e["patient_id"],)).fetchall():
        out += cf.named(t["title"], t["eye"])
    return out + cf.of_visit(e["chief_complaint"], [a["reason"] for a in conn.execute("SELECT reason FROM appointments WHERE encounter_id = %s", (e["encounter_id"],)).fetchall()])


def _can(e, today) -> bool:
    """Forms are signed while the patient is here: an open visit, or one of today that the doctor has signed already."""
    return e["status"] in tablet.OPEN or e["status"] in CLOSED and e["date_of_service"] == today


def _visit(conn, pid, visit, lock="") -> dict | None:
    if visit:
        e = conn.execute("SELECT * FROM encounters WHERE encounter_id = %s AND patient_id = %s" + lock, (visit, pid)).fetchone()
        if not e:
            raise HTTPException(404, "encounter not found")
        return e
    return conn.execute("SELECT * FROM encounters WHERE patient_id = %s AND (status IN ('queued', 'in-progress') OR status IN ('signed', 'billed') AND date_of_service = current_date) "
                        "ORDER BY date_of_service = current_date DESC, status IN ('signed', 'billed'), date_of_service DESC, created_at DESC, encounter_id LIMIT 1" + lock, (pid,)).fetchone()


@app.get("/patients/{patient_id}/consents")
def of_patient(patient_id: UUID, visit: UUID | None = None, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    _patient_exists(conn, patient_id)
    found, e, today, on = rows(conn, patient_id), _visit(conn, patient_id, visit), db.today(conn), _clinic(conn)["consent_forms"]
    audit.read(conn, "consents", found, "consent_id")
    here = on and e and _can(e, today)
    given = _treatments(conn, patient_id) if here else []
    lines = cf.lines(_needs(conn, e, given), found, given, today, e["encounter_id"], bool(join_charts.mixed_up(conn, patient_id, "provider"))) if here else []
    return {"on": on, "visit": e["encounter_id"] if here else None, "lines": lines, "code": tablet.live_code(conn, e["encounter_id"]) if any(x["state"] == "waiting" for x in lines) else None,
            "forms": [{k: f[k] for k in ("form", "title", "sides")} for f in cf.FORMS.values()] if here else [],
            "interpreter": _interpreter(conn, patient_id),
            "signed": [as_line(r) for r in found if r["signed_at"]]}


def _interpreter(conn, pid) -> bool:
    """On the chart, or the patient's newest answer on the tablet that the front desk has not taken over yet (also when the form comes with a code of its own, later)."""
    if conn.execute("SELECT needs_interpreter FROM patients WHERE patient_id = %s", (pid,)).fetchone()["needs_interpreter"]:
        return True
    r = conn.execute("SELECT answers -> 'contact' ->> 'needs_interpreter' AS said FROM tablet_checkins WHERE patient_id = %s AND contact_at IS NULL AND answers -> 'contact' ->> 'needs_interpreter' IS NOT NULL ORDER BY made_at DESC, checkin_id LIMIT 1", (pid,)).fetchone()
    return bool(r) and r["said"] == "true"


def as_line(r) -> dict:
    return {"id": r["consent_id"], **{k: r[k] for k in ("title", "eye", "signed_on", "signed_how", "signer", "relation", "doctor", "example", "ended_kind", "ended_why")}}


class AskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    form: str = Field(max_length=40)
    eye: Literal["OD", "OS", "OU", "NA"]
    visit: UUID | None = None
    talked: bool = False                                     # the patient wanted to ask something, and somebody of ours has answered


def _insert(conn, user, e, form, eye, text):
    doctor = conn.execute("SELECT full_name FROM users WHERE user_id = %s", (e["provider_id"],)).fetchone()["full_name"]
    conn.execute("INSERT INTO consents (patient_id, encounter_id, form, eye, title, sheet, statement, example, doctor, asked_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                 (e["patient_id"], e["encounter_id"], form, eye, text["title"], text["sheet"], text["statement"], text["example"], doctor, user["sub"]))


def _usable(text) -> bool:
    return not (text["example"] and config.mode() == "production")


@app.post("/patients/{patient_id}/consents", status_code=201)
def ask(patient_id: UUID, body: AskIn, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """One press: this form waits on the tablet. The code is the one the patient has for the questions already, or a new one that opens the forms alone. Look it up with GET (codes stand in no saved answer)."""
    _patient_exists(conn, patient_id)
    e, f = _visit(conn, patient_id, body.visit, " FOR UPDATE"), cf.FORMS.get(body.form)
    if not f or (body.eye == "NA") != (f["sides"] is None) or body.eye == "OU" and f["sides"] != "any":
        raise HTTPException(422, "this form needs one eye" if f and f["sides"] == "one" else "this form does not exist for this eye")
    if not _clinic(conn)["consent_forms"]:
        raise HTTPException(409, "Consent forms are switched off in Settings.")
    if not e or not _can(e, db.today(conn)):
        raise HTTPException(409, "Forms are signed while the patient is here. Check the patient in first.")
    if join_charts.mixed_up(conn, patient_id, "provider"):
        raise HTTPException(409, "Two people may share this chart. Sort that out before anybody signs.")
    if not _usable(text := _texts(conn)[body.form]):
        raise HTTPException(409, NOT_APPROVED)
    old = conn.execute("SELECT * FROM consents WHERE encounter_id = %s AND form = %s AND eye = %s AND signed_at IS NULL AND ended_at IS NULL FOR UPDATE", (e["encounter_id"], body.form, body.eye)).fetchone()
    if old and (old["sheet"], old["statement"]) != (text["sheet"], text["statement"]):      # the clinic has changed the wording since
        conn.execute("UPDATE consents SET ended_at = now(), ended_by = %s, ended_kind = 'not needed' WHERE consent_id = %s", (user["sub"], old["consent_id"]))
        old = None
    if not old:
        _insert(conn, user, e, body.form, body.eye, text)
    elif old["question_at"]:
        if not body.talked:                                  # an older page that still says "not signed": the wish to ask must not vanish with that press
            raise HTTPException(409, "The patient wants to ask something before signing. Talk with them first.")
        conn.execute("UPDATE consents SET question_at = NULL WHERE consent_id = %s", (old["consent_id"],))
    tablet.for_forms(conn, user, e)
    return {"ok": True}


def general(conn, user, e) -> None:
    """At check-in on the tablet: the general form, when none of this patient counts any more. The only one nobody has to ask for."""
    if not _clinic(conn)["consent_forms"] or not _usable(text := _texts(conn)["general"]) or join_charts.mixed_up(conn, e["patient_id"], "provider"):
        return
    if not any(cf.stands(r, "general", "NA", db.today(conn), [], e["encounter_id"]) is None for r in rows(conn, e["patient_id"])):
        _insert(conn, user, e, "general", "NA", text)


def _one(conn, consent_id) -> dict:
    """The form, locked in the order of every route: visit first."""
    if not (at := conn.execute("SELECT encounter_id FROM consents WHERE consent_id = %s", (consent_id,)).fetchone()):
        raise HTTPException(404, "form not found")
    e = conn.execute("SELECT * FROM encounters WHERE encounter_id = %s FOR SHARE", (at["encounter_id"],)).fetchone()
    return {**conn.execute("SELECT * FROM consents WHERE consent_id = %s FOR UPDATE", (consent_id,)).fetchone(), "can": _can(e, db.today(conn))}


_NAME = "(SELECT first_name || ' ' || last_name FROM patients p WHERE p.patient_id = consents.patient_id)"


@app.post("/consents/{consent_id}/paper")
def on_paper(consent_id: UUID, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """The patient has signed the printed form. The sheet itself is kept by the clinic."""
    r = _one(conn, consent_id)
    if r["signed_at"] or r["ended_at"]:
        raise HTTPException(409, "This form has been signed or taken back meanwhile.")
    if not r["can"]:
        raise HTTPException(409, "Forms are signed while the patient is here. Check the patient in first.")      # it is written down with today's day
    if join_charts.mixed_up(conn, r["patient_id"], "provider"):
        raise HTTPException(409, "Two people may share this chart. Sort that out before anybody signs.")
    conn.execute(f"UPDATE consents SET signed_at = now(), signed_how = 'paper', question_at = NULL, recorded_by = %s, patient_name = {_NAME} WHERE consent_id = %s", (user["sub"], consent_id))
    return {"ok": True}


class EndIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["not needed", "withdrawn", "mistake"]
    why: required_text(3, 500) | None = None


@app.post("/consents/{consent_id}/end")
def end(consent_id: UUID, body: EndIn, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """Nobody has signed yet and nobody needs to; or the patient has changed their mind; or it was signed by mistake (wrong eye, wrong person). It stays on file and counts no more."""
    r = _one(conn, consent_id)
    if r["ended_at"] or (body.kind == "not needed") != (r["signed_at"] is None):
        raise HTTPException(409, "This form has been signed or taken back meanwhile.")
    why = None
    if body.kind != "not needed":
        if user["role"] not in CLINICAL:
            raise HTTPException(403, "A technician or doctor takes a signed form back.")
        if not (why := body.why):
            raise HTTPException(422, "write the reason")
    conn.execute("UPDATE consents SET ended_at = now(), ended_by = %s, ended_kind = %s, ended_why = %s WHERE consent_id = %s", (user["sub"], body.kind, why, consent_id))
    return {"ok": True}


@app.get("/consents/{consent_id}")
def one(consent_id: UUID, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """One form with every word that was signed, to read or print; not signed yet: to sign on paper."""
    r = conn.execute("SELECT c.*, c.signed_at::date AS signed_on, r.full_name AS recorded_name, x.full_name AS ended_name, p.first_name || ' ' || p.last_name AS name_now, p.first_name, p.last_name, p.dob, k.name AS clinic FROM consents c JOIN patients p ON p.patient_id = c.patient_id "
                     "JOIN clinics k ON k.clinic_id = c.clinic_id LEFT JOIN users r ON r.user_id = c.recorded_by LEFT JOIN users x ON x.user_id = c.ended_by WHERE c.consent_id = %s", (consent_id,)).fetchone()
    if not r:
        raise HTTPException(404, "form not found")
    audit.read(conn, "consents", [r], "consent_id")
    return {**{k: r[k] for k in ("consent_id", "patient_id", "title", "eye", "sheet", "statement", "example", "doctor", "signed_at", "signed_on", "signed_how", "signer", "signer_is", "relation", "interpreter", "recorded_name",
                                 "ended_at", "ended_kind", "ended_why", "ended_name", "first_name", "last_name", "dob", "clinic")}, "name": r["patient_name"] or r["name_now"], "drawn": cf.drawn(r["ink"])}


# ---------- the tablet ----------

def waiting(conn, t) -> list[dict]:
    """What the patient of this check-in still has to read and sign. Nothing while two people may share the chart."""
    if not t["consent_forms"] or join_charts.mixed_up(conn, t["patient_id"], "provider"):
        return []
    return cf.on_tablet(conn.execute("SELECT * FROM consents WHERE encounter_id = %s AND patient_id = %s AND signed_at IS NULL AND ended_at IS NULL", (t["encounter_id"], t["patient_id"])).fetchall(), _called(conn, t))


def _called(conn, t) -> str:
    return conn.execute("SELECT first_name || ' ' || last_name AS name FROM patients WHERE patient_id = %s", (t["patient_id"],)).fetchone()["name"]


def who_signs(conn, t) -> dict:
    """minor: somebody else signs. interpreter: the page is in English only, so the person who translated is named."""
    b, now = t["dob"], db.today(conn)
    return {"minor": now.year - b.year - ((now.month, now.day) < (b.month, b.day)) < 18, "interpreter": _interpreter(conn, t["patient_id"])}


def _named(conn, t, mark):
    name = _called(conn, t)                                  # the name stood on the page: a chart that was joined, separated or corrected meanwhile is another form
    return next((r for r in conn.execute("SELECT * FROM consents WHERE encounter_id = %s AND patient_id = %s FOR UPDATE", (t["encounter_id"], t["patient_id"])).fetchall() if cf.mark(r, r["patient_name"] or name) == mark), None)


def _key_on(conn, t):
    conn.execute("UPDATE tablet_checkins SET key_until = clock_timestamp() + make_interval(mins => %s) WHERE checkin_id = %s", (tablet.KEY_MINUTES, t["checkin_id"]))


@app.post("/tablet/sign")
def sign(body: cf.SignIn, who: bytes = Depends(tablet._bearer)):
    found, scope = tablet._mine(who, "/tablet/sign")
    with auth.db_required("tablet"), scope as conn:
        t = tablet._row(conn, found)
        r = _named(conn, t, body.mark)
        if r and r["signed_how"] == "tablet" and not r["ended_at"] and r["ink"] == body.ink:      # the answer was lost: it is signed
            return {"forms": waiting(conn, t)}
        if not r or not t["consent_forms"] or join_charts.mixed_up(conn, t["patient_id"], "provider") or r["signed_at"] or r["ended_at"] or r["question_at"]:
            raise HTTPException(409, GONE)
        if no := cf.refused(body, **who_signs(conn, t)):
            raise HTTPException(422, no)
        conn.execute(f"UPDATE consents SET signed_at = now(), signed_how = 'tablet', signer = CASE WHEN %(is)s = 'patient' THEN {_NAME} ELSE %(signer)s END, signer_is = %(is)s, relation = %(rel)s, interpreter = %(int)s, ink = %(ink)s, patient_name = {_NAME} "
                     "WHERE consent_id = %(id)s", {"is": body.signer_is, "signer": body.signer, "rel": body.relation if body.signer_is == "representative" else None, "int": body.interpreter or None, "ink": Jsonb(body.ink), "id": r["consent_id"]})
        _key_on(conn, t)
        return {"forms": waiting(conn, t)}


class QuestionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mark: str = Field(max_length=32)


@app.post("/tablet/question")
def question(body: QuestionIn, who: bytes = Depends(tablet._bearer)):
    """"I want to ask something first": nothing is signed, and the staff see it in the patient's line."""
    found, scope = tablet._mine(who, "/tablet/question")
    with auth.db_required("tablet"), scope as conn:
        t = tablet._row(conn, found)
        r = _named(conn, t, body.mark)
        if r and r["signed_at"] and not r["ended_at"]:       # the answer to "Sign" was lost, and now the patient is not sure any more
            raise HTTPException(409, "This form is signed already. If you have a question or changed your mind, please tell the staff now: they can take it back.")
        if not r or r["ended_at"]:
            raise HTTPException(409, GONE)
        conn.execute("UPDATE consents SET question_at = coalesce(question_at, now()) WHERE consent_id = %s", (r["consent_id"],))
        _key_on(conn, t)
        return {"forms": waiting(conn, t)}


@app.post("/tablet/here")
def here(who: bytes = Depends(tablet._bearer)):
    """Somebody reads slowly, or an interpreter reads the page out: the key stays good while the page is used."""
    found, scope = tablet._mine(who, "/tablet/here")
    with auth.db_required("tablet"), scope as conn:
        _key_on(conn, tablet._row(conn, found))
        return {"ok": True}


# ---------- signing the note ----------

def at_signing(conn, e) -> list[str]:
    """One quiet line per treatment of this note without a signed form. It asks nothing and holds nothing up. Everything is as of the day of the visit: a form signed later was not signed for it."""
    if not _clinic(conn)["consent_forms"]:
        return []
    day = e["date_of_service"]
    given = [t for t in _treatments(conn, e["patient_id"]) if t["done_on"] <= day]
    need = _of_note(conn, e, given, orders=False)
    found = cf.lines(need, [r for r in audit.read(conn, "consents", rows(conn, e["patient_id"]), "consent_id") if not r["signed_on"] or r["signed_on"] <= day], given, day, e["encounter_id"], bool(join_charts.mixed_up(conn, e["patient_id"], "provider"))) if need else []
    return cf.unsigned(found)


# ---------- Settings ----------

class SwitchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool


@app.get("/clinic/consents", dependencies=[Depends(auth.require_role(*FRONT))])
def switch(conn=conn_for):
    return {"on": _clinic(conn)["consent_forms"], "examples": sum(f["example"] for f in _texts(conn).values())}


@app.put("/clinic/consents", dependencies=[Depends(auth.require_role("admin"))])
def set_switch(body: SwitchIn, conn=conn_for):
    c = conn.execute("UPDATE clinics SET consent_forms = %s WHERE clinic_id = current_clinic() RETURNING clinic_id", (body.on,)).fetchone()
    audit.event(conn, "ADMIN", "clinics", c["clinic_id"], {"consent_forms": body.on})
    return switch(conn)


@app.get("/consent-forms", dependencies=[Depends(auth.require_role("admin"))])
def forms(conn=conn_for):
    return [{k: f[k] for k in ("form", "title", "sheet", "statement", "example", "approved_by", "saved_at", "good_days", "once")} for f in _texts(conn).values()]


class TextIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sheet: required_text(50, 20000)
    statement: required_text(20, 3000)
    approved_by: required_text(3, 200)


@app.put("/consent-forms/{form}")
def save_text(form: str, body: TextIn, user=Depends(auth.require_role("admin")), conn=conn_for):
    """The clinic's approved wording. What was signed before keeps the words it was signed with; what waits on a tablet goes on with the old ones until it is asked for again."""
    if form not in cf.FORMS:
        raise HTTPException(404, "form not found")
    conn.execute("INSERT INTO consent_texts (form, sheet, statement, approved_by, saved_by) VALUES (%s, %s, %s, %s, %s)", (form, body.sheet, body.statement, body.approved_by, user["sub"]))
    return forms(conn)
