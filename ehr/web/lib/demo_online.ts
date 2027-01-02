// The demo's part of online booking (backend/app/online_booking.py): it gathers the facts of one patient and keeps what was booked. Which visits can be changed and which times are free is the server's own code
// (bridge.py, "online"), and the booking itself goes the front desk's way in demo.ts. No message leaves the browser.
import { type Hours, notFilled, plusDays, USUAL } from "@/lib/hours";
import { kept, SHOT } from "@/lib/demo_booking";
type Row = Record<string, any>;
type Db = { patients: Row[]; encounters: Row[]; appointments: Row[]; recalls: Row[]; tasks: Row[]; treatments?: Row[]; surgeries?: Row[]; freed?: Row[]; online_off?: boolean; online?: boolean };
export type Tools = { db: () => Db; save: () => void; p: string[]; path: string; query: URLSearchParams; method: string; body: any; role: string; need: (role: string, ...may: string[]) => void; fail: (text: string, status?: number, more?: Row) => never; portal: () => boolean;
  engine: (name: string, data: unknown, pid: string) => Promise<any>; hours: Hours; doctor: { id: string; name: string }; limit: (r: Row) => string; injected: (r: Row) => boolean; desk: (path: string, body: unknown) => Promise<any>; tell: (pid: string, words: string, id: string) => void };
const pad = (n: number) => String(n).padStart(2, "0"), day = (t: string | number) => new Date(t).toLocaleDateString("sv"), local = (t: string | number) => { const d = new Date(t); return `${day(t)}T${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const OPEN = ["scheduled", "checked-in"], SIGNED = ["signed", "billed"];
// the words of the server (online_booking.py)
const OFF = "Visits cannot be booked on this page. Please call us.", CALL = "Please call us to change this visit.", GONE = "That time was just taken. Please choose another one.", CHANGED = "This visit was changed meanwhile. Nothing was done. Please look at it again.", SAID = "I wanted to book a visit online. Something is new or worse with my eyes.";
const OWN: Record<string, string> = { checkup: "Eye exam, booked online", glasses: "Glasses or contact lenses, booked online" };
/** What a patient did is over as soon as the front desk moves the visit. */
export const BY_STAFF = { by_patient: null, by_patient_at: null, patient_was: null, patient_moves: 0 };

/** Once per browser: Eve has a visit ahead that she can move or cancel at home. */
export function seedOnline(db: Db, id: () => string, hours: Hours, provider: string): boolean {
  if (db.online) return false;
  db.online = true;
  let d = day(Date.now()); for (let n = 0; n < 7;) { d = plusDays(d, 1); if (!notFilled(hours, d, provider)) n++; }
  db.appointments.push({ appointment_id: id(), patient_id: "p4", provider_id: provider, starts_at: new Date(`${d}T10:20:00`).toISOString(), reason: "yearly eye exam", status: "scheduled", encounter_id: null, ...kept({ visit_type: "follow-up" }) });
  return true;
}

/** As facts() there. The demo has no call list and no charts of two people: an urgent task "call the patient" stands for a call. */
function facts(t: Tools, pid: string): Row {
  const db = t.db(), now = Date.now(), today = day(now), id = t.doctor.id, kind = (x?: Row) => x?.visit_type ?? null;
  const seen = db.encounters.filter((e) => e.patient_id === pid && SIGNED.includes(e.status)), done = (db.treatments ?? []).filter((x) => x.patient_id === pid && !x.removed_at), last = (rows: Row[]) => rows.map((x) => x.done_on).sort().pop() ?? null;
  const booked = (r: Row) => { const a = db.appointments.filter((x) => x.recall_id === r.recall_id).sort((x, y) => x.starts_at.localeCompare(y.starts_at)).pop(); return { kind: kind(a), last: a ? local(a.starts_at) : null, was: a?.patient_was ? local(a.patient_was) : null, moves: a?.by_patient === "cancelled" ? (a.patient_moves ?? 0) + 1 : 0 }; };
  return { now: local(now), closures: t.hours.closures, types: t.hours.types, doctors: [t.doctor], regular: seen.length ? id : null, seen: seen.length > 0, treated_on: last(done), injected_on: last(done.filter((x) => x.code === "67028" || SHOT.test(`${x.name} ${x.drug ?? ""}`))),
    called: db.tasks.some((x) => x.patient_id === pid && x.kind === "call" && x.urgent && now - Date.parse(x.created_at) < 14 * 864e5 && !seen.some((e) => e.signed_at > x.created_at)),
    operation: (db.surgeries ?? []).some((s) => s.patient_id === pid && s.status === "planned"),
    changes: db.appointments.filter((a) => a.patient_id === pid && a.by_patient_at && now - Date.parse(a.by_patient_at) < 864e5).reduce((n, a) => n + Math.max(1, a.patient_moves ?? 0), 0),
    visits: db.appointments.filter((a) => a.patient_id === pid && OPEN.includes(a.status) && day(a.starts_at) >= today).map((a) => ({ id: a.appointment_id, at: local(a.starts_at), provider: a.provider_id, kind: kind(a), reason: a.reason, recall: a.recall_id ?? null, was: a.patient_was ? local(a.patient_was) : null, moves: a.patient_moves ?? 0, status: a.status })),
    recalls: db.recalls.filter((r) => r.patient_id === pid && ["due", "scheduled"].includes(r.status)).map((r) => ({ id: r.recall_id, due_on: r.due_on, late_after: r.encounter_id || r.surgery_id ? t.limit(r) : null, reason: r.reason ?? null, status: r.status, surgery: !!r.surgery_id, ordered: !!r.encounter_id, injected: t.injected(r), provider: r.encounter_id ? id : null,
      ...booked(r), soon: !!r.encounter_id && (Date.parse(r.due_on) - Date.parse(db.encounters.find((e) => e.encounter_id === r.encounter_id)?.date_of_service ?? "2000-01-01")) / 864e5 <= 14 })),
    busy: db.appointments.filter((a) => OPEN.includes(a.status) && day(a.starts_at) > today).map((a) => [a.provider_id, local(a.starts_at), a.minutes ?? null]),
    operations: (db.surgeries ?? []).filter((s) => s.status === "planned" && s.planned_on > today).map((s) => [id, s.planned_on]),
    freed: (db.freed ?? []).filter((f) => day(f.starts_at) > today && now - Date.parse(f.freed_at ?? f.starts_at) < 864e5 && db.appointments.some((a) => a.status === "scheduled" && a.sooner_since && a.patient_id !== pid && day(a.starts_at) > day(f.starts_at) && !(a.sooner_no ?? []).includes(f.freed_id))).map((f) => [f.provider_id, local(f.starts_at)]) };
}

/** The clinic's side: the switch, and what patients did today. undefined: not one of these. */
export function onlineStaff(t: Tools): any {
  const db = t.db();
  if (t.path === "/clinic/online-booking") {
    t.need(t.role, "frontdesk", "technician", "provider", "admin");
    if (t.method === "PUT") { t.need(t.role, "admin"); if (t.body.on && !t.portal()) t.fail("Switch on the patient portal first.", 409); db.online_off = !t.body.on; t.save(); }
    return { on: !db.online_off && t.portal(), missing: t.portal() ? null : "Switch on the patient portal first." };
  }
  if (t.path !== "/appointments/online") return undefined;
  t.need(t.role, "frontdesk", "technician", "provider", "admin");
  let d = plusDays(day(Date.now()), -1); while (notFilled(t.hours, d, "")) d = plusDays(d, -1);      // since the clinic closed the last time
  const since = new Date(`${d}T${USUAL.days[new Date(d + "T12:00:00").getDay()]![1]}:00`).getTime();
  return db.appointments.filter((a) => a.by_patient && Date.parse(a.by_patient_at) >= since).sort((a, b) => b.by_patient_at.localeCompare(a.by_patient_at)).map((a) => { const p = db.patients.find((x) => x.patient_id === a.patient_id)!;
    return { appointment_id: a.appointment_id, patient_id: a.patient_id, by_patient: a.by_patient, by_patient_at: a.by_patient_at, starts_at: a.starts_at, patient_was: a.patient_was ?? null, status: a.status, first_name: p.first_name, last_name: p.last_name, provider: t.doctor.name }; });
}

/** The patient's side. undefined: not one of these. */
export async function onlineHome(t: Tools, pid: string): Promise<any> {
  const { p, body } = t, on = !t.db().online_off, rules = (ask: string, more: Row = {}) => t.engine("online", { ask, facts: facts(t, pid), ...more }, pid);
  const tell = (words: string) => { const db = t.db(), wait = db.tasks.filter((x) => x.patient_id === pid && x.kind === "call" && x.status === "open").map((x) => x.detail); if (!wait.includes(`\u201c${words}\u201d`) && wait.length < 5) t.tell(pid, words, body.message_id ?? crypto.randomUUID()); };      // not twice while it still waits
  if (p[1] === "booking") return on ? rules("offer") : { on: false, may: {}, keep: [], choices: [], wanted: false, phone: false };
  if (p[1] === "book" && p[2] === "worse") {
    tell(SAID);
    return { call: "now" };
  }
  if (!["times", "book", "visits"].includes(p[1])) return undefined;
  if (!on) t.fail(OFF, 409);
  if (p[1] === "times") return rules("times", { what: t.query.get("what"), start: t.query.get("start") || null });
  const at = body.at && new Date(body.at).toISOString(), mine = () => t.db().appointments.find((a) => a.appointment_id === p[2] && a.patient_id === pid) ?? t.fail("This visit is not here any more. Please call us.", 404);
  const mark = (id: string, by_patient: string, was: string | null, moves: number) => { Object.assign(t.db().appointments.find((a) => a.appointment_id === id)!, { by_patient, by_patient_at: new Date().toISOString(), patient_was: was, patient_moves: moves }); t.save(); };
  if (p[1] === "book") {
    const own = OWN[body.what], said = own ? body.words.trim().replace(/\s+/g, " ") : "", u = said ? await t.engine("portal-message", { words: said, about: "", asked: false, today: day(Date.now()), treated: (t.db().treatments ?? []).filter((x) => x.patient_id === pid && !x.removed_at && x.done_on <= day(Date.now())).map((x) => x.done_on) }, pid) : null;
    if (u?.why.length) { tell(said); return { booked: false, call: u.call }; }
    const r = await rules("slot", { what: body.what, at: body.at, provider: body.provider });
    if (!r.kind) t.fail(r.any ? GONE : "This cannot be booked here any more. Please call us.", 409);
    const made = r.recall ? await t.desk(`/recalls/${r.recall}/schedule`, { starts_at: at, provider_id: body.provider, visit_type: r.kind }) : await t.desk("/appointments", { patient_id: pid, starts_at: at, provider_id: body.provider, reason: own + (said ? `: “${said}”` : ""), visit_type: r.kind });
    mark(made.appointment_id, "booked", r.was ? new Date(r.was).toISOString() : null, r.moves);
    return { booked: true, call: "" };
  }
  const a = mine();
  if (a.status !== "scheduled" || local(a.starts_at) !== body.was.slice(0, 16)) t.fail(CHANGED, 409);
  const r = await rules("slot", { what: p[2], at: body.at ?? null, provider: body.provider ?? null });
  if (!r.any || p[3] === "cancel" && r.stays) t.fail(CALL, 409);
  if (p[3] === "cancel") { await t.desk(`/appointments/${p[2]}/status`, { status: "cancelled" }); mark(p[2], "cancelled", a.patient_was ?? null, a.patient_moves ?? 0); return { ok: true }; }
  if (!r.kind) t.fail(GONE, 409);
  await t.desk(`/appointments/${p[2]}/move`, { starts_at: at, provider_id: body.provider, visit_type: r.kind });
  mark(p[2], "moved", a.patient_was ?? a.starts_at, (a.patient_moves ?? 0) + 1);
  return { ok: true };
}
