"""Made-up records of another practice, in both standard forms, from one plain description: {"who": {...}, "allergies": [...], "medications": [...], "problems": [...]}.
An entry: {"what", "state": now | over | denied | vague, "how", "severity", "eye", "code"}. `said` = the words above the entries; left out = one line per entry."""
import datetime as dt
import json
from xml.sax.saxutils import escape, quoteattr

SECTIONS = {"allergies": ("48765-2", "Allergies"), "medications": ("10160-0", "Medications"), "problems": ("11450-4", "Problems")}
SITE = {"OD": ("18944008", "Right eye"), "OS": ("8966001", "Left eye")}
WHO = {"first_name": "Nora", "last_name": "Examplewood", "dob": "1950-03-04", "sex": "F", "phone": "(555) 010-0123"}


def _d(day):
    return str(day).replace("-", "")


def _times(x):
    end = x.get("end") or (str(dt.date.today() - dt.timedelta(days=400)) if x["state"] == "over" else None)
    return '<effectiveTime xsi:type="IVL_TS"><low value="20200105"/>' + (f'<high value="{_d(end)}"/>' if end else "") + "</effectiveTime>"


def _status(x):
    return {"now": "active", "denied": "active", "over": "completed", "vague": "completed"}[x["state"]]


def _site(x, tag="targetSiteCode"):
    return "".join(f'<{tag} code="{SITE[e][0]}" codeSystem="2.16.840.1.113883.6.96" displayName="{SITE[e][1]}"/>' for e in (("OD", "OS") if x.get("eye") == "OU" else [x["eye"]] if x.get("eye") else []))


def _entry(kind, x):
    neg = ' negationInd="true"' if x["state"] == "denied" else ""
    if kind == "medications":
        sig = f'<entryRelationship typeCode="COMP"><substanceAdministration classCode="SBADM" moodCode="EVN"><code code="76662-6"/><text>{escape(x["how"])}</text></substanceAdministration></entryRelationship>' if x.get("how") else ""
        return f'<entry><substanceAdministration classCode="SBADM" moodCode="EVN"{neg}><statusCode code="{_status(x)}"/>{_times(x)}{_site(x, "approachSiteCode")}<consumable><manufacturedProduct><manufacturedMaterial><code displayName={quoteattr(x["what"])} code="1"/></manufacturedMaterial></manufacturedProduct></consumable>{sig}</substanceAdministration></entry>'
    if kind == "allergies":
        reaction = f'<entryRelationship typeCode="MFST" inversionInd="true"><observation classCode="OBS" moodCode="EVN"><code code="ASSERTION"/><value xsi:type="CD" code="1" displayName={quoteattr(x["how"])}/></observation></entryRelationship>' if x.get("how") else ""
        body = f'<value xsi:type="CD" code="419199007" displayName="Allergy to substance"/><participant typeCode="CSM"><participantRole classCode="MANU"><playingEntity classCode="MMAT"><code code="1" displayName={quoteattr(x["what"])}/></playingEntity></participantRole></participant>{reaction}'
    else:
        body = f'<value xsi:type="CD" code="1" codeSystem="2.16.840.1.113883.6.96" displayName={quoteattr(x["what"])}>' + (f'<translation code="{x["code"]}" codeSystem="2.16.840.1.113883.6.90"/>' if x.get("code") else "") + f"</value>{_site(x)}"
    return f'<entry><act classCode="ACT" moodCode="EVN"><statusCode code="{_status(x)}"/><entryRelationship typeCode="SUBJ"><observation classCode="OBS" moodCode="EVN"{neg}><code code="ASSERTION"/><statusCode code="completed"/>{_times(x)}{body}</observation></entryRelationship></act></entry>'


def _line(x):
    return ("No allergy or disease of this name: " if x["state"] == "denied" else "") + x["what"] + (f", {x['how']}" if x.get("how") else "") + (", ended" if x["state"] == "over" else "")


def ccda(rec, more="", head="", between="") -> bytes:
    w = {**WHO, **(rec.get("who") or {})}
    sections = ""
    for kind, (code, title) in SECTIONS.items():
        if kind not in rec:
            continue
        said = (rec.get("said") or {}).get(kind)
        text = "".join(f"<item>{escape(x)}</item>" for x in (said if said is not None else [_line(x) for x in rec[kind]]))
        sections += f'<component><section><code code="{code}" codeSystem="2.16.840.1.113883.6.1"/><title>{title}</title><text>{f"<list>{text}</list>" if text else ""}</text>{"".join(_entry(kind, x) for x in rec[kind])}</section></component>'
    return (f'<?xml version="1.0" encoding="UTF-8"?>{head}<ClinicalDocument xmlns="urn:hl7-org:v3" xmlns:sdtc="urn:hl7-org:sdtc" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><title>Summary of care</title><effectiveTime value="20261105"/>'
            f'<recordTarget><patientRole><id root="1.2.3" extension="{rec.get("number", 7)}"/><telecom value="tel:{w["phone"]}"/><patient><name><given>{escape(w["first_name"])}</given><family>{escape(w["last_name"])}</family></name>'
            f'<administrativeGenderCode code="{w["sex"]}"/><birthTime value="{_d(w["dob"])}"/></patient></patientRole></recordTarget>{between}<custodian><assignedCustodian><representedCustodianOrganization><name>{rec.get("from", "Lakeside Eye")}</name></representedCustodianOrganization></assignedCustodian></custodian>'
            f"<component><structuredBody>{sections}{more}</structuredBody></component></ClinicalDocument>").encode()


def fhir(rec, change=None) -> bytes:
    w = {**WHO, **(rec.get("who") or {})}
    me = {"reference": "urn:uuid:p"}
    body = lambda x: [{"coding": [{"system": "http://snomed.info/sct", "code": SITE[e][0], "display": SITE[e][1]}]} for e in (("OD", "OS") if x.get("eye") == "OU" else [x["eye"]] if x.get("eye") else [])]      # noqa: E731
    ended = str(dt.date.today() - dt.timedelta(days=400))
    out = [{"resourceType": "Composition", "status": "final", "type": {"coding": [{"system": "http://loinc.org", "code": "60591-5"}]}, "subject": me, "date": "2026-11-05", "title": "Patient summary", "author": [{"display": rec.get("from", "Lakeside Eye")}],
            "custodian": {"display": rec.get("from", "Lakeside Eye")}, "section": []},
           {"resourceType": "Patient", "id": "p", "name": [{"family": w["last_name"], "given": [w["first_name"]]}], "gender": {"F": "female", "M": "male"}.get(w["sex"], "unknown"), "birthDate": w["dob"], "telecom": [{"system": "phone", "value": w["phone"]}]}]
    cc = lambda s, c: {"coding": [{"system": f"http://terminology.hl7.org/CodeSystem/{s}", "code": c}]}      # noqa: E731
    for x in rec.get("allergies", []):
        out.append({"resourceType": "AllergyIntolerance", "patient": me, "code": {"text": x["what"]}, **({"reaction": [{"manifestation": [{"text": x["how"]}], **({"severity": x["severity"]} if x.get("severity") else {})}]} if x.get("how") else {}),
                    **({"clinicalStatus": cc("allergyintolerance-clinical", "active" if x["state"] == "now" else "inactive")} if x["state"] in ("now", "over") else {}), **({"verificationStatus": cc("allergyintolerance-verification", "refuted")} if x["state"] == "denied" else {})})
    for x in rec.get("medications", []):
        out.append({"resourceType": "MedicationStatement", "subject": me, "status": {"now": "active", "over": "completed", "denied": "not-taken", "vague": "unknown"}[x["state"]], "medicationCodeableConcept": {"text": x["what"]},
                    **({"effectivePeriod": {"start": "2020-01-05", "end": x.get("end") or ended}} if x["state"] == "over" or x.get("end") else {}), "dosage": [{**({"text": x["how"]} if x.get("how") else {}), **({"site": body(x)[0]} if x.get("eye") in SITE else {"site": {"text": "Both eyes"}} if x.get("eye") else {})}]})
    for x in rec.get("problems", []):
        out.append({"resourceType": "Condition", "subject": me, "code": {"text": x["what"], "coding": [{"system": "http://hl7.org/fhir/sid/icd-10-cm", "code": x["code"]}] if x.get("code") else []}, "bodySite": body(x),
                    **({"clinicalStatus": cc("condition-clinical", "active" if x["state"] == "now" else "resolved")} if x["state"] in ("now", "over") else {}), **({"verificationStatus": cc("condition-ver-status", "refuted")} if x["state"] == "denied" else {})})
    for i, r in enumerate(out):
        for k in ("coding", "bodySite"):
            if r.get(k) == []:
                del r[k]
        if (r.get("code") or {}).get("coding") == []:
            del r["code"]["coding"]
    b = {"resourceType": "Bundle", "type": "document", "timestamp": "2026-11-05T10:00:00Z", "entry": [{"fullUrl": "urn:uuid:p" if r["resourceType"] == "Patient" else f"urn:uuid:{rec.get('number', 7)}-{i}", "resource": r} for i, r in enumerate(out)]}
    if change:
        change(b)
    return json.dumps(b).encode()
