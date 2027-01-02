// The demo's part of the owner's numbers (backend/app/owner.py): the same rows, groups and questions, from what is in this browser, and behind it a year that is made up for this page alone,
// so that there is something to see. Its patients have no chart here (patient_id null), so their names are no links, and they are on no other page (the page says so). A doctor's time per visit is NOT made up:
// it comes only from visits of the demo's own patients, because an invented time would be an invented promise.
type Row = Record<string, any>;
export type Fact = { kind: string; day: string; amount: number | null; doctor: string | null; payer: string | null; why: string | null; since: string | null; patient_id: string | null; first_name: string; last_name: string };
type Story = { facts: Fact[]; answered: string[]; booked: string[] };
const DOCTORS: Row = { "u-provider": "Dr. Demo Provider", "u-second": "Dr. Mara Sampleton" };
const FIRST = "Alma Basil Cora Dario Edda Felix Greta Hugo Inez Jonas Kaya Linus Mina Nils Odile Paul Quinn Rosa Silas Tessa Ulla Viktor Wanda Yara Zeno Bruno Clio Emil Flora Ivo".split(" ");
const LAST = "Examplewood Fictionby Madeupson Sampleby Inventley Placeholt Notreal Mockford Demoworth Testerley Pretendo Dummond Imagina Fablestone Storybrook Nonsuch Faketon Makebelieve Modelli Trialman".split(" ");
const PAYERS = ["Sample Medicare", "Sample Medicare", "Example Blue", "Placeholder Health", "DEMO-PAYER"], CODES = ["CO-197", "CO-16", "CO-50", "CO-29", "CO-252"];
const ymd = (d: Date) => d.toLocaleDateString("en-CA"), add = (day: string, n: number) => { const d = new Date(`${day}T12:00:00`); d.setDate(d.getDate() + n); return ymd(d); };
const dice = (seed: number) => () => { seed = (seed + 0x6d2b79f5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };      // the same day always tells the same story

let made: { on: string; story: Story } | null = null;
function madeUp(today: string): Story {
  if (made?.on === today) return made.story;
  const facts: Fact[] = [], answered: string[] = [], booked: string[] = [], start = add(today, -460);
  for (let day = start; day < today; day = add(day, 1)) {
    const r = dice(Number(day.replaceAll("-", ""))), of = <T,>(xs: T[]) => xs[Math.floor(r() * xs.length)], week = new Date(`${day}T12:00:00`).getDay(), grown = (Date.parse(day) - Date.parse(start)) / (460 * 864e5);
    if (!week || week === 6 || /-(01-01|07-04|12-2[456])$/.test(day)) continue;
    for (let n = Math.round(11 + 4 * grown + 4 * r()); n > 0; n--) {
      const who = { patient_id: null, first_name: of(FIRST), last_name: of(LAST) }, doctor = r() < .6 ? "u-provider" : "u-second", payer = of(PAYERS), put = (kind: string, on: string, x: Partial<Fact>) => { if (on <= today) facts.push({ kind, day: on, amount: null, doctor, payer: null, why: null, since: null, ...who, ...x }); };
      booked.push(day);
      if (r() < .07) { put("missed", day, { why: r() < (day > add(today, -40) ? .5 : .88) ? "Booked or seen again" : "Not booked again", since: r() < .93 ? "did not come" : "left before being seen" }); continue; }
      put("visits", day, { why: r() < .13 ? "First visit here" : "Seen here before" });
      const shot = r() < .09, charge = shot ? 1480 + 5 * Math.floor(90 * r()) : of([95, 135, 165, 165, 205, 260, 320]), allowed = Math.round(charge * (shot ? .86 : .68) * 100) / 100, left = shot ? 0 : of([0, 0, 20, 40, 40]);
      const answer = add(day, r() < .03 ? 62 + Math.floor(50 * r()) : 11 + Math.floor(20 * r()));
      const pays = left > 0 && r() < .8;
      if (pays) put("money", r() < .7 ? day : add(day, 35 + Math.floor(20 * r())), { amount: left, doctor: null, payer: "Patients", why: of(["card", "card", "card", "cash", "check"]) });
      if (answer > today) { put("waiting", day, { amount: charge, payer }); continue; }
      answered.push(answer);
      if (r() >= .06) { put("money", answer, { amount: allowed - left, payer }); if (left && !pays && answer > add(today, -100)) put("owed", answer, { amount: left, doctor: null }); continue; }
      const again = add(answer, 14 + Math.floor(25 * r())), paid = r() < .72, old = again <= today;
      if (paid && old) { put("money", again, { amount: allowed - left, payer }); answered.push(again); }
      const since = paid ? (old ? "Paid since" : "Sent again") : old ? of(["Given up", "Still refused"]) : "Still refused", now = since === "Still refused" && answer < add(today, -75) ? "Given up" : since;
      put("refused", answer, { amount: charge, payer, why: of(CODES), since: now });
      if (now === "Sent again") put("waiting", day, { amount: charge, payer });
      if (now === "Still refused") put("unbilled", day, { amount: charge, payer, why: "Claim refused" });
    }
  }
  made = { on: today, story: { facts, answered, booked } };
  return made.story;
}

/** What is really in this browser, as FACTS in owner.py. */
function own(db: Row, today: string, left: (e: Row) => boolean, balance: (pid: string) => Row): Story {
  const facts: Fact[] = [], answered: string[] = [], on = (s: string) => ymd(new Date(s)), pt = (id: string) => db.patients.find((p: Row) => p.patient_id === id), visit = (id: string) => db.encounters.find((e: Row) => e.encounter_id === id);
  const put = (kind: string, day: string, pid: string, x: Partial<Fact>) => { const p = pt(pid); if (p) facts.push({ kind, day, amount: null, doctor: null, payer: null, why: null, since: null, ...x, patient_id: pid, first_name: p.first_name, last_name: p.last_name }); };
  const here = db.encounters.filter((e: Row) => e.status !== "cancelled" && !left(e));
  for (const e of here) {
    const before = db.encounters.some((o: Row) => o.patient_id === e.patient_id && o.status !== "cancelled" && !left(o) && (o.date_of_service + o.created_at + o.encounter_id) < (e.date_of_service + e.created_at + e.encounter_id));
    put("visits", e.date_of_service, e.patient_id, { doctor: e.provider_id, why: before ? "Seen here before" : "First visit here" });
    if (["queued", "in-progress"].includes(e.status) && e.date_of_service < today) put("unbilled", e.date_of_service, e.patient_id, { doctor: e.provider_id, why: "Visit not signed" });
  }
  for (const e of db.encounters) {
    const all = db.claims.filter((c: Row) => c.encounter_id === e.encounter_id), paid = all.filter((c: Row) => c.clearinghouse_status === "paid" && c.posted_at).sort((a: Row, b: Row) => a.posted_at.localeCompare(b.posted_at)), payer = (c: Row) => c.payer_id ?? pt(e.patient_id)?.insurance_payer_id ?? "No insurer named";
    let stood = 0;
    for (const c of paid) { const now = c.frequency_code === "8" ? 0 : Number(c.paid_amount); if (c.frequency_code === "1") stood = 0;      // an original claim brings money of its own
      if (c.frequency_code !== "8") answered.push(on(c.posted_at)); if (now !== stood) put("money", on(c.posted_at), e.patient_id, { amount: Math.round((now - stood) * 100) / 100, doctor: e.provider_id, payer: payer(c) }); stood = now; }
    const live = all.find((c: Row) => !c.superseded_at && !c.closed_at), s = live?.clearinghouse_status, x = live && { amount: Number(live.total_charges), doctor: e.provider_id, payer: payer(live) };
    if (!live) continue;
    if (live.frequency_code === "8" || (paid.length && paid.at(-1)!.frequency_code !== "8")) { if (["review", "rejected", "error"].includes(s)) put("unbilled", e.date_of_service, e.patient_id, { ...x, amount: null, why: "Correction not finished" }); continue; }
    if (["pending", "queued", "submitting", "submitted", "accepted"].includes(s)) put("waiting", e.date_of_service, e.patient_id, x);
    if (["review", "rejected", "error"].includes(s)) put("unbilled", e.date_of_service, e.patient_id, { ...x, why: s === "review" ? "Claim not sent" : s === "rejected" ? "Claim not accepted" : "Not sure the claim arrived" });
  }
  for (const y of db.payments ?? []) if (y.method !== "writeoff") put("money", on(y.taken_at), y.patient_id, { amount: Number(y.amount), payer: y.for_order ? "Glasses" : "Patients", why: y.method, since: y.kind === "refund" ? "given back" : y.kind === "void" ? "entered by mistake" : null });
  for (const a of db.appointments.filter((x: Row) => ["no-show", "left"].includes(x.status))) {
    const again = db.appointments.some((o: Row) => o.patient_id === a.patient_id && o.starts_at > a.starts_at && (o.status === "checked-in" || (o.status === "scheduled" && on(o.starts_at) >= today))) || db.encounters.some((e: Row) => e.patient_id === a.patient_id && e.date_of_service >= on(a.starts_at) && ["signed", "billed"].includes(e.status));
    put("missed", on(a.starts_at), a.patient_id, { doctor: a.provider_id, why: again ? "Booked or seen again" : "Not booked again", since: a.status === "left" ? "left before being seen" : "did not come" });
  }
  for (const p of db.patients) { const b = balance(p.patient_id); if (Number(b.balance) > 0) put("owed", b.owed_since ?? today, p.patient_id, { amount: Number(b.balance) }); }
  return { facts, answered, booked: db.appointments.filter((a: Row) => ["checked-in", "no-show", "left"].includes(a.status)).map((a: Row) => on(a.starts_at)) };
}

const MONTHLY = ["money", "refused", "visits", "missed"], month = (d: string) => d.slice(0, 7);
export function ownerNumbers(db: Row, today: string, left: (e: Row) => boolean, balance: (pid: string) => Row, asked: URLSearchParams | null) {
  const mine = own(db, today, left, balance), year = madeUp(today), facts = [...mine.facts, ...year.facts], age = (f: Fact) => { const d = Math.round((Date.parse(today) - Date.parse(f.day)) / 864e5); return d <= 30 ? 0 : d <= 60 ? 1 : d <= 90 ? 2 : 3; };
  if (asked) {
    const kind = asked.get("kind")!, by = (f: Fact): [number | string, number | string][] => (kind === "money" ? [[f.day, -1], [f.amount!, -1]] : kind === "refused" ? [[+(f.since === "Still refused"), -1], [f.amount!, -1]] : kind === "missed" ? [[+(f.why === "Not booked again"), -1], [f.day, -1]] : kind === "visits" ? [[f.day, -1]] : [[f.day, 1], [f.amount ?? 0, -1]]) as any;
    return facts.filter((f) => f.kind === kind && (!asked.has("month") || month(f.day) === asked.get("month")) && (!asked.has("age") || age(f) === Number(asked.get("age"))) && (["doctor", "payer", "why", "since"] as const).every((k) => !asked.has(k) || f[k] === asked.get(k)))
      .sort((a, b) => { const x = by(a), y = by(b); for (let i = 0; i < x.length; i++) if (x[i][0] !== y[i][0]) return (x[i][0] < y[i][0] ? -1 : 1) * Number(x[i][1]); return a.last_name.localeCompare(b.last_name) || a.first_name.localeCompare(b.first_name); })
      .slice(0, 200).map(({ kind: _, doctor, ...f }) => ({ ...f, doctor_name: doctor ? DOCTORS[doctor] ?? null : null }));
  }
  const [y, m] = today.split("-").map(Number), months = Array.from({ length: 13 }, (_, k) => ymd(new Date(y, m - 13 + k, 1, 12)).slice(0, 7)), groups = new Map<string, Row>(), count = (days: string[]) => days.reduce<Record<string, number>>((n, d) => (month(d) >= months[0] ? { ...n, [month(d)]: (n[month(d)] ?? 0) + 1 } : n), {});
  for (const f of facts) {
    const monthly = MONTHLY.includes(f.kind); if (monthly && month(f.day) < months[0]) continue;
    const g = { kind: f.kind, month: monthly ? month(f.day) : null, age: monthly ? null : age(f), doctor: f.doctor, payer: f.payer, why: f.why, since: f.since }, k = JSON.stringify(g), had = groups.get(k) ?? { ...g, n: 0, cents: 0 };
    had.n += 1; had.cents += Math.round((f.amount ?? 0) * 100); groups.set(k, had);
  }
  const time: Row = {};
  for (const mo of months) {
    const s = db.encounters.filter((e: Row) => e.signed_at && month(ymd(new Date(e.signed_at))) === mo), t = s.map((e: Row) => e.physician_seconds).filter((x: any) => x != null).sort((a: number, b: number) => a - b), c = db.claims.filter((x: Row) => !x.superseded_at && month(ymd(new Date(x.created_at))) === mo);
    if (s.length) time[mo] = { signed: s.length, timed: t.length, median_seconds: t.length ? (t[(t.length - 1) >> 1] + t[t.length >> 1]) / 2 : null, under_60s: t.filter((x: number) => x < 60).length, with_questions: s.filter((e: Row) => (e.uncertain_count ?? 0) > 0).length,
      claims: c.length, untouched: c.filter((x: Row) => !x.approved_by && !x.review_reasons?.length && x.clearinghouse_status !== "review").length };
  }
  return { today, months, groups: [...groups.values()].map(({ cents, ...g }) => ({ ...g, amount: cents / 100 })), of: { answered: count([...mine.answered, ...year.answered]), booked: count([...mine.booked, ...year.booked]) }, doctors: DOCTORS, time };
}
