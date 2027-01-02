"""Papers from outside (migration 081): faxes and scanned sheets. Each one waits for the front desk with what it says about itself, and one press files it.

  POST /machine/fax             a fax that came in (a machine key; A TEST LINE ONLY: a real fax service needs andrew's yes and a contract, so in production this does not exist)
  POST /documents               a sheet the front desk scanned or saved                                         front desk, administrator (as everything below)
  GET  /documents               the papers that wait, with what was read on them and whose they may be
  GET  /documents/aside         what was put aside in the last weeks
  GET  /documents/{id}/pages/N  one page, as a picture
  GET  /documents/{id}/fit      does this paper fit this patient, and which open referral or order may it answer?
  POST /documents/{id}/file     "this is this patient's"
  POST /documents/{id}/aside    "this belongs to nobody here", or take that back

A PAPER ON THE WRONG CHART IS THE FAULT THAT HARMS. So nothing files itself. A patient is filled in beforehand only when every page names one person with one birthday and exactly one chart has both;
else nobody is. Whoever is chosen is compared with the paper once more here, page by page: what does not fit is said, and has to be confirmed as it stands. Nothing is deleted; a paper that is taken
off a chart waits again. What filing does besides (Did below) is the next step that somebody would have to remember: a referral becomes a visit to book, a pharmacy's request a doctor's decision."""
import base64
import datetime as dt
import functools
import hashlib
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import textwrap
import uuid
from typing import Literal
from urllib.parse import unquote
from uuid import UUID

import psycopg
from fastapi import Depends, HTTPException, Path, Query, Request
from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageDraw, ImageFont
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, calls, db, document_reading as reading, imaging, join_charts, logsafe, machine_pictures, outside_records, patients, record_reading, storage
from .main import _patient_exists, _task, app as router, conn_for
from .textcheck import required_text

DESK = ("frontdesk", "admin")
ASIDE_DAYS = 30
SECONDS = 150            # to draw and read one paper
SHOWN = 200
PROGRAM, RECORD = (pathlib.Path(__file__).with_name(x) for x in ("pdf_pages.py", "record_reading.py"))


# ---------- a paper comes in ----------

def pages_of(data: bytes) -> list[dict]:
    """[{"png", "text"}], made by a program of its own (pdf_pages.py)."""
    return _by(PROGRAM, data)[0]


def _by(program: pathlib.Path, data: bytes, *more: str) -> tuple[list[dict], dict | None]:
    """(pages, what was read out of a record). Files come from outside, so a program of its own opens them."""
    try:
        done = subprocess.run([sys.executable, "-I", str(program), *more], input=data, capture_output=True, timeout=SECONDS, env={"PATH": os.environ.get("PATH", "")})
        out = json.loads(done.stdout) if done.returncode == 0 else {"refused": "this file cannot be read"}
    except (subprocess.TimeoutExpired, json.JSONDecodeError, UnicodeDecodeError):
        out = {"refused": "this file cannot be read"}
    if "refused" in out:
        raise HTTPException(422, f"Not taken: {out['refused']}.")
    return [{"png": base64.b64decode(p["png"]), "text": p["text"]} for p in out["pages"]], out.get("record")


def _store():
    try:
        return storage.backend()
    except storage.StorageError as exc:
        raise HTTPException(503, f"image storage unavailable: {exc}") from None


def _put(store, clinic, pages: list[tuple[bytes, str]]) -> list[dict]:
    """The pages as they stand in a row, each with its picture in the store."""
    out = []
    try:
        for png, text in pages:
            out.append({"id": str(uuid.uuid4()), "sha256": hashlib.sha256(png).hexdigest(), "size": len(png), "text": text})
            store.put(storage.key_for(clinic, out[-1]["id"], "original"), png, "image/png")
    except storage.StorageError as exc:
        _forget(store, clinic, out)
        raise HTTPException(503, f"image storage unavailable, so nothing was taken: {exc}") from None
    return out


def _forget(store, clinic, pages: list[dict]) -> None:
    for p in pages:
        try:
            store.delete(storage.key_for(clinic, p["id"], "original"))
        except storage.StorageError as exc:      # a picture that no row names: nobody can open it
            logsafe.error(exc)


KNOWN = "SELECT document_id, status FROM incoming_documents WHERE sha256 = %s ORDER BY status = 'waiting' DESC, part_of IS NULL DESC, received_at DESC, document_id FOR UPDATE"


def _again(conn, rows) -> dict:
    """The same file once more: the paper, and what became of its pages one by one (`part_of` rows carry its checksum). What was put aside is wanted after all; "filed" only when every page of it is on a chart."""
    if back := [d for d in rows if d["status"] == "aside"]:
        conn.execute("UPDATE incoming_documents SET status = 'waiting', reason = NULL, decided_by = NULL, decided_at = NULL, received_at = clock_timestamp() WHERE document_id = ANY(%s)", ([d["document_id"] for d in back],))
        return {"status": "waiting", "document_id": back[0]["document_id"]}
    return {"status": "already", "was": rows[0]["status"], "document_id": rows[0]["document_id"]}


def _unopened(why: str, sender: str | None) -> bytes:
    """The one page of a fax that could not be taken, so that somebody hears of it: the line has delivered it, and the sender believes that it arrived."""
    img = Image.new("L", (850, 1100), 255)
    ImageDraw.Draw(img).multiline_text((60, 120), "\n".join(textwrap.wrap(f"A fax from {sender or 'an unknown number'} could not be opened: {why}.", 52) + ["", "Please ask them to send it again."]), fill=40, font=ImageFont.load_default(26), spacing=12)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def _take(user: dict, data: bytes, way: str, sender: str | None, refused: str | None = None) -> dict:
    """refused: why this fax was not even received whole."""
    sha = hashlib.sha256(data).hexdigest()
    with imaging._db("paper"), db.scoped(user["clinic"], user["sub"]) as conn:
        if rows := conn.execute(KNOWN, (sha,)).fetchall():
            return _again(conn, rows)
        today = db.today(conn)
    store, note, record = _store(), None, None
    try:
        if refused:
            raise HTTPException(422, refused)
        found, record = _by(RECORD, data, str(today)) if way == "scan" and record_reading.form(data) else _by(PROGRAM, data)      # the record of another practice's computer comes in by hand only, never over the fax line
        read = [(p["png"], p["text"]) for p in found]
    except HTTPException as exc:
        if way != "fax":      # the person who scanned it is told
            raise
        why = str(exc.detail).removeprefix("Not taken: ").rstrip(".")
        note, read = f"A fax from {sender or 'an unknown number'} could not be opened: {why}. Ask them to send it again.", [(_unopened(why, sender), "")]
    pages = _put(store, user["clinic"], read)
    try:
        with imaging._db("paper"), db.scoped(user["clinic"], user["sub"]) as conn:
            return {"status": "waiting", **conn.execute("INSERT INTO incoming_documents (way, sender, sha256, pages, note, record) VALUES (%s, %s, %s, %s, %s, %s) RETURNING document_id", (way, sender, sha, Jsonb(pages), note, record and Jsonb(record))).fetchone()}
    except psycopg.errors.UniqueViolation:      # the same file at the same moment
        _forget(store, user["clinic"], pages)
        return {"status": "already", "was": "waiting"}
    except Exception:
        _forget(store, user["clinic"], pages)
        raise


@router.post("/machine/fax", status_code=201)
async def incoming_fax(request: Request):
    """One fax as a PDF, from the made-up fax line. 2xx only when it is stored: the line may then forget it."""
    m = await run_in_threadpool(machine_pictures._machine, request, "fax_key")
    sender = re.sub(r"[^\w .,()/+&'-]", "", unquote(request.headers.get("x-fax-from") or "")).strip()[:80] or None
    try:
        data, refused = await imaging._body(request), None
    except HTTPException as exc:      # too large: no checksum of it, so each one is a row of its own
        data, refused = uuid.uuid4().bytes, str(exc.detail)
    return await run_in_threadpool(_take, m, data, "fax", sender, refused)


@router.post("/documents", status_code=201)
async def scanned(request: Request, user=Depends(auth.require_role(*DESK))):
    return await run_in_threadpool(_take, user, await imaging._body(request), "scan", None)


# ---------- whose is it? ----------

@functools.lru_cache(maxsize=600)
def _read(texts: tuple[str, ...], today: dt.date) -> dict:      # the list is asked for every few seconds, and the words of a page never change
    return reading.read(list(texts), today)


def _reading(d: dict, today: dt.date) -> dict:
    r = _read(tuple(p["text"] for p in d["pages"]), today)
    return _of_record(d["record"], r["pages"]) if d.get("record") else r


def _of_record(rec: dict, pages: list[dict]) -> dict:
    """The same answers for a record: whose it is stands in a place of its own there, so it is taken from there, as if it were one page. What its words say about other people still counts: a second name or birthday
    behind a label that means the patient, a Mr. or Ms. of another name."""
    w = rec["who"]
    name, dob = (w["first_name"], w["last_name"]), dt.date.fromisoformat(w["dob"]) if w["dob"] else None
    odd = [x.rstrip(".") for x in rec["odd"]] + [f"It also names the patient {a} {b}" for a, b in dict.fromkeys(n for p in pages for n in p["sure"] if not reading.same(name, n))] + [f"It also gives the birthday {x:%m/%d/%Y}" for x in sorted({x for p in pages for x in p["dobs"]} - {dob})]
    return {"kind": "outside", "pages": [{"names": [name], "sure": [name], "dobs": [dob] if dob else [], "dates": [], "odd": odd, "sex": [w["sex"]] if w["sex"] in ("M", "F") else [], "top": [],
                                            "spoken_of": list(dict.fromkeys(s for p in pages for s in p["spoken_of"])), "readable": True}],
            "readable": [True] * len(pages), "urgent": False, "words": [], "doctor": None, "reason": None, "drug": None, "from": rec["from"], "phone": w["phone"], "sex": w["sex"] if w["sex"] in ("M", "F") else None, "member": None, "insurance": None}


def _as_read(d: dict, which: list[int]) -> list[int]:
    """A record is one thing: it goes onto a chart whole, and is compared as one page."""
    if not d.get("record"):
        return which
    if len(which) != len(d["pages"]):
        raise HTTPException(422, "a record is filed as a whole")
    return [0]


def _said(d: dict, x: str) -> str:
    return re.sub(r"^Page 1 ", "The record ", re.sub(r"^Page 1: ", "", x)) if d.get("record") else x

FORMER = "SELECT patient_id, first_name, last_name, dob FROM former_identities WHERE patient_id = ANY(%s)"


def _charts(conn, who: dict) -> tuple[dict | None, list[dict]]:
    """(the one chart that has this name and birthday, every chart that may be meant). Certain = the same names letter for letter, the same day, and no second chart of that day with nearly these names (twins, a typing
    mistake); what a chart said before a correction counts like what it says now, in both directions."""
    rows = patients.near(conn, {**who, "phone": None}) if who["dob"] else []
    if not rows:
        return None, []
    ids = [r["patient_id"] for r in rows]
    full = {r["patient_id"]: r for r in conn.execute("SELECT patient_id, first_name, last_name, dob, sex, phone FROM patients WHERE patient_id = ANY(%s)", (ids,)).fetchall()}
    known = [r for r in [*full.values(), *({**full[c["patient_id"]], **c} for c in conn.execute(FORMER, (ids,)).fetchall() if c["patient_id"] in full)] if r["dob"] == who["dob"]]
    exact = {r["patient_id"] for r in known if patients.same_names(r, {**who, "sex": None, "phone": None})}
    close = {r["patient_id"] for r in known if min(patients._names(r, who))}
    one = full[exact.pop()] if len(exact) == 1 and len(close) == 1 else None
    return one, [{**full[i], "why": w} for i, w in {r["patient_id"]: r["why"] for r in reversed(rows)}.items() if i in full][::-1][:5]


def _whose(conn, d: dict, r: dict) -> dict:
    """What the list says about one paper: the patient when it is certain, else the charts it may mean and why nobody is chosen. leave = pages that seem to be somebody else's."""
    pages, leave = r["pages"], []
    first = next((i for i, p in enumerate(pages) if p["names"]), None)
    if first is not None and len(pages[first]["names"]) == 1:
        n, other = pages[first]["names"][0], False
        for i, p in enumerate(pages):
            if p["names"]:
                other = not any(reading.same(n, x) for x in p["names"])
            if other or i < first and d.get("part_of"):      # also the pages without a name behind it; and at the head of what is left of a paper, the last pages of the one before
                leave.append(i)
    mine = [i for i in range(len(pages)) if i not in leave]
    who, doubts = reading.people(pages, mine)
    one, near = _charts(conn, who) if who else (None, [])
    against = _against(conn, d, r, one, mine) if one else doubts      # pages that name nobody are no reason to leave the patient open: they are asked about before filing
    certain = one if one and not against and reading.sure(pages, mine) else None
    why = None if certain else " ".join(against[:4]) if against else "No patient's name could be read on it." if not who else "It gives no birthday." if not who["dob"] else \
        "Nothing says that this is the patient's name." if one else "More than one chart may be meant." if len(near) > 1 else "The chart is not exactly the same." if near else None
    return {"who": who and {k: who[k] for k in ("first_name", "last_name", "dob")}, "patient": certain, "near": near, "why": why and (" ".join(_said(d, x) for x in against[:4]) if against else why), "leave": [] if d.get("record") else leave}


def _against(conn, d: dict, r: dict, p: dict, which: list[int]) -> list[str]:
    """Everything on these pages that speaks against this patient, in words for the person who files them."""
    pages, out = r["pages"], []
    known = [p, *({**p, **c} for c in conn.execute(FORMER, ([p["patient_id"]],)).fetchall())]
    for i in which:
        q = pages[i]
        for a, b in q["names"]:
            if not any(patients.same_names(k, {"first_name": a, "last_name": b, "dob": k["dob"], "sex": None, "phone": None}) for k in known):
                out.append(f"Page {i + 1} names {a} {b}.")
        out += [f"Page {i + 1} gives the birthday {x:%m/%d/%Y}." for x in q["dobs"] if x not in {k["dob"] for k in known}]
    out += [x for x in reading.people(pages, which)[1] if not x.startswith("It names more than one patient") and not x.startswith("It holds more than one birthday")]      # said above, one by one
    if p["sex"] in ("M", "F") and ({"M": "F", "F": "M"}[p["sex"]] in reading.sexes(pages, which, p["last_name"])):
        out.append("The paper speaks of a " + ("woman, and this chart is a man's." if p["sex"] == "M" else "man, and this chart is a woman's."))
    if d.get("note") and d.get("part_of") and conn.execute("SELECT 1 FROM incoming_documents o JOIN imaging_studies s USING (study_id) WHERE o.document_id = %s AND s.patient_id = %s", (d["part_of"], p["patient_id"])).fetchone():
        out.append("It was taken off this very chart.")
    if join_charts.mixed_up(conn, p["patient_id"], "frontdesk"):
        out.append("This chart was shared by two people and has not been checked since.")
    return out


def _differs(conn, d: dict, r: dict, p: dict, which: list[int]) -> list[str]:
    """What a person has to tick before these pages go on this chart: what speaks against it, and what the paper leaves open. [] = every page names this patient, with the birthday."""
    pages, out = r["pages"], _against(conn, d, r, p, which)
    listed = lambda x: f"Page {x[0]}" if len(x) == 1 else "Pages " + ", ".join(map(str, x[:-1])) + f" and {x[-1]}"      # noqa: E731
    if not any(pages[i]["names"] for i in which):
        out.append("No patient's name could be read on " + ("this paper." if len(which) == len(pages) else "these pages." if len(which) > 1 else "this page."))
    elif silent := [i + 1 for i in reading.bare(pages, which)]:
        out.append(f"{listed(silent)}: no patient's name could be read there. Is it about the same patient?")
    if not any(pages[i]["dobs"] for i in which) and any(pages[i]["names"] for i in which):
        n = conn.execute("SELECT count(*) AS n FROM patients WHERE plain_name(first_name) = plain_name(%s) AND plain_name(last_name) = plain_name(%s)", (p["first_name"], p["last_name"])).fetchone()["n"]
        out.append("It gives no birthday" + (f", and {n} charts here have this name." if n > 1 else "."))
    return [_said(d, x) for x in out]


def _shown(conn, d: dict, today: dt.date, earlier: dict) -> dict:
    r = _reading(d, today)
    w = _whose(conn, d, r)
    audit.read(conn, "patients", w["near"], "patient_id")
    words = list(dict.fromkeys([*(calls.worrying(r["reason"]) if r["kind"] in ("referral", None) else []), *r["words"]]))
    return {"document_id": d["document_id"], "received_at": d["received_at"], "way": d["way"], "sender": d["sender"], "pages": len(d["pages"]), "unread_pages": [i for i, ok in enumerate(r["readable"]) if not ok], "note": d["note"],
            "rest": d["part_of"] is not None, "again": earlier.get(d["document_id"]), **w,
            **{k: r[k] for k in ("kind", "urgent", "doctor", "reason", "drug", "from", "phone", "sex", "member", "insurance")}, "words": words}


# a page whose very words were filed lately, whatever file or paper it came in; what was taken off a chart is not compared with itself
AGAIN = ("WITH w AS (SELECT d.document_id, d.part_of, md5(p ->> 'text') AS words FROM incoming_documents d, jsonb_array_elements(d.pages) p WHERE d.status = 'waiting' AND length(p ->> 'text') > 40), "
         "f AS (SELECT d.document_id, d.decided_at::date AS on, md5(p ->> 'text') AS words FROM incoming_documents d, jsonb_array_elements(d.pages) p WHERE d.status = 'filed' AND d.decided_at > now() - interval '30 days') "
         "SELECT w.document_id, max(f.on) AS on FROM w JOIN f USING (words) WHERE f.document_id IS DISTINCT FROM w.part_of GROUP BY 1")


@router.get("/documents")
def waiting(user=Depends(auth.require_role(*DESK)), conn=conn_for):
    """The papers nobody has dealt with, oldest first."""
    rows = conn.execute("SELECT * FROM incoming_documents WHERE status = 'waiting' ORDER BY received_at, document_id LIMIT %s", (SHOWN + 1,)).fetchall()
    audit.read(conn, "incoming_documents", [{"document_id": d["document_id"]} for d in rows[:SHOWN]], "document_id")
    texts = {o["document_id"]: o["on"] for o in conn.execute(AGAIN).fetchall()} if rows else {}
    return {"papers": [_shown(conn, d, db.today(conn), texts) for d in rows[:SHOWN]], "more": len(rows) > SHOWN, "aside": conn.execute(f"SELECT count(*) AS n {_ASIDE}", (ASIDE_DAYS,)).fetchone()["n"]}


_ASIDE = "FROM incoming_documents WHERE status = 'aside' AND decided_at > now() - make_interval(days => %s)"


@router.get("/documents/aside")
def put_away(user=Depends(auth.require_role(*DESK)), conn=conn_for):
    rows = conn.execute("SELECT d.document_id, d.received_at, d.way, d.sender, d.reason, d.decided_at, jsonb_array_length(d.pages) AS pages, u.full_name AS by FROM incoming_documents d LEFT JOIN users u ON u.user_id = d.decided_by "
                        "WHERE d.status = 'aside' AND d.decided_at > now() - make_interval(days => %s) ORDER BY d.decided_at DESC LIMIT 200", (ASIDE_DAYS,)).fetchall()
    return rows


def _row(conn, document_id: UUID, status="waiting", lock="") -> dict:
    d = conn.execute("SELECT * FROM incoming_documents WHERE document_id = %s" + lock, (document_id,)).fetchone()
    if not d:
        raise HTTPException(404, "paper not found")
    if d["status"] != status:
        raise HTTPException(409, "Somebody has dealt with this paper meanwhile. Look at the list again." if status == "waiting" else "This paper is not put aside any more.")
    return d


@router.get("/documents/{document_id}/pages/{n}")
def page(document_id: UUID, n: int = Path(ge=1, le=60), user=Depends(auth.require_role(*DESK)), conn=conn_for):
    """Only until it is filed: from then on it is an image of the chart, for those who may open those."""
    d = conn.execute("SELECT * FROM incoming_documents WHERE document_id = %s AND status <> 'filed'", (document_id,)).fetchone()
    if not d or n > len(d["pages"]):
        raise HTTPException(404, "page not found")
    audit.read(conn, "incoming_documents", [d], "document_id")
    try:
        png = _store().get(storage.key_for(user["clinic"], d["pages"][n - 1]["id"], "original"))
    except storage.StorageError as exc:
        raise HTTPException(503, f"image storage unavailable: {exc}") from None
    return {"src": "data:image/png;base64," + base64.b64encode(png).decode()}


_OPEN = ("SELECT t.task_id, t.kind, t.title, t.eye, t.created_at::date AS on FROM tasks t WHERE t.patient_id = %s AND t.kind IN ('referral', 'order') AND t.status = 'open' AND t.report_study_id IS NULL AND t.role <> 'provider' "
         "ORDER BY t.kind = 'referral' DESC, t.created_at")


def _which(pages: str, d: dict) -> list[int]:
    which = sorted({int(x) for x in re.findall(r"\d{1,3}", pages)})
    if not which or which[-1] >= len(d["pages"]):
        raise HTTPException(422, "choose at least one page of this paper")
    return which


@router.get("/documents/{document_id}/fit")
def fit(document_id: UUID, patient_id: UUID, pages: str = Query(max_length=300), user=Depends(auth.require_role(*DESK)), conn=conn_for):
    d = _row(conn, document_id)
    p = _chart(conn, patient_id)
    return {"differs": _differs(conn, d, _reading(d, db.today(conn)), p, _as_read(d, _which(pages, d))), "open": conn.execute(_OPEN, (patient_id,)).fetchall()}


def _chart(conn, pid: UUID, lock="") -> dict:
    p = conn.execute("SELECT patient_id, first_name, last_name, dob, sex, phone, referring_name FROM patients WHERE patient_id = %s" + lock, (pid,)).fetchone()
    if not p:
        raise HTTPException(404, "patient not found")
    audit.read(conn, "patients", [p], "patient_id")
    return p


# ---------- filing ----------

class FileIt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_id: UUID
    kind: Literal["referral", "report", "refill", "insurer", "records", "other", "outside"]      # outside: a record from another practice's computer, and nothing else is that
    pages: list[int] = Field(min_length=1, max_length=60)             # counted from 0; the others wait on as a paper of their own
    looked: list[str] = Field([], max_length=100)                     # the sentences of `fit` that stood on the screen when the person pressed "It is this patient's all the same"
    about: str = Field("", max_length=300)                            # a referral's reason, a pharmacy's drug, what an insurer writes about: in the words of the card
    doctor: str | None = Field(None, max_length=100)                  # who sent the referral
    answers: UUID | None = None                                       # the open referral or order whose report this is


TITLES = {"referral": "Referral", "report": "Report", "refill": "Refill request", "insurer": "Insurer's letter", "records": "Request for records", "other": "Paper", "outside": "Record"}


def _files(conn, user, d: dict, pid: UUID, kind: str, title: str, which: list[int], eye="NA") -> UUID:
    """The pages become images of a study of this chart, with the files they already have."""
    sid = conn.execute("INSERT INTO imaging_studies (clinic_id, patient_id, kind, eye, description, provenance, created_by, paper) VALUES (current_clinic(), %s, 'outside_report', %s, %s, %s, %s, %s) RETURNING study_id",
                       (pid, eye, title[:200], Jsonb({"created_via": d["way"], "document_id": str(d["document_id"]), "sender": d["sender"], "entered_by_role": user["role"]}), user["sub"], kind)).fetchone()["study_id"]
    for i in which:
        q = d["pages"][i]
        imaging._record(conn, user, sid, {"format": "png", "content_type": "image/png", "laterality": None, "metadata": {}, "size": q["size"], "sha256": q["sha256"], "preview": None, "preview_note": None}, None, UUID(q["id"]))
        conn.execute("UPDATE imaging_instances SET status = 'stored', updated_at = now() WHERE instance_id = %s", (q["id"],))
    return sid


@router.post("/documents/{document_id}/file")
def file_it(document_id: UUID, body: FileIt, user=Depends(auth.require_role(*DESK)), conn=conn_for):
    """One person's press: these pages are this patient's. Everything or nothing, and the answer says what was done besides."""
    d = _row(conn, document_id, lock=" FOR UPDATE")
    which = _which(" ".join(map(str, body.pages)), d)
    if (body.kind == "outside") != bool(d["record"]):
        raise HTTPException(422, "only a record from another practice's computer is filed as one, and always as one")
    whole = _as_read(d, which)
    p = _chart(conn, body.patient_id, " FOR NO KEY UPDATE")
    r = _reading(d, db.today(conn))
    if missing := [x for x in _differs(conn, d, r, p, whole) if x not in body.looked]:
        raise HTTPException(409, {"code": "differs", "differs": missing, "message": "This paper does not surely belong to this chart. Nothing was filed. " + " ".join(missing)})
    about, who = " ".join(body.about.split()), " ".join((body.doctor or "").split()) or None
    if d["record"]:
        about, who = "", d["record"]["from"] or "another practice"
    title = TITLES[body.kind] + (f" from {who}" if who and body.kind in ("referral", "report", "outside") else "") + (f": {about}" if about else "")
    task = None
    if body.answers:
        if body.kind != "report":
            raise HTTPException(422, "only a report answers a referral or an order")
        task = conn.execute("SELECT * FROM tasks WHERE task_id = %s AND patient_id = %s AND kind IN ('referral', 'order') AND status = 'open' AND report_study_id IS NULL AND role <> 'provider' FOR UPDATE", (body.answers, body.patient_id)).fetchone()
        if not task:
            raise HTTPException(409, "That referral or order was closed meanwhile. Nothing was filed: look at the patient again.")
        title = task["title"]
    sid = _files(conn, user, d, body.patient_id, body.kind, title, which, (task and task["eye"]) or "NA")
    rest = [q for i, q in enumerate(d["pages"]) if i not in which]
    if rest:      # before this one loses them
        conn.execute("INSERT INTO incoming_documents (way, sender, sha256, pages, part_of, received_at) VALUES (%s, %s, %s, %s, %s, %s)", (d["way"], d["sender"], d["sha256"], Jsonb(rest), d["document_id"], d["received_at"]))
    conn.execute("UPDATE incoming_documents SET status = 'filed', study_id = %s, pages = %s, decided_by = %s, decided_at = now(), note = NULL WHERE document_id = %s", (sid, Jsonb([d["pages"][i] for i in which]), user["sub"], document_id))
    did = Did(conn, user, d, p, about, who, r)
    if task:
        conn.execute("UPDATE tasks SET report_study_id = %s, status = 'done', done_at = now(), done_by = %s, resolution = %s WHERE task_id = %s", (sid, user["sub"], "Its report came " + ("by fax." if d["way"] == "fax" else "on paper."), task["task_id"]))
        did._alarm("The answer to “" + task["title"] + "” came")
        did.said.append("It answers “" + task["title"] + "”, which is closed now. The doctors have it to read.")
    else:
        getattr(did, body.kind)()
    if rest:
        did.said.append(f"The other {'page waits' if len(rest) == 1 else f'{len(rest)} pages wait'} on the list.")
    return {"study_id": sid, "recall_id": did.recall, "rest": len(rest), "said": " ".join(did.said)}


class Did:
    """What a filed paper sets going, by its kind."""

    def __init__(self, conn, user, d, p, about, who, r):
        self.conn, self.user, self.d, self.p, self.about, self.who, self.r = conn, user, d, p, about, who, r
        self.pid, self.said, self.recall = p["patient_id"], [], None

    def _call(self, said: str, can_wait: bool) -> dict:
        return calls.take_call(self.pid, calls.CallIn(call_id=self.d["document_id"], said=said[:500], can_wait=can_wait), self.user, self.conn)

    def referral(self):
        """A visit to book: it stands on the front desk's list until it is, so a referral cannot be forgotten. Worrying words go to the doctors now."""
        words = f"Referred by {self.who}" if self.who else "Referral"
        self.recall = self.conn.execute("INSERT INTO recalls (clinic_id, patient_id, due_on, reason) VALUES (current_clinic(), %s, current_date, %s) RETURNING recall_id", (self.pid, (words + (f": {self.about}" if self.about else ""))[:300])).fetchone()["recall_id"]
        self.said.append("The visit is on your list to book.")
        if self.who and not (self.p["referring_name"] or "").strip():
            self.conn.execute("UPDATE patients SET referring_name = %s WHERE patient_id = %s", (self.who, self.pid))
            self.said.append(f"{self.who} is on file as the referring doctor.")
        elif self.who and patients.plain(self.who) != patients.plain(self.p["referring_name"]):
            self.said.append(f"On file is another referring doctor, {self.p['referring_name']}: nothing was changed there.")
        self._alarm(words, calls.worrying(self.about))

    def _alarm(self, words: str, also=()):
        if also or self.r["urgent"] or self.r["words"]:
            held = ", ".join(x for x in self.r["words"] if x not in also)
            self._call(f"{words}{', marked urgent' if self.r['urgent'] else ''}: {self.about or 'read it under Images'}{f' (on the paper: {held})' if held else ''}", False)
            self.said.append("The doctors see it now, because it sounds urgent.")

    def report(self):
        self.said.append("The doctors have it to read.")
        self._alarm("A report came" + (f" from {self.who}" if self.who else ""))

    other = report

    def outside(self):
        """Nothing of it stands on the chart's lists yet: a technician or a doctor compares it first (outside_records.py), and until then the drug checks count it."""
        self.said.append("What is new in its lists stands beside the patient's own for the technician and the doctor, who decide what goes on the chart. The drug checks count it from now on.")

    def refill(self):
        """The doctors answer it like a phone refill: with one press, and with the drug check behind it."""
        self._call("The pharmacy asks by fax for a refill: " + (self.about or "see the paper under Images"), True)
        self.said.append("The doctors have the request on their list.")

    def _desk(self, title: str, detail: str, kind="clinical"):
        _task(self.conn, self.pid, None, kind, title, None, "frontdesk", detail=detail)

    def records(self):
        self._desk("Records asked for" + (f" by {self.who or self.r['from']}" if self.who or self.r["from"] else ""), "A request for this patient's records came in. Check that the patient has agreed in writing, then make the copy on the patient's page under Record.")
        self.said.append("Sending the records is a task on your list.")

    def insurer(self):
        self._desk("Insurer's letter" + (f": {self.about}" if self.about else ""), "Type an approval into the patient's page (Insurer approvals), or tell the doctors about a denial.", "insurance")
        self.said.append("Entering it is a task on your list.")


class PutAside(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: required_text(3, 300) | None = None       # None: take it back


@router.post("/documents/{document_id}/aside")
def put_aside(document_id: UUID, body: PutAside, user=Depends(auth.require_role(*DESK)), conn=conn_for):
    _row(conn, document_id, "waiting" if body.reason else "aside", " FOR UPDATE")
    if body.reason:
        conn.execute("UPDATE incoming_documents SET status = 'aside', reason = %s, decided_by = %s, decided_at = now() WHERE document_id = %s", (body.reason, user["sub"], document_id))
    else:
        conn.execute("UPDATE incoming_documents SET status = 'waiting', reason = NULL, decided_by = NULL, decided_at = NULL WHERE document_id = %s", (document_id,))
    return {"status": "aside" if body.reason else "waiting"}


def back_to_waiting(conn, user: dict, i: dict, reason: str) -> str:
    """A page is taken off a chart (imaging.remove): the sender has long forgotten it, so it waits again, as a copy of its own. In the caller's transaction; if it cannot be copied, nothing is removed."""
    d = conn.execute("SELECT * FROM incoming_documents WHERE study_id = %s FOR UPDATE", (i["study_id"],)).fetchone()
    if not d:
        return ""
    if d["record"]:
        return _record_back(conn, user, d, i, reason)
    # the page itself, or a better picture of it that took its place
    first = conn.execute("WITH RECURSIVE c AS (SELECT instance_id, replaces_instance_id FROM imaging_instances WHERE instance_id = %s UNION SELECT x.instance_id, x.replaces_instance_id FROM imaging_instances x JOIN c ON x.instance_id = c.replaces_instance_id) "
                         "SELECT instance_id FROM c WHERE replaces_instance_id IS NULL", (i["instance_id"],)).fetchone()["instance_id"]
    q = next((q for q in d["pages"] if q["id"] == str(i["instance_id"])), None)
    if not q and not any(x["id"] == str(first) for x in d["pages"]):
        return ""      # an image that somebody added to this study by hand
    store = _store()
    try:
        data = store.get(i["object_key"])
        new = _put(store, user["clinic"], [(data, q["text"])] if q else [(x["png"], x["text"]) for x in pages_of(data)])
    except storage.StorageError as exc:
        raise HTTPException(503, f"image storage unavailable, so nothing was removed: {exc}") from None
    except HTTPException as exc:
        if exc.status_code != 422:
            raise
        return " No copy of it could be put back on the front desk's list: ask the sender for it again."
    p = conn.execute("SELECT p.first_name, p.last_name FROM patients p JOIN imaging_studies s USING (patient_id) WHERE s.study_id = %s", (i["study_id"],)).fetchone()
    note = f"Taken off {p['first_name']} {p['last_name']}'s chart: {reason} If something was made from it there (a visit to book, a call, a task, the referring doctor), take that back too."
    conn.execute("INSERT INTO incoming_documents (way, sender, sha256, pages, part_of, received_at, note) VALUES (%s, %s, %s, %s, %s, %s, %s)", (d["way"], d["sender"], d["sha256"], Jsonb(new), d["document_id"], d["received_at"], note[:1000]))
    return " A copy waits on the front desk's list until somebody says whose paper it is."


def _record_back(conn, user: dict, d: dict, i: dict, reason: str) -> str:
    """One page of a record is taken off a chart: a record is one person's, so all of it goes, waits again as a whole, and its words count in no drug check any more. What somebody had put on the lists from it is named to the
    technician, because only a person can say whether it is this patient's all the same."""
    store = _store()
    conn.execute("SELECT 1 FROM imaging_instances WHERE study_id = %s FOR NO KEY UPDATE", (d["study_id"],))
    rows = conn.execute("WITH RECURSIVE c AS (SELECT instance_id, object_key, status FROM imaging_instances WHERE study_id = %s AND instance_id = ANY(%s::uuid[]) "
                        "UNION SELECT x.instance_id, x.object_key, x.status FROM imaging_instances x JOIN c ON x.replaces_instance_id = c.instance_id) SELECT * FROM c", (d["study_id"], [q["id"] for q in d["pages"]])).fetchall()
    page = {str(r["instance_id"]): r for r in rows}
    here = [str(r["instance_id"]) for r in rows if r["status"] == "stored"]      # its pages, and better pictures that took the place of some
    if str(i["instance_id"]) not in here:
        return ""      # an image that somebody added to this study by hand
    try:
        new = _put(store, user["clinic"], [(store.get(page[q["id"]]["object_key"]), q["text"]) for q in d["pages"]])      # as they came; a replaced page keeps its file
    except storage.StorageError as exc:
        raise HTTPException(503, f"image storage unavailable, so nothing was removed: {exc}") from None
    p = conn.execute("SELECT p.patient_id, p.first_name, p.last_name FROM patients p JOIN imaging_studies s USING (patient_id) WHERE s.study_id = %s", (d["study_id"],)).fetchone()
    for other in here:
        if other != str(i["instance_id"]):      # this one is marked by the caller
            conn.execute("UPDATE imaging_instances SET status = 'deleted', removed_reason = %s, removed_by = %s, removed_at = now(), updated_at = now() WHERE instance_id = %s", (reason, user["sub"], other))
            audit.event(conn, "DELETE", "imaging_instances", other, {"removed_from_record": True, "file_deletion": "queued", "with": str(i["instance_id"])})
    left = outside_records.still_there(conn, d)
    if left:
        _task(conn, p["patient_id"], None, "clinical", "Check the lists: a record from another practice was taken off this chart", None, "technician",
              detail=f"Reason: {reason} These lines came from it and are still on the lists. Take off what is not this patient's: " + "; ".join(left), urgent=True)
    note = f"Taken off {p['first_name']} {p['last_name']}'s chart: {reason}" + (" What was put on the lists from it is a task for the technician." if left else "")
    conn.execute("INSERT INTO incoming_documents (way, sender, sha256, pages, part_of, received_at, note, record) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)", (d["way"], d["sender"], d["sha256"], Jsonb(new), d["document_id"], d["received_at"], note[:1000], Jsonb(d["record"])))
    return " The whole record was taken off this chart and waits on the front desk's list until somebody says whose it is." + (f" {len(left)} line{' it had put' if len(left) == 1 else 's it had put'} on the lists {'is' if len(left) == 1 else 'are'} still there: the technician has a task to check {'it' if len(left) == 1 else 'them'}." if left else "")
