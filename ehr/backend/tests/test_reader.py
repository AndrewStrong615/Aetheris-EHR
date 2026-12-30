"""Free wording read by a model on the clinic's own server (app/reader.py): off by default, only the words go out, nothing of them into a log."""
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app import reader
from tests.test_chart_access import heads, owner
from tests.test_phase1 import env  # noqa: F401  (env is a fixture)

SECRET = "could you squeeze Zebediah in on Friday around 3"


@pytest.fixture
def server(monkeypatch):
    """A stand-in for the model's server: `say` is what it answers, `got` what it was asked."""
    class H(BaseHTTPRequestHandler):
        say, got, status, to = "book Zebediah on Friday at 3", [], 200, None

        def do_POST(self):
            H.got.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(302 if H.to else H.status)
            if H.to:
                self.send_header("Location", H.to)
            self.end_headers()
            self.wfile.write(H.say if isinstance(H.say, bytes) else json.dumps({"choices": [{"message": {"content": H.say}}]}).encode())

        def log_message(self, *a):
            pass
    H.got = []
    s = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("ASSISTANT_MODEL_URL", f"http://127.0.0.1:{s.server_port}/")
    yield H
    s.shutdown(); s.server_close()


def test_off_until_somebody_sets_an_address(env, monkeypatch):  # noqa: F811
    monkeypatch.delenv("ASSISTANT_MODEL_URL", raising=False)
    monkeypatch.setattr(reader, "_post", lambda *a: pytest.fail("asked without an address"))
    r = env["client"].post("/assistant/read", headers=heads(env, "provider")[0], json={"words": SECRET})
    assert r.status_code == 404
    assert env["client"].post("/assistant/read", json={"words": SECRET}).status_code in (401, 403)      # and nobody without a sign-in, whatever is set


@pytest.mark.parametrize("role", ["provider", "technician", "frontdesk", "biller", "admin"])
def test_only_the_words_go_out_and_one_line_comes_back(env, server, monkeypatch, caplog, role):  # noqa: F811
    monkeypatch.setenv("ASSISTANT_MODEL_KEY", "clinic-key")
    server.say = "book Zebediah on Friday at 3\nand then some more" * 20
    before = owner(env, "SELECT count(*) FROM audit_logs")
    h = heads(env, role)[0]
    with caplog.at_level(logging.DEBUG):
        r = env["client"].post("/assistant/read", headers=h, json={"words": f"  {SECRET} \n "})
    assert r.status_code == 200 and r.json()["line"].startswith("book Zebediah on Friday at 3") and len(r.json()["line"]) <= 200
    (path, headers, body), = server.got
    assert path == "/v1/chat/completions" and headers["Authorization"] == "Bearer clinic-key"
    assert body["messages"][-1] == {"role": "user", "content": SECRET} and body["temperature"] == 0
    assert body["messages"][0]["content"] == reader.PROMPT["system"]
    sent = json.dumps(body) + json.dumps(headers)
    clinic = str(owner(env, "SELECT clinic_id FROM users WHERE email = 'provider@demo.example'")[0][0])
    assert "@" not in sent and clinic not in sent      # no user, no clinic
    assert "Zebediah" not in caplog.text and owner(env, "SELECT count(*) FROM audit_logs")[0][0] >= before[0][0]


@pytest.mark.parametrize("bad", [b"not json " + SECRET.encode(), b"{}", b'{"choices": []}', b'{"choices": [{"message": null}]}', b"[1]", b""])
def test_a_broken_answer_is_a_plain_refusal_without_the_words(env, server, caplog, bad):  # noqa: F811
    server.say = bad
    with caplog.at_level(logging.DEBUG):
        r = env["client"].post("/assistant/read", headers=heads(env, "provider")[0], json={"words": SECRET})
    assert r.status_code == 503 and "Zebediah" not in r.text and "Zebediah" not in caplog.text


def test_errors_redirects_and_silence(env, server, monkeypatch):  # noqa: F811
    c, h = env["client"], heads(env, "provider")[0]
    server.status = 500
    assert c.post("/assistant/read", headers=h, json={"words": SECRET}).status_code == 503
    server.status, server.to = 200, reader.url() + "/elsewhere"      # the words go to the address the administrator wrote and nowhere else
    assert c.post("/assistant/read", headers=h, json={"words": SECRET}).status_code == 503 and all(p == "/v1/chat/completions" for p, _, _ in server.got)
    server.to = None
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1"); monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    assert c.post("/assistant/read", headers=h, json={"words": SECRET}).status_code == 200
    monkeypatch.setenv("ASSISTANT_MODEL_URL", "http://127.0.0.1:9")
    assert c.post("/assistant/read", headers=h, json={"words": SECRET}).status_code == 503
    for bad in ("", "x" * 221):
        assert c.post("/assistant/read", headers=h, json={"words": bad}).status_code == 422
    taken = [reader.AT_ONCE.acquire(blocking=False) for _ in range(4)]
    try:
        assert all(taken) and c.post("/assistant/read", headers=h, json={"words": SECRET}).status_code == 503      # and each request above gave its place back
    finally:
        for _ in taken:
            reader.AT_ONCE.release()


@pytest.mark.parametrize("url, fine", [("", True), ("http://localhost:8080", True), ("http://127.0.0.1:8080", True), ("http://[::1]:8080", True), ("https://model.clinic.lan", True), ("https://10.0.0.5:8443/", True),
                                       ("http://10.0.0.5:8080", False), ("http://model.clinic.lan", False), ("http://localhost.evil.example", False), ("ftp://x", False), ("model:8080", False), ("https://", False), ("https://a:b@x.example", False)])
def test_the_words_travel_encrypted_or_stay_on_the_machine(env, monkeypatch, url, fine):  # noqa: F811
    from app import config
    monkeypatch.setenv("ASSISTANT_MODEL_URL", url)
    assert (reader.problems() == []) is fine
    if not fine:
        assert any("ASSISTANT_MODEL_URL" in p for p in config.problems())
        assert env["client"].post("/assistant/read", headers=heads(env, "provider")[0], json={"words": SECRET}).status_code == 404


def test_the_time_limit_is_a_number(monkeypatch):
    monkeypatch.setenv("ASSISTANT_MODEL_URL", "http://localhost:8080")
    for bad in ("soon", "0", "61"):
        monkeypatch.setenv("ASSISTANT_MODEL_SECONDS", bad)
        assert reader.problems()
