"""The cataract lens plan (app/lens_plan.py): one lens per eye as the surgeon typed it, compared with the lens box. Nothing is calculated; whatever is not surely the same is "stop"."""
import datetime as dt
import os
import random
import re
import uuid
from decimal import Decimal as D

import pytest

from app import lens_plan
from tests.test_integrity import h, new_visit, owner_rows, sign  # noqa: F401
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_pressure import visit
from tests.test_record_copy import paper, words
from tests.test_separate_charts import joined, rows, separate, two

BORN = "1950-01-01"


# ---------- the rules, without a database ----------

# box | the model of the plan | the power on both
BOXES = """SN60WF|SN60WF|21.5;sn60wf|SN60WF|21.5;SN 60 WF|SN60WF|21.5;SN6OWF|SN60WF|21.5;SN60WF.215|SN60WF|21.5;SN60WF.0215|SN60WF|21.5;SN60WF215|SN60WF|21.5;SN60WF 21.5|SN60WF|21.5;SN60WF +21.5|SN60WF|21.5;SN60WF+21.5|SN60WF|21.5
AcrySof IQ SN60WF|SN60WF|21.5;AcrySof\u2122 IQ SN60WF|SN60WF|21.5;AcrySof\u00ae IQ SN60WF|SN60WF|21.5;SN60WF (AcrySof IQ)|SN60WF|21.5;REF SN60WF.215|SN60WF|21.5;Model: SN60WF|SN60WF|21.5;SN60WF 21.5 D|SN60WF|21.5;SN60WF 21.50|SN60WF|21.5
SN60WF 21|SN60WF|21;SN60WF 21D|SN60WF|21;SN6AT4 21.0 SE|SN6AT4|21;DCB00V0215|DCB00V|21.5;ZCB000215|ZCB00|21.5;MX60E2100|MX60E|21;Tecnis 1-Piece ZCB00|ZCB00|21.5;Tecnis Toric ZCT225|ZCT225|20;Tecnis Symfony ZXR00|ZXR00|20;Tecnis Eyhance ICB00|ICB00|20
AcrySof IQ PanOptix TFNT00|TFNT00|21;Clareon Vivity CNWET0|CNWET0|21;CNAOTO|CNA0T0|21;enVista Toric MX60ET|MX60ET|21;CT LUCIA 621P|621P|21;Hoya Vivinex XY1|XY1|21;iSert 250|250|21;Softec HD|SOFTEC HD|21;Softec HD 21.5|Softec HD|21.5;EA|EA|21;ETN|enVista ETN|21;FineVision POD F|FineVision POD F|21;Mini WELL|MINI WELL|21;AT-45|AT45|21;Clareon PanOptix Pro PXYAT0|PXYAT0|21;RxLAL|RXLAL|21;MA60MA -2.0|MA60MA|-2;MA60MA -2 D|MA60MA|-2"""


@pytest.mark.parametrize("line", re.split(r"[;\n]", BOXES))
def test_one_model_however_it_is_written(line):
    box, model, power = line.split("|")
    assert lens_plan.same_model(lens_plan.tidy(box), D(power), lens_plan.tidy(model), D(power)) and not lens_plan.power_in(lens_plan.tidy(box), D(power))


@pytest.mark.parametrize("model, power", [("SN60WF -21.5", "21.5"), ("MA60MA -2.0", "2"), ("MA60MA.-2.0", "2"), ("SN60WF 21.2", "21.25"), ("SN60WF.225", "21.5"), ("SN6AD1 +3.0", "21.5"), ("SN60WF 22.5 D", "21.5"), ("SN60WF +2", "20")])
def test_another_power_behind_the_model_is_asked_about(model, power):
    """Nobody knows then which of the two is meant; the sign was once dropped without a word."""
    x = {"model": lens_plan.tidy(model), "power": D(power), "target": 0}
    assert any("Behind the model stands" in w for w in lens_plan.problems(x))
    assert any("backup lens" in w for w in lens_plan.problems({"model": "SN60WF", "power": D(20), "target": 0, "backup_model": x["model"], "backup_power": D(power)}))


@pytest.mark.parametrize("a, b", [("SN6AT3", "SN6AT4"), ("ZCB00", "ZCB00V"), ("SN60WF", "SA60WF"), ("SN60WF", "SN60AT"), ("ZCT150", "ZCT225"), ("DIB00", "DCB00"), ("MX60E", "MX60ET"), ("SN60WF.210", "SN60WF.215"),
                                  ("ZCT150", "ZCT"), ("SN60WF", "SY60WF"), ("CNA0T0", "CNA0T3"), ("TFNT00", "TFNT30"), ("MA60MA", "MA60AC"), ("AU00T0", "SN60WF")])
def test_two_models_that_look_alike(a, b):
    for power in (D("21.5"), D(15), D(22)):
        assert not lens_plan.same_model(a, power, b, power), (a, b, power)


@pytest.mark.parametrize("model", ["Tecnis", "", "  ", "SN6\u041eWF", "SN60WF; 21", "21", "Clareon toric", "x" * 41 + "1", "SN60WF\n\x00"])
def test_what_is_no_model(model):
    with pytest.raises(ValueError):
        lens_plan.tidy(model)


def plan(eye="OD", model="SN60WF", power="21.5", cylinder=None, axis=None, backup_model=None, backup_power=None, target="-0.25"):
    n = lambda x: None if x is None else D(x)      # noqa: E731
    return {"plan_id": uuid.uuid4(), "eye": eye, "model": model, "power": n(power), "cylinder": n(cylinder), "axis": axis, "target": n(target), "backup_model": backup_model, "backup_power": n(backup_power), "charts": "", "set_at": dt.datetime(2026, 12, 1, tzinfo=dt.UTC)}


def compare(eye, box, od=None, os=None, **states):
    box = dict(zip(("model", "power", "cylinder"), (*box, None)[:3]))
    box |= {"power": D(box["power"]), "cylinder": box["cylinder"] and D(box["cylinder"])}
    plans = {k: v for k, v in (("OD", od), ("OS", os)) if v}
    return lens_plan.compare(eye, box, plans, {e: states.get(e) or lens_plan.standing(plans.get(e), [], "") for e in ("OD", "OS")})


def test_the_box_against_the_plan():
    od, os = plan(backup_model="MA60MA", backup_power="20.5"), plan("OS", power="22.5")
    assert compare("OD", ("SN60WF", "21.5"), od, os) == ("same", [])
    assert compare("OD", ("SN60WF", "22.5"), od, os) == ("stop", ["This is the lens planned for the LEFT EYE.", "Power: the box says +22.5 D, the plan says +21.5 D."])
    assert compare("OS", ("MA60MA", "20.5"), od, os)[1][0] == "This is the backup lens planned for the RIGHT EYE."
    assert compare("OD", ("MA60MA", "20.5"), od, os) == ("backup", ["This is the BACKUP lens for the right eye. The first choice is SN60WF +21.5 D."])
    assert compare("OD", ("MA60MA", "21.5"), od, os)[0] == "stop"
    assert compare("OS", ("SN60WF", "21.5"), od) == ("stop", ["This is the lens planned for the RIGHT EYE.", "No lens is planned for the left eye."])
    assert compare("OD", ("SN60WF", "-21.5"), od)[1] == ["Power: the box says -21.5 D, the plan says +21.5 D."]


def test_what_the_chart_holds_against_it_stands_beside_the_answer():
    od, os = plan(backup_model="SN60WF", backup_power="22.5"), plan("OS", power="22.5")
    assert compare("OD", ("SN60WF", "22.5"), od, os) == ("backup", ["This is the lens planned for the LEFT EYE.", "This is the BACKUP lens for the right eye. The first choice is SN60WF +21.5 D."])
    both = lambda **x: lens_plan.compare("OD", {"model": "SN60WF", "power": D("21.5"), "cylinder": None}, {"OD": od}, {"OD": {"state": "stands", "why": None}, "OS": {"state": "none", "why": None}}, **x)      # noqa: E731
    assert both(against=["It has a lens already."]) == ("stop", ["It has a lens already."])
    assert both(notes=["The order is for the other eye."]) == ("same", ["The order is for the other eye."])
    assert compare("OD", ("SN60WF", "21.5"), plan(), plan("OS"))[1] == ["The same lens is planned for the left eye too: this cannot tell the two eyes apart."]
    over = compare("OD", ("SN60WF", "22.5"), od, plan("OS", power="22.5"), OS={"state": "done", "why": "x"})
    assert over[1][0] == "This was the lens planned for the LEFT EYE, which was operated on since."


LENS = "Cataract surgery;CE/IOL;CEIOL;PCIOL;CE with PCIOL;Cat sx;Cataract removed;ECCE;RLE;FLACS;Cataract + iStent;Extraction of cataract;Lens removal;Secondary IOL;IOL exchange;Phaco OD (pseudophakic OS);Cataract surgery with anterior capsulotomy;YAG capsulotomy;toric lens implantation".split(";")
OTHER = "RD repair;Retinopexy;ERM peel;YAG PI;Dextenza;Durysta;Suture removal;Bandage contact lens;Cimerli;Susvimo;FemtoLASIK;Cataract evaluation;Eylea HD 8 mg #3 right eye;DMEK;Vitrectomy with membrane peel;Eylea;Avastin injection;SLT;YAG iridotomy;PRP laser;Trabeculectomy;Vitrectomy;Punctal plug;Chalazion removal;Phakic IOL injected;Blepharoplasty".split(";")


def test_an_operation_after_the_plan_ends_it():
    """Missing one would leave "the same" for an eye that has its lens already. A name that is in no list makes the plan doubtful."""
    import datetime as dt
    p = plan() | {"set_at": dt.datetime(2026, 1, 5, tzinfo=dt.timezone.utc)}
    given = lambda name, eye="OD", code=None, day=6: [{"name": name, "eye": eye, "code": code, "done_on": dt.date(2026, 1, 4), "recorded_at": dt.datetime(2026, 1, day, tzinfo=dt.timezone.utc)}]      # noqa: E731
    state = lambda *a, **x: lens_plan.standing(p, given(*a, **x), "")["state"]      # noqa: E731
    for name in LENS:
        assert (name, state(name), state(name, "OS"), state(name, "NA"), state(name, day=4)) == (name, "done", "stands", "doubt", "stands")
    for name in OTHER:
        assert (name, state(name)) == (name, "stands")
    for name in "Cat/iStent;DMEK triple;Triple procedure with DSAEK;Combined trab;PPV/PPL;Vitrectomy with secondary lens;Yamane with vitrectomy;Anterior vitrectomy and sulcus lens;New lens and trabeculectomy;Surgery right eye;Implant OD;Operation;Lens + iStent;Catarct surgery + iStent".split(";"):
        assert (name, state(name) != "stands") == (name, True)
    assert state("Triple procedure") == state("Operation in Mexico") == "doubt" and state("Procedure 66989", code="66989") == "done" and state("Procedure 12345", code="12345") == "stands"
    assert lens_plan.standing(p, [], "joined")["state"] == "doubt" and lens_plan.standing(p, given("Cataract surgery"), "joined")["state"] == "done"


def test_a_toric_lens_needs_its_cylinder():
    od = plan(model="SN6AT4", cylinder="2.25", axis=90)
    assert compare("OD", ("SN6AT4", "21.5", "2.25"), od)[0] == "same"
    assert compare("OD", ("SN6AT4", "21.5"), od) == ("stop", ["Cylinder: no cylinder was typed from the box, the plan has cylinder 2.25."])
    assert compare("OD", ("SN6AT4", "21.5", "1.5"), od)[0] == "stop"
    assert compare("OD", ("SN60WF", "21.5", "1.5"), plan()) == ("stop", ["Cylinder: cylinder 1.5 was typed from the box, the plan has no cylinder."])


def test_toric_on_the_box_is_not_lost():
    assert compare("OD", ("SN60WF TORIC", "21.5"), plan()) == ("stop", ["The box says TORIC, the plan has no cylinder."])
    assert compare("OD", ("SN60WF MULTIFOCAL", "21.5"), plan())[0] == "stop"
    assert compare("OD", ("ACRYSOF IQ TORIC SN6AT4", "21.5", "2.25"), plan(model="SN6AT4", cylinder="2.25", axis=90))[0] == "same"


def test_numbers_are_written_with_their_sign():
    assert [lens_plan.signed(x) for x in (21.5, 20, 0, -2, D("-0.25"), D("10.00"), D("6.0"))] == ["+21.5", "+20.0", "0", "-2.0", "-0.25", "+10.0", "+6.0"]


@pytest.mark.parametrize("seed", range(int(os.environ.get("SEED", 0)), int(os.environ.get("SEED", 0)) + 1))
def test_random_boxes_are_the_same_only_if_every_part_is(seed):
    """Lenses whose truth is known, one part changed at a time or none, each written in some other way."""
    r = random.Random(seed)
    models = ["SN60WF", "SA60WF", "SN6AT3", "SN6AT4", "SN6AT5", "ZCB00", "ZCB00V", "DIB00", "DIU150", "DIU225", "MX60E", "MX60ET", "MA60MA", "CNA0T0", "CNA0T3", "TFNT00", "LI61AO", "RAO600C", "AO60", "60005"]
    write = [lambda m, p: m, lambda m, p: m.lower(), lambda m, p: m.replace("0", "O") if any(c.isdigit() and c != "0" for c in m) else m, lambda m, p: f"{m}.{int(p * 10):03d}", lambda m, p: f"{m} {p:.1f}", lambda m, p: " ".join((m[:2], m[2:])), lambda m, p: "Alcon " + m]
    for _ in range(4000):
        lens = lambda: (r.choice(models), D(r.randrange(0, 61)) / 2 + 5, r.choice([None, None, D("1.5"), D("2.25")]))      # noqa: E731
        a, b, back = lens(), lens(), lens()
        box = r.choice([a, a, b, back, lens(), (a[0], a[1] + D("0.5"), a[2]), (r.choice(models), a[1], a[2])])
        od = plan(model=a[0], power=a[1], cylinder=a[2], axis=a[2] and 90, backup_model=back[0], backup_power=back[1])
        got, why = compare("OD", (lens_plan.tidy(r.choice(write)(box[0], box[1])), box[1], box[2]), od, plan("OS", *b[:2], cylinder=b[2], axis=b[2] and 5))
        want = "same" if box == a else "backup" if box == (*back[:2], None) else "stop"
        assert got == want, (box, a, back, why)
        assert any("planned for the LEFT" in x for x in why) == (want != "same" and box == b), (box, a, b, why)      # also when it is this eye's backup


# ---------- the whole way ----------

def chart(env, h, dob=BORN, name="Lens"):
    return env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": name, "last_name": uuid.uuid4().hex[:10].translate(str.maketrans("0123456789", "ghijklmnop")).title(), "dob": dob}).json()["patient_id"]


def get(env, h, pid, role="provider"):
    r = env["client"].get(f"/patients/{pid}/lens-plan", headers=h[role])
    assert r.status_code == 200, r.text
    return r.json()


def post(env, h, pid, eye="OD", was="now", role="provider", **x):
    now = get(env, h, pid)
    was, x = (now["eyes"][eye]["plan"] or {}).get("plan_id") if was == "now" else was, {"charts": now["charts"], **x}
    return env["client"].post(f"/patients/{pid}/lens-plan", headers=h[role], json={"eye": eye, "was": was, **({"model": "SN60WF", "power": 21.5, "target": -0.25} if "take_away" not in x else {}), **x})


def put(env, h, pid, eye="OD", **x):
    """Saved, after reading what is to be read again."""
    r = post(env, h, pid, eye, **x)
    if r.status_code == 409 and r.json()["detail"]["code"] == "look":
        r = post(env, h, pid, eye, **x, seen=r.json()["detail"]["lines"])
    assert r.status_code == 201, r.text
    return r.json()


def check(env, h, pid, eye="OD", model="SN60WF", power=21.5, birthday=BORN, role="technician", **x):
    r = env["client"].post(f"/patients/{pid}/lens-check", headers=h[role], json={"birthday": birthday, "eye": eye, "model": model, "power": power, **x})
    assert r.status_code == 201, r.text
    return r.json()


def lines(r):
    assert r.status_code == 409 and r.json()["detail"]["code"] == "look", r.text
    return " ".join(r.json()["detail"]["lines"])


def test_an_artificial_lens_on_file_is_no_cataract_to_plan_for(env, h):
    """"Artificial lens after cataract surgery" on the problem list offered a lens plan at every glaucoma visit."""
    pid = chart(env, h)
    add = lambda code, text, eye: env["client"].post(f"/patients/{pid}/problems", headers=h["provider"], json={"code": code, "description": text, "eye": eye})      # noqa: E731
    assert add("Z96.1", "Artificial lens after cataract surgery", "OS").status_code == 201 and not get(env, h, pid)["offer"]
    assert add("H25.11", "Age-related nuclear cataract", "OD").status_code == 201 and get(env, h, pid)["offer"]


def test_planned_checked_changed_and_checked_again(env, h):
    pid = chart(env, h)
    assert get(env, h, pid)["eyes"]["OD"]["state"] == "none" and not get(env, h, pid)["offer"]
    v = put(env, h, pid, backup_model="ma60ma", backup_power=20)["eyes"]["OD"]
    assert v["state"] == "stands" and v["plan"]["label"] == "SN60WF +21.5 D" and v["plan"]["aim"] == "-0.25" and v["plan"]["backup"] == "MA60MA +20.0 D" and v["check"] is None
    assert check(env, h, pid)["result"] == "same"
    assert get(env, h, pid, "technician")["eyes"]["OD"]["check"]["result"] == "same"
    put(env, h, pid, power=22)
    v = get(env, h, pid)["eyes"]["OD"]
    assert v["check"] is None and len(v["checks"]) == 1 and v["earlier"][0]["label"] == "SN60WF +21.5 D"      # the comparison was with another plan
    c = check(env, h, pid)
    assert c["result"] == "stop" and c["plan"]["label"] == "SN60WF +22.0 D"
    assert post(env, h, pid, take_away=True).status_code == 201
    assert get(env, h, pid)["eyes"]["OD"]["state"] == "none" and check(env, h, pid, power=22)["why"] == ["No lens is planned for the right eye."]
    assert post(env, h, pid, take_away=True).status_code == 422
    assert {r["action"] for r in owner_rows(env, "SELECT action FROM audit_logs WHERE table_name IN ('lens_plans', 'lens_checks') AND record_id IN (SELECT plan_id::text FROM lens_plans WHERE patient_id = %s)", pid)} == {"CREATE", "READ"}


def test_somebody_elses_birthday_is_never_compared(env, h):
    pid = chart(env, h)
    put(env, h, pid)
    c = check(env, h, pid, birthday="1950-01-10")
    assert c["result"] == "stop" and "another patient" in c["why"][0] and c["plan"] is None
    assert "1950-01-10" not in str(rows(env, "lens_checks", pid)) and get(env, h, pid)["eyes"]["OD"]["check"] is None


def test_a_stale_screen_saves_nothing(env, h):
    pid = chart(env, h)
    old = put(env, h, pid)["eyes"]["OD"]["plan"]["plan_id"]
    put(env, h, pid, power=22)
    for was in (old, None):
        r = post(env, h, pid, was=was, power=23)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "changed"
    assert get(env, h, pid)["eyes"]["OD"]["plan"]["label"] == "SN60WF +22.0 D"


@pytest.mark.parametrize("x, words", [({"power": 215}, "no lens power"), ({"power": 21.3}, "no lens power"), ({"cylinder": 1.5}, "both"), ({"axis": 90}, "both"), ({"cylinder": 1.5, "axis": 0}, "1 to 180"), ({"cylinder": 1.5, "axis": 181}, "1 to 180"),
                                      ({"target": -11}, "outside"), ({"backup_model": "MA60MA"}, "backup"), ({"backup_power": 20}, "backup"), ({"model": "Tecnis"}, "brand"), ({"model": None}, "needs"), ({"target": None}, "needs"), ({"cylinder": -1.5, "axis": 5}, "without a sign")])
def test_what_is_refused_says_why(env, h, x, words):
    r = post(env, h, chart(env, h), was=None, **x)
    assert r.status_code == 422 and words in r.text, r.text


def test_what_is_unusual_is_read_once_more(env, h):
    pid = chart(env, h)
    put(env, h, pid)
    assert "minus power, -2.0 D" in lines(post(env, h, pid, "OS", was=None, power=-2)) and "23.5 D apart" in lines(post(env, h, pid, "OS", was=None, power=-2))
    assert "farsighted" in lines(post(env, h, pid, "OS", was=None, target=2)) and "nearsighted" in lines(post(env, h, pid, "OS", was=None, target=-4))
    assert "QQ99X was never planned" in lines(post(env, h, pid, "OS", was=None, model="QQ99X"))
    seen = post(env, h, pid, "OS", was=None, model="QQ99X").json()["detail"]["lines"]
    assert lines(post(env, h, pid, "OS", was=None, model="QQ99Y", seen=seen))      # a yes to other words is no yes to these
    assert post(env, h, pid, "OS", was=None).status_code == 201                    # an ordinary lens asks nothing
    assert post(env, h, pid, "OS", model="QQ99X", seen=seen).status_code == 201 and post(env, h, pid, "OS", model="qq 99x").status_code == 201


def test_an_eye_that_was_operated_and_an_order_for_the_other_one(env, h):
    c, pid = env["client"], chart(env, h)
    put(env, h, pid)
    t = c.post(f"/patients/{pid}/treatments", headers=h["provider"], json={"name": "Cataract surgery", "eye": "OD", "done_on": "2026-01-05"})
    assert t.status_code == 201, t.text
    v = get(env, h, pid)["eyes"]["OD"]
    assert v["state"] == "done" and "Jan 5, 2026" in v["why"]
    assert check(env, h, pid)["result"] == "stop"                                   # the very lens of the plan, and the eye has one
    assert "on file already for the right eye" in lines(post(env, h, pid))
    put(env, h, pid)                                                                # the surgeon knows: an exchange
    assert get(env, h, pid)["eyes"]["OD"]["state"] == "stands"
    c_ = check(env, h, pid)                                                         # and who holds the box asks once more: the chart says that this eye has a lens
    assert c_["result"] == "stop" and "on file already for the right eye" in c_["why"][0]
    # an order with its eye
    pid, _ = visit(env, h, plan="Cataract surgery left eye. Aim for plano with a SN60WF.")
    owner_exec(env, "INSERT INTO tasks (clinic_id, patient_id, kind, title, eye, role) SELECT clinic_id, patient_id, 'order', 'Cataract surgery', 'OS', 'technician' FROM patients WHERE patient_id = %s", pid)
    assert "for the other eye" in lines(post(env, h, pid, was=None)) and post(env, h, pid, "OS", was=None).status_code == 201
    w = get(env, h, pid)
    assert "Aim for plano" in w["words"][0]["words"] and w["offer"] and get(env, h, pid, "technician")["words"] == []


def owner_exec(env, sql, *args):
    import psycopg
    with psycopg.connect(env["owner"]) as conn:
        conn.execute(sql, args)


def test_an_eye_with_an_artificial_lens(env, h):
    pid, eid = visit(env, h, plan="Return in one year.")
    owner_exec(env, "ALTER TABLE clinical_findings DISABLE TRIGGER USER")
    owner_exec(env, "UPDATE clinical_findings SET lens_od = 'PCIOL, centered', lens_os = '2+ nuclear sclerosis' WHERE encounter_id = %s", eid)
    owner_exec(env, "ALTER TABLE clinical_findings ENABLE TRIGGER USER")
    assert "artificial lens already" in lines(post(env, h, pid, was=None)) and post(env, h, pid, "OS", was=None).status_code == 201


def test_joined_or_separated_charts_need_a_new_plan(env, h):
    a, b = two(env, h)
    put(env, h, a)
    put(env, h, b, power=24)
    j = joined(env, h, a, b)
    v = get(env, h, a)["eyes"]["OD"]
    assert v["state"] == "doubt" and [t for t in rows(env, "tasks", a) if t["role"] == "provider" and "+24.0 D" in t["detail"] and "+21.5 D" in t["detail"]]
    dob = str(owner_rows(env, "SELECT dob FROM patients WHERE patient_id = %s", a)[0]["dob"])
    assert check(env, h, a, power=24, birthday=dob)["result"] == "stop"
    put(env, h, a, power=23)
    assert check(env, h, a, power=23, birthday=dob)["result"] == "same"
    assert separate(env, h, j).status_code == 200
    assert get(env, h, a)["eyes"]["OD"]["state"] == get(env, h, b)["eyes"]["OD"]["state"] == "doubt"
    assert get(env, h, b)["eyes"]["OD"]["plan"]["label"] == "SN60WF +24.0 D"
    assert any("SN60WF +23.0 D" in t["detail"] for t in rows(env, "tasks", b) if t["detail"])


def test_it_stands_in_the_copy_of_the_record_and_in_a_search(env, h):
    pid = chart(env, h)
    put(env, h, pid)
    check(env, h, pid, power=22)
    text = words(paper(env, h, pid))
    assert "SN60WF +21.5 D, target -0.25" in text and "the box says +22.0 D" in text
    r = env["client"].post(f"/patients/{pid}/look-up", headers=h["provider"], json={"question": "which lens is planned?"})
    assert r.status_code == 200 and "SN60WF" in r.text, r.text


def test_rows_never_change(env, h):
    import psycopg

    from app import config
    for sql in ("UPDATE lens_plans SET power = 10", "DELETE FROM lens_plans", "UPDATE lens_checks SET result = 'same'"):
        with psycopg.connect(config.DATABASE_URL) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(sql)


def test_a_page_from_before_a_join_or_a_separation_saves_nothing(env, h):
    """The screen may have shown the other person's notes: `was` alone did not notice."""
    a, b = two(env, h)
    put(env, h, a)
    old = get(env, h, a)["charts"]
    join = joined(env, h, a, b)
    assert post(env, h, a, charts=old).status_code == 409
    during = get(env, h, a)["charts"]
    assert put(env, h, a)["eyes"]["OD"]["state"] == "stands"
    separate(env, h, join)
    r = post(env, h, a, charts=during)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "changed" and "separated" in r.text
    assert get(env, h, a)["eyes"]["OD"]["state"] == "doubt" and check(env, h, a, birthday=str(owner_rows(env, "SELECT dob FROM patients WHERE patient_id = %s", a)[0]["dob"]))["result"] == "stop"
    assert put(env, h, a)["eyes"]["OD"]["state"] == "stands"


def test_an_eye_that_is_done_is_not_to_be_planned_again_after_joining(env, h):
    a, b = two(env, h)
    put(env, h, a)
    put(env, h, a, "OS")
    assert env["client"].post(f"/patients/{a}/treatments", headers=h["provider"], json={"name": "CEIOL", "eye": "OD", "done_on": "2026-01-05"}).status_code == 201
    joined(env, h, a, b)
    eyes = get(env, h, a)["eyes"]
    assert eyes["OD"]["state"] == "done" and eyes["OS"]["state"] == "doubt"
    told = owner_rows(env, "SELECT detail FROM tasks WHERE patient_id = %s AND title = 'Cataract lens plan: make it again'", a)[0]["detail"]
    assert "left eye" in told and "right eye" not in told


def test_an_old_operation_without_an_eye_does_not_hold_up_the_second_eye_for_good(env, h):
    pid = chart(env, h)
    assert env["client"].post(f"/patients/{pid}/treatments", headers=h["provider"], json={"name": "Cataract surgery", "eye": "NA", "done_on": "2019-01-05"}).status_code == 201
    assert "an eye nobody wrote down" in lines(post(env, h, pid, "OS"))
    put(env, h, pid, "OS")
    c = check(env, h, pid, "OS")
    assert c["result"] == "same" and "an eye nobody wrote down" in c["why"][0]


def test_a_wrong_birthday_does_not_hide_the_comparison_before_it(env, h):
    pid = chart(env, h)
    put(env, h, pid)
    assert check(env, h, pid, power=22)["result"] == "stop" and check(env, h, pid, birthday="1950-01-10")["result"] == "stop"
    eye = get(env, h, pid)["eyes"]["OD"]
    assert "Power" in eye["check"]["why"][0] and len(eye["checks"]) == 2
