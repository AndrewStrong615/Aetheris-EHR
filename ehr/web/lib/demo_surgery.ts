// The demo's operations and lens plans: only the rows. Every rule and every sentence is the server's own code (backend/app/surgery_routes.py, lens_plan_routes.py through demo_engine/bridge.py).
type Row = Record<string, any>;
type Db = { surgeries?: Row[]; operative_notes?: Row[]; lens_plans?: Row[]; lens_checks?: Row[]; treatments?: Row[]; medications?: Row[]; recalls: Row[]; tasks: Row[]; appointments: Row[]; encounters: Row[]; notes: Row[]; patients: Row[]; findings: Record<string, Row> };
type User = { user_id: string; full_name: string };
/** The tables the server's code may write to, with the name of their number. */
export const KEYS = { surgeries: "surgery_id", operative_notes: "op_note_id", lens_plans: "plan_id", lens_checks: "check_id", recalls: "recall_id", tasks: "task_id", treatments: "treatment_id", medications: "med_id" } as const;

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
    surgeries: timed(db.surgeries), stopped: timed(db.medications?.filter((m) => m.status !== "active" && !m.mistake && !m.replaced_by)), operative_notes: timed(db.operative_notes), lens_plans: timed(db.lens_plans), lens_checks: timed(db.lens_checks), recalls: timed(db.recalls), tasks: timed(db.tasks),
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

/** Three made-up stories: Hana had her right eye operated on yesterday and comes for the first day today, her left eye is ordered and has no day yet; Hugo is operated on today, and his note is still to be written. */
export function seedSurgery(db: Db, h: Help) {
  if (db.surgeries) return false;
  Object.assign(db, { surgeries: [], operative_notes: [], lens_plans: [], lens_checks: [] });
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
  if (db.patients.some((p) => p.patient_id === "p6")) {
    const day = h.day(-1), { s, t } = plan("p6", "OD", 15, { planned_on: day, place: "Lakeside Surgery Center", anesthesia: "topical", status: "done", rev: 3 });
    Object.assign(t, { status: "done", done_at: h.at(1), done_by: h.doctor.user_id, resolution: `done on ${day}, operative note signed` });
    lens("p6", "OD", "SN60WF", 21.5, 14, 1);
    db.operative_notes!.push({ op_note_id: h.uid(), patient_id: "p6", encounter_id: s.encounter_id, surgery_id: s.surgery_id, version: 1, reason: null, withdrawn: false, signed_by: h.doctor.user_id, signed_at: h.at(1), content: { day, place: s.place, assistant: null, diagnosis: "Age-related nuclear cataract, right eye",
      diagnosis_after: null, anesthesia: "topical", implant: { model: "SN60WF", power: 21.5, cylinder: null, axis: null, serial: null }, no_implant: false, description: PHACO, no_complications: true, complications: null, blood_loss: null, specimens: null,
      after: "Prednisolone acetate 1% and moxifloxacin four times a day. Shield at night for a week. Call at once for pain or worse vision.", name: "Cataract surgery", eye: "OD", surgeon: h.doctor.full_name } });
    (db.treatments ??= []).push({ treatment_id: h.uid(), patient_id: "p6", encounter_id: null, code: null, name: "Cataract surgery", eye: "OD", drug: null, lot: null, done_on: day, note: null, source: "operative note", recorded_by_name: h.doctor.full_name, recorded_at: h.at(1), surgery_id: s.surgery_id });
    const first = after(s, h.today, 1, "Day 1"), here = db.appointments.find((a) => a.patient_id === "p6" && a.status !== "cancelled" && !a.recall_id && /post-op day 1/.test(a.reason ?? ""));
    if (here) { here.recall_id = first.recall_id; first.status = "scheduled"; }
    after(s, h.day(6), 7, "Week 1"); after(s, h.day(29), 30, "Month 1");
    plan("p6", "OS", 2);
  }
  if (db.patients.some((p) => p.patient_id === "p12")) { const { s } = plan("p12", "OD", 20, { planned_on: h.today, place: "Lakeside Surgery Center", anesthesia: "topical", rev: 2 }); after(s, h.day(1), 1, "Day 1"); after(s, h.day(7), 7, "Week 1"); after(s, h.day(30), 30, "Month 1"); lens("p12", "OD", "DCB00", 20, 19, 0); }
  return true;
}
