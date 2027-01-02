"""Reminders before a visit by text message, and what patients answer (migration 080). Fixed rules, no AI, switched on per clinic in Settings.

THERE IS ONLY A TEST SENDER: a text is a row of `patient_texts`, nothing leaves the building. Production refuses the switch until a real sender exists (a contract, a BAA and andrew's yes).

What it does by itself, every ten minutes between 9 AM and 7 PM of the clinic (the worker):
 - up to three days before a visit one text ("reply YES or NO"), and one more the day before if nobody answered. The row is written before the text goes, so nobody ever gets it twice;
 - YES: the booking says "confirmed" (of this time with this doctor: a trigger takes it away when the booking is moved);
 - NO: the booking is cancelled the way the front desk cancels it, so the follow-up is to be booked again and the freed time is offered to whoever waits for one (waiting.py).
EVERYTHING ELSE IS LEFT TO A PERSON. An answer counts only as a whole known wording (coding_data/text_replies.json, read by the web demo, too); one more word, and the patient's own words stand in the
front desk's list. So does a NO that may do harm or may mean something else (`_rather_ask`). Words that are known to be bad ("sudden loss of vision") reach the doctors at once, as a phone call does.
The texts name the clinic, the first name, the day, the time and the doctor: never why somebody comes. What is answered to a patient is one of six fixed sentences; the staff do not write texts, they call.
Ours, to be confirmed before real use: three days, 9 to 7, the wording and the patient's consent to texts (a lawyer); a real carrier takes "CANCEL" for STOP, which is why the text asks for NO."""
import datetime as dt
import itertools
import json
import pathlib
import re
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from . import audit, auth, calls, config, db, hours, logsafe
from .call_words import worrying
from .main import AppointmentStatus, _patient_exists, app, appointment_status, conn_for
from .textcheck import required_text

DESK = ("frontdesk", "admin")
EVERY = "10 minutes"
AHEAD = 3                  # days before the visit
FROM, UNTIL = 9, 19        # o'clock in the clinic
AT_ONCE = 200              # texts in one pass
TOO_CLOSE = dt.timedelta(hours=2)      # a NO so shortly before the visit: they may be on the road, or the doctor has the chart open
ANSWERS = 30               # days: as long an answer belongs to the last reminder
NOBODY = {"sub": None, "role": "frontdesk"}      # cancelled by the patient's own answer: no name of ours stands on it
_AFTER_SURGERY = re.compile(r"\b(?:post|po ?\d+|pod|surg\w*|op|operat\w*|wound|stitch\w*|sutures?|(?:day|week|month) \d+)\b|\b\d+ ?(?:day|week|month)s? after\b", re.I)
NO_PHONE = "The clinic's phone number is missing. Enter it under Your clinic first: every text names it."
NOT_HERE = "There is no real text message service yet, only the test sender. Reminders cannot be switched on for real patients."

W = json.loads((pathlib.Path(__file__).parent / "coding_data" / "text_replies.json").read_text(encoding="utf-8"))
KINDS = ("yes", "no", "stop", "start", "wrong", "thanks")


# ---------- the rules, without a database

def number(phone: str | None) -> str | None:
    """Ten digits of a number in the USA that could get a text, or None: anything beside one plain number (an extension, two numbers, "work") is for a person."""
    p = re.fullmatch(r"(?:\+?1[ .-]?)?\(?([2-9]\d\d)\)?[ .-]?([2-9]\d\d)[ .-]?(\d{4})", (phone or "").strip())
    return "".join(p.groups()) if p else None


def _plain(said: str) -> str:
    return " ".join(re.sub(r"[.,!;:()\"“”*_-]+|[\U0001F3FB-\U0001F3FF\uFE0F]", " ", re.sub(r"['’`]", "", said.lower())).split())      # "?" stays: "yes?" is a question


def read(said: str, about: str = "") -> str:
    """What a whole message is: one of KINDS or "other". about: our text it answers ("Liked “Eye Clinic: Nora, ...”" is a thumb up on a phone of another make)."""
    t = said.strip().lower()
    if m := re.fullmatch(r"(?:liked|loved) [\"“](.{12,}?)(?:…|\.\.\.)?[\"”]", t, re.S):
        return "yes" if about.lower().startswith(m[1]) else "other"
    t = _plain(t)
    for kind in KINDS:
        if t in W[kind]:
            return kind
    for p in W["polite"]:      # "yes, thank you": only behind a yes. "no thank you" may be meant for something else
        if t.endswith(" " + p) and t[:-len(p) - 1] in W["yes"]:
            return "yes"
    return "other"


def cannot(p: dict, stop: str | None = None) -> str | None:
    """Why this patient gets no text, in the words of the front desk; None: they can."""
    language = (p["language"] or "").strip().lower()
    sign = language == "american sign language"
    return ("no phone number on file" if not (p["phone"] or "").strip() else "no number that can get a text" if not number(p["phone"]) else
            {"stop": "does not want texts", "wrong": "that number is somebody else's", "staff": "does not want texts"}[stop] if stop else
            f"speaks {p['language'].strip()}, the texts are in English" if language not in ("", "english") and not sign else "needs an interpreter" if p["needs_interpreter"] and not sign else None)


def _clock(t: dt.datetime) -> str:
    return f"{t:%-I:%M %p}"


def when(visits: list[dict], today: dt.date | None = None, place: str = "office") -> str:
    """ "tomorrow, Tuesday, Jan 5 at 10:00 AM with Dr. A and at 2:30 PM with Dr. B" (local: the clinic's clock). place: which of the two names of an office (`_PLACE`) is said; none in a clinic with one."""
    day = visits[0]["local"].date()
    return ("tomorrow, " if today and day == today + dt.timedelta(days=1) else "") + f"{day:%A, %b %-d} " + " and ".join(f"at {_clock(v['local'])} with {v['provider']}" + (f" at {v[place]}" if v.get(place) else "") for v in visits)


def _facts(visits: list[dict]) -> str:
    """What is kept of a reminder (`words`) and compared later: the office by its name alone, so that a corrected street is no news."""
    return when(visits, place="at_office")


def _true(words: str, visits: list[dict]) -> bool:
    """Does this reminder still say what is booked? One from before the second office was added named none: then everything was at the first one."""
    return words == _facts(visits) or all(v["first_office"] for v in visits) and words == when(visits, place="")


def text(key: str, clinic: dict, **words) -> str:
    return W["texts"][key].format(clinic=clinic["name"], phone=clinic["phone"] or "the clinic", **words)


# ---------- sending

class TestSender:
    """Keeps every text here. A number that ends in 0000 cannot be reached, so that this can be seen, too."""
    __test__ = False

    def send(self, phone: str, body: str) -> None:
        if phone.endswith("0000"):
            raise RuntimeError("not delivered")


def sender():
    """A real one (an SMS company with a contract and a BAA) goes here. It must send AFTER the row is committed, as `_send` does, and hand what comes back to `incoming`."""
    if config.mode() == "production":
        raise RuntimeError("the test sender is refused in production")
    return TestSender()


def possible() -> bool:
    return config.mode() != "production"


# ---------- who gets a text

# office: as it is said to the patient (NULL with one office); at_office: its name; first_office: the one that was there before there were several
_PLACE = (f"{hours.AT} AS office, (SELECT o.name FROM offices o WHERE o.office_id = a.office_id) AS at_office, "
          "a.office_id IS NULL OR a.office_id = (SELECT o.office_id FROM offices o ORDER BY o.created_at, o.name LIMIT 1) AS first_office")
_BOOKED = ("SELECT a.appointment_id, a.patient_id, a.starts_at, a.starts_at::timestamp AS local, a.starts_at::date - current_date AS away, a.confirmed_at, a.created_at::date = current_date AS fresh, "
           f"{_PLACE}, u.full_name AS provider, p.first_name, p.last_name, p.phone, p.language, p.needs_interpreter FROM appointments a JOIN patients p USING (patient_id, clinic_id) JOIN users u ON u.user_id = a.provider_id "
           "WHERE a.status = 'scheduled' AND a.starts_at::date BETWEEN current_date + 1 AND current_date + %(n)s AND (%(p)s::uuid IS NULL OR a.patient_id = %(p)s) ORDER BY a.starts_at, a.appointment_id")


def _days(conn, patient_id=None) -> list[dict]:
    """One entry for each patient and day of the next days: the bookings, the texts about them, and what comes next: step 1 or 2, or why a person has to call (`call`), or neither."""
    rows = conn.execute(_BOOKED, {"n": AHEAD, "p": patient_id}).fetchall()
    shut = hours.unknown(conn)[0].keys()      # nobody is there at that time: the desk calls and moves them
    stops = {s["phone"]: s["why"] for s in conn.execute("SELECT phone, why FROM text_stops WHERE over_at IS NULL").fetchall()}
    sent = conn.execute("SELECT patient_id, named, words, step, state, phone, at::date = current_date AS today FROM patient_texts WHERE step IS NOT NULL AND named && %s ORDER BY at DESC", ([r["appointment_id"] for r in rows],)).fetchall()
    unread = {(t["phone"], t["patient_id"]) for t in conn.execute("SELECT phone, patient_id FROM patient_texts WHERE state = 'open'").fetchall()}
    days: dict = {}
    for r in rows:
        days.setdefault((r["patient_id"], r["local"].date()), []).append(r)
    out = []
    for visits in days.values():
        a, phone, ids = visits[0], number(visits[0]["phone"]), {v["appointment_id"] for v in visits}
        # what they know: the newest texts about these visits, as long as they say what is true now and went to this number. Moved, moved back, another doctor: they are told again
        told = [t for t in sent if t["patient_id"] == a["patient_id"] and ids & set(t["named"])]
        had = {t["step"]: t for t in itertools.takewhile(lambda t: t["phone"] == phone and _true(t["words"], visits), told)}
        d = {**a, "visits": visits, "phone10": phone, "texted": bool(had), "confirmed": all(v["confirmed_at"] for v in visits), "step": None, "call": None}
        out.append(d)
        if d["confirmed"] or ids & shut or any(p == a["patient_id"] for _, p in unread):      # unread: the front desk has an answer of theirs in front of them
            continue
        known = all(v["fresh"] for v in visits) and not told      # booked today: they know
        if why := cannot(a, stops.get(phone)):
            d["call"] = None if known else why
        elif any(t["state"] == "failed" for t in had.values()):
            d["call"] = "the text did not arrive"
        elif not had:
            d["step"] = None if known else 1
        elif a["away"] == 1 and 2 not in had and not any(t["today"] for t in had.values()):
            d["step"] = 2
        if d["step"] and any(n == phone for n, _ in unread):
            d["step"], d["call"] = None, "somebody else on this number wrote, and nobody has read that yet"
    return out


def _clinic(conn) -> dict:
    return conn.execute("SELECT name, phone, reminders, reminders_ran, extract(hour FROM now()::timestamp)::int AS hour, EXISTS (SELECT 1 FROM patient_texts) AS used FROM clinics WHERE clinic_id = current_clinic()").fetchone()


def _write(conn, patient_id, day: dt.date) -> dict | None:
    """The row of one reminder, worked out once more with the patient's chart locked: a booking moved, cancelled or confirmed a moment ago gets none."""
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,))
    c = _clinic(conn)
    d = next((d for d in _days(conn, patient_id) if d["local"].date() == day), None)
    if not d or not d["step"] or not c["reminders"]:
        return None
    return conn.execute("INSERT INTO patient_texts (patient_id, way, phone, body, state, appointment_id, starts_at, named, words, step) VALUES (%s, 'out', %s, %s, 'sending', %s, %s, %s, %s, %s) RETURNING text_id, phone, body",
                        (patient_id, d["phone10"], text("reminder", c, first=d["first_name"], when=when(d["visits"], db.today(conn))), d["appointment_id"], d["starts_at"], [v["appointment_id"] for v in d["visits"]], _facts(d["visits"]), d["step"])).fetchone()


def _send(clinic_id, url, t: dict) -> bool:
    """After the row is on file. A fault in here leaves it on 'sending': never sent again, after ten minutes the patient is on the list to be called."""
    try:
        sender().send(t["phone"], t["body"])
        state, why = "sent", None
    except Exception as exc:
        print("reminders: a text did not go:", logsafe.error(exc))
        state, why = "failed", "not delivered"
    with db.scoped(clinic_id, "", url) as conn:
        conn.execute("UPDATE patient_texts SET state = %s, why = %s WHERE text_id = %s AND state = 'sending'", (state, why, t["text_id"]))
    return state == "sent"


def run(clinic_id, url=None) -> int:
    """One pass for one clinic."""
    if not possible():
        return 0
    with db.scoped(clinic_id, "", url) as conn:
        if not conn.execute("UPDATE clinics SET reminders_ran = now() WHERE clinic_id = current_clinic() AND reminders RETURNING 1").fetchone():
            return 0
        conn.execute("UPDATE patient_texts SET state = 'failed', why = 'nobody knows whether it went' WHERE state = 'sending' AND at < now() - interval '10 minutes'")
        if not FROM <= _clinic(conn)["hour"] < UNTIL:
            return 0
        due = [(d["patient_id"], d["local"].date()) for d in _days(conn) if d["step"]][:AT_ONCE]
    n = 0
    for patient_id, day in due:
        try:
            with db.scoped(clinic_id, "", url) as conn:
                t = _write(conn, patient_id, day)
            n += bool(t) and _send(clinic_id, url, t)
        except Exception as exc:      # one patient's trouble holds up nobody else; tried again in the next pass
            print("reminders: one could not be written:", logsafe.error(exc))
    return n


def run_due() -> int:
    """Called by the worker, as desk.run_due."""
    with db.connect(config.WORKER_DATABASE_URL) as conn, conn.transaction():
        due = [r["clinic_id"] for r in conn.execute("SELECT clinic_id FROM reminders_due(%s::interval)", (EVERY,)).fetchall()]
    n = 0
    for clinic in due:
        try:
            n += run(clinic)
        except Exception as exc:
            print("reminders failed for one clinic, will retry:", logsafe.error(exc))
    return n


# ---------- what comes back

def _rather_ask(conn, t: dict, a: list[dict]) -> str | None:
    """Why a clear NO does not cancel by itself. The booking then stays, and the front desk reads why."""
    if len(t["named"]) > 1:
        return "has two visits that day"
    b = a[0]
    if b["starts_at"] < conn.execute("SELECT now() AS t").fetchone()["t"] + TOO_CLOSE:
        return "the visit begins soon"
    if b["visit_type"] == "post-op" or _AFTER_SURGERY.search(b["reason"] or "") or conn.execute("SELECT 1 FROM recalls WHERE recall_id = %s AND surgery_id IS NOT NULL", (b["recall_id"],)).fetchone():
        return "this visit belongs to an operation"
    lately = calls._treated(conn, b["patient_id"])
    if worrying(b["reason"], booked=True, treated=bool(lately)):
        return "look at why they come before you cancel"
    if lately:
        return f"{lately}: ask whether the visit can wait"
    if c := conn.execute("SELECT urgent FROM patient_calls WHERE patient_id = %s AND taken_at > now() - interval '30 days' ORDER BY urgent DESC LIMIT 1", (b["patient_id"],)).fetchone():
        return "called about the eye lately" if c["urgent"] else "called lately: look at that first"
    return None


_ASKED = re.compile(r"\?|\b(?:reply (?:yes|no|if|with|to)|yes or no|answer)\b", re.I)


def _whose(conn, phone: str) -> list:
    """Everybody a text from this number may come from: whose chart has it, and who was ever written to on it."""
    like = conn.execute("SELECT patient_id, phone FROM patients WHERE right(regexp_replace(phone, '\\D', '', 'g'), 10) = %s", (phone,)).fetchall()
    return sorted({p["patient_id"] for p in like if number(p["phone"]) == phone} | {t["patient_id"] for t in conn.execute("SELECT DISTINCT patient_id FROM patient_texts WHERE phone = %s", (phone,)).fetchall()})


def incoming(conn, phone: str, said: str) -> dict:
    """A patient's text. A clear YES or NO does something only when it answers the newest reminder, and everything that reminder said is still true; else the words go to a person. Nothing that
    comes in is ever dropped without a row. The charts of everybody on that number are locked first (then the bookings, as everywhere)."""
    said = said.strip()[:1600]
    who = _whose(conn, phone)
    conn.execute("SELECT 1 FROM patients WHERE patient_id = ANY(%s) ORDER BY patient_id FOR NO KEY UPDATE", (who,))
    before = (conn.execute("SELECT why FROM text_stops WHERE phone = %s AND over_at IS NULL", (phone,)).fetchone() or {"why": None})["why"]
    clinic, now = _clinic(conn), conn.execute("SELECT now() AS t").fetchone()["t"]
    ours = conn.execute("SELECT * FROM patient_texts WHERE phone = %s AND way = 'out' ORDER BY at DESC LIMIT 200", (phone,)).fetchall()
    last = ours[0] if ours else {"step": None, "sentence": None, "body": ""}
    told = [t for t in ours if t["step"] and t["at"] > now - dt.timedelta(days=ANSWERS)]
    kind, result, why, t = read(said, last["body"]), "desk", None, (told or [x for x in ours if x["step"]] or [None])[0]
    heard = kind == "thanks" or kind == "yes" and (_plain(said) in W["heard"] or said[:5].lower() in ("liked", "loved"))      # "ok": behind an answer of ours it only says that they have read it
    if kind in ("stop", "wrong"):
        conn.execute("INSERT INTO text_stops (phone, why) VALUES (%s, %s) ON CONFLICT (clinic_id, phone) WHERE over_at IS NULL DO UPDATE SET why = excluded.why WHERE text_stops.why = 'staff'", (phone, kind))
        result, why = ("none", None) if kind == "stop" else ("desk", "wrong number: ask for the right one. Nothing more goes to it")
    if not who:      # nobody we know; a real sender needs a list for these
        return {"kind": kind, "result": "unknown", "answer": None}
    booked = {a["appointment_id"]: a for a in conn.execute(f"SELECT a.*, a.starts_at::timestamp AS local, {_PLACE}, u.full_name AS provider, p.first_name, p.phone FROM appointments a JOIN patients p USING (patient_id, clinic_id) JOIN users u ON u.user_id = a.provider_id "
                                                           "WHERE a.appointment_id = ANY(%s) ORDER BY a.appointment_id FOR UPDATE OF a", ([x for t in told for x in t["named"]],)).fetchall()}
    shut = hours.unknown(conn)[0].keys()
    of = lambda t: sorted((booked[x] for x in t["named"] if x in booked and booked[x]["patient_id"] == t["patient_id"]), key=lambda a: (a["starts_at"], a["appointment_id"]))      # a chart that was separated took its booking along
    off = lambda t: all(a["status"] == "cancelled" for a in of(t)) and bool(of(t))
    stands = lambda t: len(of(t)) == len(t["named"]) and _true(t["words"], of(t)) and all(a["status"] == "scheduled" and number(a["phone"]) == phone for a in of(t)) and not shut & set(t["named"])
    sure = lambda t: all(a["confirmed_at"] for a in of(t))
    # the visits an answer may be about; a booking that was announced again counts with its newest text only. One that stood beside it and was moved since still counts: nobody has told them its new day yet
    again = lambda i, t: [x for x in t["named"] if any(x in n["named"] for n in told[:i])]      # noqa: E731
    left = lambda i, t: [x for x in t["named"] if x not in again(i, t) and not (x in booked and booked[x]["status"] == "cancelled")]      # noqa: E731
    ahead = [t for i, t in enumerate(told) if t["starts_at"] > now and (not again(i, t) or left(i, t))]
    others = [x for x in ahead if x is not t and not off(x)]
    unread = conn.execute("SELECT 1 FROM patient_texts WHERE phone = %s AND state = 'open'", (phone,)).fetchone()
    # a text of ours that was not about a visit (feedback.py): a YES or NO may answer that one. As our last text it stops both; sent in the last days, with a reminder behind it, it stops a NO, and a YES if it asked something
    beside, lately = last["sentence"] in ("survey", "notice"), [x for x in ours if x["sentence"] in ("survey", "notice") and x["at"] > now - dt.timedelta(days=3)]
    beside = beside or bool(lately) and (kind == "no" or any(x["sentence"] == "notice" and _ASKED.search(x["body"]) for x in lately))
    if heard and kind == "yes" and last["sentence"] == "survey" and _plain(said) not in ("ok", "okay", "k"):
        why = "says yes: to our question after the visit, or is something wrong with the eye?"
    elif heard and last["sentence"] in ("survey", "notice") and not all(sure(x) for x in ahead):
        why = "answers our other text, or the reminder? Ask whether they come"
    elif heard and last["sentence"] or kind == "thanks" and not unread and all(sure(x) for x in ahead):
        result = "none"
    elif kind == "start":
        if before == "wrong":      # the stranger who has that number
            why = "writes START from a number that was said to be wrong: ask who that is"
        else:
            conn.execute("UPDATE text_stops SET over_at = now() WHERE phone = %s AND over_at IS NULL", (phone,))
            result = "none"
    elif kind in ("yes", "no"):
        if before:
            why = f"says {kind}, and no texts go to this number"
        elif unread:
            why = f"says {kind}. Something else they wrote has not been dealt with yet"
        elif last["sentence"] == "other":
            why = f"says {kind}: to the visit, or to our sentence about the eye?"
        elif beside:
            why = f"says {kind}: " + ("to the visit, or to our other text?" if ahead else "to our question after the visit, or is something wrong with the eye?" if last["sentence"] == "survey" else "to our notice")
        elif t not in ahead:
            why = f"says {kind}, and no reminder is open"
        elif off(t):
            if kind == "yes":
                why = "says yes, but that visit was cancelled"
            elif conn.execute("SELECT 1 FROM appointments WHERE patient_id = ANY(%s) AND status = 'scheduled' AND starts_at > now()", (who,)).fetchone():
                why = "says no. The visit of the reminder is cancelled already, and another one is booked"
            else:
                result = "none"
        elif kind == "yes" and of(t) and all(a["status"] == "checked-in" for a in of(t)):
            result = "none"
        elif not stands(t):
            why = f"says {kind}, but " + ("this number is not on the chart any more" if any(number(a["phone"]) != phone for a in of(t)) else "nobody is there at that time: call and move them" if shut & set(t["named"]) else "the visit was changed since the reminder")
        elif kind == "yes" and [x for x in others if not (stands(x) and sure(x))] or kind == "no" and others:
            why = f"says {kind}, and there is more than one visit it may mean"
        elif kind == "yes":
            result = "none" if sure(t) else "confirmed"
            conn.execute("UPDATE appointments SET confirmed_at = now() WHERE appointment_id = ANY(%s) AND confirmed_at IS NULL", (t["named"],))
        elif not (why := _rather_ask(conn, t, of(t))):
            try:
                with conn.transaction():      # a fault in here must not take the patient's words with it
                    appointment_status(t["appointment_id"], AppointmentStatus(status="cancelled"), NOBODY, conn)
                result = "cancelled"
            except Exception as exc:
                print("reminders: a NO could not cancel:", logsafe.error(exc))
                why = "says no, and the visit could not be cancelled by itself: please do it"
    asks, patient_id = kind in ("other", "thanks") and result == "desk", t["patient_id"] if t and t["patient_id"] in who else who[0]
    if asks and len(who) > 1:
        why = "this number belongs to more than one patient: ask who wrote"
    call = _to_the_doctors(conn, patient_id, phone, said, several=len(who) > 1) if asks else None
    about = of(t) if t else []      # the booking the row stands for; none when it is another patient's by now
    conn.execute("INSERT INTO patient_texts (patient_id, way, phone, body, state, appointment_id, starts_at, named, read_as, result, why, call_id) VALUES (%s, 'in', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                 (patient_id, phone, said, "open" if result == "desk" else "done", *((t["appointment_id"], t["starts_at"], t["named"]) if about else (None, None, [])), kind, result, why, call))
    say = {"confirmed": "yes", "cancelled": "no", "desk": "wrong" if kind == "wrong" else "other"}.get(result) or (kind if kind in ("stop", "start") else None)
    # who wrote STOP hears nothing more, and a phone that answers by itself ("I'm driving") must not talk with us all day
    if not say or before and not (before == "staff" and kind == "stop") and not (kind == "start" and result == "none") or any(x["sentence"] == say and x["at"] > now - dt.timedelta(hours=12) for x in ours if say in ("other", "stop", "start", "wrong")):
        return {"kind": kind, "result": result, "answer": None}
    body = text(say, clinic, **({"first": about[0]["first_name"], "when": when(about, db.today(conn))} if say in ("yes", "no") else {}))
    sender().send(phone, body)      # the test sender: nothing leaves, so it may stand in this transaction
    conn.execute("INSERT INTO patient_texts (patient_id, way, phone, body, state, sentence) VALUES (%s, 'out', %s, %s, 'sent', %s)", (patient_id, phone, body, say))
    return {"kind": kind, "result": result, "answer": body}


def _to_the_doctors(conn, patient_id, phone: str, said: str, user=None, several: bool = False) -> UUID | None:
    """The patient's words on the doctors' call list. By itself only with words that are known to be bad (call_words.py); with a press of the front desk (user) always."""
    lately = calls._treated(conn, patient_id)
    words = worrying(said, treated=bool(lately))
    if not words and not user:
        return None
    return conn.execute("INSERT INTO patient_calls (call_id, patient_id, said, phone, urgent, words, taken_by) VALUES (gen_random_uuid(), %s, %s, %s, true, %s, %s) RETURNING call_id",
                        (patient_id, said if len(said) > 2 else f'"{said}"', _written(phone), [*words, *([lately] if lately else []), *["this number belongs to more than one patient"] * several], user and user["sub"])).fetchone()["call_id"]


def _written(phone: str) -> str:
    return f"{phone[:3]}-{phone[3:6]}-{phone[6:]}"


# ---------- what the front desk sees

_ROWS = ("SELECT t.text_id, t.patient_id, t.body AS said, t.at, t.read_as, t.why, t.call_id, t.phone AS from_phone, t.appointment_id, t.starts_at AS told_at, cardinality(t.named) > 1 AS several, "
         "a.starts_at, a.status, a.provider_id, a.office_id, a.reason, a.visit_type, a.minutes, a.sooner_since, a.sooner_note, a.confirmed_at, a.recall_id, a.starts_at > now() AS ahead, u.full_name AS provider, p.first_name, p.last_name, p.dob, p.phone, p.language, p.needs_interpreter "
         "FROM patient_texts t JOIN patients p USING (patient_id, clinic_id) LEFT JOIN appointments a ON a.appointment_id = t.appointment_id AND a.patient_id = t.patient_id LEFT JOIN users u ON u.user_id = a.provider_id ")


@app.get("/texts", dependencies=[Depends(auth.require_role(*DESK))])
def texts(conn=conn_for):
    """open: answers a person has to read. call: who comes in the next days and cannot get a text. quiet: comes tomorrow, got a text and has not answered. today: what was sent and answered today."""
    c = _clinic(conn)
    rows = conn.execute(f"{_ROWS} WHERE t.state = 'open' ORDER BY t.at").fetchall()
    days = _days(conn) if c["reminders"] else []
    short = lambda d: {**{k: d[k] for k in ("patient_id", "first_name", "last_name", "phone", "language", "needs_interpreter", "appointment_id", "starts_at", "provider")}, "why": d["call"]}
    call, quiet = [short(d) for d in days if d["call"]], [short(d) for d in days if not d["call"] and d["away"] == 1 and d["texted"] and not d["confirmed"] and d["patient_id"] not in {r["patient_id"] for r in rows}]
    today = conn.execute("SELECT t.text_id, t.patient_id, p.first_name, p.last_name, t.starts_at, CASE WHEN t.way = 'out' THEN 'sent' ELSE t.result END AS what FROM patient_texts t JOIN patients p USING (patient_id, clinic_id) "
                         "WHERE t.at::date = current_date AND (t.step IS NOT NULL AND t.state = 'sent' OR t.way = 'in' AND t.result IN ('confirmed', 'cancelled')) ORDER BY t.at, t.text_id").fetchall()
    for some in (rows, call, quiet, today):
        audit.read(conn, "patients", some, "patient_id")
    audit.read(conn, "patient_texts", rows, "text_id")
    still = c["reminders"] and c["reminders_ran"] < conn.execute("SELECT now() - interval '1 hour' AS t").fetchone()["t"]
    return {"on": c["reminders"], "open": rows, "call": call, "quiet": quiet, "today": today, "trouble": "Reminders have stopped: no text went for an hour. Tell whoever runs the server." if still else None}


class Over(BaseModel):
    model_config = ConfigDict(extra="forbid")
    how: Literal["dealt", "comes", "cancel"]      # dealt with; "comes as booked"; the booking is cancelled
    starts_at: dt.datetime | None = None           # the booking's time that stood on the screen (comes, cancel)


def _open(conn, text_id) -> dict:
    t = conn.execute("SELECT * FROM patient_texts WHERE text_id = %s AND way = 'in'", (text_id,)).fetchone()
    if not t:
        raise HTTPException(404, "text not found")
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (t["patient_id"],))
    t = conn.execute("SELECT * FROM patient_texts WHERE text_id = %s FOR UPDATE", (text_id,)).fetchone()
    if t["state"] != "open":
        raise HTTPException(409, "somebody has dealt with this text already")
    return t


@app.post("/texts/{text_id}/over", dependencies=[Depends(auth.require_role(*DESK))])
def over(text_id: UUID, body: Over, user=Depends(auth.current_user), conn=conn_for):
    t = _open(conn, text_id)
    if body.how != "dealt":
        if len(t["named"]) > 1:
            raise HTTPException(409, "the reminder named two visits that day: open that day on the patient list and press it there for each of them")
        _sure(conn, t["appointment_id"], body.starts_at)
        if body.how == "cancel":
            appointment_status(t["appointment_id"], AppointmentStatus(status="cancelled"), user, conn)
        else:
            _confirm(conn, user, t["appointment_id"])
    conn.execute("UPDATE patient_texts SET state = 'done', over_at = now(), over_by = %s, over_how = %s WHERE text_id = %s", (user["sub"], body.how, text_id))
    return {"ok": True}


@app.post("/texts/{text_id}/doctors", dependencies=[Depends(auth.require_role(*DESK))])
def to_doctors(text_id: UUID, user=Depends(auth.current_user), conn=conn_for):
    """ "Something is wrong with the eye": the words go to the doctors like a phone call. The row stays until the front desk has dealt with it."""
    t = _open(conn, text_id)
    if not t["call_id"]:
        conn.execute("UPDATE patient_texts SET call_id = %s WHERE text_id = %s", (_to_the_doctors(conn, t["patient_id"], t["phone"], t["body"], user), text_id))
    return {"ok": True}


def _sure(conn, appointment_id, starts_at) -> None:
    a = conn.execute("SELECT status, starts_at, starts_at > now() AS ahead FROM appointments WHERE appointment_id = %s FOR UPDATE", (appointment_id,)).fetchone()
    if not a:
        raise HTTPException(404, "appointment not found")
    if a["status"] != "scheduled" or a["starts_at"] != starts_at or not a["ahead"]:
        raise HTTPException(409, "this booking was changed meanwhile: nothing was done. Look at the list again")


def _confirm(conn, user, appointment_id) -> None:
    conn.execute("UPDATE appointments SET confirmed_at = now(), confirmed_by = %s WHERE appointment_id = %s AND confirmed_at IS NULL", (user["sub"], appointment_id))


class Confirm(BaseModel):
    model_config = ConfigDict(extra="forbid")
    starts_at: dt.datetime


@app.post("/appointments/{appointment_id}/confirm", dependencies=[Depends(auth.require_role(*DESK))])
def confirm(appointment_id: UUID, body: Confirm, user=Depends(auth.current_user), conn=conn_for):
    """The front desk spoke with them: they come. No more texts about this visit."""
    conn.execute("SELECT 1 FROM patients WHERE patient_id = (SELECT patient_id FROM appointments WHERE appointment_id = %s) FOR NO KEY UPDATE", (appointment_id,))
    _sure(conn, appointment_id, body.starts_at)
    _confirm(conn, user, appointment_id)
    return {"ok": True}


# ---------- one patient's texts

@app.get("/patients/{patient_id}/texts", dependencies=[Depends(auth.require_role(*DESK))])
def of_patient(patient_id: UUID, conn=conn_for):
    """Everything that was written in both directions. test: the page may answer in the patient's place (there is no real sender)."""
    from . import feedback      # it is built on this file
    _patient_exists(conn, patient_id)
    p = conn.execute("SELECT phone, language, needs_interpreter FROM patients WHERE patient_id = %s", (patient_id,)).fetchone()
    s = conn.execute("SELECT why FROM text_stops WHERE phone = %s AND over_at IS NULL", (number(p["phone"]),)).fetchone()
    rows = audit.read(conn, "patient_texts", conn.execute("SELECT text_id, way, body, at, state, why, result, over_at, phone FROM patient_texts WHERE patient_id = %s ORDER BY at, text_id", (patient_id,)).fetchall(), "text_id")
    return {"on": _clinic(conn)["reminders"], "texts": rows, "stop": s and s["why"], "cannot": cannot(p, s and s["why"]), "test": possible() and any(t["way"] == "out" and t["phone"] == number(p["phone"]) for t in rows), **feedback.of_chart(conn, patient_id, number(p["phone"]))}


class Wants(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool


@app.put("/patients/{patient_id}/texts", dependencies=[Depends(auth.require_role(*DESK))])
def wants(patient_id: UUID, body: Wants, user=Depends(auth.current_user), conn=conn_for):
    """ "No texts": the patient said so at the desk. Who texted STOP has to text START; a "wrong number" is over when the front desk has asked the patient."""
    _patient_exists(conn, patient_id)
    phone = number(conn.execute("SELECT phone FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,)).fetchone()["phone"])
    if not phone:
        raise HTTPException(409, "no number that can get a text is on file")
    if not body.on:
        conn.execute("INSERT INTO text_stops (phone, why, by) VALUES (%s, 'staff', %s) ON CONFLICT DO NOTHING", (phone, user["sub"]))
    elif conn.execute("SELECT 1 FROM text_stops WHERE phone = %s AND over_at IS NULL AND why = 'stop'", (phone,)).fetchone():
        raise HTTPException(409, "They texted STOP from this phone. Only a text START from it turns the reminders on again.")
    else:
        conn.execute("UPDATE text_stops SET over_at = now() WHERE phone = %s AND over_at IS NULL", (phone,))
    return of_patient(patient_id, conn)


class Said(BaseModel):
    model_config = ConfigDict(extra="forbid")
    said: required_text(1, 1600)


@app.post("/patients/{patient_id}/texts/answer", dependencies=[Depends(auth.require_role(*DESK))])
def answer_as_patient(patient_id: UUID, body: Said, conn=conn_for):
    """TEST ONLY: what would come back from the patient's phone. With a real sender this route is gone."""
    if not possible():
        raise HTTPException(404, "Not Found")
    _patient_exists(conn, patient_id)
    phone = number(conn.execute("SELECT phone FROM patients WHERE patient_id = %s", (patient_id,)).fetchone()["phone"])
    if not phone:
        raise HTTPException(409, "no number that can get a text is on file")
    return incoming(conn, phone, body.said)


# ---------- Settings

@app.get("/clinic/reminders", dependencies=[Depends(auth.require_role(*DESK))])
def switch(conn=conn_for):
    c = _clinic(conn)
    return {"on": c["reminders"], "possible": possible(), "phone": bool((c["phone"] or "").strip()),
            "example": text("reminder", c, first="Nora", when=when([{"local": dt.datetime.combine(db.today(conn) + dt.timedelta(days=AHEAD), dt.time(10)), "provider": "Dr. Smith"}], db.today(conn)))}


@app.put("/clinic/reminders", dependencies=[Depends(auth.require_role("admin"))])
def set_switch(body: Wants, conn=conn_for):
    if body.on and not possible():
        raise HTTPException(409, NOT_HERE)
    if body.on and not switch(conn)["phone"]:
        raise HTTPException(409, NO_PHONE)
    c = conn.execute("UPDATE clinics SET reminders = %s, reminders_ran = now() - interval '10 minutes' WHERE clinic_id = current_clinic() RETURNING clinic_id", (body.on,)).fetchone()
    audit.event(conn, "ADMIN", "clinics", c["clinic_id"], {"reminders": body.on})
    return switch(conn)
