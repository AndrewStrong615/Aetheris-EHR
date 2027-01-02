// The demo's drug stock (backend/app/stock.py and stock_routes.py, in short): what it stores and shows is the same, only the claim is left out, because the demo bills no drugs.
import { inNote, lotKey, type Drawn, type Lot, type Source } from "./stock";
type Row = Record<string, any>;
export type DemoStock = { lots: Row[]; draws: Row[] };
type Db = { stock?: DemoStock; treatments?: Row[]; encounters: Row[]; patients: Row[] };
type Help = { uid: () => string; now: () => string; today: () => string; day: (n: number) => string };
const CALLED: Record<string, string> = { OD: "right eye", OS: "left eye" };

/** A refrigerator of made-up boxes, added once: one lot near its last day, free samples of another drug, and the doses the made-up visits have used. */
export function seedStock(db: Db, h: Help) {
  if (db.stock) return;
  const lot = (product: string, number: string, days: number, count: number, source: Source = "bought"): Row =>
    ({ lot_id: h.uid(), product, lot: number, lot_key: lotKey(number), expires_on: h.day(days), source, gtin: null, received_at: new Date(Date.now() - 70 * 864e5).toISOString(), counted: count });
  const eylea = lot("aflibercept 2 mg (Eylea)", "DEMO-4471", 19, 4), vabysmo = lot("faricimab (Vabysmo)", "DEMO-2083", 160, 6);
  db.stock = { lots: [eylea, lot("aflibercept 2 mg (Eylea)", "DEMO-5120", 240, 10), vabysmo, lot("aflibercept 8 mg (Eylea HD)", "DEMO-7702", 300, 2, "sample"), lot("bevacizumab (Avastin)", "DEMO-3316", 45, 12)], draws: [] };
  for (const l of [eylea, vabysmo]) for (const t of (db.treatments ?? []).filter((x) => x.encounter_id && x.drug === l.product && !x.lot && !x.removed_at && x.done_on < h.today())) {
    t.lot = l.lot; db.stock.draws.push({ draw_id: h.uid(), encounter_id: t.encounter_id, eye: t.eye, lot_id: l.lot_id, status: "given", treatment_id: t.treatment_id, taken_at: h.now(), by: "Tia Technician", warn: [] });
  }
}

export const leftOf = (s: DemoStock, l: Row) => l.counted - s.draws.filter((d) => d.lot_id === l.lot_id && ["out", "given", "wasted"].includes(d.status)).length;
const words = (d: string) => new Date(d + "T12:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
const lotOf = (s: DemoStock, id: string) => s.lots.find((l) => l.lot_id === id)!;
const same = (eye: string, drug: string, l: Row) => inNote({ eye, drug: l.product } as Drawn, [{ eye, drug }]);

export function shelf(s: DemoStock, today: string, soon: string) {
  const by: Record<string, Lot[]> = {};
  for (const { counted: _, received_at: __, ...l } of [...s.lots].sort((a, b) => a.expires_on.localeCompare(b.expires_on))) (by[l.product] ??= []).push({ ...l, left: leftOf(s, lotOf(s, l.lot_id)), used: s.draws.some((d) => d.lot_id === l.lot_id), expired: l.expires_on < today } as Lot);
  return Object.entries(by).map(([product, lots]) => {
    const left = lots.reduce((n, l) => n + (l.expired ? 0 : l.left), 0), news = lots.flatMap((l) => l.left < 0 ? [`lot ${l.lot}: more were used than were counted in. Count again`]
      : !l.left ? [] : l.expired ? [`${l.left} of lot ${l.lot} ended on ${words(l.expires_on)}: take ${l.left === 1 ? "it" : "them"} off the shelf`] : l.expires_on <= soon ? [`${l.left} of lot ${l.lot} end${l.left === 1 ? "s" : ""} on ${words(l.expires_on)}`] : []);
    return { product, lots, left, lately: 0, news: left <= 0 ? [...news, "none left"] : news };
  }).sort((a, b) => +!a.news.length - +!b.news.length || a.product.localeCompare(b.product));
}
export const drawnFor = (s: DemoStock, visit: string) => s.draws.filter((d) => d.encounter_id === visit && d.status === "out").map((d) => { const l = lotOf(s, d.lot_id); return { draw_id: d.draw_id, encounter_id: visit, eye: d.eye, taken_at: d.taken_at, by: d.by, lot_id: l.lot_id, drug: l.product, lot: l.lot, expires_on: l.expires_on, source: l.source, warn: d.warn }; });

/** At signing, and when the drug is added later: the dose follows the treatment. */
export function linkDose(db: Db, t: Row, h: Help) {
  const s = db.stock!;
  if (!t.encounter_id || !t.drug || s.draws.some((d) => d.treatment_id === t.treatment_id)) return;
  const fits = (l: Row) => same(t.eye, t.drug, l) && (!t.lot || lotKey(t.lot) === l.lot_key), out = s.draws.filter((d) => d.encounter_id === t.encounter_id && d.eye === t.eye && d.status === "out" && fits(lotOf(s, d.lot_id)));
  if (out.length === 1 || out.length && t.lot) { t.lot ??= lotOf(s, out[0].lot_id).lot; Object.assign(out[0], { status: "given", treatment_id: t.treatment_id }); return; }
  const typed = t.lot ? s.lots.filter(fits) : [];
  if (typed.length === 1 && !s.draws.some((d) => d.encounter_id === t.encounter_id && d.lot_id === typed[0].lot_id && d.status !== "given")) s.draws.push({ draw_id: h.uid(), encounter_id: t.encounter_id, eye: t.eye, lot_id: typed[0].lot_id, status: "given", treatment_id: t.treatment_id, taken_at: h.now(), by: "", warn: [] });
}
export const doseBack = (db: Db, treatment: string) => db.stock!.draws.filter((d) => d.treatment_id === treatment && d.status === "given").forEach((d) => Object.assign(d, { status: "out", treatment_id: null }));

const person = (db: Db, pid: string) => { const p = db.patients.find((x) => x.patient_id === pid)!; return { patient_id: pid, first_name: p.first_name, last_name: p.last_name, dob: p.dob }; };
export function openStock(db: Db, left: (e: Row) => boolean, today: string, soon: string) {
  const s = db.stock!, visit = (id: string) => db.encounters.find((e) => e.encounter_id === id)!;
  return {
    boxes: (db.treatments ?? []).filter((t) => t.encounter_id && t.drug && !t.removed_at && t.code === "67028" && !s.draws.some((d) => d.treatment_id === t.treatment_id)).map((t) => ({ ...t, ...person(db, t.patient_id),
      lots: s.lots.filter((l) => same(t.eye, t.drug, l) && l.received_at.slice(0, 10) <= t.done_on).map((l) => ({ lot_id: l.lot_id, product: l.product, lot: l.lot, expires_on: l.expires_on, source: l.source, left: leftOf(s, l) })) })).filter((t) => t.lots.length),
    unused: s.draws.filter((d) => d.status === "out" && visit(d.encounter_id) && (!["queued", "in-progress"].includes(visit(d.encounter_id).status) || left(visit(d.encounter_id)))).map((d) => { const e = visit(d.encounter_id), l = lotOf(s, d.lot_id);
      return { draw_id: d.draw_id, encounter_id: e.encounter_id, eye: d.eye, taken_at: d.taken_at, drug: l.product, lot: l.lot, status: e.status, date_of_service: e.date_of_service, ...person(db, e.patient_id) }; }),
    news: shelf(s, today, soon).flatMap((p) => p.news.map((n) => `${p.product}: ${n}`)) };
}
export const givenOf = (db: Db, lot: string | null) => db.stock!.draws.filter((d) => lot && d.status === "given" && d.lot_id === lot).map((d) => { const e = db.encounters.find((x) => x.encounter_id === d.encounter_id)!, l = lotOf(db.stock!, d.lot_id);
  return { draw_id: d.draw_id, encounter_id: e.encounter_id, ...person(db, e.patient_id), eye: d.eye, on: e.date_of_service, product: l.product, lot: l.lot, lot_id: l.lot_id, source: l.source, claim: d.treatment_id ? "the demo bills no drugs" : "given, but not in the signed note", amiss: false }; }).sort((a, b) => b.on.localeCompare(a.on));

/** POST routes. `against`: the server's own drug check of this chart; `urgent`: a task for the physician. */
export async function changeStock(db: () => Db, p: string[], body: Row, by: string, h: Help, fail: (m: string, status?: number) => never, against: (e: Row, drug: string, eye: string) => Promise<string[]>, urgent: (pid: string, eid: string, title: string, eye: string, detail: string) => void) {
  let s = db().stock!;
  const lot = (id: string) => s.lots.find((l) => l.lot_id === id) ?? fail("this lot is not in the stock", 404), shown = (l: Row) => ({ ...l, left: leftOf(s, l), used: s.draws.some((d) => d.lot_id === l.lot_id) });
  if (p[1] === "receive") {
    body.product = s.lots.find((l) => same("OD", body.product, l))?.product ?? body.product;
    if (!lotKey(body.lot)) fail("the lot number needs plain letters or digits, as on the box", 422);
    if (body.expires_on < h.today()) fail(`these could be used until ${words(body.expires_on)}: they are over, do not put them on the shelf`, 422);
    let l = s.lots.find((x) => x.product.toLowerCase() === body.product.toLowerCase() && x.lot_key === lotKey(body.lot) && x.source === body.source);
    if (l && l.expires_on !== body.expires_on) fail(`lot ${l.lot} is here already and ends on ${words(l.expires_on)}, not ${words(body.expires_on)}. Look at the box again, or correct the last day of the lot first`, 409);
    if (!l) s.lots.push(l = { lot_id: h.uid(), product: body.product, lot: body.lot, lot_key: lotKey(body.lot), expires_on: body.expires_on, source: body.source, gtin: body.gtin ?? null, received_at: h.now(), counted: 0 });
    l.counted += body.count; return shown(l);
  }
  if (p[2] === "count") {
    const l = lot(p[1]), n = leftOf(s, l);
    if (n !== body.shown) fail(`the list says ${n} by now, not ${body.shown}: somebody has changed it meanwhile. Count once more`, 409);
    l.counted += body.left - n; return shown(l);
  }
  if (p[2] === "correct") {
    const l = lot(p[1]), number = body.lot ?? l.lot;
    if (!lotKey(number)) fail("the lot number needs plain letters or digits, as on the box", 422);
    if (lotKey(number) !== l.lot_key && shown(l).used) fail("doses of this lot are on charts already, so its number stays. Set the count to 0 and receive the boxes under the right number", 409);
    if (s.lots.some((x) => x !== l && x.product === (body.product ?? l.product) && x.lot_key === lotKey(number) && x.source === body.source)) fail("the same lot stands on the list that way already: set the count of this one to 0 and count them there", 409);
    return shown(Object.assign(l, { expires_on: body.expires_on, source: body.source, product: body.product ?? l.product, lot: number, lot_key: lotKey(number) }));
  }
  if (p[2] === "draws") {
    const e = db().encounters.find((x) => x.encounter_id === p[1]) ?? fail("encounter not found", 404), look = () => {
      const l = lot(body.lot_id);
      if (!["queued", "in-progress"].includes(db().encounters.find((x) => x.encounter_id === p[1])!.status)) fail("this visit is closed: nothing can be taken out for it", 409);
      if (l.expires_on < h.today()) fail(`lot ${l.lot} could be used until ${words(l.expires_on)}: take another one`, 409);
      if (s.draws.some((d) => d.encounter_id === p[1] && d.eye === body.eye && d.lot_id === l.lot_id && d.status === "out")) fail(`one of lot ${l.lot} is out for the ${CALLED[body.eye]} already`, 409);
      return l;
    };
    const warn = await against(e, look().product, body.eye); s = db().stock!;
    const d = { draw_id: h.uid(), encounter_id: p[1], eye: body.eye, lot_id: look().lot_id, status: "out", treatment_id: null, taken_at: h.now(), by, warn };
    s.draws.push(d); return d;
  }
  if (p[0] === "draws") {
    const d = s.draws.find((x) => x.draw_id === p[1] && x.status === "out") ?? fail("this one is settled already", 409), e = db().encounters.find((x) => x.encounter_id === d.encounter_id)!, l = lot(d.lot_id);
    if (body.how === "given") {
      if (["queued", "in-progress"].includes(e.status)) fail("the visit is not signed yet: the physician says there what was given", 409);
      urgent(e.patient_id, e.encounter_id, `Check the note: ${l.product} was given`, d.eye, `The technician says that ${l.product}, lot ${l.lot}, was given in the ${CALLED[d.eye]} at this visit. The closed visit does not say so. Add it to the note, or correct the eye or the drug.`);
    }
    d.status = body.how; return { draw_id: d.draw_id, status: d.status };
  }
  const t = db().treatments!.find((x) => x.treatment_id === p[1] && !x.removed_at) ?? fail("this treatment is not on the chart any more, or its drug is not recorded yet", 409);
  if (s.draws.some((d) => d.treatment_id === t.treatment_id)) fail("somebody has answered that already", 409);
  const l = body.lot_id ? lot(body.lot_id) : null, out = l && s.draws.find((d) => d.encounter_id === t.encounter_id && d.eye === t.eye && d.lot_id === l.lot_id && d.status === "out");
  if (l) t.lot ??= l.lot;
  if (out) Object.assign(out, { status: "given", treatment_id: t.treatment_id });
  else s.draws.push({ draw_id: h.uid(), encounter_id: t.encounter_id, eye: t.eye, lot_id: l?.lot_id ?? null, status: l ? "given" : "elsewhere", treatment_id: t.treatment_id, taken_at: h.now(), by, warn: [] });
  return t;
}
