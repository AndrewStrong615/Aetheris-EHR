"""Insurer approvals (prior authorizations; app/approvals.py, migration 064): the number goes only on the claim of the drug, eye, day and insurer it was given for, and somebody hears of one that runs out in time.
Invented patients and approvals, nothing is asked of a real insurer."""
import datetime as dt
import os
import random
import time

import psycopg
import pytest

from app import approvals as ap, config, papers, treatments as tr, worker
from app.scribe import Code
from tests.test_claim_insurer import CountingHouse, insure
from tests.test_integrity import h, new_visit, owner_rows, queue, sign  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

T = dt.date.today()
D = lambda n: T + dt.timedelta(days=n)      # noqa: E731
INJECTION = "Macula OS subretinal fluid. Intravitreal injection OS done today without complication. Assessment: wet AMD OS. Plan: return 4 weeks."


def injected(env, h, drug, text=INJECTION, pid=None, before=None):
    """A signed visit with one injection, left eye, and its claim. before(pid): what happens between the note and the signature."""
    eid, pid, note, body = new_visit(env["client"], h, text, pid=pid)
    if before:
        before(pid)
    body["treatments"] = [{"code": r["code"], "eye": r["eye"], "drug": drug} for r in tr.done([Code(**p) for p in note["billing"]["procedures"]])]
    r = sign(env["client"], h, eid, body)
    assert r.status_code == 200, r.text
    return eid, pid, r.json()["claim"]


def noted(claim):
    """Why a person should look at the approval of this claim."""
    return [x["words"] for x in claim["to_do"] if x["kind"] == "approval"]


def asked(env, h, pid, drug="Eylea", eye="OS", code="67028"):
    """The pretend insurer answers at once: approved, 180 days."""
    r = env["client"].post(f"/patients/{pid}/prior-auths", headers=h["biller"], json={"cpt_code": code, "drug": drug, "eye": eye})
    assert r.status_code == 201, r.text
    return r.json()["auth_number"]


# ---------- the number on the claim ----------

@pytest.mark.parametrize("approved, given, fits", [
    ("Eylea", "aflibercept (Eylea)", True), ("Eylea", "faricimab (Vabysmo)", False), ("Vabysmo", "aflibercept (Eylea)", False), ("Eylea", "aflibercept 8 mg (Eylea HD)", False),
    ("aflibercept", "aflibercept (Eylea)", True), ("Avastin", "bevacizumab", True), ("Lucentis", "ranibizumab (Byooviz)", False), ("Eylea", None, True)])
def test_the_number_is_for_one_drug(env, h, approved, given, fits):
    n = {}
    _, _, claim = injected(env, h, given, before=lambda pid: n.update(a=asked(env, h, pid, approved)))
    assert claim["prior_auth_number"] == (n["a"] if fits else None)


def test_the_number_is_of_one_insurer(env, h):
    def before(pid):
        asked(env, h, pid)
        insure(env, h, pid, "OTHER-PLAN", "X1")
    assert injected(env, h, "aflibercept (Eylea)", before=before)[2]["prior_auth_number"] is None


def test_the_number_comes_with_the_drug_or_the_letter_when_they_come_late(env, h):
    """Signed without the drug, with the clinic's letter typed in later: the claim that waits takes the number, and loses it when the drug turns out to be another one."""
    c = env["client"]
    eid, pid, claim = injected(env, h, None)
    assert claim["clearinghouse_status"] == "review" and claim["prior_auth_number"] is None
    typed(env, h, pid)                                                      # names the drug alone: nobody knows yet which one was given
    assert waiting(env, eid)["prior_auth_number"] is None
    [t] = owner_rows(env, "SELECT treatment_id FROM treatments WHERE encounter_id = %s", eid)
    assert c.post(f"/treatments/{t['treatment_id']}/fill", headers=h["technician"], json={"drug": "aflibercept 2 mg (Eylea)"}).status_code == 200
    assert waiting(env, eid)["prior_auth_number"] == "PA-100"

    eid, pid, claim = injected(env, h, None, before=lambda pid: asked(env, h, pid))
    assert claim["prior_auth_number"]
    [t] = owner_rows(env, "SELECT treatment_id FROM treatments WHERE encounter_id = %s", eid)
    c.post(f"/treatments/{t['treatment_id']}/fill", headers=h["technician"], json={"drug": "faricimab (Vabysmo)"})
    assert waiting(env, eid)["prior_auth_number"] is None


def test_a_screen_that_shows_the_old_number_cannot_approve(env, h):
    c = env["client"]
    eid, pid, claim = injected(env, h, "aflibercept 2 mg (Eylea)")
    seen = c.get(f"/claims/{claim['claim_id']}", headers=h["biller"]).json()["state"]
    typed(env, h, pid)
    assert waiting(env, eid)["prior_auth_number"] == "PA-100"
    assert c.post(f"/claims/{claim['claim_id']}/approve", headers=h["biller"], json={"state": seen}).status_code == 409


def test_a_visit_after_the_approval_waits_for_the_biller(env, h):
    """Two weeks after its last day: the claim does not go out by itself, and says why."""
    r = {}
    def before(pid):
        r.update(typed(env, h, pid, valid_from=str(D(-200)), valid_until=str(D(-14))))
    eid, pid, claim = injected(env, h, "aflibercept 2 mg (Eylea)", before=before)
    [why] = noted(claim)
    assert claim["prior_auth_number"] is None and claim["clearinghouse_status"] == "review" and "Eylea, left eye ended" in why
    # what surely needs none any more is not asked about at the next visit
    assert env["client"].post(f"/approvals/{r['auth_id']}/not-needed", headers=h["biller"]).status_code == 200
    assert not noted(injected(env, h, "aflibercept 2 mg (Eylea)", pid=pid)[2])


def test_more_treatments_than_approved_wait_for_the_biller(env, h):
    def before(pid):
        typed(env, h, pid, valid_from=str(D(-100)), treatments_allowed=2)
        for n in (60, 30):
            given(env, h, pid, n)
    _, _, claim = injected(env, h, "aflibercept 2 mg (Eylea)", before=before)
    [why] = noted(claim)
    assert claim["prior_auth_number"] == "PA-100" and "is for 2 treatments, and 3 are counted" in why


def test_the_number_of_a_corrected_claim_is_the_persons_own(env, h):
    c = env["client"]
    eid, pid, claim = injected(env, h, "aflibercept 2 mg (Eylea)")
    lines = [{k: v for k, v in x.items() if k != "charge"} for x in claim["cpt_codes"] if "drug" not in x]
    new = c.post(f"/claims/{claim['claim_id']}/correct", headers=h["biller"], json={"reason": "own number", "cpt_codes": lines, "icd10_codes": claim["icd10_codes"], "prior_auth_number": "MINE-1"}).json()
    typed(env, h, pid)
    assert waiting(env, eid)["prior_auth_number"] == "MINE-1"
    with pytest.raises(psycopg.errors.CheckViolation, match="fixed at signing"):
        owner_rows(env, "UPDATE billing_claims SET prior_auth_number = 'x' WHERE claim_id = %s RETURNING 1", new["claim_id"])


# ---------- typing the letter in ----------

def typed(env, h, pid, role="frontdesk", status=201, **more):
    r = env["client"].post(f"/patients/{pid}/approvals", headers=h[role], json={"drug": "Eylea", "eye": "OS", "auth_number": "PA-100", "valid_from": str(D(-10)), "valid_until": str(D(200)), **more})
    assert r.status_code == status, r.text
    return r.json()


def given(env, h, pid, n, drug="aflibercept 2 mg (Eylea)", eye="OS", name="Intravitreal injection"):
    r = env["client"].post(f"/patients/{pid}/treatments", headers=h["technician"], json={"name": name, "eye": eye, "done_on": str(D(-n)), "drug": drug})
    assert r.status_code == 201, r.text
    return r.json()


def waiting(env, eid):
    return owner_rows(env, "SELECT * FROM billing_claims WHERE encounter_id = %s AND superseded_at IS NULL", eid)[0]


def person(env, h, payer="DEMO1", **more):
    return env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Test", "last_name": "Synth" + "".join(random.choices("ghijklmnop", k=20)), "dob": f"19{random.randint(30, 99)}-03-04",
                              **({"insurance_payer_id": payer, "insurance_member_id": "M1"} if payer else {}), **more}).json()["patient_id"]


def page(env, h, pid, role="frontdesk"):
    r = env["client"].get(f"/patients/{pid}/approvals", headers=h[role])
    assert r.status_code == 200, r.text
    return r.json()


def listed(env, h, pid, role="biller"):
    r = env["client"].get("/approvals", headers=h[role])
    assert r.status_code == 200, r.text
    return [x for x in r.json() if x["patient_id"] == pid]


@pytest.mark.parametrize("words, name, code", [("Eylea", "Eylea", None), ("67028 Eylea", "Eylea", "67028"), ("Eylea (CPT 67028)", "Eylea", "67028"), ("SLT", "SLT", "65855"), ("cataract surgery", "cataract surgery", "66984"),
                                               ("66984", "Cataract surgery", "66984"), ("Code 92134", "Code 92134", "92134"), ("J0178 Eylea", "J0178 Eylea", None), ("Laser trabeculoplasty (SLT)", "Laser trabeculoplasty (SLT)", "65855")])
def test_what_the_letter_names(words, name, code):
    assert ap._read_name(words) == (name, code)


def test_what_cannot_be_right_is_refused_by_name(env, h):
    pid = person(env, h)
    assert "before the first day" in typed(env, h, pid, status=422, valid_until=str(D(-20)))["detail"]
    assert "check the years" in typed(env, h, pid, status=422, valid_from="2017-01-01")["detail"]
    typed(env, h, pid, status=422, auth_number="PA~1")                            # would break the claim file
    typed(env, h, pid, status=422, drug="  ")
    typed(env, h, pid, status=422, plan=2)
    assert "no insurer" in typed(env, h, person(env, h, payer=None), status=422)["detail"]
    typed(env, h, pid)
    assert "on file already" in typed(env, h, pid, status=409)["detail"]
    typed(env, h, pid, eye="OD")                                                  # one number for both eyes, in two letters
    two = person(env, h, second_payer_id="DEMO2", second_member_id="M2")
    assert "two insurers" in typed(env, h, two, status=422)["detail"]
    assert typed(env, h, two, plan=2)["payer_id"] == "DEMO2"


def test_the_answer_ends_the_front_desks_waiting(env, h):
    pid = person(env, h)
    with psycopg.connect(env["owner"]) as own:
        for t, eye in (("Eylea, left eye", "OS"), ("Eylea, right eye", "OD"), ("Vabysmo, left eye", "OS")):
            own.execute("INSERT INTO tasks (clinic_id, patient_id, kind, title, eye, role) SELECT clinic_id, patient_id, 'clinical', %s, %s, 'frontdesk' FROM patients WHERE patient_id = %s", (papers.ANSWER + t, eye, pid))
    assert [t["drug"] for t in page(env, h, pid)["awaited"]] == ["Eylea", "Eylea", "Vabysmo"]
    typed(env, h, pid)
    assert [(t["drug"], t["eye"]) for t in page(env, h, pid)["awaited"]] == [("Eylea", "OD"), ("Vabysmo", "OS")]


def test_one_entered_by_mistake_counts_for_nothing(env, h):
    c = env["client"]
    eid, pid, claim = injected(env, h, "aflibercept 2 mg (Eylea)", before=lambda pid: typed(env, h, pid))
    assert claim["prior_auth_number"] == "PA-100"
    [a] = page(env, h, pid)["approvals"]
    assert a["used"] == 1
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'accepted', submitted_at = now() WHERE encounter_id = %s RETURNING 1", eid)
    assert c.post(f"/approvals/{a['auth_id']}/remove", headers=h["frontdesk"], json={"reason": "wrong patient"}).status_code == 200
    assert page(env, h, pid)["approvals"] == [] and not [x for x in c.get(f"/patients/{pid}", headers=h["biller"]).json()["prior_auths"]]
    assert mistaken(env, eid)
    assert c.post(f"/approvals/{a['auth_id']}/remove", headers=h["frontdesk"], json={"reason": "wrong patient"}).status_code == 409


def mistaken(env, eid):
    return owner_rows(env, "SELECT 1 FROM tasks WHERE encounter_id = %s AND status = 'open' AND title LIKE 'This claim has an approval number%%'", eid)


def test_who_may_do_what_and_nobody_elses(env, h):
    c = env["client"]
    pid = person(env, h)
    a = typed(env, h, pid, role="technician", valid_until=str(D(5)))
    for role, ok in (("provider", 403), ("technician", 403), ("frontdesk", 200), ("biller", 200), ("admin", 200)):
        assert c.get("/approvals", headers=h[role]).status_code == ok
        assert c.post(f"/approvals/{a['auth_id']}/asked", headers=h[role], json={}).status_code == ok
        assert page(env, h, pid, role)["approvals"]
    other = login(c, "biller@other.example")
    assert c.get(f"/patients/{pid}/approvals", headers=other).status_code == 404
    assert c.post(f"/approvals/{a['auth_id']}/not-needed", headers=other).status_code == 409
    with psycopg.connect(config.DATABASE_URL) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):      # what the letter says is never rewritten
        conn.execute("UPDATE prior_auths SET auth_number = 'x'")


def test_the_front_desk_hears_of_it_until_somebody_has_done_something(env, h):
    c = env["client"]
    pid = person(env, h)
    a = typed(env, h, pid, valid_until=str(D(12)))
    [x] = listed(env, h, pid, "frontdesk")
    assert (x["for"], x["kind"], x["too_late"]) == ("Eylea, left eye", "ends", False) and x["text"].endswith("in 12 days")
    assert c.post(f"/approvals/{a['auth_id']}/asked", headers=h["frontdesk"], json={"look_again_on": str(D(90))}).status_code == 422
    assert c.post(f"/approvals/{a['auth_id']}/asked", headers=h["frontdesk"], json={}).json()["look_again_on"] == str(D(7))
    assert not listed(env, h, pid) and page(env, h, pid)["approvals"][0]["needs"]                      # off the list for a week, still said on the patient's page
    owner_rows(env, "UPDATE prior_auths SET look_again_on = current_date WHERE auth_id = %s RETURNING 1", a["auth_id"])
    assert listed(env, h, pid)
    typed(env, h, pid, auth_number="PA-200", valid_from=str(D(13)), valid_until=str(D(200)))
    assert not listed(env, h, pid)


def test_not_needed_ends_the_older_ones_too(env, h):
    pid = person(env, h)
    typed(env, h, pid, auth_number="PA-1", valid_from=str(D(-200)), valid_until=str(D(-20)))
    typed(env, h, pid, auth_number="PA-1R", eye="OD", valid_from=str(D(-200)), valid_until=str(D(-20)))
    new = typed(env, h, pid, auth_number="PA-2", valid_until=str(D(3)))
    assert [x["number"] for x in listed(env, h, pid)] == ["PA-1R", "PA-2"]
    assert len(env["client"].post(f"/approvals/{new['auth_id']}/not-needed", headers=h["biller"]).json()["closed"]) == 2
    assert [x["number"] for x in listed(env, h, pid)] == ["PA-1R"]


def test_the_visit_says_it_before_the_needle(env, h):
    c = env["client"]
    pid = person(env, h)
    a = typed(env, h, pid, valid_from=str(D(-200)), valid_until=str(D(-1)))
    typed(env, h, pid, drug="Restasis", eye="OU", auth_number="PA-R", valid_from=str(D(-200)), valid_until=str(D(-1)))      # from the pharmacy: nothing of this visit waits for it
    eid = c.post("/encounters", headers=h["provider"], json={"patient_id": pid}).json()["encounter_id"]
    look = lambda role="technician": c.get(f"/encounters/{eid}", headers=h[role]).json()["context"]["approvals"]      # noqa: E731
    assert [(x["for"], x["kind"]) for x in look()] == [("Eylea, left eye", "ended")] == [(x["for"], x["kind"]) for x in look("provider")]
    c.post(f"/approvals/{a['auth_id']}/asked", headers=h["biller"], json={})
    assert look()[0]["asked_on"] == str(T)                                        # asked is not approved
    typed(env, h, pid, auth_number="PA-2", valid_from=str(T), valid_until=str(D(9)))
    assert look() == [] and [x["number"] for x in listed(env, h, pid)] == ["PA-R", "PA-2"]


# ---------- what is said about one patient ----------

PLAN = [{"payer": "DEMO1", "member": "M1", "holder": None}]


def letter(drug="Eylea", eye="OD", since=-100, until=100, allowed=None, n=1, code=None, payer="DEMO1", **more):
    return {"auth_id": n, "patient_id": 1, "drug": drug, "cpt_code": code, "eye": eye, "auth_number": f"PA-{n}", "valid_from": D(since), "entered": D(since), "valid_until": D(until), "treatments_allowed": allowed, "payer_id": payer, "member_id": "M1",
            "created_at": dt.datetime(2026, 1, 1) + dt.timedelta(days=since, minutes=n), "closed_at": None, "asked_on": None, "look_again_on": None, **more}


def shot(day, drug="aflibercept (Eylea)", eye="OD", code="67028", name="Intravitreal injection"):
    return {"code": code, "name": name, "eye": eye, "drug": drug, "done_on": D(day)}


def say(*letters, shots=(), meds=(), visits=(), plans=PLAN, now=False):
    return [(x["for"], x["kind"]) for x in ap.watch({"approvals": list(letters), "treatments": list(shots), "meds": list(meds), "visits": [D(v) for v in visits], "plans": plans}, T, now)]


EYLEA = "Eylea, right eye"


def test_the_days():
    assert say(letter()) == say(letter(until=30)) == []
    assert say(letter(until=29)) == say(letter(until=0)) == [(EYLEA, "ends")] and say(letter(until=-1)) == [(EYLEA, "ended")]
    assert say(letter(until=-1), letter(n=2, since=0, until=200)) == [] and say(letter(until=5), letter(n=2, since=6, until=200)) == []
    # a hole between the two, and somebody comes in it
    assert say(letter(until=5), letter(n=2, since=20, until=200)) == [] and say(letter(until=5), letter(n=2, since=20, until=200), visits=[10]) == [(EYLEA, "begins")]
    assert say(letter(until=-1), now=True) and not say(letter(until=0), now=True)


def test_how_many():
    assert say(letter(allowed=3), shots=[shot(-50)]) == [] and say(letter(allowed=3), shots=[shot(-50), shot(-20)]) == [(EYLEA, "one left")]
    assert say(letter(allowed=3), shots=[shot(-50), shot(-20)], now=True) == [] and say(letter(allowed=3), shots=[shot(-50), shot(-20), shot(-1)], now=True) == [(EYLEA, "used up")]
    assert say(letter(allowed=2), shots=[shot(-150), shot(-120)]) == []                                   # before it began
    assert say(letter(allowed=3), shots=[shot(-50), shot(-20, eye="OS")]) == [] and say(letter(allowed=3), shots=[shot(-50), shot(-20, "faricimab (Vabysmo)")]) == []
    assert say(letter(allowed=3), shots=[shot(-50), shot(-20, None)]) == [(EYLEA, "one left")]            # it may have been this one: said early rather than late
    assert say(letter(allowed=1)) == [] and say(letter(allowed=1), shots=[shot(-5)]) == [(EYLEA, "used up")]
    assert say(letter(allowed=2, eye="OU"), shots=[shot(-5), shot(-5, eye="OS")]) == [("Eylea, both eyes", "used up")]


def test_the_insurer():
    assert say(letter(payer="OLD")) == [(EYLEA, "insurer")] and say(letter(payer=None)) == [] and say(letter(payer="OLD"), plans=[]) == []
    assert say(letter(payer="OLD"), letter(n=2)) == [] and say(letter(payer="demo1 ")) == []


def test_one_is_replaced_only_by_one_for_the_same():
    old = letter(until=-3)
    assert say(old, letter(n=2, drug="Vabysmo")) == say(old, letter(n=2, eye="OS")) == [(EYLEA, "ended")]
    assert say(old, letter(n=2, eye="OU")) == say(old, letter(n=2, eye=None)) == say(old, letter(n=2, drug="aflibercept")) == []
    assert say(letter(until=-3, eye="OU"), letter(n=2, eye="OS")) == [(EYLEA, "ended")]                    # the other eye is still open
    assert say(old, letter(n=2, drug="Eylea HD")) == [(EYLEA, "ended")]
    assert say(old, letter(n=2, until=-1)) == [(EYLEA, "ended")]                                           # one row, not two


def test_what_is_surely_over_is_silent():
    laser = letter("Laser trabeculoplasty (SLT)", code="65855", until=3)
    assert say(laser) and not say(laser, shots=[shot(-5, None, code="65855", name="Laser trabeculoplasty (SLT)")]) and say(laser, shots=[shot(-5, None, eye="OS", code="65855")])
    assert not say(letter(until=-91)) and say(letter(until=-91), shots=[shot(-92)]) and say(letter(until=-90))
    vab = "faricimab (Vabysmo)"
    assert say(letter(until=-3), shots=[shot(-40), shot(-10, vab)]) and not say(letter(until=-3), shots=[shot(-70), shot(-40, vab), shot(-10, vab)])
    assert say(letter(until=-3), shots=[shot(-40, vab), shot(-10, vab)])                                   # approved and not begun: that is why it was asked for
    assert say(letter(until=-3), shots=[shot(-70, vab), shot(-40, vab), shot(-10)])
    drop, line = letter("Restasis", until=3), {"name": "Restasis 0.05%", "eye": "OU", "status": "stopped"}
    assert say(drop) and not say(drop, meds=[line]) and say(drop, meds=[line, {**line, "status": "active"}])
    assert not say(letter(until=3, closed_at=dt.datetime(2026, 1, 1)))


def test_a_name_nobody_can_read_is_watched_by_its_last_day():
    assert say(letter("Wibblemab", until=3)) == [("Wibblemab, right eye", "ends")] and say(letter("Wibblemab", allowed=2), shots=[shot(-3), shot(-2)]) == []
    assert say(letter("Wibblemab", until=3), letter("wibblemab", n=2)) == []


def test_random_charts_against_a_second_account():
    """Per drug and eye, day by day, written without looking at watch(): is there a letter that holds on every day that matters, and if not, does a row say so?"""
    rnd, names = random.Random(int(os.environ.get("SEED", 6))), {"Eylea": "aflibercept (Eylea)", "Vabysmo": "faricimab (Vabysmo)"}
    warned = 0
    for _ in range(4000):
        letters = [letter(rnd.choice([*names]), rnd.choice(["OD", "OS", "OU"]), a := rnd.randint(-150, 20), max(a, rnd.randint(-80, 150)), rnd.choice([None, None, 1, 2, 3, 5]), n, payer=rnd.choice(["DEMO1"] * 5 + ["OLD"])) for n in range(rnd.randint(1, 5))]
        shots = [shot(-rnd.randint(0, 150), rnd.choice([*names.values()]), rnd.choice(["OD", "OS"])) for _ in range(rnd.randint(0, 6))]
        visits, now = [rnd.randint(0, 60) for _ in range(rnd.randint(0, 2))], rnd.random() < .3
        found = say(*letters, shots=shots, visits=visits, now=now)
        for drug, full in names.items():
            for eye, words in (("OD", "right eye"), ("OS", "left eye")):
                mine = [x for x in letters if x["drug"] == drug and x["eye"] in (eye, "OU")]

                def left(x):
                    n = sum(s["drug"] == full and x["valid_from"] <= s["done_on"] <= x["valid_until"] and x["eye"] in ("OU", s["eye"]) for s in shots)
                    return 99 if x["treatments_allowed"] is None else x["treatments_allowed"] - n
                enough = lambda x: x["payer_id"] == "DEMO1" and (left(x) >= 1 if now or x["treatments_allowed"] == 1 else left(x) >= 2)      # noqa: E731
                matter = [T] if now else [D(v) for v in visits if v <= 30]                    # on the day of a visit one that is left will do
                fine = all(any(x["payer_id"] == "DEMO1" and left(x) >= 1 and x["valid_from"] <= day <= x["valid_until"] for x in mine) for day in matter) and (now or any(enough(x) and x["valid_until"] >= D(30) for x in mine))
                here = sorted(s["done_on"] for s in shots if s["drug"] == full and s["eye"] == eye)
                other = [s for s in shots if s["drug"] != full and s["eye"] == eye and here and s["done_on"] > here[-1]]
                says = any(f[0].startswith(drug + ",") and (words in f[0] or "both eyes" in f[0]) for f in found)
                if not mine or fine:
                    # a row for both eyes may name this one only if it is a letter's own words: never when nothing is wrong with this eye
                    assert not says, (drug, eye, letters, shots, visits, found)
                elif len(other) < 2:
                    assert says, (drug, eye, letters, shots, visits, found)
                    warned += 1
    assert warned > 1500


# ---------- what the separate reviewer found ----------

HD, VAB = "aflibercept 8 mg (Eylea HD)", "faricimab (Vabysmo)"


@pytest.mark.parametrize("words, was_given, holds", [
    *((w, "aflibercept 2 mg (Eylea)", "yes") for w in ("Eylea x 6", "Eylea PFS", "Eylea OS", "Eylea (aflibercept) Injection, for Intravitreal Use", "Aflibercept J0178", "Eylea 67028 LT", "Eylea 61755-005-02", "aflibercept Eylea")),
    ("Eylea HD 8mg/0.07ml", HD, "yes"), ("aflibercept HD", HD, "yes"), ("J0177 Eylea HD", HD, "yes"), ("aflibercept 2 mg", HD, "no"), ("Eylea PFS", HD, "no"), ("aflibercept", HD, "maybe"), ("Eylea HD", "aflibercept (Eylea)", "no"),
    ("Pavblu", "aflibercept 2 mg (Eylea)", "no"), ("aflibercept", "aflibercept (Pavblu)", "yes"), ("Vabysmo faricimab-svoa", VAB, "yes"), ("dexamethasone", "dexamethasone implant (Ozurdex)", "no"), ("Eylea and Vabysmo", VAB, "no")])
def test_a_letter_names_the_drug_in_its_own_words(words, was_given, holds):
    name, code = ap._read_name(words)
    assert ap.fits({"drug": name, "cpt_code": code, "eye": "OS"}, {"code": "67028", "name": "Intravitreal injection", "eye": "OS", "drug": was_given}) == holds


def test_a_strength_nobody_named_is_asked_about(env, h):
    _, _, claim = injected(env, h, HD, before=lambda pid: typed(env, h, pid, drug="aflibercept"))
    assert claim["prior_auth_number"] is None and claim["clearinghouse_status"] == "review" and "which strength" in noted(claim)[0]


class _Rows(list):
    fetchall = lambda self: self      # noqa: E731
    fetchone = lambda self: self[0]      # noqa: E731


def number(letters, shots, *lines, dos=0, second=None, keep=None):
    """for_claim without a database: lines are (code, modifier)."""
    chart = dict.fromkeys(ap.insured.FIELDS) | {"insurance_payer_id": "DEMO1", "insurance_member_id": "M1"} | ({"second_payer_id": second, "second_member_id": "M2"} if second else {})

    class Conn:
        def execute(self, q, args=()):
            return _Rows([] if "FROM approval_requests" in q else sorted(letters, key=lambda x: x["created_at"], reverse=True) if "FROM prior_auths" in q else [{**s, "encounter_id": "E" if s["done_on"] == D(dos) else None} for s in shots if s["done_on"] <= args[1]] if "FROM treatments" in q else [chart])
    n, why = ap.for_claim(Conn(), 1, D(dos), [{"code": c, "modifiers": [m] if m else []} for c, m in lines], "E", keep=keep)
    return n, why or ""


def test_every_injection_of_the_visit_is_looked_at():
    ended = letter("Vabysmo", "OS", n=2, since=-300, until=-2)
    n, why = number([letter(), ended], [shot(0), shot(0, VAB, "OS")], ("67028", "RT"), ("67028", "LT"))
    assert n == "PA-1" and "Vabysmo, left eye ended" in why
    both = [shot(0), shot(0, eye="OS")]
    assert number([letter(eye="OU")], both, ("67028", "50")) == ("PA-1", "")
    n, why = number([letter(), letter(eye="OS", n=2)], both, ("67028", "50"))
    assert n is None and "PA-1" in why and "PA-2" in why and "one number" in why
    assert "left eye ended" in number([letter(), letter(eye="OS", n=2, until=-2)], both, ("67028", "50"))[1]
    assert "right eye only" in number([letter()], both, ("67028", "50"))[1]


def test_the_number_of_the_day_stays():
    """What was given after this visit used up nothing, and a renewal does not take the place of the number the claim has."""
    old, new = letter(allowed=2, since=-100), letter(n=2, since=-45, until=300)
    shots = [shot(-70), shot(-40), shot(-20), shot(-5)]
    assert number([old, new], shots, ("67028", "RT"), dos=-40, keep="PA-1") == ("PA-1", "")
    assert number([old], shots, ("67028", "RT"), dos=-40) == ("PA-1", "") and "3 are counted" in number([old], shots, ("67028", "RT"), dos=-20)[1]


def test_the_second_insurers_letter_holds_nothing_of_the_first():
    assert number([letter(payer="DEMO2")], [shot(0)], ("67028", "RT"), second="DEMO2") == (None, "")
    assert "was given by DEMO2" in number([letter(payer="DEMO2")], [shot(0)], ("67028", "RT"))[1]


def test_a_complex_cataract_is_the_same_operation():
    cataract, done = letter("Cataract surgery", code="66984", until=20), shot(-10, None, code="66982", name="Cataract surgery, complex")
    assert say(cataract) and not say(cataract, shots=[done])
    n, why = number([cataract], [{**done, "done_on": T}], ("66982", "RT"))
    assert n is None and "code 66984" in why and "66982" in why


def test_drugs_given_side_by_side_replace_nothing():
    syf, oz = "pegcetacoplan (Syfovre)", "dexamethasone implant (Ozurdex)"
    assert say(letter("Syfovre", until=3), shots=[shot(-60, syf), shot(-45), shot(-15)]) and say(letter("Ozurdex", until=3), shots=[shot(-90, oz), shot(-60), shot(-30)])
    assert not say(letter("Syfovre", until=3), shots=[shot(-90, syf), shot(-45, "avacincaptad pegol (Izervay)"), shot(-15, "avacincaptad pegol (Izervay)")])


def test_a_letter_that_names_only_the_injection_is_watched():
    bare = {"drug": "Intravitreal injection", "code": "67028"}
    assert say(letter(**bare, until=3), shots=[shot(-60), shot(-30)]) and say(letter(**bare, allowed=2), shots=[shot(-60), shot(-30)])[0][1] == "used up"
    assert not say(letter(until=-2), letter(None, code="67028", n=2), shots=[shot(-30)])                   # it does for the one that named the drug


def test_rows_nobody_needs():
    assert not say(letter("Durysta", allowed=1), shots=[shot(-20, "bimatoprost implant (Durysta)", code="66030", name="Implant")])
    assert not say(letter(eye=None, until=3), shots=[shot(-90), shot(-60, VAB), shot(-30, VAB)])          # a letter without an eye, the drug replaced
    # one left until the 20th day, the next letter from the 21st: a visit on the 10th is covered
    assert not say(letter(allowed=2, until=20), letter(n=2, since=21, until=200), shots=[shot(-50)], visits=[10])
    assert say(letter("SLT", eye="OU", code="65855", until=3), shots=[shot(-5, None, code="65855", name="Laser trabeculoplasty (SLT)")]) == [("SLT, left eye", "ends")]


def test_the_drug_comes_late_and_the_reason_stands_on_the_claim(env, h):
    """Signed without the drug: nobody could know that its approval had ended. Filled in, the claim says so, and an old screen cannot approve over it."""
    c = env["client"]
    eid, pid, claim = injected(env, h, None, before=lambda pid: typed(env, h, pid, valid_from=str(D(-200)), valid_until=str(D(-14))))
    assert not noted(claim)
    seen = c.get(f"/claims/{claim['claim_id']}", headers=h["biller"]).json()["state"]
    [t] = owner_rows(env, "SELECT treatment_id FROM treatments WHERE encounter_id = %s", eid)
    c.post(f"/treatments/{t['treatment_id']}/fill", headers=h["technician"], json={"drug": "aflibercept 2 mg (Eylea)"})
    r = c.post(f"/claims/{claim['claim_id']}/approve", headers=h["biller"], json={"state": seen})
    assert r.status_code == 409 and "ended" in noted(waiting(env, eid))[0]


def lasered(env, h, before=lambda pid: None):
    """A laser needs no answer about a drug, so its claim can go at once."""
    c = env["client"]
    eid, pid, _, body = new_visit(c, h, "Posterior capsule opacity OS. YAG capsulotomy OS done today without complication. Assessment: posterior capsule opacification OS. Plan: return 6 weeks.")
    before(pid)
    body["billing"] |= {"icd10_codes": [{"code": "H26.492", "description": "Other secondary cataract, left eye", "eye": "OS"}], "procedures": [{"code": "66821", "description": "YAG capsulotomy", "modifiers": ["LT"]}]}
    r = sign(c, h, eid, body)
    if r.status_code != 200:
        r = sign(c, h, eid, {**body, "acknowledged": [i["id"] for i in r.json()["detail"]["items"]]})
    assert r.status_code == 200, r.text
    return eid, pid, r.json()["claim"]


YAG = {"drug": "YAG capsulotomy"}


def test_it_says_so_and_does_not_forbid(env, h):
    """The biller read it and approves: the insurer may ask for none any more."""
    c = env["client"]
    _, _, claim = lasered(env, h, lambda pid: typed(env, h, pid, **YAG, valid_from=str(D(-200)), valid_until=str(D(-14))))
    shown = next(x for x in c.get("/claims", headers=h["biller"]).json() if x["claim_id"] == claim["claim_id"])
    assert shown["clearinghouse_status"] == "review" and noted(shown)
    r = c.post(f"/claims/{claim['claim_id']}/approve", headers=h["biller"], json={"state": shown["state"]})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("what, words", [("removed", "taken off the chart as a mistake"), ("insurer", "another insurer")])
def test_a_number_that_has_gone_is_not_sent(env, h, tmp_path, what, words):
    """Ready to go, and before the worker sends it the letter was taken off, or the patient's insurer changed."""
    c, a = env["client"], {}
    eid, pid, claim = lasered(env, h, lambda pid: a.update(typed(env, h, pid, **YAG, auth_number=f"YAG-{what}")))
    assert claim["prior_auth_number"] == f"YAG-{what}"
    if claim["clearinghouse_status"] == "review":
        assert c.post(f"/claims/{claim['claim_id']}/approve", headers=h["biller"], json={}).status_code == 200
    if what == "removed":
        c.post(f"/approvals/{a['auth_id']}/remove", headers=h["frontdesk"], json={"reason": "wrong patient"})
    else:
        insure(env, h, pid, "OTHER-PLAN", "X1")
    assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path)) == "review"
    assert words in waiting(env, eid)["status_detail"]
    assert owner_rows(env, "SELECT 1 FROM tasks WHERE encounter_id = %s AND title = 'Claim not sent: its approval number'", eid)
    # the biller presses Approve: first the claim says what has changed, then it goes without the number
    press = lambda: c.post(f"/claims/{claim['claim_id']}/approve", headers=h["biller"], json={"state": c.get(f"/claims/{claim['claim_id']}", headers=h["biller"]).json()["state"]})      # noqa: E731
    r = press()
    assert r.status_code == 409 and ("was given by DEMO1" if what == "insurer" else "no approval number any more") in r.json()["detail"]
    r = press()
    assert r.status_code == 200 and waiting(env, eid)["prior_auth_number"] is None, r.text
    assert worker.process(claim["clinic_id"], claim["claim_id"], CountingHouse(tmp_path)) == "accepted"


def test_the_same_number_on_another_letter(env, h):
    """One number for both eyes in two letters: taking one off matters only to the claims it was for."""
    c = env["client"]
    def before(pid):
        typed(env, h, pid, eye="OD"), typed(env, h, pid)
    eid, pid, claim = injected(env, h, "aflibercept 2 mg (Eylea)", before=before)
    owner_rows(env, "UPDATE billing_claims SET clearinghouse_status = 'accepted', submitted_at = now() WHERE encounter_id = %s RETURNING 1", eid)
    ids = {a["eye"]: a["auth_id"] for a in page(env, h, pid)["approvals"]}
    c.post(f"/approvals/{ids['OD']}/remove", headers=h["frontdesk"], json={"reason": "never given"})
    assert not mistaken(env, eid)
    typed(env, h, pid, eye="OD")
    c.post(f"/approvals/{ids['OS']}/remove", headers=h["frontdesk"], json={"reason": "right eye only"})
    assert mistaken(env, eid)


def test_a_letter_of_a_laser_and_two_letters_for_two_eyes_end_the_waiting(env, h):
    pid = person(env, h)
    with psycopg.connect(env["owner"]) as own:
        for t, eye in (("Laser trabeculoplasty (SLT), left eye", "OS"), ("Eylea, both eyes", "OU")):
            own.execute("INSERT INTO tasks (clinic_id, patient_id, kind, title, eye, role) SELECT clinic_id, patient_id, 'clinical', %s, %s, 'frontdesk' FROM patients WHERE patient_id = %s", (papers.ANSWER + t, eye, pid))
    typed(env, h, pid, drug="SLT")
    assert [t["drug"] for t in page(env, h, pid)["awaited"]] == ["Eylea"]
    typed(env, h, pid)
    assert page(env, h, pid)["awaited"]
    typed(env, h, pid, eye="OD")
    assert not page(env, h, pid)["awaited"]


def test_the_insurer_changed_while_the_form_was_open(env, h):
    pid = person(env, h)
    assert typed(env, h, pid, payer="DEMO1", plan=1)["payer_id"] == "DEMO1"
    insure(env, h, pid, "OTHER-PLAN", "X1")
    assert "OTHER-PLAN now, not DEMO1" in typed(env, h, pid, status=409, payer="DEMO1", plan=1, auth_number="PA-2")["detail"]


def test_not_needed_is_no_answer_to_a_gap(env, h):
    pid = person(env, h)
    a = typed(env, h, pid, valid_from=str(D(20)))
    r = env["client"].post(f"/approvals/{a['auth_id']}/not-needed", headers=h["biller"])
    assert r.status_code == 409 and "begins only on" in r.json()["detail"]


def test_a_number_taken_off_one_patient_may_be_used_for_the_right_one(env, h):
    c = env["client"]
    a = typed(env, h, person(env, h), auth_number="PA-777")
    c.post(f"/approvals/{a['auth_id']}/remove", headers=h["frontdesk"], json={"reason": "wrong patient"})
    _, _, claim = lasered(env, h)
    new = c.post(f"/claims/{claim['claim_id']}/correct", headers=h["biller"], json={"reason": "number", "cpt_codes": [{k: v for k, v in x.items() if k != "charge"} for x in claim["cpt_codes"]], "icd10_codes": claim["icd10_codes"],
                                                                                  "prior_auth_number": "PA-777"}).json()
    r = c.post(f"/claims/{new['claim_id']}/approve", headers=h["biller"], json={})
    assert r.status_code == 200, r.text


def test_a_clinic_full_of_them_is_quick(env, h):
    with psycopg.connect(env["owner"]) as own:
        own.execute("WITH c AS (SELECT clinic_id FROM users WHERE email = 'biller@demo.example'), p AS (INSERT INTO patients (clinic_id, first_name, last_name, dob, insurance_payer_id, insurance_member_id) "
                    "SELECT clinic_id, 'Many', 'Quickly' || g, date '1920-01-01' + g, 'DEMO1', 'M' || g FROM c, generate_series(1, 2000) g RETURNING clinic_id, patient_id), "
                    "t AS (INSERT INTO treatments (clinic_id, patient_id, name, eye, drug, done_on, source, recorded_by) SELECT clinic_id, patient_id, 'Intravitreal injection', 'OD', 'aflibercept (Eylea)', current_date - 30 * g, 'admin', "
                    "(SELECT user_id FROM users WHERE email = 'admin@demo.example') FROM p, generate_series(1, 8) g) "
                    "INSERT INTO prior_auths (clinic_id, patient_id, drug, eye, status, auth_number, valid_from, valid_until, payer_id) SELECT clinic_id, patient_id, 'Eylea', 'OD', 'approved', 'Q' || g, current_date - 200, current_date + 5 + g * 100, 'DEMO1' FROM p, generate_series(0, 1) g")
    t = time.monotonic()
    assert env["client"].get("/approvals", headers=h["biller"]).status_code == 200
    assert time.monotonic() - t < 3
