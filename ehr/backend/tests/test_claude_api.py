"""The connection to Claude (app/claude_api.py, scribe.py, connect_claude.py). Nothing here ever reaches Anthropic: a stand-in answers inside the SDK's own line."""
import json
import logging

import anthropic
import httpx2 as httpx
import pytest

from app import claude_api, connect_claude, converse, scribe

REAL = anthropic.Anthropic
KEY = "sk-ant-not-a-real-key-000000"


@pytest.fixture
def line(monkeypatch):
    """`say` = what Anthropic answers: (status, body) per request; `got` = the requests."""
    class Line:
        say, got = [], []

        def __call__(self, request):
            Line.got.append(request)
            status, body = Line.say.pop(0)
            return httpx.Response(status, **({"content": body, "headers": {"content-type": "text/event-stream"}} if isinstance(body, (bytes, str)) else {"json": body}))
    Line.say, Line.got = [], []
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: REAL(**{**kw, "max_retries": 0}, http_client=anthropic.DefaultHttpxClient(transport=httpx.MockTransport(Line()))))
    return Line


def message(content, stop="end_turn", model="claude-sonnet-5-5"):
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": model, "content": content, "stop_reason": stop, "stop_sequence": None, "usage": {"input_tokens": 1000, "output_tokens": 100}}


NOTE = {"findings": [{"field": "cornea_od", "text": "clear"}, {"field": "lens_od", "text": "2+ NS"}, {"field": "lens_od", "text": "trace PSC"}, {"field": "macula_od", "text": "  "}, {"field": "assessment_text", "text": "Cataract OD"}],
        "billing": {"visit_code": {"code": "92012", "description": "Eye exam", "modifiers": []}, "procedures": [], "diagnostics": [], "icd10_codes": [{"code": "H25.11", "description": "Cataract", "eye": "OD"}], "ncci_flags": []},
        "evidence": [{"field": "lens_od", "quote": "2+ NS"}], "review": [{"kind": "missing", "field": "", "message": "no plan"}], "orders": [{"kind": "imaging", "title": "OCT macula", "eye": "OD"}], "medications": [{"name": "timolol", "eye": "OD", "sig": "daily"}], "follow_up": ""}


def _count(schema):
    """Optional fields and fields of several types, as the API counts them: at most 24 and 16."""
    optional = union = 0
    for x in _all(schema):
        if isinstance(x, dict):
            optional += len(set(x.get("properties") or {}) - set(x.get("required") or [])) if x.get("type") == "object" else 0
            union += "anyOf" in x or isinstance(x.get("type"), list)
    return optional, union


def _all(x):
    yield x
    for y in x.values() if isinstance(x, dict) else x if isinstance(x, list) else ():
        yield from _all(y)


def test_a_note_goes_there_and_back(line, monkeypatch):
    monkeypatch.setenv("SCRIBE_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://somewhere.else.example")      # a shell that points elsewhere: patients' words go to Anthropic all the same
    line.say = [(200, message([{"type": "text", "text": json.dumps(NOTE)}]))]
    out = scribe._claude("Cornea clear OD. Lens OD 2+ NS, trace PSC. Assessment: cataract OD.", {})
    r = line.got[0]
    assert r.url.host == "api.anthropic.com" and KEY in (r.headers.get("authorization", "") + r.headers.get("x-api-key", ""))
    body = json.loads(r.content)
    optional, union = _count(body["output_config"]["format"]["schema"])
    assert optional <= 24 and union <= 16      # ScribeResult itself has 39 and 35: the API refused every note
    assert "temperature" not in body and "thinking" not in body
    assert out.findings.cornea_od == "clear" and out.findings.lens_od == "2+ NS; trace PSC" and out.findings.macula_od is None and out.follow_up is None
    assert out.review[0].field is None and out.medications[0].name == "timolol" and out._served_by == "claude-sonnet-5-5"


def test_half_a_note_is_no_note(line):
    for stop in ("max_tokens", "schema_enforcement_failed"):
        line.say = [(200, message([{"type": "text", "text": json.dumps(NOTE)}], stop))]
        with pytest.raises(scribe.ScribeError) as e:
            scribe._claude("x", {})
        assert e.value.kind == "invalid_output"


def test_every_field_the_model_may_fill_exists_and_the_others_do_not():
    assert set(scribe.Exam.model_fields) - set(scribe.WIRE_FIELDS) == {"refraction_od", "refraction_os", "test_results"}


@pytest.mark.parametrize("status,said,words", [(400, "Your credit balance is too low to access the Anthropic API.", "no credit left"), (401, "invalid x-api-key", "did not accept the key"), (404, "model: x", "may not use"), (529, "Overloaded", "overloaded"), (429, "rate", "too often"),
                                               (400, "prompt is too long: Zebediah", "too much"), (400, "messages.1: Zebediah", "could not work"), (400, "requires 30 days of data retention", "retention")])
def test_why_is_plain_and_never_quotes(line, status, said, words):
    line.say = [(status, {"type": "error", "error": {"type": "x", "message": said}})]
    with pytest.raises(Exception) as e:
        claude_api.client(5).models.retrieve("claude-opus-5-6")
    why, _ = claude_api.why(e.value)
    assert words in why and "Zebediah" not in why and KEY not in why


def test_no_key_no_call(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "somebody's own sign-in")
    with pytest.raises(claude_api.NoKey):
        claude_api.client(5)
    with pytest.raises(scribe.ScribeError, match="No Claude key"):
        scribe._claude("x", {})


def test_whole_requests_are_never_logged(line, caplog, monkeypatch):
    logging.getLogger("anthropic").setLevel(logging.DEBUG)      # as ANTHROPIC_LOG=debug does
    line.say = [(200, message([{"type": "text", "text": json.dumps(NOTE)}]))]
    with caplog.at_level(logging.DEBUG, logger="root"):
        scribe._claude("Zebediah has a cataract", {})
    assert "Zebediah" not in caplog.text and KEY not in caplog.text


def test_the_command_that_connects(line, tmp_path, monkeypatch):
    env, said = tmp_path / ".env", []
    monkeypatch.setattr(connect_claude, "ENV", env)
    run = lambda *a, key=KEY: connect_claude.main(list(a), ask=lambda _: key, say=said.append)      # noqa: E731
    assert run() == 1 and "Set the EHR up first" in said[-1]
    was = "# mine\nJWT_SECRET=abc=def\nSCRIBE_PROVIDER=mock\n#ASSISTANT_PROVIDER=\nSCRIBE_PROVIDER=mock\n"
    env.write_text(was)
    assert run(key="hello") == 1 and env.read_text() == was and not line.got
    line.say = [(401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid"}})]
    assert run() == 1 and env.read_text() == was and "did not accept" in said[-1]
    model = {"type": "model", "id": "x", "display_name": "x", "created_at": "2026-12-01T00:00:00Z"}
    line.say = [(200, model), (200, model)]
    assert run() == 0
    assert env.read_text() == f"# mine\nJWT_SECRET=abc=def\nSCRIBE_PROVIDER=anthropic\n#ASSISTANT_PROVIDER=\nASSISTANT_PROVIDER=anthropic\nANTHROPIC_API_KEY={KEY}\n"
    assert all(r.method == "GET" for r in line.got) and not any(KEY in x for x in said)      # looked at, never asked: nothing was spent
    assert run("--off") == 0 and "SCRIBE_PROVIDER=mock\n" in env.read_text() and KEY not in env.read_text()


def test_settings_that_cannot_be_right_are_refused(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert converse.problems() == [] and not converse.on()
    monkeypatch.setenv("ASSISTANT_PROVIDER", "claude")
    assert "must be anthropic" in converse.problems()[0]
    monkeypatch.setenv("ASSISTANT_PROVIDER", "anthropic")
    assert "needs ANTHROPIC_API_KEY" in converse.problems()[0] and not converse.on()
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    assert converse.on()
    for name, bad in (("ASSISTANT_MODEL_URL", "http://localhost:8080"), ("ASSISTANT_CLAUDE_MODEL", "claude-opus-9"), ("ASSISTANT_DOLLARS_A_DAY", "0"), ("ASSISTANT_DOLLARS_A_DAY", "nan"), ("ASSISTANT_DOLLARS_A_DAY", "much")):
        with monkeypatch.context() as m:
            m.setenv(name, bad)
            assert converse.problems() and not converse.on(), (name, bad)
