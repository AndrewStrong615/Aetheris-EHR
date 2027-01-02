"""The public demo (ehr/web, NEXT_PUBLIC_DEMO=1) must do what the server does. Its backend is web/lib/demo.ts, which keeps the made-up clinic, and this very
backend/app, run in the visitor's browser through web/demo_engine/bridge.py. Here the same requests go to the real API with Postgres and to the demo's backend
(web/demo_engine/in_node.mjs: no browser, needs `node`), and the answers and charts afterwards must be the same. If the bridge "does not know" a query, a route
asks the database something new: add it to its class Db. web/e2e/demo_visits.js then holds the page in a real browser against backend/app.

What the demo leaves out on purpose stands in LEFT_OUT (web/components/Demo.tsx); LEFT_OUT here lists the same parts of an answer."""
import datetime as dt
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import uuid

import pytest

from app import med_list
from tests.review_util import confirm_items
from tests.test_glasses import signed as signed_glasses
from tests.test_glasses_shop import get as get_glasses
from tests.test_integrity import h  # noqa: F401
from tests.test_needless_questions import VISITS
from tests.test_phase1 import env, pytestmark  # noqa: F401

WEB = pathlib.Path(__file__).parents[2] / "web"
NOTE = ("draft_version", "findings", "billing", "orders", "medications", "follow_up")
BASE = {"iop_od": 15, "iop_os": 16, "va_sc_od": "20/20", "va_sc_os": "20/20"}
MILD = {"code": "H40.1131", "description": "Primary open-angle glaucoma, bilateral, mild stage", "eye": "OU"}
WET = {"code": "H35.3211", "description": "Exudative age-related macular degeneration, right eye, with active choroidal neovascularization", "eye": "OD"}


class Real:
    def __init__(self, env, h):  # noqa: F811
        self.c, self.h = env["client"], h

    def __call__(self, role, method, path, body=None):
        r = self.c.request(method, path, headers=self.h[role], json=body)
        return r.status_code if r.status_code > 299 else 200, r.json()


class Demo:
    def __init__(self):
        self.p = subprocess.Popen(["node", "--experimental-transform-types", "--no-warnings", str(WEB / "demo_engine/in_node.mjs")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                  env={**os.environ, "DEMO_PYTHON": sys.executable, "TZ": "UTC"})

    def __call__(self, role, method, path, body=None):
        return self.together((role, method, path, body))[0]

    def together(self, *calls):
        """All at the same moment, as from two tabs."""
        self.p.stdin.write(json.dumps(calls) + "\n")
        self.p.stdin.flush()
        answers = json.loads(self.p.stdout.readline())
        assert all(a["status"] < 599 for a in answers), answers
        return [(a["status"], a["json"]) for a in answers]


@pytest.fixture(scope="module")
def both(env, h):  # noqa: F811
    demo, real = Demo(), Real(env, h)
    ok(real("admin", "PUT", "/clinic/consents", {"on": True}))      # as in the demo
    ok(real("admin", "PUT", "/clinic/surgery-center", {"on": True}))
    yield real, demo
    demo.p.kill()


def ok(answer):
    assert answer[0] == 200, answer
    return answer[1]


def new_visit(a, chart=None, base=BASE, pid=None):
    if not pid:
        last = "Visitor" + "".join(chr(97 + int(c, 16)) for c in uuid.uuid4().hex[:8])
        pid = ok(a("frontdesk", "POST", "/patients?confirm_new=true", {"first_name": "Vera", "last_name": last, "dob": "1957-03-14", "insurance_payer_id": "DEMO1", "insurance_member_id": "M123"}))["patient_id"]
        for name, eye, sig in (chart or {}).get("medications", ()):
            ok(a("technician", "POST", f"/patients/{pid}/medications", {"name": name, "eye": eye, "sig": sig}))
            time.sleep(0.002)      # the demo keeps milliseconds: two lines of one millisecond would stand in another order
        for code, text, eye in (chart or {}).get("problems", ()):
            ok(a("provider", "POST", f"/patients/{pid}/problems", {"code": code, "description": text, "eye": eye}))
        for s in (chart or {}).get("allergies", ()):
            ok(a("technician", "POST", f"/patients/{pid}/allergies", {"substance": s}))
    eid = ok(a("provider", "POST", "/encounters", {"patient_id": pid}))["encounter_id"]
    ok(a("technician", "PUT", f"/encounters/{eid}/findings", base))
    return pid, eid


def draft(a, eid, say, dx=()):
    note = ok(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": say}))
    body = {k: note[k] for k in NOTE}
    if not body["billing"]["icd10_codes"]:
        body["billing"] = {**body["billing"], "icd10_codes": list(dx)}
    return note, body


def listed(a, eid, body):
    return a("provider", "POST", f"/encounters/{eid}/medication-list", {**{k: body[k] for k in ("medications", "orders", "follow_up")}, **{k: body["findings"].get(k) for k in ("assessment_text", "plan_text", "refraction_od", "refraction_os")}})


def sign(a, eid, body):
    """Every answer on the way: a refusal, and the signature once what it names is confirmed."""
    out = []
    for _ in range(3):
        status, r = a("provider", "POST", f"/encounters/{eid}/sign", body)
        out.append([status, r])
        if status != 422 or not isinstance(r["detail"], dict) or not r["detail"].get("review"):
            break
        body = {**body, "acknowledgements": body.get("acknowledgements", []) + confirm_items(r["detail"]["review"]["items"])}
    return out


def chart(a, pid):
    p, pick = ok(a("provider", "GET", f"/patients/{pid}")), lambda rows, *keys: sorted(json.dumps([r.get(k) for k in keys], sort_keys=True) for r in rows)
    asked = {k: [v[x] for x in ("none", "holds", "mentioned", "known_none")] for k, v in p["asked"].items()}
    return {"asked": asked, "allergies": [x["substance"] for x in p["allergies"]], "treatments": pick(p["treatments"], "code", "name", "eye", "drug", "lot", "source", "done_on", "va", "iop"), "medications": pick(p["medications"], "name", "eye", "sig", "status", "erx_status", "stopped_reason", "use_kind", "use_words"), "problems": pick(p["problems"], "code", "eye", "status", "ended_reason"),
            "tasks": pick([{**t, "urgent": bool(t.get("urgent")), "detail": t.get("detail") or None, "due_on": t["due_on"] and t["due_on"][:10]} for t in p["tasks"]], "kind", "title", "eye", "role", "status", "due_on", "urgent", "detail"),
            "recalls": pick([{**r, "due_on": r["due_on"][:10]} for r in p["recalls"]], "due_on", "reason", "status")}


def next_visit(a, pid):
    """What the physician is shown when the patient comes back. (The demo's chart checks answer a moment after the page: asked until they are there.)"""
    eid = ok(a("provider", "POST", "/encounters", {"patient_id": pid}))["encounter_id"]
    for _ in range(400):
        c = ok(a("provider", "GET", f"/encounters/{eid}"))["context"]
        if not any(x["id"].startswith("demo:") for x in c["alerts"]):
            break
    return {"asked": {k: v["known_none"] for k, v in c["asked"].items()}, "treatments": [[t["name"], t["eye"], t["drug"]] for t in c["treatments"]], "tasks": sorted(t["title"] for t in c["open_tasks"]), "recalls": sorted(r["due_on"][:10] for r in c["recalls"]), "alerts": c["alerts"], "previous": [[p["plan_text"], p["iop_od"], [n["text"] for n in p["amendments"]]] for p in c["previous"]],
            **{k: [[m["name"], m["eye"], m["sig"]] for m in c[k]] for k in ("medications", "stopped_medications")}, "problems": [[p["code"], p["eye"]] for p in c["problems"]]}


LEFT_OUT = re.compile(r"^(Which drug was given|Drug given|The drug|No drug)|letter to|\bJ\d{4}\b|say how the injected drug is billed", re.I)      # reasons and tasks about billing the injected drug itself, and letters


def plain(x, key=""):
    """Without what differs from one database to the next: ids, moments, how long it took."""
    if isinstance(x, dict):
        return {k: plain(v, k) for k, v in x.items() if k not in ("structuring_ms", "note_id", "clinic_id", "encounter_id", "claim_id", "fingerprint", "basis", "clearinghouse_ref", "letters", "claim", "charge")}
    if isinstance(x, list):
        return [plain(v) for v in x]
    if isinstance(x, str):
        x = re.sub(r"(?<=\d, )\d{1,2}:\d\d [AP]M\b", "WHEN", x)      # "ordered on Dec 27, 4:24 AM": the two run one after the other, perhaps a minute apart
        x = re.sub(r'; say how the injected drug is billed: [^"\\]*', "", x)      # the demo does not bill the drug (LEFT_OUT)
        return re.sub(r"\d{4}-\d\d-\d\d[T ]\d\d:[\d:.]+(Z|[+-]\d\d:\d\d)?", "WHEN", re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f-]{22}|^u-\w+$|(?<=#\d:)[0-9a-f]{12}$", "ID", x))
    return x


def differences(real, demo, at=""):
    if isinstance(real, dict) and isinstance(demo, dict):
        return [d for k in sorted({*real, *demo}) for d in differences(real.get(k, "(none)"), demo.get(k, "(none)"), f"{at}.{k}")]
    if isinstance(real, list | tuple) and isinstance(demo, list | tuple) and len(real) == len(demo):
        return [d for i, (r, x) in enumerate(zip(real, demo)) for d in differences(r, x, f"{at}[{i}]")]
    return [] if real == demo else [f"{at}\n   server: {json.dumps(real)}\n   demo:   {json.dumps(demo)}"]


def same(both, name, story):
    real, demo = (plain(json.loads(json.dumps(story(a)))) for a in both)
    assert not (found := differences(real, demo)), "\n".join([name, *found])


def test_38_visits_from_dictation_to_signature(both):
    signed = []

    def story(x):
        def run(a):
            pid, eid = new_visit(a, x["chart"], x["base"])
            note, body = draft(a, eid, x["say"], [{"code": c, "description": t, "eye": e} for c, t, e in x["dx"]])
            done = sign(a, eid, body)
            signed.append(done[-1][0] == 200)
            r = done[-1][1]
            if r.get("claim"):
                r["bill"] = [float(r["claim"]["total_charges"]), r["claim"]["cpt_codes"], r["claim"]["icd10_codes"]]
                r["claim_review"] = [w for w in r["claim_review"] if not LEFT_OUT.search(w)]
            return note, done, r.get("bill")
        return run
    for name, x in VISITS.items():
        same(both, name, story(x))
    assert sum(signed) > 60, signed      # both sides of more than 30 visits


STORIES = {   # dictation, chart before, are the questions about the medication list answered with "stopped" (None: nobody was asked), diagnosis
    "a new frequency": ("Plan: increase timolol 0.5% OU to twice daily. Return in 6 weeks.", {"medications": [("timolol 0.5%", "OU", "once daily")]}, True, MILD),
    "stopped in one eye": ("Plan: stop latanoprost left eye. Return in 3 months.", {"medications": [("latanoprost 0.005%", "OU", "qHS")]}, True, MILD),
    "replaced, nobody said": ("Plan: replace timolol with brimonidine 0.2% both eyes twice daily. Return in 3 months.", {"medications": [("timolol 0.5%", "OU", "bid")]}, False, MILD),
    "replaced, the list not shown": ("Plan: start timolol 0.5% OU twice daily. Return in 3 months.", {"medications": [("timolol 0.5%", "OU", "once daily")]}, None, MILD),
    "a stop that names no line": ("Plan: stop the antibiotic drop. Return tomorrow, then in 3 months.", {"medications": [("ofloxacin 0.3%", "OD", "qid")]}, True, MILD),
    "the next stage": ("Plan: continue latanoprost. Return in 3 months.", {"medications": [("latanoprost 0.005%", "OU", "qHS")], "problems": [("H40.1131", MILD["description"], "OU")]}, True, {**MILD, "code": "H40.1132"}),
    "an earlier stage does not replace": ("Plan: observe. Return in 3 months.", {"problems": [("H40.1133", "POAG severe", "OU")]}, True, MILD),
    "warnings overridden, orders": ("Plan: start dorzolamide 2% OU three times daily. Start timolol 0.5% OU twice daily. Refer to cornea right eye urgently. Return in 3 months.",
                                    {"allergies": ["sulfa"], "problems": [("J45.909", "Asthma", "NA")]}, True, MILD),
    "what he takes, nobody pressed": ("He stopped latanoprost himself two months ago because it burned. He takes tamsulosin and metoprolol. Plan: continue latanoprost. Return in 3 months.", {"medications": [("latanoprost 0.005%", "OU", "qHS")]}, True, MILD),
    "an allergy said today": ("Allergic to penicillin. He has asthma. Plan: start artificial tears OU four times daily. Return in 3 months.", {}, True, MILD),
}


@pytest.mark.parametrize("name", STORIES)
def test_what_signing_leaves_behind(both, name):
    say, before, answer, dx = STORIES[name]

    def story(a):
        pid, eid = new_visit(a, before)
        note, body = draft(a, eid, say.replace("Plan:", "Assessment: primary open angle glaucoma both eyes. Plan:"), [dx])
        body["billing"]["icd10_codes"] = [dx]
        status, asked = listed(a, eid, body)
        if answer is not None and status == 200:
            body["medication_list"] = {"shown": asked["shown"], "answers": [{"med_id": q["med_id"], "stop": True} for q in asked["questions"]] if answer else []}
        meds = a("provider", "POST", f"/encounters/{eid}/check-meds", {"medications": [{"name": "timolol 0.5%", "eye": "OU", "sig": "bid"}]})
        done = sign(a, eid, body)
        assert done[-1][0] == 200, done
        return {"note": note, "asked": [status, {k: v for k, v in asked.items() if k != "shown"}], "check": meds, "signed": done, "chart": chart(a, pid), "next": next_visit(a, pid)}
    same(both, name, story)


def test_what_he_takes_pressed_line_by_line(both):
    """Migration 062: the box beside the dictation, the words on the line, the task that ends by itself, and what the next visit says."""
    say = "He stopped latanoprost himself two months ago because it burned. He takes tamsulosin. He uses timolol once a day. Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 3 months."

    def story(a, press):
        pid, eid = new_visit(a, {"medications": [("latanoprost 0.005%", "OU", "qHS"), ("timolol 0.5%", "OU", "bid")]})
        _, body = draft(a, eid, say, [MILD])
        body["billing"]["icd10_codes"] = [MILD]
        ask = lambda: a("provider", "POST", f"/encounters/{eid}/said-meds", {"note": True, "plan_text": body["findings"].get("plan_text")})      # noqa: E731
        out = [ask()]
        med = {m["name"]: m["med_id"] for m in ok(a("provider", "GET", f"/patients/{pid}"))["medications"]}
        burned, once = "He stopped latanoprost himself two months ago because it burned", "He uses timolol once a day"
        said = lambda r: [r[0], r[1]["detail"] if r[0] >= 400 else {k: r[1].get(k) for k in ("name", "eye", "status", "use_kind", "use_words", "use_on")}]      # noqa: E731   # the demo's rows leave empty columns out
        if press:
            out += [said(x) for x in (a("provider", "POST", f"/medications/{med['latanoprost 0.005%']}/use", {"kind": "not using", "words": burned, "encounter_id": eid}),
                    a("provider", "POST", f"/medications/{med['latanoprost 0.005%']}/use", {"kind": "differently", "words": "something else"}),
                    a("provider", "POST", f"/medications/{med['timolol 0.5%']}/use", {"kind": "differently", "words": once, "encounter_id": eid}),
                    *[a("provider", "POST", f"/patients/{pid}/medications", {"name": "Tamsulosin", "eye": "NA", "unless_listed": True}) for _ in range(2)])] + [ask()]
        body["medication_list"] = {"shown": ok(listed(a, eid, body))["shown"], "answers": []}
        done = sign(a, eid, body)
        assert done[-1][0] == 200, done
        out += [done, chart(a, pid), next_visit(a, pid)]
        if not press:      # the technician does it afterwards: the task ends by itself
            ok(a("technician", "POST", f"/medications/{med['latanoprost 0.005%']}/stop", {"reason": "burned"}))
            ok(a("technician", "POST", f"/patients/{pid}/medications", {"name": "Tamsulosin 0.4 mg", "eye": "NA", "sig": "daily"}))
            out += [chart(a, pid), said(a("technician", "POST", f"/medications/{med['timolol 0.5%']}/use", {"kind": "differently", "words": once})), chart(a, pid)]
        return out
    for press in (True, False):
        same(both, f"pressed: {press}", lambda a: story(a, press))      # noqa: B023


def test_a_prescription_changed_again_and_stopped_on_the_chart(both):
    def story(a):
        pid, eid = new_visit(a)
        for say in ("Plan: start timolol 0.5% OU once daily. Return in 1 week.", "Plan: timolol 0.5% OU twice daily. Return in 6 weeks."):
            _, body = draft(a, eid, "Assessment: primary open angle glaucoma both eyes. " + say, [MILD])
            body["billing"]["icd10_codes"] = [MILD]
            body["medication_list"] = {"shown": ok(listed(a, eid, body))["shown"], "answers": []}
            assert sign(a, eid, body)[-1][0] == 200
            first = chart(a, pid)
            _, eid = new_visit(a, pid=pid)
        line = next(m for m in ok(a("provider", "GET", f"/patients/{pid}"))["medications"] if m["status"] == "active")
        ok(a("technician", "POST", f"/medications/{line['med_id']}/stop", {"reason": "patient quit"}))
        return first, chart(a, pid), next_visit(a, pid)
    same(both, "changed and stopped", story)


@pytest.mark.parametrize("sent", [False, True])
@pytest.mark.parametrize("name", ["the other eye later", "listed twice, the signed one stopped", "listed twice, the typed one stopped", "changed, then stopped"])
def test_what_the_pharmacy_must_hear_when_a_signed_medicine_is_stopped(both, name, sent):
    def story(a):
        pid, seen = new_visit(a)[0], []
        _, body = draft(a, eid := ok(a("provider", "GET", f"/patients/{pid}"))["encounters"][0]["encounter_id"], "Assessment: primary open angle glaucoma both eyes. Plan: start timolol 0.5% OU twice daily. Return in 6 weeks.", [MILD])
        body["billing"]["icd10_codes"] = [MILD]
        assert sign(a, eid, body)[-1][0] == 200
        if sent:
            task = next(t for t in ok(a("technician", "GET", "/tasks")) if t["patient_id"] == pid and t["kind"] == "rx")
            ok(a("technician", "POST", f"/tasks/{task['task_id']}/done", {"resolution": "called in", "outcome": "done"}))
        if "twice" in name:
            ok(a("technician", "POST", f"/patients/{pid}/medications", {"name": "timolol 0.5%", "eye": "OU", "sig": "twice daily"}))
        else:
            _, eid = new_visit(a, pid=pid)
            say = "stop timolol left eye." if name.startswith("the other") else "timolol 0.5% OU once daily."
            _, body = draft(a, eid, f"Assessment: primary open angle glaucoma both eyes. Plan: {say} Return in 6 weeks.", [MILD])
            body["billing"]["icd10_codes"] = [MILD]
            asked = ok(listed(a, eid, body))
            body["medication_list"] = {"shown": asked["shown"], "answers": [{"med_id": q["med_id"], "stop": True} for q in asked["questions"]]}
            assert sign(a, eid, body)[-1][0] == 200
            seen.append(chart(a, pid))
        for first in ("source", None):      # then every line that is left
            lines = [m for m in ok(a("provider", "GET", f"/patients/{pid}"))["medications"] if m["status"] == "active"]
            if first and "typed" in name:
                lines = [m for m in lines if m["source"] != "signed visit"]
            elif first and "twice" in name:
                lines = [m for m in lines if m["source"] == "signed visit"]
            if lines:
                ok(a("technician", "POST", f"/medications/{lines[0]['med_id']}/stop", {"reason": "patient quit"}))
                seen.append(chart(a, pid))
        return seen, next_visit(a, pid)
    same(both, name, story)


@pytest.mark.parametrize("closed", [None, "done", "not-done"])
def test_refills_ordered_at_a_visit(both, closed):
    """"Refill all drops", "same plan": the rows, the tasks of signing, and what is heard when a refilled line is stopped later (backend/app/same_again.py)."""
    def story(a):
        pid, eid = new_visit(a, {"medications": [("latanoprost 0.005%", "OU", "at bedtime"), ("timolol 0.5%", "OD", "twice daily")]})
        seen = []

        def visit(say, pick, stop=()):
            _, body = draft(a, eid, say, [MILD])
            body["billing"]["icd10_codes"] = [MILD]
            saved = ok(a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"source_draft_version": body["draft_version"], "expected_revision": 0, "request_id": str(uuid.uuid4()),
                                                                                  "content": {**{k: body[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}, "fulfilled_recalls": []}, "review_decisions": []}))
            body["working_revision"] = saved["working"]["revision"]
            again = next((i["again"] for i in saved["review"]["items"] if i.get("again")), None)
            for r in pick and again["rows"]:
                if r["on"]:
                    if "med" in r:
                        body["medications"].append(r["med"])
                    if "order" in r:
                        body["orders"].append(r["order"])
                    body["follow_up"] = r.get("follow_up", body["follow_up"])
            asked = ok(listed(a, eid, body))
            meds = {m["med_id"]: m["name"] for m in ok(a("provider", "GET", f"/patients/{pid}"))["medications"]}
            body["medication_list"] = {"shown": asked["shown"], "answers": [{"med_id": q["med_id"], "stop": True} for q in asked["questions"] if meds[q["med_id"]].split()[0] in stop]}
            done = sign(a, eid, body)
            assert done[-1][0] == 200, done
            seen.append([again, {k: v for k, v in asked.items() if k != "shown"}, done, chart(a, pid)])
        visit("Assessment: primary open angle glaucoma both eyes. Plan: Refill all drops. OCT optic nerve both eyes next visit. Return in 4 months.", True)
        if closed:
            for t in sorted((t for t in ok(a("technician", "GET", "/tasks")) if t["patient_id"] == pid and t["title"].startswith("Refill")), key=lambda t: t["title"]):
                ok(a("technician", "POST", f"/tasks/{t['task_id']}/done", {"resolution": "called in", "outcome": closed}))
            seen.append(chart(a, pid))
        _, eid = new_visit(a, pid=pid)
        visit("Assessment: primary open angle glaucoma both eyes. Plan: Same plan as last time.", True)
        _, eid = new_visit(a, pid=pid)
        visit("Assessment: primary open angle glaucoma both eyes. Plan: Stop timolol. Refill the rest. Return in 4 months.", True, ("timolol",))
        line = next(m for m in ok(a("provider", "GET", f"/patients/{pid}"))["medications"] if m["status"] == "active")
        ok(a("technician", "POST", f"/medications/{line['med_id']}/stop", {"reason": "patient quit"}))
        # the demo's physician is a doctor by name, and it does not write down who closed a task
        return json.loads(re.sub(r" \(closed by [^)]*\)", "", json.dumps([seen, chart(a, pid), next_visit(a, pid)]).replace("Dr. Demo Provider", "Demo Provider")))
    same(both, f"refills {closed}", story)


def test_a_refill_that_does_not_come_and_one_beside_an_open_prescription(both):
    """The tasks around a refill in the demo: a new prescription that is not called in yet, the call to the patient (put off for three days at most) that reaches nobody, and the pharmacy that cannot be reached."""
    def story(a):
        pid, eid = new_visit(a, {"medications": [("latanoprost 0.005%", "OU", "at bedtime")]})
        seen = []
        # by title: the refills of one signing have the same moment in the database, so which of them it lists first is chance
        task = lambda role, title: min((t for t in ok(a(role, "GET", "/tasks")) if t["patient_id"] == pid and t["title"].startswith(title)), key=lambda t: t["title"])      # noqa: E731
        close = lambda role, t, outcome, **more: a(role, "POST", f"/tasks/{t['task_id']}/done", {"resolution": "tried", "outcome": outcome, **more})      # noqa: E731

        def visit(say, meds):
            _, body = draft(a, eid, say, [MILD])
            body["billing"]["icd10_codes"], body["medications"] = [MILD], meds
            saved = ok(a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"source_draft_version": body["draft_version"], "expected_revision": 0, "request_id": str(uuid.uuid4()),
                                                                                  "content": {**{k: body[k] for k in ("findings", "billing", "orders", "medications", "follow_up")}, "fulfilled_recalls": []}, "review_decisions": []}))
            body["working_revision"] = saved["working"]["revision"]
            again = next((i["again"] for i in saved["review"]["items"] if i.get("again")), None)
            body["medications"] = meds + [r["med"] for r in again["rows"]] if again else meds
            body["medication_list"] = {"shown": ok(listed(a, eid, body))["shown"], "answers": []}
            done = sign(a, eid, body)
            assert done[-1][0] == 200, done
            seen.append([again, chart(a, pid)])
        visit("Assessment: primary open angle glaucoma both eyes. Plan: Start dorzolamide 2% twice daily right eye. Return in 4 months.", [{"name": "Dorzolamide 2%", "eye": "OD", "sig": "twice daily"}])
        _, eid = new_visit(a, pid=pid)
        visit("Assessment: primary open angle glaucoma both eyes. Plan: Refill all drops. Return in 4 months.", [])
        ok(close("technician", task("technician", "Refill"), "waiting", check_on=(dt.date.today() + dt.timedelta(days=5)).isoformat()))      # it may be at the pharmacy already
        for m in ok(a("provider", "GET", f"/patients/{pid}"))["medications"]:
            ok(a("provider", "POST", f"/medications/{m['med_id']}/stop", {"reason": "stings"}))
        call = task("frontdesk", "Tell the patient")
        seen.append(close("frontdesk", call, "waiting", check_on=(dt.date.today() + dt.timedelta(days=5)).isoformat())[0])
        ok(close("frontdesk", call, "waiting", check_on=(dt.date.today() + dt.timedelta(days=2)).isoformat()))
        ok(close("frontdesk", call, "not-done"))
        ok(close("technician", task("technician", med_list.NOT_WANTED), "not-done"))
        seen.append(chart(a, pid))
        return json.loads(re.sub(r" \(closed by [^)]*\)", "", json.dumps([seen, next_visit(a, pid)]).replace("Dr. Demo Provider", "Demo Provider").replace("Fran Front", "Demo Front").replace("Tia Tech", "Demo Tech")))
    same(both, "a refill that does not come", story)


def test_an_allergy_recorded_after_the_visit_ends_its_reminder(both):
    def story(a):
        pid, eid = new_visit(a)
        _, body = draft(a, eid, "Allergic to sulfa. Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 3 months.", [MILD])
        assert sign(a, eid, body)[-1][0] == 200
        before = chart(a, pid)
        ok(a("technician", "POST", f"/patients/{pid}/allergies", {"substance": "Sulfa"}))
        after = chart(a, pid)
        assert before != after
        return before, after
    same(both, "reminder", story)


def test_entries_with_empty_boxes_can_be_asked_about(both):
    """An allergy without a reaction, a medicine without directions: the demo's rows lacked those columns, and every question about that record failed there."""
    def story(a):
        pid, eid = new_visit(a)
        for kind, row in (("allergies", {"substance": "latex"}), ("medications", {"name": "timolol 0.5%"}), ("problems", {"description": "asthma"})):
            ok(a("technician", "POST", f"/patients/{pid}/{kind}", row))
        seen = [ok(a("provider", "POST", f"/encounters/{eid}/look-up", {"question": q})) for q in ("what is she allergic to?", "is timolol on the list?", "does she have asthma?")]
        assert all("latex" in str(x) or "timolol" in str(x) or "asthma" in str(x) for x in seen)
        return [x.get("short") for x in seen]
    same(both, "empty boxes", story)


def test_a_diagnosis_signed_later_ends_the_reminder_about_it(both):
    asthma = {"code": "J45.909", "description": "Asthma", "eye": "NA"}

    def story(a):
        pid, seen = None, []
        for say, dx in (("He has asthma. ", [MILD]), ("", [MILD, asthma])):
            pid, eid = new_visit(a, pid=pid)
            _, body = draft(a, eid, say + "Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 3 months.", dx)
            body["billing"]["icd10_codes"] = dx
            assert sign(a, eid, body)[-1][0] == 200
            seen.append(chart(a, pid))
        assert any("sthma" in t and '"open"' in t for t in seen[0]["tasks"]) and not any("sthma" in t and '"open"' in t for t in seen[1]["tasks"]), seen
        return seen
    same(both, "reminder", story)


def test_a_diagnosis_entered_by_mistake_gives_back_the_one_it_replaced(both):
    worse = {**MILD, "code": "H40.1132", "description": "Primary open-angle glaucoma, bilateral, moderate stage"}

    def story(a):
        pid, eid = new_visit(a, {"problems": [("H40.1131", MILD["description"], "OU")]})
        _, body = draft(a, eid, "Assessment: primary open angle glaucoma both eyes, moderate stage. Plan: observe. Return in 3 months.", [worse])
        body["billing"]["icd10_codes"] = [worse]
        assert sign(a, eid, body)[-1][0] == 200
        line = next(p for p in ok(a("provider", "GET", f"/patients/{pid}"))["problems"] if p["code"] == worse["code"])
        end = {"outcome": "mistake", "reason": "wrong stage"}
        refused = a("technician", "POST", f"/problems/{line['problem_id']}/end", end)[0]
        ok(a("provider", "POST", f"/problems/{line['problem_id']}/end", end))
        return refused, chart(a, pid), next_visit(a, pid)
    same(both, "mistake", story)


def test_a_diagnosis_the_staff_typed_belongs_to_the_physician_once_signed(both):
    def story(a):
        pid, eid = new_visit(a)
        bad = a("technician", "POST", f"/patients/{pid}/problems", {"description": "x", "code": "bad"})[0], a("technician", "POST", f"/patients/{pid}/medications", {"name": ""})[0]
        line = ok(a("technician", "POST", f"/patients/{pid}/problems", {"code": MILD["code"], "description": MILD["description"], "eye": "OU"}))
        _, body = draft(a, eid, "Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 3 months.", [MILD])
        body["billing"]["icd10_codes"] = [MILD]
        assert sign(a, eid, body)[-1][0] == 200
        return bad, a("technician", "POST", f"/problems/{line['problem_id']}/end", {"outcome": "resolved", "reason": "gone"})[0], chart(a, pid)
    same(both, "typed", story)
    seeded = ok(both[1]("technician", "GET", "/patients/p0"))["problems"][0]        # the demo's own patients: theirs were signed too
    assert both[1]("technician", "POST", f"/problems/{seeded['problem_id']}/end", {"outcome": "mistake", "reason": "test"})[0] == 403


def test_no_known_allergies_until_one_is_dictated(both):
    def story(a):
        pid, eid = new_visit(a)
        for name in ("allergies", "medications"):
            ok(a("technician", "POST", f"/patients/{pid}/asked", {"list": name, "shown": []}))
        seen = [chart(a, pid)]
        for say in ("No known allergies. ", "Allergic to penicillin. ", "He is allergic to penicillin. "):
            _, body = draft(a, eid, say + "Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 3 months.", [MILD])
            seen.append(chart(a, pid))
            body["billing"]["icd10_codes"] = [MILD]
            assert sign(a, eid, body)[-1][0] == 200
            seen.append(next_visit(a, pid))
            _, eid = new_visit(a, pid=pid)
        assert seen[2]["asked"]["allergies"] and not seen[4]["asked"]["allergies"], seen
        return seen, chart(a, pid)
    same(both, "asked", story)


def test_the_drug_nobody_named(both):
    def story(a):
        pid, eid = new_visit(a, {"allergies": ["faricimab"]})
        _, body = draft(a, eid, "Macula OD subretinal fluid. Intravitreal injection OD today, tolerated well. Assessment: wet AMD OD. Plan: return in 4 weeks.", [WET])
        body["billing"]["icd10_codes"] = [WET]
        assert sign(a, eid, body)[-1][0] == 200
        t = ok(a("provider", "GET", f"/patients/{pid}"))["treatments"][0]["treatment_id"]
        fill = lambda drug: a("technician", "POST", f"/treatments/{t}/fill", {"drug": drug})[0]
        out = fill("unknown"), chart(a, pid), fill("faricimab"), fill("Eylea"), chart(a, pid)
        assert "Drug warning after the injection" in json.dumps(out[-1]), out[-1]
        return out
    same(both, "drug", story)


def test_a_drug_given_today_the_patient_is_allergic_to(both):
    """The check of what goes into the eye today: in the draft, while the drug is chosen, at the signature and on the list of the next visit."""
    def story(a):
        pid, eid = new_visit(a, {"allergies": ["Eylea", "iodine"], "medications": [("brimonidine 0.2%", "OU", "bid"), ("phenelzine 15 mg", "NA", "tid")]})
        note, body = draft(a, eid, "Macula OD subretinal fluid. Eylea injection OD today, tolerated well. Assessment: wet AMD OD. Plan: return in 4 weeks.", [WET])
        body["billing"]["icd10_codes"] = [WET]
        body["treatments"] = [{"code": "67028", "eye": "OD", "drug": "Eylea", "lot": None}]
        warned = a("provider", "POST", f"/encounters/{eid}/check-meds", {"medications": [], "procedures": body["billing"]["procedures"], "treatments": body["treatments"], "diagnoses": [WET]})
        assert ":given:" in json.dumps(warned)
        done = sign(a, eid, body)
        assert done[0][0] == 422 and done[-1][0] == 200, done
        done[-1][1]["claim_review"] = []              # the demo does not bill the drug (LEFT_OUT)
        before, then = chart(a, pid), next_visit(a, pid)
        assert not any("overridden" in t for t in before["tasks"]) and "On the medication list: " in json.dumps(then), before      # it is in the eye: nothing to hold back; brimonidine beside an MAO inhibitor
        return note, warned, done, [{**x, "tasks": [t for t in x["tasks"] if "laim" not in t]} for x in (before, then)]
    same(both, "given", story)


def test_a_dose_from_the_shelf_to_the_signed_note(both):
    """The drug stock in the demo (lib/demo_stock.ts): received, taken out with the warning of the chart, signed or not, and what is asked afterwards."""
    def story(a):
        tech = lambda method, path, body=None: a("technician", method, path, body)      # noqa: E731
        box = {"product": "ranibizumab (Lucentis)", "lot": "LU-77", "expires_on": str(dt.date.today() + dt.timedelta(days=10)), "count": 5, "source": "bought"}
        out = [tech("POST", "/stock/receive", box), tech("POST", "/stock/receive", {**box, "lot": "lot lu77", "count": 1}), tech("POST", "/stock/receive", {**box, "expires_on": str(dt.date.today() + dt.timedelta(days=40))}), tech("POST", "/stock/receive", {**box, "expires_on": "2020-01-01"})]
        out = [[s, {k: v for k, v in r.items() if k in ("detail", "product", "lot", "lot_key", "left", "source")}] for s, r in out]
        lot = next(x for p in ok(tech("GET", "/stock"))["products"] if "Lucentis" in p["product"] for x in p["lots"])["lot_id"]
        mine = lambda: [[p["left"], p["news"], [x["left"] for x in p["lots"]]] for p in ok(tech("GET", "/stock"))["products"] if "Lucentis" in p["product"]]      # noqa: E731
        pid, eid = new_visit(a, {"allergies": ["Lucentis"]})
        take = lambda eye: tech("POST", f"/encounters/{eid}/draws", {"lot_id": lot, "eye": eye})[0]      # noqa: E731
        # the two answer 200 and 201 for "stored"
        out += [take("OD") < 300, take("OS") < 300, take("OS"), [{k: d[k] for k in ("eye", "drug", "lot", "warn")} for d in ok(a("provider", "GET", f"/encounters/{eid}"))["context"]["drawn"]], mine()]
        _, body = draft(a, eid, "Macula OD subretinal fluid. Lucentis injection OD today, tolerated well. Assessment: wet AMD OD. Plan: return in 4 weeks.", [WET])
        body["billing"]["icd10_codes"], body["treatments"] = [WET], [{"code": "67028", "eye": "OD", "drug": "Lucentis", "lot": None}]
        assert sign(a, eid, body)[-1][0] == 200
        here = lambda: [[x["eye"], x["drug"], x["status"], x["draw_id"]] for x in ok(tech("GET", "/stock/open"))["unused"] if x["patient_id"] == pid]      # noqa: E731
        left = here()
        out += [chart(a, pid)["treatments"], mine(), [x[:3] for x in left], tech("POST", f"/draws/{left[0][3]}/end", {"how": "given"})[0], tech("POST", f"/draws/{left[0][3]}/end", {"how": "back"}), here(), [t for t in chart(a, pid)["tasks"] if "claim-review" not in t]]
        out += [tech("POST", f"/stock/{lot}/count", {"left": 9, "shown": 5, "reason": "counted again"}), tech("POST", f"/stock/{lot}/count", {"left": 9, "shown": 4, "reason": "counted again"})[1]["left"], sorted([g["eye"], g["lot"], g["on"]] for g in ok(tech("GET", f"/stock/given?lot_id={lot}")))]
        return out
    same(both, "stock", story)


def test_a_corrected_birthday_is_checked_again(both):
    """brimonidine is ruled out under two years of age: the warnings on the chart must follow the birthday, not an answer kept from before."""
    def story(a):
        pid, _ = new_visit(a, {"medications": [("brimonidine 0.2%", "OU", "bid")]})
        first = next_visit(a, pid)
        p = ok(a("frontdesk", "GET", f"/patients/{pid}"))
        was, born = {**{k: p[k] for k in ("first_name", "last_name", "dob")}, "sex": p.get("sex") or "U"}, str(dt.date.today() - dt.timedelta(days=300))
        ok(a("frontdesk", "POST", f"/patients/{pid}/correct", {**was, "dob": born, "was": was, "reason": "typed the wrong year", "confirm": True}))
        then = next_visit(a, pid)
        assert "under 2 years" not in json.dumps(first) and "under 2 years" in json.dumps(then)
        return first, then
    same(both, "birthday", story)


def test_two_allergies_to_one_drug_and_a_lot_number_typed_at_the_same_moment(both):
    real, demo = both

    def story(a):
        pid, eid = new_visit(a, {"allergies": ["Avastin", "bevacizumab"]})
        _, body = draft(a, eid, "Macula OD subretinal fluid. Intravitreal injection OD today, tolerated well. Assessment: wet AMD OD. Plan: return in 4 weeks.", [WET])
        body["billing"]["icd10_codes"] = [WET]
        assert sign(a, eid, body)[-1][0] == 200
        t = ok(a("provider", "GET", f"/patients/{pid}"))["treatments"][0]["treatment_id"]
        fills = [("technician", "POST", f"/treatments/{t}/fill", b) for b in ({"drug": "Avastin 1.25 mg"}, {"lot": "A1"})]
        both_saved = demo.together(*fills) if a is demo else [a(*f) for f in fills]
        assert [s for s, _ in both_saved] == [200, 200], both_saved
        return chart(a, pid)
    same(both, "two allergies", story)


def test_what_the_front_desk_and_billing_see_of_a_chart(both):
    def story(a):
        pid, eid = new_visit(a, {"allergies": ["sulfa"], "problems": [("H40.1131", "POAG", "OU")]})
        _, body = draft(a, eid, "Assessment: primary open angle glaucoma both eyes. Plan: OCT optic nerve next visit. Return in 3 months.", [MILD])
        body["billing"]["icd10_codes"] = [MILD]
        assert sign(a, eid, body)[-1][0] == 200
        out = []
        for who in ("frontdesk", "biller"):
            p = ok(a(who, "GET", f"/patients/{pid}"))
            out.append([sorted(p["sections"]), {k: k in p for k in ("problems", "notes", "treatments", "claims", "allergies", "recalls")}, sorted(t["title"] for t in p["tasks"]), ["chief_complaint" in e for e in p["encounters"]],
                        [a(who, *call)[0] for call in (("GET", f"/encounters/{eid}"), ("GET", "/encounters"), ("POST", f"/patients/{pid}/problems", {"description": "x"}))]])
        return out
    same(both, "sections", story)


def test_what_the_technician_types(both):
    def story(a):
        out = []
        for typed in ({"va_sc_od": "cf@3'", "iop_od": "5.0"}, {"va_sc_od": "20/25-2", "va_cc_os": "hm", "iop_os": "14"}, {"va_sc_od": "20/5"}, {"iop_od": "140"}, {"iop_od": "abc"}, {"cornea_od": "clear"}, {"va_cc_od": "CF at 30 cm", "visual_fields_od": "full"},
                      {"refraction_od": "-2.25-0.50x90 add 2", "refraction_os": "plano"}, {"refraction_od": "-2.25 -0.50 x 190"}):
            _, eid = new_visit(a)
            status, f = a("technician", "PUT", f"/encounters/{eid}/findings", typed)
            out.append([status, {k: f.get(k) for k in typed} if status == 200 else None])
        return out
    same(both, "typed", story)


def test_glasses_measurements(both):
    """Dictated numbers are a question with lines to press; what was pressed stands beside the boxes at the next visit."""
    def story(a):
        pid, eid = new_visit(a)
        note, body = draft(a, eid, "MRx OD -2.25 -0.50 x 090 20/20, OS -1.75 DS 20/20. Assessment: glaucoma suspect both eyes. Plan: return in 1 year.", [MILD])
        body["billing"]["icd10_codes"] = [MILD]
        body["findings"] = {**body["findings"], "refraction_od": "-2.25 -0.50 x 090 20/20", "refraction_os": "-1.75 sphere 20/20"}
        asked = ok(listed(a, eid, body))              # the signing window: the server offers a prescription, the demo has none (LEFT_OUT)
        assert bool(asked["glasses"]) == isinstance(a, Real), asked
        body["medication_list"] = {"shown": asked["shown"], "answers": []}
        done = sign(a, eid, body)
        assert done[-1][0] == 200, done
        again = ok(a("provider", "POST", "/encounters", {"patient_id": pid}))["encounter_id"]
        last = ok(a("provider", "GET", f"/encounters/{again}"))["context"]["last_refraction"]
        assert last["od"] == "-2.25 -0.50 x 090 20/20" and "refraction" in json.dumps(note["review"])
        return {"note": note, "signed": done, "last": last}
    same(both, "glasses", story)


def test_the_patient_who_comes_back_unchanged(both):
    def story(a):
        pid, eid = new_visit(a, {"problems": [("H40.1132", "Primary open-angle glaucoma, bilateral, moderate stage", "OU")]})
        _, body = draft(a, eid, "Cornea clear both eyes. Lens 2+ nuclear sclerosis right eye. Macula flat both eyes. Cup to disc 0.6 both eyes. Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 4 months.", [MILD])
        first = sign(a, eid, body)[-1][0]
        _, eid = new_visit(a, pid=pid)
        _, body = draft(a, eid, "Exam unchanged from last visit except cup to disc right eye 0.7. Assessment: primary open angle glaucoma both eyes. Plan: observe. Return in 4 months.", [MILD])
        r = ok(a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": 0, "source_draft_version": 1, "content": {k: body[k] for k in NOTE[1:]}, "review_decisions": [], "request_id": str(uuid.uuid4())}))
        item = next(i for i in r["review"]["items"] if i["field"] == "findings[unchanged]")
        item["last"].pop("provider")                              # the demo's physician has another name
        for x in item["lines"]:
            for e in ("od", "os") if x["eye"] == "OU" else (x["eye"].lower(),):
                body["findings"][f"{x['structure']}_{e}"] = x["words"]
        ok(a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": 1, "source_draft_version": 1, "content": {k: body[k] for k in NOTE[1:]}, "review_decisions": [], "request_id": str(uuid.uuid4())}))
        done = sign(a, eid, {**body, "working_revision": 2})[-1]
        _, eid = new_visit(a, pid=pid)
        c = ok(a("provider", "GET", f"/encounters/{eid}"))["context"]["last_exam"]
        return first, item, done[0], {k: c[k] for k in ("findings", "since", "amended")}, ok(a("provider", "POST", "/diagnosis-codes", {"assessment": "primary open angle glaucoma both eyes", "problems": [{"code": "H40.1132", "description": "", "eye": "OU"}]}))
    same(both, "comes back unchanged", story)
    last = story(both[0])
    assert last[1]["lines"] and last[2] == 200 and last[3]["since"]["cornea_od"] and "optic_nerve_od" not in last[3]["since"] and last[4]["codes"][0]["code"] == "H40.1132"


def test_words_added_to_an_edited_note(both):
    def story(a):
        first = "Cornea clear both eyes. Lens OD 2+ NS. Assessment: glaucoma suspect OU. Plan: continue latanoprost. Return in 6 months."
        _, eid = new_visit(a, {"medications": [("latanoprost 0.005%", "OU", "qHS")]})
        note, body = draft(a, eid, first)
        mine = {k: body[k] for k in NOTE[1:]} | {"findings": {**body["findings"], "lens_od": "1+ NS"}}
        save = lambda at: a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": at, "source_draft_version": 1, "content": mine, "review_decisions": [], "request_id": str(uuid.uuid4())})  # noqa: E731
        out = [save(0), a("provider", "POST", f"/encounters/{eid}/add-words", {"transcript": first + " Macula flat both eyes. Lens OD 3+ NS. Start timolol 0.5% OU twice daily.", "draft_version": 1, "working_revision": 1})]
        out += [a("provider", "GET", f"/encounters/{eid}/physician-draft"), save(0)]
        assert [x[0] for x in out] == [200, 200, 200, 409]
        return out
    same(both, "added words", story)


def test_a_new_note_keeps_what_the_physician_corrected(both):
    """The timolol corrected to the left eye and the follow-up changed, one more finding, a new note: both come back; and the same with words that speak against one of them."""
    def story(a):
        _, eid = new_visit(a)
        first = "Lids normal both eyes. Cornea clear both eyes. Assessment: glaucoma both eyes, mild. Plan: observe. Start timolol 0.5% twice daily both eyes. Return in 4 months."
        note = ok(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": first}))
        content = {**{k: note[k] for k in NOTE[1:]}, "follow_up": "Return in 6 months", "medications": [{**m, "eye": "OS"} for m in note["medications"]]}
        out = [a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"source_draft_version": 1, "expected_revision": 0, "request_id": str(uuid.uuid5(uuid.NAMESPACE_URL, eid)), "content": content, "review_decisions": []})]
        out.append(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": first, "working_revision": 7}))      # not the note on the screen
        for k, more in enumerate((" Pupils round and reactive both eyes.", " Timolol both eyes twice daily.")):
            out.append(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": first + more, "working_revision": k + 1}))
            assert ok(out[-1])["kept"]["working"]["revision"] == k + 2
        return [*out, a("provider", "GET", f"/encounters/{eid}/physician-draft")]
    same(both, "a new note after corrections", story)


def test_instructions_pressed_at_the_assistant(both):
    """Before the note, after it, and when the note is made again (backend/app/told.py)."""
    def story(a):
        words = "Cornea clear both eyes. Assessment: glaucoma suspect OU. Plan: continue latanoprost. Order OCT macula, right eye. Return in 6 weeks."
        pid, eid = new_visit(a, {"medications": [("latanoprost 0.005%", "OU", "qHS")]})
        out = [a("provider", "POST", f"/encounters/{eid}/process", {"transcript": words, "told": ["Order OCT macula, right eye.", "Return in 6 weeks."]})]
        note = ok(out[0])
        assert note["told"] and note["orders"] and "Order OCT" not in note["transcript"]
        out.append(a("provider", "POST", f"/encounters/{eid}/told", {"words": "Prescribe timolol 0.5% twice a day right eye.", **{k: note[k] for k in ("orders", "medications", "follow_up")}}))
        row = ok(out[1])["rows"][0]
        content = {**{k: note[k] for k in NOTE[1:]}, "medications": [*note["medications"], {k: row[k] for k in ("name", "eye", "sig")}], "told": [*note["told"], "Prescribe timolol 0.5% twice a day right eye."]}
        out.append(a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": 0, "source_draft_version": 1, "content": content, "review_decisions": [], "request_id": str(uuid.uuid4())}))
        out.append(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": note["transcript"] + " Macula flat both eyes."}))
        assert len(ok(out[-1])["told"]) == 3
        return out
    same(both, "told the assistant", story)


def test_a_fact_told_to_the_assistant(both):
    """backend/app/told_facts.py: what one press would enter, the same words once it stands on the list, and a note made anew that keeps them."""
    def story(a):
        words = "Cornea clear both eyes. Assessment: dry eye both eyes. Plan: warm compresses. Return in 6 weeks."
        pid, eid = new_visit(a, {"allergies": ["sulfa"]})
        note = ok(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": words}))
        out = [a("provider", "POST", f"/encounters/{eid}/fact", {"words": w}) for w in ("He is allergic to brimonidine, it gave him red eyes.", "He is allergic to sulfa.", "He has asthma.", "His mother has asthma.", "Is he allergic to penicillin?")]
        assert [len(ok(x)["rows"]) for x in out] == [1, 0, 1, 0, 0]
        said = "He is allergic to brimonidine, it gave him red eyes."
        out.append(a("provider", "POST", f"/encounters/{eid}/check-meds", {"medications": [{"name": "brimonidine", "eye": "OD", "sig": "twice a day"}], "told": [said]}))
        assert any(x["severity"] == "stop" for x in ok(out[-1]))
        out.append(a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": 0, "source_draft_version": 1, "content": {**{k: note[k] for k in NOTE[1:]}, "told": [said]}, "review_decisions": [], "request_id": str(uuid.uuid4())}))
        out.append(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": words + " Macula flat both eyes."}))
        return out
    same(both, "a fact told to the assistant", story)


def test_a_plan_saved_and_used_at_the_next_patient(both):
    """backend/app/own_plans.py: kept, listed, used beside another chart, renamed, replaced, deleted."""
    def story(a):
        body = lambda n: {**{k: n[k] for k in ("orders", "medications", "follow_up")}, "plan_text": n["findings"]["plan_text"], "assessment_text": n["findings"]["assessment_text"]}      # noqa: E731
        say = ("Cornea with 2 plus punctate staining both eyes. Assessment: dry eye syndrome both eyes. Plan: start Restasis one drop twice a day both eyes. Start erythromycin ointment at bedtime both eyes. "
               "Warm compresses twice a day. Order meibography both eyes. Return in 6 weeks.")
        _, one = new_visit(a)
        note = ok(a("provider", "POST", f"/encounters/{one}/process", {"transcript": say}))
        note["medications"] = [{"name": "Restasis", "eye": "OU", "sig": "one drop twice a day"}, {"name": "erythromycin ointment", "eye": "OU", "sig": "at bedtime"}]      # as pressed by the physician
        out = [a("provider", "GET", "/own-plans"), a("provider", "POST", f"/encounters/{one}/keep-plan", body(note))]
        assert len(ok(out[1])["rows"]) == 5
        rows = [{k: v for k, v in r.items() if k not in ("label", "tick")} for r in out[1][1]["rows"]]
        keep = lambda **k: a("provider", "POST", "/own-plans", {"encounter_id": one, "name": "my dry eye plan", "rows": rows, **k})      # noqa: E731
        out += [keep(), keep(), keep(name="Wet eyes", rows=[{"list": "plan", "text": "Tell her daughter."}])]
        out += [keep(replaces=out[3][1]["detail"]["plan_id"]), a("provider", "GET", "/own-plans")]
        plan = ok(out[-1])[0]["plan_id"]
        _, two = new_visit(a, {"medications": [("Restasis 0.05%", "OU", "BID")], "allergies": ["erythromycin"]})
        use = lambda **k: a("provider", "POST", f"/encounters/{two}/use-plan", {"plan_id": plan, "eye": "OU", "transcript": "Return in 3 months.", **k})      # noqa: E731
        out.append(use())
        assert len(ok(out[-1])["out"]) == 2 and any(r["said"] for r in out[-1][1]["rows"])
        note = ok(a("provider", "POST", f"/encounters/{two}/process", {"transcript": "Cornea clear both eyes. Assessment: dry eye syndrome both eyes."}))
        out.append(use(transcript="", **body(note)))
        got = [r for r in ok(out[-1])["rows"] if r["tick"]]
        content = {**{k: note[k] for k in NOTE[1:]}, "orders": [{k: r["row"][k] for k in ("kind", "title", "eye")} for r in got if r["row"]["list"] == "orders"], "told": [r["told"] for r in got]}
        assert content["orders"]
        out.append(a("provider", "PUT", f"/encounters/{two}/physician-draft", {"expected_revision": 0, "source_draft_version": 1, "content": content, "review_decisions": [], "request_id": str(uuid.uuid4())}))
        out += [a("provider", "POST", f"/own-plans/{plan}/rename", {"name": "Dry eye, step 2"}), a("provider", "GET", "/own-plans"), a("provider", "POST", f"/own-plans/{plan}/remove", {}), a("provider", "GET", "/own-plans"), use()]
        assert out[-1][0] == 404 and ok(out[-2]) == []
        return out
    same(both, "a doctor's own plan", story)


def test_what_the_doctor_usually_writes(both):
    """backend/app/usual.py: the same habit after the same three signed visits (the demo has made-up notes of its own behind them: lib/demo_usual.ts).
    Return visits are left out: only the six most frequent are offered, and the other tests here have signed many."""
    def story(a):
        out = []
        for k in range(3):
            _, eid = new_visit(a)
            _, body = draft(a, eid, "Lids with meibomian gland dysfunction both eyes. Assessment: dry eye syndrome both eyes. Plan: Blink often at the computer. Return in 7 weeks.", [{"code": "H04.123", "description": "Dry eye syndrome of bilateral lacrimal glands", "eye": "OU"}])
            body["medications"] = [{"name": "Xiidra 5%", "eye": "OU", "sig": "one drop twice a day"}]
            assert sign(a, eid, body)[-1][0] == 200
            got = ok(a("provider", "GET", "/usual-choices"))
            out.append([[d for d in got["directions"] if d["name"] == "Xiidra 5%"], [x for x in got["lines"] if "Blink" in x["text"]]])
        assert out[1] == [[], []] and [len(x) for x in out[2]] == [1, 1] and a("frontdesk", "GET", "/usual-choices")[0] == 403
        return out
    same(both, "what the doctor usually writes", story)


def test_corrections_of_the_finished_note(both):
    """backend/app/corrections.py: a row for the note, and none for an instruction about a drug on the list."""
    def story(a):
        pid, eid = new_visit(a, {"medications": [("timolol 0.5%", "OU", "BID")]})
        note = ok(a("provider", "POST", f"/encounters/{eid}/process", {"transcript": "Macula flat both eyes. Assessment: glaucoma both eyes, mild. Plan: Order OCT optic nerve both eyes. Return in 4 months."}))
        out = [a("provider", "POST", f"/encounters/{eid}/correct", {"words": w, "note": {k: note[k] for k in NOTE[1:]}}) for w in ("Cancel the OCT.", "Return in 3 months instead.", "Stop timolol.")]
        assert [len(ok(x)["found"]) for x in out] == [1, 1, 0]
        return out
    same(both, "corrections", story)


def test_a_note_for_the_next_visit(both):
    """Said at one visit, shown at the next until Done; the allergy in one counts in the drug check and is not forgotten with Done (app/next_time.py)."""
    def story(a):
        said = ["do gonioscopy", "he told me he is allergic to sulfa", "hates the chin rest"]
        ids = [str(uuid.uuid4()) for _ in said]
        rows = lambda r: [r[0], [{k: v for k, v in n.items() if k not in ("next_id", "written_at", "by", "ended_by_name")} for n in r[1]["next_time"]] if r[0] == 200 else r[1]["detail"] if isinstance(r[1]["detail"], str) else r[1]["detail"]["message"]]      # noqa: E731
        press = lambda n, do, eid, role="provider": rows(a(role, "POST", f"/next-time/{ids[n]}", {"do": do, "encounter_id": eid}))      # noqa: E731
        at = lambda eid: rows((200, ok(a("provider", "GET", f"/encounters/{eid}"))["context"]))      # noqa: E731
        pid, eid = new_visit(a)
        out = [rows(a("provider", "POST", f"/encounters/{eid}/next-time", {"next_id": i, "words": w})) for i, w in zip(ids, said)]
        out += [rows(a("provider", "POST", f"/encounters/{eid}/next-time", {"next_id": str(uuid.uuid4()), "words": "Do gonioscopy."})), press(2, "take back", eid)]
        out.append(ok(a("provider", "POST", f"/encounters/{eid}/check-meds", {"medications": [{"name": "Sulfacetamide", "sig": "four times a day", "eye": "OD"}]})))
        _, body = draft(a, eid, "Lens OS clear. Assessment: dry eye. Plan: artificial tears.", [MILD])
        out += [sign(a, eid, body), at(eid)]
        _, two = new_visit(a, pid=pid)
        out += [at(two), press(0, "again", two), press(0, "open", two), press(0, "done", two, "technician"), press(0, "done", two), a("provider", "POST", f"/encounters/{two}/cancel", {"reason": "opened twice", "seen": ["measurements"]})[0]]
        _, three = new_visit(a, pid=pid)
        out += [at(three), press(1, "done", three), press(1, "take back", three), press(0, "done", None), press(2, "open", three), at(three)]
        return [out, chart(a, pid), rows((200, ok(a("provider", "GET", f"/patients/{pid}"))))]
    same(both, "next time", story)


def test_a_note_for_the_next_visit_said_again_and_dictated(both):
    """The same words at the next visit take the place of the old ones, the dictation keeps every word, and an allergy in one still warns after Done."""
    def story(a):
        seen = lambda r: [r[0], [{k: v for k, v in n.items() if k not in ("next_id", "written_at", "by", "ended_by_name")} for n in r[1]["next_time"]] if r[0] == 200 else None]      # noqa: E731
        keep = lambda eid, words: (i := str(uuid.uuid4()), a("provider", "POST", f"/encounters/{eid}/next-time", {"next_id": i, "words": words}))      # noqa: E731
        at = lambda eid: seen((200, ok(a("provider", "GET", f"/encounters/{eid}"))["context"]))      # noqa: E731
        pid, one = new_visit(a)
        out = [seen(keep(one, w)[1]) for w in ("do gonioscopy", "If the pressure is < 12, stop timolol", "If the pressure is > 12, stop timolol", "remember he is allergic to sulfa")]
        text = "Lens OS clear. Assessment: dry eye. Plan: artificial tears. Remind me next visit to do gonioscopy."
        out.append(seen(keep(one, "dilate him")[1]))
        made = ok(a("provider", "POST", f"/encounters/{one}/process", {"transcript": text}))
        out += [made.get("transcript"), made["findings"]]
        _, body = draft(a, one, text, [MILD])
        out += [sign(a, one, body), at(one)]
        _, two = new_visit(a, pid=pid)
        mine, r = keep(two, "Do gonioscopy.")
        out += [seen(r), seen(a("provider", "POST", f"/next-time/{mine}", {"do": "take back", "encounter_id": two}))]
        keep(two, "Do gonioscopy")
        sulfa = next(n["next_id"] for n in ok(a("provider", "GET", f"/encounters/{two}"))["context"]["next_time"] if "sulfa" in n["words"])
        out.append(seen(a("technician", "POST", f"/next-time/{sulfa}", {"do": "done", "encounter_id": two})))
        out.append(ok(a("provider", "POST", f"/encounters/{two}/check-meds", {"medications": [{"name": "Sulfacetamide", "sig": "four times a day", "eye": "OD"}]})))
        out += [at(one), at(two), at(new_visit(a, pid=pid)[1])]
        return [out, chart(a, pid)]
    same(both, "next time, said again", story)


def test_two_tabs_never_hide_the_newest_edits_or_a_new_warning(both):
    """The demo keeps the last answer about a working copy: one that was on its way while something changed must not be kept as the newest."""
    demo = both[1]
    pid, eid = new_visit(demo)
    path, chart_path = f"/encounters/{eid}/physician-draft", f"/patients/{pid}"
    _, body = draft(demo, eid, "Assessment: primary open angle glaucoma both eyes. Plan: start timolol 0.5% OU twice daily. Return in 3 months.", [MILD])
    save = lambda at, plan: ("provider", "PUT", path, {"expected_revision": at, "source_draft_version": 1, "review_decisions": [], "request_id": str(uuid.uuid4()),  # noqa: E731
                                                       "content": {k: body[k] for k in NOTE[1:]} | {"findings": {**body["findings"], "plan_text": plan}}})
    ok(demo(*save(0, "First.")))
    ok(demo("technician", "POST", chart_path + "/allergies", {"substance": "latex"}))       # the kept answer is out of date
    read, saved = demo.together(("provider", "GET", path, None), save(1, "Second, the important one."))
    assert ok(read) and ok(saved)["working"]["revision"] == 2
    assert ok(demo("provider", "GET", path))["working"]["content"]["findings"]["plan_text"] == "Second, the important one."
    ok(demo("technician", "POST", chart_path + "/allergies", {"substance": "iodine"}))
    demo.together(("provider", "GET", path, None), ("technician", "POST", chart_path + "/problems", {"description": "Asthma", "code": "J45.909"}))
    assert any("timolol" in i["item_id"] for i in ok(demo("provider", "GET", path))["review"]["items"])


def test_an_injection_an_amendment_and_a_corrected_claim(both):
    def story(a):
        pid, eid = new_visit(a)
        note, body = draft(a, eid, "Macula OD subretinal fluid. Eylea injection OD today, tolerated well. Assessment: wet AMD OD. Plan: return in 4 weeks.", [WET])
        body["billing"]["icd10_codes"] = [WET]
        done = sign(a, eid, body)                     # nobody said which drug: a task for the staff
        assert done[-1][0] == 200, done
        claim = done[-1][1]["claim"]
        done[-1][1]["claim_review"] = []              # the demo does not bill the drug (LEFT_OUT)
        amended = a("provider", "POST", f"/encounters/{eid}/amend", {"text": "Correction: it was the right eye, faricimab."})[1]
        lines = [{k: c[k] for k in ("code", "description", "modifiers")} for c in claim["cpt_codes"]]
        wrong = a("biller", "POST", f"/claims/{claim['claim_id']}/correct", {"cpt_codes": [{"code": "6702", "description": "x", "modifiers": []}], "icd10_codes": [WET], "reason": "wrong code"})
        assert wrong[0] != 200, (type(a), wrong)
        right = ok(a("biller", "POST", f"/claims/{claim['claim_id']}/correct", {"cpt_codes": [{**lines[0], "code": "92012", "description": "Eye exam, intermediate"}, *lines[1:]], "icd10_codes": [WET], "reason": "intermediate exam"}))
        return note, done, amended["content"], wrong[0], float(right["total_charges"]), [c["code"] for c in right["cpt_codes"]], [t for t in chart(a, pid)["tasks"] if '"clinical"' in t], next_visit(a, pid)
    same(both, "injection", story)


def test_prices_and_code_search(both):
    real, demo = ([{x["code"]: float(x["price"]) for x in ok(a("admin", "GET", "/clinic/prices")) if x.get("price") is not None} for a in both])
    assert demo and {k: real.get(k) for k in demo} == demo
    for q, assessment in (("", "Primary open angle glaucoma, mild, both eyes."), ("H40.11", ""), ("dry eye right", "")):
        same(both, q or assessment, lambda a: a("provider", "POST", "/diagnosis-codes", {"q": q, "assessment": assessment}))
    same(both, "billing codes", lambda a: a("provider", "GET", "/billing-codes"))


def test_dictated_words_that_are_in_no_note_yet(both):
    """Kept while they are spoken, never overwritten by an older window, gone with the note, never signed or cancelled over in silence (app/spoken_words.py)."""
    def story(a):
        first, more = "Cornea clear both eyes. Assessment: glaucoma suspect OU. Plan: return in 6 months.", " Start timolol 0.5% OU twice daily."
        _, eid = new_visit(a)
        put = lambda words, rev=0, version=0: a("provider", "PUT", f"/encounters/{eid}/spoken-words", {"words": words, "expected_revision": rev, "draft_version": version})  # noqa: E731
        get = lambda: a("provider", "GET", f"/encounters/{eid}/spoken-words")  # noqa: E731
        out = [get(), put("Cornea clear"), put(first, 1), put("Another window", 1), get()]
        _, body = draft(a, eid, first, [MILD])
        out += [get(), put(first, 2), put(first + more, get()[1]["revision"], 1), sign(a, eid, body), a("provider", "POST", f"/encounters/{eid}/cancel", {"reason": "Duplicate visit"})]
        assert out[8][-1][1]["detail"]["code"] == "words_elsewhere" and "dictated words" in out[9][1]["detail"]["has"], out[8:]
        out += [put("", get()[1]["revision"], 1), get(), sign(a, eid, body)[-1], put("late", 9, 1), get()]
        assert [x[0] for x in out[:8] + out[9:]] == [200, 200, 200, 409, 200, 200, 409, 200, 409, 200, 200, 200, 409, 409], out[9:]
        return out
    same(both, "spoken words", story)


def test_words_dictated_into_the_wrong_chart(both):
    """The question, the list and the move (app/wrong_chart.py): the words are in one chart only, a note made of them is not shown any more, and what is saved afterwards goes on counting."""
    def story(a):
        said, own = "This is Mrs. Quimberly, a 45 year old woman. Cornea OD inferior thinning. Assessment: keratoconus right eye.", "Lens clear both eyes. Assessment: dry eye both eyes. Plan: warm compresses."
        pid, eid = new_visit(a)
        _, other = new_visit(a, pid=ok(a("frontdesk", "POST", "/patients?confirm_new=true", {"first_name": "Lucia", "last_name": "Quimberly", "dob": "1981-05-05"}))["patient_id"])
        post = lambda what, body, at=eid: a("provider", "POST", f"/encounters/{at}/{what}", body)  # noqa: E731
        kept = lambda at: a("provider", "GET", f"/encounters/{at}/spoken-words")[1]  # noqa: E731
        put = lambda words, at=eid, version=0: a("provider", "PUT", f"/encounters/{at}/spoken-words", {"words": words, "expected_revision": kept(at)["revision"], "draft_version": version})  # noqa: E731
        lists = lambda named="": [x[1] | {"visits": [v for v in x[1]["visits"] if v["encounter_id"] == other]} for x in [post("move-words", {"text": said, "named": named})]]  # noqa: E731
        out = [post("whose", {"text": own}), post("whose", {"text": said}), post("process", {"transcript": said, "chart_ok": []}), lists(), lists("Zebulon Xanthopoulos")]
        ids = [m["id"] for m in out[1][1]["marks"]]
        assert len(ids) == 2 and out[2][0] == 409 and out[3][0]["visits"][0]["named"], out[:4]
        _, body = draft(a, eid, own + "\n" + said, [])
        out += [a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": 0, "source_draft_version": 1, "review_decisions": [], "request_id": str(uuid.uuid4()), "content": {k: body[k] for k in NOTE[1:]}})[0]]
        a("provider", "POST", f"/patients/{pid}/allergies", {"substance": "Sulfa"})
        out += [lists(), put(own + "\n" + said, version=0), put("Vision good.", other)]
        out += [post("move", {"text": own + "\n" + said, "start": 0, "to": eid, "expected_revision": 0}), post("move", {"text": "Something else.", "start": 0, "to": other, "expected_revision": 99})]
        out += [post("move", {"text": own + "\n" + said, "start": len(own) + 1, "to": other, "expected_revision": kept(eid)["revision"]}), kept(eid), kept(other)]
        out += [a("provider", "GET", f"/encounters/{eid}/physician-draft"), a("provider", "GET", f"/encounters/{eid}")[1]["notes"]]
        assert out[-4]["words"] == own and out[-3]["words"].endswith(said) and out[-1] == [], out[-5:]
        out += [post("whose", {"text": out[-3]["words"]}, other), put("Wrong patient. Lens clear.")]
        out += [post("move", {"text": "Wrong patient. Lens clear.", "start": 0, "to": other, "expected_revision": kept(eid)["revision"]}), kept(eid), kept(other), post("whose", {"text": "Wrong patient. Lens clear."}, other), post("whose", {"text": "Wrong patient. Lens clear."})]
        # another window still shows what was moved away: not kept here again, no note of it, until the physician says that it belongs here
        out += [put(said), put(own + " " + said), post("whose", {"text": said}), post("process", {"transcript": said, "chart_ok": None}), put("Vision good both eyes.")]
        assert [x[0] for x in out[-5:]] == [409, 409, 200, 409, 200] and out[-3][1]["marks"][0]["kind"] == "moved", out[-5:]
        out += [post("move", {"text": "Vision good both eyes. " + said, "start": 0, "to": other, "expected_revision": kept(eid)["revision"], "draft_version": 1}), post("move", {"text": "Vision good both eyes.\n" + said, "start": 23, "to": other, "expected_revision": kept(eid)["revision"], "draft_version": 0}), kept(eid), kept(other)]
        # what was done on this chart meanwhile is named
        reminder = {"kind": "reminder", "item": uuid.uuid4().hex[:16], "text": "check the angle"}
        out += [a("provider", "PUT", f"/encounters/{eid}/assistant-kept", reminder)[0], a("provider", "POST", f"/patients/{pid}/asked", {"list": "medications", "shown": []})[0]]
        box = ok(a("technician", "POST", "/stock/receive", {"product": "faricimab (Vabysmo)", "lot": "4471", "expires_on": str(dt.date.today() + dt.timedelta(days=90)), "count": 2, "source": "bought"}))
        dose = ok(a("technician", "POST", f"/encounters/{eid}/draws", {"lot_id": box["lot_id"], "eye": "OS"}))
        entered = post("move-words", {"text": said})[1]
        ok(a("technician", "POST", f"/draws/{dose['draw_id']}/end", {"how": "back"}))
        out += [sorted((x["kind"], x["text"]) for x in entered["entered"]), entered["pressed"]]
        assert ("reminder", "check the angle") in out[-2] and ("asked", "medications gone through with the patient") in out[-2] and "lot 4471" in str(out[-2]), out[-2]
        a("provider", "PUT", f"/encounters/{eid}/assistant-kept", {"kind": "reminder", "item": reminder["item"], "done": True})
        put("")
        _, body = draft(a, eid, own, [MILD])      # numbers go on: nothing that went means anything again
        save = {"source_draft_version": 2, "review_decisions": [], "request_id": str(uuid.uuid4()), "content": {k: body[k] for k in NOTE[1:]}}
        out += [a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": 0, **save}), a("provider", "PUT", f"/encounters/{eid}/physician-draft", {"expected_revision": 0, **save}), sign(a, eid, body | {"working_revision": 2})[-1]]
        assert [x[0] for x in out[-3:]] == [200, 200, 200], out[-3:]
        out += [post("move", {"text": said, "start": 0, "to": eid, "expected_revision": 0}, other)]
        return out
    same(both, "the wrong chart", story)


def test_a_patient_checks_in_on_the_tablet(both):
    """The demo's tablet: the same questions, lines, press and drug checks as the server's (app/tablet.py)."""
    PICK = ("state", "contact", "seen")
    def story(a):      # noqa: E306
        if isinstance(a, Real):
            ok(a("admin", "PUT", "/clinic/tablet", {"on": True}))
        ok(a("admin", "PUT", "/clinic/consents", {"on": False}))      # the forms have a story of their own below
        tab = lambda method, path, body=None, key="": (r.status_code, r.json()) if isinstance(a, Real) and (r := a.c.request(method, "/tablet" + path, headers={"Authorization": f"Bearer {key}"}, json=body)) is not None else a("tablet:" + key, method, "/tablet" + path, body)      # noqa: E731
        pid, old = new_visit(a, {"medications": [("Latanoprost 0.005%", "OU", "at bedtime"), ("Warfarin 5 mg", "NA", "daily")], "allergies": ["penicillin"], "problems": [("I10", "High blood pressure", "NA")]})
        ok(a("provider", "POST", f"/encounters/{old}/cancel", {"reason": "opened by mistake", "seen": ["measurements"]}))
        doctor = ok(a("frontdesk", "GET", "/providers"))[0]["user_id"]
        soon = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
        booked = ok(a("frontdesk", "POST", "/appointments?confirm_second=true", {"patient_id": pid, "provider_id": doctor, "starts_at": soon, "reason": "pressure check"}))["appointment_id"]
        eid = ok(a("frontdesk", "POST", f"/appointments/{booked}/check-in"))["encounter"]["encounter_id"]
        row = lambda: next(x for x in ok(a("frontdesk", "GET", "/appointments")) if x["appointment_id"] == booked)["tablet"]      # noqa: E731
        code = row()["code"]
        out = [row()["state"], tab("POST", "/start", {"code": "12"})]
        token = ok(tab("POST", "/start", {"code": code}))["token"]
        out.append(tab("POST", "/open", {"dob": "1957-03-15"}, token))
        known = ok(tab("POST", "/open", {"dob": "1957-03-14"}, token))
        key, ids = known.pop("key"), {x["name"]: x["id"] for x in known["medications"]} | {x["substance"]: x["id"] for x in known["allergies"]}
        out += [{**known, "medications": [x["name"] for x in known["medications"]], "allergies": [x["substance"] for x in known["allergies"]]}, row()["state"]]
        look = lambda: (r := ok(a("technician", "GET", f"/patients/{pid}/history?visit={eid}")), [[x["kind"], x["text"]] for x in (r["checkin"] or {"rows": []})["rows"]], r["tablet"] and r["tablet"]["state"], r["history"] and [r["history"]["said"], r["history"]["lines"], r["history"]["from_patient"]], len(r["earlier"]))      # noqa: E731
        out.append(look()[1:])
        said = {"contact": {"phone": "214-555-0199", "needs_interpreter": False}, "insurance": "changed", "reason": "sudden loss of vision in the right eye", "meds_added": [{"name": "Timolol", "how": "twice a day", "eye": "OD"}, {"name": "Aspirin 81 mg"}], "meds_off": [ids["Warfarin 5 mg"]],
                "allergies_added": [{"substance": "sulfa", "reaction": "hives"}], "allergies_wrong": [ids["penicillin"]],
                "history": {"health": ["pressure", "lung"], "eyes_none": True, "operations": [{"what": "cataract", "eye": "OS"}], "family": [{"what": "glaucoma", "who": ["mother"]}], "social": {"smoking": "never"}, "other": "gout"}}
        out += [tab("PUT", "/answers", {"reason": 5}, key)[0], ok(tab("PUT", "/answers", said, key)), look()[1:], ok(tab("POST", "/done", None, key)), tab("PUT", "/answers", said, key), {k: row()[k] for k in PICK}]
        drugs = lambda: ok(a("provider", "POST", f"/encounters/{eid}/check-meds", {"medications": [{"name": "Acetazolamide 250 mg", "sig": "twice a day", "eye": "NA"}, {"name": "Timolol 0.5%", "sig": "twice a day", "eye": "OU"}]}))      # noqa: E731
        out += [drugs(), tab("POST", "/done", None, key)]      # asked again: the first answer got lost
        now = look()[0]["checkin"]
        out.append(a("technician", "POST", f"/tablet-checkins/{now['checkin_id']}/review", {"keep": [], "state": "x"}))
        keep = [x["id"] for x in now["rows"] if x["text"] != "gout"]
        ok(a("technician", "POST", f"/tablet-checkins/{now['checkin_id']}/review", {"keep": keep, "state": now["state"]}))
        out += [look()[1:], drugs(), ok(a("frontdesk", "POST", f"/tablet-checkins/{now['checkin_id']}/contact", {"keep": ["phone"], "state": row()["contact_state"]})), {k: row()[k] for k in PICK}]
        c = ok(a("provider", "GET", f"/patients/{pid}"))
        out += [c["phone"], [[m["name"], m.get("use_kind"), m.get("use_words")] for m in sorted(c["medications"], key=lambda m: m["name"])], sorted(p["description"] for p in c["problems"]), next(e for e in c["encounters"] if e["encounter_id"] == eid)["chief_complaint"], chart(a, pid)]
        # written by the staff, and answers nobody looks at: one task at signing
        h1 = look()[0]["history"]
        new = {"after": h1["history_id"], "said": {**h1["said"], "family_none": False, "family": []}}
        ok(a("technician", "POST", f"/patients/{pid}/history", new))
        out += [look()[1:], a("technician", "POST", f"/patients/{pid}/history", new)]
        code = ok(a("frontdesk", "POST", f"/encounters/{eid}/tablet"))["code"]
        known = ok(tab("POST", "/open", {"dob": "1957-03-14"}, ok(tab("POST", "/start", {"code": code}))["token"]))
        out.append([known["history"], known["answers"]])
        ok(tab("PUT", "/answers", {"contact": {"phone": "214-555-0111"}, "allergies_added": [{"substance": "latex"}]}, known["key"]))
        ok(tab("POST", "/done", None, known["key"]))
        ok(a("technician", "PUT", f"/encounters/{eid}/findings", BASE))
        _, body = draft(a, eid, "Lens OS clear. Assessment: dry eye. Plan: artificial tears. Return in 3 months.", [MILD])
        out += [sign(a, eid, body)[-1][0], chart(a, pid)]
        # the next visit: what nobody has looked at stands in the boxes, a tablet is put down in the middle, the front desk ends it, the visit is cancelled
        def come():
            b = ok(a("frontdesk", "POST", "/appointments?confirm_second=true", {"patient_id": pid, "provider_id": doctor, "starts_at": soon, "reason": "floaters"}))["appointment_id"]
            return b, ok(a("frontdesk", "POST", f"/appointments/{b}/check-in"))["encounter"]["encounter_id"]
        def opened(eid):
            k = ok(tab("POST", "/open", {"dob": "1957-03-14"}, ok(tab("POST", "/start", {"code": ok(a("frontdesk", "POST", f"/encounters/{eid}/tablet"))["code"]}))["token"]))
            return k.pop("key"), {x: k[x] for x in ("history", "answers", "mine", "contact")}
        booked, eid = come()
        key, known = opened(eid)
        meds = {m["name"]: m["med_id"] for m in ok(a("provider", "GET", f"/patients/{pid}"))["medications"]}
        out += [known, ok(tab("PUT", "/answers", {**known["answers"], "meds_added": [{"name": "warfarin"}]}, key)), look()[1:], {k: row()[k] for k in PICK}]
        key, known = opened(eid)
        out += [known, {k: row()[k] for k in PICK}]
        assert meds
        ok(tab("PUT", "/answers", {**known["answers"], "contact": {"phone": "214-555-0133"}}, key))
        now = look()[0]["checkin"]
        ok(a("technician", "POST", f"/tablet-checkins/{now['checkin_id']}/review", {"keep": [x["id"] for x in now["rows"]], "state": now["state"]}))
        out += [look()[1:], tab("PUT", "/answers", {}, key), {k: row()[k] for k in PICK}]
        ok(a("provider", "POST", f"/encounters/{eid}/cancel", {"reason": "left early"}))
        out.append(chart(a, pid))
        booked, eid = come()
        key, known = opened(eid)
        ok(tab("PUT", "/answers", {"allergies_added": [{"substance": "NKDA"}, {"substance": "iodine"}]}, key))
        ok(a("frontdesk", "POST", f"/appointments/{booked}/status", {"status": "left"}))
        out += [known, tab("PUT", "/answers", {}, key), look()[1:], {k: row()[k] for k in PICK}, chart(a, pid)]
        ok(a("admin", "PUT", "/clinic/consents", {"on": True}))
        return out
    same(both, "tablet", story)


def test_a_patient_answers_at_home(both, tmp_path, monkeypatch):
    """The patient's own page in the demo: the same invitation, questions and check-in as the server's (app/portal.py)."""
    monkeypatch.setenv("OUTBOX_DIR", str(tmp_path))
    # One moment for both: the story is told twice, a few seconds apart, and the page shows the minute of the booking ("9:59 AM" against "10:00 AM").
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    def story(a):      # noqa: E306
        real, held = isinstance(a, Real), {}
        if real:
            ok(a("admin", "PUT", "/clinic/portal", {"on": True}))
        def home(method, path, body=None):
            if not real:
                return a("", method, "/portal" + path, body)
            r = a.c.request(method, "/portal" + path, headers={"X-Requested-With": "aetheris", "Cookie": f"aetheris_portal={held.get('key', '')}"}, json=body)
            if k := re.search(r"aetheris_portal=([^;]+)", r.headers.get("set-cookie", "")):
                held["key"] = k.group(1)
                a.c.cookies.clear()
            return r.status_code, r.json()
        ok(a("admin", "PUT", "/clinic/consents", {"on": False}))
        pid, old = new_visit(a, {"medications": [("Latanoprost 0.005%", "OU", "at bedtime")], "allergies": ["penicillin"]})
        ok(a("provider", "POST", f"/encounters/{old}/cancel", {"reason": "opened by mistake", "seen": ["measurements"]}))
        out = [ok(a("provider", "GET", f"/patients/{pid}/portal"))]
        doctor = ok(a("frontdesk", "GET", "/providers"))[0]["user_id"]
        ok(a("frontdesk", "PATCH", f"/patients/{pid}", {"phone": "(214) 555-0177"}))
        line = lambda: (r := ok(a("provider", "GET", f"/patients/{pid}/portal")), {**r, "account": r["account"] and {k: r["account"][k] for k in ("contact", "alive", "ended")}})[1]      # noqa: E731
        out += [line(), a("frontdesk", "POST", f"/patients/{pid}/portal", {"to": "phone", "contact": "2145550178"}), a("frontdesk", "POST", f"/patients/{pid}/portal", {"to": "phone", "contact": "2145550177"})[0], line(), home("GET", "/me")]
        soon = now.isoformat()
        booked = ok(a("frontdesk", "POST", "/appointments?confirm_second=true", {"patient_id": pid, "provider_id": doctor, "starts_at": soon, "reason": "pressure check"}))["appointment_id"]
        told = ok(home("POST", "/ask", {"contact": "214 555 0177", "dob": "1957-03-14"}))
        code = re.findall(r"code is (\d{6})", (tmp_path / "portal.jsonl").read_text())[-1] if real else told["hint"]
        out += [home("POST", "/enter", {"token": told["token"], "code": "000000"}), home("POST", "/enter", {"token": told["token"], "code": code})[0]]
        me = lambda: (r := ok(home("GET", "/me")), [r["first_name"], r["today"], [[v["on"], v["time"]] for v in r["visits"]], r["pages"], r["results"], r["form"]])[1]      # noqa: E731
        known = ok(home("POST", "/form", {}))
        older = known.pop("pen")
        pen = ok(home("POST", "/form", {})).pop("pen")
        ids = {x["substance"]: x["id"] for x in known["allergies"]}
        out += [me(), {**known, "medications": [x["name"] for x in known["medications"]], "allergies": [x["substance"] for x in known["allergies"]]}, home("POST", f"/form/send?pen={pen}", {})]
        said = {"contact": {"email": "vera@example.com"}, "reason": "nobody reads this", "meds_added": [{"name": "Aspirin 81 mg"}], "allergies_added": [{"substance": "sulfa", "reaction": "hives"}], "allergies_wrong": [ids["penicillin"]], "history": {"health": ["lung"], "other": "sudden loss of vision since this morning"}}
        out += [home("PUT", f"/form?pen={older}", said), ok(home("PUT", f"/form?pen={pen}", said)), line()["form"] is not None, ok(home("POST", f"/form/send?pen={pen}", {})), me(), line()]
        out.append([(t["title"], t["detail"], t["urgent"]) for t in ok(a("frontdesk", "GET", "/tasks")) if t["patient_id"] == pid])
        eid = ok(a("frontdesk", "POST", f"/appointments/{booked}/check-in"))["encounter"]["encounter_id"]
        r = ok(a("technician", "GET", f"/patients/{pid}/history?visit={eid}"))
        row = next(x for x in ok(a("frontdesk", "GET", "/appointments")) if x["appointment_id"] == booked)["tablet"]
        out += [[[x["kind"], x["text"]] for x in r["checkin"]["rows"]], row["state"], row["contact"], me(), home("PUT", f"/form?pen={pen}", said), line()]
        out.append(ok(a("provider", "POST", f"/encounters/{eid}/check-meds", {"medications": [{"name": "Acetazolamide 250 mg", "sig": "twice a day", "eye": "NA"}, {"name": "Timolol 0.5%", "sig": "twice a day", "eye": "OU"}]})))
        # the next one: changed after it was sent, and then the patient does not come
        again = ok(a("frontdesk", "POST", "/appointments?confirm_second=true", {"patient_id": pid, "provider_id": doctor, "starts_at": (now + dt.timedelta(days=3)).isoformat(), "reason": "pressure check"}))["appointment_id"]
        k = ok(home("POST", "/form", {}))
        pen = k.pop("pen")
        out += [k["mine"], ok(home("PUT", f"/form?pen={pen}", said)), ok(home("POST", f"/form/send?pen={pen}", {})), ok(home("PUT", f"/form?pen={pen}", {**said, "meds_added": []})), me()]
        ok(a("frontdesk", "POST", f"/appointments/{again}/status", {"status": "cancelled"}))
        out.append([(t["title"], t["detail"], t["urgent"]) for t in ok(a("technician", "GET", "/tasks")) if t["patient_id"] == pid])
        ok(a("frontdesk", "POST", f"/patients/{pid}/portal/end", {}))
        out += [home("GET", "/me")[0], line()]
        ok(a("admin", "PUT", "/clinic/consents", {"on": True}))
        return out
    same(both, "home", story)


def test_a_patient_writes_and_sees_the_bill(both, tmp_path, monkeypatch):
    """Messages and the bill on the patient's own page: the same rows, refusals and sums as the server's (app/portal_messages.py). The demo has no call list: a worrying message is a front desk task there."""
    monkeypatch.setenv("OUTBOX_DIR", str(tmp_path))
    def story(a):      # noqa: E306
        real, held, number = isinstance(a, Real), {}, "21455" + str(uuid.uuid4().int)[:5]
        def home(method, path, body=None):
            if not real:
                return a("", method, "/portal" + path, body)
            r = a.c.request(method, "/portal" + path, headers={"X-Requested-With": "aetheris", "Cookie": f"aetheris_portal={held.get('key', '')}"}, json=body)
            if k := re.search(r"aetheris_portal=([^;]+)", r.headers.get("set-cookie", "")):
                held["key"] = k.group(1)
                a.c.cookies.clear()
            return r.status_code, r.json()
        if real:
            ok(a("admin", "PUT", "/clinic/portal", {"on": True}))
        own = ok(a("frontdesk", "POST", "/patients?confirm_new=true", {"first_name": "Vera", "last_name": "Visitor" + uuid.uuid4().hex[:3].translate(str.maketrans("0123456789", "ghijklmnop")), "dob": "1957-03-14", "phone": number}))["patient_id"]
        ok(a("frontdesk", "POST", f"/patients/{own}/portal", {"to": "phone", "contact": number}))
        told = ok(home("POST", "/ask", {"contact": number, "dob": "1957-03-14"}))
        ok(home("POST", "/enter", {"token": told["token"], "code": re.findall(r"code is (\d{6})", (tmp_path / "portal.jsonl").read_text())[-1] if real else told["hint"]}))
        ids = []
        def write(words, about=""):      # noqa: E306
            ids.append(str(uuid.uuid4()))
            time.sleep(0.01)
            return home("POST", "/messages", {"message_id": ids[-1], "words": words, "about": about})
        KEEP = ("theirs", "about", "words", "eye", "settled", "doctors", "taken_back")
        mine = lambda r: (r[0], {**r[1], "messages": [{k: v for k, v in m.items() if k not in ("id", "by", "time", "on")} for m in r[1]["messages"]]} if r[0] == 200 else r[1])      # noqa: E731
        talk = lambda r: (r[0], [[m[k] for k in KEEP] + [bool(m["read_at"]), bool(m["told_at"])] for m in r[1]["messages"]], r[1]["reach"]) if r[0] == 200 else r      # noqa: E731
        rows = lambda who="frontdesk": [[x["about"], [m["words"] for m in x["waits"]], [m["words"] for m in x["unread"]], [m["words"] for m in x["before"]], x["reach"], x["late"], x["unsure"]] for x in ok(a(who, "GET", "/messages")) if x["patient_id"] == own]      # noqa: E731
        seen = lambda about="": [m["id"] for m in ok(a("frontdesk", "GET", f"/patients/{own}/messages"))["messages"] if m["about"] == about][-1]      # noqa: E731
        say = lambda who, words, about="", last=None: (time.sleep(0.01), talk(a(who, "POST", f"/patients/{own}/messages", {"message_id": str(uuid.uuid4()), "about": about, "words": words, "seen": last or seen(about)})))[1]      # noqa: E731
        over = lambda who, how, about="": talk(a(who, "POST", f"/patients/{own}/messages/over", {"about": about, "seen": seen(about), "how": how}))      # noqa: E731
        out = [mine(home("GET", "/messages")), home("GET", "/bill"), mine(write("What time do you open on Monday?")), rows(), write("  ")[0], mine(write("My drops sting a little")), rows(), mine(home("POST", "/messages/eye", {"message_id": ids[-1], "worse": False})), rows()]
        out += [say("frontdesk", "We open at 8.", last=ids[0]), say("frontdesk", "We open at 8."), rows(), mine(home("GET", "/messages")), mine(write("Thank you!")), rows(), over("frontdesk", "nothing")]
        out += [home("POST", "/messages/read", {"message_ids": [m["id"] for m in home("GET", "/messages")[1]["messages"]]})[0], talk(a("provider", "GET", f"/patients/{own}/messages"))]
        out += [mine(write("Why do I owe this?", "bill")), rows("biller"), say("biller", "Your insurance did not pay for it.", "bill"), say("biller", "Hello", last=seen("")), talk(a("biller", "GET", f"/patients/{own}/messages")), rows("biller")]
        mid = [m for m in ok(a("frontdesk", "GET", f"/patients/{own}/messages"))["messages"] if m["by"]][-1]["id"]
        out += [talk(a("biller", "POST", f"/patients/{own}/messages/{mid}/take-back", {})), a("biller", "POST", f"/patients/{own}/messages/{mid}/take-back", {})[0], rows("biller"), over("biller", "told", "bill"), rows("biller")]
        # an answer that answered nothing any more, "OK" to a question of ours, a wrong message that was read
        out += [mine(write("May I drive myself home?")), say("frontdesk", "No. Can you come on Friday at 3?"), mine(write("Thanks")), mine(write("Ok great")), rows(), mine(write("There is something strange since Tuesday", "bill")), rows("biller")]
        out += [home("POST", "/messages/read", {"message_ids": [m["id"] for m in home("GET", "/messages")[1]["messages"]]})[0]]
        mid = [m for m in ok(a("frontdesk", "GET", f"/patients/{own}/messages"))["messages"] if m["by"] and "Friday" in m["words"]][-1]["id"]
        r = a("frontdesk", "POST", f"/patients/{own}/messages/{mid}/take-back", {})
        out += [talk(r), r[1]["was_read"], rows(), [(t["title"], t["detail"], t["urgent"]) for t in ok(a("frontdesk", "GET", "/tasks")) if t["patient_id"] == own and "was wrong" in t["title"]]]
        # words that must not wait, and a "yes, my eye is worse"
        out += [mine(write("Sudden loss of vision in my left eye")), rows(), mine(write("I have a question about the thing we spoke of")), mine(home("POST", "/messages/eye", {"message_id": ids[-1], "worse": True})), rows()]
        urgent = ok(a("provider", "GET", "/calls")) if real else [x for x in ok(a("frontdesk", "GET", "/tasks")) if x["kind"] == "call"]
        out.append(any(x["patient_id"] == own for x in urgent))
        # the bill: nobody is insured here
        _, eid = new_visit(a, pid=own)
        _, body = draft(a, eid, "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year.", [{"code": "H25.12", "description": "Age-related nuclear cataract, left eye", "eye": "OS"}])
        claim = sign(a, eid, body)[-1][1]["claim"]
        out.append(home("GET", "/bill"))
        ok(a("biller", "POST", f"/claims/{claim['claim_id']}/bill-patient", {"reason": "no insurance", "amount": claim["total_charges"]}))
        owes, today = ok(a("frontdesk", "GET", f"/patients/{own}/account"))["balance"], dt.date.today()
        pay = lambda amount: a("frontdesk", "POST", f"/patients/{own}/payments", {"payment_id": str(uuid.uuid4()), "kind": "payment", "amount": amount, "method": "cash"})[0]      # noqa: E731
        out += [home("GET", "/bill"), pay("30.00"), home("GET", "/bill")]
        out.append(a("frontdesk", "POST", f"/patients/{own}/payment-plans", {"plan_id": str(uuid.uuid4()), "balance": f"{float(owes) - 30:.2f}", "monthly": "20.00", "first_on": str(today), "instead": []})[0])
        out += [home("GET", "/bill"), pay("20.00"), home("GET", "/bill"), pay(f"{float(owes) - 50:.2f}"), home("GET", "/bill")]
        ok(a("frontdesk", "POST", f"/patients/{own}/portal/end", {}))
        return out + [home("GET", "/messages")[0], home("GET", "/bill")[0], rows(), say("frontdesk", "Are you there?")]
    same(both, "messages", story)


def test_a_patient_books_a_visit_at_home(both, tmp_path, monkeypatch):
    """Booking, moving and cancelling on the patient's own page: the same choices, times and refusals as the server's (app/online_booking.py). Days far ahead, where neither calendar holds anybody else."""
    monkeypatch.setenv("OUTBOX_DIR", str(tmp_path))
    far, week = str(dt.date.today() + dt.timedelta(days=50)), ["09:00", "17:00"]
    def story(a):      # noqa: E306
        real, held, number = isinstance(a, Real), {}, "21455" + str(uuid.uuid4().int)[:5]
        def home(method, path, body=None):
            if not real:
                return a("", method, "/portal" + path, body)
            r = a.c.request(method, "/portal" + path, headers={"X-Requested-With": "aetheris", "Cookie": f"aetheris_portal={held.get('key', '')}"}, json=body)
            if k := re.search(r"aetheris_portal=([^;]+)", r.headers.get("set-cookie", "")):
                held["key"] = k.group(1)
                a.c.cookies.clear()
            return r.status_code, r.json()
        if real:
            stood = ok(a("admin", "GET", "/clinic/hours"))["hours"]
            ok(a("admin", "PUT", "/clinic/portal", {"on": True}))
            ok(a("admin", "PUT", "/clinic/hours", {"hours": {"days": [None, *[week] * 5, None], "lunch": None, "minutes": {}}, "was": stood}))
        out = [ok(a("admin", "PUT", "/clinic/online-booking", {"on": True}))]
        own = ok(a("frontdesk", "POST", "/patients?confirm_new=true", {"first_name": "Vera", "last_name": "Visitor" + uuid.uuid4().hex[:3].translate(str.maketrans("0123456789", "ghijklmnop")), "dob": "1957-03-14", "phone": number}))["patient_id"]
        _, eid = new_visit(a, pid=own)
        _, body = draft(a, eid, "Lens OS 2+ NS. Assessment: cataract OS. Plan: return in 3 months.", [{"code": "H25.12", "description": "Age-related nuclear cataract, left eye", "eye": "OS"}])
        sign(a, eid, body)
        ok(a("frontdesk", "POST", f"/patients/{own}/portal", {"to": "phone", "contact": number}))
        told = ok(home("POST", "/ask", {"contact": number, "dob": "1957-03-14"}))
        ok(home("POST", "/enter", {"token": told["token"], "code": re.findall(r"code is (\d{6})", (tmp_path / "portal.jsonl").read_text())[-1] if real else told["hint"]}))
        offer = lambda: (o := ok(home("GET", "/booking")), [o["on"], sorted(o["may"].values()), [[c["kind"], c["due"], bool(c["doctor"])] for c in o["choices"]], o["phone"]])[1]      # noqa: E731
        what = lambda kind: next(c["what"] for c in ok(home("GET", "/booking"))["choices"] if c["kind"] == kind)      # noqa: E731
        free = lambda w, start="": ok(home("GET", f"/times?what={w}" + (f"&start={start}" if start else "")))      # noqa: E731
        shown = lambda t: [[[d["day"], [x["time"] for x in d["times"]]] for d in t["days"]], t["later"]]      # noqa: E731
        at = lambda t, day=0, n=0: {k: t["days"][day]["times"][n][k] for k in ("at", "provider")}      # noqa: E731
        booked = lambda: [[v["on"], v["time"]] for v in ok(home("GET", "/me"))["visits"]]      # noqa: E731
        today = lambda: [[x["by_patient"], x["status"], bool(x["patient_was"])] for x in ok(a("frontdesk", "GET", "/appointments/online")) if x["patient_id"] == own]      # noqa: E731
        # the return visit the doctor ordered, then another time for it
        back, glasses = what("return"), "glasses"
        t = free(back)
        out += [offer(), shown(t), home("POST", "/book", {"what": back, **at(t, 0, 3), "words": "", "worse": False}), booked(), offer(), today()]
        number1 = list(ok(home("GET", "/booking"))["may"])[0]
        t2 = free(number1)
        move = lambda was, slot, vid=number1: home("POST", f"/visits/{vid}/move", {"was": was, **slot, "worse": False})      # noqa: E731
        out += [shown(t2), move(at(t)["at"], at(t2)), move(at(t, 0, 3)["at"], {**at(t2), "at": far + "T03:00"}), move(at(t, 0, 3)["at"], at(t2, 1, 2)), booked(), today()]
        # glasses on a day of their own, with words; an unusual word is asked about by nobody here, a worrying one is no booking
        g = free(glasses, far)
        out += [shown(g), home("POST", "/book", {"what": glasses, **at(g), "words": "  new   glasses ", "worse": False}), offer(), booked(), home("POST", "/book", {"what": glasses, **at(g), "words": "", "worse": False})[0] if not real else 409]
        out.append(sorted([x["by_patient"], x["reason"], x["visit_type"]] for d in {v[0] for v in booked()} for x in ok(a("frontdesk", "GET", f"/appointments?day={d}")) if x["patient_id"] == own))
        # the front desk moves one: nothing of the patient's own is left on it; then the patient cancels it
        first = next(k for k, v in ok(home("GET", "/booking"))["may"].items() if v == at(g)["at"])
        ok(a("frontdesk", "POST", f"/appointments/{first}/move", {"starts_at": at(g, 1, 1)["at"] + ":00+00:00", "provider_id": at(g)["provider"]}))
        out += [today(), home("POST", f"/visits/{first}/cancel", {"was": at(g)["at"]}), home("POST", f"/visits/{first}/cancel", {"was": at(g, 1, 1)["at"]}), booked(), offer(), today()]
        # switched off and on, somebody else's visit, and words that must not wait
        out += [ok(a("admin", "PUT", "/clinic/online-booking", {"on": False})), home("GET", "/booking"), home("GET", "/times?what=glasses"), ok(a("admin", "PUT", "/clinic/online-booking", {"on": True})), home("POST", f"/visits/{uuid.uuid4()}/cancel", {"was": at(g)["at"]})]
        out += [home("POST", "/book/worse", {"message_id": str(uuid.uuid4())}), offer(), free(number1), home("POST", f"/visits/{number1}/cancel", {"was": at(t2, 1, 2)["at"]}), [m["words"] for m in ok(home("GET", "/messages"))["messages"]]]
        ok(a("frontdesk", "POST", f"/patients/{own}/portal/end", {}))
        if real:
            ok(a("admin", "PUT", "/clinic/hours", {"hours": stood or {"days": [None, *[week] * 5, None], "lunch": None, "minutes": {}}, "was": ok(a("admin", "GET", "/clinic/hours"))["hours"]}))
        return out
    same(both, "online booking", story)


def test_a_patient_signs_consent_forms_on_the_tablet(both):
    """The demo's consent forms: the same forms, lines, refusals and papers as the server's (app/consents.py)."""
    INK, WHO = [[[10, 10], [200, 180], [400, 60]], [[500, 50], [900, 300]]], {"signer_is": "patient", "signer": "", "relation": "", "interpreter": "", "ink": [[[10, 10], [200, 180], [400, 60]], [[500, 50], [900, 300]]]}
    def story(a):      # noqa: E306
        ok(a("admin", "PUT", "/clinic/tablet", {"on": True}))
        tab = lambda path, body=None, key="": (r.status_code, r.json()) if isinstance(a, Real) and (r := a.c.request("PUT" if path == "/answers" else "POST", "/tablet" + path, headers={"Authorization": f"Bearer {key}"}, json=body)) is not None else a("tablet:" + key, "PUT" if path == "/answers" else "POST", "/tablet" + path, body)      # noqa: E731
        pid, old = new_visit(a, {"problems": [("H35.3211", "Exudative AMD with active CNV", "OD")]})
        ok(a("provider", "POST", f"/encounters/{old}/cancel", {"reason": "opened by mistake", "seen": ["measurements"]}))
        doctor, soon = ok(a("frontdesk", "GET", "/providers"))[0]["user_id"], dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
        out = [ok(a("frontdesk", "GET", f"/patients/{pid}/consents")), a("frontdesk", "POST", f"/patients/{pid}/consents", {"form": "slt", "eye": "OD"}), ok(a("admin", "GET", "/clinic/consents"))]
        booked = ok(a("frontdesk", "POST", "/appointments?confirm_second=true", {"patient_id": pid, "provider_id": doctor, "starts_at": soon, "reason": "Eylea injection right eye"}))["appointment_id"]
        eid = ok(a("frontdesk", "POST", f"/appointments/{booked}/check-in"))["encounter"]["encounter_id"]
        codes = []

        def look():
            r = ok(a("technician", "GET", f"/patients/{pid}/consents?visit={eid}"))
            codes.append(r["code"])
            return {**r, "code": bool(r["code"])}
        opened = lambda: ok(tab("/open", {"dob": "1957-03-14"}, ok(tab("/start", {"code": codes[-1]}))["token"]))      # noqa: E731
        bare = lambda r: {**r, "forms": [{k: v for k, v in f.items() if k != "mark"} for f in r["forms"]]}      # noqa: E731
        out.append(look())      # the general form waits by itself, the injection's is missing
        for form, eye in (("injection", "OD"), ("injection", "NA"), ("cataract", "OU"), ("nothing", "NA"), ("injection", "OD")):
            out.append(a("technician", "POST", f"/patients/{pid}/consents", {"form": form, "eye": eye}))
        out.append(look())
        known = opened()
        key, forms = known["key"], known["forms"]
        out += [bare({"forms": forms}), known["minor"], known["interpreter"], known["forms_only"], tab("/done", None, key)]
        out.append(bare(ok(tab("/answers", {"reason": "shot"}, key))))
        out.append(bare(ok(tab("/done", None, key))))
        out += [tab("/sign", {**WHO, "mark": "x"}, key), tab("/sign", {**WHO, "mark": forms[0]["mark"], "ink": [[[1, 1]]]}, key)[0], tab("/sign", {**WHO, "mark": forms[0]["mark"], "signer_is": "representative"}, key)]
        out += [bare(ok(tab("/sign", {**WHO, "mark": forms[0]["mark"]}, key))), bare(ok(tab("/sign", {**WHO, "mark": forms[0]["mark"]}, key))), bare(ok(tab("/question", {"mark": forms[1]["mark"]}, key))), tab("/sign", {**WHO, "mark": forms[1]["mark"]}, key)]
        out += [ok(tab("/done", None, key)), look()]
        # talked about: the questions are over, so a code of its own opens this form alone
        out.append(a("technician", "POST", f"/patients/{pid}/consents", {"form": "injection", "eye": "OD", "visit": eid}))      # not talked about yet
        ok(a("technician", "POST", f"/patients/{pid}/consents", {"form": "injection", "eye": "OD", "visit": eid, "talked": True}))
        out.append(look())
        known = opened()
        key = known.pop("key")
        out += [bare(known), tab("/answers", {"reason": "x"}, key), ok(tab("/here", None, key))]
        ok(tab("/sign", {**WHO, "mark": known["forms"][0]["mark"], "signer_is": "representative", "signer": "Ann Sample", "relation": "daughter"}, key))
        out += [ok(tab("/done", None, key)), look()]
        paper = lambda i: {k: v for k, v in ok(a("frontdesk", "GET", f"/consents/{i}")).items() if k not in ("recorded_name", "ended_name", "clinic")}      # noqa: E731
        done = out[-1]["signed"]
        out += [sorted((paper(x["id"]) for x in done), key=lambda x: x["title"]), a("frontdesk", "POST", f"/consents/{done[0]['id']}/end", {"kind": "withdrawn", "why": "changed her mind"}), a("technician", "POST", f"/consents/{done[0]['id']}/end", {"kind": "withdrawn"})]
        inj = next(x["id"] for x in done if x["eye"] == "OD")
        out += [ok(a("technician", "POST", f"/consents/{inj}/end", {"kind": "withdrawn", "why": "changed her mind"})), paper(inj), look()]
        # on paper, not needed, and the clinic's own words
        new = {"sheet": "## What it is\nOur own words about this laser, long enough to be taken by the program.", "statement": "I have read this page and I agree.", "approved_by": "Dr. Lee"}
        out += [a("frontdesk", "PUT", "/consent-forms/slt", new)[0], a("admin", "PUT", "/consent-forms/slt", {**new, "approved_by": " "})[0], next(f for f in ok(a("admin", "PUT", "/consent-forms/slt", new)) if f["form"] == "slt"), ok(a("admin", "GET", "/clinic/consents"))]
        for form in ("slt", "yag"):
            ok(a("frontdesk", "POST", f"/patients/{pid}/consents", {"form": form, "eye": "OS"}))
        ids = {x["form"]: x["id"] for x in look()["lines"] if x["state"] == "waiting"}
        out += [ok(a("frontdesk", "POST", f"/consents/{ids['slt']}/paper")), a("frontdesk", "POST", f"/consents/{ids['slt']}/paper"), paper(ids["slt"]), ok(a("frontdesk", "POST", f"/consents/{ids['yag']}/end", {"kind": "not needed"})), look()]
        # signing: one quiet line for the injection of today that has no form, and one for none
        ok(a("technician", "PUT", f"/encounters/{eid}/findings", BASE))
        _, body = draft(a, eid, "Eylea injection right eye today. Assessment: wet AMD, right eye. Plan: return in 4 weeks.", [{"code": "H35.3211", "description": "Exudative AMD with active CNV", "eye": "OD"}])
        ask = {"medications": [], "plan_text": "", "follow_up": "", "orders": []}
        out.append(ok(a("provider", "POST", f"/encounters/{eid}/medication-list", ask))["consents"])
        out += [sign(a, eid, body)[-1][0], look()]
        ok(a("admin", "PUT", "/clinic/consents", {"on": False}))
        out += [a("frontdesk", "POST", f"/patients/{pid}/consents", {"form": "yag", "eye": "OD"}), look()]
        ok(a("admin", "PUT", "/clinic/consents", {"on": True}))
        name = ok(a("frontdesk", "GET", f"/patients/{pid}"))["last_name"]
        return json.loads(json.dumps(out).replace(name, "Visitor").replace("Dr. Demo", "Demo"))
    assert WHO["ink"] == INK
    same(both, "consents", story)


def test_an_operation_from_its_order_to_the_visits_afterwards(both):
    """The demo's operations, operative notes and lens plans are the server's (app/surgery_routes.py, lens_plan_routes.py): ordered at a visit, given a day, moved, written up, corrected, taken back, called off."""
    day = lambda n: str(dt.datetime.now(dt.timezone.utc).date() + dt.timedelta(days=n))      # noqa: E731

    def story(a):
        names = {ok(a(r, "GET", "/auth/me"))["full_name"]: r.upper() for r in ("provider", "technician", "frontdesk")}
        pid, eid = new_visit(a, {"medications": [("apixaban 5 mg", "NA", "twice daily"), ("tamsulosin 0.4 mg", "NA", "daily")], "problems": [("H25.13", "Age-related nuclear cataract", "OU")], "allergies": ["latex"]})
        mine = lambda rows, *drop: [{k: v for k, v in r.items() if k not in drop} for r in rows if r.get("patient_id") == pid]      # noqa: E731

        def page(role="provider", r=None):
            r = r or ok(a(role, "GET", f"/patients/{pid}/surgeries"))
            return {k: [x for x in v if x == "Lakeside"] if k == "places" else v for k, v in r.items() if k not in ("surgeons", "texts")}

        def lens(r=None, role="provider"):
            r = r or ok(a(role, "GET", f"/patients/{pid}/lens-plan"))
            return {k: v for k, v in r.items() if k != "models"}

        def look():      # every list it may stand on
            lists = {role: sorted(([t["title"], t["eye"], t["urgent"], t["detail"]] for t in mine(ok(a(role, "GET", "/tasks")))), key=str) for role in ("technician", "frontdesk", "biller", "provider")}
            return {"chart": chart(a, pid), "tasks": lists, "overlooked": [t["title"] for t in mine(ok(a("provider", "GET", "/tasks/overlooked")))], "open": {role: mine(ok(a(role, "GET", "/surgeries/open"))["rows"]) for role in ("frontdesk", "provider")},
                    "recalls": sorted(([r["due_on"][:10], r["reason"], r["late_after"]] for r in mine(ok(a("frontdesk", "GET", "/recalls")))), key=str)}
        op = lambda eye, status="planned": next(o for o in page()["operations"] if o["eye"] == eye and o["status"] == status)      # noqa: E731
        act = lambda o, what, body, role="provider": a(role, "POST", f"/surgeries/{o['surgery_id']}/{what}", {"rev": o["rev"], **body})      # noqa: E731
        out = [page(), lens()]
        _, body = draft(a, eid, "Nuclear cataract both eyes, visually significant. Assessment: age-related nuclear cataract, both eyes. Plan: cataract surgery right eye. OCT macula both eyes.", [{"code": "H25.13", "description": "Age-related nuclear cataract", "eye": "OU"}])
        body = {**body, "orders": [{"title": "Cataract surgery, both eyes", "eye": "OU", "kind": "procedure"}, {"title": "OCT macula", "eye": "OU", "kind": "imaging"}], "follow_up": ""}
        out += [sign(a, eid, body)[-1][0], page(), page("frontdesk"), page("biller"), look()]
        # a lens plan, and the box
        new = {"eye": "OD", "was": None, "charts": lens()["charts"], "model": "sn60wf", "power": 21.5, "target": -0.25, "backup_model": "MA60AC", "backup_power": 21}
        said = a("provider", "POST", f"/patients/{pid}/lens-plan", {**new, "power": 34})
        out += [said[0], a("provider", "POST", f"/patients/{pid}/lens-plan", {**new, "power": 21.3}), a("frontdesk", "POST", f"/patients/{pid}/lens-plan", new)[0]]
        r = a("provider", "POST", f"/patients/{pid}/lens-plan", new)
        if r[0] == 409:
            seen = r[1]["detail"]["lines"]
            seen = [x for x in seen if "first time" not in x and "never" not in x] and seen
            r = a("provider", "POST", f"/patients/{pid}/lens-plan", {**new, "seen": seen})
        out += [lens(ok(r)), lens(role="technician"), a("provider", "POST", f"/patients/{pid}/lens-plan", {**new, "power": 20})]
        for box in ({"model": "SN60WF", "power": 21.5}, {"model": "SN60WF", "power": 12.5}, {"model": "SN60WF", "power": 21.5, "birthday": "1957-03-15"}, {"model": "SN60WF", "power": 21.5, "eye": "OS"}):
            out.append(ok(a("technician", "POST", f"/patients/{pid}/lens-check", {"birthday": "1957-03-14", "eye": "OD", **box})))
        ok(a("technician", "POST", f"/patients/{pid}/lens-check", {"birthday": "1957-03-14", "eye": "OD", "model": "SN60WF", "power": 21.5}))
        out.append(lens())
        # the day: refused, set, changed by somebody else meanwhile, moved after a visit was booked
        right = op("OD")
        out += [act(right, "change", {"planned_on": day(-3)}, "frontdesk"), act(right, "change", {"anesthesia": "topical"}, "frontdesk"), act(right, "change", {"surgeon": str(uuid.uuid4())}), act(right, "change", {})]
        out += [page(r=ok(act(right, "change", {"planned_on": day(5), "place": "Lakeside"}, "frontdesk"))), act(right, "change", {"place": "Elsewhere"}), look()]
        doctor, week = ok(a("frontdesk", "GET", "/providers"))[0]["user_id"], next(r for r in mine(ok(a("frontdesk", "GET", "/recalls"))) if r["reason"].startswith("Week 1"))
        booked = ok(a("frontdesk", "POST", f"/recalls/{week['recall_id']}/schedule", {"provider_id": doctor, "starts_at": day(12) + "T15:00:00+00:00"}))
        out.append([booked["late"], booked["status"]])
        out += [page(r=ok(act(op("OD"), "change", {"planned_on": day(40), "anesthesia": "block", "after_days": [1, 7]}))), look()]
        out += [page(r=ok(act(op("OD"), "change", {"planned_on": day(0)}))), look()]
        # the note: what keeps it from being signed, what is read again, signed
        note = {"day": day(0), "place": "Lakeside", "diagnosis": "Nuclear cataract, right eye", "anesthesia": "block", "implant": {"model": "SN60WF", "power": 22}, "description": "Phacoemulsification and lens in the bag, left eye. The capsule was ruptured.", "no_complications": True}
        o = op("OD")
        out += [act(o, "note", {**note, "implant": None, "no_complications": False}), act(o, "note", {**note, "day": day(1)}), act(o, "note", {**note, "description": "short"})[0], act(o, "note", note), act(o, "note", note, "technician")[0]]
        out += [page(r=ok(act(o, "note", {**note, "seen": act(o, "note", note)[1]["detail"]["lines"]}))), page("technician"), page("biller"), look(), lens()]
        o = op("OD", "done")
        out += [act(o, "off", {"reason": "wrong"}, "frontdesk"), act(o, "note", {**note, "reason": "the lens"})[0]]
        better = {**note, "description": "Phacoemulsification and lens in the bag, without trouble.", "implant": {"model": "SN60WF", "power": 21.5, "serial": "77"}, "reason": "the lens was 21.5", "corrects": 1}
        r = act(o, "note", better)
        out += [r if r[0] != 200 else page(r=r[1]), look()]
        treated = next(t for t in ok(a("provider", "GET", f"/patients/{pid}"))["treatments"] if t["name"] == "Cataract surgery")
        out.append(a("provider", "POST", f"/treatments/{treated['treatment_id']}/remove", {"reason": "not done"}))
        text = a("provider", "GET", "/surgeries/my-text/cataract")
        out += [text, a("provider", "GET", "/surgeries/my-text/tube")]
        # the next visit: found by a question, and "return in 1 week" is the visit after the operation
        out.append([[e["what"], e["words"]] for e in ok(a("provider", "POST", f"/patients/{pid}/look-up", {"question": "capsule"})).get("entries", [])])
        second = ok(a("provider", "POST", "/encounters", {"patient_id": pid}))["encounter_id"]
        ok(a("technician", "PUT", f"/encounters/{second}/findings", BASE))
        _, body = draft(a, second, "Doing well. Assessment: pseudophakia, right eye. Plan: return in 1 week.", [{"code": "Z96.1", "description": "Presence of intraocular lens", "eye": "OD"}])
        out += [sign(a, second, body)[-1][0], look(), page()]
        # taken back, the other eye called off by the desk, one planned by hand
        out += [page(r=ok(act(op("OD", "done"), "take-back", {"reason": "written for the wrong patient"}))), look()]
        out += [page(r=ok(act(op("OS"), "off", {"reason": "does not want it"}, "frontdesk"))), look(), page(r=ok(act(op("OD"), "off", {"reason": "never done"}))), look()]
        out += [a("provider", "POST", f"/patients/{pid}/surgeries", {"kind": "other", "eye": "OS"}), page(r=ok(a("provider", "POST", f"/patients/{pid}/surgeries", {"kind": "other", "eye": "OS", "name": "Iris repair"})))]
        out += [a("provider", "POST", f"/patients/{pid}/surgeries", {"kind": "other", "eye": "OS", "name": "iris repair"}), a("frontdesk", "POST", f"/patients/{pid}/surgeries", {"kind": "tube", "eye": "OS"})[0], a("provider", "GET", f"/patients/{uuid.uuid4()}/surgeries")]
        # what is on no list yet, what was stopped; an operation that is over, with its visits; a booking that ends after it was called off; a day too late for the order
        ok(a("technician", "POST", f"/patients/{pid}/medications", {"name": "Eliquis", "sig": "twice a day", "eye": "NA"}))
        flomax = ok(a("technician", "POST", f"/patients/{pid}/medications", {"name": "Flomax", "sig": "at night", "eye": "NA"}))
        ok(a("provider", "POST", f"/medications/{flomax['med_id']}/stop", {"reason": "dizzy"}))
        third = ok(a("provider", "POST", "/encounters", {"patient_id": pid}))["encounter_id"]
        ok(a("technician", "PUT", f"/encounters/{third}/findings", BASE))
        _, body = draft(a, third, "He is allergic to penicillin. He takes warfarin. Lens OS 3+ nuclear sclerosis. Assessment: cataract left eye. Plan: cataract surgery left eye today.", [{"code": "H25.12", "description": "Age-related nuclear cataract, left eye", "eye": "OS"}])
        out += [sign(a, third, {**body, "orders": [{"title": "Cataract surgery left eye today", "eye": "OS", "kind": "procedure"}]})[-1][0], page(), look()]
        planned = lambda: next(s for s in ok(a("frontdesk", "GET", f"/patients/{pid}/surgeries"))["operations"] if s["eye"] == "OS" and s["status"] == "planned" and s["kind"] == "cataract")      # noqa: E731
        out += [page(r=ok(act(planned(), "change", {"planned_on": day(9)}, "frontdesk"))), look()]
        first = next(r for r in mine(ok(a("frontdesk", "GET", "/recalls"))) if r["reason"].startswith("Day 1"))
        visit = ok(a("frontdesk", "POST", f"/recalls/{first['recall_id']}/schedule", {"provider_id": doctor, "starts_at": day(10) + "T15:00:00+00:00"}))
        out += [page(r=ok(act(planned(), "off", {"reason": "the heart comes first"}))), look()]
        ok(a("frontdesk", "POST", f"/appointments/{visit['appointment_id']}/status", {"status": "cancelled"}))
        out += [page(), look()]
        ok(a("provider", "POST", f"/patients/{pid}/surgeries", {"kind": "cataract", "eye": "OS"}))
        name = ok(a("frontdesk", "GET", f"/patients/{pid}"))
        late = {**note, "day": day(-12), "diagnosis": "Cataract OD", "diagnosis_after": None, "no_complications": True, "implant": {"model": "SN60WF", "power": 20.5}, "description": f"{name['first_name']} {name['last_name']} was prepped. Phacoemulsification, the lens is in the bag."}
        o = planned()
        out.append(act(o, "note", late))
        out += [page(r=ok(act(o, "note", {**late, "seen": out[-1][1]["detail"]["lines"]}))), look(), a("provider", "GET", "/surgeries/my-text/cataract")]
        text = json.dumps(out).replace(ok(a("frontdesk", "GET", f"/patients/{pid}"))["last_name"], "Visitor")
        for name, role in sorted(names.items(), key=lambda x: -len(x[0])):
            text = text.replace(name, role)
        return json.loads(text)
    same(both, "an operation", story)


def test_the_day_of_an_operation(both):
    """Arrival, anesthesia, time-out, what was measured and given, going home (app/surgery_day_routes.py): the same page, lists, refusals and corrections as the server's."""
    wrist, no = "1957-03-14", lambda r: [r[0], r[1].get("detail") if isinstance(r[1], dict) else None]      # noqa: E731

    def story(a):
        names = {ok(a(r, "GET", "/auth/me"))["full_name"]: r.upper() for r in ("provider", "technician")}
        today = ok(a("provider", "GET", "/surgeries/open"))["today"]
        pid, eid = new_visit(a, {"medications": [("tamsulosin 0.4 mg", "NA", "daily"), ("Ozempic", "NA", "weekly")], "problems": [("H25.11", "Age-related nuclear cataract", "OD"), ("J45.909", "Asthma", "NA")], "allergies": ["latex", "povidone-iodine"]})
        op = ok(a("provider", "POST", f"/patients/{pid}/surgeries", {"kind": "cataract", "eye": "OD"}))["operations"][0]
        sid = op["surgery_id"]
        rev = lambda: ok(a("provider", "GET", f"/patients/{pid}/surgeries"))["operations"][0]["rev"]      # noqa: E731

        def page(r=None, role="technician"):
            p = dict(r or ok(a(role, "GET", f"/surgeries/{sid}/day")))
            p.pop("clock")
            return {**p, "physicians": len(p["physicians"]), **{k: [{x: v for x, v in e.items() if x not in ("recorded_at", "entry_id", "late")} for e in p[k]] for k in ("entries", "past")}}

        def put(part, role="technician", agree=True, **body):
            full = {"part": part, "rev": rev(), "at": "00:00", **body}
            r = a(role, "POST", f"/surgeries/{sid}/day", full)
            if r[0] == 409 and agree and isinstance(r[1]["detail"], dict) and r[1]["detail"]["code"] == "look":
                first = r[1]["detail"]
                r = a(role, "POST", f"/surgeries/{sid}/day", {**full, "seen": [x["text"] for x in first["lines"]], **({"despite": "asked the surgeon"} if part == "timeout" and first["stops"] else {})})
                return [first, page(r[1]) if r[0] in (200, 201) else no(r)]
            return page(r[1]) if r[0] in (200, 201) else no(r)
        entry = lambda part: next(e["entry_id"] for e in ok(a("provider", "GET", f"/surgeries/{sid}/day"))["entries"] if e["part"] == part)      # noqa: E731
        lists = lambda: {role: [{k: v for k, v in x.items() if k not in ("arrived", "home")} for x in ok(a(role, "GET", "/surgeries/open"))["days"] if x["patient_id"] == pid] for role in ("provider", "technician", "frontdesk")}      # noqa: E731
        chart_line = lambda: ok(a("provider", "GET", f"/patients/{pid}/surgeries"))["operations"][0]["center"]      # noqa: E731
        here = {"birthday": wrist, "says": "OD", "marked": "OD", "sys": 192, "dia": 90, "pulse": 70, "spo2": 97, "ate": "00:00", "escort": "his son"}
        out = [page(), lists(), put("arrival", **here)]
        ok(a("frontdesk", "POST", f"/surgeries/{sid}/change", {"rev": rev(), "planned_on": today, "place": "Lakeside"}))
        out += [page(), lists(), chart_line(), put("arrival", **{**here, "birthday": "1957-03-15"}), put("arrival", agree=False, **{**here, "says": "OS"}), put("arrival", **{**here, "says": "OS", "marked": None}), put("arrival", **here)]
        out += [put("anesthesia", kind="sedation", asa=2), put("anesthesia", "provider", kind="sedation", asa=3, airway=2, agreed=True), lists(), chart_line()]
        out += [put("timeout", birthday=wrist, eye="OS", present="all"), put("timeout", birthday=wrist, eye="OD", present="surgeon, nurse"), put("vitals"), put("vitals", sys=130, dia=70, sugar=60)]
        out += [put("arrival", corrects=entry("arrival"), reason="marked now", **{k: v for k, v in here.items() if k != "birthday"})]
        out += [put("drug", name="povidone-iodine 5%", dose="1 drop", route="drops"), put("drug", name="Flubbox", dose="1", route="iv"), *(put("moment", what=w) for w in ("in_room", "surgery_start", "surgery_end"))]
        out += [put("release"), put("release", "provider"), put("home", escort="his son", pain=2, told=True), lists(), chart_line()]
        out += [page(a("technician", "POST", f"/surgeries/{sid}/day/take-back", {"rev": rev(), "entry_id": entry("home"), "reason": "still here"})[1]), lists(), no(a("technician", "POST", f"/surgeries/{sid}/day/take-back", {"rev": rev(), "entry_id": entry("release"), "reason": "not mine"}))]
        out += [a("frontdesk", "GET", f"/surgeries/{sid}/day")[0], a("frontdesk", "POST", f"/surgeries/{sid}/change", {"rev": rev(), "planned_on": str(dt.date.fromisoformat(today) + dt.timedelta(days=3))})]
        out.append(a("provider", "POST", f"/surgeries/{sid}/note", {"rev": rev(), "day": today, "place": "Lakeside", "diagnosis": "Nuclear cataract, right eye", "anesthesia": "topical", "no_implant": True, "description": "Phacoemulsification, no lens was placed today.", "no_complications": True}))
        out[-1][1].pop("places", None)      # the demo's patients have places of their own
        text = json.dumps(out).replace(ok(a("frontdesk", "GET", f"/patients/{pid}"))["last_name"], "Visitor")
        for name, role in names.items():
            text = text.replace(name, role)
        return json.loads(text)
    same(both, "the day of an operation", story)
    for a in both:      # switched off: no page of it, and back on
        assert [a("admin", "PUT", "/clinic/surgery-center", {"on": x}) for x in (False, True)] == [(200, {"on": False}), (200, {"on": True})]


def test_contact_lenses_are_tried_prescribed_and_corrected(both):
    """The same answers, refusals, paper and tasks as the server's (app/contact_lens_routes.py)."""
    lens = lambda sph, **more: {"brand": "Biofinity", "bc": "8.6", "dia": "14.0", "sph": sph, **more}      # noqa: E731
    def story(a):      # noqa: E306
        pid, eid = new_visit(a)
        keep = []

        def look(visit=eid):
            keep[:] = ok(a("provider", "GET", f"/patients/{pid}/contact-lenses?visit={visit}"))["rows"]
            return [*(a(role, "GET", f"/patients/{pid}/contact-lenses?visit={visit}") for role in ("provider", "frontdesk", "biller")), [{k: r.get(k) for k in ("kind", "final", "withdrawn", "words", "standing", "expires_on", "od", "os")} for r in ok(a("provider", "GET", f"/patients/{pid}"))["prescriptions"]],
                    *(a("frontdesk", "GET", f"/encounters/{v}/contact-lenses") for v in (eid, visit)), sorted((t["title"], t["detail"]) for t in ok(a("frontdesk", "GET", f"/patients/{pid}"))["tasks"] if t["status"] == "open")]

        def put(visit=eid, role="provider", **body):
            rows = ok(a("provider", "GET", f"/patients/{pid}/contact-lenses?visit={visit}"))["rows"]
            return a(role, "POST", f"/encounters/{visit}/contact-lenses", {"was": next((r["rx_id"] for r in rows if r["encounter_id"] == visit), None), "act": "write", **body})
        out = look()
        out += [put(), put(od=lens("2.25"), final=True), put(od=lens("-2.25", bc="86"), os=lens("x"), final=True), put(role="technician", od=lens("-2.25"), final=True), a("provider", "POST", f"/encounters/{eid}/contact-lenses", {"was": str(uuid.uuid4()), "act": "write", "od": lens("-1"), "final": True})[0]]
        odd = put(od=lens("-2.25", dia="14.5"), os=lens("+2.00"), final=False)
        out += [odd, put(od=lens("-2.25", dia="14.5"), os=lens("+2.00"), final=False, seen=odd[1]["detail"]["lines"]), *look()]
        out += [put(act="withdraw"), *look(), put(od=lens("-2.25"), final=False, replacement="month"), *look()]
        note, body = draft(a, eid, "Cornea clear both eyes. Assessment: myopia, both eyes. Plan: new contact lenses.", [{"code": "H52.13", "description": "Myopia, bilateral", "eye": "OU"}])
        shown = ok(listed(a, eid, body))["contact_lenses"]
        out += [[shown[k] for k in ("final", "od", "os")], sign(a, eid, {**body, "contact_lenses": "none"})[-1][0], sign(a, eid, {**body, "contact_lenses": shown["rx"]})[-1][0], *look()]
        out += [put(od=lens("-2.50"), os=lens("-2.75", cyl="-0.75", axis="20"), final=True), put(od=lens("-2.50"), final=True, reason="fits well"), *look()]
        out += [put(od=lens("-2.75"), final=True, reason="typing mistake", notes="2 weeks only"), *look()]
        ok(a("provider", "POST", f"/encounters/{eid}/amend", {"text": "The left eye was seen, too."}))
        out += [*look(), put(act="still right"), *look()]
        _, later = new_visit(a, pid=pid)
        found = ok(a("provider", "POST", f"/patients/{pid}/look-up", {"question": "contact lenses"}))      # the assistant finds them as entries of the chart
        assert "Biofinity" in json.dumps(found)
        out += [*look(later), put(later, od=lens("-7.00"), final=True), put(act="withdraw", reason="red eyes"), *look(later), put(act="still right")]
        out.append(a("provider", "POST", f"/encounters/{later}/cancel", {"reason": "opened by mistake", "seen": ["measurements"]})[0])
        name = ok(a("frontdesk", "GET", f"/patients/{pid}"))["last_name"]
        out = [x[0] if isinstance(x, tuple) and (x[0] == 403 or isinstance(x[1].get("detail"), list)) else x for x in out]      # the same refusal, worded by FastAPI
        bare = lambda x: {k: bare(v) for k, v in x.items() if k not in ("rx_id", "rx", "encounter_id", "visit", "created_at", "clinic", "physician", "by", "id")} if isinstance(x, dict) else [bare(v) for v in x] if isinstance(x, (list, tuple)) else x      # noqa: E731
        return json.loads(json.dumps(bare(out)).replace(name, "Visitor"))
    same(both, "contact lenses", story)


def test_the_glasses_shop_of_the_demo(both):
    """lib/demo_glasses.ts keeps the orders as the routes of glasses_shop_routes.py do. The demo writes no prescriptions, so the numbers of a pair it already has are signed on the server first."""
    _, other = both
    desk = lambda method, path, body=None: other("frontdesk", method, path, body)      # noqa: E731
    assert ok(other("admin", "GET", "/clinic/glasses-shop"))["on"] is True and desk("PUT", "/clinic/glasses-shop", {"on": False})[0] == 403 and other("provider", "GET", "/glasses-shop")[0] == 403
    ben = ok(desk("GET", "/patients/p1/glasses"))
    rx, frames = ben["rx"], ok(desk("GET", "/frames"))
    body = {"rx_id": rx["rx_id"], "use": "progressive", "material": "plastic", "extras": [], "pd_od": "32", "pd_os": "31.5", "height_od": "18", "height_os": "18", "frame_id": frames[0]["frame_id"], "own_frame": None, "note": None, "due": str(dt.date.today() + dt.timedelta(days=9)), "looked": [], "price": {"pays": "380.00"}}      # the frame, the lenses, 1% tax
    body["price"]["pays"] = f"{round((float(frames[0]['price']) + 249) * 101 + 1e-6) / 100:.2f}"
    assert desk("POST", f"/encounters/{rx['encounter_id']}/glasses-orders", {**body, "height_od": None})[0] == 422
    status, no = desk("POST", f"/encounters/{rx['encounter_id']}/glasses-orders", {**body, "pd_os": "36"})
    assert status == 409 and "differ by 4 mm" in str(no)
    assert desk("POST", f"/encounters/{rx['encounter_id']}/glasses-orders", {**body, "price": {"pays": "1.00"}})[0] == 409
    o = ok(desk("POST", f"/encounters/{rx['encounter_id']}/glasses-orders", body))
    assert (o["state"], o["right"], o["left"]) == ("lab", "+1.25 -0.50 x 095 add +2.50", "+1.00 -0.75 x 085 add +2.50") and ok(desk("GET", "/frames"))[0]["left"] == frames[0]["left"] - 1
    go = lambda n, **w: desk("POST", f"/glasses-orders/{o['order_id']}/steps", {"step": n + 1, **w})      # noqa: E731 (the price is a step, too)
    status, no = go(1, kind="came", right=o["left"], left=o["right"])
    assert status == 409 and "exchanged" in str(no)
    assert go(1, kind="picked")[0] == 409 and ok(go(1, kind="came", right=o["right"], left=o["left"]))["todo"]["what"] == "tell" and go(1, kind="told")[0] == 409
    assert ok(go(2, kind="told"))["state"] == "told" and go(3, kind="picked")[1]["detail"]["code"] == "unpaid" and ok(go(3, kind="picked", unpaid=f"${body['price']['pays']} is left to pay."))["state"] == "picked" and ok(go(4, kind="back"))["state"] == "told"
    assert ok(go(5, kind="cancelled", reason="changed their mind", frame_back=True))["state"] == "cancelled" and ok(desk("GET", "/frames"))[0]["left"] == frames[0]["left"]
    for r in ok(desk("GET", "/glasses-shop"))["open"]:       # the words of the seeded pairs are the server's own
        from app import glasses, glasses_shop
        raw = {"od": glasses_shop.reading(r["od"]), "os": glasses_shop.reading(r["os"])}
        raw = {k: {"sph": x.sphere, "cyl": x.cyl, "axis": x.axis, "add": x.add, "prism": []} for k, x in raw.items()}
        assert [glasses.line(raw["od"]), glasses.line(raw["os"]), str(glasses_shop.made(raw["od"], r["use"])), str(glasses_shop.made(raw["os"], r["use"]))] == [r["od"], r["os"], r["right"], r["left"]]
        assert r["cells"] == [["Right eye (OD)", *glasses._cells(raw["od"])], ["Left eye (OS)", *glasses._cells(raw["os"])]]


def test_the_money_of_the_glasses_shop_is_the_same_in_the_demo(both, env, h):  # noqa: F811
    """Random prices, payments, money given back, mistakes, orders anew, returns and steps taken back: the same press on both sides, the same answer and the same sums. GLASSES_N=, SEED=."""
    import random
    real, demo = both
    r, c = random.Random(int(os.environ.get("SEED", 3))), env["client"]
    prices = ok(demo("frontdesk", "GET", "/clinic/glasses-prices"))
    ok(real("admin", "PUT", "/clinic/glasses-shop", {"on": True}))
    assert ok(real("admin", "PUT", "/clinic/glasses-prices", {"prices": {k: v for k, v in prices.items() if k != "tax"}, "tax": prices["tax"]})) == prices
    rx = {**ok(demo("frontdesk", "GET", "/patients/p1/glasses"))["rx"]}
    total = {"none": ("161.60", {}), "case": ("171.70", {"items": [{"what": "Case", "amount": 10}]}), "less": ("90.90", {"discount": 70, "why": "Second pair"}), "plan": ("61.60", {"plan": "Madeup Vision", "plan_pays": 100}), "free": ("0.00", {"discount": 160, "why": "Our mistake"}), "wrong": ("1.00", {}), "much": ("0.00", {"discount": 900, "why": "Too dear"})}
    for _ in range(int(os.environ.get("GLASSES_N", 3))):
        eid, pid = signed_glasses(c, h)
        who = [(real, pid, eid, get_glasses(c, h, pid)["rx"]), (demo, "p1", rx["encounter_id"], rx)]
        pairs: list[list[str]] = []
        paid: list[list[str]] = []      # the number of each payment, on both sides
        for _ in range(28):
            seen = [{o["order_id"]: o for o in ok(a("frontdesk", "GET", f"/patients/{p}/glasses"))["orders"]} for a, p, *_ in who]
            at = lambda side, o: {k: at(side, v) for k, v in o.items() if k not in ("payment_id", "by", "day")} if isinstance(o, dict) else [at(side, x) for x in o] if isinstance(o, list) else o      # noqa: E731, B023
            looks = [[{"money": {**at(i, seen[i][x[i]]["money"]), "payments": sorted([at(i, y) for y in seen[i][x[i]]["money"]["payments"]], key=str)}, **{k: seen[i][x[i]][k] for k in ("state", "over", "can_go_back")}, "todo": (seen[i][x[i]]["todo"] or {}).get("what")} for x in pairs] for i in (0, 1)]
            assert looks[0] == looks[1], [(a, b) for a, b in zip(*looks) if a != b]
            owed = [[round(float(x["left_to_pay"]), 2) for x in ok(a("frontdesk", "GET", f"/patients/{p}/account"))["glasses"]] for a, p, *_ in who]
            assert owed[1][len(owed[1]) - len(owed[0]):] == owed[0]
            what = r.choice(["order", "price", "pay", "pay", "pay", "give", "void", "anew", "come", "picked", "end", "back"]) if pairs else "order"
            pair, ids, some = r.choice(pairs) if pairs else None, [str(uuid.uuid4()), str(uuid.uuid4())], r.choice(list(total))
            pays, ask = total[some]
            o = [seen[i][pair[i]] if pair else None for i in (0, 1)]
            part, how, keep, later = r.choice([1, 1, 0.5, 1.5]), r.choice(["card", "cash"]), r.random(), r.random() < .3
            wrong = r.choice(paid) if paid else None
            answers = []
            for i, (a, p, e, his) in enumerate(who):
                press = lambda path, x: a("frontdesk", "POST", path, x)      # noqa: E731, B023
                step = o[i] and {"step": o[i]["steps"][-1]["n"]}
                m = o[i] and o[i]["money"]
                if what in ("order", "anew"):
                    body = {"rx_id": his["rx_id"], "use": "distance", "material": "polycarbonate", "extras": [], "pd_od": "32", "pd_os": "31.5", "height_od": None, "height_os": None, "frame_id": None, "own_frame": "own frame", "note": None, "due": str(dt.date.today() + dt.timedelta(days=9)), "looked": [],
                            "price": None if some == "free" else {**ask, "pays": pays}, **({"instead_of": pair[i], "instead_step": step["step"]} if what == "anew" else {})}
                    x = press(f"/encounters/{e}/glasses-orders", body)
                    if x[0] == 409 and isinstance(x[1]["detail"], dict):
                        x = press(f"/encounters/{e}/glasses-orders", {**body, "looked": x[1]["detail"]["lines"]})
                elif what == "price":
                    x = press(f"/glasses-orders/{pair[i]}/price", {**step, **ask, "pays": pays})
                elif what in ("pay", "give"):
                    x = press(f"/glasses-orders/{pair[i]}/payments", {"payment_id": ids[i], "kind": "payment" if what == "pay" else "refund", "amount": f"{max(.01, abs(m['left'] or 1) * part):.2f}", "method": how, "left": m["left"] or 0})
                elif what == "void":
                    x = press(f"/payments/{wrong[i]}/void", {"payment_id": ids[i], "reason": "typed twice"}) if wrong else (0, None)
                else:
                    had = m["paid"] or 0
                    more = {"come": {"kind": "came", "right": o[i]["right"], "left": o[i]["left"]} if o[i]["state"] == "lab" else {"kind": "told"}, "picked": {"kind": "picked", **({"unpaid": f"${m['left'] or 0:.2f} is left to pay."} if later else {})}, "back": {"kind": "back"},
                            "end": {"kind": "returned" if o[i]["state"] == "picked" else "cancelled", "reason": "changed their mind", **({"paid": had, "give_back": f"{had * min(1, keep * 1.5):.2f}", **({} if later else {"method": how, "payment_id": ids[i]})} if had else {})}}[what]
                    x = press(f"/glasses-orders/{pair[i]}/steps", {**step, **more})
                answers.append(x)
            assert answers[0][0] == answers[1][0], (what, answers, o)
            if what in ("order", "anew") and answers[0][0] == 200:
                pairs.append([x[1]["order_id"] for x in answers])
            if answers[0][0] == 200 and what in ("pay", "give", "void", "end") and all(ids[i] in str(ok(who[i][0]("frontdesk", "GET", f"/patients/{who[i][1]}/account"))["payments"]) for i in (0, 1)):
                paid.append(ids)


def test_cost_estimates_and_a_balance_in_parts(both):
    """The same sheet, sums, refusals and plan as the server's (app/estimates.py, app/payment_plans.py)."""
    def story(a):
        pid, eid = new_visit(a)
        look = lambda who, **w: a("frontdesk", "POST", f"/patients/{who}/estimate/look", w)      # noqa: E731
        out = [look(pid, kind=k) for k in (None, "new", "injection", "laser")] + [look(pid, kind="follow-up", lines=[{"code": "92134", "units": 1}, {"code": "99999", "units": 1}]), a("technician", "POST", f"/patients/{pid}/estimate/look", {})[0]]
        ok(a("frontdesk", "POST", f"/patients/{pid}/eligibility"))      # from here on the insurer's answer counts
        out += [look(pid, kind="new"), look(pid, kind="injection")]
        # nobody is insured here: the whole bill is the patient's, and it is paid in parts
        own = ok(a("frontdesk", "POST", "/patients?confirm_new=true", {"first_name": "Vera", "last_name": "Visitor" + uuid.uuid4().hex[:3].translate(str.maketrans("0123456789", "ghijklmnop")), "dob": "1957-03-14"}))["patient_id"]
        _, eid = new_visit(a, pid=own)
        page = look(own, kind="new")
        out += [page, a("frontdesk", "POST", f"/patients/{own}/estimates", {"estimate_id": str(uuid.uuid4()), "kind": "new", "version": "old"})]
        mine = str(uuid.uuid4())
        out += [a("frontdesk", "POST", f"/patients/{own}/estimates", {"estimate_id": mine, "kind": "new", "version": page[1]["page"]["version"]}) for _ in range(2)] + [look(own, kind="new")]
        _, body = draft(a, eid, "Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year.", [{"code": "H25.12", "description": "Age-related nuclear cataract, left eye", "eye": "OS"}])
        claim = sign(a, eid, body)[-1][1]["claim"]
        ok(a("biller", "POST", f"/claims/{claim['claim_id']}/bill-patient", {"reason": "no insurance", "amount": claim["total_charges"]}))
        owes, today = ok(a("frontdesk", "GET", f"/patients/{own}/account"))["balance"], dt.date.today()
        agree = lambda **w: a("frontdesk", "POST", f"/patients/{own}/payment-plans", {"plan_id": str(uuid.uuid4()), "balance": owes, "monthly": "30.00", "first_on": str(today + dt.timedelta(days=9)), "instead": [x["plan_id"] for x in ok(a("frontdesk", "GET", f"/patients/{own}/account"))["plans"]], **w})      # noqa: E731
        stands = lambda: [float(x["balance"]) if k == "balance" else x[k] for x in [ok(a("frontdesk", "GET", f"/patients/{own}/account"))] for k in ("balance", "plans")] + [[x["plans"] for x in ok(a("biller", "GET", "/balances")) if x["patient_id"] == own]]      # noqa: E731
        out += [agree(balance="1.00"), agree(monthly="1.00"), agree(first_on=str(today - dt.timedelta(days=1))), agree(first_on=str(today + dt.timedelta(days=400))), *stands(), agree(), *stands()]
        pay = lambda amount, **w: a("frontdesk", "POST", f"/patients/{own}/payments", {"payment_id": str(uuid.uuid4()), "kind": "payment", "amount": amount, "method": "cash", **w})[0]      # noqa: E731
        out += [pay("30.00"), *stands(), agree(instead=[]), agree(balance=f"{float(owes) - 30:.2f}", monthly="20.00", first_on=str(today)), *stands()]
        plan = ok(a("frontdesk", "GET", f"/patients/{own}/account"))["plans"][0]["plan_id"]
        out += [a("frontdesk", "GET", f"/payment-plans/{plan}/paper"), [x for x in ok(a("frontdesk", "GET", "/payment-plans/late")) if x["patient_id"] == own], a("frontdesk", "POST", f"/payment-plans/{plan}/end", {"reason": "pays it all"})[0], a("frontdesk", "POST", f"/payment-plans/{plan}/end", {"reason": "pays it all"}), *stands()]
        bare = lambda x: {k: bare(v) for k, v in x.items() if k not in ("clinic", "provider", "version", "agreed_by", "given_by", "patient", "patient_id", "plan_id", "estimate_id", "payer")} if isinstance(x, dict) else [bare(v) for v in x] if isinstance(x, (list, tuple)) else x      # noqa: E731
        return bare(out)
    same(both, "estimates and plans", story)


def test_the_histories_of_the_demos_patients_read_as_the_server_writes_them(both):
    from app import checkin_answers as ca
    demo = both[1]
    ok(demo("technician", "GET", "/appointments"))
    kept = demo.ask("store", "GET", "", None)[1] if hasattr(demo, "ask") else demo("store", "GET", "")[1]
    assert len([h for h in kept["histories"] if h["by"] == "Demo Technician" and h["patient_id"] in ("p0", "p10")]) == 2
    for h in kept["histories"]:
        assert ca.Said(**h["said"]).model_dump() == h["said"]
        assert [tuple(x) for x in h["lines"]] == ca.lines(h["said"])
    [dev] = [t for t in kept["tablets"] if t["patient_id"] == "p3"]      # the technician finds his answers waiting
    assert ca.Answers(**dev["answers"]).model_dump(mode="json") == dev["answers"] and dev["done_at"]
    rows = ok(demo("technician", "GET", "/patients/p3/history"))["checkin"]["rows"]
    assert {"Sulfa", "High blood pressure"} <= {w for r in rows for w in ("Sulfa", "High blood pressure") if w in r["text"]}, rows
