// Texts before a visit in the public demo (the real ones: backend/app/reminders.py). There is no worker here, so the reminders of a day are written when the demo is opened. What an answer means
// is lib/texts.ts, which a test compares with the server. Simpler than there: every made-up patient has a number of their own, and patients' calls to the doctor are not in the demo.
import { heard, read, text, when } from "@/lib/texts";
import { TROUBLE, kindOf } from "@/lib/visitTypes";

type Row = Record<string, any>;
type Db = { patients: Row[]; appointments: Row[]; treatments?: Row[]; texts?: Row[]; no_texts?: Record<string, string>; feedback?: { offers: Record<string, string> }; texts_off?: boolean; texts_day?: string };
type Help = { uid: () => string; provider: string; doctor: string; cancel: (a: Row) => void };
const CLINIC = { name: "Aetheris Eye Clinic (demo)", phone: "(214) 555-0100" }, HOUR = 36e5;
const day = (x: string | number | Date) => new Date(x).toLocaleDateString("en-CA");
const away = (a: Row) => Math.round((Date.parse(day(a.starts_at)) - Date.parse(day(Date.now()))) / 864e5);
export const phoneOf = (p: Row) => { const d = (p.phone ?? "").replace(/\D/g, ""); return d.length === 10 ? d : null; };
export const cannot = (db: Db, p: Row) => { const stop = db.no_texts?.[p.patient_id], sign = p.language === "American Sign Language"; return !p.phone ? "no phone number on file" : !phoneOf(p) ? "no number that can get a text" : stop ? (stop === "wrong" ? "that number is somebody else's" : "does not want texts")
  : p.language && p.language !== "English" && !sign ? `speaks ${p.language}, the texts are in English` : p.needs_interpreter && !sign ? "needs an interpreter" : null; };
/** what they know about this booking: the newest texts, as long as they name its time of now */
const about = (db: Db, a: Row) => { const t = db.texts!.filter((t) => t.step && t.appointment_id === a.appointment_id), i = t.findLastIndex((t) => t.told_at !== a.starts_at); return t.slice(i + 1); };
const add = (db: Db, h: Help, a: Row, way: string, body: string, more: Row = {}) => { const t = { text_id: h.uid(), patient_id: a.patient_id, appointment_id: a.appointment_id ?? null, told_at: a.starts_at ?? null, way, body, at: new Date().toISOString(), state: way === "in" ? "done" : "sent", ...more }; db.texts!.push(t); return t; };

/** The reminders of today, once a day. The very first time some of the made-up patients have answered already. */
export function remind(db: Db, h: Help): boolean {
  if (db.texts_off || db.texts_day === day(Date.now())) return false;
  const first = !db.texts; db.texts ??= []; db.texts_day = day(Date.now());
  const next = () => db.appointments.filter((a) => a.status === "scheduled" && away(a) > 0 && away(a) <= 3).sort((a, b) => a.starts_at.localeCompare(b.starts_at));
  if (first && next().length) {      // somebody who cancelled: the time at eleven that is offered to who waits is hers
    const d = new Date(next()[0].starts_at), at = new Date(d.getFullYear(), d.getMonth(), d.getDate(), 11).toISOString();
    db.patients.push({ patient_id: "b99", first_name: "Kira", last_name: "Madeupski", dob: "1967-03-12", sex: "F", language: null, needs_interpreter: null, phone: "214-555-0299", insurance_payer_id: "DEMO-PAYER", insurance_member_id: "M-200-Kira", created_at: new Date().toISOString() });
    db.appointments.push({ appointment_id: h.uid(), patient_id: "b99", provider_id: h.provider, starts_at: at, reason: "dry eye follow-up", visit_type: "follow-up", minutes: 20, status: "scheduled", encounter_id: null });
  }
  for (const a of next()) { const p = db.patients.find((x) => x.patient_id === a.patient_id)!, had = about(db, a); if (a.confirmed_at || cannot(db, p) || (had.length && (away(a) !== 1 || had.length > 1 || day(had[0].at) === day(Date.now())))) continue;
    add(db, h, a, "out", text("reminder", CLINIC, { first: p.first_name, when: when(a.starts_at, h.doctor) }), { step: had.length + 1 }); }
  if (first) for (const [last, said] of [["Notional", "Yes"], ["Pretendham", "YES, thank you"], ["Storybrook", "👍"], ["Madeupski", "No"], ["Imaginova", "Can I come at 4 instead?"]]) { const p = db.patients.find((x) => x.last_name === last); if (p && db.texts.some((t) => t.patient_id === p.patient_id)) hear(db, h, p, said); }
  return true;
}
const ASKED = /\?|\b(?:reply (?:yes|no|if|with|to)|yes or no|answer)\b/i;
/** An answer: a clear YES or NO to the newest reminder does something while that reminder is still true; everything else is for a person. The same rules as `incoming` on the server. */
function hear(db: Db, h: Help, p: Row, said: string) {
  const mine = db.texts!.filter((t) => t.patient_id === p.patient_id), ours = mine.filter((t) => t.way === "out").reverse(), last = ours[0], told = ours.filter((t) => t.step), t = told[0] as Row | undefined, now = Date.now(), before = db.no_texts?.[p.patient_id];
  const of = (x: Row) => db.appointments.find((a) => a.appointment_id === x.appointment_id)!, off = (x: Row) => of(x).status === "cancelled", sure = (x: Row) => !!of(x).confirmed_at, stands = (x: Row) => of(x).status === "scheduled" && of(x).starts_at === x.told_at;
  const ahead = told.filter((x, i) => Date.parse(x.told_at) > now && told.findIndex((y) => y.appointment_id === x.appointment_id) === i), others = ahead.filter((x) => x !== t && !off(x)), unread = mine.some((x) => x.state === "open");
  const kind = read(said, last.body), ok = kind === "thanks" || (kind === "yes" && heard(said)), a = t && of(t), other = ["survey", "notice"].includes(last.sentence), lately = ours.filter((x) => ["survey", "notice"].includes(x.sentence) && now - Date.parse(x.at) < 72 * HOUR), beside = other || (!!lately.length && (kind === "no" || lately.some((x) => x.sentence === "notice" && ASKED.test(x.body)))); let result = "desk", why: string | null = null;      // beside: a text of ours that was not about a visit (lib/demo_feedback.ts) may be what they answer
  const ask = (a: Row) => { const day1 = db.appointments.some((x) => x !== a && x.patient_id === p.patient_id && x.status === "scheduled" && day(x.starts_at) === day(a.starts_at)), done = (db.treatments ?? []).some((x) => x.patient_id === p.patient_id && !x.removed_at && now - Date.parse(x.done_on) < 14 * 24 * HOUR);
    return day1 ? "has two visits that day" : Date.parse(a.starts_at) < now + 2 * HOUR ? "the visit begins soon" : a.visit_type === "post-op" || kindOf(a.reason) === "post-op" ? "this visit belongs to an operation" : TROUBLE.test(a.reason ?? "") ? "look at why they come before you cancel" : done ? "treated lately: ask whether the visit can wait" : null; };
  if (kind === "stop" || kind === "wrong") { if (!before || before === "staff") (db.no_texts ??= {})[p.patient_id] = kind; if (db.feedback) delete db.feedback.offers[p.patient_id]; if (kind === "stop") result = "none"; else why = "wrong number: ask for the right one. Nothing more goes to it"; }
  if (ok && kind === "yes" && last.sentence === "survey" && !/^(ok|okay|k)\W*$/i.test(said.trim())) why = "says yes: to our question after the visit, or is something wrong with the eye?";
  else if (ok && other && !ahead.every(sure)) why = "answers our other text, or the reminder? Ask whether they come";
  else if ((ok && last.sentence) || (kind === "thanks" && !unread && ahead.every(sure))) result = "none";
  else if (kind === "start") { if (before === "wrong") why = "writes START from a number that was said to be wrong: ask who that is"; else { delete db.no_texts?.[p.patient_id]; result = "none"; } }
  else if (kind === "yes" || kind === "no") {
    if (before) why = `says ${kind}, and no texts go to this number`;
    else if (unread) why = `says ${kind}. Something else they wrote has not been dealt with yet`;
    else if (last.sentence === "other") why = `says ${kind}: to the visit, or to our sentence about the eye?`;
    else if (beside) why = `says ${kind}: ${ahead.length ? "to the visit, or to our other text?" : last.sentence === "survey" ? "to our question after the visit, or is something wrong with the eye?" : "to our notice"}`;
    else if (!t || !a || !ahead.includes(t)) why = `says ${kind}, and no reminder is open`;
    else if (off(t)) { if (kind === "yes") why = "says yes, but that visit was cancelled"; else if (db.appointments.some((x) => x.patient_id === p.patient_id && x.status === "scheduled" && Date.parse(x.starts_at) > now)) why = "says no. The visit of the reminder is cancelled already, and another one is booked"; else result = "none"; }
    else if (kind === "yes" && a.status === "checked-in") result = "none";
    else if (!stands(t)) why = `says ${kind}, but the visit was changed since the reminder`;
    else if (kind === "yes" ? others.some((x) => !(stands(x) && sure(x))) : others.length) why = `says ${kind}, and there is more than one visit it may mean`;
    else if (kind === "yes") { result = sure(t) ? "none" : "confirmed"; a.confirmed_at ??= new Date().toISOString(); }
    else if (!(why = ask(a))) { h.cancel(a); result = "cancelled"; }
  }
  const about = a ?? { patient_id: p.patient_id };
  add(db, h, about, "in", said, { state: result === "desk" ? "open" : "done", result, read_as: kind, why });
  const key = result === "confirmed" ? "yes" : result === "cancelled" ? "no" : result === "desk" ? (kind === "wrong" ? "wrong" : "other") : kind === "stop" || kind === "start" ? kind : null;
  const quiet = before && !(before === "staff" && kind === "stop") && !(kind === "start" && result === "none"), again = key && !["yes", "no"].includes(key) && ours.some((x) => x.sentence === key && Date.parse(x.at) > now - 12 * HOUR);
  if (!key || quiet || again) return { kind, result, answer: null };
  const body = text(key, CLINIC, { first: p.first_name, when: a ? when(a.starts_at, h.doctor) : "" }); add(db, h, about, "out", body, { sentence: key }); return { kind, result, answer: body };
}

/** The routes. undefined: not one of them. */
export function texts(db: Db, h: Help, role: string, method: string, p: string[], body: any, fail: (m: string, s?: number) => never, save: () => void): unknown {
  const mine = ["frontdesk", "admin"].includes(role), may = () => { if (!mine) fail("not allowed for this role", 403); };
  const person = (id: string) => db.patients.find((x) => x.patient_id === id) ?? fail("patient not found", 404), done = (x: unknown = { ok: true }) => { save(); return x; };
  const short = (a: Row, why: string | null) => { const q = person(a.patient_id); return { patient_id: q.patient_id, first_name: q.first_name, last_name: q.last_name, phone: q.phone, language: q.language, needs_interpreter: q.needs_interpreter, appointment_id: a.appointment_id, starts_at: a.starts_at, provider: h.doctor, why }; };
  const still = (id: string, at: string) => { const a = db.appointments.find((x) => x.appointment_id === id); if (!a || a.status !== "scheduled" || Date.parse(a.starts_at) !== Date.parse(at) || Date.parse(a.starts_at) < Date.now()) fail("this booking was changed meanwhile: nothing was done. Look at the list again", 409); return a!; };
  if (p[0] === "clinic" && p[1] === "reminders") {
    if (method === "PUT") { if (role !== "admin") fail("not allowed for this role", 403); db.texts_off = !body.on; save(); }
    const d = new Date(); d.setDate(d.getDate() + 3); d.setHours(10, 0, 0, 0);
    return { on: !db.texts_off, possible: true, phone: true, example: text("reminder", CLINIC, { first: "Nora", when: when(d.toISOString(), "Dr. Smith") }) };
  }
  if (p[0] === "appointments" && p[2] === "confirm") { may(); still(p[1], body.starts_at).confirmed_at = new Date().toISOString(); return done(); }
  if (p[0] === "patients" && p[2] === "texts") {
    may(); const q = person(p[1]), rows = (db.texts ?? []).filter((t) => t.patient_id === p[1]);
    if (p[3] === "answer") { if (!rows.some((t) => t.way === "out")) fail("no text went to this number in the last 30 days", 409); return done(hear(db, h, q, String(body.said).trim())); }
    if (method === "PUT") { const was = db.no_texts?.[p[1]]; if (!body.on) (db.no_texts ??= {})[p[1]] = was ?? "staff", db.feedback && delete db.feedback.offers[p[1]]; else if (was === "stop") fail("They texted STOP from this phone. Only a text START from it turns the reminders on again.", 409); else delete db.no_texts?.[p[1]]; save(); }
    return { on: !db.texts_off, texts: rows, stop: db.no_texts?.[p[1]] ?? null, cannot: cannot(db, q), test: rows.some((t) => t.way === "out") };
  }
  if (p[0] !== "texts") return undefined;
  may(); const all = (db.texts ??= []);
  if (p[2] === "over") {
    const t = all.find((x) => x.text_id === p[1]) ?? fail("text not found", 404); if (t.state !== "open") fail("somebody has dealt with this text already", 409);
    if (body.how === "cancel") h.cancel(still(t.appointment_id, body.starts_at)); else if (body.how === "comes") still(t.appointment_id, body.starts_at).confirmed_at = new Date().toISOString();
    t.state = "done"; return done();
  }
  const open = all.filter((t) => t.state === "open"), soon = db.texts_off ? [] : db.appointments.filter((a) => a.status === "scheduled" && away(a) > 0 && away(a) <= 3 && !a.confirmed_at).sort((a, b) => a.starts_at.localeCompare(b.starts_at));
  return { demo: true, on: !db.texts_off, trouble: null,
    open: open.map((t) => { const q = person(t.patient_id), a = db.appointments.find((x) => x.appointment_id === t.appointment_id); return { appointment_id: null, starts_at: null, ...a, ...q, text_id: t.text_id, said: t.body, at: t.at, read_as: t.read_as, why: t.why, call_id: null, ahead: !!a && Date.parse(a.starts_at) > Date.now(), provider: a ? h.doctor : null }; }),
    call: soon.filter((a) => cannot(db, person(a.patient_id)) && day(a.created_at ?? 0) !== day(Date.now())).map((a) => short(a, cannot(db, person(a.patient_id)))),
    quiet: soon.filter((a) => away(a) === 1 && about(db, a).length && !cannot(db, person(a.patient_id)) && !open.some((t) => t.patient_id === a.patient_id)).map((a) => short(a, null)),
    today: all.filter((t) => day(t.at) === day(Date.now()) && (t.step || ["confirmed", "cancelled"].includes(t.result))).map((t) => { const q = person(t.patient_id); return { text_id: t.text_id, patient_id: t.patient_id, first_name: q.first_name, last_name: q.last_name, starts_at: t.told_at, what: t.step ? "sent" : t.result }; }) };
}
