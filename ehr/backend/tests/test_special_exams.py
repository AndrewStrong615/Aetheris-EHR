"""Special exams (app/special_exams.py): how the eyes stand, a small child's vision, the eyelids, the numbers before laser vision correction. Before 2027-01-02 most of these words
vanished from the note without a question. They are lines of the ONE question about test results: the exact words, one press, nothing by itself. The harmful faults are a wrong eye
("right gaze" is none), a lost number, and a new question on an ordinary visit (test_needless_questions.py holds the 38 whole visits). Synthetic patients only."""
import os
import random

import pytest

from app import scribe, special_exams as X, test_results as T
from tests.test_integrity import h, new_visit, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.review_util import confirm_items
from tests.test_test_results import read

REST = " Assessment: cataract both eyes. Plan: observe. Return in 6 months."


def lines(text):
    return T.lines(text, scribe.structure(text, {}).findings)


@pytest.mark.parametrize("said", [
    "ET 25 at distance, 30 at near.", "With glasses, ET 8 at distance, 10 at near.", "Right gaze ET 8, left gaze ET 8, upgaze ET 4, downgaze ET 14.", "Orthotropic at distance and near.",
    "Exotropia 20 prism diopters at distance, 15 at near.", "Inferior oblique overaction 2 plus both eyes.", "Fixes and follows both eyes.", "MRD1 1 right, 4 left.",
    "Levator function 13 right, 15 left.", "Lid crease 11 right, 8 left.", "No lagophthalmos both eyes.", "Flap 110 microns, ablation depth 75 right and 85 left.", "Right eye dominant.",
])
def test_one_press_puts_the_exact_words_into_the_note(said):
    note, rest, offered = read("Cornea clear both eyes. " + said + REST)
    assert (note, rest, offered) == (said, [], []), (note, rest, offered)


@pytest.mark.parametrize("said", ["Esotropia since age 2.", "Patch the right eye 2 hours a day.", "Discussed LASIK.", "Retinal flap at 2 o'clock right eye.", "She wears contact lenses.", "Head tilt test positive.", "Motility full both eyes.", "Ptosis right upper lid."])
def test_talk_and_findings_are_no_measurement(said):
    assert not X.found(said), X.found(said)


@pytest.mark.parametrize("said", ["Right gaze ET 20, left gaze ET 30.", "ET 20 on right gaze.", "Head tilt right LHT 8, head tilt left 2."])
def test_where_the_patient_looks_is_never_an_eye(said):
    got, rest = lines("Cornea clear both eyes. " + said + REST)
    assert got and not rest and all(not x.get("eyes") and x["eye"] not in ("OD", "OS") for x in got), got


def test_the_order_to_patch_an_eye_corrects_no_number_but_a_correction_does():
    said = "Cornea clear both eyes. {} Assessment: amblyopia left eye. Plan: Patch the right eye 2 hours a day."
    assert lines(said.format("ET 25 at distance.")) == ([{"structure": "test_results", "eye": "OU", "words": "ET 25 at distance."}], [])
    got, beside = lines(said.format("MRD1 1 right eye. Sorry, left eye."))
    assert beside == ["Sorry, left eye."], (got, beside)


@pytest.mark.parametrize("box, wrong", [("Flap 1100 microns.", "flap"), ("ET 250 at distance.", "250"), ("MRD1 40 right, 4 left.", "MRD1"), ("Levator function 130 right.", "levator"), ("Optical zone 65.", "optical"), ("MRD1 right 1, left 40.", "MRD1")])
def test_a_number_no_eye_has_is_named(box, wrong):
    assert any(wrong in x for x in X.odd(box)), X.odd(box)


@pytest.mark.parametrize("box", ["Flap 110 microns both eyes.", "ET 25 at distance, 30 at near.", "MRD1 right -1, left 4.", "Lid crease 8 right, 9 left.", "Patched until age 7, now ET 10.", "Residual bed 290 right, 300 left.", "Flap 110 microns, 6.5 mm optical zone both eyes.",
                                 "Flap thickness 110, 9 mm diameter.", "Residual bed 337 right, 320 left, 35 percent altered.", "MRD1 1 right, 4 left, 20/20 both eyes.", "Flap 0.11 mm both eyes."])
def test_ordinary_numbers_are_not(box):
    assert X.odd(box) == []


# What the separate reviewer found (2027-01-02): the words, the lines one press files (eye, words; "ask" = the page asks which eye), what stands beside them
@pytest.mark.parametrize("said, want, beside", [
    ("Right eye: CCT 522, flap 110, optical zone 6.5.", [("OD", "Right eye: CCT 522, flap 110, optical zone 6.5.")], []),      # the eye was said once, for all of it
    ("OD MRD1 1, MRD2 5, LF 12.", [("OD", "OD MRD1 1, MRD2 5, LF 12.")], []),
    ("Right eye: cornea clear, flap 110, ablation 75.", [("ask", "flap 110, ablation 75.")], []),
    ("MRD1 1, levator function 12.", [("ask", "MRD1 1"), ("ask", "levator function 12.")], None),
    ("With glasses ET 20 at distance. She took them off. ET 45 at near.", [("OU", "With glasses ET 20 at distance. She took them off. ET 45 at near.")], []),
    ("Without glasses. ET 40 at distance. With glasses. ET 10 at near.", [("OU", "Without glasses. ET 40 at distance. With glasses. ET 10 at near.")], []),
    ("ET 25 at distance. With glasses on.", [("OU", "ET 25 at distance. With glasses on.")], []),
    ("Last time. ET was 25 at distance.", [("OU", "Last time. ET was 25 at distance.")], []),
    *[(x, [("OU", x)], []) for x in (      # never half of a sentence
        "ET 25 distance, exo 10 near.", "Ortho distance, X 6 near.", "CSM right, CSUM left.", "CSM right, unsteady left.", "ET 25 distance, hyper 4 right.", "XT 30 distance, control score 3, 20 near.",
        "RHT 6 primary, spread of comitance, tilts left 2, right 14.", "Residual bed 337 right, left not enough.", "Cap 120, lenticule 90.",
        "LF 12 right, 14 left.", "Levator right 14, left 16.", "Sim K 44.5/46.2 right, 44/45 left.", "Eso 25 at distance, 30 at near.", "X 2, X' 10.", "IO overaction 2+ OU.", "Fix and follow both eyes.")],      # these were silent
    ("K max 60.2 right.", [("OD", "K max 60.2 right.")], []), ("ECD 2100 right.", [("OD", "ECD 2100 right.")], []),
    *[(f"ET 25 at distance. {x}", [("OU", "ET 25 at distance.")], [x]) for x in ("Exo.", "X, not E.", "Near, not distance.", "Could be 30.", "Double that.", "Preop.")],      # said right behind it
    ("Flap 110 microns both eyes. Planned.", [("OU", "Flap 110 microns both eyes.")], ["Planned."]),
])
def test_what_the_reviewer_found(said, want, beside):
    got, rest = lines("Cornea clear both eyes. " + said + REST)
    assert [("ask" if x.get("eyes") else x["eye"], x["words"]) for x in got] == want and (beside is None or rest == beside), (got, rest)


@pytest.mark.parametrize("said", ["Motility full and orthophoric.", "IOP 20 right, 18 left, upgaze 26 right, 25 left.", "Metoprolol XT 50 mg daily.", "Ortho K lenses for 3 years.", "Ortho appointment at 3.", "f&f x 2 days."])
def test_an_ordinary_visit_is_asked_nothing_new(said):
    assert lines("Cornea clear both eyes. " + said + REST) == ([], [])


@pytest.mark.parametrize("words, box, same", [("MRD1 1 right, 4 left.", "MRD1: 1 right, 4 left", True), ("MRD1 1 right, 4 left.", "MRD1 4 right, 1 left", False), ("Ablation depth 75 right and 85 left.", "Ablation 85 right, 75 left", False),
                                              ("Right gaze ET 20, left gaze ET 30.", "Right gaze ET 30, left gaze ET 20", False), ("ET 25 at distance, 30 at near.", "XT 30 distance, 25 near", False), ("ET 25 at distance, 30 at near.", "ET 25 distance, 30 near", True)])
def test_the_opposite_typed_by_hand_answers_nothing(words, box, same):
    kind = (X.found(words) or [("lid measurements", words)])[0][0]
    assert X.typed(kind, words, box) is same


@pytest.mark.parametrize("box, asked", [("MRD1 4 right, 1 left.", True), ("MRD1: right 1, left 4.", False), ("MRD1 1 right, 4 left.", False)])
def test_exchanged_eyes_in_the_box_are_asked_about(box, asked):
    text = "Cornea clear both eyes. MRD1 1 right, 4 left." + REST
    f = scribe.structure(text, {}).findings.model_copy(update={"test_results": box})
    assert bool(T.questions(text, f)) is asked


def test_random_exams_lose_no_number_and_swap_no_eye():
    """The truth of each dictation is known: every number that was said stands in a line or in what is quoted, and a line never names an eye that was not said with it."""
    rnd = random.Random(int(os.environ.get("SEED", "7")))
    eye = [("right eye", {"OD"}), ("left eye", {"OS"}), ("both eyes", {"OD", "OS"}), ("OD", {"OD"}), ("OS", {"OS"})]
    plain = ["Cornea clear both eyes.", "Lens OS 2 plus nuclear sclerosis.", "Macula flat both eyes.", "Pupils round and reactive.", "Lids normal left eye.", "Disc OD 0.3."]
    for _ in range(int(os.environ.get("SPECIAL_N", "250"))):
        facts = []
        for kind in rnd.sample(["align", "gaze", "mrd", "levator", "crease", "oblique", "flap", "ablation"], rnd.randint(1, 4)):
            a, b, (w, e) = rnd.randint(1, 5), rnd.randint(6, 9), rnd.choice(eye)
            facts.append({"align": (f"{rnd.choice(['ET', 'XT'])} {a * 10} at distance, {b * 5} at near.", set()), "gaze": (f"{rnd.choice(['Right', 'Left'])} gaze ET {a * 10 + 2}, upgaze {b * 5 + 1}.", set()),
                          "mrd": (f"MRD1 {a} {w}.", e), "levator": (f"Levator function {a + 9} right, {b + 5} left.", {"OD", "OS"}), "crease": (f"Lid crease {b} {w}.", e),
                          "oblique": (f"Inferior oblique overaction {min(a, 4)} plus {w}.", e), "flap": (f"Flap {100 + a} microns {w}.", e), "ablation": (f"Ablation depth {70 + a} right, {80 + b} left.", {"OD", "OS"})}[kind])
        said = [*(f for f, _ in facts), *rnd.sample(plain, 2)]
        rnd.shuffle(said)
        text = " ".join(said) + REST
        got, rest = lines(text)
        for words, truth in facts:
            mine = [x for x in got if words.rstrip(".").lower() in x["words"].lower()]
            assert mine or any(words.rstrip(".").lower() in r.lower() for r in rest), (words, text, got, rest)
            for x in mine:
                if x["words"].rstrip(".").lower() == words.rstrip(".").lower():
                    shown = {"OU": {"OD", "OS"}}.get(x["eye"], {x["eye"]} - {None, ""})
                    assert shown <= (truth or {"OD", "OS"}) and (truth or x["eye"] not in ("OD", "OS")), (words, x, text)


def test_from_the_technician_to_the_signed_note_and_the_next_visit(env, h):
    """Typed before the note: checked, saved, shown to the doctor, kept in the signed note and ready at the next visit."""
    c, tech = env["client"], h["technician"]
    said = "ET 25 at distance. MRD1 right 1, left 4."
    eid, pid, _, body = new_visit(c, h, tech={"special_tests": f"  {said}  ", "va_cc_od": "CSM", "va_cc_os": "csnm"})
    bad = c.put(f"/encounters/{eid}/findings", headers=tech, json={"special_tests": "Flap 1100 microns."})
    assert bad.status_code == 422 and "1100" in bad.text
    f = c.get(f"/encounters/{eid}", headers=h["provider"]).json()["findings"]
    assert (f["special_tests"], f["va_cc_od"], f["va_cc_os"]) == (said, "CSM", "CSNM")
    r = sign(c, h, eid, body)
    if r.status_code == 422:
        r = sign(c, h, eid, {**body, "acknowledgements": confirm_items(r.json()["detail"]["review"]["items"])})
    assert r.status_code == 200, r.text
    assert c.put(f"/encounters/{eid}/findings", headers=tech, json={"special_tests": "ET 5."}).status_code == 409      # signed: nothing changes any more
    again = new_visit(c, h, pid=pid)[0]
    assert c.get(f"/encounters/{again}", headers=h["provider"]).json()["context"]["previous"][0]["special_tests"] == said
