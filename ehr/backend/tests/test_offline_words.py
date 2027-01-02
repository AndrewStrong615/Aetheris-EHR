"""The offline note maker (tests and public demo): eyes, injections and stages said in words, not in letters. What is not certain must
stay a question; a code for the wrong eye without one is the fault that harms."""
import pathlib
import re

import pytest

from app import scribe


def made(text):
    ai = scribe.structure(text, {})
    b = ai.billing
    return ([(d.code, d.eye) for d in b.icd10_codes], [(p.code, *p.modifiers) for p in b.procedures], [d.code for d in b.diagnostics], ai)


@pytest.mark.parametrize("text, shot", [
    ("Assessment: wet AMD right eye. Eylea injection given right eye today, tolerated well.", ("67028", "RT")),
    ("Right eye stable. Eylea injection given today, left eye.", ("67028", "LT")),
    ("Eylea injection given today, both eyes, tolerated well.", ("67028", "50")),
])
def test_an_injection_plainly_given_is_billed_for_its_eye(text, shot):
    assert made(text)[1] == [shot]


@pytest.mark.parametrize("text", [
    "Assessment: wet AMD left eye. Eylea injection left eye given today. Sorry, right eye. Plan: return in 4 weeks.",
    "Wet AMD left eye, stable. Eylea injection right eye today. No, left.",
    "Assessment: wet AMD both eyes. Eylea injection given right eye today. Left eye next week. Plan: return in 4 weeks.",
    "Left eye Eylea injection given. Right eye Eylea injection given.",
    "Eylea injection given right eye last visit. Assessment: wet AMD right eye.",
    "Patient refused the Eylea injection right eye today. Assessment: wet AMD right eye.",
    "Assessment: wet AMD right eye. Patient afraid of the Eylea injection right eye.",
    "Assessment: wet AMD right eye. Eylea injection right eye postponed.",
    "Consent signed for Eylea injection right eye.", "Needs Eylea injection right eye.",
])
def test_an_injection_that_is_not_certain_is_never_billed_by_itself(text):
    assert made(text)[1] == []


@pytest.mark.parametrize("text, codes", [
    ("Assessment: cataract both eyes, right eye worse.", [("H25.13", "OU")]),
    ("Assessment: cataract right eye and left eye.", []),                       # two sides in one breath: nobody guesses
    ("Assessment: mild open-angle glaucoma both eyes. Plan: continue drops.", [("H40.1131", "OU")]),
    ("Assessment: glaucoma both eyes, mild right, severe left.", []),       # no stage for both: the physician picks the code
    ("Assessment: primary open angle glaucoma both eyes, stable.", []),      # the code on the problem list, with its stage, is offered instead
    ("Assessment: glaucoma both eyes, cataract both eyes.", [("H25.13", "OU")]),
    ("Assessment: glaucoma OU, severe in the left eye.", [("H40.1130", "OU")]),
    ("Assessment: glaucoma OU, severe, left eye only.", [("H40.1130", "OU")]),
    ("Assessment: low-tension glaucoma both eyes, mild.", []),
    ("Assessment: cataract extraction OD last month, healing well.", []),
])
def test_eyes_and_stages_in_words(text, codes):
    assert made(text)[0] == codes


def test_a_scan_for_the_next_visit_is_asked_about_and_not_billed():
    text = "Assessment: glaucoma OU. OCT nerve done today, stable. Plan: continue drops. OCT nerve both eyes next visit."
    _, _, tests, ai = made(text)
    assert tests == ["92133"] and any("next visit" in i.message for i in scribe.review(ai, text, {}))


@pytest.mark.parametrize("text, codes", [
    ("Type 2 diabetes. Assessment: mild nonproliferative diabetic retinopathy OD without macular edema. Plan: return in 12 months.", [("E11.3291", "OD")]),
    ("Type 2 diabetes. Assessment: moderate nonproliferative diabetic retinopathy with macular edema, left eye. Plan: Eylea next week.", [("E11.3312", "OS")]),
    ("Type 2 diabetes. Assessment: severe NPDR OU, without macular edema, stable. Diabetes control discussed.", [("E11.3493", "OU")]),
    # one thing unclear: the plain code stays, and the review asks about it
    ("Diabetes. Assessment: mild nonproliferative diabetic retinopathy OD without macular edema.", [("E11.9", "NA")]),                       # which type was not said
    ("Type 1 diabetes, not type 2 diabetes. Assessment: mild nonproliferative diabetic retinopathy OD without macular edema.", [("E11.9", "NA")]),
    ("Type 2 diabetes. Assessment: mild nonproliferative diabetic retinopathy OD without macular edema. Sorry, left eye.", [("E11.9", "NA")]),
    ("Type 2 diabetes. Assessment: mild nonproliferative diabetic retinopathy OD without macular edema. Macular edema OS.", [("E11.9", "NA")]),
    ("Type 2 diabetes. Assessment: mild nonproliferative diabetic retinopathy OD. Retinopathy OS is severe.", [("E11.9", "NA")]),
    ("Type 2 diabetes. Assessment: rule out mild nonproliferative diabetic retinopathy OD without macular edema.", [("E11.9", "NA")]),
    ("Type 2 diabetes. Assessment: diabetic retinopathy OD.", [("E11.9", "NA")]),
])
def test_a_retinopathy_said_in_full_gets_its_own_code(text, codes):
    ai = made(text)[3]
    assert [(d.code, d.eye) for d in ai.billing.icd10_codes if d.code.startswith("E")] == codes
    if codes == [("E11.9", "NA")] and "Assessment: mild" in text:
        assert any("E11.9" in i.message for i in scribe.review(ai, text, {}))


@pytest.mark.parametrize("assessment, code", [
    ("one day after cataract surgery OD, doing well", "99024"), ("Post-op day 1 cataract surgery OD", "99024"), ("postoperative week 1 cataract surgery left eye", "99024"),
    ("3 weeks after uncomplicated cataract surgery OS", "99024"),
    ("one year after cataract surgery OD", "92012"), ("cataract surgery OD planned", "92012"), ("dry eye, one day after cataract surgery OD", "92012"), ("one day before cataract surgery OD", "92012"),
])
def test_a_visit_after_cataract_surgery_is_inside_its_fee(assessment, code):
    assert made(f"Cornea OD clear. Assessment: {assessment}. Plan: return in 1 week.")[3].billing.visit_code.code == code


def test_the_demos_own_dictations_make_a_note_without_a_needless_question():
    """What "Try an example" says for each patient of the public demo (web/components/Demo.tsx): the first thing a visitor presses."""
    page = (pathlib.Path(__file__).parents[2] / "web/components/Demo.tsx").read_text()
    nerve = re.search(r'const nerve = "(.*?)";', page)[1]
    said = {k: (nerve if more else "") + text for k, more, text in re.findall(r'^  (p\d+): (nerve \+ )?"(.*)",$', page[page.index("const TODAY"):page.index("const SPECIAL")], re.M)}
    assert {"p0", "p2", "p3", "p4", "p5", "p6", "p9", "p10", "p11"} <= set(said)
    asked = {k: [i.message for i in scribe.review(scribe.structure(t, {}), t, {})] for k, t in said.items()}
    codes = {k: made(t)[0] for k, t in said.items()}
    assert list(k for k, v in asked.items() if v) == ["p5"] and len(asked["p5"]) == 1 and "cataract surgery" in asked["p5"][0].lower()      # an operation in the plan is always asked about
    assert codes["p2"] == [("E11.3291", "OD")] and codes["p10"] == [("H40.1131", "OU")] and codes["p4"] == [("H04.123", "OU")] and made(said["p6"])[3].billing.visit_code.code == "99024"
