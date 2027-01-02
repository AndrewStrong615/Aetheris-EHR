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
    ("Type 2 diabetes, last A1c 7.6. Macula flat both eyes, no edema. Periphery OS few dot hemorrhages, OD flat. Assessment: moderate NPDR, left eye, without macular edema. Plan: letter to PCP. Return in 6 months.", [("E11.3392", "OS")]),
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
    assert made(f"Cornea clear both eyes. Assessment: {assessment}. Plan: return in 1 week.")[3].billing.visit_code.code == code


NPDR = "Type 2 diabetes. Assessment: mild nonproliferative diabetic retinopathy OD without macular edema."


@pytest.mark.parametrize("text", [
    *(f"{NPDR} {x}" for x in ("Moderate OS.", "Left eye moderate.", "OS: severe, no edema.", "Proliferative OS.", "Same OS.", "Also OS.", "Both eyes the same.", "It is the left eye.", "Left, that is.", "Now moderate.",
      "Progressed to severe.", "Resolved.", "Edema is present after all.", "Center-involving edema OD.", "Plan: treat the left eye, which has the disease.", "Plan: Eylea OD today for the edema.", "Plan: return in 12 months. Left eye worse, severe.")),
    *(NPDR.replace("Type 2 diabetes. ", x + " ") + " Plan: return in 12 months." for x in ("Mother has type 2 diabetes. Patient has type I diabetes.", "T1DM. Father type 2 diabetes.", "She has type-1 diabetes. Not type 2 diabetes.",
      "Denies type 2 diabetes.", "Possible type 2 diabetes.", "Steroid induced diabetes. Brother has type 2 diabetes.", "Type 2 diabetes. Periphery OD flat. Periphery OS dot hemorrhages.", "Type 2 diabetes. Periphery OS few dot hemorrhages, OD flat.",
      "Type 2 diabetes. Macula OD cystoid edema.", "Type 2 diabetes. OCT OD center-involving fluid.", "Type 2 diabetes. Retina OD neovascularization elsewhere.")),
])
def test_one_sentence_more_about_the_retinopathy_keeps_the_question(text):
    """A separate reviewer's sentences: each got a code that was wrong, and the question was gone (the first version listed words that speak against it)."""
    ai = made(text)[3]
    assert not any(d.code.startswith("E11.3") for d in ai.billing.icd10_codes)


@pytest.mark.parametrize("assessment", [
    "one day after cataract surgery was cancelled", "one day after cataract surgery OD was refused", "2 weeks after cataract surgery was planned", "2 days after cataract surgery evaluation", "one week after cataract surgery? No, never operated",
    "one day after cataract surgery of his wife. Dry eye OU", "three weeks after cataract surgery in her sister, she wants the same", "one week after cataract surgery OD by Dr. Smith in Ohio", "one week after cataract surgery OD at another practice",
    "one week after cataract surgery OD done elsewhere", "one week after cataract surgery OS. Corneal abrasion OD, new", "one week after cataract surgery OD. Foreign body OS", "one week after cataract surgery OD, flashes OS with horseshoe tear OS",
    "one week after cataract surgery, sorry, one year after cataract surgery", "one day after cataract surgery OD, doing well. Pressure elevated OS"])
def test_no_own_operation_or_a_new_problem_is_an_ordinary_visit(assessment):
    assert made(f"Cornea clear both eyes. Assessment: {assessment}. Plan: return in 1 week.")[3].billing.visit_code.code == "92012"


def test_an_operation_by_somebody_else_is_an_ordinary_visit():
    for before in ("Operated by Dr. Smith.", "Surgery was at another practice.", "Cornea OS abrasion."):
        assert made(f"{before} Assessment: one week after cataract surgery OD, doing well. Plan: return in 1 week.")[3].billing.visit_code.code == "92012"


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
