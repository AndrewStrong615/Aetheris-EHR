"""A balance that is paid in parts: so much a month from a certain day on. Only rules here, no database; the public demo runs the same code.

It is an agreement about bills that are on the account already. No card is kept and nothing is charged: the patient pays as always, and every payment counts.
NOTHING ABOUT HOW IT GOES IS STORED. What is left, what is late and what comes next is worked out from the account at every look, so a payment, one that was taken back, a write-off or a corrected bill
needs no second entry. In doubt it is in the patient's favour, because telling somebody "you are late" who is not is the fault that hurts:
- money is counted toward the oldest bills first, as on the statement, so today's copay counts for the plan as well;
- a bill that an insurer is deciding about again is asked for by nobody until it is certain;
- what made the plan larger later (a bill that grew or came back, money given back) is due from the next day of the plan on, never for the days that are over;
- "late" is said only GRACE days after the day.
A plan that is paid is over by itself. No interest and no fee, ever: then other laws begin (Truth in Lending; also with more than four payments in writing: a lawyer must confirm before real use).
"""
import calendar
import datetime as dt
from decimal import Decimal

GRACE = 5          # days a payment may be late before anybody is told
MOST = 36          # payments; more is a loan
LEAST = 5          # dollars a month
LONGEST = 1200     # months that are looked at: a bill that grew a hundredfold must not make the calendar overflow
ZERO = Decimal(0)


def due_day(first: dt.date, k: int) -> dt.date:
    """The day of payment k (0 = the first): the same day of every month, or the month's last one."""
    y, m = divmod(first.month - 1 + k, 12)
    y, m = first.year + y, m + 1
    return dt.date(y, m, min(first.day, calendar.monthrange(y, m)[1]))


def schedule(total: Decimal, monthly: Decimal, first: dt.date) -> list[dict]:
    """Every payment as it was agreed; the last one is the rest."""
    out, left = [], total
    while left > 0:
        out.append({"day": due_day(first, len(out)).isoformat(), "amount": f"{min(monthly, left):.2f}"})
        left -= monthly
    return out


def _at(x) -> dt.datetime:
    return dt.datetime.fromisoformat(x) if isinstance(x, str) else x


def stand(plans: list[dict], visits: list[dict], payments: list[dict], today: dt.date) -> list[dict]:
    """How each plan stands that is neither ended nor paid, oldest first (two only after two charts were joined).
    visits: the account's (encounter_id, share, written_off; `sure` False = an insurer is deciding about it again, so nobody is asked for it; `changed` = when anything about its bill was last decided).
    payments: every row of money and every write-off (kind, method, amount with its sign, taken_at, payment_id, voids)."""
    money = [y for y in payments if y.get("method") != "writeoff"]
    when = {str(y["payment_id"]): _at(y["taken_at"]) for y in money}
    unsure = {str(v["encounter_id"]) for v in visits if not v.get("sure", True)}
    owed = {str(v["encounter_id"]): Decimal(str(v["share"])) - Decimal(str(v["written_off"])) for v in visits if str(v["encounter_id"]) not in unsure}
    changed = {str(v["encounter_id"]): _at(v["changed"]) for v in visits if v.get("changed")}
    pool = sum((Decimal(str(y["amount"])) for y in money), ZERO)
    balance = sum(owed.values(), ZERO) - pool
    out, taken = [], (ZERO, ZERO)
    for p in sorted((p for p in plans if not p["ended_at"]), key=lambda p: _at(p["agreed_at"])):
        its = [str(i) for i in p["visits"]]
        bills, waits = sum((owed.pop(i, ZERO) for i in its), ZERO), any(i in unsure for i in its)
        left = min(max(bills - pool, ZERO), max(balance, ZERO))
        pool = max(pool - bills, ZERO)
        since, monthly, first = _at(p["agreed_at"]), Decimal(str(p["monthly"])), p["first_on"] if isinstance(p["first_on"], dt.date) else dt.date.fromisoformat(p["first_on"])
        # What came in since. A payment that was taken back counts on the day it was made: one from before the plan is no news for it. Money the clinic gave back was not owed on the days that are over.
        came = [(when.get(str(y["voids"]), since) if y["kind"] == "void" else _at(y["taken_at"]), Decimal(str(y["amount"]))) for y in money if y["kind"] != "refund"]
        raw = sum((x for t, x in came if t > since), ZERO)
        gone = max(taken[0] - max(taken[1] - raw, ZERO), ZERO)      # of two plans the older one takes what it needed; the same money does not count twice
        had = lambda until=None: max(sum((x for t, x in came if t > since and (until is None or t <= until)), ZERO) - gone, ZERO)      # noqa: B023, E731
        if left <= 0 and not waits:
            taken = (gone + min(had(), Decimal(str(p["total"]))), raw)
            continue
        paid, cap = had(), left + had()
        # Whatever made the plan larger since it was agreed (a bill decided anew, money given back, a write-off taken back) counts from the next due day on: nobody is late for what was not asked for then.
        news = [t for i in its if (t := changed.get(i))] + [_at(y["taken_at"]) for y in money if y["kind"] == "refund" or y["kind"] == "void" and when.get(str(y["voids"]), since) <= since]
        last = max((t for t in news if t > since), default=None)
        need, k, missed = ZERO, 0, None                       # need: what should have come by now
        while k <= LONGEST and due_day(first, k) <= today:
            if last and due_day(first, k) > last.date():
                need, missed, last = min(need, had(last)), None, None
            need = min(need + monthly, cap)
            if need > paid and missed is None:
                missed = k
            k += 1
        if last:
            need, missed = min(need, had(last)), None
        taken = (gone + min(paid, need), raw)
        late, have, nxt, end = min(max(need - paid, ZERO), left), max(paid, need), None, None
        while have < cap and end is None and k <= LONGEST:    # the next payment, and the day of the last one as things stand
            need = min(need + monthly, cap)
            if nxt is None and need > have:
                nxt = {"day": due_day(first, k).isoformat(), "amount": f"{need - have:.2f}"}
            end, k = due_day(first, k).isoformat() if need == cap else None, k + 1
        out.append({"plan_id": str(p["plan_id"]), "total": f"{Decimal(str(p['total'])):.2f}", "monthly": f"{monthly:.2f}", "first_on": first.isoformat(), "agreed_on": since.date().isoformat(), "agreed_by": p.get("agreed_by_name"),
                    "left": f"{left:.2f}", "late": f"{late:.2f}", "late_since": due_day(first, missed).isoformat() if late and missed is not None else None, "next": nxt, "last_day": end, "waits": waits,
                    "look_again_on": p["look_again_on"] and str(p["look_again_on"])[:10]})
    return out


def overdue(x: dict, today: dt.date) -> bool:
    """Is it time that somebody speaks to the patient? Not within the days of grace, and not before the day on which somebody wanted to look again."""
    return bool(x["late_since"]) and dt.date.fromisoformat(x["late_since"]) + dt.timedelta(GRACE) < today and not (x["look_again_on"] and dt.date.fromisoformat(x["look_again_on"]) > today)


def refuse(balance: Decimal, monthly: Decimal, first: dt.date, today: dt.date) -> str | None:
    """Why this cannot be agreed on."""
    if balance <= 0:
        return "This patient owes nothing that could be paid in parts."
    if monthly > balance:
        return "One payment cannot be more than what is owed."
    if monthly < LEAST and monthly < balance:
        return f"One payment is at least ${LEAST}."
    if -(-balance // monthly) > MOST:
        return f"That would take more than {MOST} payments. Choose a larger amount."
    if not today <= first <= today + dt.timedelta(62):
        return "The first payment is today or within the next two months."
    return None


def due_now(plans: list[dict], ask: Decimal) -> dict | None:
    """What a statement asks for while a plan stands: what is late, the next payment, and everything that is no part of it. None: all of it is due anyway."""
    plans = [p for p in plans if p["next"]]
    rest = min(sum((Decimal(p["left"]) - Decimal(p["late"]) - Decimal(p["next"]["amount"]) for p in plans), ZERO), ask - min(ask, sum((Decimal(p["late"]) + Decimal(p["next"]["amount"]) for p in plans), ZERO)))
    if rest <= 0:
        return None
    return {"now": f"{ask - rest:.2f}", "rest": f"{rest:.2f}", "monthly": " and ".join(p["monthly"] for p in plans), "by": min(p["next"]["day"] for p in plans)}
