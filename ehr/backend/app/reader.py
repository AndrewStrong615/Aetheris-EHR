"""Free wording for the assistant, read by an AI model on a server the clinic controls. Off unless ASSISTANT_MODEL_URL is set.

  POST /assistant/read   {"words": "could you squeeze Nora in on Friday around 3"} -> {"line": "book Nora on Friday at 3"}

The model is a translator: it says the same thing in the assistant's own wording, or "none". It answers no question about a patient, sees no record (only the words that were typed or said)
and stores nothing. What it wrote is checked word by word in the page (web/lib/assistant/reader.ts), and then the EHR's own rules, cards and presses decide, as for typed words.

The same code for both kinds of server; only the address differs (ehr/docs/ASSISTANT_SERVER.md):
  a computer in the clinic      ASSISTANT_MODEL_URL=http://localhost:8080 (on the EHR's own machine) or https://model.clinic.lan
  a private cloud server        ASSISTANT_MODEL_URL=https://..., ASSISTANT_MODEL_KEY=..., rented by the clinic under a signed BAA
It speaks the common "chat completions" form that llama.cpp, vLLM and Ollama offer. The words can name a patient, so they travel encrypted unless they stay on this machine, a redirect to
another address is refused, and neither the words nor the answer are ever written to a log."""
import http.client
import ipaddress
import json
import logging
import os
import socket
import ssl
import threading
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import auth
from .main import app

log = logging.getLogger("reader")
PROMPT = json.loads((Path(__file__).parent / "reader_prompt.json").read_text())
SHOTS = [m for said, line in PROMPT["shots"] for m in ({"role": "user", "content": said}, {"role": "assistant", "content": line})]
AT_ONCE = threading.BoundedSemaphore(4)      # a stuck model server must not hold every thread of the EHR
MOST = 4096                                  # bytes of an answer that are read at all


def url() -> str:
    return os.environ.get("ASSISTANT_MODEL_URL", "").strip().rstrip("/")


def _seconds() -> float:
    return float(os.environ.get("ASSISTANT_MODEL_SECONDS", "8"))


def _here(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def problems() -> list[str]:
    """Why this setting must not be used (config.problems)."""
    if not url():
        return []
    out, wrong = [], ["ASSISTANT_MODEL_URL must be an address like https://model.clinic.lan"]
    try:
        at = urlsplit(url())
        at.port      # "localhost:abc" is refused here, not at every question
    except ValueError:
        return wrong
    if at.scheme not in ("http", "https") or not at.hostname or at.query or at.fragment or at.username or not url().isascii() or any(c.isspace() for c in url()):
        return wrong
    if at.scheme == "http" and not _here(at.hostname):
        out.append("ASSISTANT_MODEL_URL must begin with https:// unless the model runs on this machine: the words can name a patient")
    if not _here(at.hostname) and os.environ.get("APP_MODE") == "production" and os.environ.get("ASSISTANT_MODEL_OURS") != "1":
        out.append("production needs ASSISTANT_MODEL_OURS=1: confirm that this server is the clinic's own, or rented under a signed BAA that covers patient information, and no AI company's")
    if (ca := os.environ.get("ASSISTANT_MODEL_CA")) and not Path(ca).is_file():
        out.append("ASSISTANT_MODEL_CA must be a certificate file")
    try:
        if not 1 <= _seconds() <= 60:
            raise ValueError
    except ValueError:
        out.append("ASSISTANT_MODEL_SECONDS must be 1-60")
    return out


def _cut(conn: http.client.HTTPConnection, late: threading.Event, line: list) -> None:
    late.set()
    try:
        for sock in line or [conn.sock]:      # http.client forgets its socket as soon as an answer without a length begins, and goes on reading from it
            if sock:
                sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def _post(to: str, body: dict, key: str, seconds: float) -> dict:
    """One question to exactly that address: http.client follows no redirect and asks no proxy. After `seconds` the line is cut, however slowly the other side goes on sending."""
    at = urlsplit(to)
    if at.scheme == "https":      # a certificate the clinic made itself is trusted for this one server only, not for the whole EHR
        conn = http.client.HTTPSConnection(at.hostname, at.port, timeout=seconds, context=ssl.create_default_context(cafile=os.environ.get("ASSISTANT_MODEL_CA") or None))
    else:
        conn = http.client.HTTPConnection(at.hostname, at.port, timeout=seconds)
    late, line = threading.Event(), []
    end = threading.Timer(seconds, _cut, (conn, late, line))
    end.daemon = True
    end.start()
    try:
        conn.connect()
        line.append(conn.sock)
        if late.is_set():      # it was cut before there was a line to cut
            raise TimeoutError
        conn.request("POST", at.path, json.dumps(body).encode(), {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})})
        r = conn.getresponse()
        if r.status != 200:
            raise OSError("not an answer")
        got = r.read(MOST * 4)
        if late.is_set():
            raise TimeoutError
        return json.loads(got)
    finally:
        end.cancel()
        conn.close()


class Words(BaseModel):
    model_config = ConfigDict(extra="forbid")
    words: str = Field(min_length=1, max_length=220)      # one sentence, as reader.ts `readable`


@app.post("/assistant/read")
def read(b: Words, user=Depends(auth.require_role("provider", "technician", "frontdesk", "biller", "admin"))):
    if not url() or problems():
        raise HTTPException(404, "no model server is set up")
    if not AT_ONCE.acquire(timeout=0.5):
        raise HTTPException(503, "The model server is busy.")
    try:
        got = _post(url() + "/v1/chat/completions", {
            "model": os.environ.get("ASSISTANT_MODEL_NAME", "reader"), "temperature": 0, "max_tokens": 60, "stop": ["\n"],
            "messages": [{"role": "system", "content": PROMPT["system"]}, *SHOTS, {"role": "user", "content": " ".join(b.words.split())}]}, os.environ.get("ASSISTANT_MODEL_KEY", ""), _seconds())
        line = got["choices"][0]["message"]["content"]
        return {"line": " ".join(str(line or "none").split())[:200]}
    except Exception as exc:      # noqa: BLE001: whatever a broken server sends (half a status line, JSON a thousand levels deep), an error of ours could quote the words in a log
        log.warning("the model server did not answer: %s", type(exc).__name__)      # never the words, and never the error's text: it can quote them
        raise HTTPException(503, "The model server did not answer.") from None
    finally:
        AT_ONCE.release()
