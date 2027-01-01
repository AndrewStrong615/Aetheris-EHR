"""Connects this EHR to Claude. Run by a person on the server, in ehr/backend:

  python -m app.connect_claude         asks for the key (it is not shown while typed), tries it without cost, and writes it into ehr/backend/.env
  python -m app.connect_claude --off   takes it out again

The key comes from https://platform.claude.com (Claude Console, API keys); use needs prepaid credit there. It stays in .env, which git ignores."""
import getpass
import os
import pathlib
import sys

from . import claude_api

ENV = pathlib.Path(__file__).resolve().parent.parent / ".env"
ON = {"SCRIBE_PROVIDER": "anthropic", "ASSISTANT_PROVIDER": "anthropic"}
OFF = {"SCRIBE_PROVIDER": "mock", "ASSISTANT_PROVIDER": "", "ANTHROPIC_API_KEY": ""}


def written(text: str, values: dict) -> str:
    """The file with these settings, everything else in it untouched."""
    left, out = dict(values), []
    for line in text.splitlines():
        name = line.partition("=")[0].strip()
        if name in values and not line.lstrip().startswith("#"):
            if name in left:
                out.append(f"{name}={left.pop(name)}")
            continue      # a second line of the same name would be ignored: gone, so that nobody edits the wrong one
        out.append(line)
    return "\n".join([*out, *(f"{k}={v}" for k, v in left.items())]) + "\n"


def main(args: list[str], ask=getpass.getpass, say=print) -> int:
    if not ENV.is_file():
        say(f"There is no {ENV.name} in {ENV.parent} yet. Set the EHR up first (ehr/README.md), then run this again.")
        return 1
    off = "--off" in args
    values = OFF
    if not off:
        key = ask("Paste your Claude API key (it is not shown), then press Enter: ").strip()
        if not key.startswith("sk-ant-") or any(c.isspace() for c in key) or not key.isascii():
            say("That is not a Claude API key: it begins with sk-ant-. Nothing was changed.")
            return 1
        os.environ["ANTHROPIC_API_KEY"] = key
        from . import converse, scribe
        for model in dict.fromkeys((scribe.MODEL, converse.model())):
            try:
                claude_api.client(20, 1).models.retrieve(model)      # costs nothing
            except Exception as exc:      # noqa: BLE001
                say(f"{model}: {claude_api.why(exc)[0]} Nothing was changed.")
                return 1
        values = {**ON, "ANTHROPIC_API_KEY": key}
    new = ENV.with_name(".env.new")      # whole or not at all
    new.touch(mode=0o600)
    new.write_text(written(ENV.read_text(encoding="utf-8"), values), encoding="utf-8")
    new.replace(ENV)
    say("Claude is off. Notes come from the offline parser again." if off else
        "Claude is connected. It was not asked anything yet, so nothing was spent.\nRestart the backend. For the assistant's conversation the page needs NEXT_PUBLIC_ASSISTANT=1 in ehr/web/.env.local, then restart the web app too.\nMade-up patients only: real ones need a signed agreement with Anthropic (BAA) first.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
