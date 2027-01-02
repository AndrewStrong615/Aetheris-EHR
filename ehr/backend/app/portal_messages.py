"""Messages between a patient and the clinic on the patient's own page, and the bill to read there (migration 083). Built on portal.py: the key in the cookie says whose page it is, and what is shown is read in its fence.

The patient:
  GET  /portal/messages          the conversation             POST /portal/messages         {"message_id", "words", "about"}
  POST /portal/messages/eye      "is something new or worse with your eye?"   POST /portal/messages/read   answers that stood on the screen
  GET  /portal/bill              what is certain to be owed, from the statement the paper is printed from. Nothing is paid or charged here.

The clinic:
  GET  /messages                 who waits for an answer, and whose answer was not read: rows of the patient list. The billing sees only what is about a bill
  GET, POST /patients/{id}/messages,  POST .../messages/over   {"how": "nothing" | "told" | "doctors"},  POST .../messages/{mid}/take-back

A WORRYING MESSAGE MUST NOT SIT UNREAD. Nobody knows when the next message is read, so the page says "call us" before anything is typed. Known bad words (call_words.py), or "yes" to the one question about the eye, put the
words on the doctors' call list in the same transaction, by themselves, and the page asks the patient to call now. No list of words is complete: that is what the question is for, and a person reads every message that is not on
that list already. A message waits until somebody has answered it, called, or said that it needs no answer; an answer waits until the patient has read it or was called.

An answer names what stood on the screen (`seen`): another message, or a colleague's answer, that came meanwhile is never answered unseen. Nobody can be written to who cannot read it: an access that is over, a chart that was
joined or separated since. The notice about an answer names nobody and says nothing of it; like the codes it goes to the test sender alone."""
import datetime as dt
import re
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import BackgroundTasks, Depends, HTTPException
from pydantic import Field

from . import audit, auth, calls, db, join_charts, portal, statements
from .call_words import ordinary, strongest, worrying
from .main import FRONT, _patient_exists, _task, app, conn_for
from .portal import PAGE, _fence, _In, _Scope, _who
from .textcheck import required_text

WORDS = required_text(1, 1000)
A_DAY, AT_MOST = 20, 60                               # messages of one patient within a day
SHOWN = 200                             # of a conversation, the newest
LONG = dt.timedelta(days=1)             # a patient has waited long
NOT_READ = {True: dt.timedelta(hours=4), False: dt.timedelta(days=2)}      # so long an answer may stay unread before somebody calls: a doctor's answer to a complaint, or anything else
THANKS = re.compile(r"(?:(?:thanks?|thank you|thx|ty|so much|very much|a lot|again|bye)\b[\s,.!]*)+", re.I)      # the whole message, and nobody had asked them anything: it waits for nobody
AGREES = re.compile(r"(?:(?:yes|no|ok(?:ay)?|great|perfect|thanks?|thank you|thx|ty|so much|very much|a lot|again|got it|will do|sounds good|see you(?: then)?|bye)\b[\s,.!]*)+", re.I)      # an answer to us: somebody reads it ("OK" may be a yes to a time that has to be booked), but the eye is not asked about
# A question about a bill is not asked about the eye only if it holds no other word than these: whoever writes into the wrong box is asked like everybody else.
MONEY = re.compile(r"(?:[\s,.?!$&/()-]|\d+|\b(?:why|what|when|where|how|who|which|do|does|did|is|are|was|were|can|could|may|will|would|should|have|has|had|i|i'm|we|you|it|its|my|me|our|your|this|that|these|the|a|an|and|or|for|of|on|in|to|by|from|at|with|if|so|much|many|more|less|all|"
                   r"hi|hello|please|thanks|thank|pay|paid|paying|payment|payments|owe|owed|bill|bills|billed|billing|statement|amount|balance|total|charge|charged|charges|cost|costs|price|dollars?|money|fee|copay|deductible|insurance|insurer|plan|plans|medicare|claim|card|cash|check|refund|discount|"
                   r"receipt|part|parts|next|last|first|second|month|months|monthly|week|weeks|day|days|later|earlier|already|again|twice|date|due|get|got|send|sent|mail|mailed|explain|understand|know|tell|visit|visits|not|don't|didn't)\b)+", re.I)
WRONG = "Call the patient: a message on the portal was wrong"
EYE = "says that something is new or worse with the eye"
SENT = "sent to the patient on the portal"
CALL = "This patient cannot read an answer on the portal any more. Please call."
MEANWHILE = "Something was written here meanwhile. Nothing was sent: read it first."
WRITERS = (*FRONT, "admin", "biller")
DESK = ("frontdesk", "admin", "biller")
_MINE = "patient_id = %(p)s AND charts = chart_mark(patient_id)"


# ---------- the patient ----------

class MessageIn(_In):
    message_id: UUID                    # made by the page: sent again after a lost answer it is the same message
    words: WORDS
    about: Literal["", "bill"] = ""


class EyeIn(_In):
    message_id: UUID
    worse: bool


class ReadIn(_In):
    message_ids: list[UUID] = Field(max_length=SHOWN)


def weigh(words, about, lately, asked=False) -> dict:
    """What a message says at first sight. why: the worrying words in it; call: what the page tells the patient to do ("now", "today", nothing); ask: whether it asks about the eye, which is whenever the words are not
    surely an errand; thanks: nobody has to answer. lately: "treated 2 days ago". asked: our newest message held a question."""
    now, thanks = strongest(words, treated=bool(lately)), bool(THANKS.fullmatch(words)) and not asked
    why = worrying(words, treated=bool(lately)) or now
    return {"why": why, "call": "now" if now else "today" if why else "", "thanks": thanks, "ask": not why and not AGREES.fullmatch(words) and not (about == "bill" and MONEY.fullmatch(words)) and not ordinary(words, bool(lately))}


def _to_the_doctors(conn, pid, words: str, why: list[str], lately, user=None) -> UUID:
    """The patient's words on the doctors' call list, as if they had called. user: a press of the front desk."""
    phone = conn.execute("SELECT portal_contact(phone) AS c FROM patients WHERE patient_id = %s", (pid,)).fetchone()["c"]
    phone = f"{phone[:3]}-{phone[3:6]}-{phone[6:]}" if phone and phone.isdigit() else None
    return conn.execute("INSERT INTO patient_calls (call_id, patient_id, said, phone, urgent, on_portal, words, taken_by) VALUES (gen_random_uuid(), %s, %s, %s, true, true, %s, %s) RETURNING call_id",
                        (pid, words if len(words) > 2 else f'"{words}"', phone, list(dict.fromkeys([*why, *([lately] if lately else [])])), user and user["sub"])).fetchone()["call_id"]


def _conversation(conn, pid) -> dict:
    with _fence(conn, pid):
        rows = conn.execute("SELECT m.message_id, m.about, m.words, m.eye, m.sent_at, m.call_id IS NOT NULL AND m.sent_by IS NULL AS doctors, m.read_at IS NULL AND m.sent_by IS NOT NULL AS new, m.sent_by IS NULL AS mine, u.full_name AS by "
                            "FROM portal_messages m LEFT JOIN users u ON u.user_id = m.sent_by ORDER BY m.sent_at DESC, m.message_id LIMIT %s", (SHOWN,)).fetchall()
        audit.read(conn, "portal_messages", rows, "message_id")
    zone = conn.info.timezone
    return {"messages": [{"id": r["message_id"], "mine": r["mine"], "by": r["by"], "words": r["words"], "bill": r["about"] == "bill", "doctors": r["doctors"], "new": r["new"],
                          "on": r["sent_at"].astimezone(zone).date(), "time": f"{r['sent_at'].astimezone(zone):%-I:%M %p}"} for r in reversed(rows)]}


@app.get("/portal/messages", dependencies=[Depends(portal._quiet)])
def portal_messages(scope: _Scope = Depends(_who)):
    with auth.db_required("portal"), scope as (conn, pid):
        return _conversation(conn, pid)


def _held(conn, pid):
    """The chart stays as it is meanwhile: no join, no number that ends the access."""
    if not conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (pid,)).fetchone():      # joined into another chart a moment ago: that ended the access
        raise HTTPException(401, portal.START)


@app.post("/portal/messages", dependencies=PAGE)
def portal_write(body: MessageIn, scope: _Scope = Depends(_who)):
    with auth.db_required("portal"), scope as (conn, pid):
        _held(conn, pid)
        had = conn.execute("SELECT words, about, eye, call_id, patient_id = %(p)s AND sent_by IS NULL AS mine FROM portal_messages WHERE message_id = %(m)s", {"m": body.message_id, "p": pid}).fetchone()
        if had and (not had["mine"] or (had["words"], had["about"]) != (body.words, body.about)):
            raise HTTPException(409, "This was not sent. Please sign out and in again, then look whether your message is here.")
        lately = calls._treated(conn, pid)
        ours = conn.execute("SELECT words FROM portal_messages WHERE patient_id = %s AND about = %s AND sent_by IS NOT NULL AND taken_back_at IS NULL ORDER BY sent_at DESC LIMIT 1", (pid, body.about)).fetchone()
        u = weigh(body.words, body.about, lately, bool(ours) and "?" in ours["words"])
        if not had:
            n = conn.execute("SELECT count(*) AS n FROM portal_messages WHERE patient_id = %s AND sent_by IS NULL AND sent_at > now() - interval '1 day'", (pid,)).fetchone()["n"]
            if n >= (AT_MOST if u["why"] else A_DAY):      # what is worrying goes through for longer
                raise HTTPException(429, "That is a lot of messages for one day, and this one was not sent. Please call us now.")
            call = _to_the_doctors(conn, pid, body.words, u["why"], lately) if u["why"] else None
            conn.execute("INSERT INTO portal_messages (message_id, patient_id, about, words, call_id) VALUES (%s, %s, %s, %s, %s)", (body.message_id, pid, body.about, body.words, call))
            if call or u["thanks"]:      # one place: the call list, which the front desk sees as well
                conn.execute("UPDATE portal_messages SET settled = %s, settled_at = now() WHERE message_id = %s", ("doctors" if call else "nothing", body.message_id))
        return {"call": u["call"], "ask": u["ask"] and not (had and had["eye"] is not None), **_conversation(conn, pid)}


@app.post("/portal/messages/eye", dependencies=PAGE)
def portal_eye(body: EyeIn, scope: _Scope = Depends(_who)):
    """The answer to the one question. The first "yes" goes to the doctors, whatever became of the message meanwhile, also when they have answered it already: they did not know that. "No" after a "yes" takes nothing back."""
    with auth.db_required("portal"), scope as (conn, pid):
        _held(conn, pid)
        m = conn.execute(f"SELECT message_id, words, call_id, eye FROM portal_messages WHERE message_id = %(m)s AND {_MINE} AND sent_by IS NULL AND sent_at > now() - interval '1 day' FOR UPDATE", {"p": pid, "m": body.message_id}).fetchone()
        if not m:
            raise HTTPException(404, "This message is not here any more. Please call us.")
        if not m["eye"]:
            conn.execute("UPDATE portal_messages SET eye = %s WHERE message_id = %s", (body.worse, m["message_id"]))
        if body.worse and not m["eye"]:
            call = _to_the_doctors(conn, pid, m["words"], [EYE], calls._treated(conn, pid))
            conn.execute("UPDATE portal_messages SET call_id = %s, settled_at = coalesce(settled_at, now()), settled = coalesce(settled, 'doctors') WHERE message_id = %s", (call, m["message_id"]))
        return {"call": "now" if body.worse or m["eye"] else "", "ask": False, **_conversation(conn, pid)}


@app.post("/portal/messages/read", dependencies=PAGE)
def portal_read(body: ReadIn, scope: _Scope = Depends(_who)):
    with auth.db_required("portal"), scope as (conn, pid):
        conn.execute(f"UPDATE portal_messages SET read_at = now() WHERE message_id = ANY(%(m)s) AND {_MINE} AND sent_by IS NOT NULL AND read_at IS NULL AND taken_back_at IS NULL", {"p": pid, "m": body.message_ids})
        return {"ok": True}


@app.get("/portal/bill", dependencies=[Depends(portal._quiet)])
def portal_bill(scope: _Scope = Depends(_who)):
    with auth.db_required("portal"), scope as (conn, pid):
        conn.execute("SELECT set_config('app.portal_patient', %s, true)", (str(pid),))      # from here on no other patient is there (083)
        f = statements._of(conn, pid)
        assert f["patient_id"] == pid
        return bill_of(f, statements._clinic(conn), db.today(conn))


def bill_of(f, clinic, today) -> dict:
    """Only what is certain, as the printed statement says it (statements.state): what is asked for now, what it is for, which visits nobody knows about yet, which earlier page must not be paid, and the last payments."""
    page, gone = statements.state(f, clinic, today, letter=True)["page"], {y["voids"] for y in f["payments"] if y["kind"] == "void"}
    paid = [{"day": dt.datetime.fromisoformat(y["at"]).date(), "kind": y["kind"], "amount": statements._money(abs(Decimal(y["amount"])))} for y in f["payments"] if y["kind"] != "void" and y["payment_id"] not in gone]
    plan = page.get("plan")
    return {"ask": page["ask"], "plan": plan and {k: plan[k] for k in ("now", "by", "monthly", "rest")}, "visits": [v for v in page["visits"] if v["left"] != "0.00"], "unknown": page["unknown"], "replaces": page["replaces"], "payments": paid[::-1][:5]}


# ---------- the clinic ----------

_ROWS = ("SELECT m.*, u.full_name AS by, m.sent_by IS NULL AS theirs, m.charts = chart_mark(m.patient_id) AS same FROM portal_messages m LEFT JOIN users u ON u.user_id = m.sent_by ")
_OPEN = "m.sent_by IS NULL AND m.settled IS NULL"
_SENT = "m.sent_by IS NOT NULL AND m.read_at IS NULL AND m.told_at IS NULL AND m.taken_back_at IS NULL"


def _for(role) -> list[str]:
    """What this role may see: the billing what is about a bill, everybody else all of it."""
    return ["bill"] if role == "biller" else ["", "bill"]


def _reach(conn, pid) -> dict | None:
    """The access with which this patient can read an answer now."""
    a = portal._account(conn, pid)
    return a if a and a["alive"] else None


def _public(r: dict) -> dict:
    return {"id": r["message_id"], "theirs": r["theirs"], "by": r["by"], "about": r["about"], "words": r["words"], "at": r["sent_at"], "eye": r["eye"], "settled": r["settled"], "doctors": r["call_id"] is not None and r["theirs"],
            "read_at": r["read_at"], "told_at": r["told_at"], "taken_back": r["taken_back_at"] is not None}


@app.get("/messages")
def messages(user=Depends(auth.require_role(*DESK)), conn=conn_for):
    """One row for each patient and matter: somebody waits for an answer, or an answer did not reach them."""
    now = conn.execute("SELECT now() AS t").fetchone()["t"]
    who = conn.execute(f"SELECT DISTINCT m.patient_id, m.about, p.first_name, p.last_name, p.dob, p.phone, p.language, p.needs_interpreter FROM portal_messages m JOIN patients p USING (patient_id, clinic_id) WHERE ({_OPEN} OR {_SENT}) AND m.about = ANY(%s)", (_for(user["role"]),)).fetchall()
    out = []
    for w in who:
        thread = conn.execute(f"{_ROWS} WHERE m.patient_id = %s AND m.about = %s ORDER BY m.sent_at, m.message_id", (w["patient_id"], w["about"])).fetchall()
        reach = _reach(conn, w["patient_id"])
        waits = [m for m in thread if m["theirs"] and not m["settled"]]
        unread = [m for m in thread if not m["theirs"] and not (m["read_at"] or m["told_at"] or m["taken_back_at"])]      # all of it, as soon as there is a row: "told by phone" ends all of it
        if not waits and not any(not reach or not m["same"] or now - m["sent_at"] > NOT_READ[m["call_id"] is not None] for m in unread):
            continue
        lately = bool(calls._treated(conn, w["patient_id"]))
        at = (waits or unread)[0]["sent_at"]
        before = [m for m in thread if m not in waits and m not in unread][-3:]
        out.append({**w, "waits": [_public(m) for m in waits], "unread": [_public(m) for m in unread], "before": [_public(m) for m in before], "seen": thread[-1]["message_id"], "reach": reach is not None,
                    "at": at, "late": now - at > LONG, "unsure": any(m["eye"] is None and weigh(m["words"], m["about"], lately)["ask"] for m in waits), "_read": [*waits, *unread, *before]})
    audit.read(conn, "patients", out, "patient_id")
    audit.read(conn, "portal_messages", [m for x in out for m in x.pop("_read")], "message_id")
    return sorted(out, key=lambda x: (not x["unsure"], x["at"]))


def _thread(conn, pid, role) -> dict:
    rows = conn.execute(f"{_ROWS} WHERE m.patient_id = %s AND m.about = ANY(%s) ORDER BY m.sent_at, m.message_id", (pid, _for(role))).fetchall()
    return {"messages": [_public(r) for r in audit.read(conn, "portal_messages", rows, "message_id")], "reach": _reach(conn, pid) is not None}


@app.get("/patients/{patient_id}/messages")
def patient_messages(patient_id: UUID, user=Depends(auth.require_role(*WRITERS)), conn=conn_for):
    _patient_exists(conn, patient_id)
    return _thread(conn, patient_id, user["role"])


class AnswerIn(_In):
    message_id: UUID
    words: WORDS
    about: Literal["", "bill"] = ""
    seen: UUID | None = None            # the newest message about this that stood on the screen, whoever wrote it
    task_id: UUID | None = None         # the front desk's "Tell the patient the doctor's answer": done with it


def _mine(user, about):
    if about not in _for(user["role"]):
        raise HTTPException(403, "The billing answers what is about a bill.")


def _newest(conn, pid, about) -> UUID | None:
    r = conn.execute("SELECT message_id FROM portal_messages WHERE patient_id = %s AND about = %s ORDER BY sent_at DESC, message_id DESC LIMIT 1", (pid, about)).fetchone()
    return r and r["message_id"]


def _settle(conn, user, pid, about, how, answer=None) -> list[dict]:
    return conn.execute(f"UPDATE portal_messages m SET settled = %s, settled_at = now(), settled_by = %s, settled_with = %s WHERE m.patient_id = %s AND m.about = %s AND {_OPEN} RETURNING m.*", (how, user["sub"], answer, pid, about)).fetchall()


@app.post("/patients/{patient_id}/messages", status_code=201)
def write(patient_id: UUID, body: AnswerIn, background: BackgroundTasks, user=Depends(auth.require_role(*WRITERS)), conn=conn_for):
    """The clinic writes: an answer to all that waits in this matter, or a first word. With `task_id` it is the doctor's answer to one call, and nothing else is answered by it: what waits keeps its own row."""
    _patient_exists(conn, patient_id)
    _mine(user, body.about)
    _held(conn, patient_id)
    had = conn.execute("SELECT patient_id, words, sent_by, about FROM portal_messages WHERE message_id = %s", (body.message_id,)).fetchone()
    if had:
        if (had["patient_id"], had["words"], str(had["sent_by"]), had["about"]) != (patient_id, body.words, user["sub"], body.about):
            raise HTTPException(409, "This was not sent. Load the page again and look at the messages first.")
        return _thread(conn, patient_id, user["role"])
    if not (a := _reach(conn, patient_id)):
        raise HTTPException(409, CALL)
    if join_charts.mixed_up(conn, patient_id, "frontdesk"):
        raise HTTPException(409, "Two people may share this chart. That is settled first: please call.")
    if not body.task_id and _newest(conn, patient_id, body.about) != body.seen:
        raise HTTPException(409, MEANWHILE)
    call = None
    if body.task_id:
        t = conn.execute("UPDATE tasks SET status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE task_id = %s AND patient_id = %s AND status = 'open' AND kind = 'call' AND title = %s AND news IS NULL "
                         "AND (role = %s OR %s = 'admin') RETURNING call_id", (user["sub"], SENT, body.task_id, patient_id, calls.SAY["line"], user["role"], user["role"])).fetchone()
        if not t:
            raise HTTPException(409, "The doctor has answered anew, or a colleague has told the patient. Nothing was sent: look at the list again.")
        call = t["call_id"]
    conn.execute("INSERT INTO portal_messages (message_id, patient_id, about, words, call_id) VALUES (%s, %s, %s, %s, %s)", (body.message_id, patient_id, body.about, body.words, call))
    if not call:
        _settle(conn, user, patient_id, body.about, "answered", body.message_id)
    clinic = conn.execute("SELECT name FROM clinics WHERE clinic_id = current_clinic()").fetchone()["name"]
    background.add_task(portal.send, a["contact"], f"{clinic}: there is a message for you on your page: {portal.address()}")
    return _thread(conn, patient_id, user["role"])


class OverIn(_In):
    about: Literal["", "bill"] = ""
    seen: UUID
    how: Literal["nothing", "told", "doctors"]      # needs no answer; somebody has called them; the doctors decide


@app.post("/patients/{patient_id}/messages/over")
def over(patient_id: UUID, body: OverIn, user=Depends(auth.require_role(*WRITERS)), conn=conn_for):
    _patient_exists(conn, patient_id)
    _mine(user, body.about)
    _held(conn, patient_id)
    if _newest(conn, patient_id, body.about) != body.seen:
        raise HTTPException(409, MEANWHILE)
    done = _settle(conn, user, patient_id, body.about, body.how)
    if body.how == "told":      # on the phone they hear what they have not read, too
        done += conn.execute(f"UPDATE portal_messages m SET told_at = now(), told_by = %s WHERE m.patient_id = %s AND m.about = %s AND {_SENT} RETURNING m.*", (user["sub"], patient_id, body.about)).fetchall()
    if not done:
        raise HTTPException(409, "A colleague has dealt with this already.")
    if body.how == "doctors":
        lately = calls._treated(conn, patient_id)
        # with them already, and not answered yet: no second call with the same words
        there = {c["call_id"] for c in conn.execute(f"SELECT c.call_id FROM patient_calls c {calls._NEWEST} WHERE c.call_id = ANY(%s) AND (w.answer IS NULL OR w.answer IN ('callback', 'again'))", ([m["call_id"] for m in done if m["call_id"]],)).fetchall()}
        done = sorted((m for m in done if m["call_id"] not in there), key=lambda m: m["sent_at"])
        whole = "\n".join(m["words"] for m in done)
        for some in ([done] if done and len(whole) <= 1600 else [[m] for m in done]):
            words = "\n".join(m["words"] for m in some)
            call = _to_the_doctors(conn, patient_id, words, worrying(words, treated=bool(lately)), lately, user)
            conn.execute("UPDATE portal_messages SET call_id = %s WHERE message_id = ANY(%s)", (call, [m["message_id"] for m in some]))
    return _thread(conn, patient_id, user["role"])


@app.post("/patients/{patient_id}/messages/{message_id}/take-back")
def take_back(patient_id: UUID, message_id: UUID, user=Depends(auth.require_role(*WRITERS)), conn=conn_for):
    """A message of the clinic that was wrong, or meant for somebody else. It leaves the patient's page at once. What the patient has read or heard already cannot be unread: the front desk gets a call to make. What it had answered waits again."""
    _patient_exists(conn, patient_id)
    _held(conn, patient_id)
    m = conn.execute("UPDATE portal_messages SET taken_back_at = now(), taken_back_by = %s WHERE message_id = %s AND patient_id = %s AND about = ANY(%s) AND sent_by IS NOT NULL AND taken_back_at IS NULL RETURNING about, words, read_at, told_at, call_id",
                     (user["sub"], message_id, patient_id, _for(user["role"]))).fetchone()
    if not m:
        raise HTTPException(409, "This message is not there any more.")
    conn.execute("UPDATE portal_messages SET settled = NULL, settled_at = NULL, settled_by = NULL, settled_with = NULL WHERE patient_id = %s AND settled_with = %s", (patient_id, message_id))
    heard = bool(m["read_at"] or m["told_at"])
    if heard:
        _task(conn, patient_id, None, "call", WRONG, None, "frontdesk", db.today(conn), f"\u201c{m['words']}\u201d was {'read' if m['read_at'] else 'told'} before it was taken back", True)
    if m["call_id"] and (w := conn.execute("SELECT answer FROM call_answers WHERE call_id = %s ORDER BY answered_at DESC LIMIT 1", (m["call_id"],)).fetchone()) and w["answer"] == "line":      # the doctor's answer is to be told again, unless the doctor has done something else since
        conn.execute("UPDATE tasks t SET status = 'open', done_at = NULL, done_by = NULL, resolution = NULL WHERE t.call_id = %(c)s AND t.status = 'done' AND t.resolution = %(r)s "
                     "AND t.created_at = (SELECT max(k.created_at) FROM tasks k WHERE k.call_id = %(c)s AND k.kind = 'call')", {"c": m["call_id"], "r": SENT})
    return {**_thread(conn, patient_id, user["role"]), "was_read": heard}


def separated(conn, pids, since):
    """Two charts were joined by mistake and are separate again: what somebody settled meanwhile may have been settled with the other person. It waits again, and what was told by phone counts as not told."""
    conn.execute("UPDATE portal_messages SET settled = NULL, settled_at = NULL, settled_by = NULL, settled_with = NULL, call_id = CASE WHEN settled = 'doctors' THEN NULL ELSE call_id END "
                 "WHERE patient_id = ANY(%s) AND sent_by IS NULL AND settled_at > %s AND (settled_by IS NOT NULL OR sent_at <= %s)", (list(pids), since, since))
    conn.execute("UPDATE portal_messages SET told_at = NULL, told_by = NULL WHERE patient_id = ANY(%s) AND told_at > %s", (list(pids), since))


def can_send(conn, tasks: list[dict]) -> None:
    """Beside the front desk's "Tell the patient the doctor's answer": `portal`, when the patient had written here and can read it here. The doctor's words, to be read and sent."""
    for t in tasks:
        if t["kind"] != "call" or t["status"] != "open" or t["title"] != calls.SAY["line"] or t["news"] is not None or not t["call_id"]:
            continue
        m = conn.execute("SELECT 1 FROM patient_calls WHERE call_id = %s AND on_portal", (t["call_id"],)).fetchone()
        w = m and conn.execute("SELECT w.answer, w.words, u.full_name FROM call_answers w JOIN users u ON u.user_id = w.answered_by WHERE w.call_id = %s ORDER BY w.answered_at DESC LIMIT 1", (t["call_id"],)).fetchone()
        if w and w["answer"] == "line" and _reach(conn, t["patient_id"]):
            t["portal"] = {"words": f"{w['full_name']}: {w['words']}"}
