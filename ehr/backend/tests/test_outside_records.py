"""A record from another practice on a chart (app/outside_records.py, migration 084): whose it is, that nothing enters a chart without the press, that the drug checks count it until then, and that taking the wrong one off
takes all of it off. Real PostgreSQL, made-up patients and records."""
import datetime as dt
import random

import psycopg
import pytest

from app import outside_records, record_reading
from tests import record_maker as maker, test_join_charts as joins
from tests.test_documents import asked, file_it, paper, patient, q, store, who  # noqa: F401
from tests.test_join_charts import h  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

PEN = {"what": "Penicillin", "state": "now", "how": "hives"}


def record(p, make=maker.ccda, who_=None, number=None, **lists):
    return make({"who": {"first_name": p["first_name"], "last_name": p["last_name"], "dob": str(p["dob"]), **(who_ or {})}, "number": number or random.randint(1, 10**9), **lists})


def bring(env, who, data, status=(200, 201)):  # noqa: F811
    r = env["client"].post("/documents", headers=who["desk"], content=data)
    assert r.status_code in (status if isinstance(status, tuple) else (status,)), r.text
    return r.json().get("document_id") or r.json()


def pages(env, doc):  # noqa: F811
    return list(range(q(env, "SELECT jsonb_array_length(pages) AS n FROM incoming_documents WHERE document_id = %s", doc)[0]["n"]))


def filed(env, who, p, looked=(), **lists):  # noqa: F811
    doc = bring(env, who, record(p, **lists))
    file_it(env, who, doc, p, kind="outside", pages=pages(env, doc), looked=list(looked))
    return doc


def box(env, who, p, role="tech"):  # noqa: F811
    r = env["client"].get(f"/patients/{p['id']}/history", headers=who[role])
    assert r.status_code == 200, r.text
    return r.json()["outside"]


def press(env, who, b, keep=None, role="tech", status=200, **change):  # noqa: F811
    r = env["client"].post(f"/outside-records/{b['document_id']}/review", headers=who[role], json={"keep": [x["id"] for x in b["rows"] if x["on"]] if keep is None else keep, "state": b["state"], **change})
    assert r.status_code == status, r.text
    return r.json()


def add(env, who, p, what, **x):  # noqa: F811
    r = env["client"].post(f"/patients/{p['id']}/{what}", headers=who["doctor"], json=x)
    assert r.status_code == 201, r.text
    return r.json()


def chart(env, p):  # noqa: F811
    return {"allergies": q(env, "SELECT substance, reaction, severity, source FROM allergies WHERE patient_id = %s AND removed_at IS NULL ORDER BY substance", p["id"]),
            "medications": q(env, "SELECT name, eye, sig, source FROM medications WHERE patient_id = %s AND status = 'active' ORDER BY name", p["id"]),
            "problems": q(env, "SELECT description, code, eye, source FROM problems WHERE patient_id = %s AND status = 'active' ORDER BY description", p["id"])}


def visit(env, who, p):  # noqa: F811
    r = env["client"].post("/encounters", headers=who["doctor"], json={"patient_id": p["id"]})
    assert r.status_code in (200, 201), r.text
    return r.json()["encounter_id"]


def stops(env, who, eid, *names):  # noqa: F811
    r = env["client"].post(f"/encounters/{eid}/check-meds", headers=who["doctor"], json={"medications": [{"name": n, "eye": "OU", "sig": "twice a day"} for n in names]}).json()
    return " ".join(a["message"] for a in (r["alerts"] if isinstance(r, dict) else r) if a["severity"] == "stop").lower()


def texts(b, kind=None):
    return [x["text"] for x in b["rows"] if kind in (None, x["kind"])]


# ---------- whose it is ----------

@pytest.mark.parametrize("make", [maker.ccda, maker.fhir], ids=["ccda", "fhir"])
def test_from_the_file_to_the_chart(env, who, make):  # noqa: F811
    p, full = patient(env), {"allergies": [PEN], "medications": [{"what": "Latanoprost 0.005%", "state": "now", "how": "1 drop at bedtime", "eye": "OU"}, {"what": "Timolol 0.5%", "state": "over"}],
                                                "problems": [{"what": "Asthma", "state": "now", "code": "J45.909"}]}
    doc = bring(env, who, record(p, make, **full))
    x = paper(env, who, doc)
    assert (x["kind"], x["patient"]["patient_id"], x["from"]) == ("outside", p["id"], "Lakeside Eye"), x
    assert box(env, who, p) is None and not any(chart(env, p).values())      # waiting papers are on no chart
    assert file_it(env, who, doc, p, kind="outside", pages=pages(env, doc))
    eid = visit(env, who, p)
    b = box(env, who, p)
    assert all(r["on"] for r in b["rows"]) and len(b["rows"]) == 3 and b["from"] == "Lakeside Eye" and any("Timolol" in w for w in b["quiet"]), b
    assert not any(chart(env, p).values())      # filed is not entered
    warned = stops(env, who, eid, "amoxicillin", "timolol")
    assert "penicillin" in warned and "asthma" in warned and "record from another practice" in warned, warned
    assert press(env, who, b)["outside"] is None
    c = chart(env, p)
    assert [(a["substance"], a["reaction"], a["source"]) for a in c["allergies"]] == [("Penicillin", "hives", "record from Lakeside Eye")]
    assert [(m["name"], m["eye"], m["sig"]) for m in c["medications"]] == [("Latanoprost 0.005%", "OU", "1 drop at bedtime")] and [(x["code"], x["source"]) for x in c["problems"]] == [("J45.909", "record from Lakeside Eye")]
    after = stops(env, who, eid, "amoxicillin", "timolol")
    assert "penicillin" in after and "asthma" in after and "another practice" not in after
    press(env, who, b, status=409)      # a second press enters nothing twice


def test_the_wrong_person_is_never_chosen(env, who):  # noqa: F811
    p = patient(env)
    for change in ({"first_name": "Petra"}, {"dob": "1911-01-01"}, {"sex": "M"}):
        doc = bring(env, who, record(p, who_=change, allergies=[PEN]))
        x = paper(env, who, doc)
        if change != {"sex": "M"}:
            assert x["patient"] is None, (change, x)
        d = file_it(env, who, doc, p, kind="outside", pages=pages(env, doc), status=409)["detail"]["differs"]
        assert d and not any("page" in s.lower() for s in d), d      # a record has one owner, no pages
    assert box(env, who, p) is None and not any(chart(env, p).values())


def test_words_about_another_patient_are_said(env, who):  # noqa: F811
    p = patient(env)
    data = record(p, allergies=[PEN]).replace(b"</structuredBody>", b"<component><section><title>Notes</title><text><paragraph>Patient: Olga Otherwise, DOB: 01/02/1933</paragraph></text></section></component></structuredBody>")
    doc = bring(env, who, data)
    assert paper(env, who, doc)["patient"] is None
    d = " ".join(asked(env, who, doc, p, ",".join(map(str, pages(env, doc)))))
    assert "Olga Otherwise" in d and "01/02/1933" in d


def test_a_record_is_filed_whole_and_as_nothing_else(env, who):  # noqa: F811
    p = patient(env)
    doc = bring(env, who, record(p, problems=[{"what": f"Finding number {i} of many", "state": "now"} for i in range(70)]))
    n = pages(env, doc)
    assert len(n) > 1
    file_it(env, who, doc, p, kind="outside", pages=n[:1], status=422)
    for kind in ("referral", "report", "other"):
        file_it(env, who, doc, p, kind=kind, pages=n, status=422)
    file_it(env, who, doc, p, kind="outside", pages=n)


def test_it_comes_in_by_hand_only_and_once(env, who):  # noqa: F811
    p = patient(env)
    data = record(p, allergies=[PEN])
    doc = bring(env, who, data)
    assert env["client"].post("/documents", headers=who["desk"], content=data).json()["status"] == "already"
    assert q(env, "SELECT count(*) AS n FROM incoming_documents WHERE document_id = %s OR sha256 = (SELECT sha256 FROM incoming_documents WHERE document_id = %s)", doc, doc)[0]["n"] == 1
    for bad in (b"<a/>", b'{"resourceType":"Patient"}', maker.ccda({}, head='<!DOCTYPE x [<!ENTITY f SYSTEM "file:///etc/passwd">]>')):
        bring(env, who, bad, 422)
    assert env["client"].post("/documents", headers=who["tech"], content=data).status_code == 403


def test_a_paper_is_no_record(env, who):  # noqa: F811
    from tests.paper_maker import pdf
    p = patient(env)
    doc = bring(env, who, pdf(f"Patient: {p['first_name']} {p['last_name']}\nDOB: {p['dob']}\nlab"))
    file_it(env, who, doc, p, kind="outside", status=422)


# ---------- the comparison ----------

def test_what_stands_on_the_chart_is_not_offered_again(env, who):  # noqa: F811
    p = patient(env)
    add(env, who, p, "allergies", substance="penicillin")
    add(env, who, p, "medications", name="latanoprost 0.005%", eye="OU", sig="one drop at bedtime")
    filed(env, who, p, allergies=[PEN], medications=[{"what": "Latanoprost 0.005%", "state": "now", "how": "twice a day", "eye": "OU"}, {"what": "Latanoprost 0.005%", "state": "now", "how": "at bedtime", "eye": "OS"}], problems=[])
    b = box(env, who, p)
    assert not any(r["on"] for r in b["rows"]) and {r["kind"] for r in b["rows"]} <= {"ask"}, b
    assert any("hives" in t for t in texts(b)) and any("twice a day" in t for t in texts(b))      # what differs is said
    press(env, who, b)
    assert len(chart(env, p)["allergies"]) == 1 and chart(env, p)["medications"][0]["sig"] == "one drop at bedtime"


def test_taken_off_here_is_not_ticked(env, who):  # noqa: F811
    p = patient(env)
    a = add(env, who, p, "allergies", substance="Penicillin")
    m = add(env, who, p, "medications", name="timolol 0.5%", eye="OU", sig="twice a day")
    assert env["client"].post(f"/allergies/{a['allergy_id']}/remove", headers=who["doctor"], json={"reason": "never had it"}).status_code == 200
    assert env["client"].post(f"/medications/{m['med_id']}/stop", headers=who["doctor"], json={"reason": "asthma"}).status_code == 200
    filed(env, who, p, allergies=[PEN], medications=[{"what": "Timolol 0.5%", "state": "now", "eye": "OU"}])
    b = box(env, who, p)
    assert len(b["rows"]) == 2 and not any(r["on"] for r in b["rows"]) and "never had it" in b["rows"][0]["why"] and "asthma" in b["rows"][1]["why"], b


def test_what_contradicts_the_chart_changes_nothing(env, who):  # noqa: F811
    p = patient(env)
    add(env, who, p, "allergies", substance="Sulfa")
    add(env, who, p, "problems", description="Asthma")
    doc = bring(env, who, record(p, maker.fhir, allergies=[{"what": "No known allergies", "state": "now"}], problems=[{"what": "Asthma", "state": "over"}]))
    file_it(env, who, doc, p, kind="outside", pages=pages(env, doc))
    b = box(env, who, p)
    assert len(texts(b, "ask")) == 2 == len(b["rows"]) and "Sulfa" in texts(b)[0], b
    press(env, who, b, keep=["0"], status=409)      # a question cannot be ticked
    press(env, who, b)
    assert len(chart(env, p)["allergies"]) == 1 == len(chart(env, p)["problems"])


def test_doubtful_lines_count_in_the_checks_and_are_not_ticked(env, who):  # noqa: F811
    p = patient(env)
    filed(env, who, p, allergies=[{"what": "Penicillin", "state": "vague"}, {"what": "Sulfa", "state": "over"}, {"what": "Latex", "state": "denied"}], said={"allergies": ["Penicillin", "Sulfa", "Latex", "Brimonidine: eyes swell shut"]})
    b, eid = box(env, who, p), visit(env, who, p)
    assert [(r["text"], r["on"]) for r in b["rows"] if r["kind"] == "allergies"] == [("Penicillin", False)] and any("Brimonidine" in t for t in texts(b, "ask")), b
    warned = stops(env, who, eid, "amoxicillin", "brimonidine", "dorzolamide")
    assert "penicillin" in warned and "brimonidine" in warned and "sulfa" not in warned, warned
    press(env, who, b)      # looked at, nothing taken: from now on the chart alone counts
    assert stops(env, who, eid, "amoxicillin", "brimonidine") == ""


def test_an_older_screen_is_refused(env, who):  # noqa: F811
    p = patient(env)
    filed(env, who, p, allergies=[PEN])
    b = box(env, who, p)
    add(env, who, p, "allergies", substance="Penicillin")
    press(env, who, b, status=409)
    assert len(chart(env, p)["allergies"]) == 1


def test_two_records_one_after_the_other(env, who):  # noqa: F811
    p = patient(env)
    filed(env, who, p, allergies=[PEN])
    filed(env, who, p, allergies=[PEN, {"what": "Sulfa", "state": "now"}])
    eid = visit(env, who, p)
    assert "sulfa" in stops(env, who, eid, "dorzolamide")      # both count, also the one behind
    press(env, who, box(env, who, p))
    b = box(env, who, p)
    assert texts(b, "allergies") == ["Sulfa"]
    press(env, who, b)
    assert box(env, who, p) is None and [a["substance"] for a in chart(env, p)["allergies"]] == ["Penicillin", "Sulfa"]


# ---------- the wrong chart ----------

def test_the_wrong_record_comes_off_as_a_whole(env, who):  # noqa: F811
    p, other = patient(env), patient(env)
    doc = filed(env, who, p, allergies=[PEN], medications=[{"what": "Latanoprost 0.005%", "state": "now", "eye": "OU"}], problems=[{"what": f"Finding number {i} of many", "state": "now"} for i in range(70)])
    b, eid = box(env, who, p), visit(env, who, p)
    press(env, who, b, keep=[r["id"] for r in b["rows"] if r["kind"] != "problems"])
    row = q(env, "SELECT study_id, pages FROM incoming_documents WHERE document_id = %s", doc)[0]
    r = env["client"].post(f"/imaging/instances/{row['pages'][1]['id']}/remove", headers=who["admin"], json={"reason": "wrong patient"})
    assert r.status_code == 200 and "whole record" in r.json()["message"], r.text
    assert q(env, "SELECT count(*) AS n FROM imaging_instances WHERE study_id = %s AND status = 'stored'", row["study_id"])[0]["n"] == 0 and box(env, who, p) is None
    t = q(env, "SELECT role, detail, urgent FROM tasks WHERE patient_id = %s AND title LIKE 'Check the lists:%%' AND status = 'open'", p["id"])
    assert len(t) == 1 and t[0]["role"] == "technician" and t[0]["urgent"] and "Penicillin" in t[0]["detail"] and "Latanoprost" in t[0]["detail"]
    again = [x for x in env["client"].get("/documents", headers=who["desk"]).json()["papers"] if x["note"] and p["last_name"] in x["note"]]
    assert len(again) == 1 and again[0]["patient"] is None and len(pages(env, again[0]["document_id"])) == len(row["pages"])
    d = asked(env, who, again[0]["document_id"], other, ",".join(map(str, pages(env, again[0]["document_id"]))))
    file_it(env, who, again[0]["document_id"], other, kind="outside", pages=pages(env, again[0]["document_id"]), looked=d)
    assert any("Penicillin" in x for x in texts(box(env, who, other))) and eid


def test_taken_off_before_anybody_looked_counts_no_more(env, who):  # noqa: F811
    p = patient(env)
    doc, eid = filed(env, who, p, allergies=[PEN]), visit(env, who, p)
    assert "penicillin" in stops(env, who, eid, "amoxicillin")
    b = box(env, who, p)
    i = q(env, "SELECT pages -> 0 ->> 'id' AS id FROM incoming_documents WHERE document_id = %s", doc)[0]["id"]
    assert env["client"].post(f"/imaging/instances/{i}/remove", headers=who["admin"], json={"reason": "wrong patient"}).status_code == 200
    assert stops(env, who, eid, "amoxicillin") == "" and box(env, who, p) is None
    press(env, who, b, status=409)
    assert not any(chart(env, p).values()) and not q(env, "SELECT 1 FROM tasks WHERE patient_id = %s AND title LIKE 'Check the lists:%%'", p["id"])


def test_the_rules_of_the_table(env, who):  # noqa: F811
    p = patient(env)
    doc = filed(env, who, p, allergies=[PEN])
    for sql in ("UPDATE incoming_documents SET record = '{}' WHERE document_id = %s", "UPDATE incoming_documents SET looked_at = now() WHERE document_id = %s"):
        with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(env["owner"]) as c:
            c.execute(sql, (doc,))
    press(env, who, box(env, who, p))
    with pytest.raises(psycopg.errors.CheckViolation), psycopg.connect(env["owner"]) as c:
        c.execute("UPDATE incoming_documents SET kept = '[]' WHERE document_id = %s", (doc,))


def test_who_may_look_and_press(env, who):  # noqa: F811
    p = patient(env)
    filed(env, who, p, allergies=[PEN])
    b = box(env, who, p)
    for role in ("desk", "biller", "admin"):
        press(env, who, b, role=role, status=403)
    assert q(env, "SELECT 1 FROM audit_logs WHERE table_name = 'incoming_documents' AND record_id = %s AND action = 'READ'", b["document_id"])
    press(env, who, b, role="doctor")


# ---------- random records against a second account ----------

def test_random_records_against_random_charts():
    """Nothing of a list vanishes: every entry is a line, on the chart already, or named in the quiet words; only what is plainly so now is ticked; denied and ended entries are never a line to tick."""
    rng, names = random.Random(5), ["Penicillin", "Sulfa", "Latex", "Codeine", "Iodine"]
    drugs, ills = ["Latanoprost 0.005%", "Timolol 0.5%", "Aspirin 81 mg", "Metformin 500 mg"], ["Asthma", "Cataract", "Glaucoma", "Hypertension"]
    for n in range(300):
        pick = lambda xs, eyes: [{"what": w, "state": rng.choice(["now", "over", "denied", "vague"]), **({"eye": e} if eyes and (e := rng.choice([None, "OD", "OS", "OU"])) else {})} for w in rng.sample(xs, rng.randint(0, min(3, len(xs))))]      # noqa: E731
        rec = {"allergies": pick(names, False), "medications": pick(drugs[:2], True) + pick(drugs[2:], False), "problems": pick(ills, False)}
        r = record_reading.understood(rng.choice([maker.ccda, maker.fhir])(rec))
        r = {"from": None, **r.lists, "none": r.none, "denied": r.denied, "quoted": r.quoted, "left": r.left}
        have = {"allergies": [{"substance": w, "reaction": None, "severity": None} for w in rng.sample(names, rng.randint(0, 2))], "medications": [{"name": w, "eye": "OU" if w in drugs[:2] else "NA", "sig": None, "use_kind": None, "med_id": w} for w in rng.sample(drugs, rng.randint(0, 2))],
                "problems": [{"description": w, "code": None, "eye": "NA"} for w in rng.sample(ills, rng.randint(0, 2))], "off": {k: [] for k in outside_records.KINDS}}
        rows, quiet = outside_records.rows(r, have)
        said = outside_records.words(r)
        for kind, items in rec.items():
            there = {x.get("substance") or x.get("name") or x["description"] for x in have[kind]}
            for x in items:
                mine = [t for t in rows if x["what"] in t["text"] and t["of"] == kind]
                offered = [t for t in mine if t["put"]]
                counted = any(x["what"] in w for w in said["taken" if kind == "medications" else kind])
                known = x["what"] in there
                where = (n, kind, x, have[kind], rows, quiet)
                if x["state"] in ("now", "vague"):
                    assert counted and (known and not offered or not known and [t["on"] for t in offered] == [x["state"] == "now"]), where
                else:
                    assert not counted and not offered and (mine if known else any(x["what"] in w for w in quiet)), where


def test_dates_are_the_clinics():
    assert outside_records.day_of({"decided_at": dt.datetime(2027, 1, 2, 3, tzinfo=dt.timezone.utc)}, dt.timezone(dt.timedelta(hours=-6))) == dt.date(2027, 1, 1)


def test_an_eye_the_chart_lacks_is_asked_about():
    """Glaucoma of the left eye here, of both eyes there: neither offered as something new nor taken for known."""
    have = {"allergies": [], "medications": [{"name": "Latanoprost 0.005%", "eye": "OS", "sig": "at bedtime", "use_kind": None}], "problems": [{"description": "Glaucoma", "code": None, "eye": "OS"}], "off": {k: [] for k in outside_records.KINDS}}
    item = {"also": [], "state": "now", "why": None, "code": None}
    rec = {"allergies": [], "medications": [{**item, "what": "Latanoprost 0.005%", "eye": "OU", "how": "at bedtime"}], "problems": [{**item, "what": "Glaucoma", "eye": "OU"}], "none": {}, "denied": [], "quoted": {k: [] for k in outside_records.KINDS}, "left": []}
    assert [(r["kind"], "both eyes" in r["text"]) for r in outside_records.rows(rec, have)[0]] == [("ask", True)] * 2
    for x in rec["medications"] + rec["problems"]:
        x["eye"] = "OS"
    assert not outside_records.rows(rec, have)[0]


# ---------- what the separate reviewer forced ----------

def put_rows(**lists):
    r = record_reading.main(maker.ccda(lists))["record"]
    return r, outside_records.rows(r, {"allergies": [], "medications": [], "problems": [], "off": {"allergies": [], "medications": [], "problems": []}})[0]


def test_a_code_that_says_something_else_is_not_ticked():
    _, rows = put_rows(problems=[{"what": "Cataract", "state": "now", "code": "H40.1131"}, {"what": "Glaucoma", "state": "now", "code": "H40.1131"}])
    wrong, right = rows
    assert not wrong["on"] and "stands for" in wrong["why"] and "stands for" not in (right["why"] or "")


def test_an_entry_without_a_name_can_never_be_put_on_a_list():
    r, rows = put_rows(allergies=[{"what": "", "state": "now"}], said={"allergies": []})
    assert r["allergies"] and [x["put"] for x in rows] == [None] and "without a name" in rows[0]["text"]
    assert outside_records.words(r)["allergies"] == []


def test_medicines_that_stand_only_in_words_count_in_the_checks():
    from app import told_meds
    r, rows = put_rows(medications=[], said={"medications": ["eliquis, 1 tab BID"]})
    assert any("eliquis" in x["text"] for x in rows) and any(told_meds.taken(w, []) for w in outside_records.words(r)["taken"])


def test_a_record_filed_while_two_charts_were_one(env, who, h):  # noqa: F811
    """Nobody has said yet whose it is: after the separation its allergies and diseases count on both charts, and the technician hears of all of it."""
    a, b = joins.two(env, h)
    number = joins.joined(env, h, a, b)
    p = {**q(env, "SELECT first_name, last_name, dob FROM patients WHERE patient_id = %s", a)[0], "id": str(a)}
    filed(env, who, p, allergies=[PEN], medications=[{"what": "Warfarin 5 mg", "state": "now"}], problems=[{"what": "Asthma", "state": "now"}, {"what": "Iritis", "state": "over"}])
    assert joins.separate(env, h, number).status_code == 200
    for pid in (a, b):
        said = stops(env, who, visit(env, who, {"id": pid}), "amoxicillin", "timolol")
        assert "penicillin" in said and "asthma" in said, (pid == a, said)
        t = q(env, "SELECT detail FROM tasks WHERE patient_id = %s AND role = 'technician' AND status = 'open'", pid)
        assert any("Penicillin" in x["detail"] and "Warfarin 5 mg" in x["detail"] and "Asthma" in x["detail"] and "another practice" in x["detail"] for x in t), t
    assert box(env, who, p) and not box(env, who, {"id": b})


def png():
    import io
    from PIL import Image
    f = io.BytesIO()
    Image.new("RGB", (60, 60), (200, 200, 200)).save(f, "PNG")
    return f.getvalue()


@pytest.mark.parametrize("many", [0, 70])
def test_a_page_that_was_replaced_takes_the_whole_record_along(env, who, many):  # noqa: F811
    p = patient(env)
    doc, eid = filed(env, who, p, allergies=[PEN], problems=[{"what": f"Finding number {i} of many", "state": "now"} for i in range(many)]), visit(env, who, p)
    row = q(env, "SELECT study_id, pages FROM incoming_documents WHERE document_id = %s", doc)[0]
    r = env["client"].post(f"/imaging/{row['study_id']}/instances?replaces={row['pages'][0]['id']}", headers={**who["tech"], "Content-Type": "image/png"}, content=png())
    assert r.status_code == 201, r.text
    assert box(env, who, p) and "penicillin" in stops(env, who, eid, "amoxicillin")
    new = q(env, "SELECT instance_id FROM imaging_instances WHERE replaces_instance_id = %s", row["pages"][0]["id"])[0]["instance_id"]
    r = env["client"].post(f"/imaging/instances/{new}/remove", headers=who["admin"], json={"reason": "wrong patient"})
    assert r.status_code == 200 and "whole record" in r.json()["message"], r.text
    assert box(env, who, p) is None and stops(env, who, eid, "amoxicillin") == ""
    assert len(q(env, "SELECT 1 FROM incoming_documents WHERE part_of = %s AND jsonb_array_length(pages) = %s", doc, len(row["pages"]))) == 1
