"""The day of an operation in the clinic's own surgery center: arrival, anesthesia, time-out, in the room, going home (migration 087, routes: surgery_day_routes.py). Only rules here, no database.

How it fits in:
- it is the day of ONE operation that stands on the chart already (surgery.py). The operation, its eye, the lens plan, the allergies and the consent are read from there and never typed a second time; the surgeon's
  own part stays the operative note;
- a clinic without a surgery center has it switched off and sees nothing of it.

THE WRONG PATIENT, THE WRONG EYE, THE WRONG LENS AND AN ALLERGY NOBODY HEARD OF ARE THE FAULTS THAT HARM, so:
- the birthday (from the wristband) and the eye (the one that is marked) are typed twice, at arrival and at the time-out, without being shown first. Another birthday is never written down here: it is another patient's chart;
- whatever speaks against the operation stands as a line on every step until it is settled, and is read once more before a step is saved. What is a stop needs a reason to go on. Nothing is called ready, safe or complete;
- every medicine is compared with the allergies before it is given, and one that nobody can compare is called so.

NOTHING HERE FORBIDS AN OPERATION, SENDS OR BILLS ANYTHING. BEFORE REAL USE an anesthesiologist and a surgery center nurse must confirm LIMITS, the hours without food, the medicines in ROOM and the wording: they are ours.
"""
import datetime as dt
import re

from . import cds, said_risks, surgery

EYES, OTHER = surgery.EYES, surgery.OTHER
PARTS = {"arrival": "Arrival", "anesthesia": "Anesthesia", "timeout": "Time-out", "room": "In the room", "home": "Going home"}
ONCE = ("arrival", "anesthesia", "timeout", "release", "home")          # one of each per day; the others are as many as were measured or given
MOMENTS = {"in_room": "In the room", "anesthesia_start": "Anesthesia begun", "surgery_start": "Operation begun", "surgery_end": "Operation ended", "out_of_room": "Out of the room"}
ROUTES = {"drops": "drops", "eye": "into or around the eye", "iv": "into a vein", "mouth": "by mouth", "other": "other way"}
MORE_THAN_DROPS = ("block", "sedation", "general")

# what is said about a measurement: (below, above). Ours, see above.
LIMITS = {"sys": (90, 180), "dia": (40, 110), "pulse": (50, 110), "spo2": (92, None), "sugar": (70, 300)}
ATE, DRANK = 6, 2                                                       # hours without food, without clear drinks, before more than drops
_MEASURED = {"sys": "upper blood pressure", "dia": "lower blood pressure", "pulse": "pulse", "spo2": "oxygen", "sugar": "blood sugar"}
# they slow the stomach down, so the hours without food say less (societies of anesthesiology, 2023)
_SLOW = re.compile(r"\b(?:semaglutide|ozempic|wegovy|rybelsus|tirzepatide|mounjaro|zepbound|dulaglutide|trulicity|liraglutide|victoza|saxenda|exenatide|byetta|bydureon)\b", re.I)


# ---------- times ----------

def clock(at: str) -> str:
    """"07:42" as it is read: 7:42 AM."""
    h, m = map(int, at.split(":"))
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def before_arrival(at: str, arrived: str) -> str:
    """When they ate or drank: the last time the clock showed that before they came."""
    return clock(at) + (" the day before" if at > arrived else "")


def _hours(at: str, arrived: str, until: str) -> float:
    minutes = lambda t: int(t[:2]) * 60 + int(t[3:])      # noqa: E731
    return (minutes(until) - minutes(at) + (1440 if at > arrived else 0)) / 60


# ---------- what was written ----------

def live(rows: list[dict], day: dt.date | None) -> list[dict]:
    """What counts: written for this day, not corrected and not taken back. In the order of the clock."""
    over = {r["replaces"] for r in rows if r["replaces"]}
    return sorted((r for r in rows if r["day"] == day and r["entry_id"] not in over and not r["withdrawn"]), key=lambda r: (r["content"].get("at") or "", r["recorded_at"], str(r["entry_id"])))


def one(now: list[dict], part: str) -> dict | None:
    return next((r["content"] for r in now if r["part"] == part), None)


def moment(now: list[dict], what: str) -> str | None:
    return next((r["content"]["at"] for r in now if r["part"] == "moment" and r["content"]["what"] == what), None)


def measured(now: list[dict]) -> list[dict]:
    """Every set of measurements, those of the arrival too, by the clock."""
    return [r["content"] for r in now if r["part"] in ("arrival", "vitals") and any(r["content"].get(k) is not None for k in LIMITS)]


def numbers(c: dict) -> str:
    out = [f"blood pressure {c['sys']}/{c['dia']}"] if c.get("sys") is not None else []
    return ", ".join(out + [f"{name} {c[k]}{unit}" for k, name, unit in (("pulse", "pulse", ""), ("spo2", "oxygen", "%"), ("sugar", "blood sugar", "")) if c.get(k) is not None])


def unusual(c: dict) -> list[str]:
    out = []
    for k, (low, high) in LIMITS.items():
        v = c.get(k)
        if v is not None and (low is not None and v < low or high is not None and v > high):
            out.append(f"{_MEASURED[k]} {v}{'%' if k == 'spo2' else ''}")
    return out


def lines(part: str, c: dict, s: dict) -> list[tuple[str, str]]:
    """One entry as it is read, printed and found again: (label, words)."""
    eye, yes = lambda e: EYES[e], lambda k, words: words if c.get(k) else None      # noqa: E731
    if part == "arrival":
        out = [("Arrived", clock(c["at"])), ("Wristband", "birthday compared with the chart"), ("The patient says", eye(c["says"])), ("Marked", eye(c["marked"]) if c["marked"] else "not yet"),
               ("Last ate", before_arrival(c["ate"], c["at"]) if c.get("ate") else None), ("Last drank", before_arrival(c["drank"], c["at"]) if c.get("drank") else None), ("Measured", numbers(c)), ("Goes home with", c.get("escort"))]
    elif part == "anesthesia":
        out = [("Seen at", clock(c["at"])), ("Kind", surgery.ANESTHESIA[c["kind"]]), ("ASA class", str(c["asa"])), ("Airway (Mallampati)", str(c["airway"]) if c.get("airway") else None), ("Heart and lungs", c.get("exam")),
               ("Earlier anesthesia", c.get("earlier")), ("Talked about", yes("agreed", "plan and risks explained, the patient agrees"))]
    elif part == "timeout":
        out = [("Time-out", clock(c["at"])), ("Compared", f"birthday from the wristband, {eye(c['eye'])} marked, {surgery.called(s)}"), ("In the room", c["present"]), ("Read out loud", " ".join(c.get("read") or []) or None), ("Went on because", c.get("despite"))]
    elif part == "vitals":
        out = [("Measured", f"{clock(c['at'])}: {numbers(c)}")]
    elif part == "drug":
        where = f", {eye(s['eye'])}" if c["route"] in ("drops", "eye") else ""
        out = [("Given", f"{clock(c['at'])}: {c['name']} {c['dose']}, {ROUTES[c['route']]}{where}"), ("Given although", " ".join(c.get("read") or []) or None)]
    elif part == "moment":
        out = [(MOMENTS[c["what"]], clock(c["at"]))]
    elif part == "release":
        out = [("May go home", clock(c["at"]))]
    else:
        out = [("Went home", clock(c["at"])), ("With", c.get("escort")), ("Pain (0 to 10)", None if c.get("pain") is None else str(c["pain"])), ("Instructions", yes("told", "explained and given in writing"))]
    return [(k, v) for k, v in [*out, ("Remark", c.get("note"))] if v]


# ---------- what speaks against it ----------

def of_entries(s: dict, now: list[dict]) -> list[dict]:
    """The stops that stand in the entries themselves: the eye and the time-out. They go onto the lists too."""
    out, eye, a, t, begun = [], s["eye"], one(now, "arrival"), one(now, "timeout"), moment(now, "surgery_start")
    line = lambda what, text: out.append({"what": what, "text": text, "level": "stop"})      # noqa: E731
    if a and a["says"] != eye:
        line("Eye", f"The patient named the {EYES[a['says']].upper()}. Planned is the {EYES[eye]}. The surgeon has to clear this up with the patient.")
    if a and a["marked"] and a["marked"] != eye:
        line("Eye", f"The {EYES[a['marked']].upper()} is marked. Planned is the {EYES[eye]}.")
    if begun and not t:
        line("Time-out", "The operation was begun, and no time-out is written down.")
    if t and begun and t["at"] > begun:
        line("Time-out", f"The time-out was at {clock(t['at'])}, after the operation was begun at {clock(begun)}.")
    return out


def watch(s: dict, now: list[dict], d: dict) -> list[dict]:
    """Everything that is open or odd right now, {"what", "text", "level": stop | look}, stops first. s: the operation.
    d: before (surgery.before), clock ("HH:MM" now, None once the day is over), asked (somebody went through the allergy list with the patient on this day and it has not changed), mixed (two people may share the chart),
    consent (None, or {state, note}), lens (surgery_routes._lens of this eye), namesake, medicines (the names on the list)."""
    out = of_entries(s, now)
    line = lambda what, text, level="look": out.append({"what": what, "text": text, "level": level})      # noqa: E731
    a, t, kind = one(now, "arrival"), one(now, "timeout"), kind_of(s, now)
    begun, ended = moment(now, "surgery_start"), moment(now, "surgery_end")
    if a and not a["marked"] and not t:
        line("Eye", "No eye is marked yet.", "stop")
    if d["mixed"]:
        line("This patient", "Two people may have shared this chart: the allergies and medicines on it may be the other one's.", "stop")
    out += [{"what": x["what"], "text": x["text"], "level": x["level"] or "look"} for x in d["before"] if x["level"] or x["what"] == "Also planned"]
    if d["namesake"]:
        line("This patient", "Another patient with the same last name or birthday has an operation today. Compare the whole name and the birthday.")
    if not d["asked"]:
        line("Allergies", "Nobody has gone through the allergy list with the patient on this day.")
    if surgery.has_lens(s) and d["lens"]["state"] == "stands" and not (d["lens"].get("check") or {}).get("today"):
        line("Lens box", "Nobody has compared the lens box with the plan on this day.")
    if d["consent"] and d["consent"]["state"] != "signed":
        line("Consent", {"missing": "no signed form on file.", "waiting": "asked for, not signed yet.", "question": "the patient wanted to ask something first."}[d["consent"]["state"]] + (f" {d['consent']['note']}" if d["consent"].get("note") else ""))
    if kind != "topical":
        if not one(now, "anesthesia"):
            line("Anesthesia", "No anesthesia check is written yet.")
        if a and not begun:
            at = d["clock"] or a["at"]
            for k, hours, words in (("ate", ATE, "ate"), ("drank", DRANK, "drank")):
                if not a.get(k):
                    line("Food and drink", f"Nobody has written when the patient last {words}.")
                elif _hours(a[k], a["at"], at) < hours:
                    line("Food and drink", f"Last {words} at {before_arrival(a[k], a['at'])}. {hours} hours are over at {clock(_plus(a[k], hours))}.")
        if slow := next((m for m in d["medicines"] if _SLOW.search(m)), None):
            line("Food and drink", f"{slow} is on the medication list. It slows the stomach down, so the hours without food say less.")
    if a and not a.get("escort") and not one(now, "home"):
        line("Going home", "Nobody is written down who takes the patient home.")
    if (last := measured(now)) and (odd := unusual(last[-1])):
        line("Measured", f"{clock(last[-1]['at'])}: {' and '.join(odd)}.")
    if begun and ended and ended < begun:
        line("Times", f"The operation ended at {clock(ended)}, before it was begun at {clock(begun)}.")
    return sorted(out, key=lambda x: x["level"] != "stop")


def _plus(at: str, hours: int) -> str:
    return f"{(int(at[:2]) + hours) % 24:02d}:{at[3:]}"


def kind_of(s: dict, now: list[dict]) -> str | None:
    """The anesthesia that was written down on the day, else the planned one."""
    return (one(now, "anesthesia") or {}).get("kind") or s["anesthesia"]


AT_TIMEOUT = ("Going home",)      # not read out loud before an operation: it belongs to the end of the day


def to_read(part: str, c: dict, s: dict, now: list[dict], found: list[dict], d: dict) -> list[dict]:
    """What is read once more before this entry is saved, as it will stand with the entry in it. found: watch() of that."""
    eye = [x for x in found if x["what"] in ("Eye", "This patient")]
    if part == "arrival":
        return [*eye, *[x for x in found if x["what"] == "Measured"]]
    if part == "anesthesia":
        return [x for x in found if x["what"] not in ("Going home", "Lens", "Lens box", "Floppy iris", "Consent", "Anesthesia", "Still open")]
    if part == "timeout":
        return [x for x in found if x["what"] not in AT_TIMEOUT]
    if part == "vitals":
        return [{"what": "Measured", "text": f"{clock(c['at'])}: {' and '.join(odd)}.", "level": "look"}] if (odd := unusual(c)) else []
    if part == "moment":
        return _order(c, now) + [x for x in found if c["what"] == "surgery_start" and x["level"] == "stop"]
    if part == "drug":
        return check_drug(c["name"], s["eye"], c["route"], d["lists"]) + ([] if d["asked"] else [x for x in found if x["what"] == "Allergies" and x["text"].startswith("Nobody has gone")])
    # release, home
    out, look = [], lambda text: out.append({"what": "Going home", "text": text, "level": "look"})
    ended = moment(now, "surgery_end")
    if s["status"] != "off" and not ended and not d["noted"]:
        look("No end of the operation is written down.")
    if not any(ended and m["at"] >= ended for m in measured(now)) and s["status"] != "off":
        look("Nothing was measured after the operation.")
    out += [x for x in found if x["what"] == "Measured"]
    if part == "home":
        if kind_of(s, now) != "topical" and not one(now, "release"):
            look("No physician has written that the patient may go home.")
        if not c.get("escort") and kind_of(s, now) != "topical":
            look("Nobody is written down who takes the patient home.")
        if not c.get("told"):
            look("The instructions were not explained.")
        if (c.get("pain") or 0) >= 7:
            look(f"Pain {c['pain']} of 10.")
        if d["first_visit"] == "missing" and s["status"] != "off":
            look("The first visit after the operation is not booked yet.")
    return out


def _order(c: dict, now: list[dict]) -> list[dict]:
    """A moment that cannot be where it stands: before one that comes earlier, or after one that comes later."""
    names, i = list(MOMENTS), list(MOMENTS).index(c["what"])
    wrong = [n for n in names if (at := moment(now, n)) and n != c["what"] and (names.index(n) < i and at > c["at"] or names.index(n) > i and at < c["at"])]
    return [{"what": "Times", "text": f"{MOMENTS[c['what']]} at {clock(c['at'])}, and {MOMENTS[n].lower()} at {clock(moment(now, n))}.", "level": "look"} for n in wrong]


# ---------- medicines ----------

# What is given around an operation and does not stand in drug_labels.py: names | family | what else a label warns of. An allergy to the name or the family is said; anything that is in neither table is called "not compared".
ROOM = [[*(frozenset(w.strip() for w in p.split(",") if w.strip()) for p in row.split("|"))] for row in """
midazolam, versed | benzodiazepine |
diazepam, valium | benzodiazepine |
lorazepam, ativan | benzodiazepine |
triazolam, halcion | benzodiazepine |
fentanyl, sublimaze | opioid |
alfentanil, alfenta | opioid |
remifentanil, ultiva | opioid |
sufentanil, dsuvia | opioid |
morphine | opioid |
hydromorphone, dilaudid | opioid |
meperidine, demerol | opioid |
propofol, diprivan | | egg, eggs, soy, soya, soybean, soybeans, peanut, peanuts
etomidate, amidate | |
methohexital, brevital | barbiturate |
ketamine, ketalar | |
dexmedetomidine, precedex | |
ropivacaine, naropin | amide |
ondansetron, zofran | setron |
metoclopramide, reglan | |
famotidine, pepcid | |
ephedrine | |
epinephrine, adrenaline, adrenalin | | sulfite, sulfites, bisulfite, metabisulfite
glycopyrrolate, robinul | |
naloxone, narcan | |
flumazenil, romazicon | benzodiazepine |
hydralazine, apresoline | |
succinylcholine, anectine | |
rocuronium, zemuron | |
sugammadex, bridion | |
acetylcholine, miochol | |
carbachol, miostat | |
hyaluronidase, hylenex, vitrase, amphadase | | hyaluronidase, bee, bees, wasp, venom, bovine
trypan blue, visionblue, vision blue | |
acetaminophen, tylenol, paracetamol, ofirmev | | paracetamol
""".strip().splitlines()]
_FAMILY = {"benzodiazepine": r"benzodiazepines?|benzos?", "opioid": r"opioids?|opiates?|narcotics?|codeine|oxycodone|hydrocodone|oxycontin|percocet|percodan|vicodin|norco|tramadol|ultram|methadone|tapentadol|pain ?killers?|pain medic\w+",
           "amide": r"lidocaine|xylocaine|bupivacaine|marcaine|sensorcaine|mepivacaine|carbocaine|prilocaine|articaine|septocaine|local ana?esthe\w+|novocaine?|caines?|\w+caines", "setron": r"granisetron|kytril|palonosetron|aloxi|dolasetron|anzemet|setrons?", "barbiturate": r"barbiturates?|phenobarbital|pentobarbital|thiopental|pentothal"}
_ANY = re.compile(r"\bana?esthe\w+|\bsedati\w+|\bmalignant hyperthermia\b", re.I)


def _find(words: str, names) -> bool:
    return any(re.search(rf"\b{re.escape(n)}\b", words, re.I) for n in names)


def check_drug(name: str, eye: str, route: str, lists: dict) -> list[dict]:
    """This medicine against the allergies and diseases of the chart and those said and not entered yet: the check of every prescription (cds.alerts), and for what it does not know the names above."""
    allergies, problems = said_risks.not_on_chart(lists, "")
    have, meds = lists["allergies"] + allergies, [{"name": name, "eye": eye if route in ("drops", "eye") else "NA", "sig": "", "given": True, "label": name}]
    out = [{"what": "Medicine", "text": a["message"], "level": a["severity"] if a["severity"] == "stop" else "look", "id": a["id"]} for a in cds.alerts(have, lists["problems"] + problems, meds) + said_risks.unread_lines(lists, "", meds)]
    ours = [r for r in ROOM if _find(name, r[0])]
    said = [" ".join(filter(None, (a.get("substance"), a.get("said")))) for a in have]
    for names, family, also in ours:
        for a, words in zip(have, said):
            kin = {n for r in ROOM if r[1] & family for n in r[0]}
            if _find(words, names):
                out.append({"what": "Medicine", "text": f"{name}: documented allergy to {a['substance']}", "level": "stop"})
            elif family and (_find(words, kin) or re.search(rf"\b(?:{_FAMILY[next(iter(family))]})\b", words, re.I)):
                out.append({"what": "Medicine", "text": f"{name}: documented allergy to {a['substance']}, which is of the same kind", "level": "look"})
            elif _find(words, also):
                out.append({"what": "Medicine", "text": f"{name}: the label warns of an allergy to {a['substance']}", "level": "stop"})
    if ours:      # it is compared after all, as far as said here
        out = [x for x in out if not x.get("id", "").startswith("cds:unknown:")]
        rest = re.sub(r"[^a-z ]", " ", name.lower())
        for w in {n for r in ours for n in r[0]}:
            rest = re.sub(rf"\b{re.escape(w)}\b", " ", rest)
        if more := [w for w in rest.split() if len(w) > 3 and w not in ("with", "drops", "sodium", "citrate", "free", "preservative", "hydrochloride", "injection", "tablet", "solution") and not cds.known(w)]:
            out.append({"what": "Medicine", "text": f"\u201c{' '.join(more)}\u201d in this name was not compared with the allergies.", "level": "look"})
    for a, words in zip(have, said):
        if _ANY.search(words):
            out.append({"what": "Medicine", "text": f"On the allergy list: {a['substance']}", "level": "stop"})
    seen, kept = set(), []
    for x in out:
        if x["text"] not in seen:
            seen.add(x["text"])
            kept.append({k: x[k] for k in ("what", "text", "level")})
    return kept


# ---------- where the day stands ----------

def steps(s: dict, now: list[dict], noted: bool) -> list[dict]:
    """The five steps of the page: {"key", "name", "state": done | next | later | open | skip, "line"}. `next` = the one that comes now, `later` = behind it; an earlier one that was left out stays `open`. noted: the operative note is signed."""
    a, n, t, r, h = (one(now, p) for p in ONCE)
    begun, ended = moment(now, "surgery_start"), moment(now, "surgery_end")
    given, many = sum(x["part"] == "drug" for x in now), sum(x["part"] == "vitals" for x in now)
    count = ", ".join([f"{given} medicine{'s' * (given != 1)}"] * bool(given) + [f"measured {many} time{'s' * (many != 1)}"] * bool(many))
    off = s["status"] == "off"
    skip = kind_of(s, now) == "topical" and not n
    out = [("arrival", bool(a), a and f"{clock(a['at'])}, {EYES[a['marked']] + ' marked' if a['marked'] else 'no eye marked yet'}"),
           ("anesthesia", bool(n), f"{surgery.ANESTHESIA[n['kind']]}, ASA {n['asa']}" if n else "drops only" if skip else None),
           ("timeout", bool(t), t and f"{clock(t['at'])}, {EYES[t['eye']]}"),
           ("room", bool(ended or noted), ", ".join(filter(None, [f"{clock(begun)} to {clock(ended)}" if begun and ended else f"begun {clock(begun)}" if begun else f"ended {clock(ended)}" if ended else "", count])) or None),
           ("home", bool(h), f"{clock(h['at'])}{', with ' + h['escort'] if h.get('escort') else ''}" if h else f"may go home since {clock(r['at'])}" if r else None)]
    last = max((i for i, x in enumerate(out) if x[1] or x[0] == "room" and begun), default=-1)
    coming = next((i for i, (k, done, _) in enumerate(out) if not done and i >= last and not (k == "anesthesia" and skip) and not (off and k != "home")), None)
    return [{"key": k, "name": PARTS[k], "state": "done" if done else "next" if i == coming else "skip" if k == "anesthesia" and skip or off and k != "home" else "later" if coming is not None and i > coming else "open", "line": line} for i, (k, done, line) in enumerate(out)]


def waits_for(s: dict, now: list[dict], noted: bool) -> tuple[str | None, str | None]:
    """(the step that comes now, who it waits for: nurse | anesthesia | None)."""
    at = next((x["key"] for x in steps(s, now, noted) if x["state"] == "next"), None)
    if at == "home" and kind_of(s, now) != "topical" and not one(now, "release") and s["status"] != "off":
        return at, "release"
    return at, "anesthesia" if at == "anesthesia" else "nurse" if at else None
