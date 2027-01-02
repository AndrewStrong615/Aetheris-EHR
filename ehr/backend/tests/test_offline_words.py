"""The offline note maker (tests and public demo): eyes, injections and stages said in words, not in letters. What is not certain must
stay a question; a code for the wrong eye without one is the fault that harms."""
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
