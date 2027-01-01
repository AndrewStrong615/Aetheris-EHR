"""Eye pressure out of the pressure machine's own file (app/machine_files.py, machine_routes.py). All files here are made up, after the layout of a published example: none comes from a real machine.
What must never happen: the numbers of another patient, of the other eye, or in another unit in a pressure box."""
import datetime as dt
import random
import uuid

import pytest

from app import machine_files as mf
from tests.test_integrity import h, owner_rows  # noqa: F401
from tests.test_patients import change
from tests.test_phase1 import env, pytestmark  # noqa: F401
from tests.test_recap import open_visit, owner

T = dt.date(2026, 11, 21)


def iop(v, unit="mmHg", pa="", pu="hPa", ns="nsTM:"):
    return f'<{ns}IOP_mmHg unit="{unit}">{v}</{ns}IOP_mmHg><{ns}IOP_Pa unit="{pu}">{pa}</{ns}IOP_Pa>'


def side(tag, readings, average=None, ns="nsTM:", **kw):
    return (f"<{ns}{tag}>" + "".join(f'<{ns}List No="{n}">{iop(v, ns=ns, **kw)}</{ns}List>' for n, v in enumerate(readings, 1))
            + (f"<{ns}Average>{iop(average, ns=ns, **kw)}</{ns}Average>" if average is not None else "") + f"</{ns}{tag}>")


def joia(r=([17, 19, 21], 19), l=([17, 18, 19], 18), first="Ada", last="Synthetic", dob="1957-03-14", number="0001", machine="1", day=T, time="13:46:56", ns="nsTM:", more="", top="", enc="UTF-8", **kw):  # noqa: E741
    c = "nsCommon:" if ns else ""
    s = (f'<?xml version="1.0" encoding="{enc}"?>{top}<Ophthalmology xmlns:nsCommon="urn:c" xmlns:nsTM="urn:t"><{c}Common><{c}Company>TOPCON</{c}Company><{c}ModelName>CT-1P</{c}ModelName><{c}MachineNo>{machine}</{c}MachineNo>'
         f'<{c}Date>{day or ""}</{c}Date><{c}Time>{time}</{c}Time><{c}Patient><{c}No.>{number}</{c}No.><{c}ID>{number}</{c}ID><{c}FirstName>{first}</{c}FirstName><{c}LastName>{last}</{c}LastName>'
         f'<{c}DOB>{dob}</{c}DOB></{c}Patient></{c}Common><{ns}Measure type="TM"><{ns}TM>{side("R", *r, ns=ns, **kw) if r else ""}{side("L", *l, ns=ns, **kw) if l else ""}</{ns}TM>{more}</{ns}Measure></Ophthalmology>')
    return s.encode(enc)


def nidek(r=([15, 16], 15.5), l=([20], 20), day="2026/11/21", patient="<ID>77</ID>", extra=""):  # noqa: E741
    one = lambda t, x: f"<{t}><NT><NTList>{''.join(f'<mmHg>{v}</mmHg><kPa>{v / 7.50062:.1f}</kPa>' for v in x[0])}</NTList><NTAverage><mmHg>{x[1]}</mmHg></NTAverage>{extra}</NT></{t}>" if x else ""      # noqa: E731
    return (f'<?xml version="1.0" encoding="UTF-16"?><Data><Company>NIDEK</Company><ModelName>NT-530P</ModelName><Date>{day}</Date><Time>16:03:07</Time><Patient>{patient}</Patient>'
            f'{one("R", r)}{one("L", l)}</Data>').encode("utf-16")


def nums(data):
    return {e: x and x["value"] for e, x in mf.read(data)["eyes"].items()}


# ---------- what is read ----------

def test_the_joia_file():
    f = mf.read(joia())
    assert f["eyes"] == {"OD": {"value": 19, "text": "17, 19, 21, average 19"}, "OS": {"value": 18, "text": "17, 18, 19, average 18"}}
    assert (f["device"], f["day"], f["time"]) == ("TOPCON CT-1P", T, dt.time(13, 46, 56))


def test_the_same_without_prefixes_in_utf16_and_only_an_average():
    """The way newer NIDEK machines write it."""
    f = mf.read(joia(r=([], "12.20"), l=([], "13.50"), ns="", enc="UTF-16", time="17-16-48"))
    assert f["eyes"] == {"OD": {"value": 12, "text": "average 12.2"}, "OS": {"value": 14, "text": "average 13.5"}} and f["time"] == dt.time(17, 16, 48)


def test_nideks_older_file():
    f = mf.read(nidek())
    assert f["eyes"] == {"OD": {"value": 16, "text": "15, 16, average 15.5"}, "OS": {"value": 20, "text": "20, average 20"}} and f["day"] == T and f["number"] == "77"
    assert mf.read(nidek(extra="<Error>COVR</Error>"))["eyes"]["OS"] == {"value": 20, "text": "20, average 20; also Error COVR"}


def test_one_eye_only_and_no_average():
    assert nums(joia(l=None)) == {"OD": 19, "OS": None}
    assert nums(joia(r=([""], ""), l=([14, 15], None))) == {"OD": None, "OS": 15}
    assert mf.read(joia(l=([14, 15], None)))["eyes"]["OS"]["text"] == "14, 15, worked out average 14.5"
    assert mf.read(joia(l=([14], None)))["eyes"]["OS"]["text"] == "14"
    assert nums(joia(r=([0], 0))) == {"OD": None, "OS": 18}


@pytest.mark.parametrize("word", ["OVER", "ERR", "(23)", "17,5", "-4", "1e1", "&gt;60", "٣٤", "17 mmHg"])
def test_a_reading_that_is_no_number_gives_no_number_for_that_eye(word):
    f = mf.read(joia(r=([17, word], 17)))
    assert f["eyes"]["OD"]["value"] is None and "not a number" in f["eyes"]["OD"]["text"] and f["eyes"]["OS"]["value"] == 18


def test_the_corrected_pressure_is_named_and_never_used():
    fix = '<nsTM:CorrectedIOP><nsTM:Formula1 No="1"><nsTM:R><nsTM:CCT unit="mm">0.632</nsTM:CCT><nsTM:Corrected>' + iop(9) + "</nsTM:Corrected></nsTM:R></nsTM:Formula1></nsTM:CorrectedIOP>"
    f = mf.read(joia(more=fix))
    assert {e: x["value"] for e, x in f["eyes"].items()} == {"OD": 19, "OS": 18} and f["other"] == ["pressure corrected for the cornea's thickness", "thickness of the cornea"]


# ---------- what is refused ----------

def refused(data, *words):
    with pytest.raises(mf.Refused) as e:
        mf.read(data)
    assert all(w in str(e.value) for w in words), e.value
    return str(e.value)


def test_another_unit_is_never_converted():
    refused(joia(r=(["22.7"], "22.7"), unit="hPa"), "hPa", "not in mmHg")
    refused(joia(r=([""], ""), l=([""], ""), pa="22.7"), "pascals only")
    refused(joia(r=([19], 19), l=None, pa="19"), "do not agree")          # one of the two is mislabelled: nobody knows which
    refused(joia(r=([19], 19), l=None, pa="25.3", pu="mbar"), "do not agree")
    assert nums(joia(r=([19], 19), l=None, pa="25.3")) == {"OD": 19, "OS": None}
    assert nums(joia(r=([19], 19), l=None, pa="2.53", pu="kPa")) == {"OD": 19, "OS": None}


def test_a_file_that_contradicts_itself():
    refused(joia(r=([17, 18], 30)), "does not fit")
    one = side("R", [17], 17)
    refused(joia(more="").replace(b"</nsTM:TM>", (one + "</nsTM:TM>").encode(), 1), "more than one R")
    refused(joia(more=f"<nsTM:TM>{one}</nsTM:TM>"), "more than one pressure measurement")
    refused(joia().replace(b"</nsCommon:Patient>", b"</nsCommon:Patient><nsCommon:Patient/>", 1), "more than one Patient")
    refused(joia(r=(list(range(10, 31)), 20)), "unusual number")


@pytest.mark.parametrize("data, word", [
    (b"", "empty"), (b"\x00" * 300, "not a pressure machine's file"), (b"%PDF-1.4 <a>", "Add images"), (b"\0" * 128 + b"DICM" + b"<a/>", "DICOM"),
    (b"<Ophthalmology>", "damaged"), (joia()[:-40], "damaged"), (b"<html><body>17</body></html>", "No eye pressure"), (b"<a>" * 60 + b"</a>" * 60, "laid out"),
    (b"<a>" + b"<b/>" * 20_001 + b"</a>", "laid out"), (b"<HFA_EXPORT><STATIC_TEST/></HFA_EXPORT>", "visual field file"), (joia(r=None, l=None), "no pressure reading"),
    ('<?xml version="1.0" encoding="Shift_JIS"?><Data/>'.encode(), "UTF-8 and UTF-16"), (b'<?xml version="1.0" encoding="nonsense"?><Data/>', "UTF-8 and UTF-16"), (b"<a>" + b"x" * mf.MAX_BYTES + b"</a>", "too large")], ids=range(14))
def test_what_is_no_such_file(data, word):
    refused(data, word)


def test_document_types_and_entities_are_refused(tmp_path):
    (tmp_path / "secret").write_text("19")
    for top in (f'<!DOCTYPE x [<!ENTITY a SYSTEM "file://{tmp_path}/secret">]>', '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;">]>', '<!DOCTYPE x SYSTEM "http://localhost/x.dtd">'):
        refused(joia(top=top), "entity")


def test_odd_files_never_end_in_a_fault():
    """A good file damaged at random: read, or refused with a sentence; and never a number that is not in it."""
    good, r = joia(), random.Random(7)
    for _ in range(3000):
        b = bytearray(good)
        for _ in range(r.randint(1, 4)):
            at = r.randrange(len(b))
            if r.random() < 0.5:
                del b[at:at + r.randint(1, 30)]
            else:
                b[at] = r.randrange(256)
        try:
            f = mf.read(bytes(b))
        except mf.Refused:
            continue
        for x in filter(None, f["eyes"].values()):
            assert x["value"] is None or 1 <= x["value"] <= 99


def test_the_words_of_a_file_are_short_and_plain():
    f = mf.read(joia(number="1" * 500).replace(b"TOPCON", b"TOP\xe2\x80\xaeCON" + b"x" * 300))
    assert len(f["device"]) == 60 and "‮" not in f["device"] and len(f["number"]) == 30


# ---------- whose ----------

def whose(**kw):
    return mf.whose(mf.read(joia(**kw))["ident"], "Ada", "Synthetic", dt.date(1957, 3, 14))


def test_whose_measurement_it_is():
    assert whose() == (True, "") and whose(first="ADA", last="synthetic", dob="1957/03/14") == (True, "") and whose(dob="19570314") == (True, "")
    assert whose(first="", last="Synthetic Ada") == (True, "") and whose(first="Ada Synthetic", last="") == (True, "")
    for kw, words in (({"first": "", "last": "", "dob": ""}, "does not say whose"), ({"dob": ""}, "no birth date"), ({"first": ""}, "no given name"), ({"dob": "14.3.57"}, "birth date in the file could not be compared"), ({"first": "Ada Marie"}, "spelled differently")):
        sure, doubt = whose(**kw)
        assert not sure and words in doubt
    for kw in ({"first": "Nora"}, {"last": "Other"}, {"dob": "1957-03-15"}, {"first": "", "last": "", "dob": "1960-01-01"}, {"first": "", "last": "Nora Other", "dob": ""}):
        with pytest.raises(mf.Refused) as e:
            whose(**kw)
        assert "another patient" in str(e.value) and "Nora" not in str(e.value) and "Other" not in str(e.value) and "1960" not in str(e.value)


# ---------- at a visit ----------

def patient(env, h):
    last = "Synth" + uuid.uuid4().hex.translate(str.maketrans("0123456789", "ghijklmnop"))
    pid = env["client"].post("/patients?confirm_new=true", headers=h["frontdesk"], json={"first_name": "Ada", "last_name": last, "dob": "1957-03-14"}).json()["patient_id"]
    return pid, {"last": last, "machine": uuid.uuid4().hex, "day": dt.datetime.now(dt.timezone.utc).date(), "time": f"{dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=uuid.uuid4().int % 50):%H:%M:%S}"}


def look(env, h, eid, data, role="technician"):
    return env["client"].post(f"/encounters/{eid}/machine-file", headers={**h[role], "Content-Type": "application/octet-stream"}, content=data)


def put(env, h, eid, role="technician", machine=None, checked=False, eyes=(["OD", "OS"], ["OD", "OS"]), **body):
    if machine:
        body["machine"] = [{"token": t, "checked": checked, "eyes": e} for t, e in zip(machine if isinstance(machine, list) else [machine], eyes)]
    return env["client"].put(f"/encounters/{eid}/findings", headers=h[role], json=body)


def found(env, eid):
    return owner_rows(env, "SELECT iop_od, iop_os, machine_od, machine_os, machine_file_od, machine_file_os FROM clinical_findings WHERE encounter_id = %s", eid)[0]


def test_from_the_file_to_the_signed_visit(env, h):
    pid, who = patient(env, h)
    eid = open_visit(env, h, pid)
    r = look(env, h, eid, joia(**who))
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["doubts"] == [] and {e: x["value"] for e, x in got["eyes"].items()} == {"OD": 19, "OS": 18} and got["source"].startswith("TOPCON CT-1P, ")
    assert not owner_rows(env, "SELECT 1 FROM clinical_findings WHERE encounter_id = %s", eid)      # looking stores nothing
    assert who["last"] not in r.text
    r = put(env, h, eid, iop_od="19", iop_os="18", machine=got["token"])
    assert r.status_code == 200, r.text
    row = found(env, eid)
    assert row["machine_od"] == got["source"] + ": 17, 19, 21, average 19" and row["machine_os"].endswith("17, 18, 19, average 18") and row["machine_file_od"] == row["machine_file_os"]
    e = env["client"].get(f"/encounters/{eid}", headers=h["provider"]).json()
    assert e["findings"]["machine_od"] == row["machine_od"]


def test_a_number_that_is_changed_is_not_the_machines_any_more(env, h):
    pid, who = patient(env, h)
    eid = open_visit(env, h, pid)
    got = look(env, h, eid, joia(**who)).json()
    assert put(env, h, eid, iop_od="17", iop_os="18", machine=got["token"]).status_code == 200      # corrected before it was saved
    row = found(env, eid)
    assert row["iop_od"] == 17 and row["machine_od"] is None and row["machine_os"]
    assert put(env, h, eid, iop_os="20", replaces={"iop_os": "18"}).status_code == 200
    assert found(env, eid) == {"iop_od": 17, "iop_os": 20, "machine_od": None, "machine_os": None, "machine_file_od": None, "machine_file_os": None}
    got = look(env, h, eid, joia(**who)).json()
    assert put(env, h, eid, iop_od="17", iop_os="20", machine=got["token"]).status_code == 200      # typed numbers beside a chosen file
    assert found(env, eid)["machine_file_od"] is None


def test_what_is_on_file_is_asked_about_as_ever(env, h):
    pid, who = patient(env, h)
    eid = open_visit(env, h, pid, iop_od=30)
    got = look(env, h, eid, joia(**who)).json()
    r = put(env, h, eid, iop_od="19", iop_os="18", machine=got["token"])
    assert r.status_code == 409 and r.json()["detail"]["conflicts"] == {"iop_od": {"on_file": "30", "new": "19"}}
    assert found(env, eid) == {"iop_od": 30, "iop_os": None, "machine_od": None, "machine_os": None, "machine_file_od": None, "machine_file_os": None}
    assert put(env, h, eid, iop_od="19", iop_os="18", replaces={"iop_od": "30"}, machine=got["token"]).status_code == 200
    assert found(env, eid)["machine_od"]


def test_a_doubt_needs_an_answer_and_stands_beside_the_number(env, h):
    pid, who = patient(env, h)
    eid = open_visit(env, h, pid)
    got = look(env, h, eid, joia(**{**who, "last": "", "first": "", "dob": "", "number": "4711"})).json()
    assert got["doubts"][0].startswith("The file does not say whose measurement it is. The machine was given the patient number 4711.")
    r = put(env, h, eid, iop_od="19", iop_os="18", machine=got["token"])
    assert r.status_code == 409 and not owner_rows(env, "SELECT 1 FROM clinical_findings WHERE encounter_id = %s", eid)
    assert put(env, h, eid, iop_od="19", iop_os="18", machine=got["token"], checked=True).status_code == 200
    assert "(checked by" in found(env, eid)["machine_od"] and "does not say whose" in found(env, eid)["machine_od"]


def test_another_day_no_time_and_a_clock_that_is_ahead(env, h):
    pid, who = patient(env, h)
    eid = open_visit(env, h, pid)
    say = lambda **kw: " ".join(look(env, h, eid, joia(**{**who, **kw})).json()["doubts"])      # noqa: E731
    assert "not on the day of this visit" in say(day=who["day"] - dt.timedelta(days=1)) and "on which day" in say(day=None) and "at what time" in say(time="")
    if dt.datetime.now(dt.timezone.utc).hour < 23:
        assert "later than now" in say(time="23:59:00")
    if dt.datetime.now(dt.timezone.utc).hour > 0:
        assert "before this visit was opened" in say(time="00:00:01", last="", first="", dob="") and say(time="00:00:01") == ""


def test_somebody_elses_file_gives_nothing(env, h):
    pid, who = patient(env, h)
    eid = open_visit(env, h, pid)
    r = look(env, h, eid, joia(**{**who, "last": "Kowalski"}))
    assert r.status_code == 422 and "another patient" in r.json()["detail"] and "Kowalski" not in r.text and "19" not in r.text


def test_one_file_is_one_visit(env, h):
    a, who = patient(env, h)
    b, other = patient(env, h)
    one, two = open_visit(env, h, a), open_visit(env, h, b)
    data = joia(**{**who, "last": "", "first": "", "dob": ""})
    for_one, for_two = look(env, h, one, data).json()["token"], look(env, h, two, data).json()["token"]
    assert put(env, h, one, iop_od="19", machine=for_two, checked=True).status_code == 409      # a token is for one visit
    assert put(env, h, one, iop_od="19", iop_os="18", machine=for_one, checked=True).status_code == 200
    assert put(env, h, two, iop_od="19", iop_os="18", machine=for_two, checked=True).status_code == 409      # both had looked at it before one saved
    assert not owner_rows(env, "SELECT 1 FROM clinical_findings WHERE encounter_id = %s", two)
    assert look(env, h, two, data).status_code == 409
    assert look(env, h, two, data.replace(b'encoding="UTF-8"', b'encoding="utf-8"')).status_code == 409      # saved twice by the machine
    assert look(env, h, one, data).status_code == 200      # the same visit may look again
    assert put(env, h, one, iop_od=None, iop_os=None, replaces={"iop_od": "19", "iop_os": "18"}).status_code == 200      # it was the wrong patient
    assert look(env, h, two, data).status_code == 200


def test_a_cancelled_visit_gives_its_file_back(env, h):
    pid, who = patient(env, h)
    eid = open_visit(env, h, pid)
    assert put(env, h, eid, iop_od="19", iop_os="18", machine=look(env, h, eid, joia(**who)).json()["token"]).status_code == 200
    r = env["client"].post(f"/encounters/{eid}/cancel", headers=h["provider"], json={"reason": "opened twice", "seen": ["measurements"]})
    if r.status_code == 409:
        r = env["client"].post(f"/encounters/{eid}/cancel", headers=h["provider"], json={"reason": "opened twice", "seen": r.json()["detail"]["has_content"]})
    assert r.status_code == 200, r.text
    assert look(env, h, eid, joia(**who)).status_code == 409 and look(env, h, open_visit(env, h, pid), joia(**who)).status_code == 200


def test_a_token_of_somebody_else_or_made_up(env, h):
    pid, who = patient(env, h)
    eid = open_visit(env, h, pid)
    t = look(env, h, eid, joia(**who)).json()["token"]
    for bad in (t[:-3] + "AAA", "x", look(env, h, eid, joia(**who), role="provider").json()["token"], h["technician"]["Authorization"].split()[1]):
        assert put(env, h, eid, iop_od="19", machine=bad).status_code == 409
    assert env["client"].get("/auth/me", headers={"Authorization": f"Bearer {t}"}).status_code == 401      # and it signs nobody in
    assert look(env, h, eid, b"<a>" + b"x" * mf.MAX_BYTES + b"</a>").status_code == 413
    owner(env, "UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = %s", eid)
    assert look(env, h, eid, joia(**who)).status_code == 409


# ---------- found by the separate reviewer ----------

def test_the_unit_wherever_it_stands():
    refused(joia(r=([25], 25), l=None, pa="25,3"), "do not agree")      # a decimal comma
    refused(joia(r=([25], 25), l=None, pa="n/a"), "do not agree")
    refused(nidek(r=([25], 25)).decode("utf-16").replace("<kPa>3.3</kPa>", "<kPa>2.53</kPa>").encode("utf-16"), "do not agree")      # 2.53 kPa are 19
    refused(nidek().decode("utf-16").replace("<kPa>2.0</kPa>", "", 1).encode("utf-16"), "do not agree")      # which of them is missing?
    refused(joia().replace(b'<nsTM:List No="1">', b'<nsTM:List No="1" unit="hPa">', 1), "hPa")
    refused(joia().replace(b"<nsTM:R>", b'<nsTM:R Units="hPa">'), "hPa")
    refused(joia().replace(b"Measure type=", b"Measure unit=\"hPa\" type=", 1), "hPa")
    refused(nidek().decode("utf-16").replace("</kPa>", "</kPa><mmHg></mmHg><kPa>5.33</kPa>", 1).encode("utf-16"), "in pascals only")
    refused(joia().replace(b'unit="mmHg"', b'units="hPa"'), "hPa")


def test_the_birthday_and_the_name_the_file_does_hold():
    """"The file holds no birth date" was said of one in another order, and a father's file got its tick."""
    for dob in ("12/25/1990", "1990-12-25T00:00:00", "25.12.1990"):
        with pytest.raises(mf.Refused, match="birth date"):
            whose(dob=dob)
    assert whose(dob="03/14/1957") == (True, "") and whose(dob="1957-03-14T00:00:00") == (True, "")
    assert mf.whose(mf.read(joia(dob="03/04/1957"))["ident"], "Ada", "Synthetic", dt.date(1957, 3, 4)) == (False, "The birth date in the file could not be compared.")
    assert "could not be compared" in whose(first="太郎", last="山田")[1] and "holds no" not in whose(first="太郎", last="山田")[1]
    at = b"<nsCommon:DOB>"
    look_at = lambda extra, **kw: mf.whose(mf.read(joia(**kw).replace(at, extra + at))["ident"], "Ada", "Synthetic", dt.date(1957, 3, 14))      # noqa: E731
    assert look_at(b"<nsCommon:Name>Otto Other</nsCommon:Name>") == (False, "Another box of the file holds words that are not this patient's name.")
    assert look_at(b"<nsCommon:Name>Ada Synthetic</nsCommon:Name>") == (True, "") == look_at(b"<nsCommon:Name>Ada B. Synthetic</nsCommon:Name>")
    assert not look_at(b"<nsCommon:NameJ1>OTTO SYNTHETIC</nsCommon:NameJ1>")[0]      # a relative
    assert not mf.whose(mf.read(joia().replace(b"<nsCommon:No.>0001", b"<nsCommon:No.>Otto Other"))["ident"], "Ada", "Synthetic", dt.date(1957, 3, 14))[0]
    assert "in a box" in look_at(b"<nsCommon:Name>Otto Other</nsCommon:Name>", first="", last="", dob="")[1]


def test_a_second_patient_in_the_file():
    for where in (b"</nsTM:TM>", b"</Ophthalmology>"):
        refused(joia().replace(where, b"<Patient><LastName>Other</LastName></Patient>" + where), "more than one patient")


def test_words_in_the_box_for_the_number_are_never_shown(env, h):
    for n in ("Otto Beispiel 1949", "BEISPIEL", "O.Beispiel"):
        f = mf.read(joia(number=n, first="", last="", dob=""))
        assert f["number"] == "" and "in a box" in mf.whose(f["ident"], "Ada", "Synthetic", T)[1]
    assert [mf.read(joia(number=n))["number"] for n in ("0001", "A-4711", "MRN 12")] == ["0001", "A-4711", "MRN 12"]
    for n in ("12/25/1990", "A12B77", "GLAUC-0012"):      # a birthday is not shown; an ordinary number is no reason to ask
        f = mf.read(joia(number=n))
        assert f["number"] == "" and mf.whose(f["ident"], "Ada", "Synthetic", dt.date(1957, 3, 14)) == (True, "")
    pid, who = patient(env, h)
    eid = open_visit(env, h, pid)
    r = look(env, h, eid, joia(**{**who, "first": "", "last": "", "dob": "", "number": "Otto Beispiel 1949"}))
    assert r.status_code == 200 and "Beispiel" not in r.text
    got = look(env, h, eid, joia(**{**who, "first": "", "last": "", "dob": "", "number": "4711"})).json()
    assert "4711" in got["doubts"][0] and put(env, h, eid, iop_od="19", iop_os="18", machine=got["token"], checked=True).status_code == 200
    assert "4711" not in found(env, eid)["machine_od"] and "does not say whose" in found(env, eid)["machine_od"]      # another clinic's or person's number is not kept


def test_an_average_far_from_its_readings_and_a_mark_of_the_machine():
    f = mf.read(joia(r=([10, 10, 40], 39)))["eyes"]["OD"]
    assert f["value"] == 39 and "far from its readings" in f["doubt"] and "doubt" not in mf.read(joia(r=([14, 15, 22], 15)))["eyes"]["OD"]
    f = mf.read(joia(r=([55], 55)).replace(b"</nsTM:List>", b"<nsTM:Reliability>Low</nsTM:Reliability><nsTM:ConfidenceIndex>95</nsTM:ConfidenceIndex><nsTM:Operator>Otto Other</nsTM:Operator><nsTM:Errors><nsTM:Error>99</nsTM:Error></nsTM:Errors></nsTM:List>", 1))["eyes"]["OD"]
    assert f["text"] == "55, average 55; also Error 99, Reliability Low"      # the operator's name never reaches the chart
    f = mf.read(joia(r=([55], 55)).replace(b"</nsTM:List>", b"<nsTM:Error>Otto Other</nsTM:Error></nsTM:List>", 1))["eyes"]["OD"]
    assert f["text"] == "55, average 55; also Error (see the machine)"
    assert "far apart" in mf.read(joia(r=([10, 10, 40], None)))["eyes"]["OD"]["doubt"] 


def test_a_file_made_to_keep_the_server_busy():
    import time
    t = time.monotonic()
    refused(("<a>\U0001f600" + "x" * 1_900_000 + "<b/>x" * 19_990 + "</a>").encode(), "No eye pressure")
    assert time.monotonic() - t < 2


def test_a_file_for_each_eye(env, h):
    pid, who = patient(env, h)
    eid, later = open_visit(env, h, pid), (dt.datetime.combine(who["day"], dt.time.fromisoformat(who["time"])) - dt.timedelta(seconds=1)).time().isoformat()
    right, left = joia(**who, l=None), joia(**{**who, "time": later}, r=None)
    a, b = look(env, h, eid, right).json()["token"], look(env, h, eid, left).json()["token"]
    assert put(env, h, eid, iop_od="19", iop_os="18", machine=[a, b]).status_code == 200
    row = found(env, eid)
    assert row["machine_od"] and row["machine_os"] and row["machine_file_od"] != row["machine_file_os"]
    other = open_visit(env, h, pid)
    assert look(env, h, other, right).status_code == 409 and look(env, h, other, left).status_code == 409      # before, only the last one was remembered


def test_two_files_with_the_same_number_for_one_eye(env, h):
    """Which file an eye was credited to was left to chance; the other one could then be used for somebody else."""
    for _ in range(6):
        pid, who = patient(env, h)
        eid = open_visit(env, h, pid)
        both, left = look(env, h, eid, joia(**who)).json(), look(env, h, eid, joia(**{**who, "machine": uuid.uuid4().hex}, r=None, l=([18], 18))).json()
        assert put(env, h, eid, iop_od="19", iop_os="18", machine=[both["token"], left["token"]], eyes=(["OD"], ["OS"])).status_code == 200
        assert found(env, eid)["machine_os"].endswith(left["eyes"]["OS"]["text"]) and found(env, eid)["machine_file_os"] != found(env, eid)["machine_file_od"]


def test_a_chart_that_was_corrected_meanwhile(env, h):
    pid, who = patient(env, h)
    eid = open_visit(env, h, pid)
    t = look(env, h, eid, joia(**who)).json()["token"]
    r = env["client"].post(f"/patients/{pid}/correct", headers=h["frontdesk"], json=change({"first_name": "Ada", "last_name": who["last"], "dob": "1957-03-14", "sex": None}, dob="1961-01-01"))
    assert r.status_code == 200, r.text
    r = put(env, h, eid, iop_od="19", iop_os="18", machine=t)
    assert r.status_code == 409 and "name or birthday was changed" in r.json()["detail"]


def test_a_second_visit_on_one_day(env, h):
    pid, who = patient(env, h)
    open_visit(env, h, pid)
    now = dt.datetime.now(dt.timezone.utc)
    if now.hour:
        got = look(env, h, open_visit(env, h, pid), joia(**{**who, "time": "00:00:01"})).json()
        assert "another visit that day" in " ".join(got["doubts"])


def test_thousands_of_files_whose_truth_is_known():
    """Eyes in any order, readings that fail, an autorefractor's own R and L beside them, pascals that agree: the right number in the right eye, or none."""
    r = random.Random(11)
    for _ in range(3000):
        truth = {e: [r.randint(5, 60)] for e in "RL" if r.random() < 0.85}
        for x in truth.values():
            x += [max(5, x[0] + r.randint(-2, 2)) for _ in range(r.randint(0, 3))]
        avg = {e: round(sum(x) / len(x), 1) for e, x in truth.items()}
        pa = r.random() < 0.5
        one = lambda e: f"<nsTM:{e}>" + "".join(f'<nsTM:List No="{i}">{iop(v, pa=f"{v * 1.33322:.1f}" if pa else "")}</nsTM:List>' for i, v in enumerate(truth[e])) + f"<nsTM:Average>{iop(avg[e])}</nsTM:Average></nsTM:{e}>"      # noqa: E731
        order = list(truth)
        r.shuffle(order)
        ref = '<Measure type="REF"><REF><R><List><Sphere>44</Sphere></List></R><L><List><Sphere>45</Sphere></List></L></REF></Measure>' if r.random() < 0.5 else ""
        data = joia(r=None, l=None).decode().replace("</nsTM:TM>", "".join(map(one, order)) + "</nsTM:TM>").replace("</Ophthalmology>", ref + "</Ophthalmology>").encode()
        if truth:
            assert nums(data) == {eye: int(avg[e] + 0.5) if e in truth else None for e, eye in mf.EYES.items()}
        else:
            refused(data, "no pressure reading")
