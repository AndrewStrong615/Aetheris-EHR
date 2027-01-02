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

EYES = {**surgery.EYES, "OU": "both eyes"}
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


def hour(c: dict) -> str:
    """The time of one entry. `next`: after midnight, the patient was still here (worked out when it was written, surgery_day_routes.write)."""
    return clock(c["at"]) + (" after midnight" if c.get("next") else "")


def when(c: dict) -> tuple:
    """To compare two entries: after midnight comes behind everything of the day."""
    return bool(c.get("next")), c["at"]


def before_arrival(c: dict, k: str) -> str:
    """When they ate or drank (k: ate | drank): the last time the clock showed that before they came; `here` = it can have been after they came, and then it counts as that."""
    return clock(c[k]) + (" after arriving" if k in c.get("here", ()) else " the day before" if c[k] > c["at"] else "")


def _hours(c: dict, k: str, until: str) -> float:
    minutes = lambda t: int(t[:2]) * 60 + int(t[3:])      # noqa: E731
    return (minutes(until) - minutes(c[k]) + (1440 if c[k] > c["at"] and k not in c.get("here", ()) else 0)) / 60


# ---------- what was written ----------

def record_day(s: dict, rows: list[dict]) -> dt.date | None:
    """The day under which this operation's record stands: the planned one. An operation that was signed for the day after (past midnight) keeps the record of the evening on which the patient came."""
    day = s["planned_on"]
    if s["status"] == "done" and day and not any(r["day"] == day for r in rows) and any(r["day"] == day - dt.timedelta(days=1) for r in rows):
        return day - dt.timedelta(days=1)
    return day


def live(rows: list[dict], day: dt.date | None, every: bool = False) -> list[dict]:
    """What counts: written for this day, not corrected and not taken back, by the clock. Who has gone home and comes again on the same day begins anew with a new arrival (`again`): nothing from before it counts any more
    (an old time-out least of all). every: those of before as well, for the copy of the record."""
    over = {r["replaces"] for r in rows if r["replaces"]}
    good = [r for r in rows if r["day"] == day and r["entry_id"] not in over and not r["withdrawn"]]
    if not every:
        again = [r["recorded_at"] for r in rows if r["day"] == day and r["part"] == "arrival" and not r["replaces"] and r["content"].get("again")]
        good = [r for r in good if not again or r["recorded_at"] >= max(again)]
    return sorted(good, key=lambda r: (when(r["content"]), r["recorded_at"], str(r["entry_id"])))


def one(now: list[dict], part: str) -> dict | None:
    return next((r["content"] for r in now if r["part"] == part), None)


def moment(now: list[dict], what: str) -> dict | None:
    return next((r["content"] for r in now if r["part"] == "moment" and r["content"]["what"] == what), None)


def measured(now: list[dict]) -> list[dict]:
    """Every set of measurements, those of the arrival too, by the clock."""
    return [r["content"] for r in now if r["part"] in ("arrival", "vitals") and any(r["content"].get(k) is not None for k in LIMITS)]


def latest(now: list[dict]) -> list[dict]:
    """The last value of EACH number, as sets of one time: a pulse alone does not make the oxygen of a minute before go away."""
    out, have = [], set()
    for c in reversed(measured(now)):
        if new := {k: c[k] for k in LIMITS if c.get(k) is not None and k not in have}:
            have |= set(new)
            out.append({**new, **{k: c[k] for k in ("at", "next") if k in c}})
    return out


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
        out = [("Arrived", hour(c)), ("Wristband", "birthday compared with the chart"), ("The patient says", eye(c["says"])), ("Marked", eye(c["marked"]) if c["marked"] else "not yet"),
               ("Last ate", before_arrival(c, "ate") if c.get("ate") else None), ("Last drank", before_arrival(c, "drank") if c.get("drank") else None), ("Measured", numbers(c)), ("Goes home with", c.get("escort"))]
    elif part == "anesthesia":
        out = [("Seen at", hour(c)), ("Kind", surgery.ANESTHESIA[c["kind"]]), ("ASA class", str(c["asa"])), ("Airway (Mallampati)", str(c["airway"]) if c.get("airway") else None), ("Heart and lungs", c.get("exam")),
               ("Earlier anesthesia", c.get("earlier")), ("Talked about", yes("agreed", "plan and risks explained, the patient agrees"))]
    elif part == "timeout":
        out = [("Time-out", hour(c)), ("Compared", f"birthday from the wristband, {eye(c['eye'])} marked, {surgery.called(s)}"), ("In the room", c["present"]), ("Read out loud", " ".join(c.get("read") or []) or None), ("Went on because", c.get("despite"))]
    elif part == "vitals":
        out = [("Measured", f"{hour(c)}: {numbers(c)}")]
    elif part == "drug":
        where = f", {eye(c.get('eye') or s['eye'])}" if c["route"] in ("drops", "eye") else ""
        out = [("Given", f"{hour(c)}: {c['name']} {c['dose']}, {ROUTES[c['route']]}{where}"), ("Given although", " ".join(c.get("read") or []) or None)]
    elif part == "moment":
        out = [(MOMENTS[c["what"]], hour(c))]
    elif part == "release":
        out = [("May go home", hour(c))]
    else:
        out = [("Went home", hour(c)), ("With", c.get("escort")), ("Pain (0 to 10)", None if c.get("pain") is None else str(c["pain"])), ("Instructions", yes("told", "explained and given in writing"))]
    shown = None if part in ("timeout", "drug") else " ".join(c.get("read") or []) or None      # what stood there when somebody went on all the same
    return [(k, v) for k, v in [*out, ("Shown before it was saved", shown), ("Remark", c.get("note"))] if v]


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
    elif a and not t and s["status"] == "done":
        line("Time-out", "The operation is done, and no time-out is written down.")
    if t and begun and when(t) > when(begun):
        line("Time-out", f"The time-out was at {hour(t)}, after the operation was begun at {hour(begun)}.")
    return out


def watch(s: dict, now: list[dict], d: dict) -> list[dict]:
    """Everything that is open or odd right now, {"what", "text", "level": stop | look}, stops first. s: the operation.
    d: before (surgery.before), clock ("HH:MM" now, None once the day is over), asked (somebody went through the allergy list with the patient on this day and it has not changed), mixed (two people may share the chart),
    consent (None, or {state, note}), lens (surgery_routes._lens of this eye), namesake, medicines (the names on the list)."""
    out = of_entries(s, now)
    line = lambda what, text, level="look": out.append({"what": what, "text": text, "level": level})      # noqa: E731
    a, t = one(now, "arrival"), one(now, "timeout")
    begun, ended = moment(now, "surgery_start"), moment(now, "surgery_end")
    if a and not a["marked"] and not t:
        line("Eye", "No eye is marked yet.", "stop")
    if not a and (t or begun or ended):
        line("Eye", "No arrival is written down: nobody has asked the patient which eye.", "stop")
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
    if more_than_drops(s, now):
        if not one(now, "anesthesia"):
            line("Anesthesia", "No anesthesia check is written yet.")
        if a and not begun:
            at = d["clock"] or a["at"]
            for k, hours, words in (("ate", ATE, "ate"), ("drank", DRANK, "drank")):
                if not a.get(k):
                    line("Food and drink", f"Nobody has written when the patient last {words}.")
                elif _hours(a, k, at) < hours:
                    line("Food and drink", f"Last {words} at {before_arrival(a, k)}. {hours} hours are over at {clock(_plus(a[k], hours))}.")
        if slow := next((m for m in d["medicines"] if _SLOW.search(m)), None):
            line("Food and drink", f"{slow}: on the medication list, or named by the patient. It slows the stomach down, so the hours without food say less.")
    if a and not a.get("escort") and not one(now, "home"):
        line("Going home", "Nobody is written down who takes the patient home.")
    for m in latest(now):
        if odd := unusual(m):
            line("Measured", f"{hour(m)}: {' and '.join(odd)}.")
    if begun and ended and when(ended) < when(begun):
        line("Times", f"The operation ended at {hour(ended)}, before it was begun at {hour(begun)}.")
    for x in d["other"]:
        line("Other operation", x)
    return sorted(out, key=lambda x: x["level"] != "stop")


def _plus(at: str, hours: int) -> str:
    return f"{(int(at[:2]) + hours) % 24:02d}:{at[3:]}"


def kind_of(s: dict, now: list[dict]) -> str | None:
    """The anesthesia that was written down on the day, else the planned one."""
    return (one(now, "anesthesia") or {}).get("kind") or s["anesthesia"]


def sedated(now: list[dict]) -> list[dict]:
    """Medicines that make drowsy and were given into a vein, by mouth or another way than into the eye."""
    return [r["content"] for r in now if r["part"] == "drug" and r["content"]["route"] in ("iv", "mouth", "other") and _find(long_names(r["content"]["name"]), SEDATIVES)]


def more_than_drops(s: dict, now: list[dict]) -> bool:
    """Food, a physician's look before, a physician's yes before going home: asked for unless it is surely drops alone. "Topical" with midazolam into the vein is more."""
    return kind_of(s, now) != "topical" or bool(sedated(now))


def released(now: list[dict]) -> dict | None:
    """The physician's "may go home" that counts: after the end of the operation and after the last medicine that makes drowsy."""
    after = [when(x) for x in (moment(now, "surgery_end"), *sedated(now)) if x]
    return next((r["content"] for r in reversed(now) if r["part"] == "release" and all(when(r["content"]) >= x for x in after)), None)


AT_TIMEOUT = ("Going home",)      # not read out loud before an operation: it belongs to the end of the day


def to_read(part: str, c: dict, s: dict, now: list[dict], found: list[dict], d: dict) -> list[dict]:
    """What is read once more before this entry is saved, as it will stand with the entry in it. found: watch() of that."""
    eye = [x for x in found if x["what"] in ("Eye", "This patient")]
    if d["over"] and len(now) == 1:
        return [{"what": "This day", "text": f"It is written under {surgery.day_words(s['day'])}, the day this operation was planned for. If the patient came today, change its day first (page Surgery).", "level": "look"}, *to_read(part, c, s, now, found, {**d, "over": False})]
    at_timeout = [x for x in found if x["what"] not in AT_TIMEOUT]
    if part == "arrival":
        return [*eye, *[x for x in found if x["what"] == "Measured"]]
    if part == "anesthesia":
        return [x for x in found if x["what"] not in ("Going home", "Lens", "Lens box", "Floppy iris", "Consent", "Anesthesia", "Still open")]
    if part == "timeout":
        return at_timeout
    if part == "vitals":
        return [{"what": "Measured", "text": f"{hour(c)}: {' and '.join(odd)}.", "level": "look"}] if (odd := unusual(c)) else []
    if part == "moment":
        if c["what"] != "surgery_start":
            return _order(c, now)
        heard = set((one(now, "timeout") or {}).get("read") or [])      # what has changed since the time-out was read by nobody
        return _order(c, now) + [x for x in at_timeout if x["level"] == "stop" or x["text"] not in heard]
    if part == "drug":
        other = [{"what": "Eye", "text": f"These words name the {EYES[c['eye']].upper()}. Planned is the {EYES[s['eye']]}.", "level": "stop"}] if c.get("eye") and c["eye"] != s["eye"] else []
        # the first one that makes drowsy, and no physician has looked at the patient: now it is more than drops
        drowsy = [x for x in found if x["what"] in ("Anesthesia", "Food and drink")] if sedated([{"part": "drug", "content": c}]) and len(sedated(now)) == 1 and not one(now, "anesthesia") else []
        return other + check_drug(c["name"], c.get("eye") or s["eye"], c["route"], d["lists"]) + drowsy + ([] if d["asked"] else [x for x in found if x["what"] == "Allergies" and x["text"].startswith("Nobody has gone")])
    # release, home
    out, look = [], lambda text: out.append({"what": "Going home", "text": text, "level": "look"})
    ended = moment(now, "surgery_end")
    if s["status"] != "off" and not ended and not d["noted"]:
        look("No end of the operation is written down.")
    if not any(ended and when(m) >= when(ended) for m in measured(now)) and s["status"] != "off":
        look("Nothing was measured after the operation.")
    out += [x for x in found if x["what"] in ("Measured", "Other operation")]
    if part == "home":
        if ended and when(c) < when(ended):
            look(f"The operation ended at {hour(ended)}, after this time.")
        if more_than_drops(s, now) and not released(now):
            early = one(now, "release")
            look(f"A physician wrote \u201cmay go home\u201d at {hour(early)}, before the operation ended or before the last medicine that makes drowsy." if early else "No physician has written that the patient may go home.")
        if not c.get("escort") and more_than_drops(s, now):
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
    wrong = [n for n in names if (x := moment(now, n)) and n != c["what"] and (names.index(n) < i and when(x) > when(c) or names.index(n) > i and when(x) < when(c))]
    return [{"what": "Times", "text": f"{MOMENTS[c['what']]} at {hour(c)}, and {MOMENTS[n].lower()} at {hour(moment(now, n))}.", "level": "look"} for n in wrong]


# ---------- medicines ----------

# What is given around an operation and does not stand in drug_labels.py: names | family | what else a label warns of. An allergy to the name or the family is said; anything that is in neither table is called "not compared".
ROOM = [[*(frozenset(w.strip() for w in p.split(",") if w.strip()) for p in row.split("|"))] for row in """
midazolam, versed | benzodiazepine |
diazepam, valium | benzodiazepine |
lorazepam, ativan | benzodiazepine |
triazolam, halcion | benzodiazepine |
alprazolam, xanax | benzodiazepine |
clonazepam, klonopin | benzodiazepine |
temazepam, restoril | benzodiazepine |
codeine, tylenol #3, tylenol 3, tylenol no. 3, tylenol #4 | opioid |
oxycodone, oxycontin, roxicodone, percocet, percodan, endocet | opioid |
hydrocodone, vicodin, norco, lortab, lorcet | opioid |
tramadol, ultram | opioid |
nalbuphine, nubain, butorphanol, stadol, buprenorphine, methadone, tapentadol, nucynta | opioid |
fentanyl, sublimaze | opioid |
alfentanil, alfenta | opioid |
remifentanil, ultiva | opioid |
sufentanil, dsuvia | opioid |
morphine | opioid |
hydromorphone, dilaudid | opioid |
meperidine, demerol | opioid |
propofol, diprivan | | egg, eggs, soy, soya, soybean, soybeans, lecithin
etomidate, amidate | |
methohexital, brevital | barbiturate |
ketamine, ketalar | |
dexmedetomidine, precedex | |
ropivacaine, naropin | amide |
lidocaine, xylocaine, akten, shugarcaine | amide |
bupivacaine, marcaine, sensorcaine | amide |
mepivacaine, carbocaine, polocaine | amide |
sevoflurane, desflurane, isoflurane, nitrous oxide | |
bss, balanced salt, balanced salt solution, lactated ringer's, lactated ringers, ringer's lactate, normal saline, saline, sodium chloride, dextrose, sterile water, oxygen | |
healon, viscoat, provisc, duovisc, discovisc, amvisc, hyaluronate, endocoat | | hyaluronate, hyaluronic, chondroitin, viscoelastic, healon, viscoat, rooster, avian, poultry, feathers
ocucoat, hypromellose, goniosoft, methylcellulose, celluvisc | |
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
_FAMILY = {"benzodiazepine": r"benzodiazepines?|benzos?", "opioid": r"opioids?|opiates?|narcotics?|pain ?killers?|pain (?:med\w*|pills?)",
           "amide": r"prilocaine|articaine|septocaine|local ana?esthe\w+|novocaine?|procaine|dental (?:numbing|shots?|ana?esthe\w+)|numbing \w+|caines?|\w+caines", "setron": r"granisetron|kytril|palonosetron|aloxi|dolasetron|anzemet|setrons?", "barbiturate": r"barbiturates?|phenobarbital|pentobarbital|thiopental|pentothal"}
# how they are written on a syringe or a compounded bottle ("Dex-Moxi-Ketor", "lido with epi", "sux"): every part is compared by its whole name
_SHORT = {"epi": "epinephrine", "lido": "lidocaine", "bupi": "bupivacaine", "sux": "succinylcholine", "roc": "rocuronium", "ketor": "ketorolac", "brom": "bromfenac", "nepaf": "nepafenac", "nepa": "nepafenac", "moxi": "moxifloxacin", "gati": "gatifloxacin",
          "levo": "levofloxacin", "cipro": "ciprofloxacin", "dex": "dexamethasone", "dexa": "dexamethasone", "pred": "prednisolone", "tri": "triamcinolone", "vanc": "vancomycin", "vanco": "vancomycin", "gent": "gentamicin", "tobra": "tobramycin", "cefur": "cefuroxime",
          "phenyl": "phenylephrine", "trop": "tropicamide", "cyclo": "cyclopentolate", "midaz": "midazolam", "fent": "fentanyl", "ativan": "lorazepam", "hcl": "", "mko": "midazolam, ketamine, ondansetron", "bac": "benzalkonium"}
_PM = re.compile(r"\b(?:tylenol|advil|aleve|motrin) pm\b", re.I)
SEDATIVES = {n for r in ROOM if r[1] & {"benzodiazepine", "opioid", "barbiturate"} and "flumazenil" not in r[0] for n in r[0]} | {"propofol", "diprivan", "ketamine", "ketalar", "etomidate", "amidate", "dexmedetomidine", "precedex", "sevoflurane", "desflurane", "isoflurane", "nitrous oxide"}
_RELAXES = {"succinylcholine", "anectine", "sevoflurane", "desflurane", "isoflurane"}
# an entry of the allergy list that names no medicine: whom it concerns. "Anesthesia: nausea" says nothing about a dilating drop
_GENERAL = ((re.compile(r"\bana?esthe\w+|\bsedati\w+", re.I), lambda name: _find(name, SEDATIVES | _RELAXES) or re.search(r"caine\b", name, re.I)), (re.compile(r"\bmalignant hyperthermia\b", re.I), lambda name: _find(name, _RELAXES)))
# the few diseases that are compared here, beside those of every prescription (cds.alerts): in the words or the code of the chart | which medicines | stop or look
_ILLNESS = ((re.compile(r"\bmalignant hyperthermia\b|T88\.3", re.I), _RELAXES, "stop"), (re.compile(r"\bmuscular dystrophy\b|G71\.0", re.I), {"succinylcholine", "anectine"}, "stop"), (re.compile(r"\bsleep apn\w+|G47\.3", re.I), SEDATIVES, "look"),
            (re.compile(r"\bmyasthenia\b|G70\.0", re.I), SEDATIVES | {"rocuronium", "zemuron", "succinylcholine", "anectine"}, "look"), (re.compile(r"\blong qt\b|I45\.81", re.I), {"ondansetron", "zofran"}, "stop"), (re.compile(r"\bparkinson\w*|G20", re.I), {"metoclopramide", "reglan"}, "stop"))
_FILLER = {"with", "and", "w", "in", "the", "of", "for", "to", "mg", "ml", "mcg", "cc", "units", "unit", "iu", "drop", "drops", "gtt", "sodium", "citrate", "free", "preservative", "pf", "hydrochloride", "hcl", "injection", "inj", "tablet", "tablets", "solution", "ointment", "gel", "ophthalmic", "intracameral",
           "subconjunctival", "iv", "po", "left", "right", "eye", "both", "od", "os", "ou", "melt", "troche", "usp", "kit", "n", "s", "no", "x", "sterile", "oral", "sublingual", "plus", "pm", "block", "topical", "strip", "strips", "diluted", "dilute", "cap", "capsule", "nasal", "cannula", "l"}


def long_names(name: str) -> str:
    """The name with every short form written out behind it."""
    more = [_SHORT[w] for w in re.findall(r"[a-z]+", name.lower()) if _SHORT.get(w)] + ["diphenhydramine"] * bool(_PM.search(name))
    return f"{name} ({', '.join(more)})" if more else name


_NAMED = (("OU", re.compile(r"\bboth\b|\bOU\b", re.I)), ("OS", re.compile(r"\bleft\b|\bOS\b", re.I)), ("OD", re.compile(r"\bright\b|\bOD\b", re.I)))


def named_eye(words: str) -> str | None:
    """"1 drop in the LEFT eye": the eye somebody wrote beside a drop or an injection into the eye."""
    found = [e for e, x in _NAMED if x.search(words)]
    return None if not found else found[0] if len(found) == 1 or found[0] == "OU" else "OU"


def _find(words: str, names) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", words, re.I) for n in names)


def check_drug(name: str, eye: str, route: str, lists: dict) -> list[dict]:
    """This medicine against the allergies and diseases of the chart and those said and not entered yet: the check of every prescription (cds.alerts), and for what it does not know the names above."""
    allergies, problems = said_risks.not_on_chart(lists, "")
    have, ill, whole = lists["allergies"] + allergies, lists["problems"] + problems, long_names(name)
    parts = [name, *(x for x in re.findall(r"[a-z]+", whole[len(name):]) if x)]      # each part of a compounded bottle by itself: the third one of "Dex-Moxi-Ketor" was compared with nothing
    out = []
    for p in parts:
        meds = [{"name": p, "eye": eye if route in ("drops", "eye") else "NA", "sig": "", "given": True, "label": name}]
        out += [{"what": "Medicine", "text": a["message"], "level": a["severity"] if a["severity"] == "stop" else "look", "id": a["id"]} for a in cds.alerts(have, ill, meds) + said_risks.unread_lines(lists, "", meds)]
    ours = [r for r in ROOM if _find(whole, r[0])]
    said = [" ".join(filter(None, (a.get("substance"), a.get("said")))) for a in have]
    for names, family, also in ours:
        for a, words in zip(have, said):
            kin = {n for r in ROOM if r[1] & family for n in r[0]}
            unread = lambda x: x["text"].startswith("The drug checks cannot read")      # noqa: E731
            if any(a["substance"] in x["text"] and not unread(x) and (x["level"] == "stop" or " family" in x["text"]) for x in out):
                continue                                    # said already
            if _find(long_names(words), names):
                out.append({"what": "Medicine", "text": f"{name}: documented allergy to {a['substance']}", "level": "stop"})
            elif family and (_find(words, kin) or re.search(rf"\b(?:{_FAMILY[next(iter(family))]})(?!\w)", words, re.I)):
                out.append({"what": "Medicine", "text": f"{name}: documented allergy to {a['substance']}, which is of the same kind", "level": "look"})
            elif _find(words, also):
                out.append({"what": "Medicine", "text": f"{name}: the label warns of an allergy to {a['substance']}", "level": "stop"})
    near = {a["substance"] for a in have if any(f"documented allergy to {a['substance']}, which" in x["text"] or x["text"].endswith(f"allergy to {a['substance']}") for x in out)}
    out = [x for x in out if not (x["text"].startswith("The drug checks cannot read") and any(f"\u201c{n}\u201d" in x["text"] for n in near))]      # it was compared after all
    if ours or len(parts) > 1:      # it is compared after all, as far as said here
        out = [x for x in out if not x.get("id", "").startswith("cds:unknown:")]
        rest = name.lower()
        for w in sorted({n for r in ours for n in r[0]}, key=len, reverse=True):
            rest = re.sub(rf"(?<!\w){re.escape(w)}(?!\w)", " ", rest)
        if more := [w for w in re.findall(r"[a-z]+", re.sub(r"'s\b", "", rest)) if w not in _FILLER and w not in _SHORT and not cds.known(w)]:
            out.append({"what": "Medicine", "text": f"\u201c{' '.join(more)}\u201d in this name was not compared with the allergies.", "level": "look"})
    for a, words in zip(have, said):
        if any(x.search(words) and concerns(whole) for x, concerns in _GENERAL):
            out.append({"what": "Medicine", "text": f"On the allergy list: {a['substance']}", "level": "stop"})
    for p in ill:
        words = f"{p.get('code') or ''} {p.get('description') or ''}"
        for x, whom, level in _ILLNESS:
            if x.search(words) and _find(whole, whom) and not re.search(r"\b(?:no|denies|family|mother|father|brother|sister)\b", words, re.I):
                out.append({"what": "Medicine", "text": f"{name}: {p.get('description') or p['code']} is on the problem list", "level": level})
    seen, kept = set(), []
    for x in out:
        if x["text"] not in seen:
            seen.add(x["text"])
            kept.append({k: x[k] for k in ("what", "text", "level")})
    return kept


# ---------- where the day stands ----------

def steps(s: dict, now: list[dict], noted: bool) -> list[dict]:
    """The five steps of the page: {"key", "name", "state": done | next | later | open | skip, "line"}. `next` = the one that comes now, `later` = behind it; an earlier one that was left out stays `open`. noted: the operative note is signed."""
    a, n, t, h, r = *(one(now, p) for p in ("arrival", "anesthesia", "timeout", "home")), released(now)
    begun, ended = moment(now, "surgery_start"), moment(now, "surgery_end")
    given, many = sum(x["part"] == "drug" for x in now), sum(x["part"] == "vitals" for x in now)
    count = ", ".join([f"{given} medicine{'s' * (given != 1)}"] * bool(given) + [f"measured {many} time{'s' * (many != 1)}"] * bool(many))
    off = s["status"] == "off"
    skip = not more_than_drops(s, now) and not n
    out = [("arrival", bool(a), a and f"{hour(a)}, {EYES[a['marked']] + ' marked' if a['marked'] else 'no eye marked yet'}"),
           ("anesthesia", bool(n), f"{surgery.ANESTHESIA[n['kind']]}, ASA {n['asa']}" if n else "drops only" if skip else None),
           ("timeout", bool(t), t and f"{hour(t)}, {EYES[t['eye']]}"),
           ("room", bool(ended or noted), ", ".join(filter(None, [f"{hour(begun)} to {hour(ended)}" if begun and ended else f"begun {hour(begun)}" if begun else f"ended {hour(ended)}" if ended else "", count])) or None),
           ("home", bool(h), f"{hour(h)}{', with ' + h['escort'] if h.get('escort') else ''}" if h else f"may go home since {hour(r)}" if r else None)]
    last = max((i for i, x in enumerate(out) if x[1] or x[0] == "room" and begun), default=-1)
    coming = next((i for i, (k, done, _) in enumerate(out) if not done and i >= last and not (k == "anesthesia" and skip) and not (off and k != "home")), None)
    return [{"key": k, "name": PARTS[k], "state": "done" if done else "next" if i == coming else "skip" if k == "anesthesia" and skip or off and k != "home" else "later" if coming is not None and i > coming else "open", "line": line} for i, (k, done, line) in enumerate(out)]


def waits_for(s: dict, now: list[dict], noted: bool) -> tuple[str | None, str | None]:
    """(the step that comes now, who it waits for: nurse | anesthesia | None)."""
    at = next((x["key"] for x in steps(s, now, noted) if x["state"] == "next"), None)
    if at == "home" and more_than_drops(s, now) and not released(now) and s["status"] != "off":
        return at, "release"
    return at, "anesthesia" if at == "anesthesia" else "nurse" if at else None
