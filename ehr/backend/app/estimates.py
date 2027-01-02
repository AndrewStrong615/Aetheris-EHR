"""What a visit will probably cost the patient, told before it. Only rules here, no database; the public demo runs the same code.

What is done follows from the kind of visit that was booked, at the clinic's own prices, and the desk may change it. What the patient pays of it follows from the insurer's last answer: copay, what is left of the
deductible, the percentage after it. WHAT NOBODY KNOWS IS SAID, never filled in: a service without a price, an injection whose drug is not chosen, a percentage the insurer did not name, an insurer nobody has asked.
The sum is worked out with our own prices, and agreed prices are usually lower: an estimate that is too high is a smaller harm than one that is too low.
A patient without insurance has a right to this page (45 CFR 149.610, "good faith estimate"). BEFORE REAL USE a biller and a lawyer must confirm the wording, the lines per kind of visit and who must get it when.
"""
import datetime as dt
import hashlib
import json
from decimal import ROUND_HALF_UP, Decimal

FRESH = 30          # days for which an insurer's answer is taken for today's
# The kind of visit (hours.TYPES) -> its name on paper, and what is usually billed. Of two possible visit codes the dearer one.
KINDS = {"new": ("New patient visit", ("92004",)), "follow-up": ("Follow-up visit", ("92014",)), "injection": ("Eye injection", ("67028",)), "laser": ("Laser treatment", ()), "post-op": ("Visit after surgery", ("99024",)),
         "testing": ("Tests", ("92133", "92134")), "glasses": ("Glasses check", ("92014",))}
DRUG = ("J", "Q")   # codes of injected drugs begin with these
SHOT = "67028"


def _m(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), ROUND_HALF_UP)


def usual(f: dict, kind: str) -> tuple[list[dict], str | None]:
    """The services this kind of visit usually has, and where that comes from: an injection as it was billed the last time (the drug is most of its price), everything else from the list above."""
    if kind == "injection" and f["last"]:
        return [{"code": x["code"], "units": int(x.get("units") or 1) * (2 if "50" in (x.get("modifiers") or []) else 1)} for x in f["last"]["lines"]], f["last"]["day"]
    return [{"code": c, "units": 1} for c in KINDS[kind][1]], None


def _cover(f: dict) -> dict:
    """What is known about the insurance. state: none (on the chart) | unasked | inactive | active."""
    p, c, today = f["patient"], f["check"], f["today"]
    if not (p["insurance_payer_id"] or "").strip():
        return {"state": "none"}
    if not c:
        return {"state": "unasked", "payer": p["insurance_payer_id"]}
    day = c["day"] if isinstance(c["day"], dt.date) else dt.date.fromisoformat(c["day"])
    return {"state": "active" if c["active"] else "inactive", "payer": p["insurance_payer_id"], "plan": c["plan_name"], "asked_on": day.isoformat(), "old": (today - day).days > FRESH}


def sheet(f: dict, kind: str, lines: list[dict] | None = None) -> dict:
    """The page. f: patient, clinic, provider, day (of the booking or None), prices, names, check (the newest answer for the insurance on the chart), last (the newest bill with an injection), discount, today."""
    like = None
    if lines is None:
        lines, like = usual(f, kind)
    rows, total = [], Decimal(0)
    for x in lines:
        price = f["prices"].get(x["code"])
        charge = None if price is None else _m(Decimal(str(price)) * x["units"])
        total += charge or 0
        rows.append({"code": x["code"], "words": f["names"].get(x["code"]) or x["code"], "units": x["units"], "charge": None if charge is None else f"{charge:.2f}"})
    missing = [f"{r['words']}: we do not have a price for it yet." for r in rows if r["charge"] is None]
    if any(r["code"] == SHOT for r in rows) and not any(r["code"][0] in DRUG for r in rows):
        missing.append("The drug that is injected. It is usually most of the price.")
    cover, steps, unknown, part = _cover(f), [], [], None
    year, asked = (dt.date.fromisoformat(str(f["day"])[:10]) if f["day"] else f["today"]).year, cover.get("asked_on", "")[:4]
    known = {**(f["check"] or {})} | ({"deductible_remaining": None} if asked and (asked != str(year) or cover.get("old")) else {})      # it begins anew with every year, and other doctors' bills use it up
    if cover["state"] in ("none", "inactive"):
        off = _m(total * f["discount"] / 100)
        part = total - off
        if off:
            steps.append({"what": f"Less {f['discount']}% for patients without insurance", "amount": f"-{off:.2f}"})
    elif cover["state"] == "active":
        left = total
        for key, what in (("copay", "Your copay"), ("deductible_remaining", "What is left of your deductible this year")):
            if known[key] is None:
                unknown.append({"copay": "your copay", "deductible_remaining": f"what is left of your deductible in {year}"}[key])
                continue
            x = min(_m(Decimal(str(known[key]))), left)
            left -= x
            part = (part or Decimal(0)) + x
            steps.append({"what": what, "amount": f"{x:.2f}"})
        if (k := known.get("coinsurance")) is None:
            unknown.append("the percentage you pay after the deductible")
        else:
            x = _m(left * k / 100)
            part = (part or Decimal(0)) + x
            steps.append({"what": f"Your {k}% of the rest", "amount": f"{x:.2f}"})
    if rows and all(r["charge"] is None for r in rows):      # "about $0.00" would be read as "nothing"
        part, steps = None, []
    p = f["patient"]
    out = {"patient": f"{p['first_name']} {p['last_name']}", "born": str(p["dob"])[:10], "clinic": f["clinic"], "provider": f["provider"], "visit": KINDS[kind][0], "kind": kind, "on": f["day"] and str(f["day"])[:10], "day": f["today"].isoformat(),
           "lines": rows, "like": like, "total": f"{total:.2f}", "steps": steps, "part": None if part is None or not rows else f"{part:.2f}", "at_least": bool(missing or unknown), "missing": missing, "unknown": unknown, "cover": cover,
           "second": (p["second_payer_id"] or "").strip() or None}
    # the page as it stands on the screen: another price, another answer of the insurer, and it is another page
    return {**out, "version": hashlib.sha256(json.dumps({k: v for k, v in out.items() if k != "like"}, sort_keys=True, default=str).encode()).hexdigest()[:16]}
