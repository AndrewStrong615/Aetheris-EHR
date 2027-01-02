"""The stock of injection drugs (migration 071): lot, last day, who paid, and where every single one went.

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
    """"Lot # ab-123" and "AB123" are one lot."""
    return re.sub(r"[^A-Z0-9]", "", re.sub(r"^\s*lot\b(?:\s*(?:no|number)\b)?", "", lot or "", flags=re.I).upper())


def same(drug: str | None, product: str | None) -> bool:
    """Surely one and the same product: "Eylea" and "aflibercept 2 mg (Eylea)". A molecule alone ("aflibercept") may be several products, so it is none."""
    a, b = charges.product(drug), charges.product(product)
    if a or b:
        return a is b
    flat = lambda x: " ".join((x or "").lower().split())      # noqa: E731
    return bool(flat(drug)) and (flat(drug) == flat(product) or (n := _brand(drug)) is not None and n == _brand(product) and not (_mg(drug) and _mg(product) and _mg(drug) != _mg(product)))


def _brand(drug: str | None) -> str | None:
    """The one product a name speaks of: "Lucentis", "ranibizumab (Lucentis)" -> "ranibizumab (Lucentis)". The substance alone says nothing."""
    h = [x for x in treatments.heard(drug or "") if "(" in x]
    return h[0] if len(h) == 1 else None


def _mg(drug: str | None) -> set[float]:
    """Lucentis comes as 0.3 mg and as 0.5 mg."""
    return {float(x) for x in re.findall(r"(\d*\.?\d+)\s*mg\b", drug or "", re.I)}


def may(drug: str | None, product: str | None) -> bool:
    """May be the same: one substance. Only to offer lots to a person, never to choose one."""
    return same(drug, product) or bool(charges._molecules(drug) & charges._molecules(product))


def called(conn, product: str) -> str:
    """One name for one product: the button of the signing window if there is one ("Eylea" -> "aflibercept (Eylea)"), else the name it has on the shelf already."""
    if (b := _brand(product)) and not _mg(product) and same(product, b):
        return b
    return next((r["product"] for r in conn.execute("SELECT DISTINCT product FROM drug_lots ORDER BY product") if same(product, r["product"])), product)


def day(d: dt.date) -> str:
    return f"{d:%b} {d.day}, {d.year}"


# ---------- what is there ----------

def lots(conn) -> list[dict]:
    return conn.execute(f"SELECT l.lot_id, l.product, l.lot, l.lot_key, l.expires_on, l.source, l.gtin, l.received_at, {LEFT} AS left FROM drug_lots l ORDER BY l.expires_on, l.received_at, l.lot_id").fetchall()


def shelf(conn) -> list[dict]:
    """One entry per product, its lots in the order they should be used, and in `news` what somebody should know about it: dated facts, no order to buy."""
    today, out = db.today(conn), {}
    used = {r["product"]: r for r in conn.execute("SELECT l.product, count(*) FILTER (WHERE e.date_of_service > current_date - %s)::int AS lately, count(*) FILTER (WHERE e.date_of_service > current_date - 60)::int AS two_months "
                                                  "FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) JOIN encounters e USING (encounter_id, clinic_id) WHERE d.status = 'given' GROUP BY 1", (LOOK_BACK,))}
    for r in lots(conn):
        out.setdefault(r["product"], {"product": r["product"], "lots": []})["lots"].append({**r, "expired": r["expires_on"] < today})
    for p in out.values():
        good = [x for x in p["lots"] if not x["expired"]]
        p["left"], p["lately"] = sum(x["left"] for x in good), used.get(p["product"], {}).get("lately", 0)
        news = [f"{x['left']} of lot {x['lot']} ended on {day(x['expires_on'])}: take {'it' if x['left'] == 1 else 'them'} off the shelf" for x in p["lots"] if x["expired"] and x["left"] > 0]
        news += [f"{x['left']} of lot {x['lot']} end{'s' if x['left'] == 1 else ''} on {day(x['expires_on'])}" for x in good if x["left"] > 0 and (x["expires_on"] - today).days <= SOON]
        news += [f"lot {x['lot']}: more were used than were counted in. Count again" for x in p["lots"] if x["left"] < 0]
        if p["left"] <= 0 and used.get(p["product"], {}).get("two_months"):
            news.append("none left")
        elif 0 < p["left"] < p["lately"]:
            news.append(f"{p['left']} left, {p['lately']} given in the last {LOOK_BACK} days")
        p["news"] = news
    return sorted(out.values(), key=lambda p: (not p["news"], p["left"] <= 0, p["product"].lower()))


# ---------- at a visit ----------

def drawn(conn, e, lists=None, said=lambda: "") -> list[dict]:
    """What was taken out for this visit and is not settled: for the technician's page, the physician's drug question and the signing window. `warn`: what the drug's label says against this chart."""
    rows = audit.read(conn, "drug_draws", conn.execute("SELECT d.draw_id, d.encounter_id, d.eye, d.taken_at, u.full_name AS by, l.lot_id, l.product AS drug, l.lot, l.expires_on, l.source FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) "
                                                       "JOIN users u ON u.user_id = d.taken_by WHERE d.encounter_id = %s AND d.status = 'out' ORDER BY d.eye, d.taken_at", (e["encounter_id"],)).fetchall(), "draw_id")
    words = said() if rows else ""
    for r in rows:
        r["warn"] = against(lists, words, r, e["date_of_service"]) if lists is not None else []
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


def link(conn, user, t) -> dict | None:
    """A treatment of a signed visit has its drug and its lot: the dose leaves the stock. The one taken out for this eye, else one of the lot that was typed. Returns the lot, or None: no such lot here."""
    if not (t["encounter_id"] and t["drug"] and key(t["lot"])) or conn.execute("SELECT 1 FROM drug_draws WHERE treatment_id = %s", (t["treatment_id"],)).fetchone():
        return None
    out = conn.execute("SELECT d.draw_id, l.* FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) WHERE d.encounter_id = %s AND d.eye = %s AND d.status = 'out' AND l.lot_key = %s ORDER BY d.taken_at FOR UPDATE OF d",
                       (t["encounter_id"], t["eye"], key(t["lot"]))).fetchall()
    for r in out:
        if same(t["drug"], r["product"]):
            conn.execute("UPDATE drug_draws SET status = 'given', treatment_id = %s, ended_by = %s, ended_at = now() WHERE draw_id = %s", (t["treatment_id"], user["sub"], r["draw_id"]))
            return in_date(conn, t, r)
    fits = [r for r in conn.execute("SELECT * FROM drug_lots WHERE lot_key = %s", (key(t["lot"]),)).fetchall() if same(t["drug"], r["product"])]
    return given(conn, user, t, fits[0]) if len(fits) == 1 else None      # bought and as a sample under one number: a person says which


def given(conn, user, t, lot) -> dict | None:
    conn.execute("INSERT INTO drug_draws (encounter_id, eye, lot_id, status, treatment_id, ended_by, ended_at) VALUES (%s, %s, %s, %s, %s, %s, now())",
                 (t["encounter_id"], t["eye"], lot and lot["lot_id"], "given" if lot else "elsewhere", t["treatment_id"], user["sub"]))
    return lot and in_date(conn, t, lot)


def in_date(conn, t, lot) -> dict:
    """A dose after its last day is the physician's to know at once: it cannot be undone, but the patient can be called."""
    if lot["expires_on"] < t["done_on"]:
        _task(conn, t["patient_id"], t["encounter_id"], "clinical", f"Expired drug given: {t['drug']}", t["eye"] if t["eye"] != "NA" else None, "provider", urgent=True,
              detail=f"Lot {lot['lot']} could be used until {day(lot['expires_on'])}; the injection was on {day(t['done_on'])}.")
    return lot


def paid_by_others(conn, treatment_id) -> str | None:
    """The words of a lot that the clinic did not pay for ("free sample, lot X"), for the biller."""
    r = conn.execute(f"SELECT {treatments.LOT_SQL} AS lot, t.lot AS typed FROM treatments t WHERE t.treatment_id = %s", (treatment_id,)).fetchone()
    return r["lot"] if r and r["lot"] and not charges._plain_lot(r["lot"]) else None


def taken_off(conn, treatment_id) -> None:
    """The treatment was a mistake: its dose is out again, and a technician says what became of it."""
    conn.execute("UPDATE drug_draws d SET status = 'out', treatment_id = NULL, ended_by = NULL, ended_at = NULL WHERE d.treatment_id = %s AND d.status = 'given' "
                 "AND NOT EXISTS (SELECT 1 FROM drug_draws o WHERE o.encounter_id = d.encounter_id AND o.eye = d.eye AND o.lot_id = d.lot_id AND o.status = 'out')", (treatment_id,))


# ---------- what is still open ----------

def boxes(conn) -> list[dict]:
    """Signed injections of a drug we had on the shelf that day, whose box nobody named. `lots`: what it may have been."""
    have = lots(conn)
    if not have:
        return []
    first = min(r["received_at"] for r in have)
    rows = conn.execute("SELECT t.treatment_id, t.encounter_id, t.patient_id, t.name, t.eye, t.drug, t.lot, t.done_on, p.first_name, p.last_name, p.dob FROM treatments t JOIN patients p USING (patient_id, clinic_id) "
                        "WHERE t.encounter_id IS NOT NULL AND t.code = ANY(%s) AND t.drug IS NOT NULL AND t.removed_at IS NULL AND t.done_on >= %s::timestamptz::date "
                        "AND NOT EXISTS (SELECT 1 FROM drug_draws d WHERE d.treatment_id = t.treatment_id) ORDER BY t.done_on, t.recorded_at, t.eye", (sorted(treatments.NEEDS_DRUG), first)).fetchall()
    out = []
    for t in rows:
        fits = [{k: r[k] for k in ("lot_id", "product", "lot", "expires_on", "source", "left")} for r in have if may(t["drug"], r["product"]) and db_day(conn, r["received_at"]) <= t["done_on"]]
        if fits:
            out.append({**t, "lots": sorted(fits, key=lambda r: (r["left"] <= 0, r["expires_on"]))})
    return audit.read(conn, "treatments", out, "treatment_id")


def db_day(conn, at) -> dt.date:
    return conn.execute("SELECT %s::timestamptz::date AS d", (at,)).fetchone()["d"]


def unused(conn) -> list[dict]:
    """Taken out, and the visit was closed without it: signed with something else, cancelled, or the patient left. Any other unsigned visit is the physician's to finish first."""
    return audit.read(conn, "drug_draws", conn.execute(
        f"SELECT d.draw_id, d.encounter_id, d.eye, d.taken_at, l.product AS drug, l.lot, e.status, e.date_of_service, p.patient_id, p.first_name, p.last_name, p.dob FROM drug_draws d JOIN drug_lots l USING (lot_id, clinic_id) "
        f"JOIN encounters e USING (encounter_id, clinic_id) JOIN patients p USING (patient_id, clinic_id) WHERE d.status = 'out' AND (e.status NOT IN ('queued', 'in-progress') OR {LEFT_UNSEEN}) ORDER BY d.taken_at").fetchall(), "draw_id")


# ---------- where they went ----------

STATUS = {"review": "waits for the biller", "draft": "about to be sent", "queued": "about to be sent", "submitted": "sent", "accepted": "accepted by the insurer", "paid": "paid", "rejected": "refused", "denied": "denied", "error": "not sent", "pending": "about to be sent", "submitting": "about to be sent"}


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
            words = "given, but not in the signed note"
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
