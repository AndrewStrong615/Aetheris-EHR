"""Reading another practice's record (app/record_reading.py): hostile files, two people in one file, what is denied or over, and that nothing vanishes without a word. Made-up records only, no database."""
import io
import json
import random
import subprocess
import sys
import zipfile

import pytest

from app import record_reading as reading
from tests import record_maker as maker

REC = {"allergies": [{"what": "Penicillin", "state": "now", "how": "hives"}, {"what": "Latex", "state": "denied"}, {"what": "Codeine", "state": "over"}, {"what": "Sulfa", "state": "vague"}],
       "medications": [{"what": "Latanoprost 0.005%", "state": "now", "how": "1 drop at bedtime", "eye": "OU"}, {"what": "Timolol 0.5%", "state": "over"}, {"what": "Aspirin 81 mg", "state": "vague"}],
       "problems": [{"what": "Asthma", "state": "now", "code": "J45.909"}, {"what": "Cataract", "state": "now", "eye": "OS", "code": "H25.12"}, {"what": "Iritis", "state": "over"}]}
PEN = {"what": "Penicillin", "state": "now"}
BOTH = pytest.mark.parametrize("make", [maker.ccda, maker.fhir], ids=["ccda", "fhir"])


def read(data):
    out = reading.main(data)
    assert "refused" not in out, out
    return out["record"]


def no(data, *words):
    out = reading.main(data)
    assert "refused" in out and all(w in out["refused"] for w in words), out
    return out["refused"]


def states(r):
    return {k: {x["what"]: x["state"] for x in r[k]} for k in ("allergies", "medications", "problems")}


@BOTH
def test_what_a_record_says(make):
    r = read(make(REC))
    assert states(r) == {"allergies": {"Penicillin": "now", "Codeine": "over", "Sulfa": "unsure"}, "medications": {"Latanoprost 0.005%": "now", "Timolol 0.5%": "over", "Aspirin 81 mg": "unsure"},
                         "problems": {"Asthma": "now", "Cataract": "now", "Iritis": "over"}}
    assert any("Latex" in d for d in r["denied"]) and (r["who"]["first_name"], r["who"]["last_name"], r["who"]["dob"], r["who"]["sex"], r["who"]["phone"]) == ("Nora", "Examplewood", "1950-03-04", "F", "(555) 010-0123")
    lens, drop = r["problems"][1], r["medications"][0]
    assert (lens["eye"], lens["code"], drop["eye"], drop["how"], r["allergies"][0]["how"], r["from"], r["made"]) == ("OS", "H25.12", "OU", "1 drop at bedtime", "hives", "Lakeside Eye", "2026-11-05")


@BOTH
def test_the_clinics_day_says_what_is_over(make):
    """The server is a day ahead of Chicago in the evening: a drop taken until today is still taken. The day is handed to the program that reads the file."""
    from app import documents
    f = make({"medications": [{"what": "Timolol 0.5%", "state": "now", "end": "2026-06-15"}]})
    says = {day: states(documents._by(documents.RECORD, f, day)[1])["medications"]["Timolol 0.5%"] for day in ("2026-06-14", "2026-06-15", "2026-06-16")}
    assert says["2026-06-14"] == says["2026-06-15"] == "now" != says["2026-06-16"], says


# ---------- hostile files ----------

BOMB = '<!DOCTYPE x [<!ENTITY a "ha"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'
HEADS = {"an entity of a file": '<!DOCTYPE x [<!ENTITY f SYSTEM "file:///etc/passwd">]>', "an entity from the net": '<!DOCTYPE x [<!ENTITY % f SYSTEM "http://127.0.0.1/x">%f;]>', "a bomb": BOMB, "a plain document type": "<!DOCTYPE ClinicalDocument>", "a parameter": '<!DOCTYPE x SYSTEM "x.dtd">'}


@pytest.mark.parametrize("head", HEADS)
def test_a_document_type_or_an_entity_is_refused(head):
    no(maker.ccda(REC, head=HEADS[head]), "document type or an entity")


def test_too_deep_too_large_or_damaged():
    no(maker.ccda(REC, more="<a>" * 200 + "</a>" * 200), "deeper")
    no(maker.ccda(REC, more="<a/>" * (reading.MOST_NODES + 1)), "larger")
    no(maker.ccda(REC)[:-40], "damaged")
    no(b"{" + maker.fhir(REC)[1:-9], "damaged")
    no(b'{"resourceType":"Bundle","entry":' + b"[" * 100_000 + b"]" * 100_000 + b"}", "deeper")
    no(b'{"resourceType":"Bundle","x":NaN}', "damaged")
    no(maker.ccda({"allergies": [{"what": f"Thing {i}", "state": "now"} for i in range(reading.MOST_ITEMS + 1)]}), "more than")
    for junk in (b"", b"<", b"{", b"{}", b"<a/>", b"<html><body>hello</body></html>", b'{"resourceType":"Patient"}', b"\x00" * 50, b"PK\x03\x04" + b"x" * 90, "<ClinicalDocument xmlns='urn:hl7-org:v3'/>".encode()):
        no(junk)


def test_a_word_that_stands_twice_is_refused():
    no(maker.fhir(REC).replace(b'"birthDate":', b'"birthDate": "1960-01-01", "birthDate":'), "twice")


def test_odd_shapes_are_refused_and_never_a_crash():
    """A list where a word must stand, a number for a name, nothing at all: refused or read, never anything else, and never an allergy lost."""
    rng = random.Random(3)
    for _ in range(300):
        b = json.loads(maker.fhir(REC))
        for _ in range(rng.randint(1, 3)):
            spots = []

            def walk(x):
                for k, v in (x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ()):
                    spots.append((x, k))
                    walk(v)
            walk(b)
            x, k = rng.choice(spots)
            x[k] = rng.choice([None, 7, "x", [], {}, [None], [[]], {"a": None}, True])
        out = reading.main(json.dumps(b).encode())
        assert "refused" in out or out["record"]["who"]["last_name"]


@pytest.mark.parametrize("coding", ["utf-8", "utf-16", "iso-8859-1"])
def test_letters_of_other_encodings(coding):
    r = read(maker.ccda({"who": {"last_name": "Müllér"}, **REC}).decode().replace("UTF-8", coding.upper()).encode(coding))
    assert r["who"]["last_name"] == "Müllér"


def test_signs_that_turn_or_hide_letters_are_taken_out():
    r = read(maker.fhir({"who": {"last_name": "Exam\u202eple\u200bwood"}, "allergies": [{"what": "Peni\u200bcillin\u0007", "state": "now"}]}))
    assert r["who"]["last_name"] == "Examplewood" and states(r)["allergies"] == {"Penicillin": "now"}


def test_it_runs_as_a_program_of_its_own():
    done = subprocess.run([sys.executable, "-I", reading.__file__], input=maker.ccda(REC), capture_output=True, timeout=60, env={"PATH": ""})
    out = json.loads(done.stdout)
    assert out["record"] == read(maker.ccda(REC)) and out["pages"] and "Patient: Nora Examplewood, DOB: 03/04/1950" in out["pages"][0]["text"]


# ---------- whose it is ----------

def test_two_patients_in_one_file():
    one = maker.ccda(REC)
    target = one[one.index(b"<recordTarget>"):one.index(b"</recordTarget>") + 15]
    no(one.replace(target, target * 2), "more than one patient")

    def second(b):
        b["entry"].append({"fullUrl": "urn:uuid:q", "resource": {"resourceType": "Patient", "id": "q", "name": [{"family": "Other", "given": ["Olga"]}]}})
    no(maker.fhir(REC, second), "more than one patient")


def test_an_entry_of_somebody_else():
    no(maker.fhir(REC, lambda b: b["entry"][2]["resource"].update(patient={"reference": "Patient/other"})), "somebody else")
    r = read(maker.fhir(REC, lambda b: b["entry"][2]["resource"].pop("patient")))
    assert states(r)["allergies"]["Penicillin"] == "unsure" and any("whose" in x for x in r["odd"])
    x = maker.ccda(REC)
    relative = x.replace(b'<value xsi:type="CD" code="419199007"', b'<subject><relatedSubject classCode="PRS"><code code="MTH"/></relatedSubject></subject><value xsi:type="CD" code="419199007"', 1)
    r = read(relative)
    assert "Penicillin" not in states(r)["allergies"] and any("somebody else" in d for d in r["denied"]), r["denied"]


def test_no_name_or_no_birthday():
    no(maker.ccda(REC).replace(b"<name><given>Nora</given><family>Examplewood</family></name>", b""), "whose record")
    assert read(maker.ccda(REC).replace(b'<birthTime value="19500304"/>', b'<birthTime value="1950"/>'))["who"]["dob"] is None      # a year is no birthday
    assert read(maker.fhir(REC, lambda b: b["entry"][1]["resource"].update(birthDate="1950-03")))["who"]["dob"] is None


def test_what_speaks_against_the_record_itself():
    r = read(maker.fhir(REC, lambda b: b["entry"][1]["resource"].update(deceasedBoolean=True, active=False, link=[{"type": "replaced-by", "other": {"reference": "Patient/9"}}])))
    assert len(r["odd"]) == 3


# ---------- what is denied, mistaken, doubtful ----------

def test_entered_by_mistake_or_ruled_out_is_no_allergy():
    for code in ("entered-in-error", "refuted"):
        r = read(maker.fhir(REC, lambda b: b["entry"][2]["resource"].update(verificationStatus={"coding": [{"code": code}]})))
        assert "Penicillin" not in states(r)["allergies"] and any(d.startswith("Penicillin") for d in r["denied"])
    r = read(maker.fhir(REC, lambda b: b["entry"][2]["resource"].update(verificationStatus={"coding": [{"code": "unconfirmed"}]})))
    assert states(r)["allergies"]["Penicillin"] == "unsure"


def test_a_mark_that_may_turn_the_meaning_round():
    """FHIR: an unknown modifierExtension must not be passed over."""
    r = read(maker.fhir(REC, lambda b: b["entry"][2]["resource"].update(modifierExtension=[{"url": "http://example.org/not", "valueBoolean": True}])))
    assert states(r)["allergies"]["Penicillin"] == "unsure" and "mark" in r["allergies"][0]["why"]


def test_no_known_allergies():
    r = read(maker.fhir({"allergies": [{"what": "No known allergies", "state": "now"}]}))
    assert r["none"] == {"allergies": "No known allergies"} and not r["allergies"]
    x = maker.ccda({"allergies": [{"what": "x", "state": "denied"}], "said": {"allergies": ["No known drug allergies"]}})
    x = x.replace(b'<participant typeCode="CSM"><participantRole classCode="MANU"><playingEntity classCode="MMAT"><code code="1" displayName="x"/></playingEntity></participantRole></participant>', b"")
    r = read(x)
    assert r["none"].get("allergies") == "No known allergies" and not r["allergies"] and not r["quoted"]["allergies"]
    r = read(maker.ccda({"allergies": []}))      # an empty list says nothing
    assert not r["none"] and not r["allergies"]


def test_words_without_an_entry_are_quoted():
    r = read(maker.ccda({**REC, "said": {"allergies": ["Penicillin, hives", "Codeine", "Sulfa", "Latex", "Brimonidine: eyes swell shut"]}}))
    assert r["quoted"]["allergies"] == ["Brimonidine: eyes swell shut"]
    r = read(maker.ccda({"allergies": [], "said": {"allergies": ["Penicillin: throat swelling"]}}))
    assert r["quoted"]["allergies"] == ["Penicillin: throat swelling"] and not r["none"]


def test_an_entry_whose_own_words_speak_against_it():
    r = read(maker.ccda({"medications": [{"what": "Timolol 0.5%", "state": "now"}], "said": {"medications": ["Timolol 0.5%: stopped in March, asthma"]}}))
    assert r["medications"][0]["state"] == "unsure" and "stopped" in r["medications"][0]["why"]


def test_an_eye_that_is_said_in_two_ways():
    x = maker.ccda({"problems": [{"what": "Cataract", "state": "now", "eye": "OS"}]})
    assert read(x)["problems"][0]["eye"] == "OS"
    r = read(x.replace(b'displayName="Left eye"', b'displayName="Right eye"'))      # the code says left, its name says right
    assert (r["problems"][0]["eye"], r["problems"][0]["state"]) == (None, "unsure") and "another eye" in r["problems"][0]["why"]


def test_a_document_that_only_wraps_another():
    x = maker.ccda(REC)
    body = x[x.index(b"<structuredBody>"):x.index(b"</structuredBody>") + 17]
    no(x.replace(body, b'<nonXMLBody><text mediaType="application/pdf" representation="B64">JVBERi0=</text></nonXMLBody>'), "wraps another document")


# ---------- zip ----------

def zipped(**files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n, x in files.items():
            z.writestr(n.replace("__", "."), x)
    return out.getvalue()


def test_a_zip():
    r = read(zipped(IHE_XDM__xml=maker.ccda(REC), STYLE__xml=b"<xsl/>", picture__png=b"x"))
    assert states(r)["allergies"]["Penicillin"] == "now" and any("2 more files" in x for x in r["left"])
    assert read(zipped(a__xml=maker.ccda(REC), b__json=maker.fhir(REC)))["form"] == "C-CDA"
    no(zipped(a__xml=maker.ccda(REC), b__xml=maker.ccda(REC)), "2 records")
    no(zipped(a__xml=maker.ccda(REC), b__json=maker.fhir({**REC, "who": {"last_name": "Other"}})), "2 records")
    no(zipped(a__xml=maker.ccda(REC), b__xml=maker.ccda(REC, head=BOMB)), "entity")
    no(zipped(a__txt=b"hello"), "no record")
    no(zipped(a__xml=b"<a>" + b" " * (61 * 1024 * 1024)))      # a few kilobytes that become 61 megabytes
    no(zipped(a__xml=maker.ccda(REC))[:-30], "damaged")


# ---------- many random records: nothing is lost, invented or turned round ----------

@BOTH
def test_random_records(make):
    rng = random.Random(11)
    for n in range(60):
        rec = {k: [{"what": f"{rng.choice(['Alpha', 'Beta', 'Gamma', 'Delta'])}{word} {i}", "state": rng.choice(["now", "over", "denied", "vague"]), **({"eye": e} if k != "allergies" and (e := rng.choice([None, "OD", "OS", "OU"])) else {})}
                   for i in range(rng.randint(0, 5))] for k, word in (("allergies", "cillin"), ("medications", "prost"), ("problems", "itis"))}
        r = read(make(rec))
        for k, items in rec.items():
            want = {x["what"]: {"now": "now", "over": "over", "vague": "unsure"}[x["state"]] for x in items if x["state"] != "denied"}
            assert states(r)[k] == want, (n, k)
            assert all(any(x["what"] in d for d in r["denied"]) for x in items if x["state"] == "denied")
            assert {x["what"]: x.get("eye") for x in r[k]} == {x["what"]: x.get("eye") for x in items if x["state"] != "denied"}
        assert not any(r["quoted"].values()) or any(x["state"] == "denied" for v in rec.values() for x in v)


# ---------- what the separate reviewer forced: no word of a list may vanish ----------

def told(kind, lines, *entries):
    """A C-CDA whose section has these lines above these entries."""
    return read(maker.ccda({kind: list(entries), "said": {kind: lines}}))


def nameless(data, name):
    return data.replace(f'displayName="{name}"'.encode(), b"").replace(f'"text": "{name}"'.encode(), b'"text": ""')


@BOTH
def test_an_entry_without_a_name_is_said(make):
    r = read(nameless(make({"allergies": [{"what": "Penicillin", "state": "now"}], "medications": [{"what": "Warfarin", "state": "now"}], "said": {"allergies": [], "medications": ["eliquis, 1 tab BID"]}}), "Penicillin").replace(b"Warfarin", b""))
    assert r["allergies"][0]["what"].startswith("an entry without a name") and r["allergies"][0]["state"] == "unsure"
    assert r["medications"][0]["what"].startswith("an entry without a name") and (make is maker.fhir or r["quoted"]["medications"] == ["eliquis, 1 tab BID"])


def test_every_name_of_a_line_is_accounted_for():
    pen = {"what": "Penicillin", "state": "now"}
    assert told("allergies", ["Penicillin, Sulfa, Codeine"], pen)["quoted"]["allergies"] == ["Penicillin, Sulfa, Codeine"]
    assert told("problems", ["Asthma; COPD; Heart block"], {"what": "Asthma", "state": "now"})["quoted"]["problems"] == ["Asthma; COPD; Heart block"]
    assert not told("allergies", ["Allergy to Penicillin (active)"], pen)["quoted"]["allergies"]


@pytest.mark.parametrize("line", ["Warfarin 5 mg - on hold until surgery", "Warfarin 5 mg, patient reports not taking", "Warfarin 5 mg: d/c'd by the surgeon", "Warfarin 5 mg, discontinued"])
def test_what_speaks_against_a_medicine(line):
    assert told("medications", [line], {"what": "Warfarin 5 mg", "state": "now"})["medications"][0]["state"] == "unsure"


def changed(kind, **more):
    """A bundle of one entry with these fields changed."""
    return lambda b: [e["resource"].update(more) for e in b["entry"] if e["resource"]["resourceType"] == kind]


@pytest.mark.parametrize("kind,lists,more", [
    ("Condition", {"problems": [{"what": "Asthma", "state": "now"}]}, {"note": [{"text": "patient denies, entered wrong"}]}),
    ("AllergyIntolerance", {"allergies": [PEN]}, {"note": [{"text": "Patient tolerated amoxicillin, not allergic"}]}),
    ("AllergyIntolerance", {"allergies": [PEN]}, {"text": {"status": "generated", "div": "<div>Penicillin: refuted</div>"}}),
    ("MedicationStatement", {"medications": [{"what": "Warfarin", "state": "now"}]}, {"effectivePeriod": {"end": "2019"}}),
    ("MedicationStatement", {"medications": [{"what": "Warfarin", "state": "now"}]}, {"status": "on-hold"}),
    ("MedicationStatement", {"medications": [{"what": "Warfarin", "state": "now"}]}, {"dosage": [{"text": "qid", "timing": {"repeat": {"boundsPeriod": {"end": "2020-01-10"}}}}]}),
    ("MedicationStatement", {"medications": [{"what": "Warfarin", "state": "now"}]}, {"resourceType": "MedicationDispense", "status": "completed"})])
def test_what_speaks_against_an_entry_of_fhir(kind, lists, more):
    r = read(maker.fhir(lists, changed(kind, **more)))
    x = next(x for k in lists for x in r[k])
    assert x["state"] in ("unsure", "over") and x["why"], x


def test_an_end_given_as_a_year_or_a_month():
    for end in ("202101", "2021"):
        r = read(maker.ccda({"medications": [{"what": "Metformin 500 mg", "state": "now", "end": end}]}))
        assert r["medications"][0]["state"] != "now", r["medications"]


def test_other_directions_for_the_other_eye_are_a_line_each():
    r = read(maker.fhir({"medications": [{"what": "Prednisolone", "state": "now"}]}, changed("MedicationStatement", dosage=[{"text": "qid", "site": {"text": "right eye"}}, {"text": "bid", "site": {"text": "left eye"}}])))
    assert sorted((x["eye"], x["how"]) for x in r["medications"]) == [("OD", "qid"), ("OS", "bid")]


def test_lists_of_a_stay_are_no_list_of_today():
    r = read(maker.ccda({"medications": [{"what": "Warfarin", "state": "now"}]}).replace(b"10160-0", b"10183-2"))
    assert r["medications"][0]["state"] == "unsure"


def test_a_denied_latex_allergy_is_not_no_allergies_at_all():
    r = read(maker.ccda({"allergies": [{"what": "Latex", "state": "denied"}]}))
    assert "allergies" not in r["none"] and any("Latex" in x for x in r["denied"])


def test_nothing_known_about_a_list_is_no_entry():
    for x in ("No information about allergies", "Patient is not taking any medications"):
        kind = "allergies" if "allerg" in x else "medications"
        r = read(maker.fhir({kind: [{"what": x, "state": "now"}]}))
        assert not r[kind], r[kind]


def test_half_a_letter_does_not_stop_the_reading():
    r = read(maker.fhir({"problems": [{"what": "GlaucomaXX", "state": "now"}]}).replace(b"XX", b"\\ud800"))
    json.dumps(r, ensure_ascii=False).encode()      # a lone half cannot be written
    assert "Glaucoma" in r["problems"][0]["what"]
