"""The one door to Claude (Anthropic's API), for the note maker (scribe.py), the listening mode (ambient/claude.py) and the assistant's conversation (converse.py).

The key stands in ANTHROPIC_API_KEY on the server (ehr/backend/.env, which git ignores; `python -m app.connect_claude` writes it). It is never sent to a browser, never in an answer and never in a log.
Requests go to Anthropic's own address and nowhere else, whatever ANTHROPIC_BASE_URL says in the shell this was started from: the words are patients' words.
Anthropic is an outside company. With real patients that needs a signed agreement (BAA) first: production refuses to start without AI_PHI_APPROVED=1 (config.problems)."""
import logging
import os

URL = "https://api.anthropic.com"
# a declined request is tried again by Anthropic's own fallback model, on their side
FALLBACK = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
# dollars per million tokens (platform.claude.com, December 2026): input, output, read from the cache, written into it
PRICES = {"claude-opus-5-6": (4, 20, 0.2, 5), "claude-opus-5-5": (4, 20, 0.2, 5), "claude-sonnet-5-6": (2, 10, 0.1, 2.5), "claude-sonnet-5-5": (2, 10, 0.1, 2.5)}


class NoKey(Exception):
    """ANTHROPIC_API_KEY is not set on this server."""


def key() -> str:
    return os.environ.get("ANTHROPIC_API_KEY", "").strip()


def client(timeout: float, max_retries: int = 2):
    import anthropic      # only needed where Claude is used
    logging.getLogger("anthropic").setLevel(logging.WARNING)      # at its debug level (ANTHROPIC_LOG) it writes whole requests into the log
    if not key():
        raise NoKey("ANTHROPIC_API_KEY is not set on this server")
    return anthropic.Anthropic(api_key=key(), base_url=URL, timeout=timeout, max_retries=max_retries)


def cost(model: str, usage) -> float:
    """In dollars, by the list prices above; a model that is not there counts as the dearest one."""
    i, o, r, w = PRICES.get(model) or PRICES["claude-opus-5-6"]
    n = lambda k: getattr(usage, k, None) or 0      # noqa: E731
    return (n("input_tokens") * i + n("output_tokens") * o + n("cache_read_input_tokens") * r + n("cache_creation_input_tokens") * w) / 1e6


def why(exc: Exception) -> tuple[str, bool]:
    """In plain words why Claude did not answer, and whether asking again may help. Never Anthropic's own text: it can quote the request."""
    import anthropic
    said = str(getattr(exc, "message", "") or "").lower()      # only looked at, never repeated
    status = getattr(exc, "status_code", None)
    if isinstance(exc, NoKey):
        return "No Claude key is set on this server.", False
    if status == 402 or "credit balance" in said:
        return "The clinic's Claude account has no credit left. Somebody has to add some in the Claude Console.", False
    if isinstance(exc, anthropic.AuthenticationError):
        return "Claude did not accept the key that is set on this server.", False
    if "data retention" in said or "zero data" in said:
        return "This Claude model needs an account with 30-day data retention.", False
    if status in (403, 404):
        return "The key on this server may not use this Claude model.", False
    if status == 429:
        return ("The spending limit of the clinic's Claude account is reached.", False) if "usage limit" in said or "spend" in said else ("Claude is asked too often just now. Wait a minute and ask again.", True)
    if status == 413 or "prompt is too long" in said:
        return "That was too much to read at once. Begin a new conversation and ask again.", False
    if isinstance(exc, anthropic.APITimeoutError):
        return "Claude did not answer in time. Ask again.", True
    if isinstance(exc, anthropic.APIConnectionError):
        return "Claude cannot be reached from this server. Check its internet connection.", True
    if status and status >= 500:
        return "Claude is overloaded just now. Ask again in a moment.", True
    return "Claude could not work with that. Begin a new conversation and ask again.", False
