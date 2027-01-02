"""The stock of injection drugs (migration 072): lot, last day, who paid, and where every single one went.

A technician receives boxes (scanned or typed) and takes one out for one eye of one visit. From then on nobody types anything: the physician's press on the drug in the signing window
carries the lot into the treatment, the count goes down, and the claim follows the treatment. Two things are asked afterwards, of the technician, and only while they are open: a dose
that was taken out and is not in the signed note, and a signed injection of a drug we stock whose box nobody named.

THE STOCK NEVER SAYS WHICH DRUG WAS GIVEN: that is the physician's press. It never bills either: a lot the clinic did not pay for reads "free sample, lot X" to app/charges.py, which then
asks the biller as it does for any such words. Nothing here holds up a visit: a count that is wrong is shown as wrong, not refused."""
import datetime as dt
import re

from . import audit, cds, charges, db, diseases, said_risks, treatments
from .main import LEFT_UNSEEN, _task

SOON = 30          # days before its last day a lot is named
LOOK_BACK = 14     # fewer left than were given in so many days = low
LEFT = ("coalesce((SELECT sum(change) FROM drug_counts c WHERE c.lot_id = l.lot_id), 0)::int - (SELECT count(*) FROM drug_draws d WHERE d.lot_id = l.lot_id AND d.status IN ('out', 'given', 'wasted'))::int")


def key(lot: str | None) -> str:
    """"Lot # ab-123" and "AB123" are one lot. A letter that is on no box ("Ä12") makes it none, not "12"."""
    return "" if not (lot or "").isascii() else re.sub(r"[^A-Z0-9]", "", re.sub(r"^\s*lot\b(?:\s*(?:no|number)\b)?", "", lot or "", flags=re.I).upper())


def same(drug: str | None, product: str | None) -> bool:
    """Surely one and the same product: "Eylea" and "aflibercept 2 mg (Eylea)". A substance alone ("aflibercept") may be several products, so it is none. Of a name we have no dose for, every word and number
    has to be the same: Kenalog-10 is not Kenalog-40, and "Eylea sample" is a name nobody can be sure of."""
    a, b = charges.product(drug), charges.product(product)
    if a or b:
        return a is b
    flat = lambda x: " ".join((x or "").lower().split())      # noqa: E731
    return bool(flat(drug)) and (flat(drug) == flat(product) or (n := _brand(drug)) is not None and n == _brand(product) and _rest(drug, n) == _rest(product, n))


def _brand(drug: str | None) -> str | None:
    """The one product a name speaks of: "Lucentis", "ranibizumab (Lucentis)" -> "ranibizumab (Lucentis)". The substance alone says nothing."""
    h = [x for x in treatments.heard(drug or "") if "(" in x]
    return h[0] if len(h) == 1 else None


def _rest(drug: str, label: str) -> set:
    """What a name says besides the product: its strength, or a word nobody knows."""
    words = lambda x: re.findall(r"\d*\.?\d+|[^\W\d_]+", x.lower())      # noqa: E731
    return {float(w) if w[-1].isdigit() else w for w in words(drug) if w not in words(label) and w not in ("mg", "ml", "injection", "intravitreal")}


def another(drug: str | None, product: str | None) -> bool:
    """Surely two products: the chart names one and the box is a different one. "aflibercept" alone may be any of them."""
    a, b = _brand(drug), _brand(product)
    if not may(drug, product) or a and b and a != b:
        return True
    x, y = ({w for w in _rest(d, n) if isinstance(w, float)} if n else set() for d, n in ((drug, a), (product, b)))      # Lucentis 0.3 mg and 0.5 mg; a name that only says more is the same one
    return not (x <= y or y <= x)


def may(drug: str | None, product: str | None) -> bool:
    """May be the same: one substance. Only to offer lots to a person, never to choose one."""
    return same(drug, product) or bool(charges._molecules(drug) & charges._molecules(product))


def called(conn, product: str) -> str:
    """One name for one product: the button of the signing window if there is one ("Eylea" -> "aflibercept (Eylea)"), else the name it has on the shelf already."""
    if (b := _brand(product)) and same(product, b):
        return b
    return next((r["product"] for r in conn.execute("SELECT DISTINCT product FROM drug_lots ORDER BY product") if same(product, r["product"])), product)


def day(d: dt.date) -> str:
    return f"{d:%b} {d.day}, {d.year}"


# ---------- what is there ----------

def lots(conn) -> list[dict]:
    return conn.execute(f"SELECT l.lot_id, l.product, l.lot, l.lot_key, l.expires_on, l.source, l.gtin, l.received_at, l.office_id, (SELECT o.name FROM offices o WHERE o.office_id = l.office_id) AS office, {LEFT} AS left, EXISTS (SELECT 1 FROM drug_draws d WHERE d.lot_id = l.lot_id) AS used FROM drug_lots l ORDER BY l.expires_on, l.received_at, l.lot_id").fetchall()


def shelf(conn) -> list[dict]:
    """One entry per product (and office: what lies in Plano is no help in Frisco), its lots in the order they should be used, and in `news` what somebody should know about it: dated facts, no order to buy."""
    today, out = db.today(conn), {}
    used = {(r["office_id"], r["product"]): r for r in conn.execute("SELECT l.office_id, l.product, count(*) FILTER (WHERE e.date_of_service > current_date - %s)::int AS lately, count(*) FILTER (WHERE e.date_of_service > current_date - 60)::int AS two_months "
                                                  "FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) JOIN encounters e USING (encounter_id, clinic_id) WHERE d.status = 'given' GROUP BY 1, 2", (LOOK_BACK,))}
    rows = lots(conn)
    for r in rows:
        out.setdefault((r["office_id"], r["product"]), {"product": r["product"], "office_id": r["office_id"], "office": r["office"], "lots": []})["lots"].append({**r, "expired": r["expires_on"] < today})
    for p in out.values():
        good = [x for x in p["lots"] if not x["expired"]]
        p["left"], p["lately"] = sum(x["left"] for x in good), used.get((p["office_id"], p["product"]), {}).get("lately", 0)
        news = [f"{x['left']} of lot {x['lot']} ended on {day(x['expires_on'])}: take {'it' if x['left'] == 1 else 'them'} off the shelf" for x in p["lots"] if x["expired"] and x["left"] > 0]
        news += [f"{x['left']} of lot {x['lot']} end{'s' if x['left'] == 1 else ''} on {day(x['expires_on'])}" for x in good if x["left"] > 0 and (x["expires_on"] - today).days <= SOON]
        news += [f"lot {x['lot']}: more were used than were counted in. Count again" for x in p["lots"] if x["left"] < 0]
        if p["left"] <= 0 and used.get((p["office_id"], p["product"]), {}).get("two_months"):
            news.append("none left")
        elif 0 < p["left"] < p["lately"]:
            news.append(f"{p['left']} left, {p['lately']} given in the last {LOOK_BACK} days")
        news += [f"lot {x['lot']} ends on {day(x['expires_on'])} here, but on {day(o['expires_on'])} in {o['office']}: look at both boxes" for x in p["lots"] for o in rows
                 if o["office_id"] != x["office_id"] and (o["product"], o["lot_key"], o["source"]) == (x["product"], x["lot_key"], x["source"]) and o["expires_on"] != x["expires_on"]]
        p["news"] = news
    return sorted(out.values(), key=lambda p: (not p["news"], p["left"] <= 0, p["product"].lower(), p["office"] or ""))


# ---------- at a visit ----------

def drawn(conn, e, lists=None, said=lambda: "") -> list[dict]:
    """What was taken out for this visit and is not settled: for the technician's page, the physician's drug question and the signing window. `warn`: what the drug's label says against this chart."""
    rows = audit.read(conn, "drug_draws", conn.execute("SELECT d.draw_id, d.encounter_id, d.eye, d.taken_at, u.full_name AS by, l.lot_id, l.product AS drug, l.lot, l.expires_on, l.source FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) "
                                                       "JOIN users u ON u.user_id = d.taken_by WHERE d.encounter_id = %s AND d.status = 'out' ORDER BY d.eye, d.taken_at", (e["encounter_id"],)).fetchall(), "draw_id")
    words = said() if rows else ""
    for r in rows:
        r["warn"] = against(lists, words, r, e["date_of_service"]) if lists is not None else []
        if r["expires_on"] < db.today(conn):                   # its last day was misread and has been corrected, or the visit went on into the next day
            r["warn"].insert(0, f"its last day was {day(r['expires_on'])}")
    return rows


def against(lists, said, r, on) -> list[str]:
    diseases.DAY.set(on)
    allergies, problems = said_risks.not_on_chart(lists, said or "")
    line = {"name": r["drug"], "eye": r["eye"], "sig": "", "given": True, "label": f"{r['drug']}, taken out for the {treatments.EYE.get(r['eye'], 'eye')}"}
    return [a["message"] for a in cds.alerts(lists["allergies"] + allergies, lists["problems"] + problems, [line]) if a["severity"] == "stop"]


def drawn_lot(conn, encounter_id, eye, drug) -> str | None:
    """The lot that was taken out for this eye, if it is surely the drug the physician has signed and only one lot fits."""
    fits = {r["lot"] for r in conn.execute("SELECT l.lot, l.product FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) WHERE d.encounter_id = %s AND d.eye = %s AND d.status = 'out'", (encounter_id, eye)) if same(drug, r["product"])}
    return fits.pop() if len(fits) == 1 else None


def gone(conn, encounter_id, eye, lot) -> bool:
    """This lot was taken out for this eye and went back or was thrown away: it is not the one that was given, although its button was pressed before that."""
    st = [r["status"] for r in conn.execute("SELECT d.status FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) WHERE d.encounter_id = %s AND d.eye = %s AND l.lot_key = %s", (encounter_id, eye, key(lot))).fetchall()]
    return bool(st) and not {"out", "given"} & set(st)


def link(conn, user, t) -> dict | None:
    """A treatment of a signed visit has its drug and its lot: the dose leaves the stock. The one taken out for this eye, else one of the lot that was typed. Returns the lot, or None: a person says which box it was."""
    if not (t["encounter_id"] and t["drug"] and key(t["lot"])) or conn.execute("SELECT 1 FROM drug_draws WHERE treatment_id = %s", (t["treatment_id"],)).fetchone():
        return None
    doses = [r for r in conn.execute("SELECT d.draw_id, d.eye, d.status, l.* FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) WHERE d.encounter_id = %s AND l.lot_key = %s ORDER BY d.taken_at FOR UPDATE OF d",
                                     (t["encounter_id"], key(t["lot"]))).fetchall() if same(t["drug"], r["product"])]
    out = [r for r in doses if r["status"] == "out" and r["eye"] == t["eye"]]
    if len(out) == 1:
        return _settled(conn, user, t, out[0])
    fits = [r for r in conn.execute("SELECT * FROM drug_lots WHERE lot_key = %s", (key(t["lot"]),)).fetchall() if same(t["drug"], r["product"])]
    # a box of another office was not in this room: a person says what happened (boxes)
    at = conn.execute("SELECT office_id FROM encounters WHERE encounter_id = %s", (t["encounter_id"],)).fetchone()["office_id"]
    fits = [r for r in fits if not at or r["office_id"] in (None, at)]
    # bought and as a sample under one number, taken out for the other eye, or put back: a person says which one it was
    return given(conn, user, t, fits[0]) if len(fits) == 1 and not out and not any(r["status"] != "given" for r in doses) else None


def _settled(conn, user, t, dose) -> dict:
    conn.execute("UPDATE drug_draws SET status = 'given', eye = %s, treatment_id = %s, another = %s, ended_by = %s, ended_at = now() WHERE draw_id = %s", (t["eye"], t["treatment_id"], another(t["drug"], dose["product"]), user["sub"], dose["draw_id"]))
    return in_date(conn, t, dose)


def boxed(conn, user, t, lot) -> dict:
    """A person says that this lot was the one: the dose that lies there for this eye, else the one that was taken out for the other eye by mistake (it got none), else one more."""
    d = conn.execute("SELECT d.draw_id, l.* FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) WHERE d.encounter_id = %(e)s AND d.lot_id = %(l)s AND d.status = 'out' AND (d.eye = %(eye)s OR NOT EXISTS (SELECT 1 FROM treatments o "
                     "WHERE o.encounter_id = d.encounter_id AND o.eye = d.eye AND o.code = ANY(%(c)s) AND o.removed_at IS NULL)) ORDER BY d.eye <> %(eye)s, d.taken_at LIMIT 1 FOR UPDATE OF d",
                     {"e": t["encounter_id"], "l": lot["lot_id"], "eye": t["eye"], "c": sorted(treatments.NEEDS_DRUG)}).fetchone()
    return _settled(conn, user, t, d) if d else given(conn, user, t, lot)


def by_hand(conn, user, t) -> dict | None:
    """One entered again after the signed one was taken off as wrong: the dose that lay there for that eye on that day goes with it, or a free sample would read like any lot number."""
    for d in conn.execute("SELECT d.draw_id, d.encounter_id, l.* FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) JOIN encounters e USING (encounter_id, clinic_id) WHERE e.patient_id = %s AND e.date_of_service = %s "
                          "AND e.status IN ('signed', 'billed') AND d.eye = %s AND d.status = 'out' ORDER BY d.taken_at FOR UPDATE OF d", (t["patient_id"], t["done_on"], t["eye"])).fetchall():
        if same(t["drug"], d["product"]) and key(t["lot"]) == d["lot_key"]:
            return _settled(conn, user, t, d)
    return None


def given(conn, user, t, lot) -> dict | None:
    conn.execute("INSERT INTO drug_draws (encounter_id, eye, lot_id, status, treatment_id, another, ended_by, ended_at) VALUES (%s, %s, %s, %s, %s, %s, %s, now())",
                 (t["encounter_id"], t["eye"], lot and lot["lot_id"], "given" if lot else "elsewhere", t["treatment_id"], bool(lot) and another(t["drug"], lot["product"]), user["sub"]))
    return lot and in_date(conn, t, lot)


def in_date(conn, t, lot) -> dict:
    """A dose after its last day, or of another product than the note says, is the physician's to know at once: it cannot be undone, but the patient can be called."""
    if t.get("treatment_id") and another(t["drug"], lot["product"]):
        _task(conn, t["patient_id"], t["encounter_id"], "clinical", f"Another drug than in the note? {lot['product']}", t["eye"] if t["eye"] != "NA" else None, "provider", urgent=True,
              detail=f"The note says {t['drug']}; the box that was used is {lot['product']}, lot {lot['lot']}. If the note is wrong, take the treatment off with a reason and enter it again. If the box is wrong, tell the technician.")
    if lot["expires_on"] < t["done_on"]:
        _task(conn, t["patient_id"], t["encounter_id"], "clinical", f"Expired drug given: {t['drug']}", t["eye"] if t["eye"] != "NA" else None, "provider", urgent=True,
              detail=f"Lot {lot['lot']} could be used until {day(lot['expires_on'])}; the injection was on {day(t['done_on'])}.")
    return lot


def paid_by_others(conn, treatment_id) -> str | None:
    """The words of a lot that the clinic did not pay for ("free sample, lot X"), for the biller."""
    r = conn.execute(f"SELECT {treatments.LOT_SQL} AS lot, t.lot AS typed FROM treatments t WHERE t.treatment_id = %s", (treatment_id,)).fetchone()
    return r["lot"] if r and r["lot"] and not charges._plain_lot(r["lot"]) else None


def unnamed(conn, encounter_id, rows) -> str | None:
    """Why a drug of this visit may not have been the clinic's own, although no box is tied to its treatment: one that nobody paid for was out at the visit, or lay on the shelf that day. For the biller; over as soon as
    somebody has said which box it was."""
    linked = {str(r["treatment_id"]) for r in conn.execute("SELECT treatment_id FROM drug_draws WHERE treatment_id IS NOT NULL AND encounter_id = %s", (encounter_id,))}
    free = [r for r in rows if r["drug"] and r["id"] not in linked]
    out = conn.execute("SELECT l.product, l.lot, d.status, d.eye FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) WHERE d.encounter_id = %s AND l.source <> 'bought' AND d.treatment_id IS NULL AND d.status <> 'back' ORDER BY d.taken_at",
                       (encounter_id,)).fetchall()
    if said := [r for r in out if free or r["status"] == "given" and any(t["eye"] == r["eye"] for t in rows)]:
        return f"{' and '.join(dict.fromkeys(_free(r) for r in said))} was taken out at this visit: was it the drug that was given?"
    shelf = conn.execute("SELECT l.product, l.lot FROM drug_lots l JOIN encounters e ON e.encounter_id = %s WHERE l.source <> 'bought' AND l.received_at::date <= e.date_of_service AND l.expires_on >= e.date_of_service "
                         f"AND (EXISTS (SELECT 1 FROM drug_draws d WHERE d.lot_id = l.lot_id) OR {LEFT} > 0 OR EXISTS (SELECT 1 FROM drug_counts c WHERE c.lot_id = l.lot_id AND c.reason LIKE 'Sent to %%')) ORDER BY l.received_at", (encounter_id,)).fetchall() if free else []
    if fits := [r for r in shelf if any(may(t["drug"], r["product"]) for t in free)]:
        return f"the clinic also has {_free(fits[0])} in its stock, and nobody has said yet which box was used"
    return None


def _free(r) -> str:
    return f"{r['product']}, lot {r['lot']}, which the clinic did not pay for"


def taken_off(conn, treatment_id) -> None:
    """The treatment was a mistake: its dose is out again, and a technician says what became of it."""
    conn.execute("UPDATE drug_draws d SET status = 'out', treatment_id = NULL, another = false, ended_by = NULL, ended_at = NULL WHERE d.treatment_id = %s AND d.status = 'given' "
                 "AND NOT EXISTS (SELECT 1 FROM drug_draws o WHERE o.encounter_id = d.encounter_id AND o.eye = d.eye AND o.lot_id = d.lot_id AND o.status = 'out')", (treatment_id,))


# ---------- what is still open ----------

def boxes(conn) -> list[dict]:
    """Signed injections of a drug we had on the shelf that day, whose box nobody named. `lots`: what it may have been."""
    have = lots(conn)
    if not have:
        return []
    first = min(r["received_at"] for r in have)
    rows = conn.execute("SELECT t.treatment_id, t.encounter_id, t.patient_id, t.name, t.eye, t.drug, t.lot, t.done_on, p.first_name, p.last_name, p.dob, e.office_id FROM treatments t JOIN patients p USING (patient_id, clinic_id) JOIN encounters e USING (encounter_id, clinic_id) "
                        "WHERE t.encounter_id IS NOT NULL AND t.code = ANY(%s) AND t.drug IS NOT NULL AND t.removed_at IS NULL AND t.done_on >= %s::timestamptz::date "
                        "AND NOT EXISTS (SELECT 1 FROM drug_draws d WHERE d.treatment_id = t.treatment_id) ORDER BY t.done_on, t.recorded_at, t.eye", (sorted(treatments.NEEDS_DRUG), first)).fetchall()
    out = []
    for t in rows:
        fits = [{k: r[k] for k in ("lot_id", "product", "lot", "expires_on", "source", "left", "office_id", "office")} for r in have if may(t["drug"], r["product"]) and db_day(conn, r["received_at"]) <= t["done_on"]]
        if fits:
            out.append({**t, "lots": sorted(fits, key=lambda r: (bool(t["office_id"]) and r["office_id"] != t["office_id"], another(t["drug"], r["product"]), r["left"] <= 0, r["expires_on"]))})
    return audit.read(conn, "treatments", out, "treatment_id")


def db_day(conn, at) -> dt.date:
    return conn.execute("SELECT %s::timestamptz::date AS d", (at,)).fetchone()["d"]


def unused(conn) -> list[dict]:
    """Taken out, and the visit was closed without it: signed with something else, cancelled, or the patient left. Any other unsigned visit is the physician's to finish first."""
    return audit.read(conn, "drug_draws", conn.execute(
        f"SELECT d.draw_id, d.encounter_id, d.eye, d.taken_at, l.product AS drug, l.lot, e.status, e.date_of_service, e.office_id, p.patient_id, p.first_name, p.last_name, p.dob FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) "
        f"JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p USING (patient_id, clinic_id) WHERE d.status = 'out' AND (e.status NOT IN ('queued', 'in-progress') OR {LEFT_UNSEEN}) ORDER BY d.taken_at").fetchall(), "draw_id")


# ---------- where they went ----------

STATUS = {"review": "waits for the biller", "draft": "about to be sent", "queued": "about to be sent", "submitted": "sent", "accepted": "accepted by the insurer", "paid": "paid", "rejected": "refused", "denied": "denied", "error": "not sent", "pending": "about to be sent", "submitting": "about to be sent"}


def typed(conn, lot_id) -> list[dict]:
    """For a recall: treatments whose lot number was typed and that no box is tied to. They may be of this lot."""
    lot = conn.execute("SELECT * FROM drug_lots WHERE lot_id = %s", (lot_id,)).fetchone()
    rows = conn.execute("SELECT t.treatment_id, t.encounter_id, t.eye, t.drug, t.lot, t.done_on AS on, p.patient_id, p.first_name, p.last_name FROM treatments t JOIN patients p USING (patient_id, clinic_id) WHERE t.lot IS NOT NULL AND t.removed_at IS NULL "
                        "AND upper(regexp_replace(t.lot, '[^A-Za-z0-9]', '', 'g')) LIKE '%%' || %s AND NOT EXISTS (SELECT 1 FROM drug_draws d WHERE d.treatment_id = t.treatment_id AND d.lot_id IS NOT NULL) ORDER BY t.done_on DESC, t.treatment_id",
                        (lot["lot_key"],)).fetchall() if lot else []
    return [{"draw_id": None, **{k: r[k] for k in ("treatment_id", "encounter_id", "patient_id", "first_name", "last_name", "eye", "on")}, "product": r["drug"] or lot["product"], "lot": r["lot"], "lot_id": lot["lot_id"], "source": lot["source"],
             "claim": "this number was typed on the chart, nobody has named the box", "amiss": False} for r in rows if key(r["lot"]) == lot["lot_key"] and (not r["drug"] or may(r["drug"], lot["product"]))]


def uses(conn, lot_id=None) -> list[dict]:
    """Every dose that was given (of one lot), with what became of it on the claim. `amiss`: the clinic paid for it and it is on no claim, nor did anybody say that it is not billed."""
    rows = conn.execute("SELECT d.draw_id, d.encounter_id, d.eye, d.treatment_id::text AS treatment_id, l.lot_id, l.product, l.lot, l.source, e.date_of_service AS on, e.status, p.patient_id, p.first_name, p.last_name, "
                        "b.claim_id, b.cpt_codes, b.drugs_unbilled, b.to_do, b.clearinghouse_status, b.closed_at, b.closed_reason, b.frequency_code FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) "
                        "JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p USING (patient_id, clinic_id) LEFT JOIN billing_claims b ON b.encounter_id = e.encounter_id AND b.superseded_at IS NULL "
                        "WHERE d.status = 'given' AND (%s::uuid IS NULL OR d.lot_id = %s) ORDER BY e.date_of_service DESC, d.ended_at DESC, d.draw_id", (lot_id, lot_id)).fetchall()
    out = []
    for r in rows:
        mine = lambda xs: next((x for x in xs or [] if r["treatment_id"] and r["treatment_id"] in x.get("drug", [])), None)      # noqa: B023, E731
        amiss, line = False, mine(r["cpt_codes"])
        if r["treatment_id"] is None:
            words, amiss = "given, but not in the signed note", r["source"] == "bought"
        elif line and r["frequency_code"] == "8":
            words = "the claim was taken back"
        elif line:
            words = "claim closed" if r["closed_at"] else f"on the claim: {STATUS.get(r['clearinghouse_status'], r['clearinghouse_status'])}"
        elif x := mine(r["drugs_unbilled"]):
            words = f"not billed: {x['reason']}"
        elif mine([x for x in r["to_do"] or [] if x["kind"] == "drug"]):
            words = "the biller is asked"
        else:
            words, amiss = "on no claim" if r["source"] == "bought" else "not billed", r["source"] == "bought"
        out.append({k: r[k] for k in ("draw_id", "encounter_id", "patient_id", "first_name", "last_name", "eye", "on", "product", "lot", "lot_id", "source")} | {"claim": words, "amiss": amiss})
    return out
