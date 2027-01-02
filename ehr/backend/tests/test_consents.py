"""Consent forms signed on the tablet (app/consents.py, app/consent_forms.py, migration 074): which form is needed, what counts as signed, and that a tablet can sign nothing but what stood on it. Made-up patients, real PostgreSQL."""
import copy
import datetime as dt
import random
import types
import uuid

import psycopg
import pytest

from app import consent_forms as cf
from app.textcheck import trim
from tests.test_desk import owner_rows_do
from tests.test_integrity import h, owner_rows, sign  # noqa: F401
from tests.test_join_charts import joined, separate
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_tablet import BORN, answer, bearer, come, opened, patient, start

INK = [[[100, 200], [300, 100], [500, 250]], [[520, 200], [700, 220]]]


@pytest.fixture(autouse=True)
def on(env, h):
    owner_rows_do(env, "DELETE FROM tablet_tries")
    for path in ("/clinic/tablet", "/clinic/consents"):
        assert env["client"].put(path, headers=h["admin"], json={"on": True}).json()["on"]


def look(env, h, v, role="technician", visit=True):
    r = env["client"].get(f"/patients/{v['patient_id']}/consents" + (f"?visit={v['encounter_id']}" if visit else ""), headers=h[role])
    assert r.status_code == 200, r.text
    return r.json()


def line(env, h, v, form, eye=None):
    return next((x for x in look(env, h, v)["lines"] if x["form"] == form and eye in (None, x["eye"])), None)


def ask(env, h, v, form, eye, role="technician", status=201):
    r = env["client"].post(f"/patients/{v['patient_id']}/consents", headers=h[role], json={"form": form, "eye": eye, "visit": v["encounter_id"]})
    assert r.status_code == status, r.text
    return r.json()


def put(env, key, form, **more):
    return env["client"].post("/tablet/sign", headers=bearer(key), json={"mark": form["mark"], "signer_is": "patient", "ink": INK, **more})


def code_only(env, h, v):
    """A visit whose questions are answered: the next code opens forms only."""
    k = opened(env, v)
    env["client"].put("/tablet/answers", headers=bearer(k["key"]), json={"reason": "check"})
    for f in k["forms"]:
        assert put(env, k["key"], f).status_code == 200
    assert env["client"].post("/tablet/done", headers=bearer(k["key"])).json()["forms"] == []


def sign_all(env, h, v, form, eye, **more):
    ask(env, h, v, form, eye)
    k = opened(env, {**v, "code": look(env, h, v)["code"]})
    f = next(f for f in k["forms"] if f["eye"] == eye and f["title"] == cf.FORMS[form]["title"])
    r = put(env, k["key"], f, **more)
    assert r.status_code == 200, r.text
    return k


def test_the_general_form_comes_with_the_check_in_and_once_a_year(env, h):
    v = come(env, h)
    k = opened(env, v)
    assert [f["title"] for f in k["forms"]] == ["Treatment, privacy and payment"] and not k["minor"] and not k["forms_only"] and k["forms"][0]["example"]
    env["client"].put("/tablet/answers", headers=bearer(k["key"]), json={"reason": "check"})
    assert len(env["client"].post("/tablet/done", headers=bearer(k["key"])).json()["forms"]) == 1                     # not signed: the check-in is not done
    assert put(env, k["key"], k["forms"][0]).json()["forms"] == []
    assert env["client"].post("/tablet/done", headers=bearer(k["key"])).json()["forms"] == []
    [s] = look(env, h, v)["signed"]
    one = env["client"].get(f"/consents/{s['id']}", headers=h["frontdesk"]).json()
    assert one["signer"] == one["name"] and one["drawn"].startswith("M100 200 L300 100") and one["sheet"] == cf.FORMS["general"]["sheet"] and one["signed_how"] == "tablet"
    assert look(env, h, v)["lines"] == [] and not opened(env, come(env, h, v["patient_id"]))["forms"]                 # it stands for a year
    owner_rows_do(env, "ALTER TABLE consents DISABLE TRIGGER consent_rules")
    owner_rows_do(env, f"UPDATE consents SET signed_at = now() - interval '370 days' WHERE consent_id = '{s['id']}'")
    owner_rows_do(env, "ALTER TABLE consents ENABLE TRIGGER consent_rules")
    assert len(opened(env, come(env, h, v["patient_id"]))["forms"]) == 1


def test_an_injection_form_from_the_reason_to_the_signature(env, h):
    v = come(env, h, reason="Eylea injection left eye")
    x = line(env, h, v, "injection")
    assert (x["eye"], x["state"], x["note"]) == ("OS", "missing", "")                       # only offered: nothing waits on the tablet for it
    code_only(env, h, v)
    assert look(env, h, v)["code"] is None
    ask(env, h, v, "injection", "OS", "frontdesk")
    now = look(env, h, v)
    assert line(env, h, v, "injection")["state"] == "waiting" and len(now["code"]) == 8
    ask(env, h, v, "injection", "OS")                                                       # pressed twice: one form, the same code
    assert look(env, h, v)["code"] == now["code"] and len([x for x in look(env, h, v)["lines"]]) == 1
    k = opened(env, {**v, "code": now["code"]})
    assert k["forms_only"] and set(k) == {"key", "forms", "minor", "interpreter", "forms_only", "first_name"}            # nothing of the chart
    assert env["client"].put("/tablet/answers", headers=bearer(k["key"]), json={"reason": "x"}).status_code == 409
    [f] = k["forms"]
    assert f["eye"] == "OS" and "needle" in f["sheet"]
    assert put(env, k["key"], f).json() == {"forms": []} and put(env, k["key"], f).json() == {"forms": []}                # the answer was lost: said again, signed once
    assert put(env, k["key"], f, ink=[[[1, 1], [900, 300]]]).status_code == 409
    assert env["client"].post("/tablet/done", headers=bearer(k["key"])).json() == {"urgent": False, "forms": []}
    assert env["client"].post("/tablet/sign", headers=bearer(k["key"]), json={"mark": f["mark"], "signer_is": "patient", "ink": INK}).status_code == 401
    x = line(env, h, v, "injection")
    assert x["state"] == "signed" and x["eye"] == "OS"
    # the other eye is another form, and is said
    w = come(env, h, v["patient_id"], "Eylea right eye")
    x = line(env, h, w, "injection")
    assert (x["eye"], x["state"]) == ("OD", "missing") and x["note"].startswith("Signed for the left eye only")
    assert line(env, h, come(env, h, v["patient_id"], "Ozurdex left eye"), "injection_steroid")["state"] == "missing"    # another kind of medicine
    assert line(env, h, come(env, h, v["patient_id"], "Vabysmo left eye"), "injection")["state"] == "signed"


def test_what_is_only_talked_about_is_not_offered():
    for text in ("Hold Eylea", "s/p SLT OD", "after cataract surgery right eye", "no injection today", "follow-up after PRP", "declined YAG", "discuss cataract surgery", "3+ injection OD", "pressure check", "cataract evaluation", "stop Eylea", "last Avastin 4 weeks ago"):
        assert cf.named(text) == [], text
    for text, form, eye in (("YAG PI right eye", "lpi", "OD"), ("YAG capsulotomy OS", "yag", "OS"), ("YAG OD", "yag", "OD"), ("SLT both eyes", "slt", "OU"), ("PRP left eye", "retina_laser", "OS"), ("Focal laser OD", "retina_laser", "OD"),
                            ("Cataract surgery", "cataract", None), ("phaco OD", "cataract", "OD"), ("Laser iridotomy, left eye", "lpi", "OS"), ("Intravitreal injection OD", "injection?", "OD"), ("Avastin OD", "injection", "OD"),
                            ("Syfovre OU", "injection_ga", "OU"), ("Iluvien OS", "injection_steroid", "OS"), ("YAG laser iridotomy OD", "lpi", "OD")):
        assert cf.named(text) == [{"form": form, "eye": eye}], text
    assert cf.named("YAG capsulotomy", "OS") == [{"form": "yag", "eye": "OS"}]
    assert cf.named("Eylea OD, PRP OS") == [{"form": "injection", "eye": "OD"}, {"form": "retina_laser", "eye": "OS"}]


def test_a_question_first_and_the_form_can_be_asked_for_again(env, h):
    v = come(env, h, reason="SLT right eye")
    code_only(env, h, v)
    ask(env, h, v, "slt", "OD")
    k = opened(env, {**v, "code": look(env, h, v)["code"]})
    [f] = k["forms"]
    assert env["client"].post("/tablet/question", headers=bearer(k["key"]), json={"mark": f["mark"]}).json() == {"forms": []}
    assert line(env, h, v, "slt")["state"] == "question"
    assert put(env, k["key"], f).status_code == 409                                         # somebody of ours first
    assert env["client"].post("/tablet/done", headers=bearer(k["key"])).status_code == 200
    ask(env, h, v, "slt", "OD")
    k = opened(env, {**v, "code": look(env, h, v)["code"]})
    assert put(env, k["key"], k["forms"][0]).status_code == 200 and line(env, h, v, "slt")["state"] == "signed"


def test_who_may_sign(env, h):
    pid = patient(env, h)
    born = str(dt.date.today() - dt.timedelta(days=3000))
    owner_rows_do(env, f"UPDATE patients SET dob = '{born}', needs_interpreter = true WHERE patient_id = '{pid}'")
    BORN[pid] = born
    v = come(env, h, pid)
    k = opened(env, v)
    assert k["minor"] and k["interpreter"]
    [f] = k["forms"]
    for body, said in (({}, "parent"), ({"signer_is": "representative", "interpreter": "Ana Beispiel"}, "your name"), ({"signer_is": "representative", "signer": "Mia Beispiel", "relation": "mother"}, "translated"),
                       ({"signer_is": "representative", "signer": " \u200b ", "relation": "mother", "interpreter": "Ana"}, "your name")):
        r = put(env, k["key"], f, **body)
        assert r.status_code == 422 and said in r.text, r.text
    for ink in ([], [[[5, 5]]], [[[5, 5], [6, 6]]], [[[5, 5], [5000, 5]]], [[[5, 5, 5], [900, 5, 5]]], [[["a", "b"]]], "x"):
        assert put(env, k["key"], f, ink=ink).status_code == 422
    assert put(env, k["key"], f, signer_is="representative", signer="Mia Beispiel", relation="mother", interpreter="Ana Beispiel").status_code == 200
    s = look(env, h, v)["signed"][0]
    assert (s["signer"], s["relation"]) == ("Mia Beispiel", "mother")


def test_a_tablet_reaches_no_other_form(env, h):
    a, b = come(env, h), come(env, h)
    ka, kb = opened(env, a), opened(env, b)
    assert put(env, ka["key"], kb["forms"][0]).status_code == 409 and put(env, "nonsense", ka["forms"][0]).status_code == 401
    ask(env, h, a, "yag", "OD")
    mine = env["client"].put("/tablet/answers", headers=bearer(ka["key"]), json={"reason": "x"}).json()["forms"]       # asked for while the patient was answering: the same code, at the end
    assert [f["eye"] for f in mine] == ["NA", "OD"] and look(env, h, a)["code"] == a["code"]
    # taken back while it was being read
    i = line(env, h, a, "yag")["id"]
    assert env["client"].post(f"/consents/{i}/end", headers=h["technician"], json={"kind": "not needed"}).status_code == 200
    assert put(env, ka["key"], mine[1]).status_code == 409
    ask(env, h, a, "yag", "OS")
    assert put(env, ka["key"], mine[1]).status_code == 409                                  # never the left eye with the words read for the right one
    # the visit is cancelled: nothing opens any more
    r = env["client"].post(f"/encounters/{a['encounter_id']}/cancel", headers=h["provider"], json={"reason": "wrong patient", "seen": ["what the patient typed on the tablet", "answers"]})
    if r.status_code == 409:
        r = env["client"].post(f"/encounters/{a['encounter_id']}/cancel", headers=h["provider"], json={"reason": "wrong patient", "seen": r.json()["detail"]["has"]})
    assert r.status_code == 200, r.text
    assert put(env, ka["key"], mine[0]).status_code == 401
    ask(env, h, a, "yag", "OS", status=409)


def test_what_was_signed_never_changes(env, h):
    v = come(env, h)
    sign_all(env, h, v, "cataract", "OD")
    i = line(env, h, v, "cataract")["id"]
    with psycopg.connect(env["owner"]) as conn:
        for change in ("sheet = 'other'", "eye = 'OS'", "signer = 'x'", "ink = '[]'", "signed_at = now()", "signed_at = NULL, signed_how = NULL, patient_name = NULL, signer = NULL, ink = NULL, signer_is = NULL"):
            with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
                conn.execute(f"UPDATE consents SET {change} WHERE consent_id = %s", (i,))
    c = env["client"]
    # the clinic's own wording: later forms have it, the signed one keeps its words
    new = {"sheet": "Our own approved sheet about the operation, long enough to be one.", "statement": "I agree to the operation named above.", "approved_by": "Dr. Beispiel and Ms. Legal"}
    try:
        assert next(f for f in c.put("/consent-forms/cataract", headers=h["admin"], json=new).json() if f["form"] == "cataract")["example"] is False
        assert c.get(f"/consents/{i}", headers=h["provider"]).json()["sheet"] == cf.FORMS["cataract"]["sheet"]
        ask(env, h, v, "cataract", "OS")
        k = opened(env, {**v, "code": look(env, h, v)["code"]})
        f = next(f for f in k["forms"] if f["eye"] == "OS")
        assert f["sheet"] == new["sheet"] and not f["example"]
    finally:
        owner_rows_do(env, "DELETE FROM consent_texts")
    # withdrawn: a technician or doctor, with a reason; then it counts no more, and stays on file
    assert c.post(f"/consents/{i}/end", headers=h["frontdesk"], json={"kind": "withdrawn", "why": "changed her mind"}).status_code == 403
    assert c.post(f"/consents/{i}/end", headers=h["technician"], json={"kind": "withdrawn"}).status_code == 422
    assert c.post(f"/consents/{i}/end", headers=h["technician"], json={"kind": "not needed"}).status_code == 409
    assert c.post(f"/consents/{i}/end", headers=h["technician"], json={"kind": "withdrawn", "why": "changed her mind"}).status_code == 200
    assert line(env, h, v, "cataract", "OD") is None and next(s for s in look(env, h, v)["signed"] if s["id"] == i)["ended_kind"] == "withdrawn"
    ask(env, h, v, "cataract", "OU", status=422)
    ask(env, h, v, "general", "OD", status=422)
    ask(env, h, v, "slt", "NA", status=422)


def test_on_paper_and_after_the_note_is_signed(env, h):
    v = come(env, h)
    owner_rows_do(env, f"UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = '{v['encounter_id']}'")
    assert start(env, v["code"]).status_code == 404                                         # the questions are over
    ask(env, h, v, "slt", "OU")
    now = look(env, h, v)
    k = opened(env, {**v, "code": now["code"]})
    assert [f["title"] for f in k["forms"]][0] == "Treatment, privacy and payment"          # asked for at check-in, still to be signed
    assert put(env, k["key"], k["forms"][1]).status_code == 200
    ask(env, h, v, "yag", "OD")
    i = line(env, h, v, "yag")["id"]
    assert env["client"].get(f"/consents/{i}", headers=h["frontdesk"]).json()["signed_at"] is None
    assert env["client"].post(f"/consents/{i}/paper", headers=h["frontdesk"]).status_code == 200
    assert env["client"].post(f"/consents/{i}/paper", headers=h["frontdesk"]).status_code == 409
    x = env["client"].get(f"/consents/{i}", headers=h["frontdesk"]).json()
    assert x["signed_how"] == "paper" and x["recorded_name"] and x["drawn"] == ""


def test_the_signing_window_says_what_is_not_signed(env, h):
    c, v = env["client"], come(env, h)
    c.post(f"/encounters/{v['encounter_id']}/process", headers=h["provider"], json={"transcript": "Intravitreal injection of Eylea given in the left eye today. Assessment: wet macular degeneration left eye."})
    draft = c.get(f"/encounters/{v['encounter_id']}", headers=h["provider"]).json()
    owner_rows_do(env, f"""UPDATE notes SET content = jsonb_set(jsonb_set(content, '{{billing,procedures}}', '[{{"code": "67028", "description": "x", "modifiers": ["LT"]}}]'), '{{treatments}}', '[{{"code": "67028", "eye": "OS", "drug": "aflibercept (Eylea)"}}]') WHERE encounter_id = '{v['encounter_id']}'""")
    body = {"medications": [], "orders": []}
    at = lambda: c.post(f"/encounters/{v['encounter_id']}/medication-list", headers=h["provider"], json=body).json()["consents"]      # noqa: E731
    assert draft and at() == ["Injection of medicine into the eye (anti-VEGF), left eye: no signed form on file."]
    ask(env, h, v, "injection", "OS")
    assert at()[0].endswith("asked for, not signed yet.")
    k = opened(env, {**v, "code": look(env, h, v)["code"]})
    put(env, k["key"], next(f for f in k["forms"] if f["eye"] == "OS"))
    assert at() == []
    c.put("/clinic/consents", headers=h["admin"], json={"on": False})
    assert at() == [] and look(env, h, v)["lines"] == []
    ask(env, h, v, "yag", "OD", status=409)
    c.put("/clinic/consents", headers=h["admin"], json={"on": True})


def test_two_people_on_one_chart(env, h):
    a, b = come(env, h), come(env, h)
    sign_all(env, h, a, "injection", "OD")
    j = joined(env, h, b["patient_id"], a["patient_id"])
    kept = {**a, "patient_id": b["patient_id"]}
    assert line(env, h, kept, "injection")["state"] == "signed"                              # it went along with its visit
    separate(env, h, j)
    assert line(env, h, a, "injection") and not look(env, h, b)["signed"]                    # and back to its own patient
    assert env["client"].post(f"/patients/{a['patient_id']}/consents", headers=h["technician"], json={"form": "slt", "eye": "OD", "visit": a["encounter_id"]}).status_code == 409


def test_production_refuses_an_example(env, h, monkeypatch):
    from app import consents
    v = come(env, h)
    monkeypatch.setattr(consents, "config", types.SimpleNamespace(mode=lambda: "production"))
    ask(env, h, v, "yag", "OD", status=409)
    w = come(env, h)
    assert opened(env, w)["forms"] == []


def test_in_the_copy_of_the_record(env, h):
    import io
    import zipfile
    v = come(env, h)
    sign_all(env, h, v, "lpi", "OS")
    r = env["client"].post(f"/patients/{v['patient_id']}/record-copies", headers=h["frontdesk"], json={"form": "file"})
    assert r.status_code == 200, r.text[:300]
    page = zipfile.ZipFile(io.BytesIO(r.content))
    text = page.read(next(n for n in page.namelist() if n.endswith(".html"))).decode()
    assert "Signed forms" in text and "iridotomy" in text and "<path d='M100 200" in text


# ---------- random histories against a second count ----------

def second_count(form, eye, rows, treatments, today, visit):
    """Is this eye covered? Written down once more, the plain way."""
    limit = {"injection": 365, "injection_ga": 365, "injection_steroid": 365, "retina_laser": 90, "yag": 90, "lpi": 90, "slt": 90, "cataract": 90}
    for r in rows:
        if r["ended_at"] or not r["signed_on"] or r["form"] != form or r["eye"] not in (eye, "OU") or (today - r["signed_on"]).days > limit[form]:
            continue
        code = {"yag": "66821", "lpi": "66761", "slt": "65855", "cataract": "66984"}.get(form)
        if code and any(t["code"] == code and t["eye"] in (eye, "OU") and t["encounter_id"] != visit and t["done_on"] >= r["signed_on"] for t in treatments):
            continue
        return True
    return False


def test_random_histories():
    rng = random.Random(7)
    today, kinds = dt.date(2026, 6, 1), [f for f in cf.FORMS if f != "general"]
    for _ in range(4000):
        visits = [str(uuid.UUID(int=n)) for n in range(4)]
        rows = []
        for n in range(rng.randrange(5)):
            form, signed = rng.choice(kinds), rng.random() < .8
            on = today - dt.timedelta(days=rng.choice((0, 1, 30, 89, 90, 91, 200, 365, 366)))
            ended = rng.random() < .2
            rows.append({"consent_id": n, "encounter_id": rng.choice(visits), "form": form, "eye": rng.choice(("OD", "OS") if form == "cataract" else ("OD", "OS", "OU")), "title": cf.FORMS[form]["title"], "signed_on": on if signed else None,
                         "ended_at": on if ended else None, "ended_kind": "withdrawn" if ended else None, "question_at": None})
        given = [{"code": c, "name": "x", "drug": None, "eye": rng.choice(("OD", "OS")), "done_on": today - dt.timedelta(days=rng.choice((0, 1, 50, 95))), "encounter_id": rng.choice([*visits, None])} for c in rng.sample(("66821", "66761", "65855", "66984"), rng.randrange(4))]
        form, eye = rng.choice(kinds), rng.choice(("OD", "OS", "OU"))
        found = cf.lines([{"form": form, "eye": eye}], copy.deepcopy(rows), given, today, visits[0])
        for x in ("OD", "OS") if eye == "OU" else (eye,):
            mine = [f for f in found if f["form"] == form and f["eye"] in (x, "OU")]
            good = second_count(form, x, rows, given, today, visits[0])
            waits = any(r["form"] == form and r["eye"] in (x, "OU") and r["encounter_id"] == visits[0] and not r["signed_on"] and not r["ended_at"] for r in rows)
            states = {f["state"] for f in mine}
            if waits:
                assert "waiting" in states
            elif good:
                assert "signed" in states and "missing" not in states, (rows, given, found)
            else:
                assert "missing" in states and not any(f["state"] == "signed" and not (f["on"] == today or any(r["consent_id"] == f["id"] and r["encounter_id"] == visits[0] for r in rows)) for f in mine), (rows, given, found)
        mixed = cf.lines([{"form": form, "eye": eye}], rows, given, today, visits[0], mixed=True)
        assert all(x["state"] != "signed" or any(r["consent_id"] == x["id"] and r["encounter_id"] == visits[0] for r in rows) for x in mixed)


def test_every_example_is_whole():
    for f in cf.FORMS.values():
        assert f["sheet"] == trim(f["sheet"]) and "## " in f["sheet"] and len(f["sheet"]) > 600 and f["statement"].startswith("I have read")
        assert f["good_days"] in (90, 365) and f["sides"] in (None, "one", "any")
