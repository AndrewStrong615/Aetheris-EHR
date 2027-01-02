"""The patient checks in on the clinic's tablet (migration 071). Switched on per clinic in Settings.

Checking somebody in at the front desk makes an 8 digit code. The tablet is NOT signed in: /tablet asks for the code, then for the birthday, and then shows this one patient the questions.
  POST /tablet/start    {"code"}        the code is right: a token, which says nothing about anybody
  POST /tablet/open     {"dob"}         the birthday is right: a key for this one check-in, the patient's first name and what is already known
  PUT  /tablet/answers  (the key)       everything answered so far; goes nowhere but into this check-in
  POST /tablet/sign, /tablet/question   a consent form that waits for this patient (consents.py)
  POST /tablet/done     (the key)       finished: the key is worth nothing any more

WHAT A TABLET IN A PATIENT'S HAND CAN DO: read and answer its own check-in, nothing else. No route here takes a number of a patient, a visit or a check-in: whose it is follows from the key alone.
Nothing of the patient is sent before code and birthday are both right, not even that the code belongs to somebody; five wrong birthdays end the code. The answers never change the chart by
themselves. A technician or doctor looks at the lines that differ from it and puts them there with one press (POST /tablet-checkins/{id}/review); until then every drug check reads them as said,
not checked (`words`), because "allergic to sulfa" must not wait for that press. EVERY check-in nobody has looked at counts, not only the newest: a visit can have two codes, a patient two visits or
two charts. One is settled by the press on another only if its answers really stood in the boxes of that other one (`shown["from"]`).
A check-in ends when the patient is done or the visit is over: signed, cancelled, or the patient has left (`at_end`). What nobody has looked at by then is a task.

Staff: POST /encounters/{id}/tablet (a new code), GET /patients/{id}/history, POST /patients/{id}/history, POST /tablet-checkins/{id}/review, .../contact; GET and PUT /clinic/tablet."""
import hashlib
import hmac
import secrets
from uuid import UUID, uuid4

import psycopg
from fastapi import BackgroundTasks, Depends, Header, HTTPException, Request
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field
import datetime as dt

from . import audit, auth, checkin_answers as ca, db, join_charts, next_time, outside_records, summary, told_meds_routes, urgent
from .main import CLINICAL, FRONT, _patient_exists, _reminders_met, _task, app, conn_for

TRIES = 5                        # wrong birthdays
KEY_MINUTES = 15                 # without a word from the tablet; the page itself asks for the birthday again after three minutes
UNKNOWN = "That code is not in use. Please ask at the front desk."
OPEN = ("queued", "in-progress")
TASK = "Look at what the patient answered at check-in"
CONTACT_TASK = "The patient wrote new contact details on the tablet"


def _hash(what: str) -> bytes:
    return hashlib.sha256(what.encode()).digest()


def _hmac(kind: str, what) -> bytes:
    return hmac.new(auth._secret().encode(), f"tablet {kind} {what}".encode(), hashlib.sha256).digest()


def code_of(checkin_id) -> str:
    """The 8 digits belong to the row and are worked out anew whenever the front desk looks: they are stored nowhere."""
    return f"{int.from_bytes(_hmac('code', checkin_id)[:8], 'big') % 10**8:08d}"


# ---------- the tablet: nobody is signed in ----------

class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StartIn(_In):
    code: str = Field(max_length=40)


class OpenIn(_In):
    dob: dt.date


def _bearer(authorization: str = Header("")) -> bytes:
    return _hash(authorization.removeprefix("Bearer "))


def _find(hash_: bytes) -> dict:
    with auth.db_required("tablet"), db.connect() as conn:
        row = conn.execute("SELECT * FROM tablet_row(%s)", (hash_,)).fetchone()
    if not row:
        raise HTTPException(401, "please start again")
    return row


class _Scope:
    """The clinic's rows for one request of a tablet. The access log says that nobody of the staff was there (no user), and which route it was."""

    def __init__(self, clinic, route):
        self.inner, self.route = db.scoped(clinic, ""), route

    def __enter__(self):
        self.conn = self.inner.__enter__()
        audit.track(self.conn, audit.Request(None, self.route, False))
        return self.conn

    def __exit__(self, *exc):
        audit.track(self.conn, None)
        return self.inner.__exit__(*exc)


@app.post("/tablet/start")
def tablet_start(body: StartIn, request: Request):
    code, token = "".join(c for c in body.code if c in "0123456789"), secrets.token_urlsafe(32)
    with auth.db_required("tablet"), db.connect() as conn:
        state = conn.execute("SELECT tablet_start(%s, %s, %s) AS s", (_hmac("hash", code), _hash(token), _hmac("who", auth.client_ip(request)).hex())).fetchone()["s"]
    if state == "wait":
        raise HTTPException(429, "Too many wrong codes. Please ask at the front desk.")
    if state != "ok":
        raise HTTPException(404, UNKNOWN)
    return {"token": token}


def _row(conn, found, who=None) -> dict:
    """The check-in as long as it can still be filled in. The visit is locked first, as in every route: what arrives while it is being signed is stored before the signature looks at it, or refused.
    who: the key of a tablet that asks once more whether it is done, because it never heard the answer."""
    conn.execute("SELECT 1 FROM encounters WHERE encounter_id = (SELECT encounter_id FROM tablet_checkins WHERE checkin_id = %s) FOR SHARE", (found["checkin_id"],))
    t = conn.execute("SELECT t.*, e.status AS visit, p.dob, p.first_name, p.sex, c.tablet_checkin, c.consent_forms, t.code_until > clock_timestamp() AS fresh FROM tablet_checkins t JOIN encounters e USING (encounter_id, clinic_id) "
                     "JOIN patients p ON p.patient_id = t.patient_id JOIN clinics c ON c.clinic_id = t.clinic_id WHERE t.checkin_id = %s FOR UPDATE OF t", (found["checkin_id"],)).fetchone()
    if t and who and t["done_at"] and t["key_hash"] == who:
        return t
    if not t or t["done_at"] or t["closed_at"] or t["reviewed_at"] or not (
            t["consent_forms"] and t["visit"] in (*OPEN, "signed", "billed") if t["forms_only"] else t["tablet_checkin"] and t["visit"] in OPEN):      # forms are also signed when the doctor has finished the note
        raise HTTPException(401, "please start again")
    return t


@app.post("/tablet/open")
def tablet_open(body: OpenIn, who: bytes = Depends(_bearer)):
    found = _find(who)
    with auth.db_required("tablet"), _Scope(found["clinic_id"], "/tablet/open") as conn:
        t = _row(conn, found)
        if t["token_hash"] != who or not t["fresh"]:
            raise HTTPException(401, "please start again")
        right = body.dob == t["dob"]
        if right:
            key = secrets.token_urlsafe(32)
            forms = {"forms": consents.waiting(conn, t), **consents.who_signs(conn, t), "forms_only": t["forms_only"]}
            answer = {"key": key, **forms, **({"first_name": t["first_name"], "shown": {}} if t["forms_only"] else _known(conn, t))}      # only to sign: nothing of the chart is sent
            shown = answer.pop("shown")
            conn.execute("UPDATE tablet_checkins SET key_hash = %s, key_until = clock_timestamp() + make_interval(mins => %s), opened_at = coalesce(opened_at, now()), wrong = 0, shown = %s WHERE checkin_id = %s",
                         (_hash(key), KEY_MINUTES, Jsonb(shown), t["checkin_id"]))
            return answer
        left = TRIES - t["wrong"] - 1
        conn.execute("UPDATE tablet_checkins SET wrong = wrong + 1, closed_at = CASE WHEN %s THEN now() END WHERE checkin_id = %s", (left <= 0, t["checkin_id"]))
    raise HTTPException(403, "That is not the birthday we have. Please try again." if left > 0 else "That is not the birthday we have. Please ask at the front desk.")      # after the transaction, or the wrong one would not be counted


def _unread(conn, pid) -> list[dict]:
    """The answers nobody has looked at, the newest first. Somebody is at it now (`filling`) only while the tablet's key is good: a tablet that was put down never holds anything up."""
    return conn.execute("SELECT t.*, t.done_at IS NULL AND t.closed_at IS NULL AND t.key_until > clock_timestamp() AND e.status IN ('queued', 'in-progress') AS filling FROM tablet_checkins t JOIN encounters e USING (encounter_id, clinic_id) "
                        "WHERE t.patient_id = %s AND t.answers IS NOT NULL AND t.reviewed_at IS NULL ORDER BY t.made_at DESC, t.checkin_id", (pid,)).fetchall()


def _from(t) -> list[str]:
    """The earlier check-ins whose answers stood in the boxes of this one."""
    return (t["shown"] or {}).get("from") or []


def _of_last_time(said, problems) -> dict:
    """The history as it may stand in the boxes. A disease that is not on the problem list any more (ended, or entered by mistake) is asked anew, and so is a pregnancy, always."""
    s = ca.Said(**said).model_dump()
    for part in ("health", "eyes"):
        still = [k for k in s[part] if k != "pregnant" and ca._has(k, problems)]
        s[part + "_none"] = s[part + "_none"] and set(s[part]) <= {*still, "pregnant"}
        s[part] = still
    if not any(ca._plain(s["other"]) == ca._plain(p["description"]) for p in problems):
        s["other"] = ""
    return s


def _known(conn, t) -> dict:
    """What the patient sees of the own record: the contact details, the two lists by name, the answers of last time. Never a note, a diagnosis of a doctor, a reading or why a line stands there.
    mine: the answers were given at this very check-in; else the page saves them once, or nobody would have given them. shown: what stood in the boxes, for the row."""
    pid = t["patient_id"]
    p = audit.read(conn, "patients", conn.execute(f"SELECT patient_id, {', '.join(ca.CONTACT)}, needs_interpreter, insurance_payer_id FROM patients WHERE patient_id = %s", (pid,)).fetchall(), "patient_id")[0]
    # a chart that may hold two people, or a person who may have two charts: nothing of it is shown, everything is asked
    quiet = bool(join_charts.mixed_up(conn, pid, "provider") or join_charts.look_alikes(conn, pid))
    lists = {"medications": [], "allergies": []}
    if not quiet:
        lists["medications"] = [{"id": str(m["med_id"]), "name": m["name"], "eye": m["eye"], "how": m["sig"] or ""} for m in audit.read(conn, "medications", conn.execute(
            "SELECT * FROM medications WHERE patient_id = %s AND status = 'active' AND use_kind IS DISTINCT FROM 'not using' ORDER BY recorded_at, med_id", (pid,)).fetchall(), "med_id")]
        lists["allergies"] = [{"id": str(a["allergy_id"]), "substance": a["substance"]} for a in audit.read(conn, "allergies", conn.execute(
            "SELECT * FROM allergies WHERE patient_id = %s AND removed_at IS NULL ORDER BY recorded_at, allergy_id", (pid,)).fetchall(), "allergy_id")]
    contact = {**{k: "" if quiet else p[k] or "" for k in ca.CONTACT}, "needs_interpreter": None if quiet else p["needs_interpreter"]}
    before, last, shown, mine = t["answers"], None, t["shown"] or {}, t["answers"] is not None
    if not mine:
        shown = {"from": [], "contact": contact}
    if not quiet:
        last = _newest(conn, pid)
        if before is None and (x := next(iter(_unread(conn, pid)), None)):      # answered before, and nobody has looked at it yet: nobody types it twice
            new = {"contact": x["answers"]["contact"], "insurance": x["answers"]["insurance"]} if x["contact_at"] is None else {"contact": {}, "insurance": None}
            before = {**x["answers"], **new, "reason": x["answers"]["reason"] if x["encounter_id"] == t["encounter_id"] else "", "history": {**x["answers"]["history"], "health": [k for k in x["answers"]["history"]["health"] if k != "pregnant"]}}
            shown["from"] = [str(x["checkin_id"]), *_from(x)]
    problems = conn.execute("SELECT * FROM problems WHERE patient_id = %s AND status = 'active' ORDER BY recorded_at, problem_id", (pid,)).fetchall() if last else []
    age = (db.today(conn) - t["dob"]).days / 365.25
    return {"first_name": t["first_name"], "quiet": quiet, "ask_pregnant": t["sex"] == "F" and 12 <= age < 56, "contact": contact, "mine": mine,
            "insured": None if quiet else bool((p["insurance_payer_id"] or "").strip()), **lists, "history": _of_last_time(last["said"], problems) if last else None, "answers": before,
            "shown": {"from": shown["from"], "contact": shown["contact"], **({} if quiet else {k: [x["id"] for x in lists[k]] for k in lists})}}


def _mine(who: bytes, route):
    """(check-in, scope) for the key of an open check-in. The birthday was right a moment ago, or the key is not valid."""
    found = _find(who)
    if not found["opened"]:
        raise HTTPException(401, "please start again")
    return found, _Scope(found["clinic_id"], route)


@app.put("/tablet/answers")
def tablet_answers(body: ca.Answers, who: bytes = Depends(_bearer)):
    """Everything answered so far, again and again while the patient goes on. `urgent`: words that should not wait for the technician (call_words); the page says to tell somebody now."""
    found, scope = _mine(who, "/tablet/answers")
    with auth.db_required("tablet"), scope as conn:
        t = _row(conn, found)
        if t["forms_only"]:
            raise HTTPException(409, "there is nothing to answer here")
        conn.execute("UPDATE tablet_checkins SET answers = %s, saved_at = now(), key_until = clock_timestamp() + make_interval(mins => %s) WHERE checkin_id = %s", (Jsonb(body.model_dump(mode="json")), KEY_MINUTES, t["checkin_id"]))
        t["answers"] = body.model_dump(mode="json")
        return {"urgent": bool(urgent.strong_words(conn, t["encounter_id"], body.reason)), "forms": consents.waiting(conn, t), **consents.who_signs(conn, t)}


@app.post("/tablet/done")
def tablet_done(who: bytes = Depends(_bearer)):
    found, scope = _mine(who, "/tablet/done")
    with auth.db_required("tablet"), scope as conn:
        t = _row(conn, found, who)
        if t["answers"] is None and not t["forms_only"]:
            raise HTTPException(409, "nothing has been answered yet")
        told = {"urgent": bool(t["answers"] and urgent.strong_words(conn, t["encounter_id"], t["answers"].get("reason")))}
        if not t["done_at"]:
            if left := consents.waiting(conn, t):      # the staff asked for one while the patient was answering
                return {**told, "forms": left, **consents.who_signs(conn, t)}
            conn.execute("UPDATE tablet_checkins SET done_at = now() WHERE checkin_id = %s", (t["checkin_id"],))
        return {**told, "forms": []}


# ---------- the front desk ----------

@app.get("/clinic/tablet", dependencies=[Depends(auth.require_role(*FRONT, "admin"))])
def tablet_switch(conn=conn_for):
    return {"on": conn.execute("SELECT tablet_checkin FROM clinics WHERE clinic_id = current_clinic()").fetchone()["tablet_checkin"]}


class SwitchIn(_In):
    on: bool


@app.put("/clinic/tablet", dependencies=[Depends(auth.require_role("admin"))])
def set_tablet_switch(body: SwitchIn, conn=conn_for):
    c = conn.execute("UPDATE clinics SET tablet_checkin = %s WHERE clinic_id = current_clinic() RETURNING clinic_id", (body.on,)).fetchone()
    audit.event(conn, "ADMIN", "clinics", c["clinic_id"], {"tablet_checkin": body.on})
    return {"on": body.on}


def make(conn, user, e) -> None:
    """A code for this visit, when the clinic uses the tablet. An older one of the visit is over; what was answered with it stays until somebody has looked at it. What was answered at home (portal.py) is not asked again."""
    answered = e["status"] in OPEN and portal.brought(conn, e)
    if not conn.execute("SELECT tablet_checkin FROM clinics WHERE clinic_id = current_clinic()").fetchone()["tablet_checkin"] or e["status"] not in OPEN:
        return
    if not answered:
        _insert(conn, user, e)
    consents.general(conn, user, e)


def _insert(conn, user, e, forms_only=False) -> None:
    conn.execute("UPDATE tablet_checkins SET closed_at = now() WHERE encounter_id = %s AND done_at IS NULL AND closed_at IS NULL", (e["encounter_id"],))
    for _ in range(5):
        new = uuid4()
        try:
            with conn.transaction():
                conn.execute("INSERT INTO tablet_checkins (checkin_id, patient_id, encounter_id, code_hash, made_by, forms_only) VALUES (%s, %s, %s, %s, %s, %s)",
                             (new, e["patient_id"], e["encounter_id"], _hmac("hash", code_of(new)), user["sub"], forms_only))
            return
        except psycopg.errors.UniqueViolation:      # the same 8 digits are in use somewhere
            continue
    raise HTTPException(503, "no code could be made: try again")


def _live(conn, visit):
    """The code of this visit that opens something now."""
    return conn.execute("SELECT t.* FROM tablet_checkins t JOIN encounters e USING (encounter_id, clinic_id) JOIN clinics c ON c.clinic_id = t.clinic_id WHERE t.encounter_id = %s AND t.done_at IS NULL AND t.closed_at IS NULL AND t.reviewed_at IS NULL "
                        "AND t.code_until > clock_timestamp() AND CASE WHEN t.forms_only THEN c.consent_forms ELSE c.tablet_checkin AND e.status IN ('queued', 'in-progress') END", (visit,)).fetchone()


def for_forms(conn, user, e) -> None:
    """A consent form waits for this patient: the code they have for the questions shows it too, at the end. Without one (answered already, or the clinic does not ask on the tablet): a code that opens the forms alone.
    So does a patient who never began the questions and is past the technician: the doctor wants a signature now, not the questions of the waiting room."""
    t = _live(conn, e["encounter_id"])
    if not t or not t["forms_only"] and t["answers"] is None and not t["key_hash"] and e["intake_done_at"]:
        _insert(conn, user, e, forms_only=True)


def live_code(conn, visit) -> str | None:
    return code_of(t["checkin_id"]) if (t := _live(conn, visit)) else None


@app.post("/encounters/{encounter_id}/tablet", status_code=201)
def new_code(encounter_id: UUID, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    e = conn.execute("SELECT * FROM encounters WHERE encounter_id = %s FOR UPDATE", (encounter_id,)).fetchone()
    if not e:
        raise HTTPException(404, "encounter not found")
    if e["status"] not in OPEN:
        raise HTTPException(409, "this visit is closed")
    make(conn, user, e)
    if not (t := of_visits(conn, [encounter_id]).get(encounter_id)) or not t["code"]:
        raise HTTPException(409, "Checking in on a tablet is switched off in Settings.")
    return t


def of_visits(conn, ids) -> dict:
    """{encounter_id: {"state", "code", "contact", "contact_id", "contact_state", "checkin_id", "seen"}} for the patient list. state: waiting (nobody has typed the code yet), filling in, done, over (the code ran out, was
    ended, or the clinic does not use the tablet any more). The code stands there as long as it opens something: the patient may have to type it again.
    contact: what the front desk takes over, of the newest check-in that has ended and was not looked at; an unfinished one counts once it is over for good, or the rest of it would be lost."""
    out = {}
    for t in conn.execute("SELECT t.*, e.status IN ('queued', 'in-progress') AS visit_open, t.code_until > now() AS fresh, c.tablet_checkin, p.phone, p.email, p.address_line, p.city, p.state, p.zip, p.emergency_contact, p.language, p.needs_interpreter FROM tablet_checkins t "
                          "JOIN encounters e USING (encounter_id, clinic_id) JOIN clinics c ON c.clinic_id = t.clinic_id JOIN patients p ON p.patient_id = t.patient_id WHERE t.encounter_id = ANY(%s) AND NOT t.forms_only ORDER BY t.encounter_id, t.made_at DESC", (list(ids),)).fetchall():
        over = _over(t)
        state = "done" if t["done_at"] else "over" if over or not t["tablet_checkin"] else "filling in" if t["opened_at"] else "waiting"
        v = out.setdefault(t["encounter_id"], {"checkin_id": t["checkin_id"], "state": state, "code": code_of(t["checkin_id"]) if state in ("waiting", "filling in") else None, "done_at": t["done_at"], "seen": bool(t["reviewed_at"]),
                                               "contact": [], "contact_id": None, "contact_state": None, "carried": set()})
        if over and t["answers"] and not t["contact_at"] and not v["contact"] and str(t["checkin_id"]) not in v["carried"] and (new := _contact(t)):
            v.update(contact=new, contact_id=t["checkin_id"], contact_state=ca.state(new))
        if t["answers"]:
            v["carried"] |= set(_from(t))
    for v in out.values():
        del v["carried"]
    return out


def _over(t) -> bool:
    return bool(t["done_at"] or t["closed_at"] or t["reviewed_at"]) or not t["fresh"] or not t["visit_open"]


def shown(conn, ids) -> dict:
    """The same for a clinic that uses the tablet, where an open visit without a code is {"state": "none"}: somebody may make one."""
    out = of_visits(conn, ids)
    if conn.execute("SELECT tablet_checkin FROM clinics WHERE clinic_id = current_clinic()").fetchone()["tablet_checkin"]:
        for e in conn.execute("SELECT encounter_id FROM encounters WHERE encounter_id = ANY(%s) AND status = ANY(%s)", (list(ids), list(OPEN))).fetchall():
            out.setdefault(e["encounter_id"], {"state": "none", "code": None, "contact": []})
    return out


def _contact(t) -> list[dict]:
    """What the front desk takes over or asks about; t holds the answers and the patient's contact fields."""
    new = ca.contact_changes(t["answers"], t, (t["shown"] or {}).get("contact"))
    says = {"changed": "Says the insurance has changed", "none": "Says there is no insurance now"}.get((t["answers"] or {}).get("insurance"))
    return new + ([{"key": "insurance", "label": says, "was": None, "new": None}] if says else [])


class ContactIn(_In):
    keep: list[str] = Field(max_length=20)
    state: str = Field(max_length=64)


@app.post("/tablet-checkins/{checkin_id}/contact")
def take_contact(checkin_id: UUID, body: ContactIn, user=Depends(auth.require_role(*FRONT)), conn=conn_for):
    """The front desk takes the new phone number or address over; what is not ticked stays as it was. Insurance is never changed here: somebody has to see the card."""
    if not (at := conn.execute("SELECT patient_id, encounter_id FROM tablet_checkins WHERE checkin_id = %s", (checkin_id,)).fetchone()):
        raise HTTPException(404, "check-in not found")
    conn.execute("SELECT 1 FROM encounters WHERE encounter_id = %s FOR SHARE", (at["encounter_id"],))      # the order of every route: visit, patient, check-in
    p = audit.read(conn, "patients", conn.execute("SELECT * FROM patients WHERE patient_id = (SELECT patient_id FROM encounters WHERE encounter_id = %s) FOR NO KEY UPDATE", (at["encounter_id"],)).fetchall(), "patient_id")      # its chart may have been joined to another a moment ago
    t = conn.execute("SELECT t.*, e.status IN ('queued', 'in-progress') AS visit_open, t.code_until > now() AS fresh FROM tablet_checkins t JOIN encounters e USING (encounter_id, clinic_id) WHERE t.checkin_id = %s FOR UPDATE OF t", (checkin_id,)).fetchone()
    if not p or t["patient_id"] != p[0]["patient_id"] or t["contact_at"] or not _over(t) or ca.state(found := _contact({**p[0], **t})) != body.state:
        raise HTTPException(409, "This has changed meanwhile. Look at it again.")
    pid = p[0]["patient_id"]
    new = {x["key"]: {"yes": True, "no": False}[x["new"]] if x["key"] == "needs_interpreter" else x["new"] for x in found if x["key"] in body.keep and x["key"] != "insurance"}
    if new:
        conn.execute("UPDATE patients SET " + ", ".join(f"{k} = %({k})s" for k in new) + " WHERE patient_id = %(pid)s", {**new, "pid": pid})      # the keys are ours (ca.CONTACT)
    visits = {x["encounter_id"] for x in conn.execute("UPDATE tablet_checkins SET contact_at = now(), contact_by = %s, closed_at = CASE WHEN done_at IS NULL THEN coalesce(closed_at, now()) ELSE closed_at END "
                                                      "WHERE patient_id = %s AND contact_at IS NULL AND checkin_id = ANY(%s::uuid[]) RETURNING encounter_id", (user["sub"], pid, [str(checkin_id), *_from(t)])).fetchall()}
    for e in visits:
        if not of_visits(conn, [e])[e]["contact"]:
            _close(conn, user, pid, CONTACT_TASK, "looked at", e)
    return {"changed": sorted(new)}


# ---------- technician and doctor ----------

def words(conn, pid) -> dict:
    """What the patient typed and nobody has looked at yet, for the drug checks: {"words": all but the medicines, "allergies", "problems", "taken": [(day, words)]}.
    A record from another practice that nobody has looked at counts the same way; what it adds to "words" stands apart in "outside", and its medicines once more in "outside_taken"."""
    out = {"words": [], "allergies": [], "problems": [], "taken": [], "outside": [], "outside_taken": []}
    for t in audit.read(conn, "tablet_checkins", _unread(conn, pid), "checkin_id") + portal.waiting(conn, pid):      # and at home, before the visit
        said = ca.spoken(t["answers"])
        day = (t["saved_at"] or t["made_at"]).astimezone(conn.info.timezone).date()
        for k, new in (("allergies", said["allergies"]), ("problems", said["problems"]), ("words", [*said["allergies"], *said["problems"], *said["reason"]])):
            out[k] += [w for w in new if w not in out[k]]
        out["taken"] += [(day, w) for w in said["taken"] if w not in {x for _, x in out["taken"]}]
    for d in outside_records.unread(conn, pid):
        said = outside_records.words(d["record"])
        for k, new in (("allergies", said["allergies"]), ("problems", said["problems"]), ("outside", [*said["allergies"], *said["problems"]])):
            out[k] += [w for w in new if w not in out[k]]
        new = [(outside_records.day_of(d, conn.info.timezone), w) for w in said["taken"] if w not in {x for _, x in out["taken"]}]
        out["taken"], out["outside_taken"] = out["taken"] + new, out["outside_taken"] + new
    return out


def _newest(conn, pid) -> dict | None:
    return conn.execute("SELECT h.*, u.full_name AS by FROM patient_histories h JOIN users u ON u.user_id = h.recorded_by WHERE h.patient_id = %s ORDER BY h.recorded_at DESC, h.history_id LIMIT 1", (pid,)).fetchone()


def _chart(conn, t) -> dict:
    """What the answers are compared with."""
    pid = t["patient_id"]
    e = conn.execute("SELECT status, chief_complaint FROM encounters WHERE encounter_id = %s", (t["encounter_id"],)).fetchone()
    last = _newest(conn, pid)
    return {"allergies": conn.execute("SELECT * FROM allergies WHERE patient_id = %s AND removed_at IS NULL ORDER BY recorded_at, allergy_id", (pid,)).fetchall(),
            "medications": conn.execute("SELECT * FROM medications WHERE patient_id = %s AND status = 'active' ORDER BY recorded_at, med_id", (pid,)).fetchall(),
            "problems": conn.execute("SELECT * FROM problems WHERE patient_id = %s AND status = 'active' ORDER BY recorded_at, problem_id", (pid,)).fetchall(),
            "said": last["said"] if last else None, "said_at": last["recorded_at"] if last else None, "open": e["status"] in OPEN, "reason": e["chief_complaint"], "shown": t["shown"]}


def _as_shown(h) -> dict:
    return {"history_id": h["history_id"], "said": h["said"], "lines": ca.lines(h["said"]), "by": h["by"], "recorded_at": h["recorded_at"], "from_patient": h["checkin_id"] is not None}


@app.get("/patients/{patient_id}/history")
def history(patient_id: UUID, visit: UUID | None = None, user=Depends(auth.require_role(*CLINICAL)), conn=conn_for):
    """The health, family and social history, and what the patient has just answered on the tablet, compared with the chart. `visit`: and how far the tablet of this open visit is."""
    _patient_exists(conn, patient_id)
    rows = audit.read(conn, "patient_histories", conn.execute("SELECT h.*, u.full_name AS by FROM patient_histories h JOIN users u ON u.user_id = h.recorded_by WHERE h.patient_id = %s ORDER BY h.recorded_at DESC, h.history_id LIMIT 20", (patient_id,)).fetchall(), "history_id")
    waiting = None
    if t := next(iter(_unread(conn, patient_id)), None):      # one after the other, the newest first
        audit.read(conn, "tablet_checkins", [t], "checkin_id")
        found = ca.rows(t["answers"], _chart(conn, t))
        waiting = {"checkin_id": t["checkin_id"], "encounter_id": t["encounter_id"], "rows": found, "state": ca.state(found), "done_at": t["done_at"], "saved_at": t["saved_at"], "filling": t["filling"]}
    return {"history": _as_shown(rows[0]) if rows else None, "earlier": [_as_shown(r) for r in rows[1:]], "checkin": waiting, "outside": outside_records.waiting(conn, patient_id), "tablet": {k: t[k] for k in ("state", "code")} if visit and (t := shown(conn, [visit]).get(visit)) else None}


class ReviewIn(_In):
    keep: list[str] = Field(max_length=200)
    state: str = Field(max_length=64)


@app.post("/tablet-checkins/{checkin_id}/review")
def review(checkin_id: UUID, body: ReviewIn, background: BackgroundTasks, user=Depends(auth.require_role(*CLINICAL)), conn=conn_for):
    """One press: the ticked lines go onto the chart, as said by the patient. What was unticked does not, and stays readable in the check-in's own row."""
    if not (at := conn.execute("SELECT encounter_id FROM tablet_checkins WHERE checkin_id = %s", (checkin_id,)).fetchone()):
        raise HTTPException(404, "check-in not found")
    conn.execute("SELECT 1 FROM encounters WHERE encounter_id = %s FOR UPDATE", (at["encounter_id"],))      # the order of every route: visit, patient; and not while it is being signed
    conn.execute("SELECT 1 FROM patients WHERE patient_id = (SELECT patient_id FROM encounters WHERE encounter_id = %s) FOR NO KEY UPDATE", (at["encounter_id"],))
    t = conn.execute("SELECT * FROM tablet_checkins WHERE checkin_id = %s FOR UPDATE", (checkin_id,)).fetchone()
    pid = t["patient_id"]
    newest, chart = next(iter(_unread(conn, pid)), None), _chart(conn, t)
    found = ca.rows(t["answers"], chart) if t["answers"] else []
    if t["reviewed_at"] or not newest or newest["checkin_id"] != checkin_id or ca.state(found) != body.state:
        raise HTTPException(409, "The answers or the chart have changed meanwhile. Look at the lines again.")
    by, today, visit = user["sub"], db.today(conn), t["encounter_id"] if chart["open"] else None
    do = ca.press(t["answers"], chart, set(body.keep), today)
    if do["reason"]:
        conn.execute("UPDATE encounters SET chief_complaint = %s WHERE encounter_id = %s", (do["reason"], t["encounter_id"]))
    for x in do["allergies"]:
        conn.execute("INSERT INTO allergies (clinic_id, patient_id, substance, reaction, source) VALUES (current_clinic(), %(pid)s, %(substance)s, %(reaction)s, 'patient')", {**x, "pid": pid})
    for x in do["medications"]:
        conn.execute("INSERT INTO medications (clinic_id, patient_id, name, eye, sig, erx_status, source) VALUES (current_clinic(), %(pid)s, %(name)s, %(eye)s, %(sig)s, 'n/a', 'patient')", {**x, "pid": pid})
    for i in do["off"]:               # the line stays on the list with his words, as told_meds_routes.medication_use does; the pharmacy is told nothing
        conn.execute("UPDATE medications SET use_kind = 'not using', use_words = %s, use_on = %s, use_by = %s, use_encounter = %s WHERE med_id = %s AND patient_id = %s AND status = 'active'", (ca.OFF, today, by, visit, i, pid))
    if do["again"]:
        conn.execute("UPDATE medications SET use_kind = NULL, use_words = NULL, use_on = NULL, use_by = NULL, use_encounter = NULL WHERE med_id = ANY(%s::uuid[]) AND patient_id = %s AND status = 'active'", (do["again"], pid))
    for x in do["problems"]:
        conn.execute("INSERT INTO problems (clinic_id, patient_id, description, eye, source) VALUES (current_clinic(), %s, %s, 'NA', 'patient')", (pid, x))
    for x in do["reviews"]:
        conn.execute("INSERT INTO chart_reviews (clinic_id, patient_id, list, none, reviewed_by) VALUES (current_clinic(), %s, %s, %s, %s)", (pid, x["list"], x["none"], by))
    if do["said"]:
        conn.execute("INSERT INTO patient_histories (patient_id, encounter_id, checkin_id, said, recorded_by) VALUES (%s, %s, %s, %s, %s)", (pid, t["encounter_id"], checkin_id, Jsonb(do["said"]), by))
    conn.execute("UPDATE tablet_checkins SET reviewed_at = now(), reviewed_by = %s, kept = CASE WHEN checkin_id = %s THEN %s ELSE '[]'::jsonb END, closed_at = CASE WHEN done_at IS NULL THEN coalesce(closed_at, now()) ELSE closed_at END "
                 "WHERE patient_id = %s AND answers IS NOT NULL AND reviewed_at IS NULL AND checkin_id = ANY(%s::uuid[])", (by, checkin_id, Jsonb(do["kept"]), pid, [str(checkin_id), *_from(t)]))
    if not _unread(conn, pid):
        _close(conn, user, pid, TASK, "looked at")
    _reminders_met(conn, user, pid)
    told_meds_routes.checked(conn, user, pid)
    background.add_task(summary.look, user["clinic"], by, pid)
    return history(pid, t["encounter_id"], user, conn)


outside_records.route()


def of_patient(conn, pid) -> list[dict]:
    """For the search in the record (look_up.py): [{"title", "text", "day"}]."""
    zone, out = conn.info.timezone, []
    for n, h in enumerate(audit.read(conn, "patient_histories", conn.execute("SELECT * FROM patient_histories WHERE patient_id = %s ORDER BY recorded_at DESC, history_id", (pid,)).fetchall(), "history_id")):
        out += [{"title": "History" if not n else "History, as it was written before", "text": f"{label}: {text}", "day": h["recorded_at"].astimezone(zone).date()} for label, text in ca.lines(h["said"])]
    for t in audit.read(conn, "tablet_checkins", _unread(conn, pid), "checkin_id"):
        said = ca.spoken(t["answers"])
        out += [{"title": "Typed by the patient at check-in, not checked yet", "text": w.removeprefix("He ").capitalize() if w.startswith("He ") else w, "day": (t["saved_at"] or t["made_at"]).astimezone(zone).date()} for k in ("allergies", "problems", "reason", "taken") for w in said[k]]
    return out


class HistoryIn(_In):
    after: UUID | None                # the record that stood on the screen
    said: ca.Said


@app.post("/patients/{patient_id}/history", status_code=201)
def write_history(patient_id: UUID, body: HistoryIn, user=Depends(auth.require_role(*CLINICAL)), conn=conn_for):
    """Written or corrected by the staff. The one before stays readable."""
    _patient_exists(conn, patient_id)
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,))
    last = _newest(conn, patient_id)
    if (last["history_id"] if last else None) != body.after:
        raise HTTPException(409, "Somebody has changed the history meanwhile. Look at it again.")
    if not last or ca.Said(**last["said"]) != body.said:
        conn.execute("INSERT INTO patient_histories (patient_id, said, recorded_by, recorded_at) VALUES (%s, %s, %s, clock_timestamp())", (patient_id, Jsonb(body.said.model_dump()), user["sub"]))
    return history(patient_id, None, user, conn)


# ---------- the visit is over ----------

def _close(conn, user, pid, title, how, visit=None):
    conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE patient_id = %s AND title = %s AND status = 'open' AND coalesce(encounter_id = %s::uuid, true)", (user["sub"], how, pid, title, visit))


def at_end(conn, e, gone=False) -> None:
    """The visit is signed, or (gone) about to be cancelled, or the patient has left: its tablet is shut, and what nobody has looked at is one task for the technician, and one for the front desk about a
    new phone number. Until then the drug checks go on reading the answers."""
    pid, visit = e["patient_id"], e["encounter_id"]
    portal.brought(conn, e)                                                   # a visit that began without the front desk's check-in
    conn.execute("UPDATE tablet_checkins SET closed_at = now() WHERE encounter_id = %s AND done_at IS NULL AND closed_at IS NULL AND (%s OR NOT forms_only)", (visit, gone))      # a form is often signed after the note: "book the laser"
    opened = conn.execute("SELECT title, encounter_id FROM tasks WHERE patient_id = %s AND status = 'open' AND title = ANY(%s)", (pid, [TASK, CONTACT_TASK])).fetchall()
    if _unread(conn, pid) and not any(x["title"] == TASK for x in opened):
        _task(conn, pid, visit, "clinical", TASK, None, "technician", detail="The visit was over before anybody put the patient's own answers onto the chart. They stand on the patient's page under History.")
    new = (of_visits(conn, [visit]).get(visit) or {}).get("contact")
    if new and not any(x["title"] == CONTACT_TASK and x["encounter_id"] == visit for x in opened):
        _task(conn, pid, visit, "insurance", CONTACT_TASK, None, "frontdesk", detail="; ".join(f"{x['label']}: {x['new']}" if x["new"] else x["label"] for x in new) + ". Enter it on the patient's page.")


from . import portal  # noqa: E402   # the same questions, answered at home
from . import consents  # noqa: E402   # it needs this module's check-in, and this one shows its forms
