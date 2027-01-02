// "How was your visit?" and notices in the public demo (the real ones: backend/app/feedback.py). What an answer means, and who has to hear of it, is the server's own code (bridge.py: _feedback). No text leaves the browser:
// the link stands on the patient's page under "Text messages". Three invented patients were here in the last days; most of the numbers in the report were made up for that page alone, which says so.
import { cannot, phoneOf } from "./demo_reminders";
import { text } from "./texts";
type Row = Record<string, any>;
type Survey = { survey_id: string; patient_id: string; encounter_id: string; asked_at: string; answered_at: string | null; rating: number | null; worse: boolean | null; words: string | null; answers: number; waits: boolean };
export type DemoFeedback = { off?: boolean; silent?: boolean; surveys: Survey[]; notices: Row[]; offers: Record<string, string> };
type Db = { patients: Row[]; encounters: Row[]; appointments: Row[]; tasks: Row[]; treatments?: Row[]; texts?: Row[]; no_texts?: Record<string, string>; feedback?: DemoFeedback };
export const CLINIC = { name: "Aetheris Eye Clinic (demo)", phone: "(214) 555-0100" };
const DAY = 864e5, SIGNED = ["signed", "billed"], DOCTOR = "Dr. Demo Provider", day = (x: string | number) => new Date(x).toLocaleDateString("en-CA"), iso = (t: number) => new Date(t).toISOString();
const wordsOf = (d: string) => new Date(d + "T12:00:00").toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric" });
export const keyOf = (s: Survey) => `demo-${s.survey_id}`;

const HERE: [string, string, string, string, string, Row][] = [
  ["b90", "Opal", "Fauxley", "1971-04-08", "F", { rating: 2, words: "I waited almost an hour and nobody told me why. The doctor was very kind.", waits: true }],
  ["b91", "Rudy", "Pretendsson", "1959-09-30", "M", { rating: 5, words: "Everybody was so friendly, thank you!" }],
  ["b92", "Sela", "Mockwell", "1980-12-15", "F", {}]];
export function seedFeedback(db: Db, uid: () => string, add: (p: any) => void): boolean {
  if (db.feedback) return false;
  db.feedback = { surveys: [], notices: [], offers: {} }; db.texts ??= [];
  let back = 1;
  for (const [id, first, last, dob, sex, said] of HERE) {
    while ([0, 6].includes(new Date(Date.now() - back * DAY).getDay())) back++;      // a day the clinic was open
    if (!db.patients.some((p) => p.patient_id === id)) add({ id, first, last, dob, sex, history: [{ days: back, reason: "eye exam", secs: 41, codes: [["Z01.00", "Eye exam without abnormal findings", "NA"]],
      findings: { va_cc_od: "20/20", va_cc_os: "20/20", iop_od: 15, iop_os: 14, cornea_od: "clear", cornea_os: "clear", macula_od: "flat", macula_os: "flat", assessment_text: "Healthy eyes", plan_text: "Return in 12 months" } }] });
    const e = db.encounters.find((x) => x.patient_id === id && SIGNED.includes(x.status))!, p = db.patients.find((x) => x.patient_id === id)!, asked = Math.min(Date.now() - 36e5, Date.parse(e.created_at) + DAY);
    const s: Survey = { survey_id: uid(), patient_id: id, encounter_id: e.encounter_id, asked_at: iso(asked), answered_at: "rating" in said ? iso(asked + 30 * 6e4) : null, rating: null, worse: null, words: null, answers: "rating" in said ? 1 : 0, waits: false, ...said };
    db.feedback.surveys.push(s); db.texts.push({ text_id: uid(), patient_id: id, appointment_id: null, way: "out", body: text("survey", CLINIC, { first: p.first_name, when: wordsOf(e.date_of_service), link: "(link)" }), at: s.asked_at, state: "sent", sentence: "survey" });
    back++;
  }
  return true;
}
/** For the box "Text messages": who signed for offers, and the link of a question that is still open. */
export const feedbackOf = (db: Db, pid: string) => { const s = db.feedback!.surveys.findLast((x) => x.patient_id === pid && Date.now() - Date.parse(x.asked_at) < 14 * DAY); return { offers: db.feedback!.offers[pid] ?? null, survey: s ? `/feedback#${keyOf(s)}` : null }; };

const MADE: { asked: number; n: Record<number, number>; rows: [string, string, number, number, string][] } = { asked: 212, n: { 5: 61, 4: 24, 3: 8, 2: 4, 1: 1 }, rows: [
  ["Alma", "Trialman", 9, 4, "Good exam, but the parking lot was full."], ["Basil", "Nonsuch", 13, 5, "The technician explained every test."], ["Edda", "Faketon", 21, 3, "My new glasses took three weeks."], ["Nils", "Modelli", 34, 1, "I was billed twice for the same visit."], ["Yara", "Dummond", 47, 5, "No wait at all, and the drops did not sting."]] };
type Tools = { db: () => Db; save: () => void; p: string[]; path: string; query: URLSearchParams; method: string; body: any; role: string; name: string; need: (role: string, ...may: string[]) => void; fail: (m: string, s?: number, d?: unknown) => never; uid: () => string; texts: (pid: string) => Row; engine: (name: string, data: unknown, pid: string) => Promise<any> };
export const mine = (p: string[], path: string) => p[0] === "feedback" || p[0] === "surveys" || p[0] === "notices" || path === "/clinic/surveys" || path === "/reports/feedback" || (p[0] === "patients" && p[2] === "offers");

export async function feedbackRoutes(t: Tools): Promise<unknown> {
  const { p, path, method, body, role, fail, need } = t, f = t.db().feedback!, iAm = (id: string) => t.db().patients.find((x) => x.patient_id === id) ?? fail("patient not found", 404), visit = (s: Survey) => t.db().encounters.find((e) => e.encounter_id === s.encounter_id)!;
  if (p[0] === "feedback") {
    const find = () => t.db().feedback!.surveys.find((s) => keyOf(s) === body.key && Date.now() - Date.parse(s.asked_at) < 14 * DAY) ?? fail("This link is not in use any more. Please call the clinic.", 404), s = find();
    const shown = (x: Survey, more: Row = {}) => ({ clinic: CLINIC.name, phone: CLINIC.phone, day: wordsOf(visit(x).date_of_service), answered: !!x.answered_at, review: !t.db().feedback!.silent, ...more });
    if (p[1] === "open") return shown(s);
    if (body.rating == null && body.worse == null && !body.words?.trim()) fail("nothing was answered", 422);
    const told = !!s.worse && t.db().tasks.some((x) => x.patient_id === s.patient_id && x.title === CALL && x.status === "open");
    const x = await t.engine("feedback", { ask: "answer", s: { ...s, call_id: t.db().tasks.some((x) => x.patient_id === s.patient_id && x.title === CALL) ? "told" : null }, told, rating: body.rating ?? null, worse: body.worse ?? null, words: body.words ?? null, today: day(Date.now()), treated: (t.db().treatments ?? []).filter((r) => r.patient_id === s.patient_id && !r.removed_at && r.done_on <= day(Date.now())).map((r) => r.done_on) }, s.patient_id);
    const now = find();      // the note maker took its time: looked up anew
    if (!x.same) {
      Object.assign(now, { answered_at: iso(Date.now()), answers: now.answers + 1, rating: body.rating ?? now.rating, worse: body.worse == null && now.worse == null ? null : !!(body.worse || now.worse), words: [now.words, x.new_words].filter(Boolean).join("\n\n") || null, waits: now.waits || x.read });
      if (x.why.length) t.db().tasks.push({ task_id: t.uid(), patient_id: s.patient_id, encounter_id: null, kind: "call", title: CALL, eye: null, role: "frontdesk", due_on: day(Date.now()), status: "open", created_at: iso(Date.now()), detail: [x.why.join("; "), x.new_words && `“${x.new_words}”`].filter(Boolean).join("\n"), urgent: true });
      t.save();
    }
    return shown(now, { urgent: x.urgent });
  }
  const row = (s: Survey) => { const q = iAm(s.patient_id); return { ...s, doctors: false, sent_to: "", other_phone: false, date_of_service: visit(s).date_of_service, provider: DOCTOR, first_name: q.first_name, last_name: q.last_name, dob: q.dob, phone: q.phone, language: q.language ?? null, needs_interpreter: q.needs_interpreter ?? null }; };
  if (p[0] === "surveys") {
    need(role, "frontdesk", "admin"); if (!p[1]) return f.surveys.filter((s) => s.waits).map(row);
    const s = f.surveys.find((x) => x.survey_id === p[1]) ?? fail("answer not found", 404);
    if (!s.waits) fail("somebody has dealt with this answer already", 409); if (s.answers !== body.answers) fail("the patient has written more meanwhile: read it first", 409);
    if (p[2] === "doctors") fail("Calls for the doctors are not part of this demo.", 409);
    s.waits = false; t.save(); return { ok: true };
  }
  if (p[2] === "offers") {
    need(role, "frontdesk", "admin"); const q = iAm(p[1]); if (body.on && !phoneOf(q)) fail("no number that can get a text is on file", 409);
    if (body.on) f.offers[p[1]] ??= iso(Date.now()); else delete f.offers[p[1]];
    t.save(); return { ...t.texts(p[1]), ...feedbackOf(t.db(), p[1]) };
  }
  need(role, "admin");
  if (path === "/clinic/surveys") {
    if (method === "PUT") { f.off = !body.on; f.silent = !body.reviews; t.save(); }
    return { on: !f.off, reviews: !f.silent, possible: true, phone: true, example: text("survey", CLINIC, { first: "Nora", when: wordsOf(day(Date.now() - DAY)), link: "(link)" }) };
  }
  if (path === "/reports/feedback") {
    const own = f.surveys.filter((s) => s.answered_at).sort((a, b) => b.answered_at!.localeCompare(a.answered_at!)), rated = own.filter((s) => s.rating), n = [5, 4, 3, 2, 1].map((rating) => ({ rating, n: MADE.n[rating] + rated.filter((s) => s.rating === rating).length })), all = n.reduce((k, x) => k + x.n, 0);
    const made = MADE.rows.map(([first_name, last_name, ago, rating, words], k) => ({ survey_id: `made ${k}`, patient_id: null, first_name, last_name, date_of_service: day(Date.now() - ago * DAY), rating, worse: null, words, answered_at: iso(Date.now() - ago * DAY) }));
    return { on: !f.off, asked: MADE.asked + f.surveys.length, answered: all + own.length - rated.length, rated: all, average: Math.round((10 * n.reduce((k, x) => k + x.n * x.rating, 0)) / all) / 10, waits: f.surveys.filter((s) => s.waits).length, spread: n, rows: [...own.map(row), ...made] };
  }
  // notices: here they stand at once on every page of those who get one
  const reach = (kind: string, who: string) => {
    const db = t.db(), get = new Map<string, Row>(), no: Record<string, number> = {}, why = (w: string) => { no[w] = (no[w] ?? 0) + 1; }, year = day(Date.now() - 365 * DAY), far = day(Date.now() - 1095 * DAY);
    for (const q of db.patients) {
      const mineAll = db.encounters.filter((e) => e.patient_id === q.patient_id), last = mineAll.filter((e) => SIGNED.includes(e.status)).map((e) => e.date_of_service).sort().at(-1);
      if (!last || last <= far || (who === "away" && (last >= year || mineAll.some((e) => ["queued", "in-progress"].includes(e.status)) || db.appointments.some((a) => a.patient_id === q.patient_id && a.status === "scheduled" && Date.parse(a.starts_at) > Date.now())))) continue;
      const c = cannot(db as any, q) ?? (kind === "offer" && !f.offers[q.patient_id] ? "has not signed for offers by text" : null), ph = phoneOf(q)!;
      if (c) why(c.startsWith("speaks ") ? "speaks another language, the texts are in English" : c); else if (get.has(ph)) why("on the same phone as somebody who gets it"); else get.set(ph, q);
    }
    return { get, no };
  };
  if (p[1] === "reach") { const r = reach(t.query.get("kind")!, t.query.get("who")!); return { get: r.get.size, cannot: Object.entries(r.no).map(([w, n]) => ({ why: w, n })).sort((a, b) => b.n - a.n || a.why.localeCompare(b.why)) }; }
  if (p[2] === "stop") fail("this notice is not going out any more", 409);
  if (method === "POST") {
    if (f.notices.some((x) => x.notice_id === body.notice_id)) return f.notices.find((x) => x.notice_id === body.notice_id);
    if (!body.unpaid) fail("If a company pays for a message, each patient has to sign an authorization first. Such a message is not sent from here.", 409);
    const look: string[] = [...await t.engine("feedback", { ask: "look", kind: body.kind, words: body.words }, t.db().patients[0].patient_id)], db = t.db(), { get } = reach(body.kind, body.who), now = iso(Date.now());
    if (!get.size) fail("Nobody of this group can get it.", 409); if (get.size !== body.planned) fail(`By now it would go to ${get.size} patients, not to ${body.planned}. Nothing was sent: look again.`, 409);
    if (db.patients.some((q) => body.words.toLowerCase().includes(`${q.first_name} ${q.last_name}`.toLowerCase()))) look.push("It holds the name of a patient.");
    if (db.feedback!.notices.some((x) => Date.now() - Date.parse(x.made_at) < 7 * DAY)) look.push("The last notice went out less than a week ago. Too many, and patients write STOP, which ends their reminders, too.");
    if (look.length && !body.sure) fail("Please read it once more. Nothing was sent yet.", 409, { message: "Please read it once more. Nothing was sent yet.", look });
    const x = { notice_id: body.notice_id, kind: body.kind, who: body.who, words: body.words.trim(), planned: get.size, state: "done", made_at: now, by: t.name, doctor: body.who === "doctor" ? DOCTOR : null, sent: get.size, failed: 0 }, said = /[.!?]$/.test(x.words) ? x.words : x.words + ".";
    db.feedback!.notices.unshift(x); for (const q of get.values()) (db.texts ??= []).push({ text_id: t.uid(), patient_id: q.patient_id, appointment_id: null, way: "out", body: text("notice", CLINIC, { words: said }), at: now, state: "sent", sentence: "notice" });
    t.save(); return x;
  }
  return { possible: true, phone: true, clinic: CLINIC, rows: f.notices, doctors: [{ user_id: "u-provider", full_name: DOCTOR }] };
}
const CALL = "Call the patient now: answered after the visit that something is wrong";
