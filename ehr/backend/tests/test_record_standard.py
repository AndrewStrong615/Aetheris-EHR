"""The copy of a record for another practice's computer (app/record_standard.py): C-CDA and FHIR. Every word of the page is in both, the coded entries say what the chart says, and nothing is made up.
Synthetic patients, real PostgreSQL."""
import json
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import psycopg

from app import record_standard
from tests.test_imaging import jpeg, store, study, up  # noqa: F401
from tests.test_integrity import queue  # noqa: F401
from tests.test_join_charts import register
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_record_copy import STANDARD, h, listed, make, paper, unzip, visit, words  # noqa: F401

V3, XSI = "{urn:hl7-org:v3}", "{http://www.w3.org/2001/XMLSchema-instance}"
AWKWARD = 'Blurry <b>"& more"</b> \u202eevil\u202c line\u0007 end'


def files(env, h, pid, **body):  # noqa: F811
    z = unzip(make(env, h, pid, "file", **body))
    return ET.fromstring(z[STANDARD[0]]), json.loads(z[STANDARD[1]]), z["record.html"].decode(), z


def section(cda, title):
    return next(s for s in cda.iter(f"{V3}section") if s.find(f"{V3}title").text == title)


def resources(bundle, kind):
    return [e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == kind]


def flat(x):
    return " ".join("".join(x).split())


def full(env, h):  # noqa: F811
    """Somebody with something in every list."""
    c = env["client"]
    eid, pid = visit(env, h, "IOP 18 right, 21 left. Cornea OD clear. Lens OS 2+ nuclear sclerosis. Assessment: cataract OS. Plan: monitor, return in 1 year.", tech={"iop_od": 18, "iop_os": 21, "va_sc_od": "20/25", "va_sc_os": "20/60"})
    listed(env, h, pid, "allergies", substance="Sulfa", reaction="hives", severity="severe")
    listed(env, h, pid, "allergies", substance=AWKWARD[:60])
    drop = listed(env, h, pid, "medications", name="latanoprost 0.005%", eye="OU", sig="one drop at bedtime")
    listed(env, h, pid, "medications", name="metformin 500 mg", eye="NA", sig="twice a day")
    old = listed(env, h, pid, "medications", name="timolol 0.5%", eye="OD", sig="twice a day")
    assert c.post(f"/medications/{old['med_id']}/stop", headers=h["technician"], json={"reason": "asthma"}).status_code == 200
    listed(env, h, pid, "problems", code="H40.1131", description="Primary open-angle glaucoma, bilateral, mild stage", eye="OU")
    gone = listed(env, h, pid, "problems", description="Corneal abrasion", eye="OD")
    assert c.post(f"/problems/{gone['problem_id']}/end", headers=h["provider"], json={"outcome": "resolved", "reason": "healed"}).status_code == 200
    listed(env, h, pid, "treatments", name="Selective laser trabeculoplasty", eye="OS", done_on="2024-03-05")
    s = study(c, h, pid)
    assert up(c, h, s["study_id"], jpeg(3), "image/jpeg", eye="OD").status_code == 201
    return eid, pid, drop


def test_the_coded_entries_say_what_the_chart_says(env, h):  # noqa: F811
    eid, pid, _ = full(env, h)
    cda, bundle, _, z = files(env, h, pid)
    if out := os.environ.get("RECORD_OUT"):      # to look at them, or to check them with a validator
        for n in STANDARD:
            Path(out, n.split("/")[1]).write_bytes(z[n])
    sulfa = next(a for a in resources(bundle, "AllergyIntolerance") if a["code"]["text"] == "Sulfa")
    assert sulfa["reaction"] == [{"manifestation": [{"text": "hives"}], "severity": "severe"}] and "coding" not in sulfa["code"]      # no code that nobody chose
    a = section(cda, "Allergies")
    assert [x.text for x in a.iter(f"{V3}name")][0] == "Sulfa" and "hives" in [x.text for x in a.iter(f"{V3}text")] and a.find(f".//{V3}value[@code='24484000']") is not None
    meds = {m["medicationCodeableConcept"]["text"]: m for m in resources(bundle, "MedicationStatement")}
    assert meds["latanoprost 0.005%"]["status"] == "active" and meds["latanoprost 0.005%"]["dosage"][0]["text"] == "one drop at bedtime"
    assert meds["timolol 0.5%"]["status"] == "stopped" and meds["timolol 0.5%"]["statusReason"] == [{"text": "asthma"}] and "end" in meds["timolol 0.5%"]["effectivePeriod"]
    told = {x.find(f".//{V3}manufacturedMaterial/{V3}name").text: x for x in section(cda, "Medicines").iter(f"{V3}substanceAdministration") if x.find(f".//{V3}manufacturedMaterial") is not None}
    assert {n: x.find(f"{V3}statusCode").get("code") for n, x in told.items()} == {"latanoprost 0.005%": "active", "metformin 500 mg": "active", "timolol 0.5%": "aborted"}
    assert [x.get("displayName") for x in told["latanoprost 0.005%"].findall(f"{V3}approachSiteCode")] == ["Right eye", "Left eye"] and not told["metformin 500 mg"].findall(f"{V3}approachSiteCode")
    problems = {p["code"]["text"]: p for p in resources(bundle, "Condition")}
    assert problems["Primary open-angle glaucoma, bilateral, mild stage"]["code"]["coding"][0]["code"] == "H40.1131"
    assert problems["Corneal abrasion"]["clinicalStatus"]["text"] == "resolved" and "coding" not in problems["Corneal abrasion"]["code"]
    seen = {(o["code"]["text"], o.get("valueString") or o["valueQuantity"]["value"]) for o in resources(bundle, "Observation")}
    assert {("Eye pressure, right eye", 18), ("Eye pressure, left eye", 21)} <= seen and any(v == "20/60" and "left" in k for k, v in seen), seen
    laser = next(p for p in resources(bundle, "Procedure") if "trabeculoplasty" in p["code"]["text"])
    assert laser["performedDateTime"] == "2024-03-05" and laser["bodySite"][0]["text"] == "Left eye"


def test_every_word_of_the_page_is_in_both_and_what_is_left_out_is_said(env, h):  # noqa: F811
    eid, pid, _ = full(env, h)
    cda, bundle, page, _ = files(env, h, pid)
    sections = {s["title"]: s for s in resources(bundle, "Composition")[0]["section"]}
    about = flat(section(cda, "About this file").itertext())
    titles = re.findall(r"<section><h2>([^<]+)</h2>", page)
    assert len(titles) > 7
    for title in titles:
        if title in record_standard.LEFT:
            assert title not in sections and title[1:] in about
            continue
        want = re.sub(r"[\s\x07]", "", words(re.search(rf"<section><h2>{re.escape(title)}</h2>(.*?)</section>", page, re.S)[1]))
        xml, xhtml = (re.sub(r"\s", "", "".join(x)) for x in (section(cda, title).find(f"{V3}text").itertext(), ET.fromstring(sections[title]["text"]["div"]).itertext()))
        assert (xml, xhtml) == (want, want), title
    assert "No text" not in about and "\u202e" not in json.dumps(bundle, ensure_ascii=False)


def test_each_coded_entry_points_at_its_own_words(env, h):  # noqa: F811
    eid, pid, _ = full(env, h)
    cda = files(env, h, pid)[0]
    ids = {x.get("ID"): flat(x.itertext()) for x in cda.iter() if x.get("ID")}
    n = 0
    for o in cda.iter(f"{V3}originalText"):
        if (r := o.find(f"{V3}reference")) is not None:
            n += 1
            said, row = flat([o.text]), ids[r.get("value")[1:]]
            if "Eye pressure" in said or "ision" in said or "glasses" in said:      # one row per visit holds them all
                continue
            assert said.split(":")[0] in row, (said, row)
    assert n >= 10


def test_an_empty_allergy_list_is_none_only_when_somebody_asked(env, h):  # noqa: F811
    c = env["client"]
    pid = register(env, h)["patient_id"]
    cda, bundle, _, _ = files(env, h, pid)
    a = section(cda, "Allergies")
    assert a.get("nullFlavor") == "NI" and not a.findall(f"{V3}entry") and not resources(bundle, "AllergyIntolerance") and "None are written down" in flat(a.itertext())
    r = c.post(f"/patients/{pid}/asked", headers=h["technician"], json={"list": "allergies", "shown": []})
    assert r.status_code < 300, r.text
    cda, bundle, _, _ = files(env, h, pid)
    assert section(cda, "Allergies").find(f".//{V3}observation[@negationInd='true']") is not None
    assert [x["code"]["coding"][0]["code"] for x in resources(bundle, "AllergyIntolerance")] == ["716186003"]


def test_the_page_says_where_they_are_and_paper_does_not(env, h):  # noqa: F811
    eid, pid = visit(env, h)
    assert "for-another-practice" in files(env, h, pid)[2] and "for-another-practice" not in paper(env, h, pid)


def test_our_own_copy_can_be_read_back(env, h):  # noqa: F811
    """What one clinic of ours gives out, another one of ours understands: the same lists, in both forms, with nothing doubtful and nothing lost."""
    from app import record_reading
    _, pid, _ = full(env, h)
    z = unzip(make(env, h, pid, "file"))
    for name in STANDARD:
        out = record_reading.main(z[name])
        assert "refused" not in out, out
        r = out["record"]
        now = lambda k: sorted(x["what"] for x in r[k] if x["state"] == "now")      # noqa: E731, B023
        assert "Sulfa" in now("allergies") and len(now("allergies")) == 2 and next(x for x in r["allergies"] if x["what"] == "Sulfa")["how"] == "hives", r["allergies"]
        assert now("medications") == ["latanoprost 0.005%", "metformin 500 mg"] and [x["state"] for x in r["medications"] if x["what"].startswith("timolol")] in ([], ["over"]), r["medications"]
        assert next(x for x in r["medications"] if x["what"].startswith("latano"))["eye"] == "OU"
        glaucoma = next(x for x in r["problems"] if x["code"] == "H40.1131")
        assert (glaucoma["state"], glaucoma["eye"]) == ("now", "OU") and not any("abrasion" in x["what"] and x["state"] == "now" for x in r["problems"]), r["problems"]
        assert not any(r["quoted"].values()) and not r["odd"], (r["quoted"], r["odd"])


def test_a_medicine_that_is_not_used_is_not_called_active(env, h):  # noqa: F811
    """On the list, but the patient said that they do not use it: another computer must not read "active". And what another practice's record names is not "said at a visit"."""
    from app import record_reading
    _, pid, _ = full(env, h)
    with psycopg.connect(env["owner"]) as c:
        c.execute("UPDATE medications SET use_kind = 'not using', use_words = 'He stopped it himself.', use_on = current_date, use_by = (SELECT user_id FROM users WHERE role = 'technician' LIMIT 1) WHERE patient_id = %s AND name LIKE 'latanoprost%%'", (pid,))
    z = unzip(make(env, h, pid, "file"))
    for name in STANDARD:
        x = {x["what"]: x for x in record_reading.main(z[name])["record"]["medications"]}
        assert x["latanoprost 0.005%"]["state"] == "unsure" and x["metformin 500 mg"]["state"] == "now", x
    drop = next(r for r in resources(json.loads(z[next(n for n in STANDARD if n.endswith(".json"))]), "MedicationStatement") if "latano" in json.dumps(r))
    assert drop["status"] == "on-hold" and "Does not use it now" in json.dumps(drop)
