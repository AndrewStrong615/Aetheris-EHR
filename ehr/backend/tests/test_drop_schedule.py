"""The sheet "Your eye drops" (app/drop_schedule.py, hooked into app/summary.py). A mark under a time of day stands only where every word is certain; all else is the doctor's own words, or "ask us"."""
import itertools
import json
import pathlib
import random
import re
import time

import pytest

from app import drop_schedule, summary
from tests.test_integrity import h, owner_rows  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_summary import OWNER, days_ago, page, printed, visit  # noqa: F401

LEFT = "left eye"


@pytest.fixture(autouse=True)
def _owner(env):
    OWNER["env"] = env


@pytest.mark.parametrize("how, times", [
    ("twice a day", [0, 2]), ("BID", [0, 2]), ("1 drop tid", [0, 1, 3]), ("1 gtt qid OS", [0, 1, 2, 3]), ("qhs", [3]), ("once a day at bedtime", [3]), ("nightly", [3]), ("every morning", [0]), ("1 drop qpm", [2]), ("q12h", [0, 2]),
    ("every morning and at bedtime", [0, 3]), ("in the morning and evening", [0, 2]), ("instill 1 drop in the left eye four times a day", [0, 1, 2, 3]), ("apply a thin ribbon at bedtime", [3]), ("four times a day while awake", [0, 1, 2, 3])])
def test_marks(how, times):
    assert [s["times"] for s in drop_schedule.read(summary.plain(how, True), LEFT)] == [times]


@pytest.mark.parametrize("how", ["once a day", "q4h", "q8h", "every 2 hours while awake", "every other day", "every hour around the clock", "once a week", "6 times a day"])
def test_known_words_without_a_time_of_day(how):
    assert [s["times"] for s in drop_schedule.read(summary.plain(how, True), LEFT)] == [None]


@pytest.mark.parametrize("how", [
    "twice a day as needed", "twice a day or more", "2 drops twice a day", "1-2 drops twice a day", "twice a day right eye", "twice a day both eyes", "twice a day four times a day", "three times a day and at bedtime", "twice a day until gone", "twice a day, stop Friday",
    "4-3-2-1", "four times a day for 1 week, then taper", "four times a day for 1 week, twice a day", "four times a day, then twice a day", "then stop", "stop", "", "as before", "four times a day for 2-3 weeks", "every 4 to 6 hours", "twice a day after surgery",
    "every third day", "twice a day for 0 weeks", "for 1 week twice a day for 1 week", "twice a day then", "twice a day except Sunday", "not twice a day", "twice a day?", "four times a day for 1 week, stop, then daily", "twice a day %", "three times a week", "bid/tid", "four times a day x1", "twice a day for 1 week, then stop twice a day"])
def test_no_marks_when_a_word_is_not_certain(how):
    assert drop_schedule.read(summary.plain(how, True), LEFT) is None


def test_a_course_in_steps():
    got = drop_schedule.read(summary.plain("qid x 1 week, then tid x 1 week, then bid x 1 week, then once a day x 1 week, then stop", True), LEFT)
    assert [(s["when"], s["times"]) for s in got] == [("First, for 1 week", [0, 1, 2, 3]), ("Then, for 1 week", [0, 1, 3]), ("Then, for 1 week", [0, 2]), ("Then, for 1 week", None), ("Then stop", [])]
    got = drop_schedule.read("four times a day for 10 days, then twice a day", LEFT)
    assert [(s["when"], s["times"]) for s in got] == [("First, for 10 days", [0, 1, 2, 3]), ("After that", [0, 2])]
    assert drop_schedule.read("four times a day for 1 week", LEFT)[0]["when"] == "For 1 week"


def test_random_directions_keep_every_word():
    """Directions built from parts whose meaning is known come back with exactly that meaning; one foreign word anywhere takes every mark away."""
    rnd = random.Random(7)
    often = {"twice a day": [0, 2], "bid": [0, 2], "three times a day": [0, 1, 3], "qid": [0, 1, 2, 3], "at bedtime": [3], "every morning": [0], "once a day": None, "q2h while awake": None, "every 12 hours": [0, 2]}
    foreign = ["maybe", "if", "except", "prn", "right", "Friday", "half", "7", "-", "stronger", "not", "both", "alternating", "?"]
    for _ in range(3000):
        n = rnd.randint(1, 4)
        steps = [(rnd.choice(list(often)), rnd.randint(1, 12), rnd.choice(["day", "week", "month"])) for _ in range(n)]
        open_end = rnd.random() < .4
        words = []
        for i, (f, k, unit) in enumerate(steps):
            last = i == n - 1
            words.append(rnd.choice(["", "1 drop ", "instill 1 drop in the left eye "] if not i else [""]) + f + ("" if last and open_end else rnd.choice([f" for {k} {unit}{'s' * (k > 1)}", f" x {k} {unit}s"])))
        text = rnd.choice([", then ", " then ", "; then ", ", and then "]).join(words) + ("" if open_end else rnd.choice(["", ", then stop", " then stop."]))
        got = drop_schedule.read(summary.plain(text, True), LEFT)
        real = [s for s in got or [] if s["when"] != "Then stop"]
        assert [s["times"] for s in real] == [often[f] for f, _, _ in steps], text
        assert [("for" in (s["when"] or "").lower()) for s in real] == [not (open_end and i == n - 1) for i in range(n)], text
        at = rnd.randint(0, len(text.split()))
        broken = " ".join([*text.split()[:at], rnd.choice(foreign), *text.split()[at:]])
        assert drop_schedule.read(summary.plain(broken, True), LEFT) is None, broken


def rows(s):
    return {r["name"]: r for r in s["content"]["schedule"]["rows"]}


def marks(s):
    return {r["name"]: [x["times"] for x in r["steps"]] if r["steps"] else None for r in (s["content"]["schedule"] or {"rows": []})["rows"]}


def about(s):
    return [x for x in s["tell"] if "sheet" in x]


def test_a_sheet_comes_with_the_page(env, h):
    """Which bottle, which eye, which time; a tablet is not on it, and what is stopped is named."""
    c = env["client"]
    eid, _ = visit(c, h, meds=[("timolol 0.5%", "OU", "bid"), ("latanoprost 0.005%", "OU", "qhs"), ("acetazolamide 250 mg", "OU", "po bid")], rx=[("erythromycin ointment", "OS", "qhs"), ("moxifloxacin", "OS", "qid x 7 days")],
                   plan="Stop timolol. Continue latanoprost at bedtime both eyes. Start moxifloxacin four times a day left eye for 7 days. Erythromycin ointment at bedtime left eye. Return in 1 week.", answers={"timolol 0.5%": "all"})
    s = page(c, h, eid)
    sheet = s["content"]["schedule"]
    assert sheet["times"] == ["Morning", "Midday", "Evening", "Bedtime"]
    assert marks(s) == {"latanoprost 0.005%": [[3]], "moxifloxacin": [[0, 1, 2, 3]], "erythromycin ointment": [[3]]}, s
    assert [r["name"] for r in sheet["rows"]][-1] == "erythromycin ointment" and sheet["last"] == ["erythromycin ointment"]
    assert rows(s)["moxifloxacin"]["eye"] == "left eye" and rows(s)["moxifloxacin"]["steps"][0]["when"] == "For 7 days"
    assert sheet["stop"] == ["timolol 0.5%, both eyes"] and sheet["elsewhere"] == ["acetazolamide 250 mg"] and not about(s)
    assert printed(c, h, eid).status_code == 201


@pytest.mark.parametrize("plan, rx, want", [
    ("Start prednisolone acetate four times a day left eye.", "qid", [[0, 1, 2, 3]]), ("Start prednisolone acetate left eye.", "qid", [[0, 1, 2, 3]]), ("Monitor.", "qid", [[0, 1, 2, 3]]), ("Cut prednisolone acetate to twice a day left eye.", "bid", [[0, 2]]),
    ("Taper prednisolone acetate: four times a day for 1 week, then twice a day for 1 week, then stop.", "qid x 1 week, then bid x 1 week, then stop", [[0, 1, 2, 3], [0, 2], []]),
    # the plan says something that the prescription does not
    ("Start prednisolone acetate four times a day left eye, then taper.", "qid", None), ("Start prednisolone acetate four times a day left eye for one week.", "qid", None), ("Start prednisolone acetate twice a day left eye.", "qid", None),
    ("Start prednisolone acetate four times a day left eye, hold it on the day of surgery.", "qid", None), ("Start prednisolone acetate four times a day, skip the night dose.", "qid", None), ("Prednisolone acetate every 2 hours today, then four times a day.", "qid", None),
    ("No prednisolone acetate until the culture is back.", "qid", None), ("Start prednisolone acetate and cyclopentolate, both for 1 week.", "qid", None)])
def test_what_the_plan_says_counts(env, h, plan, rx, want):
    c = env["client"]
    eid, _ = visit(c, h, rx=[("prednisolone acetate", "OS", rx), ("moxifloxacin", "OS", "bid")], plan=plan + " Return in 1 week.")
    s = page(c, h, eid)
    if want is None:                                                         # no mark for it; the doctor's words instead, or no sheet at all
        assert marks(s).get("prednisolone acetate") is None
        assert about(s) or rows(s)["prednisolone acetate"]["ask"], s["tell"]
    else:
        assert marks(s)["prednisolone acetate"] == want and not [x for x in about(s) if "dates of each step" not in x], s["tell"]


@pytest.mark.parametrize("beside", [
    "Same for the other eye.", "Half of that in the left.", "Use them every 2 hours today.", "Stop both on Friday.", "Every 2 hours for the first day.", "Only the left eye from Monday.", "Skip the night dose.", "Taper over 3 weeks.", "Nothing in the right eye.",
    "Then twice a day for a week.", "Hold all drops on the day of surgery.", "Return in 1 week, until then hourly.", "Cataract surgery left eye in two weeks, stop the drops the day before.", "From tomorrow three times.", "For one week.", "Double it if red.", "Until the eye is white.",
    "Alternate days.", "Cataract surgery right eye next month.", "No more than a week.", "The left eye as well.", "Left eye: twice."])
def test_a_sentence_that_may_be_about_the_drops_leaves_no_times(env, h, beside):
    c = env["client"]
    eid, _ = visit(c, h, rx=[("moxifloxacin", "OS", "qid")], plan="Start moxifloxacin four times a day left eye. " + beside)
    s = page(c, h, eid)
    assert s["content"]["schedule"] is None and [x for x in about(s) if "not printed" in x], s["tell"]


@pytest.mark.parametrize("beside", ["Return in 1 week.", "Warm compresses twice a day.", "Shield at night.", "No contact lens wear.", "Return in 4 weeks, sooner if worse.", "Order OCT nerve both eyes.", "Refer to cornea.", "Follow up only if it comes back.", "SLT discussed.",
                                    "Retinal detachment warnings given.", "Labs: HLA-B27, RPR, chest x-ray.", "SLT performed left eye today, 100 spots, no complications."])
def test_an_ordinary_sentence_beside_it_does_not_cost_the_sheet(env, h, beside):
    c = env["client"]
    eid, _ = visit(c, h, rx=[("moxifloxacin", "OS", "qid")], plan="Start moxifloxacin four times a day left eye. " + beside)
    assert marks(page(c, h, eid)) == {"moxifloxacin": [[0, 1, 2, 3]]}


def test_what_is_open_is_never_marked(env, h):
    c = env["client"]
    eid, _ = visit(c, h, meds=[("prednisolone acetate 1%", "OD", "qid x 2 weeks, then bid x 2 weeks"), ("brimonidine", "NA", "1 drop tid"), ("dorzolamide", "OD", ""), ("timolol 0.5%", "OS", "bid"), ("dorzolamide-timolol", "OS", "bid"), ("ketorolac", "OD", "qid, taper")],
                   rx=[("moxifloxacin", "OS", "qid")], plan="Start moxifloxacin four times a day left eye. Return in 1 week.", answers={})
    s = page(c, h, eid)
    r = rows(s)
    assert {k for k, v in marks(s).items() if v} == {"moxifloxacin"}
    assert "which step" in r["prednisolone acetate 1%"]["ask"] and "Which eye?" in r["brimonidine"]["ask"] and "ask us" in r["dorzolamide"]["how"] and "fewer drops" in r["ketorolac"]["ask"]
    assert "Two bottles" in r["timolol 0.5%"]["ask"] and "Two bottles" in r["dorzolamide-timolol"]["ask"] and [x for x in s["tell"] if "two of one kind" in x]


def test_no_sheet_without_a_certain_time_or_drop(env, h):
    c = env["client"]
    for rx in ([("olopatadine", "OU", "once a day")], [("doxycycline 100 mg", "NA", "bid")], [("artificial tears", "OU", "as needed")], []):
        s = page(c, h, visit(c, h, rx=rx, plan="Return in 1 year.")[0])
        assert s["content"]["schedule"] is None and not about(s)


def test_a_correction_takes_the_sheet_back(env, h):
    """The patient has it on the refrigerator: the new page says that it does not count, and the desk is told."""
    c = env["client"]
    eid, pid = visit(c, h, rx=[("moxifloxacin", "OS", "qid")], plan="Start moxifloxacin four times a day left eye. Return in 1 week.")
    assert page(c, h, eid)["content"]["schedule"] and printed(c, h, eid).status_code == 201
    assert page(c, h, eid)["printed"]["out_of_date"] is False
    assert c.post(f"/encounters/{eid}/amend", headers=h["provider"], json={"text": "Moxifloxacin is for the right eye."}).status_code in (200, 201)
    s = page(c, h, eid)
    assert s["content"]["schedule"] is None and s["content"]["old_schedule"] is True and s["printed"]["out_of_date"]
    assert [x for x in s["tell"] if "at home that does not count" in x] and [x for x in s["tell"] if "corrected the note" in x]
    # the next visit brings its own sheet, or says the same
    nid, _ = visit(c, h, rx=[("ketorolac", "OS", "bid")], plan="Start ketorolac twice a day left eye.", pid=pid)
    s = page(c, h, nid)
    assert s["content"]["schedule"] is None or s["content"]["old_schedule"] is False


def test_an_old_visits_page_has_no_sheet(env, h):
    c = env["client"]
    eid, pid = visit(c, h, rx=[("moxifloxacin", "OS", "qid")], plan="Return in 1 week.")
    assert printed(c, h, eid).status_code == 201
    visit(c, h, plan="Return in 1 year.", pid=pid)
    s = page(c, h, eid)["content"]
    assert s["newer_visit"] and s["schedule"] is None and s["old_schedule"] is False      # "throw the older sheet away" would be said of the newer one


def test_used_in_another_way(env, h):
    """The list says twice a day, the patient said "only in the morning": the sheet takes neither side."""
    c = env["client"]
    eid, pid = visit(c, h, meds=[("timolol 0.5%", "OU", "bid"), ("latanoprost", "OU", "qhs")], plan="Return in 1 year.")
    assert marks(page(c, h, eid)) == {"timolol 0.5%": [[0, 2]], "latanoprost": [[3]]}
    med = owner_rows(env, "SELECT med_id FROM medications WHERE patient_id = %s AND name = 'timolol 0.5%%'", pid)[0]["med_id"]
    assert c.post(f"/medications/{med}/use", headers=h["provider"], json={"kind": "differently", "words": "only in the morning"}).status_code == 200
    s = page(c, h, eid)
    assert marks(s) == {"timolol 0.5%": None, "latanoprost": [[3]]} and "differently" in rows(s)["timolol 0.5%"]["ask"]


# ---------- drop_plan: every sentence has to be understood whole ----------

def sheet_of(meds, plan, follow_up=None, assessment=None, old=(), corrections=()):
    """The sheet beside this plan, without a database. `meds`: [(name, eye, directions, status)]."""
    from app import summary
    page = {"medicines": [{"name": n, "eye": summary.EYES[e], "how": "" if s == "Stop" else summary.plain(how, True), "status": s, "was": None, "corrected": False} for n, e, how, s in meds], "other_medicines": [],
            "also_named": [], "more_in_plan": [], "which_stops": False, "corrections": list(corrections)}
    return summary._drop_sheet(page, plan, follow_up, assessment, [(day, until, [x]) for day, until, x in old], {n: 1 for n, *_ in meds}, set(), [])


def marked(sheet):
    return {r["name"] for r in (sheet or {"rows": []})["rows"] if any(s["times"] for s in r["steps"] or [])}


def test_the_reviewers_plans():
    """About 1,200 plans and assessments of three reviewers that must not get a mark, about 250 ordinary ones that should."""
    cases = json.loads((pathlib.Path(__file__).parent / "drop_plan_sentences.json").read_text())["cases"]
    wrong = [(x["plan"], x["follow_up"]) for x in cases if x["never"] and x["never"] in marked(sheet_of(x["meds"], x["plan"], x["follow_up"], x.get("assessment"))[0])]
    lost = [(x["plan"], x["follow_up"]) for x in cases if not x["never"] and not marked(sheet_of(x["meds"], x["plan"], x["follow_up"], x.get("assessment"))[0])]
    assert not wrong, wrong
    assert len(lost) <= 17, lost                                              # may only shrink


def test_a_long_sentence_is_read_at_once():
    """A reviewer's sentences of 20 words of one list took a minute each: the page would have hung."""
    from app import drop_plan
    plan = drop_plan.Plan([{"name": "latanoprost 0.005%", "eye": "both eyes", "how": "at bedtime", "drugs": frozenset({"latanoprost"}), "on": True, "new": False, "changed": False}])
    start = time.monotonic()
    for lead, words, join in (("", "oct hvf rnfl dfe", "/"), ("", "oct hvf rnfl dfe", " and "), ("return if ", "pain redness flashes floaters", " or "), ("call if ", "pain redness flashes", ", "), ("discussed ", "risks benefits prognosis", " and "),
                              ("", "dry eye disease with macular edema and retinal tear", " "), ("", "post op", "-"), ("avoid ", "lifting bending rubbing", " or "), ("slt ", "done tolerated well uncomplicated today", " "), ("continue ", "current", " "),
                              ("iop ", "is stable very well", " "), ("", "stable oct", ", ")):
        assert not plan.understands(lead + join.join((words.split() * 40)[:38])[:380] + " zzz.")
    assert time.monotonic() - start < 2


ASIDE = """Return in 1 week|Recheck 2 weeks|OCT today|IOP 14|Cataract stable|Warm compresses twice a day|Shield at night|No contact lenses|SLT done today|Risks discussed|Refer to cornea|Patient understands|Glaucoma suspect both eyes|Post-op day 1|Doing well|
Call for pain|Monitor closely|Continue latanoprost|Stop moxifloxacin|Continue timolol twice a day right eye|Start prednisolone four times a day left eye""".replace("\n", "").split("|")
TOUCH = """wean weekly|three times a day|twice daily|once a day left eye|4-3-2-1|hourly|one fewer|left eye too|right eye as well|left eye alone|the other eye|nothing tonight|first one tomorrow|off on Friday|then stop|mornings only|hold timolol|no latanoprost|without timolol|timolol once a day|
latanoprost in the morning|prednisolone both eyes|both of them|every other day|half|two drops|from Monday|now bid|today only|stop prednisolone|skip weekends|same|none|later|off|finished|weekly|left eye|two weeks|done|until the redness is gone|switch eyes""".replace("\n", "").split("|")


def test_a_harmless_beginning_never_speaks_for_the_rest():
    """Each harmless clause with something about the drops behind it, joined in every way people join them."""
    meds = [("latanoprost 0.005%", "OU", "qhs", "On your list"), ("timolol 0.5%", "OD", "bid", "On your list"), ("prednisolone acetate 1%", "OS", "qid", "On your list"), ("moxifloxacin", "OS", "qid", "Stop")]
    assert all(marked(sheet_of(meds, a + ".")[0]) == {"latanoprost 0.005%", "timolol 0.5%", "prednisolone acetate 1%"} for a in ASIDE), [a for a in ASIDE if not sheet_of(meds, a + ".")[0]]
    got = [f"{a}{join}{b}." for a, b, join in itertools.product(ASIDE, TOUCH, (", ", ". ", "; ", ": ", " - ", ", then ", ", now ", " but ")) if sheet_of(meds, f"{a}{join}{b}.")[0]]
    assert not [x for x in got if not x.startswith("SLT done today") and not re.search(r"(?:^Stop moxifloxacin|left eye)[,:;] left eye\.$|left eye - left eye", x)], got      # "done" is the laser's, and the left eye is that line's own


def test_what_the_last_visit_said_still_holds():
    line = [("prednisolone acetate 1%", "OS", "qid", "On your list")]
    for x in ("Taper over 3 weeks.", "Skip the night dose.", "The right eye, not the left.", "Wean weekly.", "Start prednisolone acetate twice a day left eye."):
        sheet, tell = sheet_of(line, "Return in 1 week.", old=[("December 1, 2026", 2, x)])
        assert sheet is None and "December 1, 2026" in tell[0], x
        assert sheet_of(line, "Return in 1 week.", old=[("December 1, 2026", 1, x)])[0]                                            # the line was written down after that
        assert sheet_of(line, "Continue prednisolone acetate. Return in 1 week.", old=[("December 1, 2026", 2, x)])[0] is None       # "continue": as before, with what was said then
        assert sheet_of(line, "Continue prednisolone acetate four times a day left eye.", old=[("December 1, 2026", 2, x)])[0]      # said again in full
    assert sheet_of(line, "Return in 1 week.", old=[("December 1, 2026", 2, x) for x in ("Start prednisolone acetate four times a day left eye.", "Stop ofloxacin.", "Continue both drops.", "Start ofloxacin twice a day right eye.", "Cataract surgery right eye next month.")])[0]


def test_the_assessment_is_read_where_it_speaks_of_medicines():
    line = [("prednisolone acetate 1%", "OS", "qid", "On your list")]
    assert sheet_of(line, "Return in 1 week.", assessment="Uveitis improving, cut prednisolone acetate to twice a day.")[0] is None
    assert sheet_of(line, "Return in 1 week.", assessment="Iritis left eye, wean the drops.")[0] is None
    assert sheet_of(line, "Return in 1 week.", assessment="Iritis left eye, improving on prednisolone acetate. Primary open angle glaucoma both eyes, moderate stage, IOP 14 at goal. Cataract OU, not visually significant. Dry eye.")[0]


@pytest.mark.parametrize("name", ["timolol 0.5% - discontinued", "latanoprost (hold)", "Pred Forte weekends", "moxifloxacin - start after surgery", "artificial tears hourly", "Tyrvaya nasal spray", "contact lens solution", "warm compress", "latanoprost?"])
def test_a_name_that_says_more_gets_no_mark(name):
    assert name not in marked(sheet_of([(name, "OU", "bid", "On your list"), ("ketorolac", "OS", "qid", "On your list")], "Return in 1 week.")[0])


def test_strengths_of_drops_are_no_tablets():
    for name in ("erythromycin 5 mg/gram (0.5 %) ophthalmic ointment", "erythromycin ointment 3.5 mg/g", "dorzolamide 22.3 mg-timolol 6.8 mg/mL eye drops", "timolol 5 mg per mL", "brimonidine 2 mg/mL"):
        assert marked(sheet_of([(name, "OU", "bid", "On your list")], "Return in 1 week.")[0]) == {name}, name
    s, _ = sheet_of([("acetazolamide 250 mg", "OU", "po bid", "On your list"), ("timolol", "OU", "bid", "On your list")], "Return in 1 week.")
    assert s["elsewhere"] == ["acetazolamide 250 mg"]


def test_two_of_one_kind():
    for a, b in (("timolol XE 0.5%", "Cosopt"), ("latanoprost", "Vyzulta"), ("Pred Forte", "Durezol"), ("prednisolone acetate", "Tobradex")):
        assert not marked(sheet_of([(a, "OU", "bid", "On your list"), (b, "OU", "bid", "New")], "Return in 1 week.")[0]), (a, b)
    assert len(marked(sheet_of([("erythromycin", "OU", "bid", "On your list"), ("erythromycin ointment", "OU", "qhs", "New")], "Return in 1 week.")[0])) == 2


def test_a_course_under_way_keeps_its_row():
    """Nobody knows at which step the patient is: the sheet comes all the same, with the row to fill in, and the desk is told."""
    sheet, tell = sheet_of([("prednisolone acetate", "OS", "qid x 1 week, then bid x 1 week", "On your list")], "Return in 1 week.")
    assert sheet["rows"][0]["ask"] and not marked(sheet) and [x for x in tell if "at which step" in x]


def test_a_limit_of_two_visits_ago_still_holds_until_it_is_said_again(env, h):
    """"Timolol in the right eye only", then a visit that says nothing about it: the sheet for both eyes would be wrong."""
    OWNER["env"] = env
    c = env["client"]
    line = [("latanoprost 0.005%", "OU", "qhs"), ("timolol 0.5%", "OU", "bid")]
    for said, then, now, sheet in (("Timolol in the right eye only.", "Return in 4 months.", "Return in 4 months.", False),
                                   ("Timolol in the right eye only.", "Continue timolol twice a day both eyes.", "Return in 4 months.", True),
                                   ("Timolol in the right eye only.", "Return in 4 months.", "Continue timolol twice a day both eyes and latanoprost at bedtime.", True),
                                   ("Will see how the winter goes.", "Return in 4 months.", "Return in 4 months.", True)):       # nothing about medicines, two visits ago
        _, pid = visit(c, h, meds=line, plan=said)
        for plan in (then, now):
            days_ago(env, pid, 40)
            eid, _ = visit(c, h, plan=plan, pid=pid)
        got = page(c, h, eid)
        assert bool(got["content"]["schedule"]) == sheet, (said, then, now, got["tell"])
        assert sheet or any("right eye only" in t for t in got["tell"])


def test_a_number_in_a_name_is_a_strength_or_nothing():
    from app.drop_schedule import plain_name
    for name in ("latanoprost 0.005%", "Cosopt 2%/0.5%", "Muro 128", "tobramycin 0.3% ointment", "Pred Forte 1% 5 mL", "erythromycin 5 mg/g ointment", "dorzolamide 22.3 mg-timolol 6.8 mg/mL"):
        assert plain_name(name), name
    for name in ("latanoprost x 7", "Pred Forte 4-3-2-1", "prednisolone 1% 4x", "timolol 0.5% 2 weeks", "latanoprost 0.005% 1 OD", "timolol (hold)", "moxifloxacin 3 times"):
        assert not plain_name(name), name


def test_an_assessment_only_names_diseases():
    from app.drop_plan import names_diseases
    for x in ("Primary open angle glaucoma both eyes, moderate stage, IOP 14 at goal", "1. Cataract OU 2+, visually significant", "Type 2 diabetes, moderate NPDR OD > OS", "H40.1131 POAG", "Dry eye."):
        assert names_diseases(x), x
    for x in ("Left is fine without", "Mornings only from now on", "Both eyes at goal, peel back one agent", "Glaucoma, overtreated", "Surface toxicity, off everything for 4 weeks", "Weekends off", "No glaucoma", "q.d. is enough", "Lat alone should do"):
        assert not names_diseases(x), x


def test_drops_around_an_operation_that_is_still_to_come():
    """Do they begin before it or after it? The sheet cannot know; drops for the pressure go on anyway."""
    course, pressure = [("moxifloxacin 0.5%", "OD", "qid", "Prescribed today")], [("latanoprost 0.005%", "OU", "qhs", "On your list")]
    for x in ("Cataract surgery discussed.", "Consent signed.", "Refer to Dr. Lee for cataract surgery.", "SLT next week.", "Post-op day 1, post-op week 1."):
        assert not marked(sheet_of(course, f"Start moxifloxacin four times a day right eye. {x}")[0]), x
    assert marked(sheet_of(pressure, "Continue latanoprost. Cataract surgery discussed.")[0])
    assert marked(sheet_of(course, "Post-op day 1, doing well. Moxifloxacin four times a day right eye. Return in 1 week.")[0])
    assert not marked(sheet_of(course, "Start moxifloxacin four times a day right eye.", follow_up="post-op day 1")[0])


def test_an_eye_that_was_said_goes_with_the_drop_behind_it():
    left = [("prednisolone acetate 1%", "OS", "qid", "Prescribed today")]
    assert not marked(sheet_of(left, "Iritis right eye, start prednisolone four times a day.")[0])
    assert marked(sheet_of(left, "Iritis left eye, start prednisolone four times a day.")[0])
    two = [("prednisolone acetate 1%", "OD", "qid", "Stop"), ("prednisolone acetate 1%", "OS", "qid", "On your list")]
    assert not marked(sheet_of(two, "Stop prednisolone right eye and left eye.")[0])
