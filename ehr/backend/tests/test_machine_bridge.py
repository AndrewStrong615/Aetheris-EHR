"""The program between the eye machines and the EHR (ehr/bridge), over real DICOM and real HTTP: a made-up machine asks who is here, sends its pictures, and hears "stored" only when they are."""
import json
import pathlib
import socket
import sys
import threading
import time
import types

import psycopg
import pytest

from app import machine_pictures as mp, main
from tests.test_machine_pictures import chart, held, key, now, patient, room, store, visit  # noqa: F401
from tests.test_phase1 import env, login, pytestmark  # noqa: F401

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "bridge"))
import bridge as br  # noqa: E402
import fake_machine as fm  # noqa: E402


def free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def line(env, key, tmp_path_factory):  # noqa: F811
    import uvicorn
    port, d = free(), tmp_path_factory.mktemp("bridge")
    server = uvicorn.Server(uvicorn.Config(main.app, port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(.05)
    example = json.loads((pathlib.Path(br.__file__).parent / "bridge.example.json").read_text())
    (d / "machine.key").write_text(key + "\n")
    (d / "bridge.json").write_text(json.dumps({**example, "ehr": f"http://127.0.0.1:{port}", "port": free(), "machines": [*example["machines"], {"ae_title": "ELSEWHERE", "address": "10.1.2.3", "name": "Another address"}]}))
    c, said = br.settings(str(d / "bridge.json")), []
    b = br.Bridge(c, said.append)
    scp = b.start(block=False)
    yield {"to": ("127.0.0.1", c["port"]), "bridge": b, "said": said, "dir": d}
    scp.shutdown()
    server.should_exit = True


@pytest.fixture(autouse=True)
def its_clock(room, monkeypatch):  # noqa: F811
    """The made-up machine stands in the clinic, so its clock shows the clinic's time."""
    monkeypatch.setattr(fm, "dt", types.SimpleNamespace(datetime=types.SimpleNamespace(now=now), timedelta=fm.dt.timedelta))


@pytest.fixture
def h(env):  # noqa: F811
    return login(env["client"], "technician@demo.example")


def test_from_the_list_to_the_chart(env, h, line):  # noqa: F811
    """The patient is chosen from the list, nothing is typed: eight pictures, all on the visit, and no name in what the program prints."""
    p = patient(env, first="Zoë")
    e = visit(env, p)
    [w] = fm.worklist(line["to"], p["last"][:9].lower() + "*") if len(fm.worklist(line["to"], p["last"])) != 1 else fm.worklist(line["to"], p["last"])
    assert w["name"] == f"{p['last']}^Zoë" and mp.chart_of(w["number"]) == p["id"]
    for kind, (_, _, me) in fm.KINDS.items():
        assert fm.send(line["to"], [fm.picture(kind, eye, w, study=w["study"], seed=n) for n, eye in enumerate("RL")], me) == [0, 0], line["said"]
    got = chart(env, h, p)
    assert sorted((s["kind"], s["eye"]) for s in got) == sorted((k, e_) for k in fm.KINDS for e_ in ("OD", "OS")) and {s["encounter_id"] for s in got} == {e} and not held(env, h, p)
    assert {s["sent_by"] for s in got} == {"OCT room 2", "Fundus camera", "Visual field room"}
    assert "MD -4.2 dB" in next(s for s in got if s["kind"] == "visual_field")["instances"][0]["metadata"]["VisualField"]
    assert p["last"] not in " ".join(line["said"])


def test_a_typed_name_waits_and_the_machine_hears_stored(env, h, line):  # noqa: F811
    p = patient(env)
    visit(env, p)
    assert fm.send(line["to"], [fm.picture("oct_macula", "R", {"name": p["last"] + "^Norah", "dob": p["dob"].replace("-", "")})]) == [0]
    assert len(held(env, h, p)) == 1 and not chart(env, h, p)


def test_who_may_speak(env, line):  # noqa: F811
    p = {"name": "Nobody^Here", "dob": "19500101"}
    assert fm.worklist(line["to"], me="STRANGER") is None and fm.send(line["to"], [fm.picture("oct_macula", "R", p)], "STRANGER") == [None]
    assert fm.worklist(line["to"], me="ELSEWHERE") is None and fm.send(line["to"], [fm.picture("oct_macula", "R", p)], "ELSEWHERE") == [0x0124]
    with psycopg.connect(env["owner"]) as c:
        assert c.execute("SELECT count(*) FROM imaging_arrivals WHERE said_family = 'Nobody'").fetchone()[0] == 0


def test_stored_only_when_it_is(env, line, monkeypatch):  # noqa: F811
    pic = lambda **k: fm.picture("oct_macula", "R", {"name": "Lost^Line", "dob": "19500101"}, **k)      # noqa: E731
    assert fm.send(line["to"], [pic(Modality="CT")]) == [0xC000]      # never worth another try
    b = line["bridge"]
    for status, answer in ((0, None), (503, None), (401, None), (404, None), (409, None), (200, {"status": "filed"}), (201, None), (201, {"status": "?"})):
        with monkeypatch.context() as m:
            m.setattr(b, "ask", lambda *a, **k: (status, answer))
            assert fm.send(line["to"], [pic()]) == [0xA700]
            if status != 200:
                assert fm.worklist(line["to"]) is None
    with monkeypatch.context() as m:
        m.setitem(b.c, "ehr", f"http://127.0.0.1:{free()}")      # nobody answers there
        assert fm.send(line["to"], [pic()]) == [0xA700]


def test_settings_that_would_open_it_to_the_world_are_refused(line):  # noqa: F811
    good = json.loads((line["dir"] / "bridge.json").read_text())
    for change in ({"listen": "0.0.0.0"}, {"listen": "::"}, {"listen": "8.8.8.8"}, {"ehr": "http://ehr.example"}, {"machines": []}):
        (line["dir"] / "bad.json").write_text(json.dumps({**good, **change}))
        with pytest.raises(SystemExit):
            br.settings(str(line["dir"] / "bad.json"))
