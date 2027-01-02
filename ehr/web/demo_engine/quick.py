"""Public demo only: a page load spent more time on compiling the server's 5,000 search patterns (4 of 7 seconds) than on anything else. They are compiled once while the demo is built (record, keep in demo_files.mjs)
and only put together here. The very same compiled code: a pattern that is not in the file is compiled as always."""
import array
import marshal
import os
import _sre
import re._compiler as compiler

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns.bin")
_compile, _made = compiler.compile, _sre.compile


def record() -> dict:
    """While building: notes every pattern that is compiled from now on, as _sre gets it."""
    seen = {}

    def compile(pattern, flags=0):
        got = []

        def keep(p, f, code, groups, index, names):
            got.append((f, array.array("I", code).tobytes(), groups, dict(index), tuple(names)))
            return _made(p, f, code, groups, index, names)
        _sre.compile = keep
        try:
            made = _compile(pattern, flags)
        finally:
            _sre.compile = _made
        if isinstance(pattern, str) and len(got) == 1:
            seen[pattern, int(flags)] = got[0]
        return made
    compiler.compile = compile
    return seen


def keep(seen: dict, file: str) -> None:
    compiler.compile = _compile
    with open(file, "wb") as f:
        marshal.dump(seen, f)


def use() -> None:
    try:
        with open(FILE, "rb") as f:
            seen = marshal.load(f)
    except FileNotFoundError:
        return

    def compile(pattern, flags=0):
        kept = seen.get((pattern, int(flags))) if isinstance(pattern, str) else None
        if kept is None:
            return _compile(pattern, flags)
        f, code, groups, index, names = kept
        return _made(pattern, f, array.array("I", code).tolist(), groups, dict(index), names)
    compiler.compile = compile
