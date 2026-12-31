"""What does the insurer need for Eylea? (app/insurer_check.py): whole known wordings, first what is not in the record, and never a word that sounds like an approval."""
import datetime as dt
import json
import random
import re
import uuid
from pathlib import Path

import psycopg
import pytest

from app import insurer_check as ic, look_up, papers
from tests.test_integrity import h, new_visit  # noqa: F401
from tests.test_join_charts import joined, separate, two
from tests.test_look_up import CHART, D, T, TODAY, V1, V2, V3, med, note, scan  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401

W = json.loads((Path(__file__).parent / "insurer_wordings.json").read_text())      # read by web/e2e/assistant_unit.mjs as well
PATIENT = {"dob": D(1950, 5, 6), "sex": "F", "phone": None, "language": None, "needs_interpreter": None, "eligibility": [], "insurance_payer_id": "AETNA", "insurance_member_id": "M1"}


def listed(*a, **k):
    return {"source": "visit", "use_kind": None, "use_on": None, **med(*a, **k)}


MEDS = [{"source": "visit", "use_kind": None, "use_on": None, **m} for m in CHART["medications"]]


def ask(q, **k):
    return look_up.search(q, {**CHART, "patient": PATIENT, "medications": MEDS, **k}, TODAY)


def need(q="What does the insurer need for Eylea, right eye?", **k):
    return ask(q, **k)["insurer"]


def rows(n, eye, title):
    e = next(e for e in n["eyes"] if e["eye"] == eye)
    return next(([(r["on"], r["text"]) for r in p["rows"]] for p in e["parts"] if p["title"].startswith(title)), [])


@pytest.mark.parametrize("q, drug, eye", W["asked"])
def test_what_is_asked(q, drug, eye):
    assert ic.understand(q) == (drug, eye) and ic.wanted(q)
    got = ask(q)
    assert got["insurer"]["drug"] == drug and got["insurer"]["eye"] == eye and not got.get("short") and not got["chart"]


@pytest.mark.parametrize("q", W["none"])
def test_another_question(q):
    assert ic.understand(q) is None and "insurer" not in ask(q)


def test_the_rows_of_one_eye():
    n = need(prior_auths=[dict(cpt_code="67028", drug="Eylea", eye="OD", status="approved", auth_number="A7", valid_until=D(2026, 12, 1), created_at=T(2026, 6, 1)), dict(cpt_code="67028", drug="Vabysmo", eye="OD", status="approved", auth_number="V1", valid_until=D(2027, 6, 1), created_at=T(2026, 6, 1)),
                          dict(cpt_code="67028", drug="Eylea", eye="OS", status="denied", auth_number=None, valid_until=None, created_at=T(2026, 7, 1)), dict(cpt_code="67028", drug=None, eye=None, status="requested", auth_number=None, valid_until=None, created_at=T(2026, 8, 1))])
    assert n["title"] == "Eylea, right eye" and n["insurer"] == "AETNA" and [e["eye"] for e in n["eyes"]] == ["OD"]
    # never the approval of another drug or of the other eye, and one that has ended is said to be over
    assert n["approvals"] == ["Eylea, code 67028, right eye: approved (asked Jun 1, 2026), number A7, valid until Dec 1, 2026, which is over", "No drug named, code 67028, no eye named: requested (asked Aug 1, 2026)"]
    assert rows(n, "OD", "Diagnoses") == [(None, "Primary open-angle glaucoma, bilateral, mild stage (H40.1131), Sep 10, 2025")]
    assert rows(n, "OD", "Vision and pressure, last measured at a signed visit 104 days ago") == [("2026-09-12", "pressure 16*"), ("2026-03-10", "pressure 17"), ("2025-09-10", "pressure 21")]
    assert rows(n, "OD", "Treatments") == [(None, "Intravitreal injection: aflibercept 2 mg (Eylea), May 5, 2026 to Jun 5, 2026, 2 times")]
    assert n["corrections"] == [{"on": "2026-09-12", "text": "The hole is in the LEFT eye. (written Sep 13, 2026)"}] and n["star"]
    assert "None of the injections and implants for the retina is on file, right eye." in n["missing"] and "No read of a scan is on file, right eye." in n["missing"]


def test_was_it_approved_is_answered_from_the_approvals():
    """Before, "Did the insurance approve Eylea?" was answered "No entry holds insurance or approve", also when an approval was on file."""
    q = "Did the insurance approve Eylea?"
    assert need(q)["approvals"] == []      # the page: "No approval for Eylea is written down here."
    assert need(q, prior_auths=[dict(cpt_code="67028", drug="aflibercept 2 mg (Eylea)", eye="OS", status="approved", auth_number="B2", valid_until=None, created_at=T(2026, 6, 1))])["approvals"] == ["aflibercept 2 mg (Eylea), code 67028, left eye: approved (asked Jun 1, 2026), number B2"]


def test_what_was_tried_before_with_the_reason_written_then():
    n = need("What has she tried before Rhopressa in the left eye?")
    assert rows(n, "OS", "Other medicines that lower the pressure") == [(None, "latanoprost 0.005%: at bedtime, both eyes, Mar 10, 2026 to now"), (None, "timolol 0.5%: twice a day, both eyes, Sep 10, 2025 to Mar 10, 2026: “burning”")]
    assert rows(n, "OS", "What the signed notes say") == [("2026-03-10", "“Stop timolol.” (names no eye)"), ("2026-03-10", "“Timolol burns.” (names no eye)")]
    n = need("What does the insurer need for Rhopressa?", medications=[listed("timolol 0.5%", "", "OD", "stopped", T(2025, 1, 1), T(2025, 6, 1), None)])
    assert "No reason is written for stopping timolol 0.5%, right eye (Jun 1, 2025)." in n["missing"]


def test_what_is_missing_stands_first_and_the_other_eye_is_one_line():
    n = need("What does the insurer need for Eylea?", patient={**PATIENT, "insurance_payer_id": None, "insurance_member_id": None}, notes=[], encounters=[], medications=[], imaging=[])
    assert n["missing"][0] == "No insurer is on file." and "No vision or pressure was measured at a signed visit, right and left eye." in n["missing"] and len(n["missing"]) == len(set(n["missing"]))
    assert need(patient={**PATIENT, "insurance_member_id": None})["missing"][0] == "No member number is on file."
    one = [dict(name="Intravitreal injection", drug=None, note=None, done_on=D(2026, 7, 5), eye="OS", removed_at=None)]
    n = need("What does the insurer need for Eylea?", treatments=one, notes=[note(V1, {"iop_od": "21"})], medications=[])
    assert [e["empty"] for e in n["eyes"]] == [True, False] and not any("right eye" in m for m in n["missing"])
    assert "Which drug was injected on Jul 5, 2026, left eye, is not recorded." in n["missing"]


def test_no_drug_was_named():
    n = need("Is my documentation enough for the injection today?")
    assert n["which"] == ["Eylea"] and not n["eyes"] and not n["missing"]
    shots = [dict(name="Intravitreal injection", drug=d, note=None, done_on=D(2026, m, 5), eye=e, removed_at=None) for d, m, e in (("bevacizumab (Avastin)", 1, "OD"), ("faricimab (Vabysmo)", 5, "OD"), ("something new", 6, "OD"), ("aflibercept 8 mg (Eylea HD)", 7, "OS"))]
    assert need("What does the insurer need?", treatments=shots)["which"] == ["Eylea HD", "Vabysmo", "Avastin"]
    assert need("What does the insurer need for the injection in the right eye?", treatments=shots)["which"] == ["Vabysmo", "Avastin"]
    for d in ("Eylea HD", "Vabysmo", "Avastin"):      # what the buttons ask is understood
        assert ic.understand(f"What does the insurer need for {d}, right eye?") == (d, "OD")


def test_two_people_on_one_chart():
    n = need(mixed="two people")
    assert n["mixed"] and not n["eyes"] and not n["approvals"] and not n["missing"]


def test_a_misspelled_drug_and_the_names_on_file():
    n = need("What does the insurer need for Eylia?")
    assert n["drug"] == "Eylea" and n["title"].startswith("Eylea")      # the title shows how it was read
    same, other = papers.another, [("Eylea", "aflibercept 8 mg (Eylea HD)"), ("Eylea", "aflibercept (Pavblu)"), ("Eylea HD", "aflibercept"), ("Lucentis", "ranibizumab implant (Susvimo)")]
    assert all(same(a, b) and same(b, a) for a, b in other)
    assert not any(same(a, b) or same(b, a) for a, b in [("Eylea", "aflibercept 2 mg (Eylea)"), ("Eylea HD", "aflibercept 8 mg (Eylea HD)"), ("Avastin", "bevacizumab"), ("Eylea", "aflibercept"), ("Vabysmo", "faricimab (Vabysmo)")])


def test_no_word_of_ours_sounds_like_an_approval():
    """Over random charts: only the words of the chart itself may speak of success, need or approval."""
    r = random.Random(7)
    for _ in range(150):
        drugs = ["Eylea", "Avastin", "Vabysmo", None]
        t = [dict(name="Intravitreal injection", drug=r.choice(drugs), note=None, done_on=TODAY - dt.timedelta(days=r.randint(1, 900)), eye=r.choice(["OD", "OS"]), removed_at=r.choice([None, None, T(2026, 8, 6)])) for _ in range(r.randint(0, 12))]
        n = need(f"What does the insurer need for {r.choice(drugs[:3])}{r.choice(['', ', left eye'])}?", treatments=t)
        text = json.dumps([n["missing"], n["eyes"], n["approvals"]])
        assert not re.search(r"\b(?:meets?|qualif\w+|fail\w*|enough|necessary|should|must|due|covered|approved|eligible|likely|sufficient|complete)\b", text, re.I), text
        for e in n["eyes"]:      # a second count, straight from the rows
            mine = [x for x in t if not x["removed_at"] and x["eye"] == e["eye"]]
            for drug in drugs:
                days = sorted(x["done_on"] for x in mine if x["drug"] == drug)
                line = [x for _, x in rows(n, e["eye"], "Treatments") if x.startswith(f"Intravitreal injection: {drug}," if drug else "Intravitreal injection, drug not recorded")]
                assert len(line) == bool(days) and (len(days) < 2 or f"{len(days)} times" in line[0]) and (not days or look_up._on(days[-1]) in line[0])
            assert sum("is not recorded" in m and papers_eye(e["eye"]) in m for m in n["missing"]) == len({x["done_on"] for x in mine if not x["drug"]})


def papers_eye(eye):
    return {"OD": "right eye", "OS": "left eye"}[eye]


# ---------- through the server ----------

def test_the_page_and_the_sheet_say_the_same_and_the_look_is_logged(env, h):
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, "Assessment: cataract OD. Plan: tears.")
    assert c.post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": "Intravitreal injection", "eye": "OD", "drug": "Avastin", "done_on": "2024-05-06"}).status_code in (200, 201)
    assert c.post(f"/patients/{pid}/prior-auths", headers=h["biller"], json={"cpt_code": "67028", "drug": "Avastin", "eye": "OD"}).status_code == 201
    for path in (f"/encounters/{eid}/look-up", f"/patients/{pid}/look-up"):
        r = c.post(path, headers=h["provider"], json={"question": "What does the insurer need for Eylea, right eye?"})
        assert r.status_code == 200, r.text
        n = r.json()["insurer"]
        assert n["drug"] == "Eylea" and n["approvals"] == []      # Avastin's approval is not one for Eylea
        assert any(t.startswith("Avastin: 1 time") for _, t in rows(n, "OD", "Other injections")) and "No reason for changing from Avastin, right eye, was found in the signed notes." in n["missing"]
        assert "No vision or pressure was measured at a signed visit, right eye." in n["missing"]
        assert c.post(path, headers=h["technician"], json={"question": "What does the insurer need for Eylea?"}).status_code == 403
    assert c.post(f"/patients/{pid}/look-up", headers=h["provider"], json={"question": "What does the insurer need for Avastin?"}).json()["insurer"]["approvals"][0].startswith("Avastin, code 67028, right eye: approved")
    with psycopg.connect(env["owner"]) as conn:
        assert conn.execute("SELECT count(*) FROM audit_logs WHERE action = 'READ' AND table_name = 'prior_auths' AND detail::text LIKE '%%look-up%%'").fetchone()[0] >= 3


def test_nothing_is_read_out_of_a_chart_of_two_people(env, h):
    c = env["client"]
    a, b = two(env, h)
    assert separate(env, h, joined(env, h, a, b)).status_code == 200
    n = c.post(f"/patients/{a}/look-up", headers=h["provider"], json={"question": "What does the insurer need for Eylea?"}).json()["insurer"]
    assert n["mixed"] and not n["eyes"] and not n["missing"]


_ = uuid
