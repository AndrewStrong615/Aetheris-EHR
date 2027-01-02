"""What a pair of glasses costs (glasses_shop_routes.py, migration 088): rules over numbers, no database. web/lib/glassesMoney.ts does the same sums while somebody types, and for the public demo: tests/glasses_money_cases.json
holds both to it, change it first.

The price list is the clinic's own (Settings). WHAT NOBODY HAS ENTERED IS NEVER TAKEN FOR 0: such a line has to be typed, or the pair has no price yet. A price on the list stands; to ask for less is a discount with its reason.
Sums are in whole cents. Sales tax is on everything less the discount, before the vision plan; whether glasses are taxed at all differs from state to state, so an accountant has to confirm it.
What the vision plan pays is only written down: nothing is sent to one, and nobody follows here whether its money came."""
from decimal import ROUND_HALF_UP, Decimal

LENSES = ("distance", "reading", "bifocal", "progressive")      # the price of both lenses in plastic
MATERIALS = ("polycarbonate", "trivex", "high index")           # what these cost more
EXTRAS = ("anti-reflective", "light-adaptive", "tinted", "polarized")
NAMES = {"distance": "Distance lenses", "reading": "Reading lenses", "bifocal": "Bifocal lenses", "progressive": "Progressive lenses", "polycarbonate": "Polycarbonate", "trivex": "Trivex", "high index": "High index",
         "anti-reflective": "Anti-reflective coating", "light-adaptive": "Light-adaptive", "tinted": "Tint", "polarized": "Polarized"}


def cents(x) -> int:
    return int((Decimal(str(x)) * 100).quantize(Decimal(1), ROUND_HALF_UP))


def text(c: int) -> str:
    return f"{Decimal(c) / 100:.2f}"


def parts(use: str, material: str, extras: list[str], frame: dict | None) -> list[tuple[str, str]]:
    """What this pair is made of, as lines of its bill: [(key, name)]. frame: one of ours; the patient's own costs nothing, one that the lab supplies is an item by hand."""
    return ([("frame", f"Frame: {frame['name']}")] if frame else []) + [(use, NAMES[use])] + ([(material, NAMES[material])] if material != "plastic" else []) + [(x, NAMES[x]) for x in EXTRAS if x in extras]


def price(of: list[tuple[str, str]], listed: dict, was: dict | None, ask: dict) -> dict:
    """The bill. listed: {key: amount}, the price list and the frame's own price, without what nobody entered. was: the price that was agreed before, whose listed amounts stand when it is corrected: a new price list changes no old
    order. ask: {"typed": {key: amount}, "items": [[what, amount]], "discount", "why", "plan", "plan_pays"}. {"missing": [names]} when a line has no amount yet; ValueError says what cannot be."""
    agreed = {k: a for k, _, a, by_hand in (was or {}).get("lines", []) if not by_hand}
    by_us = {k: a for k, _, a, by_hand in (was or {}).get("lines", []) if by_hand and k != "item"}          # said by a person: it stands too, until a person says another one
    rate = Decimal(str((was or {}).get("rate") or 0)) if was else Decimal(str(listed.get("tax") or 0))
    lines, missing = [], []
    for key, name in of:
        by_hand, typed = key in by_us or key not in agreed and key not in listed, ask.get("typed", {}).get(key)
        a = (by_us[key] if typed is None else typed) if key in by_us else agreed.get(key, listed.get(key, typed))
        if a is None:
            missing.append(name)
        else:
            lines.append([key, name, text(cents(a)), by_hand])
    if missing:
        return {"missing": missing}
    lines += [["item", what, text(cents(a)), True] for what, a in ask.get("items", [])]
    full, less, plan = sum(cents(x[2]) for x in lines), cents(ask.get("discount") or 0), cents(ask.get("plan_pays") or 0)
    if less > full:
        raise ValueError("the discount is larger than the price")
    if less and not ask.get("why"):
        raise ValueError("say why there is a discount")
    tax = int((Decimal(full - less) * rate / 100).quantize(Decimal(1), ROUND_HALF_UP))
    if plan > full - less + tax:
        raise ValueError("the vision plan pays more than the glasses cost")
    if plan and not ask.get("plan"):
        raise ValueError("which vision plan?")
    return {"lines": lines, "discount": text(less), "why": ask.get("why") if less else None, "rate": f"{rate.normalize():f}", "tax": text(tax), "plan": ask.get("plan") if plan else None, "plan_pays": text(plan), "pays": text(full - less + tax - plan)}
