"""Pictures that an eye machine sends by itself (migration 070). The machine talks DICOM to a small program in the clinic (ehr/bridge), and that program talks to these routes:

  POST /machine/pictures      one DICOM file                                                    (a machine key)
  GET  /machine/worklist      who is here today, so that nobody types a name at the machine     (a machine key)
  GET  /arrivals              pictures nobody can place for certain, and whose they may be       technician, provider
  POST /arrivals/file         "these are this patient's"                                         technician, provider
  POST /arrivals/put-aside    "these belong to nobody here" (a test picture), or take that back  technician, provider
  GET  /arrivals/news         has anything new come for this patient? (numbers only)             view roles

A PICTURE ON THE WRONG PATIENT OR THE WRONG EYE IS THE FAULT THAT HARMS. So a picture is filed without a person only when everything in decide() is certain, and everything else is held, with the
reasons in plain words. Held costs a technician one press; to let more pass, add a case that is CERTAIN, never loosen one. What no rule can see: the machine is still set to a patient whose visit is open,
and the next one sits down. Only the signs of it are caught (the same set begins again, a long pause).

No patient is ever made here, no eye is ever guessed, and nothing is ever deleted: a picture put aside keeps its file. In production these routes do not exist until andrew says yes to a real machine."""
import base64
import datetime as dt
import hashlib
import io
import re
import uuid
from typing import Literal
from urllib.parse import unquote
from uuid import UUID

import jwt
import psycopg
from fastapi import Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, config, db, dicom, imaging, join_charts, logsafe, patients, scan_orders, storage
from .main import LEFT_UNSEEN, app as router, conn_for
from .textcheck import required_text

BEFORE = dt.timedelta(minutes=15)      # a picture may be this much older than the visit: photographed while the front desk was still typing
AFTER = dt.timedelta(minutes=10)       # ... and this much younger than the signature
PAUSE = dt.timedelta(minutes=10)       # longer between two pictures of one patient at one machine: somebody else may sit there now
CLOCK = dt.timedelta(minutes=10)       # the machine's clock may be this much ahead

WHY = {"no_identity": "The file does not name the patient completely (name and birthday).",
       "nobody": "No patient here has this name and birthday.",
       "spelling": "The name is almost a patient's, but not letter for letter.",
       "several": "Several charts have this name and birthday.",
       "number": "The patient number in the file is of another chart than the name.",
       "double": "This patient may have a second chart.",
       "mixed_up": "This chart was shared by two people and has not been checked since.",
       "namesake": "Somebody with the same last name and birthday is here on the same day.",
       "no_time": "The file does not say when it was taken.",
       "clock": "The machine's clock is ahead of ours.",
       "no_visit": "This patient has no visit on the day the picture was taken.",
       "two_visits": "This patient has more than one visit on that day.",
       "before": "It was taken before this patient's visit began.",
       "over": "It was taken after this patient's visit was finished.",
       "no_eye": "The file does not say which eye it shows.",
       "no_kind": "The file does not say for certain what kind of picture it is.",
       "again": "The same pictures of this patient came before: the machine may still have been set to them when the next patient sat down.",
       "pause": "It was taken more than 10 minutes apart from this patient's other pictures on this machine: somebody else may have been sitting there.",
       "taken_off": "This picture was taken off a chart before.",
       "changed": "Another version of this picture is on a chart already.",
       "clash": "It does not fit into this patient's pictures."}


# ---------- the machine's side ----------

class Problem(Exception):
    """A file that cannot be taken in: the machine is told that it failed, and the administrator gets one task."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _machine(request: Request) -> dict:
    """The clinic of the key, and which machine the program says it is."""
    if config.mode() == "production":      # connecting a real machine needs andrew's yes
        raise HTTPException(404, "Not Found")
    key = re.fullmatch(r"Bearer (aem_[A-Za-z0-9_-]{43})", request.headers.get("authorization", ""))
    name = re.sub(r"[^\w .,()/+&'-]", "", unquote(request.headers.get("x-machine") or "")).strip()[:80]
    row = None
    if key:
        with imaging._db("machine key"), db.connect() as conn, conn.transaction():
            row = conn.execute("SELECT * FROM machine_key(%s)", (hashlib.sha256(key[1].encode()).digest(),)).fetchone()
    if not row:
        raise HTTPException(401, "this machine key is not known or was switched off")
    if not name:
        raise HTTPException(422, "say which machine this is (X-Machine)")
    return {"sub": "", "sid": f"machine {row['key_id']}", "clinic": str(row["clinic_id"]), "role": "machine", "machine": name, "makes": request.headers.get("x-makes")}


MACULA = frozenset("macula macular fovea foveal mac ganglion gcl gcc".split())
NERVE = frozenset("disc disk optic nerve rnfl onh papilla".split())
BACK = MACULA | NERVE | frozenset("retina retinal fundus posterior pole".split())
# what is not one of our four kinds, or a picture of the front of the eye
OTHER = frozenset("anterior cornea corneal angle iris lens cataract chamber lid eyelid external slit slitlamp gonio gonioscopy pachymetry topography biometry axial keratometry meibography endothelium specular pupil "
                  "fluorescein fluorescence autofluorescence faf ffa fa icg icga angiography angiogram angio octa oct-a enface report summary analysis thumbnail reference localizer slo infrared ir".split())


def kind_of(modality: str, words: set[str], makes: str | None) -> str | None:
    """One of our kinds, only when the file's own words say it for certain. Both or none of two places = nobody knows."""
    if modality == "OPV":
        return "visual_field"
    if words & OTHER:
        return None
    if modality == "OPT":
        return {(True, False): "oct_macula", (False, True): "oct_nerve"}.get((bool(words & MACULA), bool(words & NERVE)))
    if modality == "OP" and (words & BACK or makes == "fundus_photo"):
        return "fundus_photo"
    return None


PREFIX = "AE"


def number_of(pid) -> str:
    """Our number in the machine's worklist: nothing in it says who this is."""
    return PREFIX + base64.b32encode(UUID(str(pid)).bytes).decode().rstrip("=")


def chart_of(number: str | None) -> str | None:
    if number and re.fullmatch(PREFIX + r"[A-Z2-7]{26}", number):
        return str(UUID(bytes=base64.b32decode(number[2:] + "=" * 6)))
    return None


def facts(data: bytes, makes: str | None) -> dict:
    """What dicom.inspect() does not need for a file a person uploads: our number in it, and the words that say what it shows."""
    import pydicom
    ds = pydicom.dcmread(io.BytesIO(data), stop_before_pixels=True)
    said = [ds.get(k) for k in ("SeriesDescription", "ProtocolName", "BodyPartExamined")]
    for seq in ("AnatomicRegionSequence", "PerformedProtocolCodeSequence"):
        said += [c.get("CodeMeaning") for c in ds.get(seq) or []]
    words = {w for s in said if s for w in re.findall(r"[a-z]+(?:-[a-z](?![a-z]))?", str(s).casefold())}
    return {"chart": chart_of(str(ds.get("PatientID") or "").strip()), "kind": kind_of(str(ds.get("Modality") or ""), words, makes)}


def _receive(m: dict, data: bytes) -> dict:
    try:
        info = dicom.inspect(data, "application/dicom")
        more = facts(data, m["makes"])
    except dicom.Refused as exc:
        raise Problem(exc.status, str(exc)) from None
    try:
        store = storage.backend()
    except storage.StorageError as exc:
        raise HTTPException(503, f"image storage unavailable: {exc}") from None
    meta, ident = info["metadata"], info["identity"]
    when = meta["AcquisitionDateTime"] or meta["StudyDateTime"] or ""
    first = (ident["names"] or [(None, None)])[0]
    one = {"s": meta["SOPInstanceUID"], "h": info["sha256"]}
    with imaging._db("arrival"), db.scoped(m["clinic"], "") as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(current_clinic() || ' picture ' || %(s)s, 0))", one)      # the same file twice at once is one row
        if conn.execute("SELECT 1 FROM imaging_instances WHERE sop_instance_uid = %(s)s AND sha256 = %(h)s AND status IN ('uploading', 'stored')", one).fetchone():
            return {"status": "already"}      # also when a person uploaded it
        a = conn.execute("SELECT arrival_id, status FROM imaging_arrivals WHERE sop_uid = %(s)s AND sha256 = %(h)s AND status <> 'filed'", one).fetchone()
        if a and a["status"] == "held":
            return {"status": "already"}
        if a and a["status"] == "aside":      # somebody at the machine sent it once more: it is wanted after all
            conn.execute("UPDATE imaging_arrivals SET status = 'held', reason = NULL, decided_by = NULL, decided_at = NULL, received_at = clock_timestamp() WHERE arrival_id = %s", (a["arrival_id"],))
            return {"status": "held"}
        aid = a["arrival_id"] if a else uuid.uuid4()
        if not a:
            conn.execute(
                "INSERT INTO imaging_arrivals (arrival_id, clinic_id, machine, sop_uid, study_uid, sha256, object_key, preview_key, preview_note, modality, eye, kind, taken_local, said_family, said_given, said_dob, "
                "said_chart, said, info) VALUES (%s, current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::timestamp, %s, %s, %s, %s, %s, %s)",
                (aid, m["machine"], one["s"], meta["StudyInstanceUID"], one["h"], storage.key_for(m["clinic"], aid, "original"), storage.key_for(m["clinic"], aid, "preview") if info["preview"] else None,
                 info["preview_note"], meta["Modality"], info["laterality"], more["kind"], when if "T" in when else None, *((x or "")[:100] or None for x in first), ident["dob"], more["chart"],
                 Jsonb(ident), Jsonb({"metadata": meta, "size": info["size"]})))
    try:
        store.put(storage.key_for(m["clinic"], aid, "original"), data, "application/dicom")
        if info["preview"]:
            store.put(storage.key_for(m["clinic"], aid, "preview"), info["preview"], "image/png")
    except storage.StorageError as exc:      # the row waits as 'arriving'; the machine is told "failed" and sends it again
        raise HTTPException(503, f"image storage unavailable: {exc}") from None
    with imaging._db("arrival"), db.scoped(m["clinic"], "") as conn:
        a = conn.execute("SELECT * FROM imaging_arrivals WHERE arrival_id = %s FOR UPDATE", (aid,)).fetchone()
        if a["status"] != "arriving":
            return {"status": "already"}
        why, plan = decide(conn, a)
        if not why:
            try:
                with conn.transaction():
                    _file(conn, {"clinic": m["clinic"], "sub": ""}, a, **plan)
                return {"status": "filed"}
            except (HTTPException, psycopg.errors.UniqueViolation, psycopg.errors.CheckViolation):      # e.g. a person filed the same scan elsewhere
                why = ["clash"]
        conn.execute("UPDATE imaging_arrivals SET status = 'held', why = %s WHERE arrival_id = %s", (why, aid))
        return {"status": "held"}


# ---------- whose is it? ----------

def decide(conn, a: dict) -> tuple[list[str], dict | None]:
    """([], where it goes) when everything is certain, else the reasons why a person must say. Every rule that fails is named, so that the person sees all of it at once."""
    why = []
    if a["eye"] not in ("OD", "OS", "OU"):
        why.append("no_eye")
    if not a["kind"]:
        why.append("no_kind")
    before = conn.execute("SELECT status, sha256 FROM imaging_instances WHERE sop_instance_uid = %s AND status <> 'failed'", (a["sop_uid"],)).fetchall()
    if any(b["status"] == "stored" for b in before) or conn.execute("SELECT 1 FROM imaging_arrivals WHERE sop_uid = %s AND arrival_id <> %s AND status IN ('held', 'aside')", (a["sop_uid"], a["arrival_id"])).fetchone():
        why.append("changed")
    elif before:
        why.append("taken_off")
    now = dt.datetime.now(conn.info.timezone)
    taken = a["taken_local"] and a["taken_local"].replace(tzinfo=conn.info.timezone)
    if not taken:
        why.append("no_time")
    elif taken > now + CLOCK:
        why.append("clock")
    said, p, check = a["said"], None, None
    if not (a["said_family"] and a["said_given"] and a["said_dob"]):
        return ["no_identity", *why], None
    charts = conn.execute("SELECT patient_id, first_name, last_name, dob FROM patients WHERE dob = %s", (a["said_dob"],)).fetchall()
    fits = [(c, *dicom.identity(said, c["first_name"], c["last_name"], c["dob"])) for c in charts]
    exact = [f for f in fits if f[1] == "match"]
    near = [f for f in fits if f[1] == "mismatch" and not f[2]["conflict"]]
    ours = a["said_chart"]
    if ours:      # a chart that was joined into another one since
        ours = next((j["kept"] for j in conn.execute("SELECT kept FROM chart_joins WHERE other = %s AND undone_at IS NULL", (ours,)).fetchall()), ours)
    if len(exact) > 1:
        why.insert(0, "several")
    elif exact:
        p, check = exact[0][0], ("match", exact[0][2])
        if ours and ours != p["patient_id"]:
            return ["number", *why], None
    elif by_number := [f for f in near if f[0]["patient_id"] == ours]:      # our own number, the birthday, and a name that differs only in accents or a middle name
        p, check = by_number[0][0], ("by_number", by_number[0][2])
    else:
        why.insert(0, "number" if ours else "spelling" if near else "nobody")
    if not p:
        return why, None
    pid = p["patient_id"]
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('machine pictures ' || %s, 0))", (str(pid),))      # one after the other for one patient: what follows looks at the pictures before
    audit.read(conn, "patients", [p], "patient_id")
    if join_charts.look_alikes(conn, pid):
        why.append("double")
    if join_charts.mixed_up(conn, pid, "technician"):
        why.append("mixed_up")
    if not taken:
        return why, None
    day = a["taken_local"].date()
    if any(patients.plain(c["last_name"]) == patients.plain(p["last_name"]) and c["patient_id"] != pid and _comes(conn, c["patient_id"], day) for c in charts):
        why.append("namesake")
    visits = conn.execute(f"SELECT e.encounter_id, e.status, e.created_at, e.signed_at FROM encounters e WHERE e.patient_id = %s AND e.date_of_service = %s AND e.status <> 'cancelled' AND NOT {LEFT_UNSEEN} "
                          "ORDER BY e.created_at FOR SHARE OF e", (pid, day)).fetchall()
    if len(visits) != 1:
        return [*why, "two_visits" if visits else "no_visit"], None
    v = visits[0]
    if taken < v["created_at"] - BEFORE:
        why.append("before")
    closed = v["status"] in ("signed", "billed")
    if closed and (not v["signed_at"] or taken > v["signed_at"] + AFTER):
        why.append("over")
    why += _somebody_else(conn, a, pid)
    return why, None if why else {"pid": pid, "encounter": None if closed else v["encounter_id"], "eye": None, "kind": a["kind"], "known": check}


def _comes(conn, pid, day) -> bool:
    return bool(conn.execute("SELECT 1 FROM encounters WHERE patient_id = %(p)s AND date_of_service = %(d)s AND status <> 'cancelled' UNION ALL "
                             "SELECT 1 FROM appointments WHERE patient_id = %(p)s AND starts_at::date = %(d)s AND status <> 'cancelled' LIMIT 1", {"p": pid, "d": day}).fetchone())


def _somebody_else(conn, a: dict, pid) -> list[str]:
    """Signs that the machine was still set to this patient when the next one sat down: a long pause, or the same set beginning again (this eye, the other eye, this eye once more)."""
    rows = conn.execute("SELECT i.acquired_local AS at, i.laterality AS eye, s.kind, i.metadata ->> 'SeriesDescription' AS series FROM imaging_instances i JOIN imaging_studies s USING (study_id) "
                        "WHERE s.patient_id = %s AND i.sent_by = %s AND i.status IN ('uploading', 'stored') AND i.acquired_local::date = %s::date", (pid, a["machine"], a["taken_local"])).fetchall()
    me, out = a["taken_local"], []
    if rows and min(abs(r["at"] - me) for r in rows) > PAUSE:
        out.append("pause")
    same = [r for r in rows if r["kind"] == a["kind"] and r["series"] == a["info"]["metadata"].get("SeriesDescription")]
    if any(min(r["at"], me) < o["at"] < max(r["at"], me) for r in same if r["eye"] == a["eye"] for o in same if o["eye"] != a["eye"]):
        out.append("again")
    # what came behind such a doubt is in the same doubt, until somebody has said whose those are
    for r in conn.execute("SELECT why FROM imaging_arrivals WHERE status IN ('held', 'aside') AND machine = %s AND (said_family, said_given, said_dob) = (%s, %s, %s) AND taken_local <= %s "
                          "AND taken_local::date = %s::date AND why && ARRAY['again', 'pause']", (a["machine"], a["said_family"], a["said_given"], a["said_dob"], me, me)).fetchall():
        out += [w for w in r["why"] if w in ("again", "pause") and w not in out]
    return out


def _file(conn, user: dict, a: dict, pid, encounter, kind: str, eye: str | None, known, by_hand=False) -> None:
    """The picture becomes an image of this chart, with the file it already has. One study per machine study, kind and eye, so that each stands beside last time's; never one that was read already,
    because a read speaks of the pictures it saw."""
    info = {**a["info"], "format": "dicom", "laterality": a["eye"], "sha256": a["sha256"], "content_type": "application/dicom", "preview": a["preview_key"], "preview_note": a["preview_note"]}
    shows = a["eye"] if a["eye"] != "unknown" else eye
    s = conn.execute("SELECT study_id FROM imaging_studies WHERE patient_id = %s AND encounter_id IS NOT DISTINCT FROM %s AND kind = %s AND eye = %s AND study_instance_uid = %s AND sent_by = %s "
                     "AND NOT released AND read_revision IS NULL AND read_outdated_at IS NULL ORDER BY created_at LIMIT 1 FOR UPDATE", (pid, encounter, kind, shows, a["study_uid"], a["machine"])).fetchone()
    if not s:
        s = conn.execute("INSERT INTO imaging_studies (clinic_id, patient_id, encounter_id, kind, eye, provenance, created_by, sent_by) VALUES (current_clinic(), %s, %s, %s, %s, %s, %s, %s) RETURNING study_id",
                         (pid, encounter, kind, shows, Jsonb({"created_via": "machine", "machine": a["machine"], "filed_by": "a person" if by_hand else "itself"}), user["sub"] or None, a["machine"])).fetchone()
    imaging._record(conn, user, s["study_id"], info, eye, a["arrival_id"], known=known, sent_by=a["machine"])
    conn.execute("UPDATE imaging_instances SET status = 'stored', updated_at = now() WHERE instance_id = %s", (a["arrival_id"],))
    conn.execute("UPDATE imaging_arrivals SET status = 'filed', kind = %s, why = '{}', said_family = NULL, said_given = NULL, said_dob = NULL, said_chart = NULL, said = NULL, decided_by = %s, decided_at = now() "
                 "WHERE arrival_id = %s", (kind, user["sub"] or None, a["arrival_id"]))
    try:
        with conn.transaction():
            scan_orders.settle(conn, pid, user["sub"] or None)
    except psycopg.errors.DeadlockDetected:
        pass      # the order stays open for a person; the picture must not be lost over it


def _trouble(m: dict, message: str) -> None:
    """One open task per machine and reason: a machine sends the same kind of file all day."""
    title = f"Pictures from {m['machine']} do not arrive"
    try:
        with db.scoped(m["clinic"], "") as conn:
            conn.execute("INSERT INTO tasks (clinic_id, kind, title, role, detail) SELECT current_clinic(), 'system', %(t)s, 'admin', %(d)s WHERE NOT EXISTS "
                         "(SELECT 1 FROM tasks WHERE kind = 'system' AND status = 'open' AND title = %(t)s AND detail = %(d)s)",
                         {"t": title, "d": f"The machine sent a file that cannot be stored here: {message}. The machine was told that it failed, so the picture is still on the machine."})
    except Exception as exc:      # noqa: BLE001   the machine gets its answer all the same
        logsafe.error(exc)


@router.post("/machine/pictures", status_code=201)
async def receive(request: Request):
    """One DICOM file as the raw body. 2xx only when it is stored for good: the machine may then forget it."""
    m = await run_in_threadpool(_machine, request)
    try:
        return await run_in_threadpool(_receive, m, await imaging._body(request))
    except Problem as exc:
        await run_in_threadpool(_trouble, m, str(exc))
        raise HTTPException(exc.status, str(exc)) from None
    except HTTPException as exc:
        if exc.status_code == 413:
            await run_in_threadpool(_trouble, m, str(exc.detail))
        raise


_PN = re.compile(r"[\^=\\\x00-\x1f]")
WORKLIST = uuid.UUID("7c0f5d0e-3d0c-4f0a-9a52-6a1d4a3b0e57")


@router.get("/machine/worklist")
def worklist(request: Request):
    """Who is here now (an open visit of today that nobody has left), for the list on the machine's screen. Name, birthday, sex and our number; nothing about the visit or the eye."""
    m = _machine(request)
    with imaging._db("worklist"), db.scoped(m["clinic"], "") as conn:
        tracked = audit.Request(m["sid"], "/machine/worklist", True)
        audit.track(conn, tracked)
        try:
            rows = conn.execute(f"SELECT e.encounter_id, e.created_at, p.patient_id, p.first_name, p.last_name, p.dob, p.sex FROM encounters e JOIN patients p USING (patient_id, clinic_id) "
                                f"WHERE e.date_of_service = current_date AND e.status IN ('queued', 'in-progress') AND NOT {LEFT_UNSEEN} ORDER BY p.last_name, p.first_name, e.created_at").fetchall()
            audit.read(conn, "patients", rows, "patient_id")
        finally:
            audit.track(conn, None)
        here = [{"number": number_of(r["patient_id"]), "family": _PN.sub(" ", r["last_name"]).strip(), "given": _PN.sub(" ", r["first_name"]).strip(), "dob": r["dob"], "sex": r["sex"] if r["sex"] in ("M", "F") else "O",
                 "study_uid": f"2.25.{uuid.uuid5(WORKLIST, str(r['encounter_id']) + ' ' + m['machine']).int}", "since": r["created_at"].astimezone(conn.info.timezone).replace(tzinfo=None, microsecond=0)} for r in rows]
    tracked.committed()
    return here


# ---------- the people's side ----------

PEOPLE = ("technician", "provider")
Kind = Literal["oct_macula", "oct_nerve", "fundus_photo", "visual_field"]


def _said(a) -> dict:
    return {"first_name": a["said_given"] or "", "last_name": a["said_family"] or "", "dob": a["said_dob"], "phone": None}


def _likely(conn, a: dict) -> list[dict]:
    """Up to three charts this may be, likeliest first, each with why. Never chosen for the person."""
    who, found = _said(a), []
    if a["said_chart"]:
        ours = conn.execute(f"SELECT {patients.ROW} FROM patients p WHERE p.patient_id = %(c)s OR p.patient_id IN (SELECT kept FROM chart_joins WHERE other = %(c)s AND undone_at IS NULL)", {"c": a["said_chart"]}).fetchall()
        found = [{**r, "why": "the patient number in the file"} for r in ours]
    if who["dob"] and (who["first_name"] or who["last_name"]):
        found += patients.near(conn, who)
    elif who["first_name"] and who["last_name"]:
        found += [{**r, "why": "same name"} for r in conn.execute(f"SELECT {patients.ROW} FROM patients p WHERE plain_name(p.first_name) = plain_name(%s) AND plain_name(p.last_name) = plain_name(%s) LIMIT 3", (who["first_name"], who["last_name"])).fetchall()]
    day, out = (a["taken_local"] or a["received_at"].astimezone(conn.info.timezone)).date(), {}
    for r in found:
        if r["patient_id"] in out:
            out[r["patient_id"]]["why"] += ", " + r["why"]
        elif len(out) < 3:
            out[r["patient_id"]] = {k: r[k] for k in ("patient_id", "first_name", "last_name", "dob", "why")} | {"here": _comes(conn, r["patient_id"], day)}
    audit.read(conn, "patients", list(out.values()), "patient_id")
    return list(out.values())


def _may_be(conn, pid, rows: list[dict]) -> list[dict]:
    """Those of the held pictures that may be this patient's, for the line on their own page."""
    faces = conn.execute(f"SELECT * FROM {join_charts.FACES} f WHERE patient_id = %s", (pid,)).fetchall()
    joined = {pid, *(j["other"] for j in conn.execute("SELECT other FROM chart_joins WHERE kept = %s AND undone_at IS NULL", (pid,)).fetchall())}

    def fits(a):
        who = _said(a)
        if a["said_chart"] in joined:
            return True
        if who["dob"]:
            return any(patients.alike(who, {**f, "phone": None})[0] for f in faces)
        return bool(who["first_name"] and who["last_name"]) and any(patients.same_names(who, f) for f in faces)
    return [a for a in rows if fits(a)]


HELD = "SELECT * FROM imaging_arrivals WHERE status = 'held' "


@router.get("/arrivals")
def arrivals(patient_id: UUID | None = Query(None), user=Depends(auth.require_role(*PEOPLE)), conn=conn_for):
    """What waits for a person, one entry per study and patient named in it. A physician's own list has them only when there is no technician, or nobody has looked for a day; on a patient's page, always."""
    rows = conn.execute(HELD + "AND (%(all)s OR received_at < now() - interval '1 day' OR NOT EXISTS (SELECT 1 FROM users WHERE role = 'technician' AND disabled_at IS NULL)) ORDER BY received_at LIMIT 500",
                        {"all": bool(patient_id) or user["role"] == "technician"}).fetchall()
    if patient_id:
        rows = _may_be(conn, patient_id, rows)
    audit.read(conn, "imaging_arrivals", rows, "arrival_id")
    groups: dict = {}
    for a in rows:
        groups.setdefault((a["study_uid"], a["said_family"], a["said_given"], a["said_dob"], a["said_chart"]), []).append(a)
    return [{"id": g[0]["arrival_id"], "machine": ", ".join(dict.fromkeys(a["machine"] for a in g)), "family": g[0]["said_family"], "given": g[0]["said_given"], "dob": g[0]["said_dob"],
             "why": [WHY[w] for w in WHY if any(w in a["why"] for a in g)], "since": g[0]["received_at"],
             "pictures": [{k: a[k] for k in ("arrival_id", "eye", "kind", "modality", "taken_local", "preview_note")} | {"what": a["info"]["metadata"].get("SeriesDescription"), "has_preview": bool(a["preview_key"])}
                          for a in sorted(g, key=lambda a: (a["taken_local"] or dt.datetime.max, a["received_at"]))],
             "likely": [] if patient_id else _likely(conn, g[0])} for g in groups.values()]


@router.get("/arrivals/news", dependencies=[Depends(auth.require_role(*imaging.VIEW))])
def news(patient_id: UUID, conn=conn_for):
    """Two numbers, asked for every few seconds by an open page: when one changes, the page reads the pictures again. Nothing about anybody is in them."""
    n = conn.execute("SELECT coalesce(sum(s.image_revision), 0) + count(*) AS n FROM imaging_studies s WHERE s.patient_id = %s", (patient_id,)).fetchone()["n"]
    return {"images": int(n), "held": len(_may_be(conn, patient_id, conn.execute(HELD).fetchall()))}


class Picture(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arrival_id: UUID
    eye: Literal["OD", "OS", "OU"] | None = None       # only for a file that does not say it
    kind: Kind


class FileThem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pictures: list[Picture] = Field(min_length=1, max_length=200)
    patient_id: UUID
    confirmation: str | None = Field(None, max_length=4000)
    reason: required_text(5, 500) | None = None


def _waiting(conn, ids: list[UUID], status="held") -> dict:
    """Locked, all of them, or none: what the person saw on the screen is what they decide about."""
    rows = conn.execute("SELECT * FROM imaging_arrivals WHERE arrival_id = ANY(%s) ORDER BY arrival_id FOR UPDATE", (ids,)).fetchall()
    if len(rows) != len(set(ids)):
        raise HTTPException(404, "a picture was not found")
    if any(a["status"] != status for a in rows):
        raise HTTPException(409, "Somebody else has dealt with these pictures already. Nothing was changed.")
    return {a["arrival_id"]: a for a in rows}


def _token(user, body: FileThem, findings: dict) -> dict:
    return {"scope": "arrival_confirm", "sub": user["sub"], "sid": user["sid"], "clinic": user["clinic"], "patient": str(body.patient_id), "pictures": sorted(str(x.arrival_id) for x in body.pictures), "findings": findings}


@router.post("/arrivals/file")
def file_them(body: FileThem, user=Depends(auth.require_role(*PEOPLE)), conn=conn_for):
    """A person says whose these are: all of them, or none. A name or birthday in the file that is not this chart's needs a reason, as for every upload."""
    rows = _waiting(conn, [x.arrival_id for x in body.pictures])
    p = conn.execute("SELECT patient_id, first_name, last_name, dob FROM patients WHERE patient_id = %s", (body.patient_id,)).fetchone()
    if not p:
        raise HTTPException(404, "patient not found")
    audit.read(conn, "patients", [p], "patient_id")
    known, findings = {}, {k: [] for k in ("conflict", "uncertain", "missing")}
    for i, a in rows.items():
        known[i] = dicom.identity(a["said"], p["first_name"], p["last_name"], p["dob"])
        if known[i][0] == "mismatch":
            findings = {k: [f for f in dicom.FIELDS if f in findings[k] or f in known[i][1][k]] for k in findings}
    if any(k[0] == "mismatch" for k in known.values()):
        want = _token(user, body, findings)
        try:
            got = auth.decode(body.confirmation) if body.confirmation else {}
        except jwt.PyJWTError:
            got = {}
        if {k: got.get(k) for k in want} != want:
            words = " and ".join(dicom.FIELD_WORDS[f] for f in findings["conflict"] + findings["uncertain"])
            raise HTTPException(409, {"code": "identity_mismatch", "conflicts": findings["conflict"], "uncertain": findings["uncertain"], "missing": findings["missing"],
                                      "confirmation": jwt.encode({**want, "exp": dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=imaging.IDENTITY_CONFIRM_SECONDS)}, auth._secret(), algorithm="HS256"),
                                      "message": f"The {words} in the file is not exactly this chart's. Nothing was filed. File it only if you are sure that it is this patient, and say why."})
        if not body.reason:
            raise HTTPException(422, "say why you are sure these pictures are this patient's (5 to 500 characters)")
        at = dt.datetime.now(dt.timezone.utc).isoformat()
        known = {i: ("mismatch_confirmed", {**d, "confirmation": {"by": user["sub"], "at": at, "reason": body.reason}}) if k == "mismatch" else (k, d) for i, (k, d) in known.items()}
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('machine pictures ' || %s, 0))", (str(body.patient_id),))
    places = set()
    for x in sorted(body.pictures, key=lambda x: (rows[x.arrival_id]["taken_local"] or dt.datetime.max, str(x.arrival_id))):
        a = rows[x.arrival_id]
        if a["eye"] == "unknown" and not x.eye:
            raise HTTPException(422, "say which eye each picture shows")
        if a["modality"] not in dicom.KIND_MODALITIES[x.kind]:
            raise HTTPException(409, f"a {a['modality']} file is no {scan_orders.KINDS[x.kind].lower()}. Nothing was filed.")
        day = (a["taken_local"] or a["received_at"].astimezone(conn.info.timezone)).date()
        visits = conn.execute("SELECT encounter_id FROM encounters WHERE patient_id = %s AND date_of_service = %s AND status IN ('queued', 'in-progress') ORDER BY encounter_id FOR SHARE", (body.patient_id, day)).fetchall()
        encounter = visits[0]["encounter_id"] if len(visits) == 1 else None
        _file(conn, user, a, body.patient_id, encounter, x.kind, x.eye, known[x.arrival_id], by_hand=True)
        places.add("visit" if encounter else "chart")
    return {"filed": len(rows), "on": "chart" if "chart" in places else "visit"}


class PutAside(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arrival_ids: list[UUID] = Field(min_length=1, max_length=200)
    reason: required_text(3, 500) | None = None       # None: take it back


@router.post("/arrivals/put-aside")
def put_aside(body: PutAside, user=Depends(auth.require_role(*PEOPLE)), conn=conn_for):
    """Nobody's picture here (a test, somebody else's patient): off the list, the file is kept, and it comes back when the machine sends it again."""
    _waiting(conn, body.arrival_ids, "aside" if body.reason is None else "held")
    if body.reason is None:
        conn.execute("UPDATE imaging_arrivals SET status = 'held', reason = NULL, decided_by = NULL, decided_at = NULL WHERE arrival_id = ANY(%s)", (body.arrival_ids,))
    else:
        conn.execute("UPDATE imaging_arrivals SET status = 'aside', reason = %s, decided_by = %s, decided_at = now() WHERE arrival_id = ANY(%s)", (body.reason, user["sub"], body.arrival_ids))
    return {"status": "held" if body.reason is None else "aside"}
