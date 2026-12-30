"""Free wording for the assistant, read by an AI model on a server the clinic controls. Off unless ASSISTANT_MODEL_URL is set.

  POST /assistant/read   {"words": "could you squeeze Nora in on Friday around 3"} -> {"line": "book Nora on Friday at 3"}

The model is a translator: it says the same thing in the assistant's own wording, or "none". It answers no question about a patient, sees no record (only the words that were typed or said)
and stores nothing. What it wrote is checked word by word in the page (web/lib/assistant/reader.ts), and then the EHR's own rules, cards and presses decide, as for typed words.

The same code for both kinds of server; only the address differs (ehr/docs/ASSISTANT_SERVER.md):
  a computer in the clinic      ASSISTANT_MODEL_URL=http://localhost:8080 (on the EHR's own machine) or https://model.clinic.lan
  a private cloud server        ASSISTANT_MODEL_URL=https://..., ASSISTANT_MODEL_KEY=..., rented by the clinic under a signed BAA
It speaks the common "chat completions" form that llama.cpp, vLLM and Ollama offer. The words can name a patient, so they travel encrypted unless they stay on this machine, a redirect to
another address is refused, and neither the words nor the answer are ever written to a log."""
import ipaddress
import json
import logging
import os
import threading
import urllib.error
import urllib.request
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
    out, at = [], urlsplit(url())
    if at.scheme not in ("http", "https") or not at.hostname or at.query or at.username:
        return ["ASSISTANT_MODEL_URL must be an address like https://model.clinic.lan"]
    if at.scheme == "http" and not _here(at.hostname):
        out.append("ASSISTANT_MODEL_URL must begin with https:// unless the model runs on this machine: the words can name a patient")
    try:
        if not 1 <= _seconds() <= 60:
            raise ValueError
    except ValueError:
        out.append("ASSISTANT_MODEL_SECONDS must be 1-60")
    return out


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):      # never somewhere else than the address the administrator wrote
        return None


# No proxy from the environment either: the words go straight to that address
_open = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay).open


def _post(to: str, body: dict, key: str, seconds: float) -> dict:
    ask = urllib.request.Request(to, json.dumps(body).encode(), {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})})
    with _open(ask, timeout=seconds) as r:
        return json.loads(r.read(MOST * 4))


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
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:      # URLError and a timeout are OSErrors
        log.warning("the model server did not answer: %s", type(exc).__name__)      # never the words, and never the error's text: it can quote them
        raise HTTPException(503, "The model server did not answer.") from None
    finally:
        AT_ONCE.release()
