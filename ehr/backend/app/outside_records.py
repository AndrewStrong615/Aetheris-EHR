"""A record from another practice (C-CDA or FHIR, read by record_reading.py, filed by the front desk through documents.py), compared with the chart.

  GET  /patients/{id}/history                    holds it, while nobody has looked at it: `outside` (tablet.py calls waiting() below)
  POST /outside-records/{document_id}/review     the ticked lines go onto the chart        technician, physician

Nothing of it enters a chart without that press. Until somebody has looked, every drug check counts its allergies, diseases and medicines (words(), read by tablet.words), also the doubtful ones:
counting may be generous, an entry never. A line is ticked beforehand only when the file plainly says that it is so now, its words, code and eye agree, and nobody here has ever taken it off this chart.
What contradicts the chart ("no known allergies" beside an allergy) is a line to ask about and changes nothing. What is over there is counted and named, never left out in silence."""
import datetime as dt
import functools
import re
import textwrap
from uuid import UUID

from fastapi import BackgroundTasks, Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from . import audit, auth, bring_files as bf, checkin_answers as ca, med_list

KINDS = {"allergies": "allergy", "medications": "medicine", "problems": "diagnosis"}
MANY = {"allergies": "allergies", "medications": "medicines", "problems": "diagnoses"}
LONGEST = {"allergies": 120, "medications": 120, "problems": 200}
CLINICAL = ("provider", "technician")
NAMELESS = "an entry without a name"


# ---------- one entry, as a chart would hold it (no database) ----------

def _both(a: str, b: str) -> str:
    return f"{a} ({b})"


def _strengths(x: str) -> set[float]:
    """The numbers of a name; "5 mg/ml" is what an eye drop calls 0.5%."""
    return med_list._numbers(re.sub(r"(\d+(?:\.\d+)?|\.\d+) ?mg ?/ ?(?:1 ?)?ml\b", lambda m: f"{float(m[1]) / 10:g}%", x, flags=re.I))


def _named(kind: str, x: dict) -> tuple[str, str | None]:
    """(its name, why that is doubtful). The other practice's words first; the official name beside them when it says something else."""
    name, others = x["what"], x["also"]
    if not others:
        return name, None
    other = others[0]
    if kind in ("medications", "allergies"):
        a, b = med_list.drugs(name), med_list.drugs(other)
        if a and b and not a & b or kind == "medications" and not a & b:
            return _both(name, other), "the file gives it two names"
        n, m = _strengths(name), _strengths(other)
        if kind == "medications" and n and m and not (m <= n or n <= m):
            return _both(name, other), "the file gives it two strengths"
        if kind == "medications" and m <= n:
            return name, None
    return _both(name, other), None


@functools.lru_cache(maxsize=2000)
def _code_says(code: str, name: str) -> str | None:
    """The official name of a code whose words have nothing in common with the name beside it, or None. Only for codes that an eye clinic's list knows."""
    from . import bring_over, diagnosis_search
    official = bring_over.ICD10().get(code)
    if not official:
        return None
    stems = lambda x: {w[:5] for w in re.findall(r"[a-z]{4,}", x.lower())} - {"with", "left", "right", "bilat", "unspe", "other", "disea", "disor", "stage", "both", "eyes", "type", "syndr", "condi"}      # noqa: E731
    if stems(official) & stems(name) or any(d.code[:3] == code[:3] for d in diagnosis_search.for_words(name)[:5]):
        return None
    return official


def stored(kind: str, x: dict) -> tuple[dict, str | None]:
    """(what would stand on the chart, why nobody should put it there without a look). The rules for words, codes and eyes are those for the files of an old system (bring_over.entry)."""
    from . import bring_over      # late: it reads main
    name, why = _named(kind, x)
    how, eye, cells = x.get("how") or "", x.get("eye") or "", {}
    if kind == "allergies":
        cells = {"substance": name, "reaction": how, "severity": x.get("severity") or ""}
        plain = {"substance": name[:120], "reaction": how[:200] or None, "severity": x.get("severity")}
    elif kind == "medications":
        cells = {"drug": name, "sig": how, "eye": eye}
        plain = {"name": name[:120], "eye": "NA", "sig": how[:200] or None}
    else:
        cells = {"description": name, "code": x.get("code") or "", "eye": eye}
        plain = {"description": name[:200], "code": None, "eye": "NA"}
    if x["what"].startswith(NAMELESS):
        return plain, "the file gives it no name"
    try:
        found = [(e, note) for e, note in bring_over.entry(kind, lambda c: cells.get(c, ""), []) if e]
    except bf.Unread as exc:
        return plain, str(exc)
    if len(found) != 1:      # one entry of the file that reads like several, or like none
        return plain, "it reads like more than one" if found else "it reads like no entry at all"
    e, note = found[0]
    if len(name) > LONGEST[kind] or len(how) > 200:
        why = why or "it is longer than a line of the list"
    if kind == "medications":
        side = bf.eye_in(f"{e['name']} {e['sig'] or ''}")
        if "NA" not in (side, e["eye"]) and side != e["eye"]:
            return plain, "its words name another eye than its code"
        if ca.eye_missing({"name": e["name"], "eye": None if e["eye"] == "NA" else e["eye"]}):
            e = {**e, "sig": "; ".join(s for s in (e["sig"], "eye not said") if s)[:200]}
    if kind == "problems" and e["code"] and (official := _code_says(e["code"], name)):
        why = why or f"its code {e['code']} stands for \u201c{official}\u201d"
    return e, why or note or None


def _eyes(a: str | None, b: str | None) -> bool:
    """May the two speak of one eye? Both eyes hold each of them."""
    return a == b or bool({"NA", "OU"} & {a or "NA", b or "NA"})


def _covers(row: dict, e: dict) -> bool:
    """Does the chart's line stand for every eye of this entry?"""
    return e["eye"] == "NA" or row["eye"] in (e["eye"], "OU")


def same(kind: str, row: dict, e: dict) -> bool:
    """Does the chart's line say this already, or something about the very same thing?"""
    if kind == "allergies":
        a, b = ca._plain(row["substance"]), ca._plain(e["substance"])
        return a == b or med_list.product(row["substance"]) == med_list.product(e["substance"])
    if kind == "medications":
        return med_list.product(row["name"]) == med_list.product(e["name"]) and _eyes(row["eye"], e["eye"]) and not med_list._elsewhere(row, e)
    code = bool(e["code"]) and (row.get("code") or "").upper() == e["code"]
    return (code or ca._plain(row["description"]) == ca._plain(e["description"])) and (_eyes(row["eye"], e["eye"]))


def label(kind: str, e: dict) -> str:
    if kind == "allergies":
        return e["substance"] + (f" ({e['reaction']})" if e.get("reaction") else "") + (f", {e['severity']}" if e.get("severity") else "")
    if kind == "medications":
        return f"{e['name']}{ca._eye(e['eye'])}{': ' + e['sig'] if e.get('sig') else ''}"
    return f"{e['description']}{ca._eye(e['eye'])}{' \u00b7 ' + e['code'] if e.get('code') else ''}"


def rows(record: dict, chart: dict) -> tuple[list[dict], list[str]]:
    """(lines, quiet words). A line: {id, kind: allergies | medications | problems | ask, text, why, on, put}. chart: {kind: active rows} and {"off": {kind: [(row, "taken off here on ...")]}}."""
    out, quiet = [], []

    def line(kind, text, why=None, on=False, put=None, of=None):
        out.append({"id": str(len(out)), "kind": kind, "of": of or kind, "text": text, "why": why, "on": on, "put": put})
    for kind in KINDS:
        have, taken, over, known = chart[kind], [], [], 0
        for x in record[kind]:
            e, why = stored(kind, x)
            on_list = [r for r in have if same(kind, r, e)]
            if x["state"] == "over":
                if on_list and not any(y["state"] == "now" and same(kind, stored(kind, y)[0], e) for y in record[kind]):
                    line("ask", f"Over there ({x['why'] or 'no day given'}): {label(kind, e)}. The list here has {label(kind, on_list[0])}", of=kind)
                else:
                    over.append(x["what"])
                continue
            if x["what"].startswith(NAMELESS):      # nothing that could stand on a list
                line("ask", f"Under {MANY[kind]} there: {x['what']}{': ' + x['how'] if x.get('how') else ''}. Look at its page, or ask the patient", of=kind)
                continue
            why = "; ".join(dict.fromkeys(w for w in (x["why"] if x["state"] == "unsure" else None, why) if w)) or None
            if on_list:
                _beside(kind, x, e, on_list, why, line)
                known += 1
                continue
            if off := next((w for r, w in chart["off"][kind] if same(kind, r, e)), None):
                why = "; ".join(w for w in (why, off) if w)
            if twin := next((t for t in taken if same(kind, t, e)), None):
                if label(kind, twin) == label(kind, e):
                    continue
                why = "; ".join(w for w in (why, f"it stands there twice, also as {label(kind, twin)}") if w)
            taken.append(e)
            line(kind, label(kind, e), why, not why, e)
        none = record["none"].get(kind)
        if none and have:
            line("ask", f"It says \u201c{none}\u201d. The list here has {', '.join(label(kind, r) for r in have[:6])}{' and more' if len(have) > 6 else ''}", of=kind)
        elif none and not taken:
            quiet.append(f"It says \u201c{none}\u201d: ask the patient, nothing is entered for that.")
        elif not none and not record[kind] and not record["quoted"][kind]:
            quiet.append(f"Its list of {MANY[kind]} is missing or empty, and it does not say that there are none.")
        if known:
            quiet.append(f"{known} {KINDS[kind] if known == 1 else MANY[kind]} on the list here already.")
        if over:
            quiet.append(f"Over there, not offered: {', '.join(over[:12])}{f' and {len(over) - 12} more' if len(over) > 12 else ''}.")
        for q in record["quoted"][kind]:
            line("ask", f"Under {MANY[kind]} it also says: \u201c{q}\u201d", of=kind)
    for d in record["denied"]:
        hit = [(k, r) for k in KINDS for r in chart[k] if ca._plain(r.get("substance") or r.get("name") or r["description"]) in ca._plain(d)]
        if hit:
            line("ask", f"{d}. The list here has {label(*hit[0])}", of=hit[0][0])
        else:
            quiet.append(d + ".")
    quiet += [f"Not in these lists: {x}." for x in record["left"]]
    return out, quiet


def _beside(kind, x, e, on_list, why, line):
    """The list has it already. What the two say differently is asked about, once; the chart's line stays."""
    if kind == "allergies":
        if e["reaction"] and not any(r.get("reaction") for r in on_list):
            line("ask", f"Allergy to {e['substance']}: there \u201c{e['reaction']}\u201d, the list here says nothing about what happened", of=kind)
    elif kind == "medications":
        if stopped := [r for r in on_list if r.get("use_kind") == "not using"]:
            if len(stopped) == len(on_list) and not why:
                line("ask", f"Taken there: {label(kind, e)}. The list here says that it is not used now", of=kind)
        elif not any(med_list._nothing_new(r, e) and _covers(r, e) for r in on_list):
            line("ask", f"There: {label(kind, e)}. The list here has {label(kind, on_list[0])}", why, of=kind)
    elif not any(_covers(r, e) for r in on_list):
        line("ask", f"There: {label(kind, e)}. The list here has {label(kind, on_list[0])}", why, of=kind)


def words(record: dict) -> dict:
    """What every drug check reads until somebody has looked: {"allergies", "problems", "taken": [sentence]}. Everything that is not plainly over."""
    from . import bring_over, told_meds
    quoted = record["quoted"]["medications"]
    live = lambda kind: [x for x in record[kind] if x["state"] != "over" and not x["what"].startswith(NAMELESS)]      # noqa: E731
    return {"allergies": list(dict.fromkeys([f"Allergic to {n}{f' ({x['how']})' if x.get('how') and n == x['what'] else ''}." for x in live("allergies") for n in (x["what"], *x["also"])] + [f"Allergies: {ca._stop(q)}" for q in record["quoted"]["allergies"]])),
            "problems": list(dict.fromkeys([f"Patient has {n}." for x in live("problems") for n in (x["what"], *x["also"], bring_over.ICD10().get(x.get("code") or "")) if n] + [ca._stop(q) for q in record["quoted"]["problems"]])),
            "taken": list(dict.fromkeys(f"He takes {n}{', ' + x['how'] if x.get('how') and n == x['what'] else ''}." for x in live("medications") for n in (x["what"], *x["also"])) | dict.fromkeys(ca._stop(q) for q in quoted) | dict.fromkeys(f"He takes {n}." for q in quoted for n in sorted(med_list.drugs(q)) if told_meds.taken(f"He takes {n}.", [])))}      # a quoted line is no sentence: its drugs are named once more


def on_lists(record: dict) -> dict:
    """What would stand on a list of allergies or diseases if all of it counted: {"allergies": [row], "problems": [row]}, quoted lines too, in pieces of a line's length. For two charts that are separated again:
    nobody knows yet whose record it is, and then an allergy or a disease stands on both (separate_charts._sort_out)."""
    out = {}
    for kind, name in (("allergies", "substance"), ("problems", "description")):
        out[kind] = [stored(kind, x)[0] for x in record[kind] if x["state"] != "over" and not x["what"].startswith(NAMELESS)]
        out[kind] += [{"reaction": None, "severity": None, "code": None, "eye": "NA", name: piece} for q in record["quoted"][kind] for piece in textwrap.wrap(q, LONGEST[kind])]
    return out


# ---------- on a chart ----------

_MINE = ("SELECT d.document_id, d.study_id, d.record, d.received_at, d.decided_at FROM incoming_documents d JOIN imaging_studies s USING (study_id) WHERE s.patient_id = %s AND d.record IS NOT NULL AND d.looked_at IS NULL "
         "AND EXISTS (SELECT 1 FROM imaging_instances i WHERE i.study_id = d.study_id AND i.status = 'stored') "
         "AND NOT EXISTS (SELECT 1 FROM incoming_documents n WHERE n.part_of = d.document_id) ORDER BY d.decided_at, d.document_id")


def unread(conn, pid) -> list[dict]:
    """The records on this chart that nobody has compared yet, the oldest first. One that was taken off the chart again has no picture left, or waits again as a copy of its own (documents._record_back), and counts no more."""
    return audit.read(conn, "incoming_documents", conn.execute(_MINE, (pid,)).fetchall(), "document_id")


def _chart(conn, pid) -> dict:
    get = lambda q: conn.execute(q, (pid,)).fetchall()      # noqa: E731
    day = lambda d: f"taken off the list here on {d:%b} {d.day}, {d.year}"      # noqa: E731
    gone = lambda rows: [(r, day(r["off_on"]) + (f" (\u201c{r['off_why']}\u201d)" if r["off_why"] else "")) for r in rows]      # noqa: E731
    return {"allergies": get("SELECT * FROM allergies WHERE patient_id = %s AND removed_at IS NULL ORDER BY recorded_at, allergy_id"),
            "medications": get("SELECT * FROM medications WHERE patient_id = %s AND status = 'active' ORDER BY recorded_at, med_id"),
            "problems": get("SELECT * FROM problems WHERE patient_id = %s AND status = 'active' ORDER BY recorded_at, problem_id"),
            "off": {"allergies": gone(get("SELECT *, removed_at::date AS off_on, removed_reason AS off_why FROM allergies WHERE patient_id = %s AND removed_at IS NOT NULL ORDER BY removed_at DESC, allergy_id")),
                    "medications": gone(get("SELECT *, coalesce(stopped_at, recorded_at)::date AS off_on, stopped_reason AS off_why FROM medications WHERE patient_id = %s AND status <> 'active' AND replaced_by IS NULL ORDER BY stopped_at DESC, med_id")),
                    "problems": gone(get("SELECT *, coalesce(ended_at, recorded_at)::date AS off_on, ended_reason AS off_why FROM problems WHERE patient_id = %s AND status <> 'active' AND replaced_by IS NULL ORDER BY ended_at DESC, problem_id"))}}


def waiting(conn, pid) -> dict | None:
    """The oldest record nobody has looked at, compared with the chart as it is now."""
    if not (d := next(iter(unread(conn, pid)), None)):
        return None
    chart, r = _chart(conn, pid), d["record"]
    for k, key in (("allergies", "allergy_id"), ("medications", "med_id"), ("problems", "problem_id")):
        audit.read(conn, k, chart[k], key)
    found, quiet = rows(r, chart)
    return {"document_id": d["document_id"], "study_id": d["study_id"], "from": r["from"], "made": r["made"], "state": ca.state(found), "quiet": quiet, "rows": [{k: x[k] for k in ("id", "kind", "of", "text", "why", "on")} for x in found]}


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keep: list[str] = Field(max_length=1300)
    state: str = Field(max_length=64)


def review(conn, user, document_id: UUID, body: ReviewIn) -> UUID:
    """The press. Returns the patient; the lines that were not ticked stay readable on the record's own pages."""
    of = conn.execute("SELECT s.patient_id FROM incoming_documents d JOIN imaging_studies s USING (study_id) WHERE d.document_id = %s AND d.record IS NOT NULL", (document_id,)).fetchone()
    if not of:
        raise HTTPException(404, "record not found")
    conn.execute("SELECT 1 FROM patients WHERE patient_id = %s FOR NO KEY UPDATE", (of["patient_id"],))      # not while a visit is being signed (/sign)
    conn.execute("SELECT 1 FROM incoming_documents WHERE document_id = %s FOR UPDATE", (document_id,))        # not while it is being taken off this chart (documents.back_to_waiting)
    now = conn.execute("SELECT s.patient_id FROM incoming_documents d JOIN imaging_studies s USING (study_id) WHERE d.document_id = %s", (document_id,)).fetchone()
    pid = now["patient_id"]
    d = next(iter(unread(conn, pid)), None)
    found = rows(d["record"], _chart(conn, pid))[0] if d and d["document_id"] == document_id else []
    can = {x["id"]: x for x in found if x["put"]}
    if pid != of["patient_id"] or not d or d["document_id"] != document_id or ca.state(found) != body.state or not set(body.keep) <= set(can):
        raise HTTPException(409, "The record or the chart has changed meanwhile. Look at the lines again.")
    source, kept = f"record from {d['record']['from'] or 'another practice'}"[:200], []
    for i, x in can.items():
        if i not in body.keep:
            continue
        p, kind = {**x["put"], "pid": pid, "source": source}, x["kind"]
        if kind == "allergies":
            new = conn.execute("INSERT INTO allergies (clinic_id, patient_id, substance, reaction, severity, source) VALUES (current_clinic(), %(pid)s, %(substance)s, %(reaction)s, %(severity)s, %(source)s) RETURNING allergy_id AS id", p)
        elif kind == "medications":
            new = conn.execute("INSERT INTO medications (clinic_id, patient_id, name, eye, sig, erx_status, source) VALUES (current_clinic(), %(pid)s, %(name)s, %(eye)s, %(sig)s, 'n/a', %(source)s) RETURNING med_id AS id", p)
        else:
            new = conn.execute("INSERT INTO problems (clinic_id, patient_id, code, description, eye, source) VALUES (current_clinic(), %(pid)s, %(code)s, %(description)s, %(eye)s, %(source)s) RETURNING problem_id AS id", p)
        kept.append({"table": kind, "id": str(new.fetchone()["id"]), "text": x["text"]})
    conn.execute("UPDATE incoming_documents SET looked_at = now(), looked_by = %s, kept = %s WHERE document_id = %s", (user["sub"], Jsonb(kept), document_id))
    return pid


def still_there(conn, d: dict) -> list[str]:
    """What this record had put on a chart and stands there now, for the one who takes the record off it (documents.back_to_waiting)."""
    live = {"allergies": "SELECT 1 FROM allergies WHERE allergy_id = %s AND removed_at IS NULL", "medications": "SELECT 1 FROM medications WHERE med_id = %s AND status = 'active'", "problems": "SELECT 1 FROM problems WHERE problem_id = %s AND status = 'active'"}
    return [x["text"] for x in d["kept"] or [] if conn.execute(live[x["table"]], (x["id"],)).fetchone()]


def route():
    """Called by tablet.py, whose answer this one repeats."""
    from . import summary, tablet, told_meds_routes
    from .main import _reminders_met, app, conn_for

    @app.post("/outside-records/{document_id}/review")
    def review_record(document_id: UUID, body: ReviewIn, background: BackgroundTasks, visit: UUID | None = None, user=Depends(auth.require_role(*CLINICAL)), conn=conn_for):
        pid = review(conn, user, document_id, body)
        _reminders_met(conn, user, pid)
        told_meds_routes.checked(conn, user, pid)
        background.add_task(summary.look, user["clinic"], user["sub"], pid)
        return tablet.history(pid, visit, user, conn)


def day_of(d: dict, zone) -> dt.date:
    return d["decided_at"].astimezone(zone).date()
