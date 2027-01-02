"""Pictures that an eye machine sends by itself (migration 070). The machine talks DICOM to a small program in the clinic (ehr/bridge), and that program talks to these routes:

  POST /machine/pictures      one DICOM file                                                    (a machine key)
  GET  /machine/worklist      who is here today, so that nobody types a name at the machine     (a machine key)
  GET  /arrivals              pictures nobody can place for certain, and whose they may be       technician, provider
  GET  /arrivals/aside        what was put aside in the last weeks                               technician, provider
  POST /arrivals/file         "these are this patient's"                                         technician, provider
  POST /arrivals/put-aside    "these belong to nobody here" (a test picture), or take that back  technician, provider
  GET  /arrivals/news         has anything new come for this patient? (numbers only)             view roles

A PICTURE ON THE WRONG PATIENT OR THE WRONG EYE IS THE FAULT THAT HARMS. So a picture is filed without a person only when everything in decide() is certain, and everything else is held, with the
reasons in plain words. Held costs a technician one press; to let more pass, add a case that is CERTAIN, never loosen one. What no rule can see: the machine is still set to a patient whose visit is open,
and the next one sits down. Only the signs of it are caught (_somebody_else). Whoever weakens one of them runs test_days_with_a_forgetful_operator with many seeds, before and after.

No patient is ever made here, no eye is ever guessed, and nothing is ever deleted: a picture put aside keeps its file. In production these routes do not exist until andrew says yes to a real machine."""
import base64
import datetime as dt
import hashlib
import io
import re
import unicodedata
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
PAUSE = dt.timedelta(minutes=3)        # longer between two pictures of one patient at one machine: somebody else may sit there now (ours; a slow sitting costs one press)
FIELD_PAUSE = dt.timedelta(minutes=15)      # ... a visual field takes its time, and is dated by its beginning
LATE = dt.timedelta(minutes=10)        # sent this long after it was taken: a whole day may be coming in, and not in its order
REPEAT = dt.timedelta(minutes=2)       # the same picture of the same eye once more: within this time it is a second try
STUCK = dt.timedelta(minutes=10)       # an upload by hand that is not finished after this will not be
CLOCK = dt.timedelta(minutes=10)       # the machine's clock may be this much ahead

WHY = {"no_identity": "The file does not name the patient completely (name and birthday).",
       "nobody": "No patient here has exactly this name and birthday.",
       "spelling": "The name is almost a patient's, but not letter for letter.",
       "several": "Several charts have this name and birthday.",
       "number": "The patient number in the file is of another chart than the name.",
       "double": "This patient may have a second chart.",
       "mixed_up": "This chart was shared by two people and has not been checked since.",
       "namesake": "Somebody with the same name, or the same last name and birthday, is here on the same day.",
       "name": "The file has more to the name than can be compared (a second name, Jr. or Sr.).",
       "no_time": "The file does not say when it was taken.",
       "time": "The file does not say for certain when it was taken.",
       "clock": "The machine's clock is ahead of ours.",
       "no_visit": "This patient has no visit on the day the picture was taken.",
       "two_visits": "This patient has more than one visit on that day.",
       "before": "It was taken before this patient's visit began.",
       "over": "It was taken after this patient's visit was finished.",
       "no_eye": "The file does not say which eye it shows.",
       "eye_said": "The file names two different eyes for it.",
       "words": "The file says something in letters that cannot be read here.",
       "no_kind": "The file does not say for certain what kind of picture it is.",
       "again": "The same pictures of this patient came before: the machine may still have been set to them when the next patient sat down.",
       "pause": "It was taken some time apart from this patient's other pictures on this machine: somebody else may have been sitting there.",
       "between": "Another patient's pictures were taken on this machine in between.",
       "left": "Another picture with this name was taken off this patient's chart, or was somebody else's: the machine may still have been set to them.",
       "order": "It came after newer pictures of this patient, which may be on the chart already: check those too.",
       "taken_off": "This picture was taken off a chart: whose is it?",
       "changed": "Another version of this picture is on a chart already.",
       "renamed": "The machine sent this picture before under another patient's name, and it is on that chart: it has to come off there first.",
       "clash": "It does not fit into this patient's pictures."}


# ---------- the machine's side ----------

class Problem(Exception):
    """A file that cannot be taken in: the machine is told that it failed, and the administrator gets one task."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _machine(request: Request, kind: Literal["machine_key", "fax_key"] = "machine_key") -> dict:
    """The clinic of the key, and which machine the program says it is. A key of the fax line opens nothing but the fax line (documents.py), and the other way round."""
    if config.mode() == "production":      # connecting a real machine needs andrew's yes
        raise HTTPException(404, "Not Found")
    key = re.fullmatch(r"Bearer (aem_[A-Za-z0-9_-]{43})", request.headers.get("authorization", ""))
    name = re.sub(r"[^\w .,()/+&'-]", "", unquote(request.headers.get("x-machine") or "")).strip()[:80]
    row = None
    if key:
        with imaging._db("machine key"), db.connect() as conn, conn.transaction():
            row = conn.execute(f"SELECT * FROM {kind}(%s)", (hashlib.sha256(key[1].encode()).digest(),)).fetchone()
    if not row:
        raise HTTPException(401, "this machine key is not known or was switched off")
    if not name:
        raise HTTPException(422, "say which machine this is (X-Machine)")
    return {"sub": "", "sid": f"machine {row['key_id']}", "clinic": str(row["clinic_id"]), "role": "machine", "machine": name, "makes": request.headers.get("x-makes")}


MACULA = frozenset("macula macular fovea foveal mac ganglion gcl gcc".split())
NERVE = frozenset("disc disk optic nerve rnfl onh papilla".split())
BACK = MACULA | NERVE | frozenset("retina retinal fundus posterior pole".split())
# What else may stand beside them without making it another kind of picture. Any word that is not in these lists = nobody knows. Three lists of words that speak AGAINST a kind were each walked past by
# ordinary names of machines ("Ant Seg Color", "Conjunctiva", "AngioPlex Macula"): add a harmless word here, never let an unknown one through.
SMALL = frozenset("eye eyes od os ou rt lt re le r l right left x mm deg degree degrees of the and image images standard color colour lutea entire structure".split())
OCT = BACK | SMALL | frozenset("oct d cube cubes volume volumetric scan scans hd line lines raster radial star dense fast circle circular cell cells complex thickness head wide widefield cross crossline horizontal vertical sd ss".split())
PHOTO = BACK | SMALL | frozenset("photo photos photograph photography picture field wide widefield central centered centred center nasal temporal superior inferior stereo nonmydriatic mydriatic".split())
EYES = {"od": "OD", "re": "OD", "r": "OD", "rt": "OD", "right": "OD", "derecho": "OD", "droit": "OD", "rechts": "OD",
        "os": "OS", "le": "OS", "l": "OS", "lt": "OS", "left": "OS", "izquierdo": "OS", "gauche": "OS", "links": "OS"}


def kind_of(modality: str, words: set[str], makes: str | None) -> str | None:
    """One of our kinds, only when the file's own words say it for certain, and say nothing else. Both or none of two places = nobody knows."""
    if modality == "OPV":
        return "visual_field"
    if modality == "OPT" and words <= OCT:
        return {(True, False): "oct_macula", (False, True): "oct_nerve"}.get((bool(words & MACULA), bool(words & NERVE)))
    if modality == "OP" and words <= PHOTO and (words & BACK or makes == "fundus_photo"):
        return "fundus_photo"
    return None


PREFIX = "AE"


def number_of(pid) -> str:
    """Our number in the machine's worklist: nothing in it says who this is."""
    return PREFIX + base64.b32encode(UUID(str(pid)).bytes).decode().rstrip("=")


def chart_of(number: str | None) -> str | None:
    number = (number or "").strip().upper()
    if re.fullmatch(PREFIX + r"[A-Z2-7]{26}", number):
        return str(UUID(bytes=base64.b32decode(number[2:] + "=" * 6)))
    return None


def _words(*said) -> set[str]:
    """The words of a text, without accents, "O.S." as one word. Letters of another script make a word too, one that no list knows: left out, they would look as if nothing had been said."""
    plain = lambda x: "".join(c for c in unicodedata.normalize("NFKD", str(x).replace("\x00", "")) if not unicodedata.combining(c)).casefold()      # noqa: E731
    return {w for x in said if x for w in re.findall(r"[^\W\d_]+", re.sub(r"\bo\.\s?([dsu])\b", r"o\1", plain(x)))}


def _taken(ds) -> tuple[str | None, bool, str | None]:
    """When it was taken (the machine's clock, ISO), whether that is certain, and the time zone the file names. Certain = the file dates the PICTURE itself to the minute, and no other day stands in it:
    the time of the study or of the export is not when this picture was taken."""
    opv, exact = ds.get("Modality") == "OPV", str(ds.get("AcquisitionDateTime") or "").strip()
    own = [dicom._date_time(exact), dicom._when(ds.get("AcquisitionDate"), ds.get("AcquisitionTime"))]
    if opv and (began := dicom._when(ds.get("PerformedProcedureStepStartDate"), ds.get("PerformedProcedureStepStartTime"))):
        own = [began]      # a visual field is dated by the beginning of its test
    own = [x for x in own if x]
    loose = [dicom._when(ds.get(k + "Date"), ds.get(k + "Time")) for k in ("Content", "Study")]
    best = next((x for x in [*own, *loose] if x and "T" in x), None) or next((x for x in [*own, *loose] if x), None)
    times = [dt.datetime.fromisoformat(x) for x in own if "T" in x]
    days = {x[:10] for x in [*own, *loose[opv:]] if x}      # the content of a visual field may be dated by its export
    zone = re.search(r"[+-]\d{4}$", exact)
    return best, bool(times) and max(times) - min(times) <= dt.timedelta(minutes=1) and len(days) == 1, zone[0] if zone else str(ds.get("TimezoneOffsetFromUTC") or "").strip() or None


def _eyes(ds) -> set[str]:
    """Every eye that the file names anywhere beside its laterality: in its own words, and frame by frame."""
    said = set()
    for top in (ds, *(ds.get("SharedFunctionalGroupsSequence") or []), *(ds.get("PerFrameFunctionalGroupsSequence") or [])):
        for f in [top, *(top.get("FrameAnatomySequence") or [])]:
            said.add(dicom.LATERALITY.get(str(f.get("FrameLaterality") or "")))
            for region in f.get("AnatomicRegionSequence") or []:
                said |= {EYES.get(w) for c in [region, *(region.get("AnatomicRegionModifierSequence") or [])] for w in _words(c.get("CodeMeaning"))}
    for k in ("ImageLaterality", "Laterality", "MeasurementLaterality"):
        said.add(dicom.LATERALITY.get(str(ds.get(k) or "")))
    return said | {EYES.get(w) for w in _told(ds)}


def _told(ds) -> set[str]:
    return _words(*(ds.get(k) for k in ("SeriesDescription", "ProtocolName", "StudyDescription", "PerformedProcedureStepDescription", "AcquisitionProtocolDescription", "ImageComments", "ContentDescription")))


def facts(data: bytes, makes: str | None) -> dict:
    """What dicom.inspect() does not need for a file a person uploads: our number in it, the words that say what it shows, and what in it speaks against itself (doubts: codes of WHY)."""
    import pydicom
    ds, doubts = pydicom.dcmread(io.BytesIO(data), stop_before_pixels=True), []
    modality = str(ds.get("Modality") or "")
    said = [ds.get(k) for k in ("SeriesDescription", "ProtocolName", "BodyPartExamined")]
    for seq in ("AnatomicRegionSequence", "PerformedProtocolCodeSequence"):
        said += [c.get("CodeMeaning") for c in ds.get(seq) or []]
    words = _words(*said)
    if modality == "OP":      # the third word of an eye photo's type names its light: COLOR, REDFREE, FLUORESCEIN ...
        words |= _words(*list(ds.get("ImageType") or [])[2:]) | ({"contrast"} if ds.get("ContrastBolusAgent") or ds.get("ContrastBolusAgentSequence") else set())
    eyes = _eyes(ds) & {"OD", "OS", "OU"}
    if {"OD", "OS"} <= eyes or "OU" in eyes and len(eyes) > 1:
        doubts.append("eye_said")
    if not all(w.isascii() for w in _told(ds) | words):      # it may say "left"
        doubts.append("words")
    taken, sure, zone = _taken(ds)
    if taken and not sure:
        doubts.append("time")
    pn = ds.get("PatientName")
    groups = [] if pn is None or isinstance(pn, (list, tuple)) or hasattr(pn, "insert") else [str(g) for g in getattr(pn, "components", None) or str(pn).split("=")]
    names = []
    for g in groups:
        for family, given in dicom.person_names(g):
            part = [x.strip() for x in g.split("^")] + [""] * 5
            names.append((family, f"{given or ''} {part[2]}".strip() or None))      # a middle name is a given name
            if part[4]:
                doubts.append("name")
    if len(names) > 1 or pn is not None and not groups:
        doubts.append("name")
    return {"chart": chart_of(str(ds.get("PatientID") or "")), "kind": kind_of(modality, words, makes), "taken": taken, "zone": zone, "names": names, "doubts": list(dict.fromkeys(doubts))}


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
    one = {"s": info["metadata"]["SOPInstanceUID"], "h": info["sha256"]}
    with imaging._db("arrival"), db.scoped(m["clinic"], "") as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(current_clinic() || ' picture ' || %(s)s, 0))", one)      # the same file twice at once is one row
        # Both places in ONE statement: asked one after the other, a picture that is filed (or taken off a chart) between the two questions stands in neither, and its second copy waited for a person for nothing.
        at = conn.execute("SELECT i.status AS there, i.fresh, a.arrival_id, a.status FROM (SELECT 1) AS one "
                          "LEFT JOIN (SELECT status, created_at > now() - %(t)s AS fresh FROM imaging_instances WHERE sop_instance_uid = %(s)s AND sha256 = %(h)s AND status IN ('uploading', 'stored') "
                          "ORDER BY status = 'stored' DESC LIMIT 1) AS i ON true "
                          "LEFT JOIN (SELECT arrival_id, status FROM imaging_arrivals WHERE sop_uid = %(s)s AND sha256 = %(h)s AND status <> 'filed') AS a ON true", {**one, "t": STUCK}).fetchone()
        if at["there"] == "stored":
            return {"status": "already"}      # also when a person uploaded it
        if at["there"] and at["fresh"]:      # a person is uploading it at this moment, and that may still fail: the machine keeps its picture and sends it again
            raise HTTPException(503, "this picture is being stored by somebody else: send it again")
        a = at if at["arrival_id"] else None
        if a and a["status"] == "held":
            return {"status": "already"}
        if a and a["status"] == "aside":      # somebody at the machine sent it once more: it is wanted after all
            conn.execute("UPDATE imaging_arrivals SET status = 'held', reason = NULL, decided_by = NULL, decided_at = NULL, received_at = clock_timestamp() WHERE arrival_id = %s", (a["arrival_id"],))
            return {"status": "held"}
        aid = a["arrival_id"] if a else _row(conn, m["clinic"], m["machine"], info, more)
    try:
        _put(store, m["clinic"], aid, data, info)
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


def _row(conn, clinic, machine: str, info: dict, more: dict) -> UUID:
    """A picture that is arriving: its row, before its file is in the store."""
    aid, meta, ident = uuid.uuid4(), info["metadata"], {**info["identity"], "names": more["names"]}
    first = (more["names"] or [(None, None)])[0]
    conn.execute(
        "INSERT INTO imaging_arrivals (arrival_id, clinic_id, machine, sop_uid, study_uid, sha256, object_key, preview_key, preview_note, modality, eye, kind, taken_local, said_family, said_given, said_dob, "
        "said_chart, said, info) VALUES (%s, current_clinic(), %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::timestamp, %s, %s, %s, %s, %s, %s)",
        (aid, machine, meta["SOPInstanceUID"], meta["StudyInstanceUID"], info["sha256"], storage.key_for(clinic, aid, "original"), storage.key_for(clinic, aid, "preview") if info["preview"] else None,
         info["preview_note"], meta["Modality"], "unknown" if {"eye_said", "words"} & set(more["doubts"]) else info["laterality"], more["kind"], more["taken"] if "T" in (more["taken"] or "") else None,
         *((x or "")[:100] or None for x in first), ident["dob"], more["chart"], Jsonb(ident), Jsonb({"metadata": meta, "size": info["size"], "doubts": more["doubts"], "zone": more["zone"]})))
    return aid


def _put(store, clinic, aid, data: bytes, info: dict) -> None:
    store.put(storage.key_for(clinic, aid, "original"), data, "application/dicom")
    if info["preview"]:
        store.put(storage.key_for(clinic, aid, "preview"), info["preview"], "image/png")


def back_to_waiting(conn, clinic, user_id, i: dict, pid) -> str:
    """A picture that a machine sent is taken off a chart (imaging.remove). The machine has long forgotten it, so the clinic's only copy must not go with it: it waits again, until somebody says whose it is.
    In the caller's transaction, which has the row locked; if the file cannot be copied, nothing is removed. Answers what the person should hear."""
    try:
        store = storage.backend()
        data = store.get(i["object_key"])
        info = dicom.inspect(data, "application/dicom")
        aid = _row(conn, clinic, i["sent_by"], info, facts(data, None))
        _put(store, clinic, aid, data, info)
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "the same picture is waiting for somebody already: deal with that one first (it may have been put aside)") from None
    except storage.StorageError as exc:
        raise HTTPException(503, f"image storage unavailable, so nothing was removed: {exc}") from None
    if conn.execute("SELECT 1 FROM imaging_arrivals WHERE sop_uid = %s AND arrival_id <> %s AND status = 'held'", (info["metadata"]["SOPInstanceUID"], aid)).fetchone():      # the corrected one waits already
        conn.execute("UPDATE imaging_arrivals SET status = 'aside', why = '{taken_off}', named = %s, decided_by = %s, decided_at = now(), reason = 'taken off a chart; the machine has sent a newer version of it' WHERE arrival_id = %s", (pid, user_id, aid))
        said = " The newer version of it, which the machine sent later, can be filed now."
    else:
        conn.execute("UPDATE imaging_arrivals SET status = 'held', why = '{taken_off}', named = %s WHERE arrival_id = %s", (pid, aid))
        said = " A copy waits on the technician's patient list until somebody says whose picture it is."
    a = conn.execute("SELECT machine, taken_local FROM imaging_arrivals WHERE arrival_id = %s", (aid,)).fetchone()
    others = [r for r in _by_itself(conn, pid, a["machine"], a["taken_local"]) if r["arrival_id"] != i["instance_id"]] if a["taken_local"] else []
    return said + (f" If it was another patient's: {len(others)} more from {a['machine']} filed {'itself' if len(others) == 1 else 'themselves'} on this chart that day, taken at {_times(others)}. Check {'that one' if len(others) == 1 else 'those'} too." if others else "")


# ---------- whose is it? ----------

def decide(conn, a: dict) -> tuple[list[str], dict | None]:
    """([], where it goes) when everything is certain, else the reasons why a person must say. Every rule that fails is named, so that the person sees all of it at once."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(current_clinic() || ' machine ' || %s, 0))", (a["machine"],))      # one after the other for one machine: what follows looks at the pictures before
    why = list(a["info"]["doubts"])
    if a["eye"] not in ("OD", "OS", "OU") and not {"eye_said", "words"} & set(why):
        why.append("no_eye")
    if not a["kind"]:
        why.append("no_kind")
    before = conn.execute("SELECT i.status, p.patient_id, p.first_name, p.last_name, p.dob FROM imaging_instances i JOIN imaging_studies s USING (study_id) JOIN patients p USING (patient_id) "
                          "WHERE i.sop_instance_uid = %s AND i.status <> 'failed'", (a["sop_uid"],)).fetchall()
    if wrong := [b for b in before if b["status"] == "stored" and dicom.identity(a["said"], b["first_name"], b["last_name"], b["dob"])[0] == "mismatch"]:      # somebody corrected the name at the machine
        why.append("renamed")
        _task(conn, wrong[0]["patient_id"], f"A picture from {a['machine']} on this chart was sent again under another patient's name",
              f"{_taken_at(a)} It is probably not this patient's. If so, remove it from this chart: only then can it be filed on the other one.")
    elif any(b["status"] == "stored" for b in before) or conn.execute("SELECT 1 FROM imaging_arrivals WHERE sop_uid = %s AND arrival_id <> %s AND status IN ('held', 'aside')", (a["sop_uid"], a["arrival_id"])).fetchone():
        why.append("changed")
    elif before:
        why.append("taken_off")
    now = dt.datetime.now(conn.info.timezone)
    taken = a["taken_local"] and a["taken_local"].replace(tzinfo=conn.info.timezone)
    if not taken:
        why = [*(w for w in why if w != "time"), "no_time"]
    elif taken > now + CLOCK or a["info"]["zone"] and a["info"]["zone"].replace(":", "") != f"{taken:%z}":
        why.append("clock")
    ours = a["said_chart"]
    if ours:      # a chart that was joined into another one since
        ours = next((j["kept"] for j in conn.execute("SELECT kept FROM chart_joins WHERE other = %s AND undone_at IS NULL", (ours,)).fetchall()), ours)
    names = lambda pid: conn.execute("UPDATE imaging_arrivals SET named = %s WHERE arrival_id = %s", (pid, a["arrival_id"]))      # noqa: E731   whom the machine was set to: kept when it is filed, for the pictures behind it
    names(ours)
    said, p, check = a["said"], None, None
    if not (a["said_family"] and a["said_given"] and a["said_dob"]):
        return ["no_identity", *why], None
    charts = conn.execute("SELECT patient_id, first_name, last_name, dob FROM patients WHERE dob = %s", (a["said_dob"],)).fetchall()
    fits = [(c, *dicom.identity(said, c["first_name"], c["last_name"], c["dob"])) for c in charts]
    exact = [f for f in fits if f[1] == "match"]
    near = [f for f in fits if f[1] == "mismatch" and not f[2]["conflict"]]
    if len(exact) > 1:
        why.insert(0, "several")
    elif exact:
        p, check = exact[0][0], ("match", exact[0][2])
        names(p["patient_id"])
        if ours and ours != p["patient_id"]:
            return ["number", *why], None
    elif by_number := [f for f in near if f[0]["patient_id"] == ours]:      # our own number, the birthday, and a name that differs only in accents or a middle name
        p, check = by_number[0][0], ("by_number", by_number[0][2])
    else:
        why.insert(0, "number" if ours else "spelling" if near else "nobody")
    if not p:
        return why, None
    pid = p["patient_id"]
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('machine pictures ' || %s, 0))", (str(pid),))      # and for one patient: a person may be filing pictures onto this chart
    audit.read(conn, "patients", [p], "patient_id")
    if join_charts.look_alikes(conn, pid):
        why.append("double")
    if join_charts.mixed_up(conn, pid, "technician"):
        why.append("mixed_up")
    if not taken:
        return why, None
    day = a["taken_local"].date()
    same = conn.execute("SELECT patient_id, first_name, last_name, dob FROM patients WHERE patient_id <> %s AND (name_key = plain_name(%s) || ' ' || plain_name(%s) OR dob = %s AND plain_name(last_name) = plain_name(%s))",
                        (pid, p["first_name"], p["last_name"], p["dob"], p["last_name"])).fetchall()
    if any(_comes(conn, c["patient_id"], day) for c in same):
        why.append("namesake")
    why += _somebody_else(conn, a, pid)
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
    why = list(dict.fromkeys(why))
    return why, None if why else {"pid": pid, "encounter": None if closed else v["encounter_id"], "eye": None, "kind": a["kind"], "known": check}


def _comes(conn, pid, day) -> bool:
    return bool(conn.execute("SELECT 1 FROM encounters WHERE patient_id = %(p)s AND date_of_service = %(d)s AND status <> 'cancelled' UNION ALL "
                             "SELECT 1 FROM appointments WHERE patient_id = %(p)s AND starts_at::date = %(d)s AND status <> 'cancelled' LIMIT 1", {"p": pid, "d": day}).fetchone())


DOUBTS = {"again", "pause", "between", "left", "order", "taken_off", "renamed"}      # a picture in one of these may be the next patient's, and so may everything behind it
ON_A_CHART = ("uploading", "stored", "replaced")


def _that_day(conn, machine: str, at: dt.datetime, but=None) -> list[dict]:
    """Every picture of one machine and one day, and whose it is NOW: the chart it stands on; else whom the machine was set to."""
    return conn.execute("SELECT a.arrival_id, a.sop_uid, a.taken_local AS at, coalesce(nullif(i.laterality, 'unknown'), a.eye) AS eye, a.modality, a.info -> 'metadata' ->> 'SeriesDescription' AS series, a.status, a.why, a.named, a.decided_by, "
                        "lower(concat_ws(' ', a.said_family, a.said_given, a.said_dob)) AS said, CASE WHEN i.status = ANY(%s) THEN s.patient_id END AS chart FROM imaging_arrivals a LEFT JOIN imaging_instances i ON i.instance_id = a.arrival_id "
                        "LEFT JOIN imaging_studies s USING (study_id) WHERE a.machine = %s AND a.status <> 'arriving' AND a.taken_local >= %s::date AND a.taken_local < %s::date + 1 AND a.arrival_id IS DISTINCT FROM %s",
                        (list(ON_A_CHART), machine, at, at, but)).fetchall()


def _somebody_else(conn, a: dict, pid) -> list[str]:
    """Signs that the machine was still set to this patient when the next one sat down. None of them is proof, and each costs a person one press."""
    me, out = a["taken_local"], []
    own = {pid, *(j["other"] for j in conn.execute("SELECT other FROM chart_joins WHERE kept = %s AND undone_at IS NULL", (pid,)).fetchall())}
    rows = _that_day(conn, a["machine"], me, a["arrival_id"])
    for r in rows:
        r["mine"] = {"filed": r["chart"], "held": r["named"]}.get(r["status"]) in own
    # a person has said that one with this name was not this patient's (on another chart, put aside, taken off), or has not yet said whose a doubtful one is
    again = {r["sop_uid"] for r in rows if r["chart"] in own}      # ... unless it was put back: taken off by mistake
    if any(r["named"] in own and not r["mine"] and r["chart"] not in own and r["sop_uid"] not in again for r in rows):
        out.append("left")
    for r in rows:
        if r["mine"] and r["status"] == "held":
            out += [w for w in r["why"] if w in DOUBTS]
    mine = [r for r in rows if r["mine"]]
    if not mine:
        return list(dict.fromkeys(out))
    apart = lambda r: abs(r["at"] - me)      # noqa: E731
    within = lambda r, o: min(r["at"], me) <= o["at"] <= max(r["at"], me)      # noqa: E731   ... also in the same minute: not every machine writes the seconds
    if min(apart(r) for r in mine) > (FIELD_PAUSE if a["modality"] == "OPV" else PAUSE):
        out.append("pause")
    same = [r for r in mine if (r["modality"], r["series"]) == (a["modality"], a["info"]["metadata"].get("SeriesDescription"))]
    if any(apart(r) > REPEAT or any(within(r, o) for o in same if o["eye"] != a["eye"]) for r in same if r["eye"] == a["eye"]):
        out.append("again")      # this eye, the other eye, this eye once more; or this eye again after a while
    others = [r for r in rows if r["chart"] not in own and r["named"] not in own and (r["chart"] or r["named"] or r["said"])]
    if any(within(r, o) for r in mine for o in others) or any(x["at"] < me < y["at"] and (x["chart"] or x["named"] or x["said"]) == (y["chart"] or y["named"] or y["said"]) for x in others for y in others):
        out.append("between")
    newer = [r for r in mine if r["at"] > me]
    if newer:      # it came late: what is on the chart already was filed without knowing of it
        if set(out) & {"pause", "again", "between"}:
            _look_again(conn, pid, a["machine"], me)
        late = dt.datetime.now(conn.info.timezone).replace(tzinfo=None) - me > (2 * FIELD_PAUSE if a["modality"] == "OPV" else LATE)
        if out or late:      # within one sitting, and sent at once, many machines do not keep the order: that alone is no sign
            out.append("order")
    return list(dict.fromkeys(out))


def _by_itself(conn, pid, machine: str, at: dt.datetime) -> list[dict]:
    """The pictures of one machine and day that stand on this chart without anybody having said that they are this patient's."""
    return sorted((r for r in _that_day(conn, machine, at) if r["status"] == "filed" and not r["decided_by"] and r["chart"] == pid), key=lambda r: r["at"])


def _times(rows: list[dict]) -> str:
    return ", ".join(dict.fromkeys(f"{r['at']:%H:%M}" for r in rows))


def _taken_at(a: dict) -> str:
    return f"Taken on {a['taken_local']:%b} {a['taken_local'].day} at {a['taken_local']:%H:%M}." if a["taken_local"] else "The file does not say when it was taken."


def _task(conn, pid, title: str, detail: str) -> None:
    """One urgent task for the physicians, who may take a picture off a chart."""
    conn.execute("INSERT INTO tasks (clinic_id, patient_id, kind, title, role, due_on, detail, urgent) SELECT current_clinic(), %(p)s, 'clinical', %(t)s, 'provider', current_date, %(d)s, true "
                 "WHERE NOT EXISTS (SELECT 1 FROM tasks WHERE patient_id = %(p)s AND status = 'open' AND title = %(t)s AND detail LIKE %(d)s || '%%')", {"p": pid, "t": title[:200], "d": detail})


def _look_again(conn, pid, machine: str, at: dt.datetime) -> None:
    """There is a sign, or a person's word, that the machine was still set to this patient when the next one sat down. ALL its pictures of that day that filed themselves here are in doubt, the earlier ones
    too: the next patient's first ones may have looked like the last one's. One task per patient, machine and day; nobody is told that they are wrong."""
    rows = _by_itself(conn, pid, machine, at)
    if not rows:
        return
    title = (f"Check that today's pictures from {machine} are this patient's" if at.date() == db.today(conn) else f"Check that the pictures of {at:%b} {at.day} from {machine} are this patient's")[:200]
    open_ = conn.execute("SELECT task_id, detail FROM tasks WHERE patient_id = %s AND status = 'open' AND title = %s ORDER BY created_at LIMIT 1 FOR UPDATE", (pid, title)).fetchone()
    if not open_:
        _task(conn, pid, title, f"The machine may still have been set to this patient when the next one sat down. Nobody has checked these, taken at {_times(rows)}. "
                                "If one is somebody else's, remove it from this chart: it then waits on the patient list until somebody says whose it is.")
    elif new := [r for r in rows if f"{r['at']:%H:%M}" not in open_["detail"]]:
        conn.execute("UPDATE tasks SET detail = detail || %s WHERE task_id = %s", (f"\nAlso: {_times(new)}.", open_["task_id"]))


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
        status, words = exc.status, str(exc)
    except psycopg.DataError as exc:      # a value that the database cannot hold: whatever it is, the picture is not here, and somebody must hear of it
        logsafe.error(exc)
        status, words = 422, "a value in it cannot be stored"
    except HTTPException as exc:
        if not 400 <= exc.status_code < 500:
            raise
        status, words = exc.status_code, exc.detail if isinstance(exc.detail, str) else "it was refused"
    await run_in_threadpool(_trouble, m, words)
    raise HTTPException(status, words)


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
Kind = Literal["oct_macula", "oct_nerve", "fundus_photo", "visual_field", "autofluorescence", "angiography", "front_photo", "topography", "ultrasound"]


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
SHOWN = 500      # the newest; the page says how many more there are. On a patient's own page: all of theirs
LOOKED_UP = 30      # so many entries of the list say whose they may be; the others say it when they are opened


def _groups(rows: list[dict]) -> list[list[dict]]:
    """One entry per study, patient named in it and sitting: after a pause somebody else may have sat there, and one press must not file two people's pictures on one chart."""
    groups: dict = {}
    for a in rows:
        groups.setdefault((a["study_uid"], a["said_family"], a["said_given"], a["said_dob"], a["said_chart"], a["reason"]), []).append(a)
    out = []
    for g in groups.values():
        last = None
        for a in sorted(g, key=lambda a: (a["taken_local"] or dt.datetime.max, a["received_at"])):
            if last and (a["taken_local"] is None) == (last["taken_local"] is None) and (not a["taken_local"] or a["taken_local"] - last["taken_local"] <= (FIELD_PAUSE if a["modality"] == "OPV" else PAUSE)):
                out[-1].append(a)
            else:
                out.append([a])
            last = a
    first = {a["arrival_id"]: n for n, a in enumerate(rows)}      # in the order of the rows: the newest first
    return sorted(out, key=lambda g: min(first[a["arrival_id"]] for a in g))


def _entry(g: list[dict]) -> dict:
    return {"id": g[0]["arrival_id"], "machine": ", ".join(dict.fromkeys(a["machine"] for a in g)), "family": g[0]["said_family"], "given": g[0]["said_given"], "dob": g[0]["said_dob"],
            "why": [WHY[w] for w in WHY if any(w in a["why"] for a in g)], "doubt": any(DOUBTS & set(a["why"]) for a in g), "since": min(a["received_at"] for a in g),
            "pictures": [{k: a[k] for k in ("arrival_id", "eye", "kind", "modality", "taken_local", "preview_note")} | {"what": a["info"]["metadata"].get("SeriesDescription"), "has_preview": bool(a["preview_key"]),
                                                                                                                    "kinds": [k for k, m in dicom.KIND_MODALITIES.items() if a["modality"] in m]} for a in g]}


@router.get("/arrivals")
def arrivals(patient_id: UUID | None = Query(None), user=Depends(auth.require_role(*PEOPLE)), conn=conn_for):
    """What waits for a person, one entry per study and patient named in it. A physician's own list has them only when there is no technician, or nobody has looked for a day; on a patient's page, always.
    likely: null = ask when it is opened (/arrivals/likely)."""
    rows = conn.execute(HELD + "AND (%(all)s OR received_at < now() - interval '1 day' OR NOT EXISTS (SELECT 1 FROM users WHERE role = 'technician' AND disabled_at IS NULL)) ORDER BY received_at DESC",
                        {"all": bool(patient_id) or user["role"] == "technician"}).fetchall()
    older = 0
    if patient_id:
        rows = _may_be(conn, patient_id, rows)
    else:
        rows, older = rows[:SHOWN], max(0, len(rows) - SHOWN)
    audit.read(conn, "imaging_arrivals", rows, "arrival_id")
    groups = _groups(rows)
    return {"waiting": [_entry(g) | {"likely": [] if patient_id else _likely(conn, g[0]) if n < LOOKED_UP else None} for n, g in enumerate(groups)], "older": older,
            "aside": 0 if patient_id else conn.execute("SELECT count(*) AS n FROM imaging_arrivals WHERE status = 'aside' AND decided_at > now() - interval '30 days'").fetchone()["n"]}


@router.get("/arrivals/likely")
def likely(arrival_id: UUID, user=Depends(auth.require_role(*PEOPLE)), conn=conn_for):
    a = conn.execute(HELD + "AND arrival_id = %s", (arrival_id,)).fetchone()
    if not a:
        raise HTTPException(409, "Somebody else has dealt with these pictures already.")
    return _likely(conn, a)


@router.get("/arrivals/aside")
def put_away(user=Depends(auth.require_role(*PEOPLE)), conn=conn_for):
    """What was put aside in the last 30 days, the newest first, with who did it and why: a mistake can be taken back (POST /arrivals/put-aside without a reason)."""
    rows = conn.execute("SELECT a.*, u.full_name AS by FROM imaging_arrivals a JOIN users u ON u.user_id = a.decided_by WHERE a.status = 'aside' AND a.decided_at > now() - interval '30 days' ORDER BY a.decided_at DESC LIMIT %s", (SHOWN,)).fetchall()
    audit.read(conn, "imaging_arrivals", rows, "arrival_id")
    return [_entry(g) | {"reason": g[0]["reason"], "by": g[0]["by"], "on": g[0]["decided_at"]} for g in _groups(rows)]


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


NUMBER = "patient_number"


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
        if a["said_chart"] and not conn.execute("SELECT 1 WHERE %(c)s::uuid = %(p)s::uuid UNION ALL SELECT 1 FROM chart_joins WHERE other = %(c)s AND kept = %(p)s AND undone_at IS NULL", {"c": a["said_chart"], "p": body.patient_id}).fetchone():
            known[i] = ("mismatch", {**known[i][1], "conflict": [*known[i][1]["conflict"], NUMBER]})      # it was taken from our own list, for another patient
        if known[i][0] == "mismatch":
            findings = {k: [f for f in (*dicom.FIELDS, NUMBER) if f in findings[k] or f in known[i][1][k]] for k in findings}
    if any(k[0] == "mismatch" for k in known.values()):
        want = _token(user, body, findings)
        try:
            got = auth.decode(body.confirmation) if body.confirmation else {}
        except jwt.PyJWTError:
            got = {}
        if {k: got.get(k) for k in want} != want:
            fields = findings["conflict"] + findings["uncertain"]
            words = " and ".join(dicom.FIELD_WORDS[f] for f in fields)
            raise HTTPException(409, {"code": "identity_mismatch", "conflicts": findings["conflict"], "uncertain": findings["uncertain"], "missing": findings["missing"],
                                      "confirmation": jwt.encode({**want, "exp": dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=imaging.IDENTITY_CONFIRM_SECONDS)}, auth._secret(), algorithm="HS256"),
                                      "message": f"The {words} in the file {'is' if len(fields) == 1 else 'are'} not exactly this chart's. Nothing was filed. File it only if you are sure that it is this patient, and say why."})
        if not body.reason:
            raise HTTPException(422, "say why you are sure these pictures are this patient's (5 to 500 characters)")
        at = dt.datetime.now(dt.timezone.utc).isoformat()
        known = {i: ("mismatch_confirmed", {**d, "confirmation": {"by": user["sub"], "at": at, "reason": body.reason}}) if k == "mismatch" else (k, d) for i, (k, d) in known.items()}
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('machine pictures ' || %s, 0))", (str(body.patient_id),))
    places = {"visit": 0, "chart": 0}
    for x in sorted(body.pictures, key=lambda x: (rows[x.arrival_id]["taken_local"] or dt.datetime.max, str(x.arrival_id))):
        a = rows[x.arrival_id]
        if a["eye"] == "unknown" and not x.eye:
            raise HTTPException(422, "say which eye each picture shows")
        if a["modality"] not in dicom.KIND_MODALITIES[x.kind]:
            raise HTTPException(409, f"a {a['modality']} file is no {(scan_orders.KINDS | dicom.MORE)[x.kind].lower()}. Nothing was filed.")
        if on := conn.execute("SELECT p.patient_id, p.first_name, p.last_name FROM imaging_instances i JOIN imaging_studies s USING (study_id) JOIN patients p USING (patient_id) WHERE i.sop_instance_uid = %s AND i.status = 'stored'", (a["sop_uid"],)).fetchone():
            audit.read(conn, "patients", [on], "patient_id")
            raise HTTPException(409, f"The machine sent this picture before, and it is on {'this' if on['patient_id'] == body.patient_id else on['first_name'] + ' ' + on['last_name'] + '’s'} chart. Remove it there first if this one is right. Nothing was filed.")
        day = (a["taken_local"] or a["received_at"].astimezone(conn.info.timezone)).date()
        visits = conn.execute("SELECT encounter_id FROM encounters WHERE patient_id = %s AND date_of_service = %s AND status IN ('queued', 'in-progress') ORDER BY encounter_id FOR SHARE", (body.patient_id, day)).fetchall()
        encounter = visits[0]["encounter_id"] if len(visits) == 1 else None
        _file(conn, user, a, body.patient_id, encounter, x.kind, x.eye, known[x.arrival_id], by_hand=True)
        places["visit" if encounter else "chart"] += 1
    for a in rows.values():      # the machine was set to another patient: what filed itself there that day may be this patient's too
        if a["named"] and a["taken_local"] and a["named"] != body.patient_id:
            _look_again(conn, a["named"], a["machine"], a["taken_local"])
    return {"filed": len(rows), **places}


class PutAside(BaseModel):
    model_config = ConfigDict(extra="forbid")
    arrival_ids: list[UUID] = Field(min_length=1, max_length=200)
    reason: required_text(3, 500) | None = None       # None: take it back


@router.post("/arrivals/put-aside")
def put_aside(body: PutAside, user=Depends(auth.require_role(*PEOPLE)), conn=conn_for):
    """Nobody's picture here (a test, somebody else's patient): off the list, the file is kept, and it comes back when the machine sends it again."""
    rows = _waiting(conn, body.arrival_ids, "aside" if body.reason is None else "held")
    if body.reason is None:
        conn.execute("UPDATE imaging_arrivals SET status = 'held', reason = NULL, decided_by = NULL, decided_at = NULL WHERE arrival_id = ANY(%s)", (body.arrival_ids,))
    else:
        conn.execute("UPDATE imaging_arrivals SET status = 'aside', reason = %s, decided_by = %s, decided_at = now() WHERE arrival_id = ANY(%s)", (body.reason, user["sub"], body.arrival_ids))
        for a in rows.values():      # "not hers", and the machine was set to her: what filed itself there may not be hers either
            if a["named"] and a["taken_local"] and (DOUBTS - {"taken_off"}) & set(a["why"]):
                _look_again(conn, a["named"], a["machine"], a["taken_local"])
    return {"status": "held" if body.reason is None else "aside"}
