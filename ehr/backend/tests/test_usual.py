"""What this doctor usually writes (app/usual.py): only words that are true of anybody, only their own, only from the signed notes of three patients."""
import os
import random

import psycopg
import pytest

from app import own_words, scribe_review as sr, usual
from tests.review_util import sign_confirming
from tests.test_integrity import h, new_visit  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401


def note(patient, plan=None, follow=None, *meds):
    return {"patient_id": patient, "plan": plan, "follow_up": follow, "medications": [dict(zip(("name", "sig", "eye"), m)) if isinstance(m, tuple) else m for m in meds]}


def three(plan=None, follow=None, *meds):
    return usual.of([note(k, plan, follow, *meds) for k in range(3)])


NOTHING = {"directions": [], "returns": [], "lines": []}


def test_it_takes_three_patients_not_three_visits():
    one = ("Warm compresses twice a day.", "Return in 4 weeks", ("timolol 0.5%", "one drop twice a day", "OU"))
    assert usual.of([]) == usual.of([note(1, *one)] * 9) == usual.of([note(1, *one), note(2, *one)] * 5) == NOTHING
    assert three(*one) == {"directions": [{"name": "timolol 0.5%", "eye": True, "sig": "one drop twice a day", "patients": 3}], "returns": [{"text": "Return in 4 weeks", "days": 28, "patients": 3}],
                           "lines": [{"text": "Warm compresses twice a day.", "patients": 3}]}


@pytest.mark.parametrize("plan", [
    "Start timolol twice a day.", "Stop the steroid.", "Order an OCT of the macula.", "Refer to retina.", "Return in 4 weeks.", "Warm compresses in the right eye.", "Patch OS at night.",
    "Her daughter Peggy does the lid scrubs.", "Mrs. Garcia will do warm compresses.", "Lid scrubs until March 3.", "Call 555-0100 with questions.", "Target pressure 18.", "Glaucoma is stable.",
    "Injection today.", "Cataract surgery next month.", "Work note for two days.", "He lives in Dallas.", "Do not: warm compresses.", "Do not:\nWarm compresses twice a day.", "Hold\n- lid scrubs", "Increase dorzolamide.", "Okay.",
    # a separate reviewer, 2027-01-02: general words, and wrong for the next patient all the same
    "No retinal tear.", "No infection.", "Reassured, no retinal detachment.", "Discussed retinal tear.", "Take 500 mg twice a day.", "Start Diamox. Take 500 mg twice a day.", "Use one drop every hour.",
    "Use four times a day for one week, then twice a day for one week, then stop.", "Stop all drops.", "Continue all drops.", "Continue as before.", "Increase drops to four times a day.", "No treatment.", "Do not drive.",
    "Sleep in contact lenses.", "Patch 2 hours a day.", "Patch at night.", "Keep bandage contact lens in.", "All questions answered.", "Risks and benefits of treatment discussed.", "Stop artificial tears.", "No warm compresses.",
    "Left eye. Warm compresses twice a day.", "Warm compresses twice a day. Left eye.", "For the left eye, use the following. Artificial tears four times a day.", "Not yet. Warm compresses twice a day.",
    "Stop. Warm compresses twice a day.", "Do not do any of the following. Warm compresses twice a day.", "Declined by patient. Lid scrubs at bedtime.", "Hold drops\n\nLid scrubs at bedtime.",
    "Stop:\n1. Lid scrubs at bedtime.\n\n2. Warm compresses twice a day.", "Warm compresses twice a day. This does not apply until next week.", "Artificial tears every hour.",
])
def test_lines_of_the_plan_that_are_never_offered(plan):
    assert three(plan)["lines"] == [], plan


@pytest.mark.parametrize("plan", ["Warm compresses twice a day.", "Lid scrubs at bedtime.", "Artificial tears four times a day.", "Wear sunglasses outdoors.", "Call right away for pain or flashes.", "Warm compresses and lid hygiene twice a day.", "Avoid rubbing the eyes.", "Continue AREDS2 vitamins.", "Check the Amsler grid daily.", "Blink often at the computer.",
                                  "Call right away for pain, worse vision, flashes or floaters.", "Stop smoking.", "Bring all your drops to every visit."])
def test_ordinary_advice_is(plan):
    assert [x["text"] for x in three(plan)["lines"]] == [plan]


@pytest.mark.parametrize("med", [
    ("timolol 0.5%", "one drop twice a day, right eye", "OU"),                      # the words name another eye than the line
    ("timolol 0.5%", "as Peggy showed you", "OU"), ("timolol 0.5%", "until March 3", "OU"), ("timolol 0.5%", "", "OU"), ("", "twice a day", "OU"),
    *[("timolol", s, "OU") for s in ("start", "use", "one drop", "once", "then stop", "wait 2 weeks", "start in 2 weeks", "for 2 weeks", "until gone", "twice a day until 3/4", "twice a day (in both eyes)", "increase to twice a day", "40 mg daily")],
    ("prednisolone 5 mg", "daily", "OU"),      # a tablet's strength on a line for the eye
    {"name": "timolol 0.5%", "sig": "twice a day", "eye": "OU", "refill": "00000000-0000-0000-0000-000000000001"},      # a refill repeats the list
])
def test_directions_that_are_never_offered(med):
    assert three(None, None, med)["directions"] == []


def test_directions_stay_with_their_own_medicine():
    got = three(None, None, ("timolol 0.5%", "twice a day", "OD"), ("timolol 0.25%", "every morning", "OS"), ("Timolol 0.5%", "twice a day.", "OS"))["directions"]
    assert sorted((d["name"].lower(), d["sig"].rstrip("."), d["patients"]) for d in got) == [("timolol 0.25%", "every morning", 3), ("timolol 0.5%", "twice a day", 3)]


def test_a_bare_return_interval_only():
    for follow in ("Return in 4 weeks for the biopsy result of Mrs. Garcia", "Return March 3", "As needed", "Return in 1 week, then in 6 months", "See Dr. Kim in 4 weeks", "No return in 6 months", "Return in 4 weeks for eylea", "Return in 2 weeks for OCT", "Return in 1 week if worse",
                   "Return in 1 week PRN", "Return later than 4 weeks", "Return in 2 weeks with problem", "Return in 4 weeks then", "Return in 2 weeks. Have the patient bring drops"):
        assert three(None, follow)["returns"] == [], follow
    assert [r["text"] for f in ("RTC 4 weeks", "4 weeks", "follow-up in 3 months.") for r in three(None, f)["returns"]] == ["RTC 4 weeks", "Return in 4 weeks", "Return in 3 months"]
    both = usual.of([note(1, None, "Return in 4 weeks"), note(2, None, "return in 4 weeks."), note(3, None, "Return in 4 weeks"), note(4, None, "4 weeks")])["returns"]
    assert [(r["days"], r["patients"]) for r in both] == [(28, 4)]


def test_random_notes_against_a_second_count():
    """Phrases whose truth is known, in random notes: exactly those of three or more patients come out, with the right count."""
    advice, never = ["Warm compresses twice a day.", "Lid scrubs at bedtime.", "Wear sunglasses outdoors.", "Artificial tears four times a day."], ["Start timolol twice a day.", "Peggy helps with the drops.", "Patch the left eye.", "Order an OCT of the macula."]
    sigs, backs = ["twice a day", "every morning", "at bedtime"], {"Return in 1 week": 7, "Return in 4 weeks": 28, "Return in 6 months": 182}
    for seed in range(int(os.environ.get("SEED", 1)), int(os.environ.get("SEED", 1)) + int(os.environ.get("USUAL_N", 60))):
        r, rows, want = random.Random(seed), [], {}
        for _ in range(r.randint(0, 14)):
            who, lines, follow = r.randint(1, 7), r.sample(advice + never, r.randint(0, 4)), r.choice([None, *backs])
            meds = [(d, r.choice(sigs), r.choice(["OD", "OS", "OU"])) for d in r.sample(["timolol 0.5%", "latanoprost 0.005%"], r.randint(0, 2))]
            rows.append(note(who, " ".join(lines), follow, *meds))
            turned = {k + d for k, x in enumerate(lines) if x.startswith("Patch") for d in (-1, 1)}      # beside one eye: nobody knows whether the advice is for that eye
            for key in [("line", x) for k, x in enumerate(lines) if x in advice and k not in turned] + [("back", follow)] * bool(follow) + [("sig", d, s) for d, s, _ in meds]:
                want.setdefault(key, set()).add(who)
        got = usual.of(rows)
        out = {("line", x["text"]): x["patients"] for x in got["lines"]} | {("back", x["text"]): x["patients"] for x in got["returns"]} | {("sig", x["name"], x["sig"]): x["patients"] for x in got["directions"]}
        assert out == {k: len(v) for k, v in want.items() if len(v) > 2}, seed


def test_a_tablet_and_a_drop_of_one_name_stay_apart():
    got = three(None, None, ("prednisolone", "40 mg daily", "NA"), ("prednisolone", "four times a day", "OD"))["directions"]
    assert sorted((d["eye"], d["sig"]) for d in got) == [(False, "40 mg daily"), (True, "four times a day")]


def open_(text, drug="prednisolone"):
    for a, b in sr.sentences(text):
        if drug in (q := text[a:b].strip()).lower():
            return own_words.no_directions(next((d[2] for d in own_words._drugs(q) if drug in d[2]), drug), q, text)


@pytest.mark.parametrize("say", [s if "Start" in s else f"Start prednisolone right eye. {s}" for s in (
    "Around the clock.", "Breakfast and dinner.", "Bedtime.", "AM only.", "Noon.", "With meals.", "On Mondays.", "Just tonight.", "Until Friday.", "10 d.", "4x.", "4/d.", "q2.", "Every two.", "Two drops.", "Frequent.",
    "Same dose as before.", "Same as last time.", "The usual way.", "QID.", "Slow taper.", "As needed.", "Start frequent prednisolone right eye.", "Start a short course of prednisolone right eye.", "Start prednisolone right eye 4 3 2 1.",
    "Four times a day. Start prednisolone right eye.", "Use drops every two hours. Start prednisolone right eye.", "All drops twice a day. Iritis noted. Start prednisolone right eye.",
    "Everything four times a day. Start prednisolone right eye.", "Patient needs a drop every hour. Start prednisolone right eye.")] + ["Restart prednisolone right eye.", "Resume prednisolone right eye."])
def test_something_was_said_about_how_to_use_it(say):
    """Then the usual directions are not shown beside the form (own_words.no_directions), whether anybody could read them or not."""
    assert not open_(say), say


def test_nothing_was_said_about_how_to_use_it():
    for say in ("Assessment: iritis right eye. Plan: Start prednisolone acetate 1% right eye.", "Anterior chamber with 2 plus cell right eye. Assessment: iritis right eye. Plan: Start prednisolone acetate 1% right eye. Return in 1 week.",
                "Assessment: iritis right eye. Plan: prednisolone right eye.", "Assessment: uveitis left eye. Plan: Start prednisolone acetate left eye. Artificial tears four times a day both eyes."):
        assert open_(say), say


def test_the_route(env, h):  # noqa: F811
    c, mine = env["client"], lambda: c.get("/usual-choices", headers=h["provider"]).json()

    def visit(plan="Blink often at the computer.", **more):
        eid, pid, _, body = new_visit(c, h, "Lids with meibomian gland dysfunction both eyes. Assessment: dry eye syndrome both eyes. Plan: none.")
        body["findings"]["plan_text"], body["follow_up"] = plan, "Return in 7 weeks"
        body["billing"]["icd10_codes"] = body["billing"]["icd10_codes"] or [{"code": "H04.123", "description": "Dry eye syndrome of bilateral lacrimal glands", "eye": "OU"}]
        body["medications"] = [{"name": "Xiidra 5%", "eye": "OU", "sig": "one drop twice a day"}]
        if more.get("open"):
            return eid
        r = sign_confirming(c, h["provider"], eid, body)
        assert r.status_code in (200, 201), r.text
        return eid
    before = mine()
    first = [visit(), visit()]
    visit(open=True)      # a note nobody signed is no habit
    assert mine() == before
    last = visit()
    full = mine()
    assert {"text": "Blink often at the computer.", "patients": 3} in full["lines"] and {"name": "Xiidra 5%", "eye": True, "sig": "one drop twice a day", "patients": 3} in full["directions"]
    assert [r["patients"] for r in full["returns"] if r["days"] == 49] == [3]
    for role in ("frontdesk", "technician", "biller", "admin"):
        assert c.get("/usual-choices", headers=h[role]).status_code == 403

    def as_owner(q, *args):
        with psycopg.connect(env["owner"]) as o:      # what the API cannot do: another day, another doctor
            o.execute("SET session_replication_role = replica")
            o.execute(q, args)
    was = lambda: len([x for x in mine()["lines"] if x["text"].startswith("Blink")])      # noqa: E731
    as_owner("UPDATE encounters SET date_of_service = current_date - 366 WHERE encounter_id = %s", last)
    assert was() == 0
    as_owner("UPDATE encounters SET date_of_service = current_date - 300 WHERE encounter_id = %s", last)
    assert was() == 1
    other = psycopg.connect(env["owner"]).execute("SELECT user_id FROM users WHERE role <> 'provider' LIMIT 1").fetchone()[0]
    mine_id = psycopg.connect(env["owner"]).execute("SELECT provider_id FROM encounters WHERE encounter_id = %s", (last,)).fetchone()[0]
    as_owner("UPDATE encounters SET provider_id = %s WHERE encounter_id = %s", other, last)
    assert was() == 0      # a colleague's words are not mine
    as_owner("UPDATE encounters SET provider_id = %s WHERE encounter_id = %s", mine_id, last)
    assert was() == 1
    r = c.post(f"/encounters/{first[0]}/amend", headers=h["provider"], json={"text": "The plan was for another patient."})
    assert r.status_code in (200, 201), r.text
    assert was() == 0      # nobody can say here which words a correction took back


def test_a_new_drug_without_directions_is_written_in_the_form():
    """"Prescribe timolol, left eye: start" told nobody how often: no one-press line, the form asks. What goes on as before keeps its line."""
    for say in ("Plan: Start timolol left eye.", "Plan: Begin timolol 0.5% both eyes.", "Plan: Restart timolol left eye."):
        assert own_words.prescription("timolol", say, say) is None, say
        form = own_words.as_said("timolol", say, say)
        assert form["sig"] == "" and form["eye"] in ("OS", "OU") and own_words.no_directions("timolol", say, say) is ("Restart" not in say), say
    assert own_words.prescription("timolol", "Plan: Continue timolol left eye.", "Plan: Continue timolol left eye.")["sig"] == "continue"
