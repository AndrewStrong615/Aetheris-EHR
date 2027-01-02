"""Medicare's quality measures (app/quality.py): random clinics in which the outcome of every case is chosen first and the chart is written to fit it, against what the page is told; wordings that must
never count as done; and a visit signed the ordinary way. CLINICS=n and SEED=n run others. Synthetic patients, real PostgreSQL."""
import collections
import datetime as dt
import json
import os
import pathlib
import random
import uuid

import psycopg
import pytest
from psycopg.types.json import Jsonb

from app import db, quality
from tests.test_integrity import h, new_visit, owner_rows  # noqa: F401
from tests.review_util import sign_confirming
from tests.test_phase1 import env, pytestmark  # noqa: F401

D = dt.date
PLANS = {"met": ["Return in 3 months for an IOP check.", "Recheck pressure in 6 weeks.", "See back in 4 months with visual field."],
         "look": ["Continue latanoprost.", "Return in 3 months.", "Recheck the pressure at some point.", "Declined a pressure check in 3 months.", "No visual field for 6 months.", "Check blood pressure in 2 weeks.", "If the pressure is up, return in 2 weeks.", ""]}
NERVE = {"met": ["0.6 cup, intact rim", "C/D 0.75, inferior notch", "cup to disc 0.4, pink and sharp"], "not": ["", "0.7", "pink, sharp margins"], "look": ["no view", "see photo", "not seen, 0.5 flat"]}
RETINA = {True: ["flat and dry", "attached", "few microaneurysms"], False: ["", "no view", "not examined", "patient declined dilation"]}


class Clinic:
    """Rows of one clinic, and `truth`: measure -> Counter of (patient, group)."""
    def __init__(self, r, today, year, cid, me):
        self.r, self.today, self.year, self.cid, self.me, self.rows, self.truth, self.doctor = r, today, year, cid, me, collections.defaultdict(list), {m: collections.Counter() for m in quality.MEASURES}, me
        self.seen = []      # (patient, day, was the list gone through at this visit, doubt about its place) of every signed visit of the year

    def day(self, a=(1, 1), b=(12, 31), year=None):
        first, last = D(year or self.year, *a), min(D(year or self.year, *b), self.today)
        return first + dt.timedelta(days=self.r.randrange((last - first).days + 1)) if last >= first else None

    def patient(self, born=None):
        p = uuid.uuid4()
        self.rows["patients"].append(dict(patient_id=p, clinic_id=self.cid, first_name="Ann", last_name=f"Gray{len(self.rows['patients'])}", dob=born or D(self.r.randrange(1955, 1995), 5, 5)))
        return p

    def visit(self, p, on, codes=(), status="signed", corrected=False, plan="", follow_up="", orders=(), code="92014", asked=None, adult=True, **boxes):
        e, at = uuid.uuid4(), dt.datetime.combine(on, dt.time(12), dt.UTC)
        self.rows["encounters"].append(dict(encounter_id=e, clinic_id=self.cid, patient_id=p, provider_id=self.doctor, date_of_service=on, status=status, created_at=at, signed_at=at if status == "signed" else None,
                                            **(dict(cancelled_at=at, cancelled_by=self.me, cancel_reason="by mistake") if status == "cancelled" else {})))
        self.rows["clinical_findings"].append(dict(encounter_id=e, clinic_id=self.cid, plan_text=plan or None, **{k: v if v != "" else None for k, v in boxes.items()}))
        dx = [dict(code=c, description=f"about {c}", eye="NA") for c in codes]
        if status == "signed":
            self.rows["notes"].append(dict(clinic_id=self.cid, encounter_id=e, version=1, kind="signed", created_by=self.me, content=Jsonb({"billing": {"icd10_codes": dx, "visit_code": {"code": code}}, "follow_up": follow_up, "orders": [{"kind": "test", "title": t, "eye": "OU"} for t in orders]})))
            if corrected:
                self.rows["notes"].append(dict(clinic_id=self.cid, encounter_id=e, version=2, kind="amendment", created_by=self.me, created_at=at + dt.timedelta(hours=1), content=Jsonb({"text": "It was the other eye."})))
            if self.r.random() < .5:      # the claim's codes are the newest ones
                self.rows["billing_claims"].append(dict(clinic_id=self.cid, encounter_id=e, total_charges=1, cpt_codes=Jsonb([{"code": code}]), icd10_codes=Jsonb(dx), clearinghouse_status="submitted"))
            asked = self.r.random() < .6 if asked is None else asked
            if asked:
                self.rows["chart_reviews"].append(dict(clinic_id=self.cid, patient_id=p, list="medications", none=False, reviewed_by=self.me, reviewed_at=at))
            if on.year == self.year:
                self.seen.append((p, on, asked, not adult or not quality.VISIT.fullmatch(code)))
        return e

    def noise(self, p, codes, **good):
        """What must never count: a perfect visit that was cancelled or never signed, and one of two years ago."""
        if on := self.day():
            self.visit(p, on, codes, status=self.r.choice(["cancelled", "queued"]), **good)
        self.visit(p, self.day(year=self.year - 2), codes, **good)

    def glaucoma(self):
        r = self.r
        days = sorted({self.day() for _ in range(r.randrange(1, 4))})
        eye = r.choice(["1", "2", "3"])
        stage = r.choice("01234")      # 0: nobody said how severe it is, and then it may not count
        mine, code = {"1": ["od"], "2": ["os"], "3": ["od", "os"]}[eye], r.choice(["H40.11", "H40.12"]) + eye + stage
        place = (lambda g: "out" if g == "met" else "look") if stage == "0" else str
        p, want, plan, measured = self.patient(), r.choice(["met", "not", "look"]), r.choice(["met", "look"]), r.random() < .85
        good = {f"optic_nerve_{e}": "0.5 cup, healthy rim" for e in ("od", "os")} | {"iop_od": 15, "iop_os": 15, "plan": "Return in 3 months for an IOP check."}
        for k, on in enumerate(days):
            last = k == len(days) - 1
            box = {f"optic_nerve_{e}": r.choice(NERVE["met"]) if e not in mine else r.choice(NERVE[want]) if last else "" for e in ("od", "os")}      # the healthy eye says nothing about the sick one
            self.visit(p, on, [code], plan=r.choice(PLANS[plan] if last else PLANS["met"] + PLANS["look"]), **box, **({f"iop_{e}": r.randrange(10, 30) for e in mine} if measured else {f"iop_{e}": 15 for e in ("od", "os") if e not in mine}))
        if r.random() < .5:
            self.visit(p, self.day(year=self.year - 1), [code], **good)
            self.noise(p, [code], **good)
        self.truth["012"][p, place(want)] += 1
        self.truth["141"][p, place("not" if not measured else plan)] += 1

    def diabetes(self):
        r, kind = self.r, self.r.choice(["this year", "corrected", "photo", "year before", "drops", "none", "none", "old", "young"])
        sick = r.random() < .5
        code = r.choice(["E11.3291", "E10.3513"]) if sick else r.choice(["E11.9", "E10.9", "E13.9"])
        p, on, old = self.patient(D(self.year - 76, 12, 30) if kind == "old" else D(self.year - 17, 6, 6) if kind == "young" else None), self.day(), self.day(year=self.year - 1)
        adult, looked = kind != "young", kind in ("this year", "old", "young")
        e = self.visit(p, on, [code], corrected=kind == "corrected", adult=adult, macula_od=r.choice(RETINA[looked or kind == "corrected"]), **({"dilation_time": dt.datetime.combine(on, dt.time(11), dt.UTC)} if kind == "drops" else {}))
        if kind == "year before":
            self.visit(p, old, ["E11.9"], periphery_os="attached", adult=adult)
        if kind == "photo":
            self.rows["imaging_studies"].append(dict(study_id=(s := uuid.uuid4()), clinic_id=self.cid, patient_id=p, kind="fundus_photo", eye="OU", study_at=dt.datetime.combine(on, dt.time(10), dt.UTC), interpretation="Flat.", reviewed_by=self.me, reviewed_at=dt.datetime.combine(on, dt.time(13), dt.UTC), image_revision=1, read_revision=1))
            self.rows["imaging_instances"].append(dict(study_id=s, clinic_id=self.cid, format="jpeg", content_type="image/jpeg", size_bytes=1, sha256="0" * 64, laterality="OU", laterality_source="uploader", identity_check="not_in_file", created_by=self.me, object_key=s.hex, status="stored"))
        self.noise(p, [code], macula_od="flat and dry")
        if kind not in ("old", "young"):
            self.truth["117"][p, {"this year": "met", "corrected": "look", "photo": "met", "year before": "not" if sick else "met", "drops": "look", "none": "not"}[kind]] += 1
        if sick and adult:
            if not (looked or kind == "corrected"):
                self.truth["019"][p, "out"] += 1
            else:
                mail, late = r.choice(["primary care", "referring", "unsent", "nobody"]), r.random() < .5      # late: sent after the note was corrected, or before
                if mail != "nobody":
                    gone = dict(sent_at=dt.datetime.combine(on, dt.time(15 if late else 12, 30), dt.UTC), sent_by=self.me, how="faxed", content=Jsonb({}), to_name="Dr. Vale") if mail != "unsent" else {}
                    self.rows["letters"].append(dict(clinic_id=self.cid, patient_id=p, encounter_id=e, task_id=uuid.uuid4(), recipient="primary care" if mail == "unsent" else mail, label=mail, created_at=dt.datetime.combine(on, dt.time(12, 5), dt.UTC), **gone))
                self.truth["019"][p, {"primary care": "look" if kind == "corrected" and not late else "met", "referring": "look"}.get(mail, "not")] += 1

    def cataract(self):
        r, eye = self.r, self.r.choice(["OD", "OS"])
        e, other, on = eye.lower(), {"OD": "os", "OS": "od"}[eye], self.day((1, 1), (9, 30))
        p, late = self.patient(), on + dt.timedelta(days=91)
        sight, aim, place = r.choice(["met", "met", "not", "none", "look"]), r.choice(["met", "not", "none", "no plan"]), r.choice(["ours", "ours", "ours", "complex", "by hand", "sick", "autumn"])
        if place == "autumn":      # October and later: the 90 days would reach into the next year
            on = self.day((10, 1), (12, 31)) or on
            place = "ours" if on.month < 10 else place
        code, name = {"complex": ("66982", "Complex cataract surgery"), "by hand": (None, "Cataract surgery")}.get(place, ("66984", "Cataract surgery with lens"))
        op = self.visit(p, on, ["H25.11"], code="66984") if place != "by hand" else None
        self.rows["treatments"].append(dict(clinic_id=self.cid, patient_id=p, encounter_id=op, code=code, name=name, eye=eye, done_on=on, source="signed visit" if op else "typed in", recorded_by=self.me))
        if place == "sick":
            self.rows["problems"].append(dict(clinic_id=self.cid, patient_id=p, code="H35.3211", description="Wet macular degeneration", eye=eye, status="active", recorded_at=dt.datetime.combine(on, dt.time(1), dt.UTC)))
        if aim != "no plan":
            self.rows["lens_plans"].append(dict(clinic_id=self.cid, patient_id=p, eye=eye, model="AB12", power=21, target=-.25, set_by=self.me, set_at=dt.datetime.combine(on - dt.timedelta(days=5), dt.time(9), dt.UTC)))
        seen = on + dt.timedelta(days=r.choice([1, 30, 90]))
        box = {f"va_cc_{e}": {"met": r.choice(["20/20", "20/25 -2", "20/40"]), "not": r.choice(["20/50", "20/200", "CF 3 FT", "HM"]), "none": "", "look": "20/40 -2"}[sight],
               f"refraction_{e}": {"met": r.choice(["-0.25 sphere", "-1.00 -0.50 x 090", "+0.75 sphere"]), "not": r.choice(["-1.50 sphere", "-1.25 -0.50 x 180", "+1.00 sphere"])}.get(aim, ""), f"va_cc_{other}": "20/20", f"refraction_{other}": "-0.25 sphere"}
        if seen <= self.today:
            self.visit(p, seen, ["H25.12"], **box)
        else:
            sight, aim = "none", "no plan" if aim == "no plan" else "none"
        if late <= self.today:      # one day too late, and perfect
            self.visit(p, late, ["H25.12"], **{f"va_cc_{e}": "20/20", f"refraction_{e}": "-0.25 sphere"})
        if place == "autumn":
            return
        left = self.today <= on + dt.timedelta(days=90)
        for m, g in (("191", {"none": "not"}.get(sight, sight)), ("389", {"none": "not", "no plan": "look"}.get(aim, aim))):
            g = "time" if left and g == "not" or left and m == "191" and g == "look" else g
            if place != "ours":
                g = "out" if g in ("met", "time") else "look"
            self.truth[m][p, g] += 1

    def referral(self):
        r, p = self.r, self.patient()
        self.visit(p, self.day())
        first = self.day()
        for k in range(r.choice([1, 2])):
            on = first if not k else min(self.today, first + dt.timedelta(days=r.randrange(1, 30)))
            s, how, back = r.choice(["open", "done", "cancelled"]), "", on + dt.timedelta(days=r.choice([0, 20, 80]))
            s = "open" if back > self.today else s
            self.rows["tasks"].append(dict(task_id=uuid.uuid4(), clinic_id=self.cid, patient_id=p, kind="referral", title="Refer to cornea", eye="OD", role="frontdesk", status=s, created_at=dt.datetime.combine(on, dt.time(9, k), dt.UTC),
                                           done_at=dt.datetime.combine(back, dt.time(9), dt.UTC) if s != "open" else None, resolution=(how := r.choice(["Her report is back.", "Went there", "No report, she never went"])) if s != "open" else None))
            if not k and on <= D(self.year, 10, 31):
                self.truth["374"][p, {"open": "not", "cancelled": "look", "done": ("met" if "back" in how else "look") if back.year == self.year else "not"}[s]] += 1

    def finish(self):
        """The list belongs to the day: gone through at one of two visits of a day, it counts for both."""
        for p, on, _, doubt in self.seen:
            asked = any(a for q, day, a, _ in self.seen if (q, day) == (p, on))
            self.truth["130"][p, ("out" if asked else "look") if doubt else "met" if asked else "not"] += 1


def insert(env, rows):  # noqa: F811
    with psycopg.connect(env["owner"]) as c:
        c.execute("SET session_replication_role = replica")
        for t in rows:
            for row in rows[t]:
                c.execute(f"INSERT INTO {t} ({', '.join(row)}) VALUES ({', '.join('%s' for _ in row)})", list(row.values()))


def wipe(env):  # noqa: F811
    with psycopg.connect(env["owner"]) as c:
        c.execute("SET session_replication_role = replica")
        for t in ("encounters", "clinical_findings", "notes", "billing_claims", "chart_reviews", "imaging_studies", "imaging_instances", "letters", "treatments", "problems", "lens_plans", "tasks", "patients"):
            c.execute(f"DELETE FROM {t}")


def told(c, admin, m, year):
    """The rows of every group of one measure, as Counter; and that the numbers are those of the rows."""
    n = next(x for x in c.get(f"/reports/quality?year={year}", headers=admin).json()["measures"] if x["id"] == m)
    got = {g: c.get(f"/reports/quality/rows?measure={m}&group={g}&year={year}", headers=admin).json() for g in quality.GROUPS}
    assert {g: len(rows) for g, rows in got.items()} == {g: n[g] for g in quality.GROUPS} and n["of"] == n["met"] + n["not"] + n["look"]
    return collections.Counter((uuid.UUID(r["patient_id"]), g) for g, rows in got.items() for r in rows), got


@pytest.mark.parametrize("seed", range(int(os.environ.get("SEED", 1)), int(os.environ.get("SEED", 1)) + int(os.environ.get("CLINICS", 8))))
def test_random_clinics(env, h, seed, monkeypatch):  # noqa: F811
    r, me = random.Random(seed), owner_rows(env, "SELECT user_id, clinic_id FROM users WHERE email = 'provider@demo.example'")[0]
    year, today = 2026, D(2027, 2, 1) if seed % 2 else D(2026, 1, 20) + dt.timedelta(days=r.randrange(340))      # the year is over, or it is running
    monkeypatch.setattr(db, "today", lambda conn: today)
    wipe(env)
    x = Clinic(r, today, year, me["clinic_id"], me["user_id"])
    for _ in range(r.randrange(10, 26)):
        getattr(x, r.choice(["glaucoma", "diabetes", "cataract", "cataract", "referral"]))()
    x.finish()
    insert(env, x.rows)
    for m in quality.MEASURES:
        got, rows = told(env["client"], h["admin"], m, year)
        assert got == +x.truth[m], (seed, m, {k: (got[k], x.truth[m][k]) for k in got.keys() | x.truth[m].keys() if got[k] != x.truth[m][k]}, [q for g in rows.values() for q in g])


WORDS = json.loads((pathlib.Path(__file__).parent / "quality_wordings.json").read_text())
_note = lambda plan="", follow_up="", orders=(): {"plan_text": plan, "follow_up": follow_up, "orders": [{"title": t} for t in orders]}      # noqa: E731
COUNTS = {"nerve": [lambda t: quality._disc(t, "OD") is None], "retina": [quality._seen], "plan": [lambda t: bool(quality._plans(_note(t))), lambda t: bool(quality._plans(_note("", t)))], "order": [lambda t: bool(quality._plans(_note(orders=[t])))]}


@pytest.mark.parametrize("kind", COUNTS)
def test_words_count_only_when_all_of_them_are_known(kind):
    for counts in COUNTS[kind]:
        assert not [t for t in WORDS[kind]["no"] if counts(t)]
        assert [t for t in WORDS[kind]["yes"] if not counts(t)] == WORDS[kind]["missed"]


def test_nothing_written_is_nothing():
    assert quality._plans({"plan_text": None, "follow_up": None, "orders": None}) is None and quality._disc(None) == "nothing is written" and not quality._seen(None) and quality._retina({"retina": [None] * 6}) is False


def test_the_year_to_look_at():
    assert [quality.first_year(D(2027, *d)) for d in ((1, 2), (3, 31), (4, 1), (12, 31))] == [2026, 2026, 2027, 2027]


def test_an_ordinary_signed_visit(env, h):  # noqa: F811
    """Signed the way a doctor signs: the shapes of note, claim and orders are the real ones."""
    wipe(env)
    c = env["client"]
    eid, pid, note, body = new_visit(c, h, "Optic nerve OD 0.6 cup. Assessment: primary open angle glaucoma right eye. Plan: Return in 3 months for an IOP check.", tech={"iop_od": 17, "iop_os": 18})
    body["billing"]["icd10_codes"] = [{"code": "H40.1112", "description": "Primary open-angle glaucoma, right eye, moderate stage", "eye": "OD"}]
    body["findings"] = {**body["findings"], "optic_nerve_od": "0.6 cup, healthy rim"}
    r = sign_confirming(c, h["provider"], eid, body)
    assert r.status_code == 200, r.text
    year = db_day(env).year
    for m, group in (("141", "met"), ("012", "met"), ("130", "not")):
        got, rows = told(c, h["admin"], m, year)
        assert [g for _, g in got] == [group], (m, rows)
    assert "IOP check" in told(c, h["admin"], "141", year)[1]["met"][0]["words"]


def db_day(env):  # noqa: F811
    return owner_rows(env, "SELECT (now() AT TIME ZONE time_zone)::date AS d FROM clinics c JOIN users USING (clinic_id) WHERE email = 'provider@demo.example'")[0]["d"]


def _one(env, build, m, c=None):  # noqa: F811
    """The groups one invented patient gets for a measure."""
    wipe(env)
    me = owner_rows(env, "SELECT user_id, clinic_id FROM users WHERE email = 'provider@demo.example'")[0]
    x = Clinic(random.Random(1), D(2027, 2, 1), 2026, me["clinic_id"], me["user_id"])
    p = x.patient(D(1960, 5, 5))
    build(x, p)
    insert(env, x.rows)
    with db.scoped(me["clinic_id"], me["user_id"]) as conn:
        return [r["group"] for r in quality.work_out(m, quality.load(conn, 2026), 2026, x.today)]


def _problem(x, p, code, words, eye="OD", status="active", on=D(2026, 1, 2)):
    at = dt.datetime.combine(on, dt.time(9), dt.UTC)
    x.rows["problems"].append(dict(clinic_id=x.cid, patient_id=p, code=code, description=words, eye=eye, status=status, recorded_at=at, **(dict(ended_at=at, ended_by=x.me, ended_reason="wrong patient") if status != "active" else {})))


def _surgery(x, p, on=D(2026, 5, 5), code="66984", source="signed visit"):
    x.rows["treatments"].append(dict(clinic_id=x.cid, patient_id=p, code=code, encounter_id=x.visit(p, on, code=code) if source == "signed visit" else None, name="Cataract surgery", eye="OD", done_on=on, source=source, recorded_by=x.me))


def _plan(x, p, on):
    x.rows["lens_plans"].append(dict(clinic_id=x.cid, patient_id=p, eye="OD", model="AB12", power=21, target=-.25, set_by=x.me, set_at=dt.datetime.combine(on, dt.time(9), dt.UTC)))


def _new_glasses(x):
    x.rows["notes"].append(dict(clinic_id=x.cid, encounter_id=x.rows["encounters"][-1]["encounter_id"], version=2, kind="amendment", created_by=x.me, content=Jsonb({"text": "right eye -2.25 sphere 20/50", "glasses": "corrected"})))


ON, GOOD = D(2026, 6, 6), {"optic_nerve_od": "0.6 cup, healthy rim", "iop_od": 15, "plan": "Return in 3 months for an IOP check."}
FAULTS = {      # what the separate reviewer built and the first version counted as done, or did not show at all
    "glaucoma taken off as a mistake": (lambda x, p: (x.visit(p, ON, ["H40.1111"], **GOOD), _problem(x, p, "H40.1111", "Glaucoma", status="mistake")), {"012": ["out"], "141": ["out"]}),
    "a laser day is no visit": (lambda x, p: x.visit(p, ON, ["H40.1111"], code="66761", **GOOD), {"012": ["out"], "141": ["out"]}),
    "glaucoma on the list, another code on the bill": (lambda x, p: (x.visit(p, ON, ["H04.123"]), _problem(x, p, "H40.1112", "Glaucoma")), {"012": ["look"], "141": ["look"]}),
    "diabetes taken off as a mistake": (lambda x, p: (x.visit(p, ON, ["E11.9"], macula_od="flat"), _problem(x, p, "E11.9", "Diabetes", "NA", status="mistake")), {"117": ["out"]}),
    "retinopathy in words only": (lambda x, p: (x.visit(p, ON, ["E11.9"]), x.visit(p, D(2025, 6, 6), ["E11.9"], macula_od="flat"), _problem(x, p, None, "Diabetic retinopathy both eyes", "OU")), {"117": ["not"]}),
    "retinopathy on the list, another code on the bill": (lambda x, p: (x.visit(p, ON, ["E11.9"], macula_od="flat"), _problem(x, p, "E11.3291", "Retinopathy")), {"019": ["look"]}),
    "no photo of the retina, and words about it": (lambda x, p: x.visit(p, ON, ["E11.9"], macula_od="dilate next visit"), {"117": ["look"]}),
    "glasses corrected after signing": (lambda x, p: (_surgery(x, p), _plan(x, p, D(2026, 5, 1)), x.visit(p, ON, refraction_od="-0.25 sphere 20/20"), _new_glasses(x)), {"389": ["look"], "191": ["look"]}),
    "a lens plan of long ago": (lambda x, p: (_surgery(x, p), _plan(x, p, D(2024, 1, 5)), x.visit(p, ON, refraction_od="-0.25 sphere 20/20")), {"389": ["look"], "191": ["met"]}),
    "one operation, signed and typed in": (lambda x, p: (_surgery(x, p), _surgery(x, p, D(2026, 5, 6), None, "typed in"), x.visit(p, ON, va_cc_od="20/20")), {"191": ["met"]}),
    "a cataract after an injury": (lambda x, p: (_surgery(x, p), _problem(x, p, "H26.101", "Traumatic cataract"), x.visit(p, ON, va_cc_od="20/20")), {"191": ["out"]}),
    "another disease in words only": (lambda x, p: (_surgery(x, p), _problem(x, p, None, "Wet macular degeneration"), x.visit(p, ON, va_cc_od="20/60")), {"191": ["look"]}),
}


@pytest.mark.parametrize("name", FAULTS)
def test_what_the_reviewer_found(env, h, name):  # noqa: F811
    build, want = FAULTS[name]
    assert {m: _one(env, build, m) for m in want} == want


def test_a_chart_of_two_people_shows_nothing_for_sure(env, h, monkeypatch):  # noqa: F811
    wipe(env)
    me = owner_rows(env, "SELECT user_id, clinic_id FROM users WHERE email = 'provider@demo.example'")[0]
    x = Clinic(random.Random(3), db_day(env), db_day(env).year - 1, me["clinic_id"], me["user_id"])
    p = x.patient()
    x.visit(p, x.day(), asked=True)
    insert(env, x.rows)
    assert [g for _, g in told(env["client"], h["admin"], "130", x.year)[0]] == ["met"]
    monkeypatch.setattr(quality.join_charts, "shared", lambda conn: [{"patient_id": p}])
    got, rows = told(env["client"], h["admin"], "130", x.year)
    assert [g for _, g in got] == ["look"] and "two people" in rows["look"][0]["words"]


def test_only_an_administrator_and_every_name_is_on_record(env, h):  # noqa: F811
    c = env["client"]
    for who in ("provider", "technician", "frontdesk", "biller"):
        assert c.get("/reports/quality", headers=h[who]).status_code == 403 and c.get("/reports/quality/rows?measure=130&group=met", headers=h[who]).status_code == 403
    assert c.get("/reports/quality/rows?measure=999&group=met", headers=h["admin"]).status_code == 422
    wipe(env)
    me = owner_rows(env, "SELECT user_id, clinic_id FROM users WHERE email = 'provider@demo.example'")[0]
    x = Clinic(random.Random(4), db_day(env), db_day(env).year - 1, me["clinic_id"], me["user_id"])
    p = x.patient()
    x.visit(p, x.day(), asked=False)
    insert(env, x.rows)
    assert p.hex not in c.get(f"/reports/quality?year={x.year}", headers=h["admin"]).text.replace("-", "")
    c.get(f"/reports/quality/rows?measure=130&group=not&year={x.year}", headers=h["admin"])
    assert {r["table_name"] for r in owner_rows(env, "SELECT table_name FROM audit_logs WHERE record_id = %s OR record_id = %s", str(p), str(x.rows["encounters"][0]["encounter_id"]))} == {"patients", "encounters"}
