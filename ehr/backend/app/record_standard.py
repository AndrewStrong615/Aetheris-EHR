"""The copy of a record in the two forms that the computers of other practices read: C-CDA (a Continuity of Care Document) and FHIR (an R4 document). They lie beside the page in the same file
(record_copy.py), so that the front desk does nothing for them; nothing is sent anywhere.

Two rules. The WORDS are those of the page: each of its sections becomes a section here, word for word, so a new kind of entry on the chart cannot be forgotten in these files; what is left out is a
short list (LEFT) and is said in them. The CODED entries (allergies, medicines, problems, treatments, pressures and vision) say no more than the chart does: a medicine or an allergy was typed in words,
so it goes out as words and never with a code somebody guessed; a day nobody knows is "unknown"; an empty allergy list is "no known allergies" only if the patient said so.

Written after HL7's own packages: C-CDA 5.0.0 (hl7.cda.us.ccda), FHIR R4 (4.0.1) and the International Patient Summary 2.0.0 (hl7.fhir.uv.ips), whose sections it uses. Not certified by anybody."""
import datetime as dt
import html.parser
import json
import re
import uuid

from . import coding, med_list, told_meds
from .record_copy import EYES, PAIRS, TURNS, _drug, day, of_day

FOLDER = "for-another-practice/"
LEFT = ("Signed forms", "Notes for work or school, and facts for the insurer", "Phone calls and what was said at a booking", "Text messages about visits", "Bills and payments")
LOINC, SNOMED, ICD10 = ("2.16.840.1.113883.6.1", "http://loinc.org"), ("2.16.840.1.113883.6.96", "http://snomed.info/sct"), ("2.16.840.1.113883.6.90", "http://hl7.org/fhir/sid/icd-10-cm")
SITE = {"OD": [("18944008", "Right eye")], "OS": [("8966001", "Left eye")], "OU": [("18944008", "Right eye"), ("8966001", "Left eye")]}
SEVERITY = {"mild": ("255604002", "Mild"), "moderate": ("6736007", "Moderate"), "severe": ("24484000", "Severe")}
LANGUAGES = {"english": "en", "spanish": "es", "french": "fr", "german": "de", "chinese": "zh", "mandarin": "zh", "cantonese": "yue", "vietnamese": "vi", "korean": "ko", "russian": "ru", "arabic": "ar", "hindi": "hi", "portuguese": "pt", "tagalog": "tl", "polish": "pl", "italian": "it", "farsi": "fa", "persian": "fa", "urdu": "ur", "japanese": "ja"}
# a section of the page -> (LOINC code, its name, the C-CDA template of such a section). Any other one goes out as plain words under its own title.
CODES = {"Allergies": ("48765-2", "Allergies and adverse reactions", ("2.16.840.1.113883.10.20.22.2.6.1", "2015-08-01")), "Medicines": ("10160-0", "History of medication use", ("2.16.840.1.113883.10.20.22.2.1.1", "2014-06-09")),
         "Problems": ("11450-4", "Problem list", ("2.16.840.1.113883.10.20.22.2.5.1", "2015-08-01")), "Measurements": ("30954-2", "Relevant diagnostic tests and/or laboratory data", ("2.16.840.1.113883.10.20.22.2.3.1", "2015-08-01")),
         "Treatments": ("47519-4", "History of procedures", ("2.16.840.1.113883.10.20.22.2.7.1", "2014-06-09")), "History": ("29762-2", "Social history", ("2.16.840.1.113883.10.20.22.2.17", "2015-08-01")),
         "Coming up": ("18776-5", "Plan of care note", ("2.16.840.1.113883.10.20.22.2.10", "2014-06-09"))}
NOTE = ("48767-8", "Annotation comment")
ALWAYS = {"Allergies": "", "Medicines": "", "Problems": "", "Measurements": "No eye pressure or vision is on file in this copy.", "Treatments": "No treatment is on file in this copy.", "History": "Nobody has written down a health, family or social history here."}


# ---------- the words of the page ----------

class _Words(html.parser.HTMLParser):
    """The page -> {title of a section: [("h" | "p", text) | ("list", [text]) | ("table", head, rows)]}. Every word between the tags is kept, whatever the tag is."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.sections, self.at, self.text, self.row, self.head, self.rows, self.items, self.title, self.skip = [], None, [], None, None, None, None, False, 0

    def _flush(self, kind="p"):
        words = " ".join("".join(self.text).split()) if kind != "words" else "".join(self.text).strip()
        self.text = []
        if words and self.at is not None:
            self.at.append(("p" if kind == "words" else kind, words))

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "svg"):
            self.skip += 1
        elif tag == "section":
            self._flush()
            self.at = []
            self.sections.append([None, self.at])
        elif tag == "h2":
            self.text, self.title = [], True
        elif tag in ("h3", "h4", "p", "ul", "table", "article", "div", "figure", "figcaption", "header", "footer") and self.row is None and self.items is None:
            self._flush()
        if tag == "ul":
            self.items = []
        elif tag == "table":
            self.head, self.rows = [], []
        elif tag == "tr":
            self.row = []
        elif tag in ("li", "td", "th"):
            self.text = []

    def handle_endtag(self, tag):
        if tag in ("style", "svg"):
            self.skip -= 1
        elif tag == "h2":
            self.sections[-1][0], self.text, self.title = "".join(self.text).strip(), [], False
        elif tag in ("h3", "h4"):
            self._flush("h")
        elif tag == "li":
            self.items.append("".join(self.text).strip())
            self.text = []
        elif tag == "ul":
            if self.at is not None and self.items:
                self.at.append(("list", self.items))
            self.items = None
        elif tag in ("td", "th"):
            self.row.append((tag, "".join(self.text).strip()))
            self.text = []
        elif tag == "tr":
            if self.row and all(t == "th" for t, _ in self.row):
                self.head = [x for _, x in self.row]
            elif self.row:
                self.rows.append([x for _, x in self.row])
            self.row = None
        elif tag == "table":
            if self.at is not None and self.rows:
                self.at.append(("table", self.head, self.rows))
            self.head = self.rows = None
        elif tag in ("p", "figcaption", "article", "section", "div"):
            self._flush("words" if tag == "p" else "p")

    def handle_data(self, data):
        if not self.skip:
            self.text.append(data)


def words(page: str) -> list[tuple[str, list]]:
    w = _Words()
    w.feed(re.sub(r"<img\b[^>]*>", "", page))      # the pictures themselves are files of their own beside the page
    w.close()
    return [(t, parts) for t, parts in w.sections if t]


_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")      # no XML file may hold these


def _esc(x) -> str:
    return _ILLEGAL.sub("", str(x).translate(TURNS)).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _tag(name, attrs=None, *inside) -> str:
    """One element. What is inside is finished XML; words go in through _esc."""
    a = "".join(f' {k}="{_esc(v)}"' for k, v in (attrs or {}).items() if v is not None)
    body = "".join(x for x in inside if x)
    return f"<{name}{a}>{body}</{name}>" if body else f"<{name}{a}/>"


def _layout(key: str, parts: list, cda: bool) -> str:
    """The words of one section as C-CDA narrative or as XHTML. Each row and each item has a number (`ID`), so that a coded entry can point at the very words it stands for."""
    out, n = [], 0
    mark = lambda: {"ID" if cda else "id": f"{key}{n}"}      # noqa: E731
    lines = lambda x: ("<br/>").join(_esc(y) for y in x.split("\n"))      # noqa: E731
    for p in parts:
        if p[0] == "h":
            out.append(_tag("paragraph", None, _tag("content", {"styleCode": "Bold"}, _esc(p[1]))) if cda else _tag("p", None, _tag("b", None, _esc(p[1]))))
        elif p[0] == "p":
            out.append(_tag("paragraph" if cda else "p", None, lines(p[1])))
        elif p[0] == "list":
            items = []
            for x in p[1]:
                n += 1
                items.append(_tag("item" if cda else "li", mark(), lines(x)))
            out.append(_tag("list" if cda else "ul", None, *items))
        else:
            rows = []
            for r in p[2]:
                n += 1
                rows.append(_tag("tr", mark(), *(_tag("td", None, lines(x)) or "<td/>" for x in r)))
            out.append(_tag("table", None, _tag("thead", None, _tag("tr", None, *(_tag("th", None, _esc(h)) for h in p[1]))) if any(p[1]) else "", _tag("tbody", None, *rows)))
    return "".join(out)


# ---------- what both files hold ----------

def _id(*what) -> str:
    """A number for this file alone: the same entry has the same one in every copy, and it says nothing about the numbers in here."""
    return str(uuid.uuid5(uuid.UUID("6f0f2a54-6b7e-4e43-9a50-7f1f5a2c8a11"), "/".join(map(str, what))))


def _both(d: dict, page: str) -> list[dict]:
    """[{title, key, code, template, parts, nothing}] in the order of the page, the sections every reader expects first."""
    found = dict(words(page))
    out = []
    for title in [*ALWAYS, *(t for t in found if t not in ALWAYS)]:
        if title in LEFT:
            continue
        code, name, template = CODES.get(title, (*NOTE, None))
        parts = found.get(title) or [("p", ALWAYS[title])]
        out.append({"title": title, "key": re.sub(r"[^a-z]", "", title.lower())[:12], "code": code, "name": name, "template": template, "parts": parts, "nothing": title not in found})
    left = [t for t in found if t in LEFT]
    about = [f"Made on {day(d['today'])} by {d['clinic']['name']} for another practice's computer. The same words, and every picture, stand in the page record.html and the files beside it."]
    if d["since"]:
        about.append(f"It holds what happened or was written down on {day(d['since'])} or later, and the lists of allergies, medicines and problems as they are now.")
    about.append("Not in it: visits that are not signed yet or were cancelled, drafts, and things that were filed here by mistake." + (" Only in the page record.html: " + "; ".join(x[0].lower() + x[1:] for x in left) + "." if left else ""))
    about.append("Medicines and allergies are written in the words of the chart, without a drug code.")
    return [*out, {"title": "About this file", "key": "about", "code": NOTE[0], "name": NOTE[1], "template": None, "parts": [("p", x) for x in about], "nothing": False}]


def _nobody_has_any(d) -> bool:
    return not d["allergies"] and not d["said"]["allergies"] and bool((d["asked"].get("allergies") or {}).get("known_none"))


def _medicines(d) -> list[tuple[dict, int]]:
    """(the line, the number of its row in the section's words)"""
    between = len(d["said"]["stops"]) + len(d["said"]["taken"]) + len(d["said"]["elsewhere"])
    return [(m, i + 1) for i, m in enumerate(d["medications"])] + [(m, len(d["medications"]) + between + i + 1) for i, m in enumerate(d["earlier"])]


def _problems(d) -> list[tuple[dict, int]]:
    return [(x, i + 1) for i, x in enumerate(d["problems"])] + [(x, len(d["problems"]) + len(d["said"]["problems"]) + i + 1) for i, x in enumerate(d["over"])]


def _measured(d) -> list[dict]:
    """Vision and pressure, one per visit, kind and eye, in the order of the page. The number of its row: one row is one visit. A visit that was corrected later says so in the words."""
    out, row = [], 0
    for v in d["visits"]:
        f = next(n for n in reversed(d["notes"][v["encounter_id"]]) if n["kind"] == "signed")["content"].get("findings") or {}
        fixed = any(n["kind"] == "amendment" and "billing_codes" not in n["content"] for n in d["notes"][v["encounter_id"]])
        got = [(k, label, e, f.get(f"{k}_{e.lower()}")) for k, label in PAIRS[:3] for e in ("OD", "OS")]
        got = [x for x in got if x[3] not in (None, "")]
        row += bool(got)
        out += [{"id": _id(v["encounter_id"], k, e), "visit": v, "kind": k, "label": label.removesuffix(" (mmHg)") + f", {EYES[e]}", "eye": e, "value": str(x), "row": row, "fixed": fixed} for k, label, e, x in got]
    return out


def _number(m) -> str | None:
    """An eye pressure that is a plain number; "soft" or "18, repeat 17" stays in words."""
    return m["value"] if m["kind"] == "iop" and re.fullmatch(r"\d{1,2}(\.\d)?", m["value"]) else None


def _official(x, today) -> str | None:
    """The official name of a diagnosis code, so that the code never stands beside another disease's words unseen."""
    try:
        return coding.icd10(today).get(x["code"])
    except LookupError:
        return None


# ---------- C-CDA ----------

def _t(root, ext=None):
    return _tag("templateId", {"root": root, "extension": ext})


def _code(tag, code, name, system=LOINC, *inside, **attrs):
    return _tag(tag, {**attrs, "code": code, "displayName": name, "codeSystem": system[0]}, *inside)


def _when(x) -> str:
    """A day, or a moment with its time zone."""
    return x.strftime("%Y%m%d%H%M%S%z") if isinstance(x, dt.datetime) else x.strftime("%Y%m%d")


def _said(text, ref) -> str:
    return _tag("originalText", None, _esc(text), _tag("reference", {"value": f"#{ref}"}))


def _sites(tag, eye) -> str:
    return "".join(_code(tag, c, n, SNOMED) for c, n in SITE.get(eye, []))


OBS = {"classCode": "OBS", "moodCode": "EVN"}
ASSERTION = _tag("code", {"code": "ASSERTION", "codeSystem": "2.16.840.1.113883.5.4"})
DONE = _tag("statusCode", {"code": "completed"})
NO_DAY = _tag("effectiveTime", None, _tag("low", {"nullFlavor": "UNK"}))


def _cda_allergy(a, i) -> str:
    """a None: the patient said that there are none."""
    ref = f"allergies{i}"
    severe = _tag("entryRelationship", {"typeCode": "SUBJ", "inversionInd": "true"}, _tag("observation", OBS, _t("2.16.840.1.113883.10.20.22.4.8", "2014-06-09"), _tag("code", {"code": "SEV", "codeSystem": "2.16.840.1.113883.5.4"}),
                  DONE, _code("value", *SEVERITY[a["severity"]], SNOMED, **{"xsi:type": "CD"}))) if a and a["severity"] in SEVERITY else ""
    reaction = _tag("entryRelationship", {"typeCode": "MFST", "inversionInd": "true"}, _tag("observation", OBS, _t("2.16.840.1.113883.10.20.22.4.9", "2014-06-09"), _tag("id", {"root": _id(a["allergy_id"], "reaction")}), ASSERTION,
                    _tag("text", None, _esc(a["reaction"])), DONE, NO_DAY, _tag("value", {"xsi:type": "CD", "nullFlavor": "UNK"}, _tag("originalText", None, _esc(a["reaction"]))), severe)) if a and a["reaction"] else ""
    observation = _tag("observation", {**OBS, "negationInd": None if a else "true"}, _t("2.16.840.1.113883.10.20.22.4.7", "2014-06-09"), _t("2.16.840.1.113883.10.20.24.3.90", "2014-06-09"), _tag("id", {"root": _id(a["allergy_id"] if a else ref, "said")}), ASSERTION, DONE, NO_DAY,
                       _code("value", "419199007", "Allergy to substance", SNOMED, **{"xsi:type": "CD"}),
                       _tag("participant", {"typeCode": "CSM"}, _tag("participantRole", {"classCode": "MANU"}, _tag("playingEntity", {"classCode": "MMAT"}, _tag("code", {"nullFlavor": "UNK"}, _said(a["substance"], ref)) if a else _tag("code", {"nullFlavor": "NA"}), _tag("name", None, _esc(a["substance"])) if a else ""))),
                       reaction or severe)
    return _tag("entry", {"typeCode": "DRIV"}, _tag("act", {"classCode": "ACT", "moodCode": "EVN"}, _t("2.16.840.1.113883.10.20.22.4.30", "2015-08-01"), _tag("id", {"root": _id(a["allergy_id"] if a else ref)}), _tag("code", {"code": "CONC", "codeSystem": "2.16.840.1.113883.5.6"}),
                                                    _tag("statusCode", {"code": "active"}), _tag("effectiveTime", None, _tag("low", {"value": _when(a["recorded_at"])} if a else {"nullFlavor": "UNK"})), _tag("entryRelationship", {"typeCode": "SUBJ"}, observation)))


def _how_now(d, m) -> tuple[bool, str]:
    """(nobody says that it is not used now, how to use it with what speaks against it): the patient's own words on the line, and a doctor's plan that may have stopped it. The word "active" must not stand there alone."""
    open_ = m["status"] == "active" and any(med_list.drugs(m["name"]) & med_list.drugs(x) or any(w in x.lower() for w in med_list.drugs(m["name"])) for x in d["said"]["stops"])
    words = (m["sig"], told_meds.used(m), "A doctor's plan may have stopped or changed it, and that is not settled yet" if open_ else "")
    return m.get("use_kind") != "not using", ". ".join(x.rstrip(".") for x in words if x)


def _cda_medicine(d, m, i) -> str:
    ref, on = f"medicines{i}", m["status"] == "active"
    used, how = _how_now(d, m)
    sig = _tag("entryRelationship", {"typeCode": "COMP"}, _tag("substanceAdministration", {"classCode": "SBADM", "moodCode": "EVN"}, _t("2.16.840.1.113883.10.20.22.4.147"), _code("code", "76662-6", "Medication Instructions"), _tag("text", None, _esc(how)),
               _tag("consumable", None, _tag("manufacturedProduct", None, _tag("manufacturedLabeledDrug", {"nullFlavor": "NA"}))))) if how else ""
    return _tag("entry", {"typeCode": "DRIV"}, _tag("substanceAdministration", {"classCode": "SBADM", "moodCode": "EVN"}, _t("2.16.840.1.113883.10.20.22.4.16", "2014-06-09"), _tag("id", {"root": _id(m["med_id"])}), _tag("text", None, _tag("reference", {"value": f"#{ref}"})),
                                                    _tag("statusCode", {"code": "aborted" if not on else "active" if used else "suspended"}), _tag("effectiveTime", {"xsi:type": "IVL_TS"}, _tag("low", {"nullFlavor": "UNK"}), "" if on else _tag("high", {"value": _when(m["stopped_at"])} if m["stopped_at"] else {"nullFlavor": "UNK"})),
                                                    _sites("approachSiteCode", m["eye"]), _tag("doseQuantity", {"nullFlavor": "UNK"}),
                                                    _tag("consumable", None, _tag("manufacturedProduct", {"classCode": "MANU"}, _t("2.16.840.1.113883.10.20.22.4.23", "2014-06-09"), _tag("manufacturedMaterial", None, _tag("code", {"nullFlavor": "UNK"}, _said(m["name"], ref)), _tag("name", None, _esc(m["name"]))))), sig))


def _cda_problem(x, i, today) -> str:
    ref, on = f"problems{i}", x["status"] == "active"
    icd = _code("translation", x["code"], _official(x, today), ICD10) if x["code"] else ""
    return _tag("entry", {"typeCode": "DRIV"}, _tag("act", {"classCode": "ACT", "moodCode": "EVN"}, _t("2.16.840.1.113883.10.20.22.4.3", "2024-05-01"), _tag("id", {"root": _id(x["problem_id"])}), _tag("code", {"code": "CONC", "codeSystem": "2.16.840.1.113883.5.6"}), _tag("statusCode", {"code": "active" if on else "completed"}),
                _tag("effectiveTime", None, _tag("low", {"value": _when(x["recorded_at"])}), "" if on else _tag("high", {"value": _when(x["ended_at"])})),
                _tag("entryRelationship", {"typeCode": "SUBJ"}, _tag("observation", OBS, _t("2.16.840.1.113883.10.20.22.4.4", "2024-05-01"), _tag("id", {"root": _id(x["problem_id"], "said")}), _code("code", "64572001", "Disease", SNOMED, _code("translation", "75323-6", "Condition")), _tag("text", None, _tag("reference", {"value": f"#{ref}"})), DONE,
                                                                     _tag("effectiveTime", None, _tag("low", {"nullFlavor": "UNK"}), "" if on else _tag("high", {"value": _when(x["ended_at"])})),
                                                                     _tag("value", {"xsi:type": "CD", "nullFlavor": "OTH"}, _said(x["description"], ref), icd), _sites("targetSiteCode", x["eye"])))))


def _cda_results(d) -> str:
    """One group per visit."""
    out, visits = "", {}
    for m in _measured(d):
        visits.setdefault(m["row"], []).append(m)
    for ms in visits.values():
        on = ms[0]["visit"]["date_of_service"]
        out += _tag("entry", {"typeCode": "DRIV"}, _tag("organizer", {"classCode": "BATTERY", "moodCode": "EVN"}, _t("2.16.840.1.113883.10.20.22.4.1", "2023-05-01"), _tag("id", {"root": _id(ms[0]["id"], "visit")}), _tag("code", {"nullFlavor": "UNK"}, _tag("originalText", None, "Eye pressure and vision")), DONE,
                    _tag("effectiveTime", None, _tag("low", {"value": _when(on)}), _tag("high", {"value": _when(on)})),
                    *(_tag("component", None, _tag("observation", OBS, _t("2.16.840.1.113883.10.20.22.4.2", "2023-05-01"), _tag("id", {"root": m["id"]}), _tag("code", {"nullFlavor": "UNK"}, _said(m["label"], f"measurements{m['row']}")), DONE, _tag("effectiveTime", {"value": _when(on)}),
                                                   _tag("value", {"xsi:type": "PQ", "value": n, "unit": "mm[Hg]"}) if (n := _number(m)) else _tag("value", {"xsi:type": "ST"}, _esc(m["value"])), _sites("targetSiteCode", m["eye"]))) for m in ms)))
    return out


def _cda_treatment(t, i) -> str:
    return _tag("entry", {"typeCode": "DRIV"}, _tag("procedure", {"classCode": "PROC", "moodCode": "EVN"}, _t("2.16.840.1.113883.10.20.22.4.14", "2024-05-01"), _tag("id", {"root": _id(t["treatment_id"])}), _tag("code", {"nullFlavor": "UNK"}, _said(t["name"] + (f": {_drug(t)}" if t["drug"] else ""), f"treatments{i}")), DONE,
                                                    _tag("effectiveTime", {"value": _when(t["done_on"])} if t["done_on"] else {"nullFlavor": "UNK"}), _sites("targetSiteCode", t["eye"])))


def _addr(x, use=None) -> str:
    if not any(x[k] for k in ("address_line", "city", "state", "zip")):
        return _tag("addr", {"nullFlavor": "UNK"})
    return _tag("addr", {"use": use}, *(_tag(tag, None, _esc(x[k])) if x[k] else _tag(tag, {"nullFlavor": "UNK"}) for k, tag in (("address_line", "streetAddressLine"), ("city", "city"), ("state", "state"), ("zip", "postalCode"))), _tag("country", None, "US"))


def _phone(x, use) -> str:
    return _tag("telecom", {"use": use, "value": "tel:" + re.sub(r"[^\d+]", "", x)} if re.search(r"\d", x or "") else {"nullFlavor": "UNK"})


def ccda(d: dict, page: str) -> bytes:
    p, c = d["patient"], d["clinic"]
    entries = {"Allergies": lambda: "".join(_cda_allergy(a, i + 1) for i, a in enumerate(d["allergies"])) or (_cda_allergy(None, 0) if _nobody_has_any(d) else ""), "Medicines": lambda: "".join(_cda_medicine(d, m, i) for m, i in _medicines(d)),
               "Problems": lambda: "".join(_cda_problem(x, i, d["today"]) for x, i in _problems(d)), "Measurements": lambda: _cda_results(d), "Treatments": lambda: "".join(_cda_treatment(t, i + 1) for i, t in enumerate(d["treatments"]))}
    sections = []
    for s in _both(d, page):
        coded = entries.get(s["title"], str)()
        # a section that must hold coded entries and holds none says so itself; its words say why
        empty = {"nullFlavor": "NI"} if s["title"] in entries and not coded else {}
        sections.append(_tag("component", None, _tag("section", empty, _t(*s["template"]) if s["template"] else "", _code("code", s["code"], s["name"]), _tag("title", None, _esc(s["title"])), _tag("text", None, _layout(s["key"], s["parts"], True)), coded)))
    sections.append(_tag("component", None, _tag("section", {"nullFlavor": "NI"}, _t("2.16.840.1.113883.10.20.22.2.4.1", "2015-08-01"), _code("code", "8716-3", "Vital signs"), _tag("title", None, "Vital signs"), _tag("text", None, _tag("paragraph", None, "Blood pressure, weight and the like are not recorded here.")))))
    name = lambda x: _tag("name", {"use": "L"}, _tag("given", None, _esc(x["first_name"])), _tag("family", None, _esc(x["last_name"])))      # noqa: E731
    org = _tag("id", {"root": _id(p["clinic_id"])}), _tag("name", None, _esc(c["name"])), _phone(c["phone"], "WP"), _addr(c, "WP")
    language = LANGUAGES.get((p["language"] or "").strip().lower())
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' + _tag("ClinicalDocument", {"xmlns": "urn:hl7-org:v3", "xmlns:sdtc": "urn:hl7-org:sdtc", "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance"},
            _tag("realmCode", {"code": "US"}), _tag("typeId", {"root": "2.16.840.1.113883.1.3", "extension": "POCD_HD000040"}), _t("2.16.840.1.113883.10.20.22.1.1", "2024-05-01"), _t("2.16.840.1.113883.10.20.22.1.2", "2024-05-01"),
            _tag("id", {"root": str(uuid.uuid4())}), _code("code", "34133-9", "Summarization of Episode Note"), _tag("title", None, "Summary of the eye record"), _tag("effectiveTime", {"value": _when(d["now"])}),
            _tag("confidentialityCode", {"code": "N", "codeSystem": "2.16.840.1.113883.5.25"}), _tag("languageCode", {"code": "en-US"}),
            _tag("recordTarget", None, _tag("patientRole", None, _tag("id", {"root": _id(p["clinic_id"]), "extension": _id(p["patient_id"])}), _addr(p, "HP"), _phone(p["phone"], "HP"),
                 _tag("patient", None, name(p), _tag("administrativeGenderCode", {"code": p["sex"], "codeSystem": "2.16.840.1.113883.5.1"} if p["sex"] in ("M", "F") else {"nullFlavor": "UNK"}), _tag("birthTime", {"value": _when(p["dob"])}), _tag("raceCode", {"nullFlavor": "UNK"}), _tag("ethnicGroupCode", {"nullFlavor": "UNK"}),
                      _tag("languageCommunication", None, _tag("languageCode", {"code": language}), _tag("preferenceInd", {"value": "true"})) if language else ""))),
            _tag("author", None, _tag("time", {"value": _when(d["now"])}), _tag("assignedAuthor", None, _tag("id", {"nullFlavor": "NI"}), _addr(c, "WP"), _phone(c["phone"], "WP"),
                 _tag("assignedAuthoringDevice", None, _tag("manufacturerModelName", None, "Aetheris EHR"), _tag("softwareName", None, "Aetheris EHR")), _tag("representedOrganization", None, *org))),
            _tag("custodian", None, _tag("assignedCustodian", None, _tag("representedCustodianOrganization", None, *org))),
            _tag("documentationOf", {"typeCode": "DOC"}, _tag("serviceEvent", {"classCode": "PCPR"}, _tag("effectiveTime", None, _tag("low", {"value": _when(d["since"] or p["dob"])}), _tag("high", {"value": _when(d["today"])})))),
            _tag("component", None, _tag("structuredBody", None, *sections)))).encode("utf-8")


# ---------- FHIR ----------

def _text(x) -> str:
    return _ILLEGAL.sub("", str(x).translate(TURNS))


def _concept(text, *codings) -> dict:
    return {**({"coding": [{"system": s, "code": c, **({"display": n} if n else {})} for s, c, n in codings]} if codings else {}), "text": _text(text)}


def _places(eye) -> list[dict]:
    return [_concept(n, (SNOMED[1], c, n)) for c, n in SITE.get(eye, [])]


def _bare(x) -> dict:
    return {k: v for k, v in x.items() if v not in (None, "", [], {})}


UNKNOWN = {"extension": [{"url": "http://hl7.org/fhir/StructureDefinition/data-absent-reason", "valueCode": "unknown"}]}
STATUS = "http://terminology.hl7.org/CodeSystem/"


def fhir(d: dict, page: str) -> bytes:
    p, c, now = d["patient"], d["clinic"], d["now"].isoformat(timespec="seconds")
    who, org, doc = (f"urn:uuid:{x}" for x in (_id(p["patient_id"]), _id(p["clinic_id"]), uuid.uuid4()))
    subject, entries = {"reference": who}, []

    def put(kind, i, x) -> dict:
        ref = f"urn:uuid:{i}"
        entries.append({"fullUrl": ref, "resource": {"resourceType": kind, "id": i, **_bare(x)}})
        return {"reference": ref}
    iso = lambda x: x.isoformat(timespec="seconds") if isinstance(x, dt.datetime) else x and x.isoformat()      # noqa: E731
    address = lambda x: _bare({"line": [_text(x["address_line"])] if x["address_line"] else None, "city": x["city"] and _text(x["city"]), "state": x["state"] and _text(x["state"]), "postalCode": x["zip"] and _text(x["zip"]), "country": "US"}) if x["address_line"] or x["city"] else None      # noqa: E731
    phone = lambda x: [{"system": "phone", "value": _text(x)}] if x else None      # noqa: E731
    language = LANGUAGES.get((p["language"] or "").strip().lower())
    put("Patient", _id(p["patient_id"]), {"identifier": [{"system": f"urn:uuid:{_id(p['clinic_id'])}", "value": _id(p["patient_id"])}], "name": [{"use": "official", "family": _text(p["last_name"]), "given": [_text(p["first_name"])]}], "telecom": phone(p["phone"]),
                                          "gender": {"M": "male", "F": "female"}.get(p["sex"], "unknown"), "birthDate": p["dob"].isoformat(), "address": [address(p)] if address(p) else None,
                                          "communication": [{"language": _concept(p["language"], ("urn:ietf:bcp:47", language, None)) if language else _concept(p["language"]), "preferred": True}] if p["language"] else None})
    put("Organization", _id(p["clinic_id"]), {"name": _text(c["name"]), "telecom": phone(c["phone"]), "address": [address(c)] if address(c) else None})
    refs = {t: [] for t in ("Allergies", "Medicines", "Problems", "Measurements", "Treatments")}
    for a in d["allergies"]:
        refs["Allergies"].append(put("AllergyIntolerance", _id(a["allergy_id"]), {"clinicalStatus": _concept("Active", (STATUS + "allergyintolerance-clinical", "active", "Active")), "code": _concept(a["substance"]), "patient": subject, "recordedDate": iso(a["recorded_at"]),
                                 "reaction": [_bare({"manifestation": [_concept(a["reaction"])], "severity": a["severity"] if a["severity"] in SEVERITY else None})] if a["reaction"] else None, "note": [{"text": f"Severity: {a['severity']}"}] if a["severity"] and not a["reaction"] else None}))
    if _nobody_has_any(d):
        refs["Allergies"].append(put("AllergyIntolerance", _id(p["patient_id"], "none"), {"clinicalStatus": _concept("Active", (STATUS + "allergyintolerance-clinical", "active", "Active")), "code": _concept("The patient said that there are no known allergies", (SNOMED[1], "716186003", "No known allergy")), "patient": subject}))
    for m, _ in _medicines(d):
        on, (used, how) = m["status"] == "active", _how_now(d, m)
        refs["Medicines"].append(put("MedicationStatement", _id(m["med_id"]), {"status": "stopped" if not on else "active" if used else "on-hold", "statusReason": [_concept(m["stopped_reason"])] if not on and m["stopped_reason"] else None, "medicationCodeableConcept": _concept(m["name"]), "subject": subject,
                                     **({"effectivePeriod": {"end": iso(m["stopped_at"])}} if m["stopped_at"] else {"_effectiveDateTime": UNKNOWN}), "dateAsserted": iso(m["recorded_at"]),
                                     "dosage": [_bare({"text": _text(how) if how else None, "site": _concept(EYES[m["eye"]], *((SNOMED[1], *x) for x in SITE[m["eye"]] if m["eye"] != "OU")) if m["eye"] in EYES else None})] if how or m["eye"] in EYES else None}))
    for x, _ in _problems(d):
        on, state = x["status"] == "active", {"active": "active", "resolved": "resolved"}.get(x["status"], "inactive")      # replaced: a newer line says it now
        refs["Problems"].append(put("Condition", _id(x["problem_id"]), {"clinicalStatus": _concept(state, (STATUS + "condition-clinical", state, None)), "category": [_concept("Problem list", (STATUS + "condition-category", "problem-list-item", "Problem List Item"))],
                                    "code": _concept(x["description"], *([(ICD10[1], x["code"], _official(x, d["today"]))] if x["code"] else [])), "bodySite": _places(x["eye"]), "subject": subject, "recordedDate": iso(x["recorded_at"]), "abatementDateTime": None if on else iso(x["ended_at"])}))
    for m in _measured(d):
        refs["Measurements"].append(put("Observation", m["id"], {"status": "final", "category": [_concept("Exam", (STATUS + "observation-category", "exam", "Exam"))], "code": _concept(m["label"]), "subject": subject, "effectiveDateTime": iso(m["visit"]["date_of_service"]), "performer": [{"reference": org}],
                                         **({"valueQuantity": {"value": float(n) if "." in n else int(n), "unit": "mmHg", "system": "http://unitsofmeasure.org", "code": "mm[Hg]"}} if (n := _number(m)) else {"valueString": _text(m["value"])}),
                                         "note": [{"text": "The note of this visit was corrected later: see the words of the visit."}] if m["fixed"] else None, "bodySite": _places(m["eye"])[0]}))
    for t in d["treatments"]:
        refs["Treatments"].append(put("Procedure", _id(t["treatment_id"]), {"status": "completed", "code": _concept(t["name"] + (f": {_drug(t)}" if t["drug"] else "")), "subject": subject, **({"performedDateTime": iso(t["done_on"])} if t["done_on"] else {"_performedDateTime": UNKNOWN}), "bodySite": _places(t["eye"]), "note": [{"text": _text(t["note"])}] if t["note"] else None}))
    sections = []
    for s in _both(d, page):
        mine = refs.get(s["title"])
        why = {"emptyReason": _concept("No coded entry: read the words", ("http://terminology.hl7.org/CodeSystem/list-empty-reason", "unavailable", "Unavailable"))} if mine == [] else {}
        sections.append({"title": s["title"], "code": _concept(s["name"], (LOINC[1], s["code"], s["name"])), "text": {"status": "additional", "div": f'<div xmlns="http://www.w3.org/1999/xhtml">{_layout(s["key"], s["parts"], False)}</div>'}, **({"entry": mine} if mine else why)})
    composition = {"fullUrl": doc, "resource": {"resourceType": "Composition", "id": doc[9:], "status": "final", "type": _concept("Patient summary Document", (LOINC[1], "60591-5", "Patient summary Document")), "subject": subject, "date": now, "author": [{"reference": org}], "title": "Summary of the eye record", "custodian": {"reference": org}, "section": sections}}
    return json.dumps({"resourceType": "Bundle", "identifier": {"system": "urn:ietf:rfc:3986", "value": f"urn:uuid:{uuid.uuid4()}"}, "type": "document", "timestamp": now, "entry": [composition, *entries]}, ensure_ascii=False, indent=1).encode("utf-8")
