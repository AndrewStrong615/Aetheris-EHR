// The demo's part of the patient's own page (backend/app/portal.py): it keeps who may sign in, what was released and what was answered at home. What the questions show and what an answer means is the server's own code
// (bridge.py). No message leaves the browser: the code stands on the page. The page after a visit is a made-up one for one patient, because the demo writes no take-home pages.
import { onlineHome, onlineStaff, type Tools as Online } from "./demo_online";
type Row = Record<string, any>;
type Db = { patients: Row[]; encounters: Row[]; appointments: Row[]; tasks: Row[]; scans?: Row[]; portal?: { off?: boolean; accounts: Row[]; releases: Row[]; forms: Row[]; pages: Row[]; messages?: Row[] }; claims: Row[]; payments?: Row[]; plans?: Row[]; treatments?: Row[] };
const CLINIC = { name: "Aetheris Eye Clinic (demo)", phone: "(214) 555-0100", address_line: "1 Example Street", city: "Springfield", state: "IL", zip: "62701" }, SIGNED = ["signed", "billed"], KEY = "portal-demo", FORM_DAYS = 14;
const day = (t: string | number) => new Date(t).toLocaleDateString("sv"), words = (d: string) => new Date(d + "T12:00:00").toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric" });
const contact = (x?: string | null) => { const d = (x ?? "").replace(/\D/g, "").replace(/^1(?=\d{10}$)/, ""); return x?.includes("@") ? x.trim().toLowerCase() : d.length === 10 ? d : null; };
const WORRYING = "Call the patient now: written in the check-in questions at home", AT_HOME = "Answered at home before a visit that did not take place";
/** Answers older than this were given for another visit. */
const fresh = (f?: Row) => !!f?.saved_at && Date.now() - Date.parse(f.saved_at) < (FORM_DAYS + 1) * 864e5;
const DOCTOR = "Dr. Demo Provider", DESK = "Fran Frontdesk";

/** Ben signs in and has one result and one page; Omar signs in and has nothing yet: the doctor can release something for him. */
export function seedPortal(db: Db, uid: () => string, now: string): boolean {
  if (db.portal) return false;
  const last = (pid: string) => db.encounters.filter((e) => e.patient_id === pid && SIGNED.includes(e.status) && e.date_of_service < day(now)).sort((a, b) => a.created_at.localeCompare(b.created_at)).at(-1);
  const e = last("p1"), scan = db.scans?.find((s) => s.file === "ben-oct-os-2"), on = e?.date_of_service;
  db.portal = { accounts: ["p1", "p4", "p9"].flatMap((pid) => { const c = contact(db.patients.find((p) => p.patient_id === pid)?.phone); return c ? [{ account_id: uid(), patient_id: pid, contact: c, by: DESK, invited_at: now, last_in: null, ended_at: null }] : []; }),
    releases: scan ? [{ release_id: uid(), study_id: scan.study_id, words: "There is much less fluid than at your first visit. The injections are working for you, please keep coming.", released_at: e!.created_at, by: DOCTOR }] : [], forms: [],
    pages: e ? [{ encounter_id: e.encounter_id, patient_id: "p1", on, doctor: DOCTOR, made_at: e.created_at, content: { clinic: CLINIC.name, address: "1 Example Street, Springfield, IL 62701", phone: CLINIC.phone, visit: words(on), patient: "Ben Placeholder", dob: "November 2, 1949", physician: DOCTOR, interpreter: null, glasses: null, contacts: null, schedule: null,
      corrections: [], plan: "Aflibercept left eye today. Return in 6 weeks with OCT.", newer_visit: null, medicines: [], also_named: [], more_in_plan: [], other_medicines: ["Albuterol inhaler"], done: [{ name: "Injection into the left eye", drug: "aflibercept 2 mg" }], diagnoses: ["Wet macular degeneration, left eye"], follow_up: "6 weeks", visits: [], to_book: [], orders: [] } }] : [] };
  seedMessages(db, uid, now);
  return true;
}
/** Ben asked something yesterday and was answered; Eve, who pays a bill in parts, waits for an answer about it. */
function seedMessages(db: Db, uid: () => string, now: string) {
  const at = (h: number) => new Date(Date.parse(now) - h * 36e5).toISOString(), one = (pid: string, words: string, h: number, more: Row = {}) => ({ message_id: uid(), patient_id: pid, about: "", words, eye: null, by: null, sent_at: at(h), doctors: false, settled: null, read_at: null, told_at: null, taken_back: false, unsure: false, ...more });
  db.portal!.messages = [one("p1", "Can my daughter wait with me during the injection?", 26, { settled: "answered", eye: false }), one("p1", "Yes, she can sit in the room with you. Please bring somebody who drives you home, because your eye is blurry for a few hours.", 22, { by: DESK }),
    one("p4", "May I pay the next part a week later this month?", 3, { about: "bill" })];
}
/** At check-in: what was answered at home is this visit's check-in (portal.brought). */
export function brought(db: Db, pid: string): Row | null { const f = db.portal?.forms.find((x) => x.patient_id === pid && !x.used_at && x.answers); if (!f) return null; f.used_at = new Date().toISOString(); return { ...f, good: !!f.sent_at && Date.now() - Date.parse(f.sent_at) < (FORM_DAYS + 1) * 864e5 }; }
/** A booking was cancelled or missed, and no other one is ahead: a technician hears what was answered at home for it (portal.not_come). */
export function notCome(db: Db, a: Row, uid: () => string) {
  const f = db.portal?.forms.find((x) => x.patient_id === a.patient_id && !x.used_at && x.answers);
  if (!f?.told?.length || db.appointments.some((x) => x.patient_id === a.patient_id && (x.status === "scheduled" && Date.parse(x.starts_at) > Date.now() - 36e5 || x.status === "checked-in" && day(x.starts_at) === day(Date.now()))) || db.tasks.some((x) => x.patient_id === a.patient_id && x.status === "open" && x.title === AT_HOME)) return;
  db.tasks.push({ task_id: uid(), patient_id: a.patient_id, encounter_id: null, kind: "clinical", title: AT_HOME, eye: null, role: "technician", due_on: null, status: "open", created_at: new Date().toISOString(), detail: `No visit came of it. Ask the patient and put onto the chart what is right: ${[...new Set(f.told)].join(" ")}`, urgent: false });
}

const WRONG = "Call the patient: a message on the portal was wrong", WROTE = "Call the patient now: written in a message on the portal";
type Tools = { name: string; account: (pid: string) => Row; localIso: (s: string) => string; db: () => Db; save: () => void; p: string[]; path: string; query: URLSearchParams; method: string; body: any; role: string; need: (role: string, ...may: string[]) => void; fail: (text: string, status?: number) => never; uid: () => string; engine: (name: string, data: unknown, pid: string, form?: Row) => Promise<any>; picture: (s: Row) => { id: string; eye: string; src: string } } & Pick<Online, "hours" | "doctor" | "limit" | "injected" | "desk">;
export async function portalRoutes(t: Tools): Promise<any> {
  const { p, path, method, body, role, need, fail } = t, db = t.db(), all = db.portal!, now = new Date().toISOString();
  const alive = (a?: Row) => !!a && !all.off && !a.ended_at && [db.patients.find((x) => x.patient_id === a.patient_id)].some((x) => x && [contact(x.phone), contact(x.email)].includes(a.contact));
  const talk = (all.messages ??= []), patient = (pid: string) => db.patients.find((x) => x.patient_id === pid) ?? fail("patient not found", 404), reach = (pid: string) => all.accounts.some((a) => a.patient_id === pid && alive(a));
  // the demo has no call list for the doctors: a front desk task, first in the list, as for the check-in questions
  const callFor = (d: Db, pid: string, title: string, detail: string) => d.tasks.push({ task_id: t.uid(), patient_id: pid, encounter_id: null, kind: "call", title, eye: null, role: "frontdesk", due_on: day(new Date().toISOString()), status: "open", created_at: new Date().toISOString(), detail, urgent: true });
  const may = (pid: string) => (db.scans ?? []).filter((s) => s.patient_id === pid && s.interpretation && s.read_revision && SIGNED.includes(db.encounters.find((e) => e.encounter_id === s.encounter_id)?.status ?? "signed")).sort((a, b) => b.study_at.localeCompare(a.study_at));
  const given = (s: Row) => all.releases.find((r) => r.study_id === s.study_id), onDay = (s: Row) => day(s.study_at);

  const online = { ...t, db: t.db as unknown as Online["db"], portal: () => !all.off, tell: (pid: string, said: string, id: string) => { const d = t.db();      // as _tell there: in the messages and, for want of a call list, a task
    d.portal!.messages!.push({ message_id: id, patient_id: pid, about: "", words: said, eye: true, by: null, sent_at: new Date().toISOString(), doctors: true, settled: "doctors", read_at: null, told_at: null, taken_back: false, unsure: false }); callFor(d, pid, WROTE, `\u201c${said}\u201d`); t.save(); } } satisfies Online;
  const staff = onlineStaff(online); if (staff !== undefined) return staff;
  if (path === "/clinic/portal") { need(role, "frontdesk", "technician", "provider", "admin"); if (method === "PUT") { need(role, "admin"); all.off = !body.on; t.save(); } return { on: !all.off, possible: true }; }
  // ---------- messages, seen from the clinic (backend/app/portal_messages.py)
  if (path === "/messages" || p[0] === "patients" && p[2] === "messages") {
    need(role, ...(path === "/messages" ? ["frontdesk", "biller", "admin"] : ["frontdesk", "technician", "provider", "admin", "biller"]));
    const sees = (m: Row) => role !== "biller" || m.about === "bill", shown = (m: Row) => ({ id: m.message_id, theirs: !m.by, by: m.by, about: m.about, words: m.words, at: m.sent_at, eye: m.eye, settled: m.settled, doctors: !m.by && m.doctors, read_at: m.read_at, told_at: m.told_at, taken_back: m.taken_back });
    const waits = (m: Row) => !m.by && !m.settled, unread = (m: Row) => m.by && !m.read_at && !m.told_at && !m.taken_back;
    if (path === "/messages") return [...new Set(talk.filter((m) => sees(m) && (waits(m) || unread(m))).map((m) => `${m.patient_id} ${m.about}`))].flatMap((k) => {
      const [pid, about] = k.split(" "), of = talk.filter((m) => m.patient_id === pid && m.about === about), w = of.filter(waits), all3 = of.filter(unread), u = w.length || all3.some((m) => !reach(pid) || Date.now() - Date.parse(m.sent_at) > 2 * 864e5) ? all3 : [], x = patient(pid), at = (w[0] ?? u[0])?.sent_at;
      return at ? [{ patient_id: pid, about, first_name: x.first_name, last_name: x.last_name, dob: x.dob, phone: x.phone, language: x.language, needs_interpreter: x.needs_interpreter, waits: w.map(shown), unread: u.map(shown), before: of.filter((m) => !w.includes(m) && !u.includes(m)).slice(-3).map(shown), seen: of.at(-1)!.message_id, reach: reach(pid), at, late: Date.now() - Date.parse(at) > 864e5, unsure: w.some((m) => m.unsure && m.eye === null) }] : [];
    }).sort((a, b) => Number(b.unsure) - Number(a.unsure) || a.at.localeCompare(b.at));
    patient(p[1]);
    const of = (about: string) => talk.filter((m) => m.patient_id === p[1] && m.about === about), all2 = () => ({ messages: talk.filter((m) => m.patient_id === p[1] && sees(m)).map(shown), reach: reach(p[1]) });
    if (method === "GET") return all2();
    if (role === "biller" && (p[4] ? talk.find((m) => m.message_id === p[3])?.about : body.about) !== "bill") fail("The billing answers what is about a bill.", 403);
    if (p[4] === "take-back") {
      const m = talk.find((x) => x.message_id === p[3] && x.patient_id === p[1] && x.by && !x.taken_back) ?? fail("This message is not there any more.", 409), heard = !!(m.read_at || m.told_at);
      m.taken_back = true; of(m.about).forEach((x) => { if (x.settled_with === m.message_id) x.settled = x.settled_with = null; });
      if (heard) callFor(db, p[1], WRONG, `\u201c${m.words}\u201d was ${m.read_at ? "read" : "told"} before it was taken back`);
      t.save(); return { ...all2(), was_read: heard };
    }
    if (talk.some((m) => m.message_id === body.message_id)) return all2();
    if (!p[3] && !reach(p[1])) fail("This patient cannot read an answer on the portal any more. Please call.", 409);
    if ((of(body.about ?? "").at(-1)?.message_id ?? null) !== (body.seen ?? null)) fail("Something was written here meanwhile. Nothing was sent: read it first.", 409);
    const open = of(body.about ?? "").filter((m) => waits(m) || body.how === "told" && unread(m));
    if (p[3] === "over" && !open.length) fail("A colleague has dealt with this already.", 409);
    if (body.how === "doctors") fail("Calls for the doctors are not part of this demo.", 409);
    open.forEach((m) => { if (m.by) m.told_at = now; else { m.settled = body.how ?? "answered"; if (!body.how) m.settled_with = body.message_id; } });
    if (!p[3]) talk.push({ message_id: body.message_id, patient_id: p[1], about: body.about ?? "", words: body.words.trim(), eye: null, by: t.name, sent_at: now, doctors: false, settled: null, read_at: null, told_at: null, taken_back: false, unsure: false });
    t.save(); return all2();
  }
  if (p[0] === "patients") {
    need(role, "frontdesk", "technician", "provider", "admin");
    const who = db.patients.find((x) => x.patient_id === p[1]) ?? fail("patient not found", 404), to = { ...(contact(who.phone) && { phone: contact(who.phone)! }), ...(contact(who.email) && { email: contact(who.email)! }) } as Record<string, string>;
    const refused = new Date(who.dob + "T12:00:00").setFullYear(new Date(who.dob + "T12:00:00").getFullYear() + 18) > Date.now() ? "Only for patients of 18 or older: a parent's own access is not built yet." : !Object.keys(to).length ? "No mobile number with area code and no e-mail address on the chart. Add one under Edit details." : null;
    if (method === "POST") {
      if (p[3] === "end") all.accounts.forEach((a) => { if (a.patient_id === p[1]) a.ended_at ??= now; });
      else if (p[3] === "hide" || p[3] === "release") {
        need(role, "provider");
        const ids: string[] = p[3] === "hide" ? [body.study_id] : body.studies.map((x: Row) => x.study_id);
        const knew: Row[] = p[3] === "hide" ? [body] : body.studies;
        if (p[3] === "hide" && !all.releases.some((r) => r.study_id === body.study_id && r.release_id === body.release_id)) fail("This was hidden or released anew meanwhile. Look at it again.", 409);
        if (ids.some((i) => !may(p[1]).some((s) => s.study_id === i)) || knew.some((x) => (all.releases.find((r) => r.study_id === x.study_id)?.release_id ?? null) !== (x.release_id ?? null))) fail("One of these scans has changed meanwhile. Look at them again.", 409);
        all.releases = all.releases.filter((r) => !ids.includes(r.study_id));
        if (p[3] === "release") all.releases.push(...ids.map((study_id) => ({ release_id: t.uid(), study_id, words: body.words?.trim() || null, released_at: now, by: DOCTOR })));
      } else {
        if (refused) fail(refused, 409);
        if (to[body.to] !== body.contact) fail("The chart has another number or address by now. Look at it again.", 409);
        if (all.accounts.some((a) => a.patient_id !== p[1] && a.contact === body.contact && alive(a) && db.patients.find((x) => x.patient_id === a.patient_id)?.dob === who.dob)) fail("Another patient with this birthday signs in with the same number or address. Each of them needs an own one.", 409);
        all.accounts.forEach((a) => { if (a.patient_id === p[1]) a.ended_at ??= now; }); all.accounts.push({ account_id: t.uid(), patient_id: p[1], contact: body.contact, by: DESK, invited_at: now, last_in: null, ended_at: null });
      }
      t.save();
    }
    const a = all.accounts.filter((x) => x.patient_id === p[1]).at(-1), f = all.forms.find((x) => x.patient_id === p[1] && !x.used_at && x.answers);
    return { on: !all.off, refused, to, account: a ? { contact: a.contact, by: a.by, invited_at: a.invited_at, last_in: a.last_in, alive: alive(a), ended: !!a.ended_at && Object.values(to).includes(a.contact), often: false } : null, form: f ? { saved_on: day(f.saved_at), sent_on: f.sent_at ? day(f.sent_at) : null } : null,
      results: !all.off && role === "provider" ? may(p[1]).map((s) => ({ study_id: s.study_id, kind: s.kind, eye: s.eye, image_revision: 1, release_id: given(s)?.release_id ?? null, interpretation: s.interpretation, taken_on: onDay(s), words: given(s)?.words ?? null, released_on: given(s) ? day(given(s)!.released_at) : null, released_by: given(s)?.by ?? null, released: !!given(s) })) : null };
  }

  // ---------- the patient
  const enter = (a: Row) => { a.last_in = now; sessionStorage.setItem(KEY, a.account_id); t.save(); return { ok: true }; };
  if (p[1] === "ask") { const a = all.accounts.find((x) => alive(x) && x.contact === contact(body.contact) && db.patients.find((y) => y.patient_id === x.patient_id)!.dob === body.dob); return a ? { token: a.account_id, hint: "123456" } : { token: "none" }; }
  if (p[1] === "enter") { const a = all.accounts.find((x) => x.account_id === body.token && alive(x)); return a && body.code === "123456" ? enter(a) : fail("That code is not right. Please look again.", 403); }
  if (p[1] === "as") { const a = all.accounts.find((x) => x.patient_id === body.patient_id && alive(x)); return a ? enter(a) : fail("Please sign in again.", 401); }
  if (p[1] === "leave") { sessionStorage.removeItem(KEY); return { ok: true }; }
  const me = all.accounts.find((a) => a.account_id === sessionStorage.getItem(KEY) && alive(a)) ?? fail("Please sign in again.", 401), pid: string = me.patient_id, form = (d: Db) => d.portal!.forms.find((x) => x.patient_id === pid && !x.used_at);
  const ahead = db.appointments.filter((a) => a.patient_id === pid && a.status === "scheduled" && day(a.starts_at) >= day(now)).sort((a, b) => a.starts_at.localeCompare(b.starts_at)), asks = ahead.some((a) => Date.parse(a.starts_at) - Date.now() <= FORM_DAYS * 864e5);
  if (p[1] === "me") return { first_name: db.patients.find((x) => x.patient_id === pid)!.first_name, today: day(now), clinic: CLINIC, visits: ahead.map((a) => ({ id: a.appointment_id, at: a.starts_at, on: day(a.starts_at), time: new Date(a.starts_at).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }), doctor: DOCTOR })),
    pages: all.pages.filter((x) => x.patient_id === pid).map(({ encounter_id, on, doctor }) => ({ encounter_id, on, doctor })), form: asks ? { begun: fresh(form(db)), sent_on: fresh(form(db)) && form(db)!.sent_at ? day(form(db)!.sent_at) : null } : null,
    results: may(pid).filter(given).map((s) => ({ study_id: s.study_id, kind: s.kind, eye: s.eye, taken_on: onDay(s), interpretation: s.interpretation, words: given(s)!.words, released_on: day(given(s)!.released_at), by: DOCTOR, pictures: [t.picture(s)] })) };
  const booking = await onlineHome(online, pid); if (booking !== undefined) return booking;
  if (p[1] === "summaries") { const s = all.pages.find((x) => x.encounter_id === p[2] && x.patient_id === pid) ?? fail("This page is not here.", 404); return { content: s.content, handed_on: day(s.made_at), out_of_date: false, newer_visit: null }; }
  if (p[1] === "messages") {
    const mine = () => t.db().portal!.messages!.filter((m) => m.patient_id === pid && !m.taken_back), out2 = () => ({ messages: mine().map((m) => ({ id: m.message_id, mine: !m.by, by: m.by, words: m.words, bill: m.about === "bill", doctors: !m.by && m.doctors, new: !!m.by && !m.read_at, on: day(m.sent_at), time: new Date(m.sent_at).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }) })) });
    const callThem = (d: Db, words: string) => callFor(d, pid, WROTE, `\u201c${words}\u201d`);
    if (p[2] === "read") { mine().forEach((m) => { if (m.by && body.message_ids.includes(m.message_id)) m.read_at ??= now; }); t.save(); return { ok: true }; }
    if (p[2] === "eye") {
      const m = mine().find((x) => x.message_id === body.message_id && !x.by) ?? fail("This message is not here any more. Please call us.", 404);
      const first = body.worse && !m.eye; if (!m.eye) m.eye = body.worse;
      if (first) { m.doctors = true; m.settled ??= "doctors"; callThem(db, m.words); }
      t.save(); return { call: m.eye ? "now" : "", ask: false, ...out2() };
    }
    if (method === "POST") {
      const u = await t.engine("portal-message", { words: body.words, about: body.about ?? "", asked: !!talk.filter((m) => m.patient_id === pid && m.about === (body.about ?? "") && m.by && !m.taken_back).at(-1)?.words.includes("?"), today: day(now), treated: (db.treatments ?? []).filter((x) => x.patient_id === pid && !x.removed_at && x.done_on <= day(now)).map((x) => x.done_on) }, pid), d = t.db(), had = d.portal!.messages!.find((m) => m.message_id === body.message_id);
      if (!had) {
        d.portal!.messages!.push({ message_id: body.message_id, patient_id: pid, about: body.about ?? "", words: u.words, eye: null, by: null, sent_at: new Date().toISOString(), doctors: u.why.length > 0, settled: u.why.length ? "doctors" : u.thanks ? "nothing" : null, read_at: null, told_at: null, taken_back: false, unsure: u.ask });
        if (u.why.length) callThem(d, u.words);
        t.save();
      }
      return { call: u.call, ask: u.ask && had?.eye == null, ...out2() };
    }
    return out2();
  }
  if (p[1] === "bill") {
    const a = t.account(pid), iso = t.localIso, money = (x: unknown) => Number(x ?? 0).toFixed(2), who = db.patients.find((x) => x.patient_id === pid)!;
    const visits = db.encounters.filter((e) => e.patient_id === pid).flatMap((e) => {
      const live = db.claims.find((c) => c.encounter_id === e.encounter_id && !c.superseded_at), v = a.visits.find((x: Row) => x.encounter_id === e.encounter_id), c = v && db.claims.find((x) => x.claim_id === v.claim_id)!;
      return live || v ? [{ encounter_id: e.encounter_id, day: e.date_of_service, status: live?.clearinghouse_status ?? null, closed: !!live?.closed_at, counts: !!v, self_pay: !!v?.self_pay, charged: c ? money(c.total_charges) : null, insurance: c && !v.self_pay ? money(c.paid_amount) : null, second: null, by_hand: false, share: money(v?.share), written_off: money(v?.written_off), waiting: false, changed: iso(v?.posted_at ?? live?.created_at ?? e.created_at) }] : [];
    });
    const payments = a.payments.filter((y: Row) => y.method !== "writeoff" && !y.for_order).map((y: Row) => ({ payment_id: y.payment_id, kind: y.kind, amount: money(y.amount), method: y.method, at: iso(y.taken_at), voids: y.voids ?? null, joins: [] })).sort((x: Row, y: Row) => x.at.localeCompare(y.at));
    return t.engine("portal-bill", { balance: a.balance, today: day(now), facts: { first_name: who.first_name, last_name: who.last_name, dob: who.dob, visits, payments, plans: (db.plans ?? []).filter((x) => x.patient_id === pid && !x.ended_at).map((x) => ({ ...x, agreed_at: iso(x.agreed_at) })) } }, pid);
  }
  if (p[1] !== "form") return fail("not found", 404);
  const f = form(db);
  // only the page that opened the questions last may write: an old tab would put back what was answered since somewhere else
  const mine = (x?: Row) => { if (!x) fail("You are checked in already. Please tell us at the clinic.", 409); if (x!.pen !== t.query.get("pen")) fail("These questions were opened again somewhere else. Please go on there, or sign out and in again here.", 409); return x!; };
  if (p[2] === "send") {
    const x = mine(f);
    if (!x.answers || !fresh(x)) fail("Nothing has been answered yet.", 409);
    x.sent_at = now; t.save(); return { urgent: !!x.urgent };
  }
  if (method === "PUT") {
    mine(f);
    const { strong, ...r } = await t.engine("portal-answers", { ...body, reason: "" }, pid, f), d = t.db(), at = mine(form(d));      // the note maker took its time: looked up anew
    if (JSON.stringify(r.answers) !== JSON.stringify(at.answers)) at.sent_at = null;
    Object.assign(at, { ...r, urgent: strong.length > 0, saved_at: now });
    const said = d.tasks.filter((x) => x.patient_id === pid && x.title === WORRYING && (x.status === "open" || x.created_at >= at.begun_at)).sort((a, b) => Number(b.status === "open") - Number(a.status === "open") || b.created_at.localeCompare(a.created_at))[0];
    const had: string[] = said?.detail?.split("\n") ?? [], more = (strong as string[]).map((w) => `\u201c${w}\u201d`).filter((w) => !had.includes(w));
    if (more.length && said?.status === "open") said.detail = [...had.filter((w) => !more.some((n) => n.startsWith(w.slice(0, -1)))), ...more].join("\n");
    else if (more.length) d.tasks.push({ task_id: t.uid(), patient_id: pid, encounter_id: null, kind: "call", title: WORRYING, eye: null, role: "frontdesk", due_on: day(now), status: "open", created_at: now, detail: more.join("\n"), urgent: true });
    t.save(); return { urgent: strong.length > 0 };
  }
  if (!asks) fail("There is nothing to answer right now.", 409);
  const stale = f?.answers && !fresh(f), { shown, ...known } = await t.engine("tablet-known", { t: { answers: f?.answers ?? null, shown: f?.shown ?? null, encounter_id: null } }, pid, f), d = t.db(), at = form(d), pen = t.uid();
  if (stale) Object.assign(known, { mine: false, answers: { ...f!.answers, insurance: null, history: { ...f!.answers.history, health: f!.answers.history.health.filter((k: string) => k !== "pregnant") } } });      // of weeks ago: asked once more
  if (at) Object.assign(at, { shown, pen, sent_at: stale ? null : at.sent_at }); else d.portal!.forms.push({ form_id: t.uid(), patient_id: pid, shown, pen, answers: null, contact: [], contact_state: null, urgent: null, begun_at: now, saved_at: null, sent_at: null, used_at: null });
  t.save(); return { ...known, pen };
}
