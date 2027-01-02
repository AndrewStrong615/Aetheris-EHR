// The demo's glasses shop (backend/app/glasses_shop.py and its routes, in short): it stores orders, steps and frames. What is unusual about an order, and whether the lenses that came are the ones ordered, is the server's own code.
// Left out: what becomes of an order when the doctor changes the prescription, because the demo writes no glasses prescriptions; the few that are here are made up (RX).
import { cents, money, parts, price as priced, type Price, type PriceList } from "./glassesMoney";
type Row = Record<string, any>;
export type DemoGlasses = { on: boolean; prices: PriceList; frames: Row[]; orders: Row[]; rx: Record<string, Row> };
type Db = { glasses?: DemoGlasses; payments?: Row[]; patients: Row[]; encounters: Row[] };
type Tools = { db: () => Db; p: string[]; path: string; method: string; body: any; role: string; need: (role: string, ...may: string[]) => void; fail: (text: string, status?: number, detail?: any) => never; done: <T>(x: T) => T; ask: (name: string, data: unknown) => Promise<any>; uid: () => string; now: () => string; today: () => string; by: string };
const CLINIC = { name: "Demo Eye Clinic", address_line: "1 Example Street", city: "Springfield", state: "IL", zip: "62701", phone: "(217) 555-0100" }, DOCTOR = "Dr. Demo Provider";
const SIGNED = ["signed", "billed"], OPEN = ["lab", "came", "told"], LEADS: Record<string, string> = { lab: "lab", came: "came", again: "lab", told: "told", picked: "picked", cancelled: "cancelled", returned: "cancelled" };
const NEXT: Record<string, string[]> = { lab: ["later", "came", "again", "cancelled"], came: ["told", "picked", "again", "cancelled"], told: ["told", "picked", "again", "cancelled"], picked: ["again", "returned"], cancelled: [] };
const PRICES: PriceList = { distance: "120.00", reading: "120.00", bifocal: "160.00", progressive: "249.00", polycarbonate: "40.00", trivex: "60.00", "high index": "90.00", "anti-reflective": "65.00", "light-adaptive": "85.00", tinted: "25.00", polarized: "75.00", tax: "1" };
// made-up prescriptions: Ben has one and no glasses yet; Cleo, Eve and Ada have ordered
const RX: Record<string, [Row, Row]> = {
  p1: [{ sph: 1.25, cyl: -0.5, axis: 95, add: 2.5 }, { sph: 1, cyl: -0.75, axis: 85, add: 2.5 }], p2: [{ sph: -1.5, cyl: -0.5, axis: 90, add: 2 }, { sph: -1.75, add: 2 }],
  p4: [{ sph: -2.25, cyl: -0.5, axis: 90 }, { sph: -2.75, cyl: -0.25, axis: 80 }], p0: [{ sph: 0.5, add: 2.5 }, { sph: 0.75, cyl: -0.5, axis: 100, add: 2.5 }] };
const num = (v: number) => (v > 0 ? "+" : v < 0 ? "-" : "") + Math.abs(v).toFixed(2), axis = (a: number) => String(a).padStart(3, "0");
const line = (e: Row) => [e.sph ? num(e.sph) : "plano", e.cyl ? `${num(e.cyl)} x ${axis(e.axis)}` : e.sph ? "sphere" : "", e.add && `add ${num(e.add)}`].filter(Boolean).join(" ");
const made = (e: Row, use: string) => line({ ...e, sph: e.sph + (use === "reading" ? e.add ?? 0 : 0), add: ["bifocal", "progressive"].includes(use) ? e.add : null });
const cells = (name: string, e: Row) => [name, e.sph ? num(e.sph) : "Plano", e.cyl ? num(e.cyl) : "", e.cyl ? axis(e.axis) : "", "", e.add ? num(e.add) : ""];
const words = (d: string) => new Date(d + "T12:00").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }), dayOf = (at: string) => new Date(at).toLocaleDateString("en-CA"), plus = (d: string, n: number) => { const x = new Date(d + "T12:00"); x.setDate(x.getDate() + n); return x.toLocaleDateString("en-CA"); };
const frameName = (f: Row) => [f.brand, f.model, f.colour, f.size].filter(Boolean).join(" ");

export function seedGlasses(db: Db, uid: () => string, today: string, at: (daysAgo: number) => string): boolean {
  if (db.glasses?.prices) return false;      // one from before there were prices is made anew
  const frame = (brand: string, model: string, colour: string, size: string, price: number, counted: number) => ({ frame_id: uid(), brand, model, colour, size, barcode: null, price, counted });
  const frames = [frame("Madeup", "Harbor", "tortoise", "52-18-140", 149, 4), frame("Madeup", "Harbor", "black", "52-18-140", 149, 3), frame("Inventa", "Lark", "gold", "50-20-145", 189, 2), frame("Inventa", "Kid One", "blue", "44-16-125", 99, 3), frame("Fictive", "Slate", "grey", "54-17-145", 129, 1)];
  const rx: Record<string, Row> = {};
  for (const [pid, [od, os]] of Object.entries(RX)) {
    const e = db.encounters.filter((x) => x.patient_id === pid && SIGNED.includes(x.status) && x.date_of_service < today).sort((a, b) => a.date_of_service.localeCompare(b.date_of_service)).at(-1);
    if (e && plus(e.date_of_service, 365) > today) rx[pid] = { rx_id: uid(), encounter_id: e.encounter_id, od, os, on: e.date_of_service, until: plus(e.date_of_service, 365) };
  }
  const orders: Row[] = [], order = (pid: string, use: string, material: string, extras: string[], pd: number[], h: number[], f: Row, steps: [string, number, Row?][]) => rx[pid] && orders.push({ order_id: uid(), number: 1001 + orders.length, patient_id: pid, ...rx[pid], use, material, extras, pd_od: pd[0], pd_os: pd[1], height_od: h[0] ?? null, height_os: h[1] ?? null,
    frame_id: f.frame_id, own_frame: null, note: null, instead_of: null, steps: steps.map(([kind, ago, more], i) => ({ n: i + 1, kind, due: null, reason: null, facts: {}, done_at: at(ago), by: "Fran Frontdesk", ...more })) });
  const cost = (use: string, material: string, extras: string[], f: Row, ask: Parameters<typeof priced>[3] = {}) => ({ facts: priced(parts(use, material, extras, frameName(f)), { ...PRICES, frame: f.price }, null, ask) as Row });
  order("p0", "progressive", "plastic", ["anti-reflective"], [31, 30.5], [18, 18], frames[0], [["lab", 30, { due: dayOf(at(20)) }], ["price", 30, cost("progressive", "plastic", ["anti-reflective"], frames[0])], ["came", 21, { facts: { measured: true, right: "+0.50 sphere add +2.50", left: "+0.75 -0.50 x 101 add +2.50", wrong: [] } }], ["told", 21], ["picked", 18]]);
  order("p4", "distance", "polycarbonate", ["anti-reflective"], [30.5, 30.5], [], frames[2], [["lab", 9, { due: today }], ["price", 9, cost("distance", "polycarbonate", ["anti-reflective"], frames[2])], ["came", 0.02, { facts: { measured: true, right: "-2.25 -0.50 x 090", left: "-2.75 -0.25 x 082", wrong: [] } }]]);
  order("p2", "bifocal", "polycarbonate", [], [32, 31.5], [16, 16], frames[1], [["lab", 13, { due: dayOf(at(3)) }], ["price", 13, cost("bifocal", "polycarbonate", [], frames[1], { plan: "Madeup Vision Plan", plan_pays: 150 })]]);
  const paid = (pid: string, ago: number, amount: string | null, method: string) => { const o = orders.find((x) => x.patient_id === pid); if (o) (db.payments ??= []).push({ payment_id: uid(), patient_id: pid, kind: "payment", amount: amount ?? o.steps[1].facts.pays, method, for_claim: null, for_order: o.order_id, order_number: o.number, note: `Glasses order ${o.number}`, voids: null, taken_by_name: "Fran Frontdesk", taken_at: at(ago) }); };
  paid("p0", 30, null, "card"); paid("p4", 9, "150.00", "card");
  db.glasses = { on: true, prices: PRICES, frames, orders, rx };
  return true;
}

export async function glassesRoutes(t: Tools): Promise<any> {
  const { p, body, role, need, fail, done, ask, uid, now, by } = t, today = t.today(), g = () => t.db().glasses!, shop = () => need(role, "frontdesk", "technician", "admin");
  const mine = p[0] === "glasses-shop" || p[0] === "glasses-orders" || p[0] === "frames" || p[2] === "glasses-orders" || p[0] === "patients" && p[2] === "glasses" || p[0] === "clinic" && ["glasses-shop", "glasses-prices"].includes(p[1]) || p[0] === "payments" && p[2] === "void" && !!t.db().payments?.some((x) => x.payment_id === p[1] && x.for_order);
  if (!mine) return undefined;
  const fold = (o: Row) => { const live: Row[] = []; for (const s of o.steps) if (s.kind === "back") live.pop(); else if (s.kind !== "price") live.push(s); let state = "lab", due = null, came = null, last = live[0];
    for (const s of live) { if (LEADS[s.kind]) { state = LEADS[s.kind]; last = s; } due = s.due ?? due; came = s.kind === "came" ? s : s.kind === "again" ? null : came; } return { state, due, came, last, live: live.length, frame_back: state === "cancelled" && !!last.facts.frame_back }; };
  // the money, as the view glasses_bills (migration 088): one sale = one order and those that took its place before it was picked up
  const book = () => (t.db().payments ??= []), bill = (o: Row) => o.bill_id ?? o.order_id;
  const purse = (o: Row) => {
    const all = g().orders.filter((x) => bill(x) === bill(o) && x.patient_id === o.patient_id), over = (x: Row) => +(fold(x).state === "cancelled"), ended = (x: Row) => x.steps.filter((s: Row) => ["cancelled", "returned"].includes(s.kind)).at(-1), holder = [...all].sort((a, b) => over(a) - over(b) || (over(a) ? ended(b).done_at.localeCompare(ended(a).done_at) : 0) || b.number - a.number)[0], holds = holder === o, ids = new Set(all.map((x) => x.order_id));
    const rows = book().filter((x) => ids.has(x.for_order)), came = rows.reduce((n, x) => n + cents(x.amount), 0), price: Price | null = o.steps.filter((s: Row) => s.kind === "price").at(-1)?.facts ?? null;
    const due = over(o) ? Math.max(0, Math.min(came, cents(ended(o).facts.keeps ?? 0))) : price && cents(price.pays), $ = (c: number | null) => (holds && c !== null ? c / 100 : null);
    return { holds, price, paid: $(came), due: $(due), left: $(due === null ? null : due - came), payments: !holds ? [] : rows.filter((x) => x.kind !== "void" && !rows.some((y) => y.voids === x.payment_id)).map((x) => ({ payment_id: x.payment_id, kind: x.kind, amount: money(Math.abs(cents(x.amount))), method: x.method, day: dayOf(x.taken_at), by: x.taken_by_name })).sort((a, b) => a.day.localeCompare(b.day)) };
  };
  const inPurse = (o: Row) => book().filter((x) => x.for_order && bill(g().orders.find((y) => y.order_id === x.for_order) ?? {}) === bill(o)).reduce((n, x) => n + cents(x.amount), 0);
  // what goes back is written where it came in, the newest order first: one press may be two rows
  const giveBack = (o: Row, amount: number, x: Row) => {
    const of = g().orders.filter((y) => bill(y) === bill(o) && y.patient_id === o.patient_id).sort((a, b) => b.number - a.number).map((y): [Row, number] => [y, book().filter((z) => z.for_order === y.order_id).reduce((n, z) => n + cents(z.amount), 0)]).filter(([, n]) => n > 0);
    of.forEach(([y, n], i) => { const part = i < of.length - 1 ? Math.min(amount, n) : amount; if (part) pay(y, { ...x, payment_id: i ? uid() : x.payment_id, kind: "refund", amount: -part }); amount -= part; });
  };
  const pay = (o: Row, x: Row) => book().push({ for_claim: null, voids: null, patient_id: o.patient_id, for_order: o.order_id, order_number: o.number, taken_by_name: by, taken_at: now(), ...x, amount: money(x.amount) });
  const listed = (f: Row | undefined | null) => ({ ...g().prices, ...(f && f.price != null && { frame: f.price }) });
  const charge = (o: Row, was: Price | null, b: Row) => {      // as _bill() on the server
    const f = g().frames.find((x) => x.frame_id === o.frame_id), got = priced(parts(o.use, o.material, o.extras, f ? frameName(f) : null), listed(f), was, { ...b, items: (b.items ?? []).map((x: Row) => [x.what, x.amount]) });
    if ("missing" in got) return fail(`no price yet for: ${got.missing.join(", ")}`, 422); if ("error" in got) return fail(got.error, 422);
    if (cents(got.pays) !== cents(b.pays)) fail(`the prices were changed meanwhile: it is $${got.pays} now, not $${b.pays}. Look at the price again`, 409);
    return got;
  };
  const view = (o: Row): Row => {
    const { rx_id, encounter_id, od, os, on, until, steps, bill_id, ...rest } = o, f = fold(o), m = purse(o), left = m.left ?? 0, over = ["cancelled", "returned"].includes(f.last.kind) ? f.last.kind : null, who = t.db().patients.find((x) => x.patient_id === o.patient_id)!, frame = g().frames.find((x) => x.frame_id === o.frame_id), since = dayOf(f.last.done_at), state = (x: Row) => fold(x).state, after = (x: Row): Row[] => g().orders.filter((y) => y.instead_of === x.order_id).flatMap((y) => [y, ...after(y)]), by2 = OPEN.includes(f.state) ? undefined : after(o).filter((x) => state(x) !== "cancelled").sort((a, b) => a.number - b.number)[0];
    // why a cancelled order cannot come back: as on the server, one sale is one pair
    let first = o; while (first.instead_of) first = g().orders.find((x) => x.order_id === first.instead_of)!;
    const w = f.state !== "cancelled" ? undefined : [first, ...after(first)].filter((x) => x !== o && (OPEN.includes(state(x)) || bill(x) === bill(o) && (state(x) === "picked" || fold(x).last.kind === "returned"))).sort((a, b) => b.number - a.number)[0];
    const in_way = !w ? null : OPEN.includes(state(w)) ? `order ${w.number} is made in its place by now: cancel that one first` : `the patient has had order ${w.number} instead. Order anew for another pair`;
    const todo = f.state === "lab" && f.due < today ? { what: "late", says: `They were expected on ${words(f.due)}.`, hot: false, about: null } : f.state === "came" ? { what: "tell", says: `They are here.${!f.came!.facts.measured ? " They were not measured." : f.came!.facts.wrong.length ? ` They were kept although they differ. ${f.came!.facts.wrong.join(" ")}` : ""} Tell the patient${left > 0 ? `, and that $${left.toFixed(2)} is left to pay` : left < 0 ? `, and that $${(-left).toFixed(2)} goes back to them` : ""}.`, hot: false, about: null }
      : f.state === "told" && plus(since, 14) <= today ? { what: "waiting", says: `The patient was told on ${words(since)} and has not picked them up.`, hot: false, about: null }
      : left < 0 && f.state !== "lab" ? { what: "give", says: `$${(-left).toFixed(2)} of what was paid for ${over ? `glasses that are ${over}` : "this pair"} belongs to the patient: give it back.`, hot: false, about: null }
      : left > 0 && f.state === "picked" && plus(since, 7) <= today ? { what: "owes", says: `The glasses were picked up on ${words(since)}, and $${left.toFixed(2)} is left to pay.`, hot: false, about: null } : null;
    return { ...rest, rx_id, encounter_id, first_name: who.first_name, last_name: who.last_name, dob: who.dob, phone: who.phone ?? null, language: who.language ?? null, needs_interpreter: who.needs_interpreter ?? null, doctor: DOCTOR, date_of_service: on, expires_on: until, state: f.state, due: f.due, frame_back: f.frame_back, ordered_at: steps[0].done_at,
      instead_of_number: g().orders.find((x) => x.order_id === o.instead_of)?.number ?? null, replaced_by: by2?.number ?? null, replaced_state: by2 ? fold(by2).state : null, apart: null, frame: frame ? frameName(frame) : o.own_frame, od: line(od), os: line(os), right: made(od, o.use), left: made(os, o.use), cells: [cells("Right eye (OD)", od), cells("Left eye (OS)", os)],
      since, steps, in_way, can_go_back: f.live > 1 && !by2 && !in_way, came: f.came?.facts ?? null, kept: {}, changed: null, todo, money: m, over };
  };
  const views = () => g().orders.map(view), isOpen = (o: Row) => OPEN.includes(o.state), frames = () => g().frames.map(({ counted, ...f }): Row => { const used = g().orders.filter((o) => o.frame_id === f.frame_id && !fold(o).frame_back).length; return { ...f, left: counted - used, used, name: frameName(f) }; }).sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()));
  const add = (o: Row, kind: string, more: Row = {}) => { o.steps.push({ n: o.steps.length + 1, kind, due: null, reason: null, facts: {}, done_at: now(), by, ...more }); };
  const locked = (id: string, step: number) => { const o = g().orders.find((x) => x.order_id === id) ?? fail("this order is not on file", 404), last = o.steps.at(-1); if (last.n !== step) fail(`order ${o.number} was changed by ${last.by} meanwhile. Look at it again`, 409); return o; };
  const isOn = () => { if (!g().on) fail("the glasses shop is switched off in Settings", 409); };

  if (p[0] === "payments") {
    need(role, "frontdesk", "technician", "biller", "admin"); const old = book().find((x) => x.payment_id === p[1])!, had = book().find((x) => x.payment_id === body.payment_id); if (had) return done(had);
    if (old.kind === "void") fail("payment not found", 404); if (book().some((x) => x.voids === p[1])) fail("this payment was already voided", 409); if (!g().on) fail("the glasses shop is switched off in Settings: switch it on first, or nobody would follow what is left to pay", 409);
    const o = g().orders.find((x) => x.order_id === old.for_order)!;
    if (book().filter((x) => bill(g().orders.find((y) => y.order_id === x.for_order) ?? {}) === bill(o)).reduce((n, x) => n + cents(x.amount), 0) < cents(old.amount)) fail("more would go back than was paid for these glasses", 409);
    pay(o, { payment_id: body.payment_id, kind: "void", amount: -cents(old.amount), method: old.method, note: body.reason, voids: p[1] }); return done(book().at(-1));
  }
  if (p[1] === "glasses-prices") {
    shop(); if (!body) return g().prices; need(role, "admin"); if (body.was && Object.keys({ ...body.was, ...g().prices }).some((k) => body.was[k] !== g().prices[k])) fail("somebody has changed the prices meanwhile. Load the page again and look at them", 409);
    g().prices = { ...Object.fromEntries(Object.entries(body.prices as Row).map(([k, v]) => [k, money(cents(v))])), ...(body.tax != null && { tax: String(Number(body.tax)) }) }; return done(g().prices);
  }
  if (p[0] === "clinic") {
    shop(); const open = views().filter(isOpen).length;
    if (body) { need(role, "admin"); if (!body.on && open) fail(`${open} ${open === 1 ? "pair is" : "pairs are"} still open. Finish or cancel them first, or nobody would follow them.`, 409); const owed = body.on ? undefined : views().find((o) => o.money.left); if (owed) fail(`the money of order ${owed.number} is not settled yet: take what is left to pay, or give back what is too much`, 409); g().on = body.on; return done({ on: body.on, open }); }
    return { on: g().on, open };
  }
  shop();
  if (p[0] === "glasses-shop") {
    const all = views().reverse(), now2 = all.filter((o) => isOpen(o) || o.todo || o.money.left), ways = all.filter(isOpen).length;
    const want = new URLSearchParams(t.path.split("?")[1]).get("order"), last = (o: Row) => o.steps.at(-1).done_at, over = all.filter((o) => !now2.includes(o)).sort((a, b) => +(b.order_id === want) - +(a.order_id === want) || last(b).localeCompare(last(a)));
    if (p[1] === "open") return g().on ? { on: true, rows: now2.filter((o) => o.todo), open: ways } : { on: false, rows: [], open: 0 };
    return g().on ? { on: true, clinic: CLINIC, prices: g().prices, today, open: now2, done: over.slice(0, 40) } : { on: false, clinic: null, today, open: [], done: [] };
  }
  if (p[0] === "patients") {
    const who = t.db().patients.find((x) => x.patient_id === p[1]) ?? fail("patient not found", 404), r = g().rx[p[1]], [y, m, d] = (who.dob ?? today).split("-").map(Number), [ty, tm, td] = today.split("-").map(Number);
    if (!g().on) return { on: false };
    return { on: true, first_name: who.first_name, last_name: who.last_name, dob: who.dob, age: who.dob ? ty - y - (tm < m || tm === m && td < d ? 1 : 0) : null, mixed: false, prices: g().prices, orders: views().filter((o) => o.patient_id === p[1]).reverse(),
      rx: !r ? null : r.until < today ? { encounter_id: r.encounter_id, rx_id: r.rx_id, on: r.on, until: r.until, why: `It expired on ${words(r.until)}.`, od: null, os: null, uses: [] } : { encounter_id: r.encounter_id, rx_id: r.rx_id, on: r.on, until: r.until, why: null, od: line(r.od), os: line(r.os), uses: ["distance", ...(r.od.add && r.os.add ? ["reading", "bifocal", "progressive"] : [])] } };
  }
  if (p[2] === "glasses-orders") {
    isOn(); const [pid, r] = Object.entries(g().rx).find(([, x]) => x.encounter_id === p[1] && x.rx_id === body.rx_id) ?? fail("this visit has no signed glasses prescription", 409), who = t.db().patients.find((x) => x.patient_id === pid)!;
    const old = body.instead_of ? locked(body.instead_of, body.instead_step) : null, was = old && view(old), f = body.frame_id ? frames().find((x) => x.frame_id === body.frame_id) ?? fail("this frame is not on the list", 404) : null;
    if (was && (was.state === "cancelled" || was.replaced_by)) fail(`order ${was.number} is over already, so nothing can take its place`, 409);
    if (was && !body.price && was.state !== "picked" && was.money.paid) fail(`$${was.money.paid.toFixed(2)} was paid for order ${was.number} and goes over to the new one: enter its price`, 409);
    const same = !!was && !!was.frame_id && was.frame_id === body.frame_id && was.state !== "picked", others = views().filter((o) => o.patient_id === pid && isOpen(o) && o.order_id !== body.instead_of).map((o) => o.number).sort();
    await ask("glasses-shop", { do: "order", body, od: r.od, os: r.os, dob: who.dob, left: f && f.left + +same, others });
    const o: Row = { order_id: uid(), number: Math.max(1000, ...g().orders.map((x) => x.number)) + 1, patient_id: pid, ...r, use: body.use, material: body.material, extras: [...new Set<string>(body.extras ?? [])].sort(), pd_od: Number(body.pd_od), pd_os: Number(body.pd_os), height_od: body.height_od ? Number(body.height_od) : null, height_os: body.height_os ? Number(body.height_os) : null,
      frame_id: body.frame_id ?? null, own_frame: body.own_frame ?? null, note: body.note ?? null, instead_of: body.instead_of ?? null, bill_id: old && was!.state !== "picked" ? bill(old) : null, steps: [] };
    add(o, "lab", { due: body.due }); if (body.price) add(o, "price", { facts: charge(o, null, body.price) });
    if (was && was.state !== "picked") add(locked(body.instead_of, body.instead_step), "cancelled", { reason: `Ordered anew as ${o.number}`, facts: { frame_back: !!was.frame_id && (same || !!body.frame_back) } });
    g().orders.push(o); return done(view(o));
  }
  if (p[2] === "payments") {
    const o = g().orders.find((x) => x.order_id === p[1]) ?? fail("this order is not on file", 404), left = view(o).money.left, x = cents(body.amount), on = body.kind === "payment";
    if (book().some((y) => y.payment_id === body.payment_id)) return done(view(o));
    if (left === null) fail("enter the price first", 409); if (cents(left) !== cents(body.left)) fail(`${left > 0 ? `$${left.toFixed(2)} is left to pay` : left < 0 ? `$${(-left).toFixed(2)} is to be given back` : "nothing is left to pay"} by now: somebody has changed it meanwhile. Look again`, 409);
    if (!(x > 0) || x > cents(on ? left : -left)) fail(on ? (left > 0 ? `only $${left.toFixed(2)} is left to pay` : "nothing is left to pay") : left < 0 ? `only $${(-left).toFixed(2)} is too much` : "nothing is to be given back: change the price first", 422);
    const row = { payment_id: body.payment_id, method: body.method, note: `Glasses order ${o.number}` }; if (on) pay(o, { ...row, kind: "payment", amount: x }); else giveBack(o, x, row); return done(view(o));
  }
  if (p[2] === "price") {
    const o = locked(p[1], body.step), v = view(o); if (v.state === "cancelled" || !v.money.holds) fail(`order ${o.number} is over: it has no price any more`, 409);
    add(o, "price", { facts: charge(o, v.money.price, body) }); return done(view(o));
  }
  if (p[0] === "glasses-orders") {
    const o = locked(p[1], body.step), v = view(o), k = body.kind;
    if (k === "back") { if (!v.can_go_back) fail(v.replaced_by ? `order ${v.replaced_by} took the place of this one` : v.in_way ?? "there is nothing to take back: cancel the order instead", 409);
      if (v.state === "cancelled" && !v.money.price && inPurse(o)) fail(`this order has no price, and $${money(inPurse(o))} was paid for these glasses: order anew, with the price`, 409);
      add(o, "back", { reason: body.reason ?? null }); return done(view(o)); }
    if (v.replaced_by && k !== "returned") fail(`order ${v.replaced_by} took the place of this one`, 409);
    if (!NEXT[v.state].includes(k)) fail(`this cannot be done with order ${v.number} now`, 409);
    if (["again", "cancelled", "returned"].includes(k) && !body.reason) fail("say why, in a few words", 422);
    if (["later", "again"].includes(k) && !(body.due >= today && body.due <= plus(today, 180))) fail("the day they are expected lies in the past, or more than half a year ahead", 422);
    const had = v.money.paid ?? 0, gives = Number(body.give_back ?? 0), gone = k === "cancelled" || k === "returned", why = k !== "picked" ? null : (v.money.left ?? 0) > 0 ? `$${v.money.left.toFixed(2)} is left to pay.` : (v.money.left ?? 0) < 0 ? `$${(-v.money.left).toFixed(2)} goes back to the patient: too much was paid.` : v.money.holds && v.money.due === null && Object.keys(g().prices).length ? "Nobody has entered a price for these glasses." : null;
    if (why && body.unpaid !== why) fail(why, 409, { code: "unpaid", message: why });
    if (gone && o.frame_id && body.frame_back == null) fail("say whether our frame is on the shelf again", 422);
    if (gone && (had || body.paid != null)) { if (cents(body.paid ?? -1) !== cents(had)) fail(`$${had.toFixed(2)} was paid for these glasses by now. Say again what goes back`, 409); if (body.give_back == null) fail("say how much goes back to the patient", 422); if (gives > had) fail(`only $${had.toFixed(2)} was paid for these glasses`, 422); }
    const facts = k === "came" ? await ask("glasses-shop", { do: "came", body, od: o.od, os: o.os, use: o.use }) : gone ? { frame_back: !!(o.frame_id && body.frame_back), keeps: money(cents(had) - cents(gives)) } : {};
    const again = locked(p[1], body.step); add(again, k, { due: ["later", "again"].includes(k) ? body.due : null, reason: body.reason ?? null, facts }); if (gone && gives && body.method) giveBack(again, cents(gives), { payment_id: body.payment_id, method: body.method, note: `Glasses order ${o.number} ${k}` }); return done(view(again));
  }
  if (!body) return frames();
  const shown = (id: string) => frames().find((x) => x.frame_id === id)!, key = (x: Row) => frameName(x).toLowerCase(), price = (v: any) => (v == null || v === "" ? null : Number(v));
  const taken = (but?: string) => { const x = body.barcode && g().frames.find((f) => f.barcode === body.barcode && f.frame_id !== but); if (x) fail(`this barcode belongs to ${frameName(x)} on the list. Look at the frame again, or correct that one first`, 409); };
  if (p[1] === "receive") {
    isOn(); let f = g().frames.find((x) => key(x) === key(body)); taken(f?.frame_id);
    if (f && price(body.price) !== null && f.price !== null && f.price !== price(body.price)) fail(`${frameName(f)} costs $${f.price.toFixed(2)} on the list, not $${price(body.price)!.toFixed(2)}. Correct the price there first, or leave it out here`, 409);
    if (f && body.barcode && f.barcode && f.barcode !== body.barcode) fail(`${frameName(f)} has another barcode on the list. Look at colour and size again`, 409);
    if (!f) g().frames.push(f = { frame_id: uid(), brand: body.brand, model: body.model, colour: body.colour ?? "", size: body.size ?? "", barcode: null, price: null, counted: 0 });
    f.barcode ??= body.barcode ?? null; f.price ??= price(body.price); f.counted += Number(body.count); return done(shown(f.frame_id));
  }
  const f = g().frames.find((x) => x.frame_id === p[1]) ?? fail("this frame is not on the list", 404), left = shown(p[1]).left;
  if (p[2] === "count") { if (left !== body.shown) fail(`the list says ${left} by now, not ${body.shown}: somebody has changed it meanwhile. Count once more`, 409); f.counted += body.left - left; return done(shown(p[1])); }
  const seen = body.shown ?? {};
  if (["brand", "model", "colour", "size", "barcode"].some((k) => (f[k] || "") !== (seen[k] || "")) || price(f.price) !== price(seen.price)) fail("somebody has corrected this frame meanwhile. Look at it again", 409);
  taken(p[1]); if (g().frames.some((x) => x !== f && key(x) === key(body))) fail("that frame stands on the list already: set the count of this one to 0 and count them there", 409);
  Object.assign(f, { brand: body.brand, model: body.model, colour: body.colour ?? "", size: body.size ?? "", barcode: body.barcode ?? null, price: price(body.price) }); return done(shown(p[1]));
}
