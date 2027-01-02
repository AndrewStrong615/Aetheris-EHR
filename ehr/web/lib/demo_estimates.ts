// The demo's part of cost estimates and of balances paid in parts: it stores the rows and hands them to the server's own rules (backend/app/estimates.py, payment_plans.py), which run in the browser.
// Nothing is worked out here.
type Row = Record<string, any>;
type Db = { patients: Row[]; encounters: Row[]; appointments: Row[]; eligibility: Row[]; claims: Row[]; payments?: Row[]; estimates?: Row[]; plans?: Row[] };
type Tools = { db: () => Db; p: string[]; path: string; method: string; body: any; role: string; need: (role: string, ...may: string[]) => void; fail: (text: string, status?: number) => never; pat: (id: string) => Row; done: <T>(x: T) => T;
  ask: (name: string, data: unknown) => Promise<any>; account: (db: any, pid: string) => Row; askInsurer: (db: any, p: Row) => Row; rules: (db: any) => Row; now: () => string; localIso: (s: string) => string; today: () => string; me: Row; users: Row[] };
const CLINIC = { name: "Demo Eye Clinic", address_line: "1 Example Street", city: "Springfield", state: "IL", zip: "62701", phone: "(217) 555-0100", npi: null, tax_id: null }, SHOT = "67028";

/** Invented Eve has no insurance and pays her visit of half a year ago in three parts; the first one has come. */
export function seedPlan(db: Db, id: () => string, today: string, at: (daysAgo: number) => string, day: (ahead: number) => string) {
  if (db.plans) return false;
  db.plans = [];
  const e = db.encounters.find((x) => x.patient_id === "p4" && ["signed", "billed"].includes(x.status));
  if (!e || db.claims.some((c) => c.encounter_id === e.encounter_id)) return true;
  const code = { code: "92014", description: "Comprehensive exam, established patient", modifiers: [] };
  db.claims.push({ claim_id: id(), encounter_id: e.encounter_id, patient_id: "p4", clearinghouse_status: "review", review_reasons: [], icd10_codes: [], cpt_codes: [code], total_charges: "165.00", frequency_code: "1", paid_amount: null, patient_responsibility: null, self_pay_amount: "165.00", superseded_at: null,
    closed_at: at(190), closed_reason: "no insurance, billed to the patient", closed_by: "u-biller", closed_by_name: "demo biller", posted_at: null, created_at: at(195), created: Date.parse(at(195)), environment: "test" });
  db.plans.push({ plan_id: id(), patient_id: "p4", total: "165.00", monthly: "55.00", first_on: day(-12), visits: [e.encounter_id], agreed_at: at(20), agreed_by_name: "Demo Front Desk", look_again_on: null, ended_at: null });
  (db.payments ??= []).push({ payment_id: id(), patient_id: "p4", kind: "payment", amount: "55.00", method: "card", for_claim: null, note: null, voids: null, taken_by_name: "Demo Front Desk", taken_at: at(12) });
  return true;
}

export async function costRoutes(t: Tools): Promise<any> {
  const { p, body, role, need, fail, pat, ask, done, account, now } = t, desk = () => need(role, "frontdesk", "biller", "admin");
  if (p[0] === "patients" && p[2] === "eligibility" && t.method === "POST") { desk(); return done(t.askInsurer(t.db(), pat(p[1]))); }

  // ---------- what a visit will cost
  const look = async () => {
    const db = t.db(), who = pat(p[1]), a = body.appointment_id ? db.appointments.find((x) => x.appointment_id === body.appointment_id && x.patient_id === p[1]) ?? fail("appointment not found", 404) : null, local = (s: string) => new Date(s).toLocaleDateString("en-CA");
    const known = db.encounters.some((e) => e.patient_id === p[1] && ["signed", "billed"].includes(e.status)), payer = who.insurance_payer_id ?? null, member = who.insurance_member_id ?? null;
    const c = db.eligibility.filter((x) => x.patient_id === p[1] && (x.payer_id ?? null) === payer && (x.member_id ?? null) === member).at(-1), visit = (id: string) => db.encounters.find((e) => e.encounter_id === id);
    const shot = db.claims.filter((x) => visit(x.encounter_id)?.patient_id === p[1] && ["signed", "billed"].includes(visit(x.encounter_id)!.status) && !x.superseded_at && x.frequency_code !== "8" && x.cpt_codes?.some((l: Row) => l.code === SHOT)).sort((x, y) => visit(y.encounter_id)!.date_of_service.localeCompare(visit(x.encounter_id)!.date_of_service))[0];
    const facts = { patient: { second_payer_id: null, ...who, insurance_payer_id: payer }, clinic: CLINIC, provider: a ? { full_name: t.users.find((u) => u.user_id === a.provider_id)?.full_name ?? "", npi: null } : null, day: a ? local(a.starts_at) : null,
      check: c ? { active: c.active, plan_name: c.plan_name, copay: c.copay, deductible_remaining: c.deductible_remaining, coinsurance: c.coinsurance ?? null, day: local(c.checked_at) } : null,
      last: shot ? { lines: shot.cpt_codes, day: visit(shot.encounter_id)!.date_of_service } : null, discount: t.rules(db).self_pay_discount };
    return ask("estimate", { facts, kind: body.kind ?? a?.visit_type ?? (known ? "follow-up" : "new"), lines: body.lines ?? null });
  };
  if (p[0] === "patients" && p[2] === "estimate") {
    desk(); const x = await look(), who = pat(p[1]);
    return { patient: who, ...x, missing: [], given: (t.db().estimates ?? []).filter((e) => e.patient_id === p[1]).reverse().slice(0, 10) };
  }
  if (p[0] === "patients" && p[2] === "estimates") {
    desk(); const had = (t.db().estimates ?? []).find((x) => x.estimate_id === body.estimate_id); if (had) return had.content.version === body.version ? had.content : fail("An estimate was printed already with this press, and the page has changed since. Look at the page again before you print it.", 409);
    const { page } = await look();
    if (page.version !== body.version) fail("A price, the insurance or the booking has changed meanwhile. Look at the page again before you print it.", 409);
    if (!page.lines.length) fail("There is nothing on this page yet: add a service first.", 422);
    (t.db().estimates ??= []).push({ estimate_id: body.estimate_id, patient_id: p[1], appointment_id: body.appointment_id ?? null, total: Number(page.total), part: page.part === null ? null : Number(page.part), content: page, given_by: t.me.full_name, given_at: now() });
    return done(page);
  }

  // ---------- paid in parts
  const open = (pid?: string) => (t.db().plans ?? []).filter((x) => !x.ended_at && (!pid || x.patient_id === pid));
  const stands = async (pid?: string, agree?: Row) => {
    const of: Row = {}; for (const x of open(pid)) { const a = account(t.db(), x.patient_id); of[x.patient_id] = { plans: open(x.patient_id).map((y) => ({ ...y, agreed_at: t.localIso(y.agreed_at) })), visits: a.visits.map((v: Row) => ({ ...v, changed: t.localIso([v.posted_at, ...a.payments.filter((y: Row) => y.for_claim === v.claim_id && y.kind === "void").map((y: Row) => y.taken_at)].sort().at(-1)) })), payments: (t.db().payments ?? []).filter((y) => y.patient_id === x.patient_id && !y.for_order) }; }
    return Object.keys(of).length || agree ? ask("payment-plans", { of, agree }) : { of: {}, late: [] };      // nobody has one: nothing to ask, and the page need not wait for the note maker
  };
  if (p[0] === "patients" && p[2] === "account") { pat(p[1]); const plans = (await stands(p[1])).of[p[1]] ?? []; return { ...account(t.db(), p[1]), plans }; }
  if (p[0] === "balances") {
    const s = await stands(), db = t.db();
    return db.patients.map((x) => ({ ...account(db, x.patient_id), plans: s.of[x.patient_id] ?? [], first_name: x.first_name, last_name: x.last_name, phone: x.phone, language: x.language, needs_interpreter: x.needs_interpreter }))
      .filter((x: Row) => Number(x.balance)).sort((a: Row, b: Row) => String(a.owed_since).localeCompare(String(b.owed_since)));
  }
  if (p[0] === "patients" && p[2] === "payment-plans") {
    desk(); pat(p[1]);
    const had = (t.db().plans ?? []).find((x) => x.plan_id === body.plan_id);
    if (had && (Number(had.monthly) !== Number(body.monthly) || had.first_on !== body.first_on)) fail(`Your first press did arrive: a plan with $${had.monthly} a month stands. Look at it, then change it if it is not the right one.`, 409);
    if (!had) {
      const a = account(t.db(), p[1]); if (Number(a.balance) !== Number(body.balance)) fail("What this patient owes has changed meanwhile. Look at the account again before you agree on a plan.", 409);
      const there = ((await stands(p[1])).of[p[1]] ?? []).map((x: Row) => x.plan_id).sort().join();
      if (there !== [...(body.instead ?? [])].sort().join()) fail("Somebody has agreed on a plan with this patient, or ended one, meanwhile. Look at the account again.", 409);
      await stands(p[1], { balance: a.balance, monthly: body.monthly, first_on: body.first_on });
      for (const x of open(p[1])) Object.assign(x, { ended_at: now(), end_reason: "replaced by a new plan" });
      (t.db().plans ??= []).push({ plan_id: body.plan_id, patient_id: p[1], total: a.balance, monthly: Number(body.monthly).toFixed(2), first_on: body.first_on, visits: a.visits.map((v: Row) => v.encounter_id), agreed_at: now(), agreed_by_name: t.me.full_name, look_again_on: null, ended_at: null });
      done(null);
    }
    return { plans: (await stands(p[1])).of[p[1]] ?? [] };
  }
  if (p[0] === "payment-plans") {
    desk();
    if (p[1] === "late") { const s = await stands(); return Object.entries<Row[]>(s.of).flatMap(([pid, xs]) => xs.filter((x) => s.late.includes(x.plan_id)).slice(0, 1).map((x) => ({ ...pat(pid), ...x }))).sort((a: Row, b: Row) => a.late_since.localeCompare(b.late_since)); }
    const x = (t.db().plans ?? []).find((y) => y.plan_id === p[1]) ?? fail("payment plan not found", 404);
    if (p[2] === "paper") { const who = pat(x.patient_id), s = await ask("payment-plans", { of: { [x.patient_id]: { plans: [{ ...x, ended_at: null }], visits: [], payments: [] } } });
      return { patient: `${who.first_name} ${who.last_name}`, clinic: CLINIC, day: new Date(x.agreed_at).toLocaleDateString("en-CA"), agreed_by: x.agreed_by_name, total: x.total, monthly: x.monthly, ended: !!x.ended_at, payments: s.papers[x.plan_id] }; }
    if (p[2] === "spoke") { x.look_again_on = new Date(Date.parse(t.today()) + 7 * 864e5).toISOString().slice(0, 10); return done({ look_again_on: x.look_again_on }); }
    if (x.ended_at) fail("this plan has ended already", 409);
    Object.assign(x, { ended_at: now(), end_reason: body.reason }); return done({ plan_id: x.plan_id });
  }
}
