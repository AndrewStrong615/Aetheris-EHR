"""The public demo runs the server's own Python in the visitor's browser (Pyodide), so its note maker, its questions and its checks are the real ones.

Nothing of them is written a second time here. The real routes of backend/app are called as plain functions; this file only gives them what a server would:
- stand-ins for the packages a browser page does not need (FastAPI, PostgreSQL, sign-in);
- a database that knows ONE visit: lib/demo.ts (which keeps the made-up clinic in localStorage) sends that visit's rows along with every call, and gets
  back the answer and the rows to store. A question it does not know is an error, never a guess: then the server asks something new, and it belongs in Db.
"""
import collections
import contextlib
import datetime as dt
import decimal
import importlib.abc
import importlib.machinery
import json
import re
import sys
import types
import uuid

# ---------- packages that are not here ----------


class _Anything(type):
    """A class that has every attribute (again such a class) and whose calls lead nowhere: enough to be imported, named in a signature and caught."""
    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        made = _Anything(name, (Exception,), {"__init__": lambda self, *a, **k: None, "__call__": lambda self, *a, **k: a[0] if len(a) == 1 and callable(a[0]) and not k else self,
                                              "__getattr__": lambda self, n: _nothing(n)})
        setattr(cls, name, made)
        return made


def _nothing(name):
    if name.startswith("__"):
        raise AttributeError(name)
    return getattr(_Anything("missing", (), {}), name)()


class _Missing(types.ModuleType):
    __path__ = []

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        value = getattr(_Anything("missing", (), {}), name)
        setattr(self, name, value)
        return value


PACKED = {"app", "pydantic", "pydantic_core", "annotated_types", "typing_inspection", "typing_extensions", *(n.partition(".")[0] for n in sys.modules)}   # and what Pyodide itself has loaded


class _Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Asked first: whatever is no part of Python and is not packed with the demo becomes a stand-in, also where the real package is installed (tests)."""
    def find_spec(self, name, path, target=None):
        top = name.partition(".")[0]
        if top not in PACKED and top not in sys.stdlib_module_names and not top.startswith("_"):
            return importlib.machinery.ModuleSpec(name, self, is_package=True)

    def create_module(self, spec):
        return _Missing(spec.name)

    def exec_module(self, module):
        pass


class HTTPException(Exception):
    def __init__(self, status_code, detail=None, headers=None):
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


class _Routes:
    """FastAPI() and APIRouter(): a route stays the plain function it is."""
    def __init__(self, *a, **k):
        pass

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: lambda f: f


def _plain(x):
    return json.loads(json.dumps(x, default=lambda o: float(o) if isinstance(o, decimal.Decimal) else o.model_dump(mode="json") if hasattr(o, "model_dump") else o.isoformat() if hasattr(o, "isoformat") else str(o)))


def _stand_ins():
    sys.meta_path.insert(0, _Finder())
    fastapi, encoders, jsonb = _Missing("fastapi"), types.ModuleType("fastapi.encoders"), types.ModuleType("psycopg.types.json")
    fastapi.HTTPException, fastapi.FastAPI, fastapi.APIRouter, fastapi.Depends = HTTPException, _Routes, _Routes, lambda *a, **k: None
    encoders.jsonable_encoder, jsonb.Jsonb = _plain, lambda x: x
    sys.modules.update({"fastapi": fastapi, "fastapi.encoders": encoders, "psycopg.types.json": jsonb})


_stand_ins()

from pydantic import TypeAdapter, ValidationError  # noqa: E402

from app import additions, ask_all, assistant_kept, audit, calls, cds, charges, checkin_answers, coding, consent_forms, consents, contact_lens_routes, corrections, db, diagnosis_search, drug_check, estimates, feedback, get_ready, glance, glasses_shop, glasses_shop_routes, hours, imaging, join_charts, lens_plan, lens_plan_routes, letters, listen, look_up, main, med_list, missing_tests, next_time, online_booking, own_plan_routes as own_plans, papers, payment_plans, physician_drafts, portal_messages, problem_list, recap, said_risks, same_again, scan_reads, scribe, signing, spoken_words, surgery_day_routes, surgery_routes, tablet, told_meds, told_meds_routes, unchanged, urgent, usual, wrong_chart  # noqa: E402

# ---------- a patient books for themselves (online_booking.py): the rules over the facts that lib/demo_online.ts gathers ----------

def _online(conn, e, b, u):
    f, at, on = b["facts"], lambda s: s and dt.datetime.fromisoformat(s), lambda s: s and dt.date.fromisoformat(s)
    now = at(f["now"])
    known = {"hours": hours.USUAL, "types": {**hours.TYPES, **f["types"]}, "closures": [{**c, "provider": None, "from_day": on(c["from_day"]), "to_day": on(c["to_day"])} for c in f["closures"]]}
    f = {**f, "now": now, "known": {**known, "holidays": hours.offered(known, now.date())}, "mixed": False, "treated_on": on(f["treated_on"]), "injected_on": on(f["injected_on"]), "visits": [{**v, "at": at(v["at"]), "was": at(v["was"])} for v in f["visits"]],
         "recalls": [{**r, "due_on": on(r["due_on"]), "late_after": on(r["late_after"]), "last": at(r["last"]), "was": at(r["was"])} for r in f["recalls"]], "busy": [(who, at(t), n) for who, t, n in f["busy"]],
         "operations": {(who, on(d)) for who, d in f["operations"]}, "freed": [(who, at(t)) for who, t in f["freed"]]}
    if b["ask"] == "offer":
        return online_booking.offer(f)
    if b["ask"] == "times":
        return online_booking.times(f, b["what"], on(b["start"]))
    any_, p = online_booking.plan(f, b["what"]), b["at"] and online_booking.slot(f, b["what"], at(b["at"]), b["provider"])
    r = p and p["recall"]
    was = r and not r["ordered"] and (r["was"] or r["last"] or at(b["at"]))
    return {"any": bool(any_), "stays": bool(any_ and any_["visit"] and online_booking.stays(f, any_["visit"])), "kind": p["kind"] if p else None, "recall": r and str(r["id"]) or None, "was": was.isoformat() if was else None, "moves": r["moves"] if r else 0}


# ---------- "How was your visit?" and notices (feedback.py): what an answer means, and what to read once more ----------


def _feedback(conn, e, b, u):
    if b["ask"] == "look":
        feedback.no_price(b["kind"], b["words"])
        return feedback.look_again(b["kind"], b["words"])
    n = min(((dt.date.fromisoformat(b["today"]) - dt.date.fromisoformat(d)).days for d in b["treated"]), default=None)
    return feedback.weigh(b["s"], b["told"], b["rating"], b["worse"], feedback._trim(b["words"]), f"treated {calls._ago(n)}" if n is not None and 0 <= n <= calls.AFTER_TREATMENT else None, {"demo", "provider"})


# ---------- the patient's own page: messages and the bill (portal_messages.py) ----------


def _message(conn, e, b, u):
    """What a message from home says. treated: the days of the treatments on the chart."""
    words, n = TypeAdapter(portal_messages.WORDS).validate_python(b["words"]), min(((dt.date.fromisoformat(b["today"]) - dt.date.fromisoformat(d)).days for d in b["treated"]), default=None)
    lately = f"treated {calls._ago(n)}" if n is not None and 0 <= n <= calls.AFTER_TREATMENT else None
    return {"words": words, "lately": lately, **portal_messages.weigh(words, b["about"], lately, b["asked"])}


def _bill(conn, e, b, u):
    """The statement's own sums over the rows the demo keeps. Nobody prints statements there."""
    f = {"printed": [], "balance": decimal.Decimal(b["balance"]), "address_line": None, "city": None, "state": None, "zip": None, "phone": None, "language": None, "needs_interpreter": None, **b["facts"]}
    return portal_messages.bill_of({**f, "patient_id": "x", "dob": dt.date.fromisoformat(f["dob"])}, {}, dt.date.fromisoformat(b["today"]))


# ---------- the database of one visit ----------


class _Rows(list):
    def fetchone(self):
        return self[0] if self else None

    def fetchall(self):
        return self


class Signable(Exception):
    """/sign reached its first write: nothing it checks is left."""


TASK = dict.fromkeys(("encounter_id", "eye", "due_on", "detail", "resolution", "done_at", "done_by", "call_id", "refill_of", "refill_off", "news")) | {"urgent": False, "cancel_at_pharmacy": False}
USE = dict.fromkeys(("use_kind", "use_words", "use_on", "use_by", "use_encounter"))      # what the patient said about using a listed medicine
NOTHING = types.SimpleNamespace(add_task=lambda *a, **k: None)      # BackgroundTasks: what the server looks at after an answer (is a printed page out of date?), the demo does not
BLANK_FORM = dict.fromkeys(("question_at", "signed_at", "signed_how", "patient_name", "signer", "signer_is", "relation", "interpreter", "ink", "recorded_by", "ended_at", "ended_by", "ended_kind", "ended_why"))
COLUMNS = dict.fromkeys((*scribe.Exam.model_fields, "va_sc_od", "va_sc_os", "va_cc_od", "va_cc_os", "iop_od", "iop_os", "dilation_time", "special_tests"))      # of clinical_findings: a box nobody has filled in is there, and empty


class Db:
    def __init__(self, visit: dict):
        self.moment = dt.datetime.now(dt.timezone.utc)      # as in the server's database: everything of one request happens at one moment
        self.v, self.writes, self.unknown = visit, [], None
        if "medications" in visit:      # a line typed in on the chart belongs to no visit
            visit["medications"] = [{"encounter_id": None, **USE, **m} for m in visit["medications"]]
        for x in [*visit.get("surg", {}).get("lens_plans", ()), *visit.get("surg", {}).get("lens_checks", ())]:      # numbers as the database has them
            x |= {k: decimal.Decimal(str(x[k])).quantize(decimal.Decimal("0.01")) for k in ("power", "cylinder", "target", "backup_power") if x.get(k) is not None}
        for x in visit.get("surg", {}).get("surgery_entries", ()):
            x |= {"day": dt.date.fromisoformat(x["day"]), "entry_id": uuid.UUID(x["entry_id"]), "replaces": uuid.UUID(x["replaces"]) if x.get("replaces") else None}
        if "tasks" in visit:
            visit["tasks"] = [{**TASK, **t} for t in visit["tasks"]]
        self.info = types.SimpleNamespace(timezone=next((x["made_at"].tzinfo for x in visit.get("tablets") or ()), None))      # the browser's own

    def _typed(self):
        """What was typed on the tablet and nobody has looked at yet, newest first."""
        return sorted((t for t in self.v.get("tablets") or () if t["answers"] is not None and not t["reviewed_at"]), key=lambda t: t["made_at"], reverse=True)

    def execute(self, query, args=()):
        q = " ".join(query.split()) if isinstance(query, str) else ""
        v, ai, wd = self.v, self.v.get("ai_draft"), self.v.get("working")
        if not q:                                  # the only query that is put together from parts: the findings, when every check has passed
            raise Signable
        if (rows := self._refills(q, args)) is not None:
            return _Rows(rows)
        if "surg" in v and (rows := self._surgery(q, args)) is not None:
            return _Rows(rows)
        if "consent" in v and (rows := self._consents(q, args)) is not None:
            return _Rows(rows)
        if "lenses" in v and (rows := self._lenses(q, args)) is not None:
            return _Rows(rows)
        if "'own plans '" in q:      # one visitor: nobody saves at the same moment
            return _Rows()
        if " own_plans " in q:
            return _Rows(self._own_plans(q, args))
        if q.startswith("INSERT INTO assistant_kept"):      # "wrong chart" is over at the visit the words went to
            self.writes.append(["assistant_kept", {"encounter_id": str(args[0]), "item": args[1]}])
            return _Rows()
        if q.startswith("SELECT draft_moved("):
            self.writes.append(["moved", {"encounter_id": str(args[0]), "versions": args[2]}])
            return _Rows()
        if q.startswith("INSERT INTO "):
            return _Rows([self._insert(q, args)])
        if q.startswith("UPDATE ") and " tablet_checkins " not in q:
            return _Rows(self._update(q, args))
        if " AS doctor FROM encounters e " in q:      # get_ready._open; its condition names tables that are answered with "none" below
            return _Rows(self._chart(q, args))
        for pattern, rows in (                     # rows as functions: a call without a visit (prices) asks only for what it has
                (r"SELECT e\.\*, .* FROM encounters e JOIN patients p", lambda: [v["other"]["encounter"] if self._other(args) else v["encounter"]]),
                (r"SELECT 1 FROM encounters WHERE encounter_id = %s FOR UPDATE", lambda: [{}]),
                (r"SELECT status FROM encounters", lambda: [v["encounter"]]),
                (r"SELECT \* FROM clinical_findings ", lambda: [v["findings"]] if v.get("findings") else []),
                (r"SELECT (va_sc_od, [\w, ]*) FROM clinical_findings ", lambda: [{k: v["findings"].get(k) for k in q[7:].partition(" FROM")[0].split(", ")}] if v.get("findings") else []),
                (r"SELECT \* FROM medications .* ORDER BY encounter_id IS NOT NULL", lambda: sorted(v["medications"], key=lambda m: m["encounter_id"] is not None)),
                (r"SELECT \* FROM (allergies|medications|problems) .* ORDER BY recorded_at, ", lambda: sorted((x for x in v[m[1]] if "IS DISTINCT FROM 'not using'" not in q or x["use_kind"] != "not using"), key=lambda x: x["recorded_at"])),      # tablet.py
                (r"SELECT \* FROM (allergies|medications|problems) ", lambda: v[m[1]]),
                (r"SELECT t\.\*, t\.done_at IS NULL .* FROM tablet_checkins t ", self._typed),
                (r"SELECT (h\.)?\*.* FROM patient_histories ", lambda: v.get("histories") or []),
                (r"SELECT patient_id, phone, email, .* FROM patients", lambda: [v["whole"]]),
                (r"SELECT 1 FROM patients WHERE patient_id = %s$", lambda: [{"found": 1}]),
                (r"SELECT d\.document_id, .* FROM incoming_documents d ", list),      # no record of another practice comes in here
                (r"SELECT 1 FROM portal_forms ", list),
                (r"SELECT form_id, answers, saved_at, begun_at AS made_at FROM portal_forms ", list),      # answered at home and not checked in yet: lib/demo.ts makes it a check-in
                (r"SELECT status, chief_complaint FROM encounters", lambda: [{"status": t["visit_status"], "chief_complaint": t["visit_reason"]} for t in v["tablets"] if t["encounter_id"] == args[0]]),
                (r"UPDATE tablet_checkins SET closed_at", lambda: []),      # lib/demo.ts does it
                (r"SELECT title, encounter_id FROM tasks .* title = ANY", lambda: [t for t in v["tasks"] if t["status"] == "open" and t["title"] in args[1]]),
                (r"SELECT EXISTS \(SELECT 1 FROM treatments t .* AS treated FROM encounters e", lambda: [{"treated": any(0 <= (v["encounter"]["date_of_service"] - dt.date.fromisoformat(t["on"])).days <= args[0] for t in v["given"])}]),
                (r"SELECT title FROM tasks WHERE patient_id = %s AND status = 'open' AND title = ANY", lambda: [t for t in v["tasks"] if t["status"] == "open" and t["title"] in args[1]]),
                (r"SELECT status, due_on, detail FROM tasks ", lambda: [t for t in v["tasks"] if t["kind"] == "rx" and t["encounter_id"] == args[1] and t["title"] in args[2]]),
                (r"SELECT 1 FROM tasks .* strpos", lambda: [t for t in v["tasks"] if t["kind"] == "rx" and t["title"] == args[1] and args[2] in (t["detail"] or "")
                                                             and t["created_at"] > dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=90)]),
                (r"SELECT version, transcript, content, created_at FROM notes .* kind = 'ai_draft'", lambda: [x for x in [v["other"]["ai_draft"] if self._other(args) else ai] if x]),
                (r"SELECT version, transcript FROM notes .* kind = 'ai_draft' ORDER BY version", lambda: v["drafts"]),
                (r"SELECT transcript, content, created_at FROM notes .* kind = 'ai_draft'", lambda: [ai] if ai else []),
                (r"SELECT coalesce\(max\(version\), 0\) \+ 1 AS v FROM notes", lambda: [{"v": v["last_version"] + 1}]),
                (r"SELECT \* FROM physician_drafts .* request_id = ", lambda: [wd] if wd and str(wd["request_id"]) == str(args[-1]) else []),
                (r"SELECT .* FROM physician_drafts .* ORDER BY revision DESC LIMIT 1", lambda: [wd] if wd else []),
                (r"SELECT coalesce\(max\(revision\), 0\) \+ 1 AS r FROM physician_drafts", lambda: [{"r": max(v.get("last_revision", 0), wd["revision"] if wd else 0) + 1}]),
                (r"SELECT coalesce\(max\(revision\), 0\) AS r FROM physician_drafts d", lambda: [{"r": args[1] - 1 if args[1] - 1 > v.get("moved_revision", 0) else 0}]),
                (r"SELECT full_name FROM users", lambda: [{"full_name": "Dr. Demo Provider"}]),
                (r"SELECT item FROM assistant_kept", lambda: [{"item": i} for i in v["seen"] if i in args[1]]),
                (r"SELECT 1 FROM ambient_sessions ", list),                 # no recorded conversations
                (r"SELECT e\.encounter_id, e\.patient_id, e\.status, e\.chief_complaint, e\.created_at", lambda: v["visits"]),      # wrong_chart.where_to: the physician's others of today
                (r"SELECT table_name, record_id FROM audit_logs", lambda: v["mine"]),
                (r"SELECT p.patient_id, p.first_name, p.last_name FROM encounters e", lambda: [{k: v["other"]["encounter"][k] for k in ("patient_id", "first_name", "last_name")}] if self._other(args) else []),
                (r"SELECT (DISTINCT ON \(\w+\) )?(\w\.)?\w+ AS id, ", lambda: [dict(x) for x in v["done_here"].get(re.search(r" FROM (\w+)", q)[1], ())]),      # wrong_chart._entered, by table; no scans and no target pressures in the demo
                (r"SELECT pgp_sym_decrypt", lambda: [{"w": args[0]}]),
                (r"SELECT .* FROM chart_joins ", list),                      # one patient, one chart
                (r"SELECT first_name, last_name, dob, corrected_at FROM patient_corrections", lambda: v["corrections"]),
                (r"SELECT first_name, last_name, dob FROM patients", lambda: [v["patient"]]),
                (r"SELECT sex FROM patients", lambda: [v["patient"]]),
                (r"SELECT 1 FROM patients .* FOR NO KEY UPDATE", lambda: [{}]),
                (r"SELECT recall_id FROM recalls .* status = 'closed'", lambda: [r for r in v["recalls"] if r["status"] == "closed" and r["recall_id"] in args[-1]] if args else []),
                (r"SELECT revision, instance_id, change, changed_at FROM imaging_revisions", list),      # the pictures of the demo never change
                (r"SELECT 1 FROM imaging_(instances|studies) ", list),       # none of them is on its way, or was changed after it was read
                (r"SELECT encounter_id, patient_id, provider_id, status, date_of_service FROM encounters", lambda: [v["encounter"]]),      # scan_reads.py, and the read itself (main.interpret_imaging)
                (r"SELECT s\.study_id, s\.kind, s\.eye, s\.read_revision FROM imaging_studies", lambda: v["scans"]),
                (r"SELECT DISTINCT ON \(kind\) note_id", lambda: [max((n for n in v["notes"] if n["kind"] == k and "glasses" not in n["content"]), key=lambda n: n["version"]) for k in sorted({n["kind"] for n in v["notes"] if "glasses" not in n["content"]})]),
                (r"SELECT 1 FROM ambient_finalizations ", list),
                (r"SELECT s\.\*, e\.status AS encounter_status FROM imaging_studies s", lambda: v["scans"]),
                (r"SELECT status FROM imaging_instances", lambda: [{"status": "stored"}]),
                (r"SELECT .* FROM spoken_words ", lambda: [w for w in [v.get("words", {}).get(str(args[0]))] if w]),      # words in no note yet: lib/demo.ts keeps them itself, and shows them only to a move
                (r"SELECT .* FROM clinic_prices ", list)):                   # nor prices of its own
            if m := re.match(pattern, q):
                return _Rows(rows())
        if "chart" in v and (rows := self._chart(q, args)) is not None:
            return _Rows(rows)
        self.unknown = LookupError(f"the demo's database does not know: {q[:160]}")      # the assistant answers "nothing" to a fault of its own: call() still hears of this one
        raise self.unknown

    def _other(self, args):
        """A query about the visit the words are moved to."""
        return "other" in self.v and str(args[0]) == self.v["other"]["encounter"]["encounter_id"]

    def transaction(self):
        return contextlib.nullcontext()

    def _chart(self, q, args):
        """What the visit assistant asks (listen.py, recap.py): the earlier visits and everything that ever stood on this patient's chart. A row's `recorded_day` is the clinic's day of `recorded_at`."""
        c, visit, today = self.v["chart"], self.v["encounter"], self.v["today"]
        now, seen = visit["encounter_id"], {x["encounter_id"]: x for x in c["encounters"]}
        of = lambda eid: {**COLUMNS, **(c["findings"].get(eid) or {})}      # noqa: E731
        notes = lambda eid, *kinds: [n for n in c["notes"] if n["encounter_id"] == eid and n["kind"] in kinds]      # noqa: E731
        before = sorted((x for x in c["encounters"] if x["encounter_id"] != now and x["status"] in ("signed", "billed") and x["date_of_service"] <= visit["date_of_service"]), key=lambda x: (x["date_of_service"], x["signed_at"]), reverse=True)
        given = [t for t in c["treatments"] if not t["removed_at"]]

        def added(rows, name):                     # recap._ADDED: put on a list since the last visit, and not by it
            return sorted(({**x, "name": x[name], "eye": x.get("eye"), "day": x["recorded_day"]} for x in rows if x["recorded_at"] > args["signed"] or x["recorded_day"] > args["day"]), key=lambda x: x["recorded_at"], reverse=True)

        def since(rows, key):                      # watching.of: a line that replaced another one goes on from it
            def first(x):
                return min([x["recorded_day"], *(first(y) for y in rows if y["replaced_by"] and str(y["replaced_by"]) == str(x[key]))])
            return [{**x, "since": first(x)} for x in rows if x["status"] == "active"]

        def listed():                              # pressure_change._MEDS, for a visit that is still open
            day = lambda eid, other: seen[eid]["date_of_service"] if eid in seen else other      # noqa: E731
            rows = [{**m, "since": day(m["encounter_id"], m["recorded_day"]), "until": day(m["stopped_encounter"], m["stopped_day"]) if m["status"] == "stopped" and m["stopped_encounter"] != now else None}
                    for m in c["medications"] if not m["mistake"] and m["encounter_id"] != now]
            return sorted(({**m, "until": m["until"] if m["until"] and m["until"] <= args["day"] else None} for m in rows if m["since"] <= args["day"]), key=lambda m: (m["since"], m["recorded_at"]))

        def ahead():                               # before_leaving.lines: a return that is due or booked, except the one this visit came from
            here = {str(a.get("recall_id")) for a in c["appointments"] if a["encounter_id"] == now and a["status"] == "checked-in"}
            return any(r["status"] in ("due", "scheduled") and str(r["recall_id"]) not in here for r in c["recalls"]) or any(a["status"] == "scheduled" and a["starts_day"] >= visit["date_of_service"] for a in c["appointments"])

        for pattern, rows in (
                (r"SELECT 1 FROM encounters WHERE patient_id = %s AND encounter_id <> %s AND status IN", lambda: [x for x in c["encounters"] if x["encounter_id"] != now and x["status"] in ("queued", "in-progress") and args[3] <= x["date_of_service"] <= args[2]]),
                (r"SELECT encounter_id, date_of_service, created_at, signed_at(, provider_id)? FROM encounters", lambda: before[:1]),
                (r"SELECT e\.encounter_id, e\.date_of_service AS on, u\.full_name AS doctor", lambda: [{**x, "on": x["date_of_service"], "doctor": "Dr. Demo Provider"} for x in sorted(c["encounters"], key=lambda x: (x["date_of_service"], x["encounter_id"]))      # get_ready._open
                                                                                                       if x["encounter_id"] != now and x["status"] in ("queued", "in-progress") and x["encounter_id"] not in self.v["gone"]]),
                (r"SELECT med_id, name, eye, stopped_at::date AS day", lambda: sorted(({**m, "day": m["stopped_day"]} for m in c["medications"] if m["status"] == "stopped" and not m["mistake"] and not m["replaced_by"] and not m["stopped_encounter"] and (m["stopped_at"] > args[1] or m["stopped_day"] > args[2])), key=lambda m: m["stopped_at"], reverse=True)),
                (r"SELECT encounter_id, date_of_service AS on, signed_at::date AS signed", lambda: sorted(({**x, "on": x["date_of_service"], "signed": x["signed_day"]} for x in before if x["date_of_service"] < args[1] and x["signed_at"] > args[2]), key=lambda x: x["signed_at"], reverse=True)),
                (r"SELECT n\.note_id, n\.content, n\.created_at::date AS day", lambda: sorted(({**n, "day": n["created_day"], "on": x["date_of_service"]} for x in before for n in notes(x["encounter_id"], "amendment") if n["created_at"] > args[1]), key=lambda n: n["created_at"], reverse=True)),
                (r"SELECT x\.allergy_id, x\.substance, x\.removed_at::date", lambda: sorted(({**a, "day": a["removed_day"], "removed_reason": a.get("removed_reason")} for a in c["allergies_off"] if a.get("removed_at") and (a["removed_at"] > args[1] or a["removed_day"] > args[2]) and a["substance"].lower() not in {y["substance"].lower() for y in c["allergies"]}), key=lambda a: a["removed_at"], reverse=True)),
                (r"SELECT problem_id, description, eye, ended_at::date", lambda: sorted(({**p, "day": p["ended_day"], "ended_reason": p.get("ended_reason")} for p in c["problems"] if p["status"] in ("resolved", "mistake") and not p["replaced_by"] and p.get("ended_at") and (p["ended_at"] > args[1] or p["ended_day"] > args[2])), key=lambda p: p["ended_at"], reverse=True)),
                (r"SELECT med_id, name, eye, use_kind", lambda: sorted((m for m in c["medications"] if m["status"] == "active" and m.get("use_kind") and m["use_on"] > args[1]), key=lambda m: m["use_on"], reverse=True)),
                (r"SELECT t\.task_id, t\.kind, t\.title, t\.eye", lambda: sorted(({**t, "urgent": bool(t.get("urgent")), "made": min(d for d in (t["created_day"], (seen.get(t["encounter_id"]) or {}).get("date_of_service")) if d)} for t in c["tasks"] if t["status"] == "open" and (t["kind"] in ("order", "referral", "rx", "clinical") or t["role"] == "provider")),
                                                                                 key=lambda t: (not t["urgent"], t["role"] != "provider", t["created_at"], str(t["task_id"])))),
                (r"SELECT e\.encounter_id, e\.date_of_service, f\.lids_od", lambda: [{**of(x["encounter_id"]), **x} for x in before][:args[-1]]),
                (r"SELECT e\.encounter_id, e\.date_of_service, f\.iop_od, f\.iop_os, EXISTS", lambda: [{**of(x["encounter_id"]), **x, "amended": any("glasses" not in n["content"] for n in notes(x["encounter_id"], "amendment"))} for x in before][:30]),
                (r"SELECT iop_od, iop_os FROM clinical_findings", lambda: [of(now)]),
                (r"SELECT f\.\*, v\.encounter_id, v\.date_of_service AS on", lambda: [{**of(x["encounter_id"]), **x, "on": x["date_of_service"], "words": "\n".join(n["transcript"] or "" for n in notes(x["encounter_id"], "ai_draft")) if x["status"] not in ("signed", "billed") else None}
                                                                                     for x in sorted(c["encounters"], key=lambda x: x["date_of_service"], reverse=True) if x["status"] != "cancelled"]),
                (r"SELECT e\.encounter_id, e\.chief_complaint, .*EXISTS .* patient_calls", lambda: [] if notes(now, "ai_draft") else [      # urgent._WORDS without calls: the demo takes none
                    {"encounter_id": now, "chief_complaint": visit["chief_complaint"], "typed": [t["answers"]["reason"] for t in self._typed() if t["encounter_id"] == now and t["answers"].get("reason")], "call_id": None, "treated": any(0 <= (visit["date_of_service"] - t["done_on"]).days <= args["lately"] for t in given)}]),
                (r"SELECT .* FROM patient_calls ", list),
                (r"SELECT s\.study_id, s\.kind, s\.description, s\.interpretation", lambda: [{**s, "on": s["study_at"].date(), "filed": s["date_of_service"] or s["created_at"].date(), "stored": True, "had": True, "coming": False} for s in c["imaging"]]),      # watching.of
                (r"SELECT s\.study_id, s\.kind, s\.eye, s\.description, coalesce", lambda: sorted(({**s, "on": s["study_at"].date(), "title": None, "outdated": False} for s in c["imaging"]      # before_leaving._unread
                                                                                              if s["read_revision"] is None and (not s["encounter_id"] or s["encounter_status"] in ("signed", "billed") or args[1] and s["encounter_status"] in ("queued", "in-progress"))), key=lambda s: s["created_at"], reverse=True)),
                (r"SELECT .* FROM iop_targets ", list),          # and no target pressures in the demo
                (r"SELECT note_id, encounter_id, kind, content FROM notes", lambda: [n for n in c["notes"] if n["encounter_id"] in args[0] and n["kind"] != "ai_draft"]),
                (r"SELECT .* FROM (lens_plans|surgeries) ", list),       # whoever needs them brings them along (_surgery)
                (r"SELECT n\.note_id, n\.encounter_id, n\.kind, n\.content, n\.transcript", lambda: [{**n, "written": n["created_day"], "on": x["date_of_service"]} for x in before for n in notes(x["encounter_id"], "signed", "amendment")]),
                (r"SELECT c\.claim_id, c\.encounter_id, c\.cpt_codes, c\.frequency_code, c\.clearinghouse_status FROM billing_claims", lambda: [x for x in c["claims"] if not x.get("superseded_at")]),
                (r"SELECT treatment_id, code, name, eye, drug, done_on FROM treatments", lambda: sorted(given, key=lambda t: (t["done_on"], str(t["treatment_id"])))),
                (r"SELECT treatment_id, name, note, coalesce\(done_on", lambda: [{**t, "on": t["done_on"] or t["recorded_day"]} for t in given]),
                (r"SELECT \* FROM treatments ", lambda: sorted((t for t in given if t["eye"] in (args[1], "NA") and t["encounter_id"] != now and min(args[2], args[3] - dt.timedelta(days=args[4])) <= t["done_on"] <= args[5]), key=lambda t: t["done_on"])),
                (r"SELECT problem_id, code, description, eye, recorded_at::date AS on FROM problems", lambda: sorted(({**p, "on": p["recorded_day"]} for p in sorted(c["problems"], key=lambda p: str(p["problem_id"])) if p["status"] != "mistake"), key=lambda p: p["recorded_at"], reverse=True)),
                (r"SELECT code FROM problems", lambda: [p for p in c["problems"] if p["status"] == "active" and p["code"]]),
                (r"WITH RECURSIVE c AS .* FROM medications ", lambda: since(c["medications"], "med_id")),
                (r"WITH RECURSIVE c AS .* FROM problems ", lambda: since(c["problems"], "problem_id")),
                (r"SELECT x\.allergy_id", lambda: added(c["allergies"], "substance")),
                (r"SELECT x\.problem_id", lambda: added([p for p in c["problems"] if p["status"] == "active" and not p["encounter_id"]], "description")),
                (r"SELECT x\.med_id", lambda: added([m for m in c["medications"] if m["status"] == "active" and not m["encounter_id"]], "name")),
                (r"SELECT med_id, name, eye, stopped_reason, stopped_at::date AS on FROM medications", lambda: sorted(({**m, "on": m["stopped_day"]} for m in c["medications"] if m["status"] == "stopped" and not m["mistake"] and m["stopped_reason"] and m["stopped_encounter"] != now), key=lambda m: m["stopped_at"], reverse=True)),
                (r"SELECT m\.\*, coalesce\(v\.date_of_service", listed),
                (r"SELECT appointment_id, starts_at::date AS day, status FROM appointments", lambda: sorted(({**a, "day": a["starts_day"]} for a in c["appointments"] if a["status"] in ("no-show", "left") and args[1] < a["starts_day"] and (a["starts_day"] < args[2] or args[3] and a["starts_day"] == args[4] and str(a["encounter_id"]) != str(args[5]))), key=lambda a: a["starts_at"])),
                (r"SELECT appointment_id, reason, starts_at::date AS on FROM appointments", lambda: [{**a, "on": a["starts_day"]} for a in c["appointments"] if a["reason"] and a["status"] in ("scheduled", "checked-in")]),
                (r"SELECT EXISTS \(SELECT 1 FROM recalls", lambda: [{"yes": ahead()}]),
                (r"SELECT task_id, (?:kind, )?title, detail, resolution, status", lambda: [{**t, "done": t["done_day"], "made": t["created_day"]} for t in c["tasks"]])):
            if re.match(pattern, q):
                return rows()

    def _surgery(self, q, args):
        """Operations and lens plans (surgery_routes.py, lens_plan_routes.py): their tables for the whole demo, and the recalls, tasks and treatments they touch. None: a question about something else."""
        s, by = self.v["surg"], lambda k, t="surgeries": [x for x in self.v["surg"][t] if str(x["patient_id"]) == str(k)]
        key = {"surgeries": "surgery_id", "surgery_entries": "entry_id", "operative_notes": "op_note_id", "lens_plans": "plan_id", "lens_checks": "check_id", "recalls": "recall_id", "tasks": "task_id", "treatments": "treatment_id"}
        name, person = lambda u: s["users"].get(str(u)), lambda x: s["people"][str(x["patient_id"])]
        same = lambda a, b: str(a) == str(b)      # noqa: E731
        new_first = lambda rows, k: sorted(rows, key=lambda x: x[k], reverse=True)      # noqa: E731
        told = lambda x: {**x, "surgeon_name": name(x["surgeon"]), "surgeon_gone": False, "changed_by_name": name(x["changed_by"])}      # noqa: E731
        notes = lambda x: new_first([n for n in s["operative_notes"] if same(n["surgery_id"], x)], "version")      # noqa: E731

        def put(table, row):
            at = key[table]
            s[table] = [*(x for x in s[table] if not same(x[at], row[at])), row]
            self.writes.append([table, row])
            return row

        def change(table, those, **new):
            return [put(table, {**x, **new}) for x in those]

        if m := re.match(r"INSERT INTO (\w+) \(([\w, ]*)\) VALUES \((.*?)\)(?: RETURNING .*)?$", q):
            table, cols, values = m.groups()
            if table not in key:
                return None
            left = iter(args)
            row = {c: next(left) if x == "%s" else None if x == "current_clinic()" else x == "true" if x in ("true", "false") else x.strip("'") for c, x in zip(cols.split(", "), values.split(", "), strict=True)}
            row.pop("clinic_id", None)
            me = self.v["user"]
            blank = {"surgery_entries": {"recorded_at": self.moment, "recorded_by": me}, "surgeries": {"planned_on": None, "place": None, "anesthesia": None, "anesthetist": None, "status": "planned", "off_reason": None, "rev": 1, "created_at": self.moment, "created_by": me, "changed_at": self.moment, "changed_by": me},
                     "operative_notes": {"withdrawn": False, "signed_at": self.moment, "signed_by": me}, "lens_plans": {"set_at": self.moment, "set_by": me}, "lens_checks": {"checked_at": self.moment, "checked_by": me},
                     "recalls": {"status": "due", "created_at": self.moment}, "tasks": {**TASK, "status": "open", "created_at": self.moment}, "treatments": {"code": None, "drug": None, "lot": None, "note": None, "encounter_id": None, "removed_at": None, "recorded_at": self.moment, "recorded_by_name": name(me)}}.get(table, {})
            return [put(table, {key[table]: uuid.uuid4() if table == "surgery_entries" else str(uuid.uuid4()), **blank, **row})]
        if m := re.match(r"UPDATE surgeries SET (.*), rev = rev \+ 1, changed_by = %\(by\)s, changed_at = now\(\) WHERE surgery_id = %\(id\)s", q):
            return [told(x) for x in change("surgeries", [x for x in s["surgeries"] if same(x["surgery_id"], args["id"])], **{k: args[k] for k in re.findall(r"(\w+) = %", m[1])}, changed_by=args["by"], changed_at=self.moment, rev=next(x for x in s["surgeries"] if same(x["surgery_id"], args["id"]))["rev"] + 1)]
        mine = lambda *status: [r for r in s["recalls"] if same(r.get("surgery_id"), args[0]) and r["status"] in status]      # noqa: E731
        one = lambda table, x: [r for r in s[table] if same(r[key[table]], x)]      # noqa: E731
        ended = lambda how, why: {"status": how, "done_at": self.moment, "done_by": args[0], "resolution": why}      # noqa: E731
        booked = lambda r: next((a["starts_at"] for a in new_first(s["appointments"], "starts_at") if same(a.get("recall_id"), r["recall_id"]) and a["status"] in ("scheduled", "checked-in")), None)      # noqa: E731
        day = lambda x: x and x.astimezone(self.info.timezone).date()      # noqa: E731
        signed = lambda: [(n, x) for n in new_first(s["operative_notes"], "signed_at") for x in one("surgeries", n["surgery_id"]) if n is notes(n["surgery_id"])[0] and same(n["signed_by"], args[0])      # surgery_routes.MINE      # noqa: E731
                          and x["status"] == "done" and not n["withdrawn"] and n["content"]["no_complications"] and x["kind"] != "other"]
        face = ("first_name", "last_name", "dob", "phone", "language", "needs_interpreter")
        entries = lambda those: [{**x, "by": name(x["recorded_by"])} for x in sorted(those, key=lambda x: (x["recorded_at"], str(x["entry_id"])))]      # noqa: E731

        def here(x):      # the day of an operation (surgery_day_routes.on_the_list): came, and was not written down as gone home after that
            rows = [e for e in s["surgery_entries"] if same(e["surgery_id"], x["surgery_id"])]
            return [e for e in rows if x["planned_on"] and x["planned_on"] - dt.timedelta(days=1) <= e["day"] <= x["planned_on"] and e["part"] == "arrival" and not e["replaces"]
                    and not any(h["part"] == "home" and h["day"] == e["day"] and h["recorded_at"] > e["recorded_at"] and not h["withdrawn"] and not any(w["replaces"] == h["entry_id"] for w in rows) for h in rows)]
        for pattern, rows in (
                (r"SELECT surgery_center FROM clinics", lambda: [{"surgery_center": s["center"]}]),
                (r"SELECT x\.\*, u\.full_name AS by FROM surgery_entries x .* WHERE x\.surgery_id = ANY", lambda: entries(x for x in s["surgery_entries"] if str(x["surgery_id"]) in {str(i) for i in args[0]})),
                (r"SELECT x\.\*, u\.full_name AS by FROM surgery_entries x .* WHERE x\.patient_id", lambda: entries(by(args[0], "surgery_entries"))),
                (r"SELECT s\.\*, \(SELECT full_name FROM users a", lambda: [{**told(x), "anesthetist_name": name(x.get("anesthetist"))} for x in one("surgeries", args[0])]),
                (r"SELECT s\.\*, p\.first_name, .* WHERE %s AND s\.planned_on = current_date", lambda: sorted(({**told(x), **{k: person(x).get(k) for k in face}} for x in s["surgeries"] if args[0] and x["planned_on"] == self.v["today"] and x["status"] != "off" or here(x)),
                                                                                                         key=lambda x: (x["planned_on"] or dt.date.max, x["created_at"], x["eye"], str(x["surgery_id"])))),
                (r"SELECT 1 FROM surgeries o JOIN patients p", lambda: [{} for x in s["surgeries"] for me in [s["people"][str(args[0])]] if x["planned_on"] == args[1] and x["status"] != "off" and not same(x["patient_id"], args[0])
                                                                        and (person(x)["last_name"].lower() == me["last_name"].lower() or person(x)["dob"] == me["dob"])][:1]),
                (r"SELECT s\.\*, p\.first_name, .* WHERE s\.status = 'planned'", lambda: sorted(({**told(x), **{k: person(x).get(k) for k in face}} for x in s["surgeries"] if x["status"] == "planned"),
                                                                                                    key=lambda x: (x["planned_on"] is not None, x["planned_on"] or dt.date.min, x["created_at"], x["eye"], str(x["surgery_id"])))),
                (r"SELECT s\.\*, u\.full_name AS surgeon_name", lambda: sorted(sorted(map(told, by(args[0])), key=lambda x: x["eye"]), key=lambda x: x["created_at"], reverse=" DESC" in q)),
                (r"SELECT n\.\*, u\.full_name AS by FROM operative_notes", lambda: [{**n, "by": name(n["signed_by"])} for n in new_first(by(args[0], "operative_notes"), "version")]),
                (r"SELECT r\.recall_id, r\.surgery_id", lambda: sorted(({**{k: r.get(k) for k in ("recall_id", "surgery_id", "after_days", "due_on", "status", "fulfilled_by_encounter")}, "also": surgery_routes.ALSO in r["reason"], "starts_at": booked(r), "booked": day(booked(r)), "seen_on": s["seen"].get(str(r.get("fulfilled_by_encounter")))} for r in s["recalls"] if str(r.get("surgery_id")) in {str(x) for x in args[0]}), key=lambda r: (r["due_on"], r["after_days"]))),
                (r"SELECT r\.recall_id, r\.due_on, r\.status, r\.reason", lambda: sorted(({**r, "booked": day(booked(r)), "operated": next((x["planned_on"] for x in one("surgeries", r["surgery_id"]) if x["status"] != "off"), None)} for r in by(args[0], "recalls") if r.get("surgery_id") and r["status"] in ("due", "scheduled")), key=lambda r: r["due_on"])),
                (r"SELECT c\.\*, (c\.checked_at::date AS day, )?u\.full_name AS by FROM lens_checks", lambda: [{**c, "day": day(c["checked_at"]), "by": name(c["checked_by"])} for c in new_first(by(args[0], "lens_checks"), "checked_at") if c["plan_id"] or "IS NOT NULL" not in q]),
                (r"SELECT p\.\*, u\.full_name AS by FROM lens_plans", lambda: [{**x, "by": name(x["set_by"])} for x in new_first(by(args[0], "lens_plans"), "set_at")]),
                (r"SELECT DISTINCT model FROM lens_plans", lambda: [{"model": m} for m in {x[k] for x in s["lens_plans"] for k in ("model", "backup_model")} if m]),
                (r"SELECT model FROM lens_plans", lambda: [{"model": m} for m, _ in sorted(collections.Counter(x["model"] for x in s["lens_plans"] if x["model"]).items(), key=lambda x: (-x[1], x[0]))]),
                (r"SELECT (\w+_id, )?(title|name), eye FROM tasks|SELECT task_id, title, eye FROM tasks|SELECT \* FROM tasks WHERE patient_id = %s AND status = 'open' AND kind IN", lambda: sorted((t for t in by(args[0], "tasks") if t["status"] == "open" and t["kind"] in ("order", "referral")), key=lambda t: t["created_at"], reverse=" DESC" in q)),
                (r"SELECT surgery_id, name, eye FROM surgeries", lambda: [x for x in new_first(by(args[0]), "created_at") if x["status"] == "planned" and not x["task_id"]]),
                (r"SELECT t\.\*, u\.full_name AS recorded_by_name", lambda: [{"va": None, "iop": None, "removed_by_name": None, **t} for t in sorted(by(args[0], "treatments"), key=lambda t: (t["done_on"], t["recorded_at"]), reverse=True) if not t.get("removed_at")]),
                (r"SELECT e\.encounter_id, e\.date_of_service AS on, f\.lens_od", lambda: [{**x, "on": x["date_of_service"]} for x in by(args[0], "exams") if x["lens_od"] is not None or x["lens_os"] is not None][:5]),
                (r"SELECT e\.encounter_id, e\.date_of_service AS on, u\.full_name AS by, concat_ws", lambda: [{**x, "on": x["date_of_service"], "by": name(x["provider_id"])} for x in by(args[0], "exams")[:30]]),
                (r"SELECT note_id, encounter_id, content->>'text' AS text FROM notes", lambda: [n for n in s["amended"] if n["encounter_id"] in args[0]]),
                (r"SELECT problem_id FROM problems .* '\^H2", lambda: [p for p in self.v["problems"] if re.match(r"H2[568]", p.get("code") or "") or "cataract" in p["description"].lower() and not (p.get("code") or "").startswith("Z")]),
                (r"SELECT .* FROM patients WHERE patient_id = %s", lambda: [{k: s["people"][str(args[0])].get(k) for k in re.match(r"SELECT (.*?) FROM", q)[1].split(", ")}] if str(args[0]) in s["people"] else []),
                (r"SELECT place FROM surgeries", lambda: [{"place": x} for x, _ in sorted(collections.Counter(x["place"] for x in s["surgeries"] if x["place"]).items(), key=lambda x: (-x[1], x[0]))]),
                (r"SELECT user_id, full_name FROM users", lambda: s["physicians"]),
                (r"SELECT full_name FROM users", lambda: [{"full_name": name(args[0])}]),
                (r"SELECT 1 FROM users", lambda: [{} for u in s["physicians"] if same(args[0], u["user_id"])]),
                (r"SELECT DISTINCT s\.kind", lambda: [{"kind": k} for k in sorted({x["kind"] for _, x in signed()})]),
                (r"SELECT n\.op_note_id, n\.patient_id, n\.content->>'description'", lambda: [{"who": {"first": person(n)["first_name"], "last": person(n)["last_name"], "dob": str(person(n)["dob"])}, "op_note_id": n["op_note_id"], "text": n["content"]["description"], "day": n["content"]["day"]} for n, x in signed() if x["kind"] == args[1]]),
                (r"SELECT DISTINCT n\.content->>'day'", lambda: [{"day": n["content"]["day"]} for x in by(args[0]) if x["status"] == "done" and not same(x["surgery_id"], args[1]) for n in notes(x["surgery_id"]) if not n["withdrawn"]]),
                (r"SELECT \* FROM operative_notes WHERE surgery_id", lambda: notes(args[0])[:1]),
                (r"SELECT 1 FROM operative_notes WHERE surgery_id", lambda: notes(args[0])[:1]),
                (r"SELECT treatment_id FROM treatments", lambda: [t for t in by(args[0], "treatments") if same(t["done_on"], args[1]) and t["eye"] == args[2] and not t.get("removed_at") and (t["code"] in args[3] or t["name"].lower() == args[4].lower())]),
                (r"SELECT 1 FROM encounters WHERE encounter_id = %s AND patient_id", lambda: [{}] if str(args[0]) in s["visits"].get(str(args[1]), ()) else []),
                (r"SELECT 1 FROM surgeries WHERE patient_id = %s AND eye", lambda: [x for x in by(args[0]) if x["eye"] == args[1] and x["kind"] == args[2] and x["name"].lower() == args[3].lower() and x["status"] == "planned"]),
                (r"SELECT \* FROM surgeries WHERE patient_id = %s AND kind", lambda: [x for x in by(args[0]) if x["kind"] == args[1] and x["status"] == "planned"]),
                (r"SELECT 1 FROM surgeries WHERE patient_id = %s AND status = 'planned' AND cardinality", lambda: [x for x in by(args[0]) if x["status"] == "planned" and x["after_days"]]),
                (r"SELECT (1|eye) FROM surgeries WHERE task_id = %s AND status = '(\w+)'", lambda: [x for x in s["surgeries"] if same(x["task_id"], args[0]) and x["status"] == ("planned" if "'planned'" in q else "done")]),
                (r"SELECT (\*|patient_id) FROM surgeries WHERE surgery_id", lambda: one("surgeries", args[0])),
                (r"UPDATE surgeries SET wanted_by = %s", lambda: change("surgeries", one("surgeries", args[2]), wanted_by=args[0], rev=one("surgeries", args[2])[0]["rev"] + 1, changed_by=args[1], changed_at=self.moment)),
                (r"SELECT \* FROM tasks WHERE patient_id = %s AND status = 'open' AND starts_with", lambda: sorted((t for t in by(args[0], "tasks") if t["status"] == "open" and t["title"].startswith(args[1])), key=lambda t: t["created_at"])),
                (r"SELECT m\.\*, m\.stopped_at::date AS stopped_on FROM medications m", lambda: [{**m, "stopped_on": day(m["stopped_at"])} for m in new_first(s["stopped"], "stopped_at") if same(m["patient_id"], args[0])]),
                (r"SELECT 1 FROM recalls WHERE patient_id", lambda: [x for x in [*(r for r in by(args["p"], "recalls") if r["status"] in ("due", "scheduled")), *(a for a in by(args["p"], "appointments") if a["status"] == "scheduled" and a["starts_at"] > self.moment), *(x for x in by(args["p"]) if x["status"] == "planned")]][:1]),
                (r"SELECT (1|encounter_id) FROM encounters WHERE patient_id = %s AND (status IN .* date_of_service > |date_of_service = )", lambda: [x for x in by(args[0], "exams") if (x["date_of_service"] > args[1] if " > " in q else x["date_of_service"] == args[1])]),
                # a booked visit that became late by a new day is told to the physicians by the server only; here the page's own list shows its day
                (r"SELECT appointment_id FROM appointments WHERE recall_id", list),
                (r"UPDATE tasks t SET status = 'done', .* FROM recalls r", lambda: change("tasks", [t for r in s["recalls"] if str(r["recall_id"]) in {str(x) for x in args[1]} for t in s["tasks"] if same(t["patient_id"], r["patient_id"]) and same(t.get("encounter_id"), r.get("encounter_id")) and t["status"] == "open" and t["title"].startswith(f"{args[2]}{r['due_on']})")], **ended("done", "out of date: that booking has ended"))),
                (r"UPDATE recalls SET surgery_id = NULL", lambda: change("recalls", [r for r in s["recalls"] if str(r["recall_id"]) in {str(x) for x in args[0]}], surgery_id=None, after_days=None)),
                (r"UPDATE recalls r SET status = 'closed'", lambda: change("recalls", [r for r in s["recalls"] if str(r["recall_id"]) in {str(x) for x in args[1]} and r["status"] == "due" and r.get("surgery_id") and args[2] not in r["reason"] for x in one("surgeries", r["surgery_id"])
                                                                                       if x["status"] == "off" or not x["planned_on"] or r["after_days"] not in x["after_days"]], status="closed", closed_reason="the operation was called off or changed, and this visit is not needed", done_at=self.moment, done_by=args[0])),
                (r"UPDATE tasks SET surgery_id", lambda: change("tasks", one("tasks", args[1]), surgery_id=str(args[0]))),
                (r"UPDATE tasks SET status = %s, .* WHERE surgery_id = %s AND starts_with", lambda: change("tasks", [t for t in s["tasks"] if same(t.get("surgery_id"), args[3]) and t["title"].startswith(args[4]) and t["status"] == "open"], status=args[0], done_at=self.moment, done_by=args[1], resolution=args[2])),
                (r"UPDATE recalls SET due_on = %s WHERE recall_id = %s AND due_on <> %s", lambda: change("recalls", [r for r in one("recalls", args[1]) if r["due_on"] != args[0]], due_on=args[0])),
                (r"UPDATE recalls SET due_on = CASE", lambda: [put("recalls", {**r, "due_on": args[0] if r["status"] == "due" else r["due_on"], "reason": (r["reason"] + args[1])[:300]}) for r in one("recalls", args[2])]),
                (r"UPDATE recalls SET status = 'closed'", lambda: change("recalls", one("recalls", args[2]), status="closed", closed_reason=args[0], done_at=self.moment, done_by=args[1])),
                (r"UPDATE tasks SET status = %s, done_at = now\(\), done_by = %s, resolution = %s WHERE task_id", lambda: change("tasks", [t for t in one("tasks", args[3]) if t["status"] == "open"], status=args[0], done_at=self.moment, done_by=args[1], resolution=args[2])),
                (r"UPDATE tasks SET status = 'open'", lambda: change("tasks", [t for t in one("tasks", args[0]) if t["status"] == "done"], status="open", done_at=None, done_by=None, resolution=None)),
                (r"UPDATE treatments SET removed_at = now\(\), removed_by = %s, removed_reason = %s WHERE surgery_id", lambda: change("treatments", [t for t in s["treatments"] if same(t.get("surgery_id"), args[2]) and not t.get("removed_at")], removed_at=self.moment, removed_by=args[0], removed_reason=args[1]))):
            if re.match(pattern, q):
                return rows()
        return None

    def _consents(self, q, args):
        """Consent forms (consents.py): the patient's forms, the clinic's own wordings, and what today's visit is about. A form of the made-up past has no words of its own: then it is our example."""
        c, p = self.v["consent"], {"first_name": None, "last_name": None, "dob": None, **self.v["patient"]}      # Settings asks for no patient
        name = f"{p['first_name']} {p['last_name']}"
        rows = [{**BLANK_FORM, "example": True, **{k: consent_forms.FORMS[r["form"]][k] for k in ("title", "sheet", "statement")}, **r} for r in c["rows"]]
        waits = lambda r: not r["signed_at"] and not r["ended_at"]      # noqa: E731

        def full(r):
            who = lambda k: c["names"].get(r[k])      # noqa: E731
            return {**r, "others_name": False, "signed_on": r["signed_at"].date() if r["signed_at"] else None, "asked_name": who("asked_by"), "recorded_name": who("recorded_by"), "ended_name": who("ended_by"), "name_now": name, "first_name": p["first_name"], "last_name": p["last_name"], "dob": p["dob"], "clinic": "Demo Eye Clinic"}

        def put(row):
            c["rows"] = [*(r for r in c["rows"] if str(r["consent_id"]) != str(row["consent_id"])), row]
            self.writes.append(["consents", row])
            return []

        def change(at, **new):
            return put({**next(r for r in rows if str(r["consent_id"]) == str(at)), **new})

        def insert():
            row = dict(zip(("patient_id", "encounter_id", "form", "eye", "title", "sheet", "statement", "example", "doctor", "asked_by"), args))
            if not any(waits(r) and (r["encounter_id"], r["form"], r["eye"]) == (row["encounter_id"], row["form"], row["eye"]) for r in rows):
                put({**BLANK_FORM, **row, "consent_id": str(uuid.uuid4()), "asked_at": self.moment})
            return []

        def text():
            row = {**dict(zip(("form", "sheet", "statement", "approved_by", "saved_by"), args)), "saved_at": self.moment}
            c["texts"] = [*c["texts"], row]
            self.writes.append(["consent_texts", row])
            return []

        for pattern, run in (
                (r"SELECT consent_forms, tablet_checkin FROM clinics", lambda: [{"consent_forms": c["on"], "tablet_checkin": True}]),
                (r"SELECT DISTINCT ON \(form\) \* FROM consent_texts", lambda: list({t["form"]: t for t in sorted(c["texts"], key=lambda t: t["saved_at"])}.values())),
                (r"SELECT c\.\*, c\.signed_at::date .* WHERE c\.patient_id", lambda: sorted((full(r) for r in rows), key=lambda r: (-r["asked_at"].timestamp(), str(r["consent_id"])))),
                (r"SELECT c\.\*, c\.signed_at::date .* WHERE c\.consent_id", lambda: [full(r) for r in rows if str(r["consent_id"]) == str(args[0])]),
                (r"SELECT code, name, drug, eye, done_on, encounter_id FROM treatments", lambda: sorted(c["treatments"], key=lambda t: t["done_on"], reverse=True)),
                (r"SELECT content FROM notes WHERE encounter_id = %s AND kind IN", lambda: [c["note"]] if c["note"] else []),
                (r"SELECT title, eye FROM tasks WHERE patient_id = %s AND kind = 'order'", lambda: sorted((t for t in self.v["tasks"] if t["kind"] == "order" and t["status"] == "open"), key=lambda t: (t["created_at"], str(t["task_id"])))),
                (r"SELECT reason FROM appointments WHERE encounter_id", lambda: [{"reason": x} for x in c["booked"]]),
                (r"SELECT \* FROM encounters WHERE ", lambda: [self.v["encounter"]] if self.v.get("encounter") else []),
                (r"SELECT 1 FROM encounters WHERE encounter_id = %s FOR SHARE", lambda: [{}]),
                (r"SELECT needs_interpreter FROM patients", lambda: [{"needs_interpreter": c["interpreter"]}]),
                (r"SELECT answers -> 'contact' ->> 'needs_interpreter'", lambda: [] if c["interpreter_said"] is None else [{"said": "true" if c["interpreter_said"] else "false"}]),
                (r"SELECT first_name \|\| ' ' \|\| last_name AS name FROM patients", lambda: [{"name": name}]),
                (r"UPDATE tablet_checkins SET key_until", list),      # lib/demo.ts does it
                (r"SELECT \* FROM consents WHERE encounter_id = %s AND form = ", lambda: [r for r in rows if waits(r) and (r["encounter_id"], r["form"], r["eye"]) == tuple(args)]),
                (r"SELECT \* FROM consents WHERE encounter_id = %s AND patient_id = %s AND signed_at IS NULL", lambda: [r for r in rows if waits(r) and r["encounter_id"] == args[0]]),
                (r"SELECT \* FROM consents WHERE encounter_id = %s AND patient_id = %s FOR UPDATE", lambda: [r for r in rows if r["encounter_id"] == args[0]]),
                (r"SELECT (\*|encounter_id) FROM consents WHERE consent_id", lambda: [r for r in rows if str(r["consent_id"]) == str(args[0])]),
                (r"INSERT INTO consents ", insert),
                (r"INSERT INTO consent_texts ", text),
                (r"UPDATE consents SET ended_at = now\(\), ended_by = %s, ended_kind = 'not needed'", lambda: change(args[1], ended_at=self.moment, ended_by=args[0], ended_kind="not needed")),
                (r"UPDATE consents SET ended_at = now\(\), ended_by = %s, ended_kind = %s", lambda: change(args[3], ended_at=self.moment, ended_by=args[0], ended_kind=args[1], ended_why=args[2])),
                (r"UPDATE consents SET question_at = NULL", lambda: change(args[0], question_at=None)),
                (r"UPDATE consents SET question_at = coalesce", lambda: change(args[0], question_at=self.moment)),
                (r"UPDATE consents SET signed_at = now\(\), signed_how = 'paper'", lambda: change(args[1], signed_at=self.moment, signed_how="paper", question_at=None, recorded_by=args[0], patient_name=name)),
                (r"UPDATE consents SET signed_at = now\(\), signed_how = 'tablet'", lambda: change(args["id"], signed_at=self.moment, signed_how="tablet", signer=name if args["is"] == "patient" else args["signer"], signer_is=args["is"], relation=args["rel"], interpreter=args["int"], ink=args["ink"], patient_name=name))):
            if re.match(pattern, q):
                return run()
        return None

    def _measured(self):
        """urgent._earlier: the signed visits before this one that measured vision, newest first."""
        c, visit = self.v["chart"], self.v["encounter"]
        before = sorted((x for x in c["encounters"] if x["encounter_id"] != visit["encounter_id"] and x["status"] in ("signed", "billed") and x["date_of_service"] <= visit["date_of_service"]), key=lambda x: (x["date_of_service"], x["signed_at"]), reverse=True)
        rows = [{**x, **{k: (c["findings"].get(x["encounter_id"]) or {}).get(k) for k in urgent.MEASURED}, "amended": any(n["encounter_id"] == x["encounter_id"] and n["kind"] == "amendment" and "glasses" not in n["content"] for n in c["notes"])} for x in before]
        return [x for x in rows if any(x[k] is not None for k in urgent.MEASURED if k.startswith("va_"))][:8]

    def _own_plans(self, q, args):
        """The doctor's own plans (own_plan_routes.py)."""
        here = [p for p in self.v["own_plans"] if not p["gone_at"]]
        if q.startswith("SELECT plan_id, name, rows, created_at FROM own_plans WHERE gone_at IS NULL AND"):
            return sorted((p for p in here if args["p"] is None or str(p["plan_id"]) == str(args["p"])), key=lambda p: p["name"].lower())
        if q.startswith("INSERT INTO own_plans (name, rows)"):
            row = {"plan_id": uuid.uuid4(), "name": args[0], "rows": args[1], "created_at": self.moment, "gone_at": None}
            self.v["own_plans"].append(row)
        elif m := re.fullmatch(r"UPDATE own_plans SET (gone_at = now\(\)|name = %s) WHERE plan_id = %s(?: RETURNING plan_id, name)?", q):
            row = next(p for p in here if str(p["plan_id"]) == str(args[-1]))
            row |= {"gone_at": self.moment} if "now()" in m[1] else {"name": args[0]}
        else:
            raise LookupError(f"the demo's database does not know: {q[:160]}")
        self.writes.append(["own_plans", row])
        return [{k: row[k] for k in ("plan_id", "name")}]

    def _refills(self, q, args):
        """The tasks about refills (med_list.py): ordered at a visit, stopped since, what the pharmacy and the patient must hear. No calls in the demo."""
        rx = sorted((t for t in self.v.get("tasks", ()) if t["kind"] == "rx"), key=lambda t: (t["created_at"], t["title"]))
        mine, off = [t for t in rx if t["title"].startswith("Refill")], med_list.AT_PHARMACY
        lately = lambda t, days: (t["done_at"] or dt.datetime.now(dt.timezone.utc)) > dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)      # noqa: E731
        closed = {"status": "cancelled", "done_at": dt.datetime.now(dt.timezone.utc)}

        def news(row):                             # the one task of the front desk; the patient's number stands on the chart
            return self.task(patient_id=row["p"], title=row["t"], kind="call", role="frontdesk", due_on=self.v["today"], urgent=row["u"], detail=f"{row['d']}\nNumber: {self.v['patient'].get('phone') or 'none on the chart'}", news=row["n"])

        for pattern, run in (
                (r"UPDATE tasks SET detail = concat\(detail, %s::text\), due_on .* \(refill_of = %s OR lower\(title\) = lower\(%s\)\)", lambda: self.change([t for t in mine if t["status"] == "open" and (t["refill_of"] == args[2] or t["title"].lower() == args[3].lower()) and not t["refill_off"]], lambda t: {"detail": (t["detail"] or "") + args[0], "due_on": t["due_on"] and min(t["due_on"], self.v["today"])})),
                (r"SELECT to_char\(created_at, 'FMMon FMDD'\) AS day, due_on FROM tasks", lambda: [{"day": f"{t['created_at']:%b} {t['created_at'].day}", "due_on": t.get("due_on")} for t in rx if t["status"] == "open" and t["title"].lower() in [x.lower() for x in args[1:3]]][:1]),
                (r"UPDATE tasks SET refill_of = %s WHERE task_id", lambda: self.change([t for t in rx if t["task_id"] == args[1]], {"refill_of": args[0]})),
                (r"UPDATE tasks SET refill_of = %s WHERE refill_of", lambda: self.change([t for t in rx if t["refill_of"] == args[1]], {"refill_of": args[0]})),
                (r"SELECT title FROM tasks WHERE patient_id = %s AND cancel_at_pharmacy", lambda: [t for t in rx if t["cancel_at_pharmacy"]]),
                (r"SELECT task_id, title FROM tasks WHERE patient_id = %s AND cancel_at_pharmacy", lambda: [t for t in rx if t["cancel_at_pharmacy"]]),
                (r"SELECT \* FROM tasks .* starts_with\(title, 'Refill'\) AND \(refill_of = %s OR title", lambda: [t for t in mine if (t["refill_of"] == args[1] or t["title"] == args[2]) and (t["status"] == "open" or t["status"] == "done" and not t["refill_off"] and lately(t, 90))]),
                (r"UPDATE tasks SET refill_off = %s, cancel_at_pharmacy = %s WHERE task_id = ANY", lambda: self.change([t for t in rx if t["task_id"] in args[2]], {"refill_off": args[0], "cancel_at_pharmacy": args[1]})),
                (r"UPDATE tasks SET refill_off = %s, cancel_at_pharmacy = cancel_at_pharmacy OR", lambda: self.change([t for t in rx if t["refill_of"] and t["refill_off"] in args[3]], lambda t: {"refill_off": args[0], "cancel_at_pharmacy": t["cancel_at_pharmacy"] or t["refill_off"].startswith(off)})),
                (r"UPDATE tasks SET status = 'cancelled', .* refill_off = %s, cancel_at_pharmacy = due_on IS NOT NULL", lambda: self.change([t for t in rx if t["task_id"] == args[3]], lambda t: {**closed, "done_by": args[0], "resolution": args[1], "refill_off": args[2], "cancel_at_pharmacy": bool(t["due_on"])})),
                (r"UPDATE tasks SET cancel_at_pharmacy = false WHERE task_id = ANY", lambda: self.change([t for t in rx if t["task_id"] in args[0]], {"cancel_at_pharmacy": False})),
                (r"UPDATE tasks SET status = 'cancelled', done_at = now\(\), done_by = %s, resolution = 'the refills have changed'", lambda: self.change([t for t in self.v["tasks"] if t["task_id"] in args[1]], {**closed, "done_by": args[0], "resolution": "the refills have changed"})),
                (r"SELECT task_id, news, title, detail FROM tasks", lambda: [t for t in self.v["tasks"] if t["news"] and t["status"] == "open"]),
                (r"SELECT news FROM tasks WHERE status = 'done'", lambda: sorted((t for t in self.v["tasks"] if t["news"] and t["status"] == "done" and set(args[0]) & t["news"].keys()), key=lambda t: t["done_at"])),
                (r"SELECT task_id, call_id, title, status, refill_off", lambda: [{**t, "day": f"{t['created_at']:%b} {t['created_at'].day}"} for t in mine if t["refill_of"] and (lately(t, 14) or t["task_id"] in args[1])]),
                (r"SELECT \*, to_char\(created_at, 'FMMon FMDD, FMHH12:MI AM'\) AS day FROM tasks", lambda: [{**t, "day": f"{t['created_at']:%b} {t['created_at'].day}, {t['created_at'].hour % 12 or 12}:{t['created_at']:%M %p}"} for t in mine if t["refill_of"] and (
                    t["cancel_at_pharmacy"] or t["status"] in ("open", "done") and (not t["refill_off"] or t["refill_off"].startswith(off)) and lately(t, 90))]),
                (r"SELECT \* FROM tasks .*kind = 'rx' .*status = 'open' AND starts_with\(title, %s\)", lambda: [t for t in rx if t["status"] == "open" and t["title"].startswith(args[1])]),
                (r"INSERT INTO tasks .* 'rx', %s, %s, 'technician'", lambda: [self.task(kind="rx", role="technician", **dict(zip(("patient_id", "title", "eye", "detail", "call_id", "refill_of"), args)))]),
                (r"INSERT INTO tasks .* 'call', ", lambda: [news(args)])):
            if re.match(pattern, q):
                return run()
        return None

    def task(self, **row):
        """A task made here and stored by lib/demo.ts as it stands."""
        row = {**TASK, "task_id": str(uuid.uuid4()), "status": "open", "created_at": self.moment, **row}
        self.v["tasks"] = [*self.v["tasks"], row]
        self.writes.append(["tasks", row])
        return row

    def change(self, tasks, new):
        for t in tasks:
            what = new(t) if callable(new) else new
            t |= what
            self.writes.append(["tasks", {"task_id": t["task_id"], **what}])
        return tasks

    def _lenses(self, q, args):
        """Contact lenses (contact_lens_routes.py): the rows, as lib/demo.ts keeps them, with their visits."""
        v, c = self.v, self.v["lenses"]
        rows = lambda: sorted(c["rows"], key=lambda r: r["created_at"], reverse=True)      # noqa: E731
        if q.startswith("INSERT INTO prescriptions "):
            eid, od, os, notes, until, by, reason, withdrawn, final, replacement = args
            row = {"rx_id": uuid.uuid4(), "encounter_id": str(eid), "kind": "contacts", "od": od, "os": os, "notes": notes, "expires_on": until, "written_by": by, "reason": reason, "withdrawn": withdrawn, "final": final, "replacement": replacement,
                   "created_at": self.moment, "note_version": v["last_version"] if v["encounter"]["signed_at"] else None, "pd_mm": None}
            self.writes.append(["prescriptions", row])
            c["rows"] = [*c["rows"], {**row, **{k: v["encounter"][k] for k in ("patient_id", "date_of_service", "signed_at", "provider_id")}, "by": "Dr. Demo Provider"}]
            return []
        if q.startswith("UPDATE tasks SET detail = %s, encounter_id = %s WHERE patient_id"):
            return self.change([t for t in v["tasks"] if t["status"] == "open" and t["title"] == args[3]], {"detail": args[0], "encounter_id": str(args[1])})
        for start, found in (
                ("SELECT r.*, e.date_of_service, e.signed_at, e.provider_id", rows),
                ("SELECT n.encounter_id, n.version FROM notes n JOIN", lambda: c["amended"]),
                ("SELECT * FROM prescriptions WHERE encounter_id", lambda: [r for r in rows() if r["encounter_id"] == str(args[0]) and r["final"] is not None][:1]),
                ("SELECT e.encounter_id, e.patient_id, e.provider_id, e.status, e.date_of_service, e.signed_at FROM encounters e", lambda: [v["encounter"]]),
                ("SELECT refraction_od, refraction_os FROM clinical_findings", lambda: [{**COLUMNS, **v["findings"]}] if v.get("findings") else []),
                ("SELECT e.encounter_id, e.patient_id, e.date_of_service, f.refraction_od", lambda: c["numbers"][:1]),
                ("SELECT patient_id, first_name, last_name, dob FROM patients", lambda: [v["patient"]]),
                ("SELECT name, address_line, city", lambda: [{"name": "Demo Eye Clinic", "address_line": None, "city": None, "state": None, "zip": None, "phone": None}])):
            if q.startswith(start):
                return found()
        return None

    def _insert(self, q, args):
        table, cols, values = re.match(r"INSERT INTO (\w+) \((.*?)\) VALUES \((.*)\)(?: RETURNING .*)?$", q).groups()
        ids = {"notes": "note_id", "physician_drafts": "draft_id", "medications": "med_id"}
        if table not in ids:
            raise LookupError(f"the demo's database does not store: {table}")
        left = iter(args)
        fixed = {"current_clinic()": None, "gen_random_uuid()": uuid.uuid4(), "'ai_draft'": "ai_draft"}
        row = {c: next(left) if x == "%s" else fixed[x] for c, x in zip(cols.split(", "), values.split(", "), strict=True)}
        row |= {"created_at": dt.datetime.now(dt.timezone.utc), ids[table]: uuid.uuid4()} | ({"status": "active", **USE} if table == "medications" else {})
        self.writes.append([table, row])
        if table == "medications":
            self.v["medications"] = [*self.v["medications"], row]
        return row

    def _update(self, q, args):
        """med_list.stop(): a line leaves the list; its prescription nobody has called in is not needed any more, one on hold says so."""
        v = self.v
        if q.startswith("UPDATE imaging_studies SET interpretation"):      # imaging.review has checked it
            self.writes.append(["scans", {"study_id": str(args[3]), "interpretation": args[0], "read_revision": args[4]}])
            return []
        if q.startswith("UPDATE medications SET status = 'stopped'"):
            by, why, visit, new, mistake, med = args
            rows = [m for m in v["medications"] if m["med_id"] == med]
            v["medications"] = [m for m in v["medications"] if m["med_id"] != med]
            table, change = "medications", {"status": "stopped", "stopped_at": dt.datetime.now(dt.timezone.utc), "stopped_by": by, "stopped_reason": why, "stopped_encounter": visit, "replaced_by": new, "mistake": mistake}
        elif q.startswith("UPDATE medications SET encounter_id = %s, source = %s, erx_status = %s, name = %s, sig = %s WHERE med_id"):      # the same line listed twice: the other one takes the prescription
            *new, med = args
            table, rows, change = "medications", [m for m in v["medications"] if m["med_id"] == med], dict(zip(("encounter_id", "source", "erx_status", "name", "sig"), new))
        elif re.match(r"UPDATE tasks SET (status = 'cancelled'|detail = concat_ws).* WHERE patient_id = %s AND encounter_id = %s AND kind = 'rx' AND status = 'open' AND title = ANY", q):
            *said, _, visit, titles = args
            rows = [t for t in v["tasks"] if t["kind"] == "rx" and t["status"] == "open" and t["encounter_id"] == visit and t["title"] in titles and (len(said) == 1) == bool(t["due_on"])]
            v["tasks"] = [t for t in v["tasks"] if t not in rows]
            table, change = "tasks", None if len(said) == 1 else {"status": "cancelled", "done_at": dt.datetime.now(dt.timezone.utc), "done_by": said[0], "resolution": said[1]}
        else:
            raise LookupError(f"the demo's database does not change: {q[:160]}")
        rows = [{**r, **(change or {"detail": f"{r['detail'] or ''}\n{v['today']} NO LONGER WANTED ({args[0]}): do not send it; if the pharmacy has it, cancel it there.".strip()})} for r in rows]
        self.writes += [[table, r] for r in rows]
        return rows


def _typed(x, key=""):
    """JSON knows no dates and no ids; the rows of a database do."""
    if isinstance(x, dict):
        return {k: v if k in ("content", "review_decisions") else _typed(v, k) for k, v in x.items()}
    if isinstance(x, list):
        return [_typed(v, key) for v in x]
    if isinstance(x, str):
        if key.endswith("_at"):
            return dt.datetime.fromisoformat(x)
        if key in ("today", "for_day", "dob", "wanted_by", "date_of_service") or key.endswith(("_on", "_day")):
            return dt.date.fromisoformat(x)
        if key in ("med_id", "recall_id", "refill_of", "rx_id"):
            return uuid.UUID(x)
    return x


# Every name a patient had is masked, as deid.NAMES does it in SQL. No log of who looked, no letters and no glasses prescription: the demo says so.
audit.read, audit.event = lambda conn, table, rows, key: rows, lambda *a, **k: None
imaging.studies = lambda conn, where, params: conn.v["scans"]      # the one that was read
imaging.sweep = lambda conn: None
letters.wanted = lambda *a: []
papers.wanted = lambda *a: []
main._glasses = lambda *a: None
unchanged.history = lambda conn, e, audit: (conn.v["exams"], conn.v["given"], {str(x["on"]) for x in conn.v["exams"]})      # the earlier signed visits, as lib/demo.ts keeps them
same_again.last_visit = lambda conn, e, audit: next((same_again.visit(x["on"], x["provider"], True, x["note"] or {}, x["amended"]) for x in conn.v["exams"]), None)
same_again.ordered = lambda conn, pid: same_again.by_line({**t, "day": f"{t['created_at']:%b} {t['created_at'].day}"} for t in conn.v["tasks"] if t["status"] == "open" and t["kind"] == "rx" and not t["refill_off"] and (t["refill_of"] and t["title"].startswith("Refill") or t["title"].startswith("Prescription not sent")))
# the notes for the next visit, kept by lib/demo.ts; here: said at this visit, counts: open, or ticked off while a visit was open that still is
told_meds_routes.unchecked = lambda conn, pid: told_meds.unchecked(sorted((t for t in conn.v.get("tasks") or () if t["title"] in (told_meds.TASK, told_meds.NOT_DONE)), key=lambda t: t["created_at"]))
next_time.spoken = lambda conn, pid, said_at=None: [_masked(conn, n["words"]) for n in conn.v.get("next_time") or () if n["here" if said_at else "counts"]]
_shown, next_time.shown = next_time.shown, lambda conn, e: conn.v["next_shown"] if "next_shown" in conn.v else _shown(conn, e)      # get_ready.py
urgent._earlier = lambda conn, visits: {visits[0]: conn._measured()}      # get_ready.py asks one visit at a time
join_charts.mixed_up = lambda *a: None                    # one patient, one chart
tablet.live_code = lambda conn, visit: conn.v["consent"]["code"]      # lib/demo.ts keeps the codes
tablet.for_forms = lambda *a: None
lens_plan.charts, surgery_routes.asked, surgery_day_routes.asked = lambda *a: "", lambda conn, pid: conn.v["asked"], lambda conn, pid: conn.v["asked"]
join_charts.others = lambda *a: []
join_charts.look_alikes = lambda *a: []
tablet.of_visits = lambda conn, ids: {t["encounter_id"]: {"contact": t["waits"]} for t in conn.v.get("tablets") or ()}      # worked out when it was typed (_contact)
db.today = lambda conn: conn.v["today"]


def _put_words(conn, visit, words, version):
    """spoken_words.put: lib/demo.ts stores them."""
    row = conn.v["words"][str(visit)] = {"revision": conn.v["words"][str(visit)]["revision"] + 1, "draft_version": version if words else 0, "saved_at": conn.moment, "locked": words or None}
    conn.writes.append(["spoken_words", {"encounter_id": str(visit), "words": words, "draft_version": row["draft_version"]}])


spoken_words.put, spoken_words._key = _put_words, lambda: ""


def _put_away(conn, visit, gone):
    """What was moved to another patient's visit, remembered by lib/demo.ts like the words."""
    conn.v.setdefault("away", {})[str(visit)] = gone
    conn.writes.append(["away", {"encounter_id": str(visit), "away": gone}])


spoken_words.away, spoken_words.put_away = lambda conn, visit: conn.v.get("away", {}).get(str(visit)) or [], _put_away
assistant_kept.reminders = lambda conn, visit: conn.v.get("reminders") or []

contact_lens_routes._task = lambda conn, pid, eid, kind, title, eye, role, detail=None: conn.task(patient_id=pid, encounter_id=eid, kind=kind, title=title, eye=eye, role=role, detail=detail)

# ---------- what lib/demo.ts may ask ----------


class _Response:
    def __init__(self):
        self.headers = {}


def _sign(conn, visit, body, user):
    """Everything /sign checks before it writes, by /sign itself; then what it worked out, for the demo to store."""
    try:
        main.sign(visit, body, None, user, conn)
    except Signable as reached:
        frame = reached.__traceback__
        while frame.tb_frame.f_code is not main.sign.__code__:
            frame = frame.tb_next
        x = frame.tb_frame.f_locals
    b, f, dos = body.billing, body.findings, x["dos"]
    label = med_list.label
    ai = x["ai"].billing
    tasks, pid = [], x["pid"]
    med_list.apply(conn, user, pid, visit, x["med_plan"], x["stopped"], lambda line: main._send_rx(user, line), lambda *t: tasks.append(t))
    tablet._task = lambda conn, pid, eid, kind, title, eye, role, detail=None: tasks.append((kind, title, eye, role, detail))
    tablet.at_end(conn, {**x["e"], "patient_id": pid})
    refill = lambda kind, title, eye, role, detail: conn.task(patient_id=pid, encounter_id=visit, kind=kind, title=title, eye=eye, role=role, detail=detail)["task_id"]      # noqa: E731
    med_list.refill(conn, user, x["e"], "Dr. Demo Provider", x["refills"], same_again.words_for_refills(x["masked"], f), x["despite"], lambda line: main._send_rx(user, line), refill)
    orders, returns, planned = _operations(conn, visit, body, user, x)
    problems, confirmed, on_list = [], [], x["lists"]["problems"]           # as main.sign does with each diagnosis
    for d in b.icd10_codes:
        add, old = problem_list.step(on_list, d.code, d.eye)
        if not add and (known := problem_list.confirms(on_list, d.code, d.eye)):
            confirmed.append(known["problem_id"])
        if add:
            old = [p for p in old if p in x["lists"]["problems"]]
            problems.append({"code": d.code, "description": d.description, "eye": d.eye, "replaces": [p["problem_id"] for p in old], "ended_reason": f"signed as {d.code} on {dos}"})
            on_list = [p for p in on_list if p not in old] + [{**problems[-1], "status": "active", "problem_id": None}]
    used = main.used_as_written(x["active"], body.medications, x["refills"])
    for m in conn.v["medications"]:
        m |= USE if m["med_id"] in used else {}
    changed = signing.list_diff([ai.visit_code, *ai.procedures, *ai.diagnostics], [b.visit_code, *b.procedures, *b.diagnostics], lambda c: c.code)
    return {"fulfilled": x["fulfilled"], "told": x["pressed"], "acknowledged": list(x["rv"]["accepted"]), "overridden": [why for item, why in x["stop_acked"].items() if ":given:" not in item], "corrections": x["r"]["corrections"], "unchanged": x["rv"]["unchanged"],
            "tasks": tasks, "problems": problems, "confirmed": confirmed, "met": _met(conn, {**x["lists"], "problems": on_list}),
            "taken": _taken(told_meds_routes.open_lines(conn, x["e"], x["active"], main.told_mod.said(x["masked"], x["pressed"]), main._plan_words(f), [m.name for m in body.medications], main.gone_at_signing(x["stopped"], x["med_plan"]), main.asked_at_signing(x["asked_meds"])), body.meds_left),
            "used": used,
            "unanswered": [{"label": label(q["row"]), "eye": q["row"]["eye"], "why": q["why"]} for q in x["unanswered"]], "unclear": x["unclear"],
            "reminders": said_risks.reminders(*said_risks.not_on_chart({**x["lists"], "problems": on_list, "tablet": []}, x["masked"])),
            "orders": [{**o.model_dump(), "due": main.order_due(o.title, f.plan_text, dos), "names_a_time": bool(main._NAMES_A_TIME.search(o.title)), "errand": main.plan_lines.errand(o.title)} for o in orders],
            "returns": [dos + dt.timedelta(days=n) for n in main.return_days(body.follow_up, f.plan_text)], "recalls": returns, "planned": planned,
            "claim_reasons": [*b.ncci_flags, *scribe.claim_warnings(b, dos), *scribe.postop_warning(b, f.assessment_text),
                              *([f"codes changed at signing from the reviewed draft (added {', '.join(changed['added']) or 'none'}; removed {', '.join(changed['removed']) or 'none'}): ask the physician if they look wrong"]
                                if any(changed.values()) else [])],
            "total_charges": scribe.total_charges(b, charges.prices(conn, dos)), "billing": b, "coding_version": coding.label(coding.resource(dos))}


def _operations(conn, visit, body, user, x):
    """main.sign, where an order becomes a planned operation and a return visit one of those after an operation: (the other orders, the other return visits, whether the visits afterwards are still to come)."""
    days = [x["dos"] + dt.timedelta(days=n) for n in main.return_days(body.follow_up, body.findings.plan_text)]
    conn.v["surg"] = surg = conn.v.pop("surg_at_sign")
    for r in surg["recalls"]:
        r["status"] = "done" if str(r["recall_id"]) in {str(y) for y in x["fulfilled"]} else r["status"]
    left, planned = [], False
    for o in sorted(body.orders, key=lambda o: main.scan_orders.lock_key(o.title, o.eye)):
        soon = main.order_due(o.title, body.findings.plan_text, x["dos"])
        if o.kind != "referral" and surgery_routes.from_order(conn, x["pid"], visit, lambda: main._task(conn, x["pid"], visit, "order", o.title, o.eye, "technician", due=soon, urgent=soon is not None), o.title, o.eye, user["sub"], soon):      # noqa: B023
            planned = True
        else:
            left.append(o)
    after = surgery_routes.open_visits(conn, x["pid"]) if days else []
    return left, [d for d in days if not surgery_routes.is_visit_after(conn, after, x["dos"], d, (body.findings.assessment_text or "follow-up")[:200])], planned and surgery_routes.visits_to_come(conn, x["pid"])


def _surgeries(conn, visit, body, user):
    """surgery_routes.py and lens_plan_routes.py, route by route; lib/demo.ts asks who may."""
    user, do, at, told, pid = {**user, "role": body["role"], "clinic": "demo"}, body["do"], body.get("id"), body.get("body") or {}, body.get("patient")
    r, lens, day = surgery_routes, lens_plan_routes, surgery_day_routes

    def set_lens():
        plan = lens.PlanIn(**told)
        plan.was = plan.was and str(plan.was)      # the demo's numbers are words
        return lens.set_plan(pid, plan, user, conn)
    return {"day": lambda: day.get_day(at, user, conn), "write-day": lambda: day.write(at, TypeAdapter(day.EntryIn).validate_python(told), user, conn), "day-back": lambda: day.take_back_entry(at, day.BackIn(**told), user, conn),
            "page": lambda: r.get_surgeries(pid, user, conn), "open": lambda: r.open_surgeries(user, conn), "my-text": lambda: r.my_text(at, user, conn), "plan": lambda: r.plan_surgery(pid, r.PlanIn(**told), user, conn),
            "change": lambda: r.change_surgery(at, r.ChangeIn(**told), user, conn), "off": lambda: r.call_off(at, r.OffIn(**told), user, conn), "note": lambda: r.sign_note(at, r.NoteIn(**told), NOTHING, user, conn), "take-back": lambda: r.take_back(at, r.OffIn(**told), NOTHING, user, conn),
            "lens-plan": lambda: lens.get_plan(pid, user, conn), "set-lens": set_lens, "lens-check": lambda: lens.check_lens(pid, lens.CheckIn(**told), user, conn)}[do]()


def _taken(rows, left):
    return told_meds_routes.what_was_said([r for r in rows if r["id"] not in left])


def _stop(conn, visit, body, user):
    """A line of a signed visit, taken off on the chart: its prescription, and what the pharmacy must hear."""
    tasks = []
    med_list.tell_pharmacy(med_list.stop(conn, user, conn.v["medications"][0]["med_id"], body.get("reason")), lambda *t: tasks.append(t))
    return tasks


def _refill_closed(conn, visit, body, user):
    """The staff closed a task about a refill: main.task_done."""
    t = next(t for t in conn.v["tasks"] if t["task_id"] == body["task_id"])
    if t["title"].startswith(med_list.NOT_WANTED):
        med_list.pharmacy_heard(conn, t)
    if t["title"].startswith("Refill") and t["status"] == "cancelled":
        conn.change([t], {"refill_off": calls.NOT_ORDERED})
        med_list.refill_news(conn, user, t["patient_id"])


def _contact(conn, visit, answers):
    """What is new for the front desk, and whether somebody should hear of it at once."""
    new = tablet._contact({**conn.v["whole"], **conn.v["tablet"], "answers": answers})
    return {"answers": answers, "contact": new, "contact_state": checkin_answers.state(new), "urgent": bool(urgent.strong_words(conn, visit, answers.get("reason")))}


def _consents(conn, visit, body, user):
    """consents.py, route by route. The tablet's two come with the check-in lib/demo.ts has found by its key."""
    user, do, at = {**user, "role": body["role"]}, body["do"], body.get("id")
    t = {**(conn.v["consent"].get("tablet") or {}), "consent_forms": conn.v["consent"]["on"]}
    consents.tablet._mine = lambda who, route: (None, contextlib.nullcontext(conn))
    consents.tablet._row = lambda conn, found: t
    told = body.get("body") or {}
    return {"list": lambda: consents.of_patient(body["patient"], at, user, conn), "ask": lambda: consents.ask(body["patient"], consents.AskIn(**told), user, conn), "paper": lambda: consents.on_paper(at, user, conn),
            "end": lambda: consents.end(at, consents.EndIn(**told), user, conn), "one": lambda: consents.one(at, user, conn), "general": lambda: consents.general(conn, user, conn.v["encounter"]),
            "waiting": lambda: {"forms": consents.waiting(conn, t), **consents.who_signs(conn, t)}, "sign": lambda: consents.sign(consent_forms.SignIn(**told), b""), "question": lambda: consents.question(consents.QuestionIn(**told), b""),
            "switch": lambda: consents.switch(conn), "forms": lambda: consents.forms(conn), "save": lambda: consents.save_text(at, consents.TextIn(**told), user, conn)}[do]()


def _tablet_known(conn, visit, body, user):
    p = conn.v["patient"]
    return tablet._known(conn, {**body["t"], "patient_id": conn.v["whole"]["patient_id"], "dob": p["dob"], "sex": p["sex"], "first_name": p["first_name"]})


def _tablet_end(conn, visit, body, user):
    """The visit is over without a signature: the tasks of tablet.at_end."""
    tasks = []
    tablet._task = lambda conn, pid, eid, kind, title, eye, role, detail=None: tasks.append((kind, title, eye, role, detail))
    tablet.at_end(conn, conn.v["encounter"])
    return tasks


def _tablet_press(conn, visit, body, user):
    """tablet.review: refuses what is out of date, else says what goes onto the chart."""
    t = conn._typed()[:1]
    chart = tablet._chart(conn, t[0]) if t else None
    if not t or t[0]["checkin_id"] != body["checkin_id"] or checkin_answers.state(checkin_answers.rows(t[0]["answers"], chart)) != body["state"]:
        raise HTTPException(409, "The answers or the chart have changed meanwhile. Look at the lines again.")
    do = checkin_answers.press(t[0]["answers"], chart, set(body["keep"]), conn.v["today"])
    return {**do, "lines": checkin_answers.lines(do["said"]), "settled": [str(t[0]["checkin_id"]), *tablet._from(t[0])]}


def _masked(conn, words):
    p = conn.v.get("encounter") or conn.v["patient"]
    return main.deid.mask(words, p["first_name"], p["last_name"], conn.v["patient"]["dob"])


def _met(conn, lists):
    """main._reminders_met: the open reminders to record something that is on the chart now."""
    return [t["task_id"] for t in conn.v["tasks"] if t["status"] == "open" and t["role"] == "technician" and t["kind"] == "clinical" and said_risks.recorded(t["title"], lists)] + told_meds_routes.met([t for t in conn.v["tasks"] if t["kind"] == "clinical"], conn.v["medications"])


def _estimate(conn, e, body, user):
    """What a visit will probably cost (estimates.sheet): the page sends the patient, the insurer's answer and the booking, prices and names are the server's own."""
    f, prices = _typed(body["facts"]), charges.prices(conn, conn.v["today"])
    names = {c: charges.words(c) for c in {*prices, *(x["code"] for x in body["lines"] or ()), *(c for _, xs in estimates.KINDS.values() for c in xs)}}
    page = estimates.sheet({**f, "prices": prices, "names": names, "today": conn.v["today"]}, body["kind"], body["lines"])
    return {"page": page, "choices": [{"code": c, "words": names[c], "price": str(p)} for c, p in sorted(prices.items()) if names[c]]}


def _glasses_shop(conn, e, b, user):
    """The glasses shop (glasses_shop_routes.py): what is unusual about an order, and whether the lenses that came are the ones that were ordered. The rest is lib/demo_glasses.ts."""
    if b["do"] == "came":
        return glasses_shop_routes._arrived({"use": b["use"]}, b, glasses_shop_routes.Step(**b["body"]))
    body, today = glasses_shop_routes.Order(**b["body"]), db.today(conn)
    if wrong := glasses_shop.impossible(b["od"], b["os"], body.use):
        raise HTTPException(422, wrong)
    glasses_shop_routes._due(conn, body.due)
    lines = glasses_shop.look_again(b["od"], b["os"], body, glasses_shop_routes._age(b["dob"] and dt.date.fromisoformat(str(b["dob"])), today), b["left"], b["others"])
    if [x for x in lines if x not in body.looked]:
        raise HTTPException(409, {"code": "look", "message": "Please read this again before it is ordered.", "lines": lines})
    return {}


def _plans(conn, e, body, user):
    """How the payment plans stand (payment_plans.stand), patient by patient; with `agree`, whether this one may be agreed on."""
    today = conn.v["today"]
    if a := body.get("agree"):
        if no := payment_plans.refuse(decimal.Decimal(a["balance"]), decimal.Decimal(str(a["monthly"])), dt.date.fromisoformat(a["first_on"]), today):
            raise HTTPException(422, no)
    out = {p: payment_plans.stand(_typed(x["plans"]), x["visits"], _typed(x["payments"]), today) for p, x in body["of"].items()}
    return {"of": out, "late": [x["plan_id"] for xs in out.values() for x in xs if payment_plans.overdue(x, today)], "papers": {p["plan_id"]: payment_plans.schedule(decimal.Decimal(p["total"]), decimal.Decimal(p["monthly"]), dt.date.fromisoformat(p["first_on"])) for x in body["of"].values() for p in x["plans"]}}


def _codes(conn, visit, body, user):
    """The services of the loaded code set with their sample prices; with a bill, also what is wrong with it."""
    fees = charges.prices(conn, conn.v["today"])
    out = {"prices": fees, "names": {x["code"]: x["description"] for xs in diagnosis_search.billing_codes().values() for x in xs}}
    if body:
        bill = scribe.Billing(**body)
        lines = [bill.visit_code, *bill.procedures, *bill.diagnostics]
        out |= {"problems": scribe.check(bill, conn.v["today"]) + [f"{c.code} is not in the demo code set" for c in lines if c.code not in fees], "total": scribe.total_charges(bill, fees)}
    return out


def _drawn(conn, visit, body, user):
    """A dose that is taken out of the drug stock, against the chart: stock.drawn."""
    e = conn.v["encounter"]
    return main.stock.against(main.chart_lists(conn, e["patient_id"], active_only=True), main.said_today(conn, e, "", []), body, conn.v["today"])


def _operated(conn):
    pid = conn.v["encounter"]["patient_id"]
    return {"lens_plans": lens_plan.told(conn, pid), "surgeries": surgery_routes.told(conn, pid)} if "surg" in conn.v else {}


def _filled(conn, visit, body, user):
    """A drug recorded after the signature, against the chart: treatment_routes.fill_treatment."""
    return drug_check.filled_in(main.chart_lists(conn, body["patient_id"], active_only=True), main._latest_draft(conn, conn.v["encounter"])["transcript"], body, conn.v["today"])


def _alerts(conn, visit, body, user):
    """The warnings of the chart itself, as main.context() puts them together."""
    v = conn.v
    found = cds.alerts(v["allergies"], v["problems"], [], [r for r in v["recalls"] if r["status"] in ("due", "scheduled")], today=v["today"])
    return {"alerts": found + drug_check.on_the_list(v, v["encounter"]["dob"], v["encounter"]["date_of_service"]), "rules_version": cds.RULES_VERSION}


def _ask_all(conn, asked, u) -> dict:
    rows, day = conn.v["all"], dt.date.fromisoformat
    for name in ("iops", "seen", "visits", "ahead", "boxes", "billed"):
        rows[name] = [{**x, "on": day(x["on"])} for x in rows[name]]
    rows["iops"] = [{**x, "at": dt.datetime.fromisoformat(x["at"])} for x in rows["iops"]]
    rows["tasks"] = [{**x, "made": ask_all.ordered_on(day(x["made"]), x["detail"])} for x in rows["tasks"]]
    blank = {"kind": "boxes", "dilated": False, "boxes": None}
    rows["tests"] = [{**blank, "patient_id": x["patient_id"], "on": x["on"], "dilated": bool(x["findings"].get("dilation_time")), "boxes": [x["findings"].get(f"{b}_{s}") for b in ask_all.watching.BEHIND for s in ("od", "os")]} for x in rows.pop("boxes")]
    rows["tests"] += [{**blank, "patient_id": x["patient_id"], "on": x["on"], "kind": ask_all.watching.CODES[c[:5]]} for x in rows.pop("billed") for c in x["codes"] if c[:5] in ask_all.watching.CODES]
    rows["tests"] += [{**blank, **x, "on": day(x["on"])} for x in rows.pop("scans")]
    out = ask_all.answer(asked, lambda name, **_: rows[name], u["sub"], db.today(conn))
    return {**out, "rows": [{k: v for k, v in r.items() if k != "read"} for r in out["rows"]]}



def _read(conn, e, b, u) -> dict:
    """One read of one picture, by the server's own rules; what the database would do with it (read_revision, the history) is lib/demo.ts's."""
    study = b.pop("study")
    main.interpret_imaging(study, main.ReadIn(**b), u, conn)
    return {"study_id": study}


def _lenses(conn, visit, body, user):
    """contact_lens_routes.py, route by route, and its rows as the chart shows them."""
    user, eid = {**user, "role": body["role"]}, body.get("visit")
    if body["do"] == "chart":
        return _lens_rows(conn)
    if body["do"] == "sheet":
        return contact_lens_routes.get_sheet(eid, user, conn)
    return contact_lens_routes.set_lenses(eid, contact_lens_routes.LensesIn(**body["body"]), user, conn) if body["do"] == "set" else contact_lens_routes.get_lenses(body["patient"], None, user, conn)


def _lens_rows(conn) -> list:
    return main._prescriptions(conn, sorted(({"kind": "contacts", **r} for r in conn.v["lenses"]["rows"]), key=lambda r: r["created_at"], reverse=True))


def _get_ready(conn, u) -> list:
    """Every patient of the day has a database of their own here; a row the demo does not know is an error of the whole answer."""
    v = conn.v
    charts = {x["patient_id"]: Db({**x, "today": v["today"], "user": u["sub"]}) for x in v["people"]}
    rows = get_ready.rows(conn, v["day_visits"], v["booked"], u, v["for_day"], conn.moment, v["today"], of=lambda _, e, user, today: get_ready.of_patient(charts[e["patient_id"]], e, user, today))
    conn.unknown = next((c.unknown for c in charts.values() if c.unknown), None)
    return rows


CALLS = {
    "process": (main.Dictation, lambda conn, e, b, u: main.process(e, b, False, u, conn)),
    "preview": (main.Dictation, lambda conn, e, b, u: main.process(e, b, True, u, conn)),
    "check-meds": (main.MedCheck, lambda conn, e, b, u: main.check_meds(e, b, u, conn)),
    "medication-list": (main.MedListIn, lambda conn, e, b, u: main.medication_list(e, b, u, conn)),
    "get-draft": (dict, lambda conn, e, b, u: physician_drafts.get_draft(e, _Response(), u, conn)),
    "put-draft": (physician_drafts.DraftSave, lambda conn, e, b, u: physician_drafts.put_draft(e, b, _Response(), u, conn)),
    "add-words": (additions.AddWords, lambda conn, e, b, u: additions.add_words(e, b, u, conn)),
    "sign": (main.SignIn, _sign),
    "alerts": (dict, _alerts),
    "listen": (listen.Heard, lambda conn, e, b, u: listen.listen(e, b, u, conn)),      # the visit assistant: today's words against the chart, and what is new since the last visit
    "correct": (corrections.Look, lambda conn, e, b, u: corrections.correct_the_note(e, b, u, conn)),      # one correction of the finished note, before and after
    "fact": (main.told_facts.Said, lambda conn, e, b, u: main.told_a_fact(e, b, u, conn)),      # a fact about the patient told to the assistant
    "said-meds": (told_meds_routes.SaidMeds, lambda conn, e, b, u: told_meds_routes.said_meds(e, b, u, conn)),      # what he really takes, against the list
    "told": (main.told_mod.Told, lambda conn, e, b, u: main.told_the_assistant(e, b, u, conn)),      # what a press on an instruction files
    "own-plans": (dict, lambda conn, e, b, u: own_plans.own_plans(u, conn)),
    "usual-choices": (dict, lambda conn, e, b, u: usual.of(conn.v["usual_rows"])),
    "keep-plan": (own_plans.Note, lambda conn, e, b, u: own_plans.keep_plan(e, b, u, conn)),
    "save-plan": (own_plans.Save, lambda conn, e, b, u: own_plans.save_plan(b, u, conn)),
    "use-plan": (own_plans.Use, lambda conn, e, b, u: own_plans.use_plan(e, b, u, conn)),
    "rename-plan": (dict, lambda conn, e, b, u: own_plans.rename_plan(b["plan_id"], own_plans.Name(name=b["name"]), u, conn)),
    "remove-plan": (dict, lambda conn, e, b, u: own_plans.remove_plan(b["plan_id"], u, conn)),
    "scan-words": (dict, lambda conn, e, b, u: scan_reads.scan_words(e, u, conn)),      # what was said about today's pictures, and a read of one
    "read-scan": (dict, _read),
    "recap": (dict, lambda conn, e, b, u: recap.recap(e, u, conn)),
    "missing-tests": (dict, lambda conn, e, b, u: {"tests": missing_tests.of(conn, {**conn.v["patient"], **conn.v["encounter"]}, "technician", db.today(conn))}),      # for the technician, before the doctor comes in
    "ask-all": (ask_all.Ask, lambda conn, e, b, u: _ask_all(conn, b, u)),      # a question about all patients: the demo's rows instead of the database's
    "get-ready": (dict, lambda conn, e, b, u: _get_ready(conn, u)),      # the day's patients, before the first one comes in
    "look-up": (look_up.AskHere, lambda conn, e, b, u: look_up.search(b.question, {"calls": [], "history": tablet.of_patient(conn, conn.v["encounter"]["patient_id"]), **conn.v["chart"], **_operated(conn), "me": conn.v["user"], "said": main.said_today(conn, {**conn.v["patient"], **conn.v["encounter"]}, b.transcript, b.told)}, db.today(conn))),      # a question in the doctor's own words; the demo has no calls
    "over-time": (dict, lambda conn, e, b, u: glance.build(conn.v["chart"], db.today(conn), conn.v["chart"].get("field_files", ()))),
    "whose": (wrong_chart.Said, lambda conn, e, b, u: wrong_chart.whose(e, b, u, conn)),      # dictated into the wrong chart
    "move-words": (wrong_chart.Where, lambda conn, e, b, u: wrong_chart.where_to(e, b, u, conn)),
    "move": (wrong_chart.Move, lambda conn, e, b, u: wrong_chart.move(uuid.UUID(e), b, u, conn)),
    "moved-away": (wrong_chart.Said, lambda conn, e, b, u: bool(wrong_chart.moved_away(conn, e, b.text, b.known))),      # may these words be kept here again?
    "stop-med": (dict, _stop),
    "refill-closed": (dict, _refill_closed),
    "filled": (dict, _filled),
    "drawn": (dict, _drawn),
    "next-done": (dict, lambda conn, e, b, u: next_time.unrecorded({**main.chart_lists(conn, conn.v["encounter"]["patient_id"], active_only=True), "next_time": []}, _masked(conn, b["words"]))),      # Done on a note for the next visit
    "met": (dict, lambda conn, e, b, u: _met(conn, conn.v)),
    "consents": (dict, _consents),
    "surgery": (dict, _surgeries),
    "contact-lenses": (dict, _lenses),
    "tablet-known": (dict, _tablet_known),      # the patient's own check-in
    "tablet-answers": (checkin_answers.Answers, lambda conn, e, b, u: _contact(conn, e, b.model_dump(mode="json"))),
    "portal-answers": (checkin_answers.Answers, lambda conn, e, b, u: {**_contact(conn, e, a := b.model_dump(mode="json")), "strong": tablet.portal._strong(a), "told": tablet.portal._told(a)}),      # the same questions, answered at home (portal.py)
    "online": (dict, _online), "portal-message": (dict, _message), "portal-bill": (dict, _bill), "feedback": (dict, _feedback),
    "tablet-done": (dict, lambda conn, e, b, u: _contact(conn, e, b["t"]["answers"])),
    "tablet-end": (dict, _tablet_end),
    "tablet-waiting": (dict, lambda conn, e, b, u: tablet.history(b["patient_id"], None, u, conn)["checkin"]),
    "tablet-press": (dict, _tablet_press),
    "history-lines": (tablet.HistoryIn, lambda conn, e, b, u: {"said": b.said, "lines": checkin_answers.lines(b.said.model_dump())}),
    "codes": (dict, _codes),
    "estimate": (dict, _estimate),      # what a visit will cost, and a balance that is paid in parts
    "payment-plans": (dict, _plans),
    "glasses-shop": (dict, _glasses_shop),
    "glasses": (main.FindingsPut, lambda conn, e, b, u: b.model_dump(exclude_unset=True)),      # as the server writes them, or refuses them
    "diagnosis-codes": (diagnosis_search.Ask, lambda conn, e, b, u: diagnosis_search.diagnosis_codes(b)),
    "billing-codes": (dict, lambda conn, e, b, u: diagnosis_search.billing_codes()),
}


def call(name: str, visit: str, body: str) -> str:
    """{"answer", "rows"}: the route's own answer and what to store, or {"status", "detail"}: its refusal."""
    model, route = CALLS[name]
    conn = Db(_typed(json.loads(visit)))
    if "chart" in conn.v and "lenses" in conn.v:      # the assistant reads them as entries of the chart
        conn.v["chart"]["prescriptions"] = _lens_rows(conn)
    try:
        answer = route(conn, conn.v.get("encounter", {}).get("encounter_id"), model(**json.loads(body)), {"sub": conn.v["user"], "role": "provider"})
    except HTTPException as no:
        return json.dumps(_plain({"status": no.status_code, "detail": no.detail}))
    except ValidationError as no:              # what FastAPI answers to a body that does not fit
        return json.dumps(_plain({"status": 422, "detail": [{"loc": ["body", *e["loc"]], "msg": e["msg"], "type": e["type"]} for e in no.errors()]}))
    if conn.unknown:
        raise conn.unknown
    return json.dumps(_plain({"answer": answer, "rows": conn.writes}))
