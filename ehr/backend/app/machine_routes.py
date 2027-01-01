"""The pressure machine's file at a visit (app/machine_files.py reads it): POST /encounters/{id}/machine-file looks at a file and stores nothing. What it found goes back to
the page with a token signed by this server, and PUT /encounters/{id}/findings stores the words of its source beside the saved numbers (`source`), in the same transaction."""
import datetime as dt
import hashlib
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request

from . import audit, auth, machine_files
from .main import _open_encounter, app, conn_for

HOURS = 12
EARLY = dt.timedelta(minutes=10)      # a machine's clock may run a little fast
USED = "This file was already used at another visit, so its numbers are not taken again. Look whose measurement it is, or type the numbers."


def _clock(t):
    return f"{t:%I:%M %p}".lstrip("0")


async def _file(request: Request) -> bytes:
    data = b""
    async for part in request.stream():
        data += part
        if len(data) > machine_files.MAX_BYTES:
            raise HTTPException(413, "This file is too large to be a pressure machine's file. Type the numbers instead.")
    return data


def _used(conn, encounter_id, mark):
    """A cancelled visit gives its file back."""
    return conn.execute("SELECT 1 FROM clinical_findings f JOIN encounters e USING (encounter_id) WHERE %s IN (f.machine_file_od, f.machine_file_os) AND f.encounter_id <> %s AND e.status <> 'cancelled' LIMIT 1", (mark, encounter_id)).fetchone()


def _chart(r):
    """Whom the file was compared with: a name or birthday corrected meanwhile, or another chart, asks for a new look."""
    return hashlib.sha256(repr((str(r["patient_id"]), r["first_name"], r["last_name"], str(r["dob"]))).encode()).hexdigest()


@app.post("/encounters/{encounter_id}/machine-file")
def machine_file(encounter_id: UUID, data: bytes = Depends(_file), user=Depends(auth.require_role("provider", "technician")), conn=conn_for):
    """What a pressure machine's file says, for this patient: {device, at, eyes, other, doubts, token}. A file that is somebody else's, or not plain, is refused (422) with the reason."""
    _open_encounter(conn, encounter_id)
    e = conn.execute("SELECT e.encounter_id, e.patient_id, e.date_of_service, e.created_at::timestamp AS opened, p.first_name, p.last_name, p.dob, localtimestamp AS now, "
                     "EXISTS (SELECT 1 FROM encounters o WHERE o.patient_id = e.patient_id AND o.date_of_service = e.date_of_service AND o.encounter_id <> e.encounter_id AND o.status <> 'cancelled') AS twice "
                     "FROM encounters e JOIN patients p USING (patient_id) WHERE e.encounter_id = %s", (encounter_id,)).fetchone()
    audit.read(conn, "encounters", [e], "encounter_id")
    try:
        f = machine_files.read(data)
        sure, doubt = machine_files.whose(f.pop("ident"), e["first_name"], e["last_name"], e["dob"])
    except machine_files.Refused as exc:
        raise HTTPException(422, str(exc)) from None
    if _used(conn, encounter_id, f["print"]):
        raise HTTPException(409, USED)
    doubts = [] if sure else [doubt]
    doubts += [x.pop("doubt") for x in f["eyes"].values() if x and "doubt" in x]
    day, at = f["day"], f["day"] and f["time"] and dt.datetime.combine(f["day"], f["time"])
    if not day:
        doubts.append("The file does not say on which day it was measured.")
    elif day != e["date_of_service"]:
        doubts.append(f"It was measured on {day:%B} {day.day}, {day.year}, not on the day of this visit.")
    elif not at:
        doubts.append("The file does not say at what time it was measured.")
    elif at > e["now"] + EARLY:
        doubts.append(f"By the machine's clock it was measured at {_clock(f['time'])}, which is later than now.")
    elif not sure and at < e["opened"]:
        doubts.append(f"It was measured at {_clock(f['time'])}, before this visit was opened: it may be the patient before.")
    elif e["twice"] and at < e["opened"]:
        doubts.append(f"It was measured at {_clock(f['time'])}, before this visit was opened, and the patient had another visit that day.")
    when = ", ".join(x for x in (f"{day:%b} {day.day}, {day.year}" if day and day != e["date_of_service"] else "", _clock(f["time"]) if f["time"] else "") if x)
    source = f["device"] + (f", {when}" if when else "")
    said = {eye: f"{source}: {x['text']}" for eye, x in f["eyes"].items() if x and x["value"]}
    token = jwt.encode({"scope": "machine_file", "sub": user["sub"], "sid": user["sid"], "clinic": user["clinic"], "visit": str(encounter_id), "chart": _chart(e), "print": f["print"],
                        "values": {eye: f["eyes"][eye]["value"] for eye in said}, "said": said, "doubts": doubts, "exp": dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=HOURS)},
                       auth._secret(), algorithm="HS256") if said else None
    if not sure and f["number"]:      # shown to find the patient by, never stored: it is not this clinic's number
        doubts = [f"{doubts[0]} The machine was given the patient number {f['number']}.", *doubts[1:]]
    return {"source": source, "eyes": f["eyes"], "other": f["other"], "doubts": doubts, "token": token}


def source(conn, user, encounter_id, files, data, on_file) -> dict:
    """The columns that say where the pressures in `data` came from: only for an eye whose saved number is the file's. Refused when a file is not (or no longer) this visit's.
    Two files, when the machine writes one per eye."""
    chart = conn.execute("SELECT p.patient_id, p.first_name, p.last_name, p.dob FROM encounters e JOIN patients p USING (patient_id) WHERE e.encounter_id = %s", (encounter_id,)).fetchone()
    given = []
    for f in files:
        try:
            t = auth.decode(f["token"])
        except jwt.PyJWTError:
            t = {}
        if t.get("scope") != "machine_file" or (t["sub"], t["sid"], t["clinic"], t["visit"]) != (user["sub"], user["sid"], user["clinic"], str(encounter_id)):
            raise HTTPException(409, "The machine's file was chosen too long ago or for another visit. Choose it again; nothing was saved yet.")
        if t["chart"] != _chart(chart):
            raise HTTPException(409, "The patient's name or birthday was changed after the machine's file was chosen. Choose it again; nothing was saved yet.")
        if t["doubts"] and not f["checked"]:
            raise HTTPException(409, "Say first that the machine's file is this patient's measurement. Nothing was saved yet.")
        given.append((t, f["eyes"]))
    out = {}
    for t, eyes in sorted(given, key=lambda g: g[0]["print"]):
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (t["print"],))      # two visits saving the same file at once: one after the other
        if _used(conn, encounter_id, t["print"]):
            raise HTTPException(409, USED)
        by = conn.execute("SELECT full_name FROM users WHERE user_id = %s", (user["sub"],)).fetchone()["full_name"] if t["doubts"] else ""
        for eye, said in t["said"].items():
            k = eye.lower()      # the page says which eye it took from which file: two files may hold the same number
            if eye in eyes and data.get(f"iop_{k}", on_file.get(f"iop_{k}")) == t["values"][eye]:
                out[f"machine_{k}"] = (said + (f" (checked by {by}: {' '.join(t['doubts'])})" if by else ""))[:600]
                out[f"machine_file_{k}"] = t["print"]
    return out
