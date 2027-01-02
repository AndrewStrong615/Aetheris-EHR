"""The patient's own page from home (migration 082). Switched on per clinic in Settings. It is the first page of this EHR that is open to people outside the clinic.

The patient, at /portal, without any account of the staff:
  POST /portal/ask     {"contact", "dob"}   a code goes to the number or address that is on the chart; the page hears the same words whether anybody was found or not
  POST /portal/enter   {"token", "code"}    the code is right: a key in a cookie that no script can read and that is sent to /portal alone
  GET  /portal/me                           next visits, the pages of the signed visits that were handed over, and what a physician released
  GET  /portal/summaries/{id}, /portal/images/{id}   one of these pages, one of these pictures
  POST /portal/form, PUT /portal/form, POST /portal/form/send   the tablet's questions, answered at home
  POST /portal/leave                        signed out

WHAT A PATIENT CAN REACH: whose page it is follows from the key alone (`_who`), never from anything the browser sends. Everything that is shown is read in `_fence`: as a database role that can read only the
rows of this one patient, and of the scans only what a physician released. The two routes that take a number look it up in there, so the number of somebody else is "not found" like one that never was.
A patient sees only what the clinic has handed over: the take-home page as it was printed for them, a scan with its reading after "Release". No note, no task, nothing of an open visit; the check-in questions show the names on the medicine and allergy lists, as the tablet does.
Access ends by itself when it may not be the same person's any more: see portal_alive() in the migration.

What is typed at home never changes the chart. It counts in every drug check at once (`words`), and at check-in, or when a visit without one ends, it becomes a check-in that is done (`brought`), which a technician looks at like one from the tablet.
No reason for the visit is asked there: nobody reads these answers before the visit, and the page says so. What needs an answer is written as a message (portal_messages.py, with the bill).

Staff: GET, POST /patients/{id}/portal (invite), .../end, .../release, .../hide; GET, PUT /clinic/portal.

NO REAL MESSAGE IS SENT: `send` writes into a file (OUTBOX_DIR). Production refuses to switch the page on until a real sender exists; that needs andrew's yes, a contract and a BAA."""
import contextlib
import datetime as dt
import hashlib
import hmac
import json
import logging
import os
import pathlib
import secrets
import time
from uuid import UUID, uuid4

from fastapi import BackgroundTasks, Cookie, Depends, Header, HTTPException, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import audit, auth, call_words, checkin_answers as ca, config, db, dicom, hours, imaging, join_charts, logsafe, storage, summary, tablet
from .main import FRONT, _patient_exists, _task, app, conn_for

log = logging.getLogger("aetheris.portal")
COOKIE, PATH = "aetheris_portal", "/api/portal"      # the browser asks the web server, which takes /api away
ANSWER_AFTER = 0.3              # seconds: every answer about a number or a code comes at the same moment, or its speed would say who is a patient here
OFTEN = 8                       # so many codes within a day, and the front desk is told
FORM_DAYS = 14                  # so long before a visit the questions are asked, and so old may the answers be
START = "Please sign in again."
WORRYING = "Call the patient now: written in the check-in questions at home"
AT_HOME = "Answered at home before a visit that did not take place"
OFF = "The patient portal is switched off in Settings."


def _hash(what: str) -> bytes:
    return hashlib.sha256(what.encode()).digest()


def _hmac(kind: str, what) -> bytes:
    return hmac.new(auth._secret().encode(), f"portal {kind} {what}".encode(), hashlib.sha256).digest()


def address() -> str:
    """Where patients find it. Never taken from a request: a forged Host would stand in the message."""
    return os.environ.get("PORTAL_URL", "http://localhost:3000/portal")


def possible() -> bool:
    return config.mode() != "production"


def send(to: str, text: str) -> None:
    """The stand-in for a text or an e-mail: one line in a file, nothing leaves the building."""
    if not possible():
        raise RuntimeError("no sender for real messages")
    try:
        out = pathlib.Path(os.environ.get("OUTBOX_DIR", "outbox"))
        out.mkdir(parents=True, exist_ok=True)
        with open(out / "portal.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"to": to, "text": text}) + "\n")
    except OSError as exc:
        log.error("portal message not written: %s", logsafe.error(exc))


# ---------- the patient ----------

class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AskIn(_In):
    contact: str = Field(max_length=200)
    dob: dt.date


class EnterIn(_In):
    token: str = Field(max_length=100)
    code: str = Field(max_length=40)


def _ours(x_requested_with: str = Header("")):
    """Another web site can make a browser send a form here, but not this header. (The cookie is not sent along from there either.)"""
    if x_requested_with != "aetheris":
        raise HTTPException(403, "not from this page")


def _quiet(response: Response):
    response.headers["Cache-Control"] = "no-store"


PAGE = [Depends(_ours), Depends(_quiet)]


@contextlib.contextmanager
def _same_moment():
    began = time.monotonic()
    try:
        yield
    finally:
        time.sleep(max(0, ANSWER_AFTER - (time.monotonic() - began)))


@app.post("/portal/ask", dependencies=PAGE)
def portal_ask(body: AskIn, request: Request, background: BackgroundTasks):
    token, code = secrets.token_urlsafe(32), f"{secrets.randbelow(10**6):06d}"
    with _same_moment(), auth.db_required("portal"), db.connect() as conn:
        r = conn.execute("SELECT * FROM portal_ask(%s, %s, %s, %s, %s)", (body.contact.replace("\0", ""), body.dob, _hash(token), _hmac("code", token + code), _address(request))).fetchone()
    if r["state"] == "wait":
        raise HTTPException(429, "Too many tries. Please wait a quarter of an hour, or call us.")
    if r["send_to"]:      # after the answer: how long it takes says nothing either
        background.add_task(send, r["send_to"], f"{r['clinic']}: your sign-in code is {code}. It is good for 10 minutes. We never ask you for it.")
    return {"token": token}


def _address(request) -> str:
    return _hmac("who", auth.client_ip(request)).hex()


@app.post("/portal/enter", dependencies=PAGE)
def portal_enter(body: EnterIn, request: Request, response: Response):
    key = secrets.token_urlsafe(32)
    code = "".join(c for c in body.code if c in "0123456789")
    with _same_moment(), auth.db_required("portal"), db.connect() as conn:
        state = conn.execute("SELECT portal_enter(%s, %s, %s, %s) AS s", (_hash(body.token), _hmac("code", body.token + code), _hash(key), _address(request))).fetchone()["s"]
    if state == "wait":
        raise HTTPException(429, "Too many tries. Please wait a quarter of an hour, or call us.")
    if state != "ok":
        raise HTTPException(403 if state == "wrong" else 410, "That code is not right. Please look again." if state == "wrong" else "That code is not good any more. Please ask for a new one.")
    # no end date: closing the browser forgets it. The server counts its eight hours itself (portal_session)
    response.set_cookie(COOKIE, key, path=PATH, secure=config.cookie_secure(), httponly=True, samesite="strict")
    return {"status": "in"}


class _Scope:
    """The rows of one patient for one request. The access log says that nobody of the staff was there, and which route it was."""

    def __init__(self, who, route):
        self.who, self.inner, self.route = who, db.scoped(who["clinic_id"], ""), route

    def __enter__(self):
        self.conn = self.inner.__enter__()
        audit.track(self.conn, audit.Request(None, self.route, False))
        return self.conn, self.who["patient_id"]

    def __exit__(self, *exc):
        audit.track(self.conn, None)
        return self.inner.__exit__(*exc)


def _who(request: Request, aetheris_portal: str = Cookie("")) -> _Scope:
    """Whose page this is: from the key alone. Everything a patient reads or writes goes through here."""
    with auth.db_required("portal"), db.connect() as conn:
        who = conn.execute("SELECT * FROM portal_session(%s)", (_hash(aetheris_portal),)).fetchone() if aetheris_portal else None
    if not who:
        raise HTTPException(401, START)
    return _Scope(who, request.scope["route"].path)


@contextlib.contextmanager
def _fence(conn, pid):
    """In here the database itself shows the rows of this patient and no others, and only what was handed over or released."""
    conn.execute("SELECT set_config('app.portal_patient', %s, true)", (str(pid),))
    conn.execute("SET LOCAL ROLE ehr_portal")
    yield
    conn.execute("SET LOCAL ROLE NONE")      # not after a fault: the transaction is over then, and the role with it


@app.post("/portal/leave", dependencies=PAGE)
def portal_leave(response: Response, aetheris_portal: str = Cookie("")):
    if aetheris_portal:
        with auth.db_required("portal"), db.connect() as conn:
            conn.execute("SELECT portal_leave(%s)", (_hash(aetheris_portal),))
    response.delete_cookie(COOKIE, path=PATH, secure=config.cookie_secure(), httponly=True, samesite="strict")
    return {"status": "out"}


_RESULTS = ("SELECT s.study_id, s.kind, s.eye, coalesce((s.study_at AT TIME ZONE current_setting('TimeZone'))::date, s.study_local::date, s.created_at::date) AS taken_on, s.interpretation, r.words, r.released_at::date AS released_on, r.release_id, "
            "u.full_name AS by FROM imaging_studies s JOIN portal_releases r ON r.study_id = s.study_id AND r.hidden_at IS NULL LEFT JOIN users u ON u.user_id = s.reviewed_by ORDER BY taken_on DESC, s.study_id LIMIT 200")


_NEW = f"saved_at > now() - interval '{FORM_DAYS + 1} days'"      # older answers were given for another visit: they stand in the boxes, and the questions are asked once more


@app.get("/portal/me", dependencies=[Depends(_quiet)])
def portal_me(scope: _Scope = Depends(_who)):
    with auth.db_required("portal"), scope as (conn, pid):
        with _fence(conn, pid):
            me = audit.read(conn, "patients", conn.execute("SELECT patient_id, first_name FROM patients").fetchall(), "patient_id")
            if not me:      # its chart was joined to another this very moment
                raise HTTPException(401, START)
            clinic = conn.execute("SELECT name, phone, address_line, city, state, zip FROM clinics").fetchone()
            ahead = audit.read(conn, "appointments", conn.execute(f"SELECT a.appointment_id, a.starts_at, u.full_name AS doctor, {hours.AT} AS office FROM appointments a JOIN users u ON u.user_id = a.provider_id WHERE a.status = 'scheduled' "
                                                                  "AND a.starts_at > now() - interval '1 hour' ORDER BY a.starts_at LIMIT 20").fetchall(), "appointment_id")
            pages = conn.execute("SELECT DISTINCT ON (e.date_of_service, e.signed_at, e.encounter_id) e.encounter_id, e.date_of_service AS on, u.full_name AS doctor, s.summary_id FROM visit_summaries s JOIN encounters e ON e.encounter_id = s.encounter_id "
                                 "JOIN users u ON u.user_id = e.provider_id WHERE e.status IN ('signed', 'billed') ORDER BY e.date_of_service DESC, e.signed_at DESC, e.encounter_id, s.made_at DESC LIMIT 100").fetchall()
            audit.read(conn, "visit_summaries", pages, "summary_id")
            results = audit.read(conn, "imaging_studies", conn.execute(_RESULTS).fetchall(), "study_id")
            pictures = audit.read(conn, "imaging_instances", conn.execute("SELECT instance_id, study_id, laterality, format = 'dicom' AND preview_key IS NULL AS no_picture FROM imaging_instances ORDER BY created_at, instance_id").fetchall(), "instance_id")
            form = conn.execute(f"SELECT form_id, sent_at::date AS sent_on, saved_at IS NOT NULL AS begun FROM portal_forms WHERE used_at IS NULL AND {_NEW} ORDER BY begun_at DESC LIMIT 1").fetchone()
        for r in results:
            r["pictures"] = [{"id": i["instance_id"], "eye": i["laterality"]} for i in pictures if i["study_id"] == r["study_id"] and not i["no_picture"]]
        return {"first_name": me[0]["first_name"], "clinic": clinic, "today": db.today(conn), "visits": [{"id": a["appointment_id"], "at": a["starts_at"], "on": a["starts_at"].astimezone(conn.info.timezone).date(), "time": f"{a['starts_at'].astimezone(conn.info.timezone):%-I:%M %p}", "doctor": a["doctor"], "office": a["office"]} for a in ahead],
                "pages": [{k: p[k] for k in ("encounter_id", "on", "doctor")} for p in pages], "results": [{k: r[k] for k in ("study_id", "kind", "eye", "taken_on", "interpretation", "words", "released_on", "by", "pictures")} for r in results],
                "form": {"begun": bool(form and form["begun"]), "sent_on": form["sent_on"] if form else None} if _asks(conn, ahead) else None}


def _asks(conn, ahead) -> bool:
    """The questions are asked when a visit is near."""
    return any((a["starts_at"].astimezone(conn.info.timezone).date() - db.today(conn)).days <= FORM_DAYS for a in ahead)


@app.get("/portal/summaries/{encounter_id}", dependencies=[Depends(_quiet)])
def portal_summary(encounter_id: UUID, scope: _Scope = Depends(_who)):
    """The take-home page of a visit, word for word as it was last handed over. `out_of_date`: the chart says something else by now, or there was a `newer_visit`, so the patient should call before following it."""
    with auth.db_required("portal"), scope as (conn, pid):
        with _fence(conn, pid):
            s = conn.execute("SELECT s.summary_id, s.content, s.made_at::date AS handed_on FROM visit_summaries s JOIN encounters e ON e.encounter_id = s.encounter_id AND e.status IN ('signed', 'billed') "
                             "WHERE s.encounter_id = %s ORDER BY s.made_at DESC LIMIT 1", (encounter_id,)).fetchone()
            if not s:
                raise HTTPException(404, "This page is not here.")
            audit.read(conn, "visit_summaries", [s], "summary_id")
        return {"content": s["content"], "handed_on": s["handed_on"], **summary.outdated(conn, encounter_id, s["content"])}


@app.get("/portal/images/{instance_id}")
def portal_image(instance_id: UUID, scope: _Scope = Depends(_who)):
    """A released picture, never the machine's own file: that holds more than the picture."""
    with auth.db_required("portal"), scope as (conn, pid), _fence(conn, pid):
        i = conn.execute("SELECT instance_id, format, content_type, object_key, preview_key FROM imaging_instances WHERE instance_id = %s", (instance_id,)).fetchone()
        key = i and (i["preview_key"] if i["format"] == "dicom" else i["object_key"])
        if not key:
            raise HTTPException(404, "This picture is not here.")
        audit.read(conn, "imaging_instances", [i], "instance_id")
    try:
        data = storage.backend().get(key)
        if i["format"] != "dicom":
            data = dicom.bare(data)      # what a camera writes beside the picture (a name, a place, a comment) stays here
    except (storage.StorageError, dicom.Refused) as exc:
        log.error("released picture not read: %s", logsafe.error(exc))
        raise HTTPException(503, "The picture cannot be shown right now.") from None
    return Response(data, media_type="image/png" if i["format"] == "dicom" else i["content_type"], headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Content-Security-Policy": "default-src 'none'; sandbox"})


# ---------- the questions, at home ----------

def _form(conn, pid, lock="FOR UPDATE") -> dict | None:
    """The answers this patient goes on with. What was typed before the chart was joined or separated may be somebody else's: it counts (`waiting`), and it is never shown."""
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR SHARE", (pid,))      # not while the chart is being joined, nor while the front desk checks them in
    return conn.execute(f"SELECT *, coalesce({_NEW}, false) AS new FROM portal_forms WHERE patient_id = %s AND used_at IS NULL AND charts = chart_mark(patient_id) ORDER BY begun_at DESC LIMIT 1 {lock}", (pid,)).fetchone()


@app.post("/portal/form", dependencies=PAGE)
def portal_form(scope: _Scope = Depends(_who)):
    """Opens the questions: what the tablet shows at the clinic, no more (tablet._known), with what was answered here before."""
    with auth.db_required("portal"), scope as (conn, pid):
        if not _asks(conn, conn.execute("SELECT starts_at FROM appointments WHERE patient_id = %s AND status = 'scheduled' AND starts_at > now() - interval '1 hour'", (pid,)).fetchall()):
            raise HTTPException(409, "There is nothing to answer right now.")
        f = _form(conn, pid)
        p = conn.execute("SELECT dob, first_name, sex FROM patients WHERE patient_id = %s", (pid,)).fetchone()
        known = tablet._known(conn, {**p, "patient_id": pid, "encounter_id": None, "answers": f and f["answers"], "shown": f and f["shown"]})
        shown, pen = known.pop("shown"), uuid4()
        if f and f["answers"] and not f["new"]:      # of weeks ago: like the answers of an earlier check-in (tablet._known)
            old = f["answers"]
            known.update(mine=False, answers={**old, "insurance": None, "history": {**old["history"], "health": [k for k in old["history"]["health"] if k != "pregnant"]}})
        if f:
            conn.execute("UPDATE portal_forms SET shown = %s, pen = %s, sent_at = CASE WHEN %s THEN sent_at END WHERE form_id = %s", (Jsonb(shown), pen, f["new"], f["form_id"]))
        else:
            conn.execute("INSERT INTO portal_forms (patient_id, shown, pen) VALUES (%s, %s, %s)", (pid, Jsonb(shown), pen))
        return {**known, "pen": str(pen)}


def _my_form(conn, pid, pen) -> dict:
    """The same for the page that wants to write: only the one that opened the questions last. An old tab would put back what was answered since on the telephone."""
    f = _form(conn, pid)
    if not f:
        raise HTTPException(409, "You are checked in already. Please tell us at the clinic.")
    if f["pen"] != pen:
        raise HTTPException(409, "These questions were opened again somewhere else. Please go on there, or sign out and in again here.")
    return f


def _strong(answers) -> list[str]:
    """Words that should not wait for the visit, wherever they were typed (not a disease that was ticked: that is history)."""
    h = answers["history"]
    said = [h["other"], h["operations_other"], *(x for a in answers["allergies_added"] for x in (a["substance"], a["reaction"])), *(x for m in answers["meds_added"] for x in (m["name"], m["how"])), *(answers.get("contact") or {}).values()]
    return list(dict.fromkeys(w[:300] for w in said if isinstance(w, str) and w and call_words.strongest(w)))


def _call_them(conn, pid, f, strong) -> None:
    """The page tells the patient to call now. Whoever does not, and perhaps never presses "Send", is called: one task with every such word, and a new one when something worse is typed after it was done."""
    said = conn.execute("SELECT task_id, detail, status = 'open' AS open FROM tasks WHERE patient_id = %s AND title = %s AND (status = 'open' OR created_at >= %s) ORDER BY status = 'open' DESC, created_at DESC LIMIT 1 FOR UPDATE", (pid, WORRYING, f["begun_at"])).fetchone()
    had = (said["detail"] or "").split("\n") if said else []
    new = [w for w in (f"\u201c{x}\u201d" for x in strong) if w not in had]
    if not new:
        return
    if said and said["open"]:
        conn.execute("UPDATE tasks SET detail = %s WHERE task_id = %s", ("\n".join([w for w in had if not any(n.startswith(w[:-1]) for n in new)] + new), said["task_id"]))      # saved in the middle of a word, and once more at its end
    else:
        _task(conn, pid, None, "call", WORRYING, None, "frontdesk", db.today(conn), "\n".join(new), True)


@app.put("/portal/form", dependencies=PAGE)
def portal_answers(body: ca.Answers, pen: UUID = Query(), scope: _Scope = Depends(_who)):
    with auth.db_required("portal"), scope as (conn, pid):
        f = _my_form(conn, pid, pen)
        body.reason = ""      # not asked here: nobody would read it in time
        new = body.model_dump(mode="json")
        conn.execute("UPDATE portal_forms SET answers = %s, saved_at = now(), sent_at = CASE WHEN %s THEN sent_at END WHERE form_id = %s", (Jsonb(new), new == f["answers"], f["form_id"]))      # changed after it was sent: to be sent again
        strong = _strong(new)
        _call_them(conn, pid, f, strong)
        return {"urgent": bool(strong)}


@app.post("/portal/form/send", dependencies=PAGE)
def portal_sent(pen: UUID = Query(), scope: _Scope = Depends(_who)):
    with auth.db_required("portal"), scope as (conn, pid):
        f = _my_form(conn, pid, pen)
        if f["answers"] is None or not f["new"]:
            raise HTTPException(409, "Nothing has been answered yet.")
        conn.execute("UPDATE portal_forms SET sent_at = now() WHERE form_id = %s", (f["form_id"],))
        return {"urgent": bool(_strong(f["answers"]))}


def brought(conn, e) -> bool:
    """At check-in, or at the end of a visit that began without one: what the patient answered at home becomes a check-in of this visit. True: it is complete, and the tablet need not ask. Else what was begun waits for
    the technician, and the tablet asks. So does what was typed before the chart was joined with another."""
    if not conn.execute("SELECT 1 FROM portal_forms WHERE patient_id = %s AND used_at IS NULL AND answers IS NOT NULL", (e["patient_id"],)).fetchone():
        return False
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (e["patient_id"],))      # first the patient, then the answers, as the page at home does
    rows = conn.execute("SELECT *, sent_at > now() - make_interval(days => %s) AND charts = chart_mark(patient_id) AS good FROM portal_forms WHERE patient_id = %s AND used_at IS NULL AND answers IS NOT NULL ORDER BY begun_at FOR UPDATE",
                        (FORM_DAYS + 1, e["patient_id"])).fetchall()
    for f in rows:
        good = bool(f["good"]) and f is rows[-1]
        cid = conn.execute("INSERT INTO tablet_checkins (patient_id, encounter_id, code_hash, made_by, made_at, shown, answers, saved_at, opened_at, done_at, closed_at) VALUES (%(p)s, %(e)s, %(h)s, current_app_user(), clock_timestamp(), %(s)s, %(a)s, %(at)s, %(at)s, "
                           "CASE WHEN %(g)s THEN now() END, CASE WHEN NOT %(g)s THEN now() END) RETURNING checkin_id",
                           {"p": e["patient_id"], "e": e["encounter_id"], "h": secrets.token_bytes(32), "s": Jsonb(f["shown"]), "a": Jsonb(f["answers"]), "at": f["saved_at"], "g": good}).fetchone()["checkin_id"]
        conn.execute("UPDATE portal_forms SET used_at = now(), checkin_id = %s WHERE form_id = %s", (cid, f["form_id"]))
    return bool(rows) and bool(rows[-1]["good"])


def _told(answers) -> list[str]:
    """The same answers in sentences, for a task."""
    s = ca.spoken(answers)
    return [*s["allergies"], *s["problems"], *s["taken"], *(["Some medicines on the list are not used any more."] if answers["meds_off"] else []), *(["Some allergies on the list are said to be wrong."] if answers["allergies_wrong"] else [])]


def not_come(conn, pid) -> None:
    """A booking was cancelled or missed. What was answered at home for it goes on counting in the drug checks, but no check-in will show it to anybody: without another booking ahead a technician hears it in the patient's words."""
    if conn.execute("SELECT 1 FROM appointments WHERE patient_id = %s AND (status = 'scheduled' AND starts_at > now() - interval '1 hour' OR status = 'checked-in' AND starts_at::date = current_date)", (pid,)).fetchone():
        return
    said = [x for f in waiting(conn, pid) for x in _told(f["answers"])]
    if said and not conn.execute("SELECT 1 FROM tasks WHERE patient_id = %s AND title = %s AND status = 'open'", (pid, AT_HOME)).fetchone():
        _task(conn, pid, None, "clinical", AT_HOME, None, "technician", detail="No visit came of it. Ask the patient and put onto the chart what is right: " + " ".join(dict.fromkeys(said)))


def waiting(conn, pid) -> list[dict]:
    """Answers from home that no check-in holds yet, for the drug checks (tablet.words)."""
    return audit.read(conn, "portal_forms", conn.execute("SELECT form_id, answers, saved_at, begun_at AS made_at FROM portal_forms WHERE patient_id = %s AND used_at IS NULL AND answers IS NOT NULL ORDER BY begun_at DESC", (pid,)).fetchall(), "form_id")


# ---------- the clinic ----------

def _on(conn) -> bool:
    return conn.execute("SELECT portal FROM clinics WHERE clinic_id = current_clinic()").fetchone()["portal"]


@app.get("/clinic/portal", dependencies=[Depends(auth.require_role(*FRONT, "admin"))])
def portal_switch(conn=conn_for):
    return {"on": _on(conn), "possible": possible()}


@app.put("/clinic/portal", dependencies=[Depends(auth.require_role("admin"))])
def set_portal_switch(body: tablet.SwitchIn, conn=conn_for):
    if body.on and not possible():
        raise HTTPException(409, "Sign-in codes cannot be sent yet: there is no contract for real text messages.")
    c = conn.execute("UPDATE clinics SET portal = %s WHERE clinic_id = current_clinic() RETURNING clinic_id", (body.on,)).fetchone()
    audit.event(conn, "ADMIN", "clinics", c["clinic_id"], {"portal": body.on})
    return {"on": body.on, "possible": possible()}


def _account(conn, pid) -> dict | None:
    return conn.execute("SELECT a.*, u.full_name AS by, portal_alive(a.account_id) AS alive FROM portal_accounts a JOIN users u ON u.user_id = a.invited_by WHERE a.patient_id = %s ORDER BY a.invited_at DESC LIMIT 1", (pid,)).fetchone()


_NEWS = ("s.patient_id = %(p)s AND s.kind <> 'outside_report' AND s.interpretation IS NOT NULL AND s.read_outdated_at IS NULL AND s.read_revision = s.image_revision AND (e.encounter_id IS NULL OR e.status IN ('signed', 'billed')) "
         "AND EXISTS (SELECT 1 FROM imaging_instances i WHERE i.study_id = s.study_id AND i.status = 'stored' AND i.identity_check <> 'mismatch_confirmed')")


def _studies(conn, pid) -> list[dict]:
    """Every scan that can be released, and whether it is: read by a physician, as it stands now, of a signed visit, with a picture that is surely the patient's."""
    rows = conn.execute("SELECT s.study_id, s.kind, s.eye, s.image_revision, s.interpretation, coalesce(s.study_at::date, s.study_local::date, s.created_at::date) AS taken_on, s.reviewed_at, r.release_id, r.words, r.released_at::date AS released_on, u.full_name AS released_by, "
                        "r.image_revision = s.image_revision AND r.charts = chart_mark(s.patient_id) AS released FROM imaging_studies s LEFT JOIN encounters e ON e.encounter_id = s.encounter_id LEFT JOIN portal_releases r ON r.study_id = s.study_id AND r.hidden_at IS NULL "
                        f"LEFT JOIN users u ON u.user_id = r.released_by WHERE {_NEWS} ORDER BY taken_on DESC, s.study_id LIMIT 200", {"p": pid}).fetchall()
    return [{**r, "released": bool(r["released"])} for r in audit.read(conn, "imaging_studies", rows, "study_id")]


def _refused(conn, p) -> str | None:
    """Why this patient cannot be invited."""
    if join_charts.mixed_up(conn, p["patient_id"], "frontdesk"):
        return "Two people may share this chart. That is settled first."
    if (db.today(conn) - p["dob"]).days < 18 * 365.25:
        return "Only for patients of 18 or older: a parent's own access is not built yet."
    if not (p["to_phone"] or p["to_email"]):
        return "No mobile number with area code and no e-mail address on the chart. Add one under Edit details."
    return None


def _shown(conn, pid, role) -> dict:
    p = conn.execute("SELECT patient_id, dob, portal_contact(phone) AS to_phone, portal_contact(email) AS to_email FROM patients WHERE patient_id = %s", (pid,)).fetchone()
    a, on = _account(conn, pid), _on(conn)
    audit.read(conn, "portal_accounts", [a] if a else [], "account_id")
    f = conn.execute("SELECT form_id, saved_at::date AS saved_on, sent_at::date AS sent_on FROM portal_forms WHERE patient_id = %s AND used_at IS NULL AND answers IS NOT NULL ORDER BY begun_at DESC LIMIT 1", (pid,)).fetchone()
    return {"on": on, "refused": _refused(conn, p), "to": {k: p["to_" + k] for k in ("phone", "email") if p["to_" + k]},
            "account": a and {"contact": a["contact"], "by": a["by"], "invited_at": a["invited_at"], "last_in": a["last_in"], "alive": a["alive"],
                              # ended by a press, or by a new number or birthday on the chart: only the second is worth a word
                              "ended": a["ended_at"] is not None and a["contact"] in (p["to_phone"], p["to_email"]) and a["dob"] == p["dob"], "often": conn.execute("SELECT portal_asked(%s) AS n", (a["account_id"],)).fetchone()["n"] >= OFTEN},
            "form": f and {"saved_on": f["saved_on"], "sent_on": f["sent_on"]}, "results": _studies(conn, pid) if on and role == "provider" else None}


SEES = (*FRONT, "admin")


@app.get("/patients/{patient_id}/portal")
def patient_portal(patient_id: UUID, user=Depends(auth.require_role(*SEES)), conn=conn_for):
    _patient_exists(conn, patient_id)
    return _shown(conn, patient_id, user["role"])


class InviteIn(_In):
    to: str = Field(pattern="^(phone|email)$")
    contact: str = Field(max_length=200)            # as it stood on the screen


def _locked(conn, pid):
    _patient_exists(conn, pid)
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (pid,))


@app.post("/patients/{patient_id}/portal", status_code=201)
def invite(patient_id: UUID, body: InviteIn, background: BackgroundTasks, user=Depends(auth.require_role(*FRONT, "admin")), conn=conn_for):
    """The patient may sign in with this number or address and the birthday. Whoever presses it knows who stands in front of them. An earlier invitation is over."""
    _locked(conn, patient_id)
    p = conn.execute("SELECT patient_id, dob, portal_contact(phone) AS to_phone, portal_contact(email) AS to_email FROM patients WHERE patient_id = %s", (patient_id,)).fetchone()
    if not _on(conn):
        raise HTTPException(409, OFF)
    if no := _refused(conn, p):
        raise HTTPException(409, no)
    to = p["to_" + body.to]
    if not to or to != body.contact:
        raise HTTPException(409, "The chart has another number or address by now. Look at it again.")
    if conn.execute("SELECT 1 FROM portal_accounts a JOIN patients o USING (patient_id) WHERE a.contact = %s AND o.dob = %s AND a.patient_id <> %s AND a.ended_at IS NULL", (to, p["dob"], patient_id)).fetchone():
        raise HTTPException(409, "Another patient with this birthday signs in with the same number or address. Each of them needs an own one.")
    conn.execute("UPDATE portal_accounts SET ended_at = now(), ended_by = %s WHERE patient_id = %s AND ended_at IS NULL", (user["sub"], patient_id))
    conn.execute("INSERT INTO portal_accounts (patient_id, contact) VALUES (%s, %s)", (patient_id, to))
    clinic = conn.execute("SELECT name FROM clinics WHERE clinic_id = current_clinic()").fetchone()["name"]
    background.add_task(send, to, f"{clinic}: your own page is ready at {address()} . Sign in with this {'number' if body.to == 'phone' else 'address'} and your birthday.")
    return _shown(conn, patient_id, user["role"])


@app.post("/patients/{patient_id}/portal/end")
def end(patient_id: UUID, user=Depends(auth.require_role(*SEES)), conn=conn_for):
    """Nobody can sign in for this patient any more, and who is signed in is out at once."""
    _locked(conn, patient_id)
    conn.execute("UPDATE portal_accounts SET ended_at = now(), ended_by = %s WHERE patient_id = %s AND ended_at IS NULL", (user["sub"], patient_id))
    return _shown(conn, patient_id, user["role"])


class One(_In):
    study_id: UUID
    image_revision: int
    release_id: UUID | None = None      # the release that stood on the screen, or none: a colleague's words are never replaced unseen


class ReleaseIn(_In):
    studies: list[One] = Field(min_length=1, max_length=50)
    words: str | None = Field(None, max_length=1000)

    @field_validator("words")
    @classmethod
    def _trim(cls, v):
        return (v or "").strip() or None


@app.post("/patients/{patient_id}/portal/release")
def release(patient_id: UUID, body: ReleaseIn, background: BackgroundTasks, user=Depends(auth.require_role("provider")), conn=conn_for):
    """The physician shows these scans, with their own reading and the words typed for the patient. Only as they stood on the screen."""
    _locked(conn, patient_id)
    if not _on(conn):
        raise HTTPException(409, OFF)
    if join_charts.mixed_up(conn, patient_id, "provider"):
        raise HTTPException(409, "Two people may share this chart. That is settled first.")
    conn.execute("SELECT 1 FROM imaging_studies WHERE study_id = ANY(%s) ORDER BY study_id FOR UPDATE", ([x.study_id for x in body.studies],))
    can = {s["study_id"]: s for s in _studies(conn, patient_id)}
    if len({x.study_id for x in body.studies}) != len(body.studies) or any(x.study_id not in can or can[x.study_id]["image_revision"] != x.image_revision or can[x.study_id]["release_id"] != x.release_id for x in body.studies):
        raise HTTPException(409, "One of these scans has changed meanwhile. Look at them again.")
    for x in body.studies:
        conn.execute("UPDATE portal_releases SET hidden_at = now(), hidden_by = %s WHERE study_id = %s AND hidden_at IS NULL", (user["sub"], x.study_id))
        conn.execute("INSERT INTO portal_releases (study_id, image_revision, words) VALUES (%s, %s, %s)", (x.study_id, x.image_revision, body.words))
    a = _account(conn, patient_id)
    if a and a["alive"]:
        clinic = conn.execute("SELECT name FROM clinics WHERE clinic_id = current_clinic()").fetchone()["name"]
        background.add_task(send, a["contact"], f"{clinic}: there is something new on your page: {address()}")
    return _shown(conn, patient_id, user["role"])


class HideIn(_In):
    study_id: UUID
    release_id: UUID


@app.post("/patients/{patient_id}/portal/hide")
def hide(patient_id: UUID, body: HideIn, user=Depends(auth.require_role("provider")), conn=conn_for):
    _locked(conn, patient_id)
    if not conn.execute("UPDATE portal_releases r SET hidden_at = now(), hidden_by = %s FROM imaging_studies s WHERE r.study_id = %s AND r.release_id = %s AND r.hidden_at IS NULL AND s.study_id = r.study_id AND s.patient_id = %s RETURNING 1", (user["sub"], body.study_id, body.release_id, patient_id)).fetchone():
        raise HTTPException(409, "This was hidden or released anew meanwhile. Look at it again.")
    return _shown(conn, patient_id, user["role"])
