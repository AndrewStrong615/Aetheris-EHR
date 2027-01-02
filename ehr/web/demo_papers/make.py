"""The papers that wait at the front desk of the public demo. All of them are made up, like everybody they name. Edit PAPERS and run it from ehr/backend:  PYTHONPATH=. python ../web/demo_papers/make.py
What stands in papers.json about each one is what the real server reads out of these very words (backend/app/document_reading.py); tests/test_documents.py fails when the two no longer agree."""
import datetime as dt
import json
from pathlib import Path

from app import document_reading as reading

TODAY = dt.date(2027, 1, 2)      # only birthdays are read against it
PAPERS = [
    {"id": "fax-ruth", "way": "fax", "sender": "Pretend Family Eye Care", "minutes": 26, "pages": [
        "PRETEND FAMILY EYE CARE\n12 Madeup Lane, Sampletown\n\nREFERRAL TO OPHTHALMOLOGY\n\nPatient: Ruth Fakenham\nDate of birth: 04/12/1953\nSex: F\nHome phone: 214-555-0163\nInsurance: Demo Health\nMember ID: RF-204-118\n\n"
        "Reason for referral: cataract evaluation, glare when driving at night\n\nBest corrected vision is 20/60 in the right eye and 20/40 in the left.\nNuclear sclerosis in both eyes, denser on the right. The retina looks\nhealthy in both eyes. New glasses did not help.\n\n"
        "Please see her for an evaluation. Thank you for your help.\n\nReferring provider: Dr. Ellen Sampleworth, OD",
        "PRETEND FAMILY EYE CARE\n12 Madeup Lane, Sampletown\n\nMEDICINES AND ALLERGIES\n\nPatient: Ruth Fakenham\nDate of birth: 04/12/1953\n\nMedicines\n  lisinopril 10 mg, once a day\n  atorvastatin 20 mg, at night\n\nAllergies\n  sulfa antibiotics, rash"]},
    {"id": "fax-eve", "way": "fax", "sender": "Invented Rheumatology Group", "minutes": 64, "pages": [
        "INVENTED RHEUMATOLOGY GROUP\n400 Example Parkway, Sampletown\n\nCONSULTATION REPORT\n\nPatient: Eve Testova\nDate of birth: 09/09/1983\n\nReason for visit: dry eyes, question of Sjogren's syndrome\n\n"
        "Findings: dry mouth for about a year, no joint swelling.\nBlood tests: SS-A antibody positive, SS-B antibody negative.\n\nImpression: this fits early Sjogren's syndrome. She will be seen\nhere again in three months. Treatment of the dry eyes as you think best.\n\n"
        "From: Dr. Amir Notreal, MD"]},
    {"id": "fax-nora", "way": "fax", "sender": "Fictional Imaging Center", "minutes": 95, "pages": [
        "FICTIONAL IMAGING CENTER\n77 Nowhere Road, Sampletown\n\nRADIOLOGY REPORT\n\nPatient: Nora Examplewood\nDate of birth: 02/10/1985\n\nExamination: MRI of the left knee\n\nImpression: small tear of the meniscus. No fracture."]},
    {"id": "fax-toner", "way": "fax", "sender": "Bargain Toner Demo", "minutes": 130, "pages": [
        "BARGAIN TONER DEMO\n\nSPECIAL OFFER FOR YOUR OFFICE\n\n40% off every cartridge this week only!\nCall 800-555-0100 and say DEMO.\n\nTo be removed from our fax list, call the same number."]},
]


def plain(x):
    return x.isoformat() if isinstance(x, dt.date) else {k: plain(v) for k, v in x.items()} if isinstance(x, dict) else [plain(v) for v in x] if isinstance(x, (list, tuple)) else x


def made() -> list[dict]:
    out = []
    for p in PAPERS:
        r = reading.read(p["pages"], TODAY)
        who, doubts = reading.people(r["pages"], list(range(len(r["pages"]))))
        out.append({**p, "read": plain({**r, "pages": [{"names": q["names"], "dobs": sorted(q["dobs"])} for q in r["pages"]], "who": who, "doubts": doubts})})
    return out


if __name__ == "__main__":
    Path(__file__).with_name("papers.json").write_text(json.dumps(made(), indent=1, ensure_ascii=False) + "\n")
