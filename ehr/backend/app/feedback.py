""" "How was your visit?", and a short notice to a group of patients (migration 088). Fixed rules, no AI, switched on per clinic in Settings; the texts go the way of the reminders (reminders.py).

THERE IS ONLY THE TEST SENDER: nothing leaves the building, and production refuses both until a real sender exists (a contract, a BAA and andrew's yes). No review site is connected.

THE QUESTION. The day after a signed visit one text with a link, to EVERYBODY who can get a text, at most once in 90 days. Who is asked never depends on how a visit went, on the doctor or on anything else
in the chart: asking only those who seem happy is what the FTC calls unfair. The page behind the link (/feedback) needs no sign-in and shows nothing of the patient: the clinic's name and the day.
AN ANSWER THAT IS UNHAPPY OR WORRYING REACHES A PERSON, in the same transaction:
 - "my eyes got worse since", or words that are known to be bad (call_words.py): the doctors' call list, and the page says "call us now";
 - whatever somebody adds to an answer the doctors have goes to them as well;
 - "poor" or "very poor", and every word that is not plain praise (`praise`, a closed list): one row in the front desk's patient list, until somebody has dealt with it.
The way to a public review stands on the page of EVERYBODY who has answered, in the same words, whatever the answer was. Nothing is given for it, and who pressed it is not noted.

A NOTICE ("closed on Monday", "the flu shots are here") is written by an administrator for one of three groups. None of them is made from a diagnosis or a treatment: who got the text would say who is ill.
News of the clinic go to whoever gets texts. AN OFFER goes only to patients who have signed for offers, for this very number (`offer_consents`): the law wants that in writing. A message some company pays
for needs more than this (a HIPAA authorization of each patient) and is not sent from here at all. STOP ends all of it, reminders too.
Ours, to be confirmed before real use: 90 days, 14 days, one and three years, the groups; consent and wording by a lawyer, also whether the question after a visit counts as an offer."""
import base64
import datetime as dt
import hashlib
import hmac
import re
import unicodedata
from collections import Counter
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, calls, config, db, join_charts, logsafe, portal, reminders
from .call_words import worrying
from .main import _patient_exists, app, conn_for
from .reminders import AT_ONCE, DESK, EVERY, _send, cannot, number, possible, text
from .tablet import _Scope
from .textcheck import required_text, trim

AGAIN = 90            # days between two questions to one patient
BACK = 14             # days: a visit longer ago is not asked about any more, or this long after what held the question was settled
LATEST = 45           # and never later than this
OPEN = 14             # days a link is good
SEEN, AWAY = 1095, 365
GOOD = 3              # days: a notice that has not reached everybody by then ends
LOW = 2               # "poor" and "very poor"
NOT_HERE = "There is no real text message service yet, only the test sender. This cannot be switched on for real patients."
MORE = "wrote more, the doctors have the first part"
WORSE = "says that the eyes got worse since the visit"
GONE = "This link is not in use any more. Please call the clinic."


# ---------- the rules, without a database

_PRAISE = (r"thanks?|thank you|thx|ty|you|very|much|a|lot|so|great|good|excellent|wonderful|amazing|awesome|fantastic|perfect|best|nice|kind|friendly|helpful|professional|caring|gentle|knowledgeable|thorough|"
           r"quick and (?:easy|painless|friendly)|fast and friendly|no complaints|(?:5|five) stars|no wait|short wait|on time|clean|pleasant|outstanding|superb|lovely|happy|pleased|staff|team|doctors?|dr|everyone|everybody|everything|all|office|clinic|service|care|experience|visit|the|an|and|is|was|were|are|my|our|your|"
           r"they|he|she|it|i|am|im|we|really|always|with|as|love|loved|keep up the good work|highly recommend|would recommend|exam|front desk|technicians?|techs?")
_PRAISE = re.compile(rf"(?:[\s,.!\u2764\uFE0F\U0001F44D\U0001F60A\U0001F642\U0001F64F]|\b(?:{_PRAISE})\b)+", re.I)


def praise(words: str | None, names: set[str] = frozenset()) -> bool:
    """Nothing in it that somebody has to read: every word is praise, or there is none. One unknown word, and a person reads it. names: the staff's; they count only right behind "Dr.", because a name may be a word ("Long")."""
    if re.search(r"\bso so\b", words or "", re.I):
        return False
    t = re.sub(r"\b(dr\.?|doctor) ([a-z'’-]+)", lambda m: m[1] if m[2].lower() in names else m[0], (words or "").replace("’", "'").replace("I'm", "Im"), flags=re.I)
    return not t.strip() or bool(_PRAISE.fullmatch(t))


_PRICE = re.compile(r"\d ?% ?off|\b(?:percent off|half (?:price|off)|sales?|discount\w*|coupons?|promo\w*|special offers?|\$ ?\d+ off|free gift|refer a friend)\b|\$ ?\d+ off", re.I)      # surely an offer: never as news
_OFFER = re.compile(r"\$|\d ?%|\b(?:percent|trunk shows?|frames|sunglasses|latisse|new (?:designer|styles?|collection)|come and see|off|sales?|discount\w*|free|special|deals?|promo\w*|coupons?|offers?|save|savings|buy|botox|fillers?|cosmetic|lasik|refer a friend|gifts?|prices?|dollars?)\b", re.I)
_HEALTH = re.compile(r"\b(?:glaucoma|macular|amd|cataracts?|diabet\w*|retin\w*|injections?|uveitis|keratoconus|dry eyes?|ulcer|cancer|floaters?|plaquenil|sugar|yearly|check-?ups?|surger\w*|eylea|avastin|lucentis|vabysmo|latanoprost|timolol|restasis|xiidra|prednisolone|drops?|your (?:disease|condition|treatment|medicines?|medications?|results?|diagnosis))\b", re.I)
_DAY = re.compile(r"\b(?:today|tonight|tomorrow|this (?:morning|afternoon|evening))\b", re.I)      # true on the day it is sent and no longer
_ASKS = re.compile(r"\?|\b(?:reply|answer|text us|write back|yes or no)\b", re.I)
_LINK = re.compile(r"https?:|www\.|\b[\w-]+\.(?:com|org|net|me|ly|co|io|us|health)\b", re.I)
_REVIEW = re.compile(r"\b(?:reviews?|stars?|google|yelp|healthgrades|facebook|rate us|ratings?)\b", re.I)


def look_again(kind: str, words: str) -> list[str]:
    """What an administrator should read once more before hundreds of people get it. It forbids nothing (what surely is an offer is refused as news: `_PRICE`)."""
    return [why for rx, why, on in (
        (_OFFER, "It reads like an offer. Offers go only to patients who signed for them: choose “An offer”.", kind == "news"),
        (_HEALTH, "It names an illness, a treatment or a medicine. Somebody else may see the text on the phone.", True),
        (_DAY, "It says “today” or “tomorrow”. Whoever has not got it by 7 PM today does not get it any more.", True),
        (_ASKS, "It asks for an answer. Every answer is one row at the front desk, and a “no” may be meant for a visit.", True),
        (_LINK, "There is a link or an address in it. Patients are warned of links in texts.", True),
        (_REVIEW, "It speaks of reviews. Ask everybody, not only happy patients, and promise nothing for it.", True)) if on and rx.search(words)]


def no_price(kind: str, words: str) -> None:
    if kind == "news" and _PRICE.search(words):
        raise HTTPException(409, "This is an offer. Offers go only to patients who signed for them: choose “An offer”.")


def key_of(survey_id) -> str:
    """The key in the link belongs to the row and is worked out anew: only its hash is on file."""
    return base64.urlsafe_b64encode(hmac.new(auth._secret().encode(), f"survey {survey_id}".encode(), hashlib.sha256).digest()[:18]).decode()


def _hash(key: str) -> bytes:
    return hashlib.sha256(key.encode()).digest()


def _day(d: dt.date) -> str:
    return f"{d:%A, %b %-d}"


# ---------- who is asked after a visit

def _clinic(conn) -> dict:
    return conn.execute("SELECT name, phone, surveys, survey_reviews, extract(hour FROM now()::timestamp)::int AS hour FROM clinics WHERE clinic_id = current_clinic()").fetchone()


# when the last thing that held the question was settled: a complaint that took us three weeks must not take the unhappy out of the survey
_HELD = ("greatest((SELECT max(t.over_at) FROM patient_texts t WHERE t.patient_id = e.patient_id AND t.at > e.date_of_service), (SELECT max(m.settled_at) FROM portal_messages m WHERE m.patient_id = e.patient_id AND m.sent_at > e.date_of_service), "
         "(SELECT max(w.answered_at) FROM call_answers w JOIN patient_calls c USING (call_id) WHERE c.patient_id = e.patient_id AND c.taken_at > e.date_of_service))")
# held, not left out: while something of theirs waits for an answer of ours, or a reminder for theirs, no other question goes out
_ASK = f"""SELECT DISTINCT ON (e.patient_id) e.encounter_id, e.patient_id, e.date_of_service, p.first_name, p.phone, p.language, p.needs_interpreter
  FROM encounters e JOIN patients p USING (patient_id, clinic_id)
  WHERE e.status IN ('signed', 'billed') AND e.date_of_service BETWEEN current_date - {LATEST} AND current_date - 1 AND (e.date_of_service >= current_date - {BACK} OR {_HELD} >= current_date - {BACK}) AND p.joined_into IS NULL AND (%(p)s::uuid IS NULL OR e.patient_id = %(p)s)
    AND NOT EXISTS (SELECT 1 FROM patient_surveys s WHERE (s.patient_id = e.patient_id AND s.asked_at > now() - interval '{AGAIN} days' OR s.encounter_id = e.encounter_id)
                      AND (s.encounter_id = e.encounter_id OR NOT EXISTS (SELECT 1 FROM patient_texts t WHERE t.survey_id = s.survey_id AND t.state = 'failed')))
    AND NOT EXISTS (SELECT 1 FROM patient_texts t WHERE t.patient_id = e.patient_id AND (t.state = 'open' OR t.step IS NOT NULL AND t.starts_at > now() AND t.at > now() - interval '5 days'
                      AND EXISTS (SELECT 1 FROM appointments a WHERE a.appointment_id = ANY(t.named) AND a.status = 'scheduled' AND a.confirmed_at IS NULL)))
    AND NOT EXISTS (SELECT 1 FROM portal_messages m WHERE m.patient_id = e.patient_id AND m.sent_by IS NULL AND m.settled_at IS NULL AND m.call_id IS NULL)
    AND NOT EXISTS (SELECT 1 FROM patient_calls c WHERE c.patient_id = e.patient_id AND c.taken_at > now() - interval '3 days' AND NOT EXISTS (SELECT 1 FROM call_answers w WHERE w.call_id = c.call_id))
  ORDER BY e.patient_id, e.date_of_service DESC, e.signed_at DESC"""


def _stops(conn) -> dict:
    return {s["phone"]: s["why"] for s in conn.execute("SELECT phone, why FROM text_stops WHERE over_at IS NULL").fetchall()}


def _to_ask(conn, patient_id=None) -> list[dict]:
    stops, two = _stops(conn), {r["patient_id"] for r in join_charts.shared(conn)}      # two: a chart that two people may share, nobody knows whose visit it was
    return [r for r in conn.execute(_ASK, {"p": patient_id}).fetchall() if not cannot(r, stops.get(number(r["phone"]))) and r["patient_id"] not in two]


def _ask(conn, patient_id) -> tuple[dict, str] | None:
    """The rows of one question, worked out once more with the chart locked, and the text as it goes out: the link stands in no row."""
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,))
    c, r = _clinic(conn), next(iter(_to_ask(conn, patient_id)), None)
    if not r or not c["surveys"]:
        return None
    phone, survey_id = number(r["phone"]), conn.execute("SELECT gen_random_uuid() AS id").fetchone()["id"]
    conn.execute("INSERT INTO patient_surveys (survey_id, patient_id, encounter_id, phone, key_hash, open_until) VALUES (%s, %s, %s, %s, %s, now() + make_interval(days => %s))",
                 (survey_id, patient_id, r["encounter_id"], phone, _hash(key_of(survey_id)), OPEN))
    body = lambda link: text("survey", c, first=r["first_name"], when=_day(r["date_of_service"]), link=link)      # noqa: E731
    t = conn.execute("INSERT INTO patient_texts (patient_id, way, phone, body, state, sentence, survey_id) VALUES (%s, 'out', %s, %s, 'sending', 'survey', %s) RETURNING text_id, phone, body", (patient_id, phone, body("(link)"), survey_id)).fetchone()
    return t, body(f"{address()}#{key_of(survey_id)}")


def address() -> str:
    return portal.address().removesuffix("/").removesuffix("/portal") + "/feedback"


def run(clinic_id, url=None) -> int:
    """One pass for one clinic: the questions after visits, then the notices that are on their way."""
    if not possible():
        return 0
    with db.scoped(clinic_id, "", url) as conn:
        conn.execute("UPDATE clinics SET feedback_ran = now() WHERE clinic_id = current_clinic()")
        conn.execute("UPDATE patient_texts SET state = 'failed', why = 'nobody knows whether it went' WHERE state = 'sending' AND sentence IN ('survey', 'notice') AND at < now() - interval '10 minutes'")
        c = _clinic(conn)
        if not reminders.FROM <= c["hour"] < reminders.UNTIL:
            return 0
        due = [r["patient_id"] for r in _to_ask(conn)][:AT_ONCE] if c["surveys"] else []
        going = [r["notice_id"] for r in conn.execute("SELECT notice_id FROM notices WHERE state = 'going' ORDER BY made_at").fetchall()]
    n = 0
    for patient_id in due:
        try:
            with db.scoped(clinic_id, "", url) as conn:
                t = _ask(conn, patient_id)
            n += bool(t) and _send(clinic_id, url, {**t[0], "body": t[1]})
        except Exception as exc:      # one patient's trouble holds up nobody else
            print("feedback: one question could not be written:", logsafe.error(exc))
    for notice_id in going:
        n += _pass(clinic_id, url, notice_id)
    return n


def run_due() -> int:
    """Called by the worker, as reminders.run_due."""
    with db.connect(config.WORKER_DATABASE_URL) as conn, conn.transaction():
        due = [r["clinic_id"] for r in conn.execute("SELECT clinic_id FROM feedback_due(%s::interval)", (EVERY,)).fetchall()]
    n = 0
    for clinic in due:
        try:
            n += run(clinic)
        except Exception as exc:
            print("feedback failed for one clinic, will retry:", logsafe.error(exc))
    return n


# ---------- the patient's page: nobody is signed in, the key in the link is all there is

class KeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=20, max_length=60)


class AnswerIn(KeyIn):
    rating: int | None = Field(None, ge=1, le=5)
    worse: bool | None = None
    words: str | None = Field(None, max_length=1500)


def _find(key: str) -> dict:
    with auth.db_required("feedback"), db.connect() as conn:
        found = conn.execute("SELECT * FROM survey_of(%s)", (_hash(key),)).fetchone()
    if not found:
        raise HTTPException(404, GONE)
    return found


def _shown(conn, s: dict, **more) -> dict:
    """Never a name, a doctor or what was answered: a link may be opened by somebody else."""
    c = _clinic(conn)
    day = conn.execute("SELECT date_of_service AS d FROM encounters WHERE encounter_id = %s", (s["encounter_id"],)).fetchone()["d"]
    return {"clinic": c["name"], "phone": c["phone"], "day": _day(day), "answered": s["answered_at"] is not None, "review": c["survey_reviews"], **more}


@app.post("/feedback/open")
def feedback_open(body: KeyIn):
    found = _find(body.key)
    with auth.db_required("feedback"), _Scope(found["clinic_id"], "/feedback/open") as conn:
        return _shown(conn, conn.execute("SELECT * FROM patient_surveys WHERE survey_id = %s", (found["survey_id"],)).fetchone())


@app.post("/feedback/send")
def feedback_send(body: AnswerIn):
    """One answer. A second one (the page heard nothing and sends it again, two tabs, something to add) is never refused and never lost: what is new in it counts like the first."""
    words = _trim(body.words)
    if body.rating is None and body.worse is None and not words:
        raise HTTPException(422, "nothing was answered")
    found = _find(body.key)
    with auth.db_required("feedback"), _Scope(found["clinic_id"], "/feedback/send") as conn:
        pid = conn.execute("SELECT patient_id FROM patient_surveys WHERE survey_id = %s", (found["survey_id"],)).fetchone()["patient_id"]
        conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (pid,))
        s = conn.execute("SELECT * FROM patient_surveys WHERE survey_id = %s FOR UPDATE", (found["survey_id"],)).fetchone()
        now, urgent = _take(conn, s, body.rating, body.worse, words)
        return _shown(conn, now, urgent=urgent)


def _trim(words: str | None) -> str | None:
    """No blank line stays inside one answer: blank lines stand between two (`words`). Signs that show nothing are no words."""
    words = trim(re.sub(r"\s*\n\s*", "\n", (words or "").replace("\0", "").replace("\r", "\n")))
    return words if any(unicodedata.category(c)[0] not in "CZM" and c not in "\u3164\u115f\u1160\uffa0" for c in words) else None


def weigh(s: dict, told: bool, rating, worse, words, lately, names) -> dict:
    """What is new in this answer and who has to hear of it; "same": nothing is. s: the row so far. told: the doctors have an unanswered "worse" of this patient. The demo runs this, too (demo_engine/bridge.py)."""
    bad = worrying(words, treated=bool(lately)) if words else []
    new_words = words if words and words not in (s["words"] or "").split("\n\n") else None
    low = rating is not None and rating <= LOW and rating != s["rating"]
    urgent = bool(worse or bad)
    if not (new_words or worse and not told or rating not in (None, s["rating"]) or worse is not None and s["worse"] is None):
        return {"same": True, "urgent": urgent}
    read = bool(new_words) and not praise(new_words, names)
    # whatever they add to something the doctors have goes there, too: "the other one as well" holds no bad word. And the front desk reads all of it: a bill may stand beside a pain
    why = [*([WORSE] if worse and not told else []), *(bad if new_words else [])] or ([MORE] if read and (s["worse"] or worse or s["call_id"]) else [])
    return {"same": False, "urgent": urgent or bool(why) and bool(s["worse"]), "new_words": new_words, "why": why, "read": low or read}


def _take(conn, s: dict, rating, worse, words) -> tuple[dict, bool]:
    """The row with what is new in this answer, and whether the page has to say "call us now"."""
    lately = calls._treated(conn, s["patient_id"])
    # "worse" is told to the doctors once, and again when they have answered the last time already
    told = bool(s["worse"]) and not (s["call_id"] and conn.execute("SELECT 1 FROM call_answers WHERE call_id = %s", (s["call_id"],)).fetchone())
    names = {w.lower() for u in conn.execute("SELECT full_name FROM users WHERE role = 'provider'").fetchall() for w in re.findall(r"[^\W\d_][\w'-]{2,}", u["full_name"])}
    x = weigh(s, told, rating, worse, words, lately, names)
    if x["same"]:
        return s, x["urgent"]
    new_words, why, read = x["new_words"], x["why"], x["read"]
    full = s["answers"] >= 20 or len(s["words"] or "") + len(new_words or "") > 3900
    if full and not why or s["answers"] >= 60:
        raise HTTPException(429, "You have written a lot already. Please call the clinic.")
    call = s["call_id"]
    if why:
        call = _to_the_doctors(conn, s, new_words, why, lately)
    row = conn.execute("UPDATE patient_surveys SET answered_at = now(), answers = answers + 1, rating = %s, worse = %s, words = %s, call_id = %s, waits = waits OR %s, over_at = CASE WHEN %s THEN NULL ELSE over_at END, "
                       "over_by = CASE WHEN %s THEN NULL ELSE over_by END WHERE survey_id = %s RETURNING *",
                       (rating if rating is not None else s["rating"], bool(worse or s["worse"]) if worse is not None or s["worse"] is not None else None, s["words"] if full and s["words"] else "\n\n".join(x for x in (s["words"], new_words) if x) or None, call, read, read, read, s["survey_id"])).fetchone()
    return row, x["urgent"]


def _to_the_doctors(conn, s: dict, words, why: list[str], lately, user=None) -> UUID:
    """The answer on the doctors' call list, as if they had called. user: a press of the front desk."""
    now = number(conn.execute("SELECT phone FROM patients WHERE patient_id = %s", (s["patient_id"],)).fetchone()["phone"])
    why = [*why, *([f"the link went to {reminders._written(s['phone'])}, another number than on the chart: ask who wrote"] if now != s["phone"] else [])]
    said = "Answered our question after the visit: " + (f"my eyes got worse since then. {words or ''}" if WORSE in why else words or "the visit was poor").strip()
    return conn.execute("INSERT INTO patient_calls (call_id, patient_id, said, phone, urgent, survey_id, words, taken_by) VALUES (gen_random_uuid(), %s, %s, %s, true, %s, %s, %s) RETURNING call_id",
                        (s["patient_id"], said[:1610].strip(), reminders._written(s["phone"]), s["survey_id"], list(dict.fromkeys([*why, *([lately] if lately else [])])), user and user["sub"])).fetchone()["call_id"]


# ---------- the front desk: what a person has to read

_ROWS = ("SELECT s.survey_id, s.patient_id, s.answered_at, s.rating, s.worse, s.words, s.answers, s.call_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM call_answers w WHERE w.call_id = s.call_id) AS doctors, s.phone AS sent_to, right(regexp_replace(coalesce(p.phone, ''), '\\D', '', 'g'), 10) <> s.phone AS other_phone, e.date_of_service, u.full_name AS provider, p.first_name, p.last_name, p.dob, p.phone, p.language, p.needs_interpreter "
         "FROM patient_surveys s JOIN patients p USING (patient_id, clinic_id) JOIN encounters e USING (encounter_id, clinic_id) JOIN users u ON u.user_id = e.provider_id ")


@app.get("/surveys", dependencies=[Depends(auth.require_role(*DESK))])
def surveys(conn=conn_for):
    rows = conn.execute(f"{_ROWS} WHERE s.waits ORDER BY s.answered_at").fetchall()
    audit.read(conn, "patients", rows, "patient_id")
    return audit.read(conn, "patient_surveys", rows, "survey_id")


class Read(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answers: int      # as many as stood on the screen: what came since was not read


def _waiting(conn, survey_id, body: Read) -> dict:
    pid = conn.execute("SELECT patient_id FROM patient_surveys WHERE survey_id = %s", (survey_id,)).fetchone()
    if not pid:
        raise HTTPException(404, "answer not found")
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (pid["patient_id"],))
    s = conn.execute("SELECT * FROM patient_surveys WHERE survey_id = %s FOR UPDATE", (survey_id,)).fetchone()
    if not s["waits"]:
        raise HTTPException(409, "somebody has dealt with this answer already")
    if s["answers"] != body.answers:
        raise HTTPException(409, "the patient has written more meanwhile: read it first")
    return s


@app.post("/surveys/{survey_id}/over", dependencies=[Depends(auth.require_role(*DESK))])
def survey_over(survey_id: UUID, body: Read, user=Depends(auth.current_user), conn=conn_for):
    _waiting(conn, survey_id, body)
    conn.execute("UPDATE patient_surveys SET waits = false, over_at = now(), over_by = %s WHERE survey_id = %s", (user["sub"], survey_id))
    return {"ok": True}


@app.post("/surveys/{survey_id}/doctors", dependencies=[Depends(auth.require_role(*DESK))])
def survey_to_doctors(survey_id: UUID, body: Read, user=Depends(auth.current_user), conn=conn_for):
    """ "Ask the doctors": the words go to them like a phone call. The row stays until the front desk has dealt with it."""
    s = _waiting(conn, survey_id, body)
    if not s["call_id"] or conn.execute("SELECT 1 FROM call_answers WHERE call_id = %s", (s["call_id"],)).fetchone():      # not twice while they have it; once they have answered, a person may ask again
        conn.execute("UPDATE patient_surveys SET call_id = %s WHERE survey_id = %s", (_to_the_doctors(conn, s, s["words"], [], calls._treated(conn, s["patient_id"]), user), survey_id))
    return {"ok": True}


# ---------- Settings and Reports: administrators

class Switch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool
    reviews: bool


@app.get("/clinic/surveys", dependencies=[Depends(auth.require_role("admin"))])
def switch(conn=conn_for):
    c = _clinic(conn)
    return {"on": c["surveys"], "reviews": c["survey_reviews"], "possible": possible(), "phone": bool((c["phone"] or "").strip()),
            "example": text("survey", c, first="Nora", when=_day(db.today(conn) - dt.timedelta(days=1)), link="(link)")}


@app.put("/clinic/surveys", dependencies=[Depends(auth.require_role("admin"))])
def set_switch(body: Switch, conn=conn_for):
    if body.on and not possible():
        raise HTTPException(409, NOT_HERE)
    if body.on and not switch(conn)["phone"]:
        raise HTTPException(409, reminders.NO_PHONE)
    c = conn.execute("UPDATE clinics SET surveys = %s, survey_reviews = %s WHERE clinic_id = current_clinic() RETURNING clinic_id", (body.on, body.reviews)).fetchone()
    audit.event(conn, "ADMIN", "clinics", c["clinic_id"], {"surveys": body.on, "survey_reviews": body.reviews})
    return switch(conn)


@app.get("/reports/feedback", dependencies=[Depends(auth.require_role("admin"))])
def report(conn=conn_for):
    """What patients answered in the last twelve months: how many were asked, how the answers spread, and the newest in the patients' own words. Counted, never judged."""
    since = "asked_at > now() - interval '1 year'"
    n = conn.execute(f"SELECT count(*) FILTER (WHERE answered_at IS NOT NULL OR NOT EXISTS (SELECT 1 FROM patient_texts t WHERE t.survey_id = s.survey_id AND t.state = 'failed')) AS asked, count(answered_at) AS answered, count(rating) AS rated, round(avg(rating), 1)::float AS average, count(*) FILTER (WHERE waits) AS waits FROM patient_surveys s WHERE {since}").fetchone()
    spread = {r["rating"]: r["n"] for r in conn.execute(f"SELECT rating, count(*) AS n FROM patient_surveys WHERE {since} AND rating IS NOT NULL GROUP BY rating").fetchall()}
    rows = conn.execute(f"{_ROWS} WHERE s.answered_at IS NOT NULL AND s.{since} ORDER BY s.answered_at DESC, s.survey_id LIMIT 100").fetchall()
    rows = [{k: r[k] for k in ("survey_id", "patient_id", "first_name", "last_name", "date_of_service", "rating", "worse", "words", "answered_at")} for r in rows]
    audit.read(conn, "patients", rows, "patient_id")
    return {"on": _clinic(conn)["surveys"], **n, "spread": [{"rating": x, "n": spread.get(x, 0)} for x in range(5, 0, -1)], "rows": audit.read(conn, "patient_surveys", rows, "survey_id")}


# ---------- a signed yes to offers

class Wants(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool


@app.put("/patients/{patient_id}/offers", dependencies=[Depends(auth.require_role(*DESK))])
def offers(patient_id: UUID, body: Wants, user=Depends(auth.current_user), conn=conn_for):
    """The patient has signed on paper that the clinic may text offers to the number that is on the chart now, or takes it back."""
    _patient_exists(conn, patient_id)
    phone = number(conn.execute("SELECT phone FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,)).fetchone()["phone"])
    if body.on and not phone:
        raise HTTPException(409, "no number that can get a text is on file")
    conn.execute("UPDATE offer_consents SET ended_at = now(), ended_by = %s WHERE patient_id = %s AND ended_at IS NULL AND (phone <> %s OR NOT %s)", (user["sub"], patient_id, phone or "", body.on))
    if body.on:
        conn.execute("INSERT INTO offer_consents (patient_id, phone, noted_by) SELECT %s, %s, %s WHERE NOT EXISTS (SELECT 1 FROM offer_consents WHERE patient_id = %s AND ended_at IS NULL)", (patient_id, phone, user["sub"], patient_id))
    return reminders.of_patient(patient_id, conn)


def of_chart(conn, patient_id, phone) -> dict:
    """For the box "Text messages" on the patient's page: whether they signed for offers to this number, and, with the test sender, the link of a question that is still open."""
    o = conn.execute("SELECT noted_at FROM offer_consents WHERE patient_id = %s AND ended_at IS NULL AND phone = %s", (patient_id, phone or "")).fetchone()
    s = conn.execute("SELECT survey_id FROM patient_surveys WHERE patient_id = %s AND phone = %s AND open_until > now() ORDER BY asked_at DESC LIMIT 1", (patient_id, phone or "")).fetchone()
    return {"offers": o and o["noted_at"], "survey": f"{address()}#{key_of(s['survey_id'])}" if s and possible() else None}


# ---------- notices

_GROUP = ("SELECT p.patient_id, p.first_name, p.last_name, p.phone, p.language, p.needs_interpreter, EXISTS (SELECT 1 FROM offer_consents o WHERE o.patient_id = p.patient_id AND o.ended_at IS NULL "
          "AND o.phone = right(regexp_replace(p.phone, '\\D', '', 'g'), 10)) AS signed FROM patients p JOIN LATERAL (SELECT max(e.date_of_service) AS last, bool_or(e.provider_id = %(d)s) AS theirs FROM encounters e "
          f"WHERE e.patient_id = p.patient_id AND e.status IN ('signed', 'billed') AND e.date_of_service > current_date - {SEEN}) v ON v.last IS NOT NULL WHERE p.joined_into IS NULL AND (%(p)s::uuid IS NULL OR p.patient_id = %(p)s) AND CASE %(w)s "
          f"WHEN 'doctor' THEN v.theirs WHEN 'away' THEN v.last < current_date - {AWAY} AND NOT EXISTS (SELECT 1 FROM appointments a WHERE a.patient_id = p.patient_id AND a.status = 'scheduled' AND a.starts_at > now()) "
          "AND NOT EXISTS (SELECT 1 FROM encounters e WHERE e.patient_id = p.patient_id AND e.status IN ('queued', 'in-progress')) ELSE true END ORDER BY p.created_at, p.patient_id")
SHARED = "on the same phone as somebody who gets it"


def _reach(conn, kind, who, provider_id, patient_id=None) -> tuple[dict, Counter]:
    """Who gets it, one patient for each number, and why the others do not."""
    stops, get, no = _stops(conn), {}, Counter()
    for p in conn.execute(_GROUP, {"w": who, "d": provider_id, "p": patient_id}).fetchall():
        phone = number(p["phone"])
        if why := cannot(p, stops.get(phone)) or (None if kind == "news" or p["signed"] else "has not signed for offers by text"):
            no["speaks another language, the texts are in English" if why.startswith("speaks ") else why] += 1
        elif phone in get:
            no[SHARED] += 1
        else:
            get[phone] = p["patient_id"]
    return get, no


def _pass(clinic_id, url, notice_id) -> int:
    """The next of a notice. Each one is looked at once more right before: who wrote STOP a minute ago gets none."""
    with db.scoped(clinic_id, "", url) as conn:
        x = conn.execute("SELECT * FROM notices WHERE notice_id = %s", (notice_id,)).fetchone()
        late = conn.execute("SELECT current_date - %s::timestamptz::date AS days", (x["made_at"],)).fetchone()["days"]
        if late >= (1 if _DAY.search(x["words"]) else GOOD):      # "we are closed today" is not true tomorrow
            conn.execute("UPDATE notices SET state = 'stopped', ended_at = now() WHERE notice_id = %s AND state = 'going'", (notice_id,))
            return 0
        had = conn.execute("SELECT phone, patient_id, state FROM patient_texts WHERE notice_id = %s", (notice_id,)).fetchall()
        phones, people = {t["phone"] for t in had}, {t["patient_id"] for t in had if t["state"] != "failed"}      # a number that was corrected meanwhile: the patient has it
        left = [pid for phone, pid in _reach(conn, x["kind"], x["who"], x["provider_id"])[0].items() if phone not in phones and pid not in people]
        if not left:
            conn.execute("UPDATE notices SET state = 'done', ended_at = now() WHERE notice_id = %s AND state = 'going'", (notice_id,))
    n = 0
    for patient_id in left[:AT_ONCE]:
        try:
            with db.scoped(clinic_id, "", url) as conn:
                t = _write(conn, x, patient_id)
            n += bool(t) and _send(clinic_id, url, t)
        except Exception as exc:
            print("feedback: one notice could not be written:", logsafe.error(exc))
    return n


def _write(conn, x: dict, patient_id) -> dict | None:
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (patient_id,))
    if conn.execute("SELECT state FROM notices WHERE notice_id = %s FOR SHARE", (x["notice_id"],)).fetchone()["state"] != "going":
        return None
    if conn.execute("SELECT 1 FROM patient_texts WHERE notice_id = %s AND patient_id = %s AND state <> 'failed'", (x["notice_id"], patient_id)).fetchone():
        return None
    for phone, pid in _reach(conn, x["kind"], x["who"], x["provider_id"], patient_id)[0].items():
        return conn.execute("INSERT INTO patient_texts (patient_id, way, phone, body, state, sentence, notice_id) VALUES (%s, 'out', %s, %s, 'sending', 'notice', %s) ON CONFLICT DO NOTHING RETURNING text_id, phone, body",
                            (pid, phone, text("notice", _clinic(conn), words=_stop(x["words"])), x["notice_id"])).fetchone()


def _stop(words: str) -> str:
    return words if words[-1] in ".!?" else words + "."


class NoticeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notice_id: UUID
    kind: Literal["news", "offer"]
    who: Literal["seen", "doctor", "away"]
    provider_id: UUID | None = None
    words: required_text(10, 300)
    unpaid: bool                  # "no company pays us for this message"
    planned: int                  # the number that stood on the button
    sure: bool = False            # they have read `look` once more


def _doctor(conn, who, provider_id) -> None:
    if (who == "doctor") != (provider_id is not None) or provider_id and not conn.execute("SELECT 1 FROM users WHERE user_id = %s AND role = 'provider'", (provider_id,)).fetchone():
        raise HTTPException(422, "choose the doctor")


@app.get("/notices", dependencies=[Depends(auth.require_role("admin"))])
def notices(conn=conn_for):
    c = _clinic(conn)
    rows = conn.execute("SELECT n.*, u.full_name AS by, d.full_name AS doctor, (SELECT count(*) FROM patient_texts t WHERE t.notice_id = n.notice_id AND t.state = 'sent') AS sent, (SELECT count(*) FROM patient_texts t WHERE t.notice_id = n.notice_id AND t.state = 'failed') AS failed "
                        "FROM notices n JOIN users u ON u.user_id = n.made_by LEFT JOIN users d ON d.user_id = n.provider_id ORDER BY n.made_at DESC LIMIT 50").fetchall()
    return {"possible": possible(), "phone": bool((c["phone"] or "").strip()), "clinic": {"name": c["name"], "phone": c["phone"]}, "rows": rows,
            "doctors": conn.execute("SELECT user_id, full_name FROM users WHERE role = 'provider' AND disabled_at IS NULL ORDER BY full_name").fetchall()}


@app.get("/notices/reach", dependencies=[Depends(auth.require_role("admin"))])
def notice_reach(kind: Literal["news", "offer"], who: Literal["seen", "doctor", "away"], provider_id: UUID | None = Query(None), conn=conn_for):
    """How many get it, how many do not and why. Numbers only, no names."""
    _doctor(conn, who, provider_id)
    get, no = _reach(conn, kind, who, provider_id)
    return {"get": len(get), "cannot": [{"why": w, "n": n} for w, n in sorted(no.items(), key=lambda x: (-x[1], x[0]))]}


@app.post("/notices", status_code=201, dependencies=[Depends(auth.require_role("admin"))])
def notice_send(body: NoticeIn, user=Depends(auth.current_user), conn=conn_for):
    if not possible():
        raise HTTPException(409, NOT_HERE)
    if not (_clinic(conn)["phone"] or "").strip():
        raise HTTPException(409, reminders.NO_PHONE)
    if not body.unpaid:
        raise HTTPException(409, "If a company pays for a message, each patient has to sign an authorization first. Such a message is not sent from here.")
    _doctor(conn, body.who, body.provider_id)
    conn.execute("SELECT 1 FROM clinics WHERE clinic_id = current_clinic() FOR UPDATE")      # two administrators at once: the second one is told of the first one's notice
    if had := conn.execute("SELECT * FROM notices WHERE notice_id = %s", (body.notice_id,)).fetchone():
        return had
    n = len(_reach(conn, body.kind, body.who, body.provider_id)[0])
    if not n:
        raise HTTPException(409, "Nobody of this group can get it.")
    if n != body.planned:
        raise HTTPException(409, f"By now it would go to {n} patients, not to {body.planned}. Nothing was sent: look again.")
    no_price(body.kind, body.words)
    look = look_again(body.kind, body.words)
    if conn.execute("SELECT 1 FROM patients WHERE length(last_name) > 1 AND strpos(lower(%s), lower(first_name || ' ' || last_name)) > 0 LIMIT 1", (body.words,)).fetchone():
        look.append("It holds the name of a patient.")
    if last := conn.execute("SELECT current_date - made_at::date AS d FROM notices WHERE made_at > now() - interval '7 days' ORDER BY made_at DESC LIMIT 1").fetchone():
        look.append(f"The last notice went out {calls._ago(last['d'])}. Too many, and patients write STOP, which ends their reminders, too.")
    if look and not body.sure:
        raise HTTPException(409, {"message": "Please read it once more. Nothing was sent yet.", "look": look})
    return conn.execute("INSERT INTO notices (notice_id, kind, who, provider_id, words, planned, made_by) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING *",
                        (body.notice_id, body.kind, body.who, body.provider_id, body.words, n, user["sub"])).fetchone()


@app.post("/notices/{notice_id}/stop", dependencies=[Depends(auth.require_role("admin"))])
def notice_stop(notice_id: UUID, user=Depends(auth.current_user), conn=conn_for):
    x = conn.execute("SELECT state FROM notices WHERE notice_id = %s FOR UPDATE", (notice_id,)).fetchone()
    if not x:
        raise HTTPException(404, "notice not found")
    if x["state"] != "going":
        raise HTTPException(409, "this notice is not going out any more")
    conn.execute("UPDATE notices SET state = 'stopped', ended_at = now(), ended_by = %s WHERE notice_id = %s", (user["sub"], notice_id))
    return {"ok": True}


def separated(conn, charts, at) -> list[dict]:
    """Answers that came while two charts were one: the visit and its answer have gone to whose visit it was, but nobody knows who wrote it."""
    return conn.execute("SELECT s.*, e.date_of_service FROM patient_surveys s JOIN encounters e USING (encounter_id, clinic_id) WHERE s.patient_id = ANY(%s) AND s.answered_at > %s ORDER BY s.answered_at", (list(charts), at)).fetchall()
