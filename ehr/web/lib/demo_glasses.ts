// The demo's glasses shop (backend/app/glasses_shop.py and its routes, in short): it stores orders, steps and frames. What is unusual about an order, and whether the lenses that came are the ones ordered, is the server's own code.
// Left out: what becomes of an order when the doctor changes the prescription, because the demo writes no glasses prescriptions; the few that are here are made up (RX).
type Row = Record<string, any>;
export type DemoGlasses = { on: boolean; frames: Row[]; orders: Row[]; rx: Record<string, Row> };
type Db = { glasses?: DemoGlasses; patients: Row[]; encounters: Row[] };
type Tools = { db: () => Db; p: string[]; path: string; method: string; body: any; role: string; need: (role: string, ...may: string[]) => void; fail: (text: string, status?: number, detail?: any) => never; done: <T>(x: T) => T; ask: (name: string, data: unknown) => Promise<any>; uid: () => string; now: () => string; today: () => string; by: string };
const CLINIC = { name: "Demo Eye Clinic", address_line: "1 Example Street", city: "Springfield", state: "IL", zip: "62701", phone: "(217) 555-0100" }, DOCTOR = "Dr. Demo Provider";
const SIGNED = ["signed", "billed"], OPEN = ["lab", "came", "told"], LEADS: Record<string, string> = { lab: "lab", came: "came", again: "lab", told: "told", picked: "picked", cancelled: "cancelled" };
const NEXT: Record<string, string[]> = { lab: ["later", "came", "again", "cancelled"], came: ["told", "picked", "again", "cancelled"], told: ["told", "picked", "again", "cancelled"], picked: ["again"], cancelled: [] };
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
  if (db.glasses) return false;
  const frame = (brand: string, model: string, colour: string, size: string, price: number, counted: number) => ({ frame_id: uid(), brand, model, colour, size, barcode: null, price, counted });
  const frames = [frame("Madeup", "Harbor", "tortoise", "52-18-140", 149, 4), frame("Madeup", "Harbor", "black", "52-18-140", 149, 3), frame("Inventa", "Lark", "gold", "50-20-145", 189, 2), frame("Inventa", "Kid One", "blue", "44-16-125", 99, 3), frame("Fictive", "Slate", "grey", "54-17-145", 129, 1)];
  const rx: Record<string, Row> = {};
  for (const [pid, [od, os]] of Object.entries(RX)) {
    const e = db.encounters.filter((x) => x.patient_id === pid && SIGNED.includes(x.status) && x.date_of_service < today).sort((a, b) => a.date_of_service.localeCompare(b.date_of_service)).at(-1);
    if (e && plus(e.date_of_service, 365) > today) rx[pid] = { rx_id: uid(), encounter_id: e.encounter_id, od, os, on: e.date_of_service, until: plus(e.date_of_service, 365) };
  }
  const orders: Row[] = [], order = (pid: string, use: string, material: string, extras: string[], pd: number[], h: number[], f: Row, steps: [string, number, Row?][]) => rx[pid] && orders.push({ order_id: uid(), number: 1001 + orders.length, patient_id: pid, ...rx[pid], use, material, extras, pd_od: pd[0], pd_os: pd[1], height_od: h[0] ?? null, height_os: h[1] ?? null,
    frame_id: f.frame_id, own_frame: null, note: null, instead_of: null, steps: steps.map(([kind, ago, more], i) => ({ n: i + 1, kind, due: null, reason: null, facts: {}, done_at: at(ago), by: "Fran Frontdesk", ...more })) });
  order("p0", "progressive", "plastic", ["anti-reflective"], [31, 30.5], [18, 18], frames[0], [["lab", 30, { due: dayOf(at(20)) }], ["came", 21, { facts: { measured: true, right: "+0.50 sphere add +2.50", left: "+0.75 -0.50 x 101 add +2.50", wrong: [] } }], ["told", 21], ["picked", 18]]);
  order("p4", "distance", "polycarbonate", ["anti-reflective"], [30.5, 30.5], [], frames[2], [["lab", 9, { due: today }], ["came", 0.02, { facts: { measured: true, right: "-2.25 -0.50 x 090", left: "-2.75 -0.25 x 082", wrong: [] } }]]);
  order("p2", "bifocal", "polycarbonate", [], [32, 31.5], [16, 16], frames[1], [["lab", 13, { due: dayOf(at(3)) }]]);
  db.glasses = { on: true, frames, orders, rx };
  return true;
}

export async function glassesRoutes(t: Tools): Promise<any> {
  const { p, body, role, need, fail, done, ask, uid, now, by } = t, today = t.today(), g = () => t.db().glasses!, shop = () => need(role, "frontdesk", "technician", "admin");
  const mine = p[0] === "glasses-shop" || p[0] === "glasses-orders" || p[0] === "frames" || p[2] === "glasses-orders" || p[0] === "patients" && p[2] === "glasses" || p[0] === "clinic" && p[1] === "glasses-shop";
  if (!mine) return undefined;
  const fold = (o: Row) => { const live: Row[] = []; for (const s of o.steps) if (s.kind === "back") live.pop(); else live.push(s); let state = "lab", due = null, came = null, last = live[0];
    for (const s of live) { if (LEADS[s.kind]) { state = LEADS[s.kind]; last = s; } due = s.due ?? due; came = s.kind === "came" ? s : s.kind === "again" ? null : came; } return { state, due, came, last, live: live.length, frame_back: state === "cancelled" && !!last.facts.frame_back }; };
  const view = (o: Row): Row => {
    const { rx_id, encounter_id, od, os, on, until, steps, ...rest } = o, f = fold(o), who = t.db().patients.find((x) => x.patient_id === o.patient_id)!, frame = g().frames.find((x) => x.frame_id === o.frame_id), since = dayOf(f.last.done_at), by2 = g().orders.find((x) => x.instead_of === o.order_id && fold(x).state !== "cancelled");
    const todo = f.state === "lab" && f.due < today ? { what: "late", says: `They were expected on ${words(f.due)}.`, hot: false, about: null } : f.state === "came" ? { what: "tell", says: `They are here.${!f.came!.facts.measured ? " They were not measured." : f.came!.facts.wrong.length ? ` They were kept although they differ. ${f.came!.facts.wrong.join(" ")}` : ""} Tell the patient.`, hot: false, about: null }
      : f.state === "told" && plus(since, 14) <= today ? { what: "waiting", says: `The patient was told on ${words(since)} and has not picked them up.`, hot: false, about: null } : null;
    return { ...rest, rx_id, encounter_id, first_name: who.first_name, last_name: who.last_name, dob: who.dob, phone: who.phone ?? null, language: who.language ?? null, needs_interpreter: who.needs_interpreter ?? null, doctor: DOCTOR, date_of_service: on, expires_on: until, state: f.state, due: f.due, frame_back: f.frame_back, ordered_at: steps[0].done_at,
      instead_of_number: g().orders.find((x) => x.order_id === o.instead_of)?.number ?? null, replaced_by: by2?.number ?? null, replaced_state: by2 ? fold(by2).state : null, apart: null, frame: frame ? frameName(frame) : o.own_frame, od: line(od), os: line(os), right: made(od, o.use), left: made(os, o.use), cells: [cells("Right eye (OD)", od), cells("Left eye (OS)", os)],
      since, steps, can_go_back: f.live > 1 && !by2, came: f.came?.facts ?? null, kept: {}, changed: null, todo };
  };
  const views = () => g().orders.map(view), isOpen = (o: Row) => OPEN.includes(o.state), frames = () => g().frames.map(({ counted, ...f }): Row => { const used = g().orders.filter((o) => o.frame_id === f.frame_id && !fold(o).frame_back).length; return { ...f, left: counted - used, used, name: frameName(f) }; }).sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()));
  const add = (o: Row, kind: string, more: Row = {}) => { o.steps.push({ n: o.steps.length + 1, kind, due: null, reason: null, facts: {}, done_at: now(), by, ...more }); };
  const locked = (id: string, step: number) => { const o = g().orders.find((x) => x.order_id === id) ?? fail("this order is not on file", 404), last = o.steps.at(-1); if (last.n !== step) fail(`order ${o.number} was changed by ${last.by} meanwhile. Look at it again`, 409); return o; };
  const isOn = () => { if (!g().on) fail("the glasses shop is switched off in Settings", 409); };

  if (p[0] === "clinic") {
    shop(); const open = views().filter(isOpen).length;
    if (body) { need(role, "admin"); if (!body.on && open) fail(`${open} ${open === 1 ? "pair is" : "pairs are"} still open. Finish or cancel them first, or nobody would follow them.`, 409); g().on = body.on; return done({ on: body.on, open }); }
    return { on: g().on, open };
  }
  shop();
  if (p[0] === "glasses-shop") {
    const all = views().reverse(), now2 = all.filter(isOpen);
    const want = new URLSearchParams(t.path.split("?")[1]).get("order"), last = (o: Row) => o.steps.at(-1).done_at, over = all.filter((o) => !isOpen(o)).sort((a, b) => +(b.order_id === want) - +(a.order_id === want) || last(b).localeCompare(last(a)));
    if (p[1] === "open") return g().on ? { on: true, rows: now2.filter((o) => o.todo), open: now2.length } : { on: false, rows: [], open: 0 };
    return g().on ? { on: true, clinic: CLINIC, today, open: now2, done: over.slice(0, 40) } : { on: false, clinic: null, today, open: [], done: [] };
  }
  if (p[0] === "patients") {
    const who = t.db().patients.find((x) => x.patient_id === p[1]) ?? fail("patient not found", 404), r = g().rx[p[1]], [y, m, d] = (who.dob ?? today).split("-").map(Number), [ty, tm, td] = today.split("-").map(Number);
    if (!g().on) return { on: false };
    return { on: true, first_name: who.first_name, last_name: who.last_name, dob: who.dob, age: who.dob ? ty - y - (tm < m || tm === m && td < d ? 1 : 0) : null, mixed: false, orders: views().filter((o) => o.patient_id === p[1]).reverse(),
      rx: !r ? null : r.until < today ? { encounter_id: r.encounter_id, rx_id: r.rx_id, on: r.on, until: r.until, why: `It expired on ${words(r.until)}.`, od: null, os: null, uses: [] } : { encounter_id: r.encounter_id, rx_id: r.rx_id, on: r.on, until: r.until, why: null, od: line(r.od), os: line(r.os), uses: ["distance", ...(r.od.add && r.os.add ? ["reading", "bifocal", "progressive"] : [])] } };
  }
  if (p[2] === "glasses-orders") {
    isOn(); const [pid, r] = Object.entries(g().rx).find(([, x]) => x.encounter_id === p[1] && x.rx_id === body.rx_id) ?? fail("this visit has no signed glasses prescription", 409), who = t.db().patients.find((x) => x.patient_id === pid)!;
    const old = body.instead_of ? locked(body.instead_of, body.instead_step) : null, was = old && view(old), f = body.frame_id ? frames().find((x) => x.frame_id === body.frame_id) ?? fail("this frame is not on the list", 404) : null;
    if (was && (was.state === "cancelled" || was.replaced_by)) fail(`order ${was.number} is over already, so nothing can take its place`, 409);
    const same = !!was && !!was.frame_id && was.frame_id === body.frame_id && was.state !== "picked", others = views().filter((o) => o.patient_id === pid && isOpen(o) && o.order_id !== body.instead_of).map((o) => o.number).sort();
    await ask("glasses-shop", { do: "order", body, od: r.od, os: r.os, dob: who.dob, left: f && f.left + +same, others });
    const o: Row = { order_id: uid(), number: Math.max(1000, ...g().orders.map((x) => x.number)) + 1, patient_id: pid, ...r, use: body.use, material: body.material, extras: [...new Set<string>(body.extras ?? [])].sort(), pd_od: Number(body.pd_od), pd_os: Number(body.pd_os), height_od: body.height_od ? Number(body.height_od) : null, height_os: body.height_os ? Number(body.height_os) : null,
      frame_id: body.frame_id ?? null, own_frame: body.own_frame ?? null, note: body.note ?? null, instead_of: body.instead_of ?? null, steps: [] };
    add(o, "lab", { due: body.due });
    if (was && was.state !== "picked") add(locked(body.instead_of, body.instead_step), "cancelled", { reason: `Ordered anew as ${o.number}`, facts: { frame_back: !!was.frame_id && (same || !!body.frame_back) } });
    g().orders.push(o); return done(view(o));
  }
  if (p[0] === "glasses-orders") {
    const o = locked(p[1], body.step), v = view(o), k = body.kind;
    if (k === "back") { if (!v.can_go_back) fail(v.replaced_by ? `order ${v.replaced_by} took the place of this one` : "there is nothing to take back: cancel the order instead", 409); 
      const old = v.state === "cancelled" && g().orders.find((x) => x.order_id === o.instead_of), was = old && view(old);
      if (was && (was.replaced_by || isOpen(was))) fail(`order ${was.replaced_by ?? was.number} is made in its place by now: cancel that one first`, 409);
      add(o, "back", { reason: body.reason ?? null }); return done(view(o)); }
    if (v.replaced_by) fail(`order ${v.replaced_by} took the place of this one`, 409);
    if (!NEXT[v.state].includes(k)) fail(`this cannot be done with order ${v.number} now`, 409);
    if (["again", "cancelled"].includes(k) && !body.reason) fail("say why, in a few words", 422);
    if (["later", "again"].includes(k) && !(body.due >= today && body.due <= plus(today, 180))) fail("the day they are expected lies in the past, or more than half a year ahead", 422);
    const facts = k === "came" ? await ask("glasses-shop", { do: "came", body, od: o.od, os: o.os, use: o.use }) : k === "cancelled" ? { frame_back: !!(o.frame_id && body.frame_back) } : {};
    const again = locked(p[1], body.step); add(again, k, { due: ["later", "again"].includes(k) ? body.due : null, reason: body.reason ?? null, facts }); return done(view(again));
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
