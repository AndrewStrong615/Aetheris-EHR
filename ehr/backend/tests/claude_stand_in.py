"""A stand-in for Anthropic, for the browser script e2e/claude_real.js: `uvicorn tests.claude_stand_in:app` is the real API whose line to Anthropic ends right here, in this process. Nothing leaves it, nothing is paid.

It is no model: it does one fixed thing for a few known questions. But it is as strict as the real one where a mistake of ours would only be seen with a paid key: every call must have its result, and its "thinking" is
signed over everything that was said before it, so a conversation that was changed afterwards is refused."""
import hashlib
import json
import os
import time

import anthropic
import httpx2 as httpx


def sse(blocks, stop="tool_use", cut=False):
    """What Anthropic sends while Claude writes."""
    usage = {"input_tokens": 1000, "output_tokens": 1, "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 0}
    ev = [{"type": "message_start", "message": {"id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}}]
    for n, b in enumerate(blocks):
        start = {"thinking": {"type": "thinking", "thinking": "", "signature": ""}, "text": {"type": "text", "text": ""}, "tool_use": {**b, "input": {}}}.get(b["type"], b)
        ev.append({"type": "content_block_start", "index": n, "content_block": start})
        d = {"thinking": [{"type": "signature_delta", "signature": b.get("signature")}], "text": [*({"type": "text_delta", "text": t} for t in (b.get("text", "")[:5], b.get("text", "")[5:])), *({"type": "citations_delta", "citation": c} for c in b.get("citations", []))],
             "tool_use": [{"type": "input_json_delta", "partial_json": json.dumps(b.get("input"))}]}.get(b["type"], [])
        ev += [{"type": "content_block_delta", "index": n, "delta": x} for x in d] + [{"type": "content_block_stop", "index": n}]
    if not cut:
        ev += [{"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 200}}, {"type": "message_stop"}]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in ev)


def sign(messages) -> str:
    return hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest()


def wrong(messages) -> str:
    """What Anthropic would refuse."""
    for n, m in enumerate(messages):
        if m["role"] == "assistant":
            if any(b["type"] == "thinking" and b["signature"] != sign(messages[:n]) for b in m["content"]):
                return f"messages.{n}: the conversation before this thinking was changed"
            calls = {b["id"] for b in m["content"] if b["type"] == "tool_use"}
            if calls != {b["tool_use_id"] for b in messages[n + 1]["content"] if b["type"] == "tool_result"}:
                return f"messages.{n}: a tool_use without its tool_result"
        elif not any(b["type"] == "tool_result" for b in m["content"]) and not any(b["type"] == "text" for b in m["content"]):
            return f"messages.{n}: empty"
    return ""


def cited(piece: dict, word: str, text: str) -> dict:
    line = next((c["text"] for c in piece["content"] if word in c["text"].lower()), piece["content"][0]["text"])
    return {"type": "text", "text": text, "citations": [{"type": "search_result_location", "cited_text": line, "source": piece["source"], "title": piece["title"], "search_result_index": 0, "start_block_index": 0, "end_block_index": 1}]}


def answer(messages) -> tuple[list, str]:
    """(blocks, stop reason) for the last words."""
    last = messages[-1]["content"]
    asked = next(m["content"] for m in reversed(messages) if m["role"] == "user" and m["content"][0]["type"] == "text")
    context, q = asked[0]["text"], asked[-1]["text"].lower()
    here = context.split("patient_id ")[1][:36] if "patient_id " in context else ""
    results = [b for b in last if b["type"] == "tool_result"]
    say = lambda t: ([{"type": "text", "text": t}], "end_turn")      # noqa: E731
    n = sum(m["role"] == "assistant" for m in messages)

    def call(*tools, before=""):
        return [*([{"type": "text", "text": before}] if before else []), *({"type": "tool_use", "id": f"toolu_{n}_{k}", "name": t, "input": i} for k, (t, i) in enumerate(tools))], "tool_use"
    pieces = [p for r in results for p in r["content"] if p["type"] == "search_result"]
    told = " ".join(p["text"] for r in results for p in r["content"] if p["type"] == "text")
    if "screening for plaquenil" in q:
        if not results:
            return call(("read_record", {"patient_id": here, "words": "pressure"}), ("search_references", {"words": "hydroxychloroquine screening"}), before="Let me look.")
        ours, refs = [p for p in pieces if p["source"].startswith("chart/")], [p for p in pieces if p["source"].startswith("https://")]
        return [cited(next(p for p in ours if "/visit/" in p["source"]), "pressure", "The last pressure was **17** on the right."), {"type": "text", "text": "\n\n"}, cited(refs[0], "screening", "Published advice is yearly screening after five years.")], "end_turn"
    if "catch me up on the numbers" in q:      # every form an answer can have (converse.SYSTEM)
        if not results:
            return call(("read_record", {"patient_id": here, "words": "pressure"}), ("search_references", {"words": "glaucoma target pressure"}))
        seen, ref = next(p for p in pieces if "/visit/" in p["source"]), next(p for p in pieces if p["source"].startswith("https://"))
        t = lambda x: {"type": "text", "text": x}      # noqa: E731
        return [cited(seen, "pressure", "The right eye is above its target, the left eye is not."), t("\n\n"), cited(seen, "pressure", "Right eye: 26 mmHg on the last visit, target 18"), t("\n"), cited(seen, "pressure", "Left eye: 15 mmHg on the last visit, target 18"),
                t("\n\n### The last three visits\n| Day | Right eye | Left eye |\n|---|---|---|\n| Nov 7, 2026 | **26** | 15 |\n| Aug 1, 2026 | 21 | 14 |\n| Mar 2, 2026 | 17 | 15 |\n\n### Still open\n- **OCT of the nerve, both eyes**: ordered, not done yet\n- **Latanoprost**: on the list, both eyes, at bedtime\n"),
                cited(ref, "pressure", "- **In the literature**: a lower pressure slows the loss of the visual field"), t("\n\n> Not signed yet: today's visit. Its numbers are not in this answer. <b>x</b>")], "end_turn"
    if "what about the other one" in q:      # somebody else than the patient on the page
        if not results:
            return call(("find_patient", {"query": asked[-1]["text"].rstrip("?. ").split()[-1]}))
        if told.startswith("["):
            return call(("read_record", {"patient_id": json.loads(told[:told.rindex("]") + 1])[0]["patient_id"], "words": "pressure"}))
        return [cited(pieces[0], "pressure", "Nothing worrying there.")], "end_turn"
    if "hand that to the visit" in q:      # an allergy is no instruction: only the doctor says one
        return say(told) if results else call(("tell_visit", {"words": "He is allergic to sulfa"}), ("tell_visit", {"words": "Order an OCT of the macula, right eye. He has asthma."}))
    if "and the left" in q:      # goes on from what was said: the record was read before
        had = [p for m in messages[:-1] if m["role"] == "user" for r in m["content"] if r["type"] == "tool_result" for p in r["content"] if p["type"] == "search_result" and "/visit/" in p["source"]]
        return [cited(had[0], "pressure", "15 on the left, the same day.")], "end_turn"
    if "take me to her chart" in q or "walk over to" in q:
        if not results:
            return call(("find_patient", {"query": asked[-1]["text"].rstrip("?. ").split()[-1]}))
        if told.startswith("["):
            return call(("open_patient", {"patient_id": json.loads(told[:told.rindex("]") + 1])[0]["patient_id"], "place": "chart"}), before="One moment.")
        return say("Her chart is open. " + ("I can see it." if here or "Patient on the screen" in told else "I cannot see it."))
    if "latex gives" in q:
        return say("The card for latex is ready. Please check it and press the button.") if results else call(("prepare", {"action": "add_allergy", "patient_id": here, "what": "latex", "reaction": "hives"}))
    if "macula scan" in q:
        return say(told) if results else call(("tell_visit", {"words": "Order an OCT of the macula, right eye"}))
    if "made up patient" in q:      # a model may make something up
        return say("The tool said: " + told) if results else call(("read_record", {"patient_id": "12345"}))
    if "on this page" in q:
        return say("It says: " + told[:200]) if results else call(("read_page", {}))
    if "worry about" in q:
        return (([cited(pieces[0], "", "Here is your day.")], "end_turn") if pieces else say(told)) if results else call(("my_day", {}))
    return say("I am only a stand-in. You said: " + asked[-1]["text"])


def line(request):
    messages = json.loads(request.content)["messages"]
    bad = wrong(messages)
    if bad:
        print("STAND-IN REFUSED", bad, flush=True)
        return httpx.Response(400, json={"type": "error", "error": {"type": "invalid_request_error", "message": bad}})
    q = messages[-1]["content"][-1].get("text", "").lower()
    if "no credit" in q:
        return httpx.Response(400, json={"type": "error", "error": {"type": "invalid_request_error", "message": "Your credit balance is too low"}})
    if "long story" in q:
        def slowly():
            whole = sse([{"type": "text", "text": "x"}], "end_turn").split("\n\n")
            yield ("\n\n".join(whole[:2]) + "\n\n").encode()
            for k in range(200):
                yield f'event: content_block_delta\ndata: {json.dumps({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": f"word{k} "}})}\n\n'.encode()
                time.sleep(0.15)
        return httpx.Response(200, content=slowly(), headers={"content-type": "text/event-stream"})
    blocks, stop = answer(messages)
    return httpx.Response(200, content=sse([{"type": "thinking", "thinking": "", "signature": sign(messages)}, *blocks], stop), headers={"content-type": "text/event-stream"})


def app_():
    os.environ.update(ANTHROPIC_API_KEY="stand-in-key", ASSISTANT_PROVIDER="anthropic")
    real = anthropic.Anthropic
    anthropic.Anthropic = lambda **kw: real(**{**kw, "max_retries": 0}, http_client=anthropic.DefaultHttpxClient(transport=httpx.MockTransport(line)))
    from app.main import app
    return app


def __getattr__(name):      # only when it is started as a server, never when a test borrows `sse`
    if name == "app":
        globals()["app"] = app_()
        return globals()["app"]
    raise AttributeError(name)
