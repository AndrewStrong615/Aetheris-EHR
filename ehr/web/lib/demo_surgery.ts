// The demo's operations and lens plans: only the rows. Every rule and every sentence is the server's own code (backend/app/surgery_routes.py, lens_plan_routes.py through demo_engine/bridge.py).
type Row = Record<string, any>;
type Db = { surgeries?: Row[]; surgery_entries?: Row[]; center_off?: boolean; op_day?: string; operative_notes?: Row[]; lens_plans?: Row[]; lens_checks?: Row[]; treatments?: Row[]; medications?: Row[]; recalls: Row[]; tasks: Row[]; appointments: Row[]; encounters: Row[]; notes: Row[]; patients: Row[]; findings: Record<string, Row> };
type User = { user_id: string; full_name: string; role?: string };
/** The tables the server's code may write to, with the name of their number. */
export const KEYS = { surgeries: "surgery_id", surgery_entries: "entry_id", operative_notes: "op_note_id", lens_plans: "plan_id", lens_checks: "check_id", recalls: "recall_id", tasks: "task_id", treatments: "treatment_id", medications: "med_id" } as const;

/** Stores a row as the server's code has it. Every moment is kept in one form: lists are sorted by these words. */
export function putRow(db: Db, table: keyof typeof KEYS, row: Row) {
  const key = KEYS[table], rows = ((db as Row)[table] ??= []) as Row[], i = rows.findIndex((x) => x[key] === row[key]);
  const full = { ...rows[i], ...Object.fromEntries(Object.entries(row).map(([k, v]) => [k, k.endsWith("_at") && typeof v === "string" ? new Date(v).toISOString() : v])) };
  if (i < 0) rows.push(full); else rows[i] = full;
}

/** Everything bridge.py (_surgery) answers from. */
export function surgData(db: Db, users: User[], localIso: (s: string) => string): Row {
  const timed = (rows: Row[] = []) => rows.map((x) => Object.fromEntries(Object.entries(x).map(([k, v]) => [k, k.endsWith("_at") && typeof v === "string" ? localIso(v) : v])));
  const signed = db.encounters.filter((e) => ["signed", "billed"].includes(e.status)).sort((a, b) => b.date_of_service.localeCompare(a.date_of_service) || b.created_at.localeCompare(a.created_at));
  const visits: Record<string, string[]> = {};
  for (const e of db.encounters) if (e.status !== "cancelled") (visits[e.patient_id] ??= []).push(e.encounter_id);
  return {
    surgeries: timed(db.surgeries).map((s) => ({ anesthetist: null, ...s })), surgery_entries: timed(db.surgery_entries), center: !db.center_off, physicians: users.filter((u) => u.role === "provider").map(({ user_id, full_name }) => ({ user_id, full_name })),
    stopped: timed(db.medications?.filter((m) => m.status !== "active" && !m.mistake && !m.replaced_by)), operative_notes: timed(db.operative_notes), lens_plans: timed(db.lens_plans), lens_checks: timed(db.lens_checks), recalls: timed(db.recalls), tasks: timed(db.tasks),
    treatments: timed(db.treatments).map((t) => ({ code: null, encounter_id: null, removed_at: null, surgery_id: null, ...t })), appointments: timed(db.appointments), users: Object.fromEntries(users.map((u) => [u.user_id, u.full_name])),
    people: Object.fromEntries(db.patients.map((p) => [p.patient_id, { phone: null, language: null, needs_interpreter: null, ...p }])), visits, seen: Object.fromEntries(db.encounters.map((e) => [e.encounter_id, e.date_of_service])),
    exams: signed.map((e) => { const f = db.findings[e.encounter_id] ?? {}; return { encounter_id: e.encounter_id, patient_id: e.patient_id, provider_id: e.provider_id, date_of_service: e.date_of_service, lens_od: f.lens_od ?? null, lens_os: f.lens_os ?? null, text: [f.assessment_text, f.plan_text].filter((x) => x != null).join("\n") }; }),
    amended: db.notes.filter((n) => n.kind === "amendment" && !("glasses" in n.content)).map((n) => ({ note_id: n.note_id, encounter_id: n.encounter_id, text: n.content.text ?? null })),
  };
}

/** The order of a visit that is planned as an operation: the staff see that row instead (surgery_routes.PLANNED). */
export const isOperation = (db: Db, t: Row) => (db.surgeries ?? []).some((s) => s.task_id === t.task_id && s.status === "planned");

/** As surgery_routes.not_needed: a booking has ended, and nobody has to book that visit again when its operation was called off, has no day, or does not want it any more. */
export function notNeeded(db: Db, r: Row, by: string) {
  const s = r.surgery_id && db.surgeries?.find((x) => x.surgery_id === r.surgery_id);
  if (s && r.status === "due" && !r.reason.includes(". Also: ") && (s.status === "off" || !s.planned_on || !s.after_days.includes(r.after_days)))
    Object.assign(r, { status: "closed", closed_reason: "the operation was called off or changed, and this visit is not needed", done_at: new Date().toISOString(), done_by: by });
}

type Help = { uid: () => string; day: (n: number) => string; at: (n: number) => string; doctor: User; technician: User; today: string };
const PHACO = `After a time-out the eye was prepped with povidone-iodine and draped, and a lid speculum was placed. Paracentesis, intracameral lidocaine and viscoelastic.
Temporal clear corneal incision, 2.4 mm. Continuous curvilinear capsulorhexis, hydrodissection, the nucleus turned freely.
Phacoemulsification of the nucleus, irrigation and aspiration of the cortex. The capsule was intact.
The lens was placed in the capsular bag and was well centered. Viscoelastic removed, the wounds hydrated and watertight. Intracameral moxifloxacin.`;

/** What the nurse and the physicians wrote on the day of an operation (backend/app/surgery_day.py), up to `last`. The times end `ended` minutes ago and never begin before midnight: the demo is opened at any hour. */
function dayOf(db: Db, h: Help, s: Row, last: "arrival" | "room" | "home", ago: number, vital: [number, number, number, number]) {
  const now = new Date(), since = now.getHours() * 60 + now.getMinutes(), span = ago ? 175 : Math.min(last === "arrival" ? 25 : 130, since), from = ago ? 8 * 60 : since - span, pad = (n: number) => String(n).padStart(2, "0");
  const write = (share: number, part: string, by: User, content: Row) => {
    const m = Math.round(from + span * share), at = new Date(now); at.setDate(at.getDate() - ago); at.setHours(0, m, 0, 0);
    db.surgery_entries!.push({ entry_id: h.uid(), patient_id: s.patient_id, encounter_id: s.encounter_id, surgery_id: s.surgery_id, day: s.planned_on, part, replaces: null, reason: null, withdrawn: false, recorded_by: by.user_id, recorded_at: at.toISOString(), content: { at: `${pad(Math.floor(m / 60))}:${pad(m % 60)}`, note: null, ...content } });
  };
  const [sys, dia, pulse, spo2] = vital, measured = { sys, dia, pulse, spo2, sugar: null };
  write(0, "arrival", h.technician, { ...measured, says: s.eye, marked: last === "arrival" ? null : s.eye, ate: "21:00", drank: "22:30", escort: "daughter, in the waiting room" });
  if (last === "arrival") return;
  write(0.2, "anesthesia", h.doctor, { kind: "topical", asa: 2, airway: 2, exam: "heart regular, lungs clear", earlier: null, agreed: true });
  write(0.35, "moment", h.technician, { what: "in_room" });
  write(0.45, "timeout", h.technician, { eye: s.eye, present: "surgeon, nurse, scrub technician", despite: null, read: [] });
  write(0.48, "drug", h.technician, { name: "lidocaine gel", dose: "one drop", route: "drops", read: [] });
  write(0.5, "moment", h.technician, { what: "surgery_start" }); write(0.6, "vitals", h.technician, { ...measured, pulse: pulse + 3 });
  write(0.65, "moment", h.technician, { what: "surgery_end" }); write(0.68, "moment", h.technician, { what: "out_of_room" });
  if (last === "room") return;
  write(0.9, "release", h.doctor, {}); write(1, "home", h.technician, { escort: "daughter", pain: 1, told: true });
}

/** The operations of today. Selma has just come in; Hugo has been operated on and his note is still to be written. On a later day they come again, as long as nobody has written the operative note. */
function seedDay(db: Db, h: Help) {
  if (db.op_day === h.today) return false;
  db.op_day = h.today; db.surgery_entries ??= [];
  for (const [pid, last, vital] of [["p12", "room", [138, 76, 68, 97]], ["p16", "arrival", [132, 78, 72, 98]]] as const) {
    const s = db.surgeries!.find((x) => x.patient_id === pid && x.status === "planned" && x.place === "Lakeside Surgery Center");
    if (!s) continue;
    db.surgery_entries = db.surgery_entries.filter((x) => x.surgery_id !== s.surgery_id);
    s.planned_on = h.today; for (const r of db.recalls) if (r.surgery_id === s.surgery_id && r.status === "due") r.due_on = h.day(r.after_days);
    dayOf(db, h, s, last, 0, [...vital]);
  }
  const hana = db.surgeries!.find((x) => x.patient_id === "p6" && x.status === "done" && x.planned_on === h.day(-1));
  if (hana && !db.surgery_entries.some((x) => x.surgery_id === hana.surgery_id)) dayOf(db, h, hana, "home", 1, [126, 72, 64, 98]);
  return true;
}

/** Made-up stories: Hana had her right eye operated on yesterday and comes for the first day today, her left eye is ordered and has no day yet; Hugo and Selma are operated on today (seedDay). */
export function seedSurgery(db: Db, h: Help) {
  const first = !db.surgeries, late = !first && !db.surgeries!.some((s) => s.patient_id === "p16");      // late: a demo that was opened before there was a Selma
  if (!first && !late) return seedDay(db, h);
  if (first) Object.assign(db, { surgeries: [], operative_notes: [], lens_plans: [], lens_checks: [] });
  const ordered = (pid: string, ago: number, text: string, eye: string) => {
    const e = db.encounters.filter((x) => x.patient_id === pid && ["signed", "billed"].includes(x.status)).sort((a, b) => b.date_of_service.localeCompare(a.date_of_service))[0];
    const t: Row = { task_id: h.uid(), patient_id: pid, encounter_id: e?.encounter_id ?? null, kind: "order", title: text, eye, role: "technician", due_on: null, status: "open", created_at: h.at(ago), detail: null, urgent: false };
    db.tasks.push(t); return t;
  };
  const plan = (pid: string, eye: string, ago: number, more: Row = {}) => {
    const t = ordered(pid, ago, `Cataract surgery, ${eye === "OD" ? "right" : "left"} eye`, eye);
    const s: Row = { surgery_id: h.uid(), patient_id: pid, encounter_id: t.encounter_id, task_id: t.task_id, eye, kind: "cataract", name: "Cataract surgery", wanted_by: null, planned_on: null, place: null, anesthesia: null, surgeon: h.doctor.user_id, after_days: [1, 7, 30], status: "planned",
      off_reason: null, charts: "", rev: 1, created_by: h.doctor.user_id, created_at: h.at(ago), changed_by: h.doctor.user_id, changed_at: h.at(ago), ...more };
    db.surgeries!.push(s); return { s, t };
  };
  const lens = (pid: string, eye: string, model: string, power: number, ago: number, checked: number | null) => {
    const plan_id = h.uid();
    db.lens_plans!.push({ plan_id, patient_id: pid, eye, model, power, cylinder: null, axis: null, target: -0.25, backup_model: "MA60AC", backup_power: power - 0.5, charts: "", set_at: h.at(ago), set_by: h.doctor.user_id });
    if (checked !== null) db.lens_checks!.push({ check_id: h.uid(), patient_id: pid, eye, model, power, cylinder: null, plan_id, result: "same", why: [], checked_at: h.at(checked), checked_by: h.technician.user_id });
  };
  const after = (s: Row, done: string, n: number, name: string) => { const r: Row = { recall_id: h.uid(), patient_id: s.patient_id, encounter_id: s.encounter_id, surgery_id: s.surgery_id, after_days: n, due_on: done, reason: `${name} after cataract surgery, ${s.eye === "OD" ? "right" : "left"} eye`, status: "due", created_at: h.at(1) }; db.recalls.push(r); return r; };
  if (first && db.patients.some((p) => p.patient_id === "p6")) {
    const day = h.day(-1), { s, t } = plan("p6", "OD", 15, { planned_on: day, place: "Lakeside Surgery Center", anesthesia: "topical", status: "done", rev: 3 });
    Object.assign(t, { status: "done", done_at: h.at(1), done_by: h.doctor.user_id, resolution: `done on ${day}, operative note signed` });
    lens("p6", "OD", "SN60WF", 21.5, 14, 1);
    db.operative_notes!.push({ op_note_id: h.uid(), patient_id: "p6", encounter_id: s.encounter_id, surgery_id: s.surgery_id, version: 1, reason: null, withdrawn: false, signed_by: h.doctor.user_id, signed_at: h.at(1), content: { day, place: s.place, assistant: null, diagnosis: "Age-related nuclear cataract, right eye",
      diagnosis_after: null, anesthesia: "topical", implant: { model: "SN60WF", power: 21.5, cylinder: null, axis: null, serial: null }, no_implant: false, description: PHACO, no_complications: true, complications: null, blood_loss: null, specimens: null,
      after: "Prednisolone acetate 1% and moxifloxacin four times a day. Shield at night for a week. Call at once for pain or worse vision.", name: "Cataract surgery", eye: "OD", surgeon: h.doctor.full_name } });
    (db.treatments ??= []).push({ treatment_id: h.uid(), patient_id: "p6", encounter_id: null, code: null, name: "Cataract surgery", eye: "OD", drug: null, lot: null, done_on: day, note: null, source: "operative note", recorded_by_name: h.doctor.full_name, recorded_at: h.at(1), surgery_id: s.surgery_id });
    const day1 = after(s, h.today, 1, "Day 1"), here = db.appointments.find((a) => a.patient_id === "p6" && a.status !== "cancelled" && !a.recall_id && /post-op day 1/.test(a.reason ?? ""));
    if (here) { here.recall_id = day1.recall_id; day1.status = "scheduled"; }
    after(s, h.day(6), 7, "Week 1"); after(s, h.day(29), 30, "Month 1");
    plan("p6", "OS", 2);
  }
  const today = (pid: string, eye: string, anesthesia: string, ago: number, model: string, power: number, checked: number | null) => {
    if (!db.patients.some((p) => p.patient_id === pid)) return;
    const { s } = plan(pid, eye, ago, { planned_on: h.today, place: "Lakeside Surgery Center", anesthesia, rev: 2 });
    after(s, h.day(1), 1, "Day 1"); after(s, h.day(7), 7, "Week 1"); after(s, h.day(30), 30, "Month 1"); lens(pid, eye, model, power, ago - 1, checked);
  };
  if (first) today("p12", "OD", "topical", 20, "DCB00", 20, 0);
  today("p16", "OS", "sedation", 16, "SN60WF", 22, null);
  seedDay(db, h);
  return true;
}
