// The demo's consent forms: the rows and the codes. What a form says, which one a visit needs and what may be signed is the server's own code (backend/app/consents.py through demo_engine/bridge.py).
type Row = Record<string, any>;
export type DemoConsents = { off: boolean; rows: Row[]; texts: Row[] };
type Db = { consents?: DemoConsents; encounters: Row[]; notes: Row[]; treatments?: Row[]; appointments: Row[]; patients: Row[]; tablets?: Row[] };
type Help = { uid: () => string; at: (daysAgo: number) => string; doctor: string; desk: string };
const INK = [[[140, 250], [170, 150], [215, 90], [235, 130], [205, 220], [180, 290], [215, 240], [265, 205], [290, 235], [305, 265], [340, 215], [365, 240], [385, 262], [430, 205], [455, 250], [520, 215], [560, 250], [640, 205], [760, 225]], [[250, 180], [330, 165]]];

/** What the made-up patients have signed at earlier visits. Omar's form for today's injection is missing on purpose, and two patients have not been here since the clinic began to ask for the general one. */
export function seedConsents(db: Db, h: Help) {
  const late = db.consents, c: DemoConsents = late ?? { off: false, rows: [], texts: [] };
  const signed = (pid: string, form: string, title: string, eye: string, ago: number) => {
    const e = db.encounters.filter((x) => x.patient_id === pid).sort((a, b) => b.date_of_service.localeCompare(a.date_of_service))[ago ? 1 : 0] ?? db.encounters.find((x) => x.patient_id === pid), p = db.patients.find((x) => x.patient_id === pid);
    if (e && p) c.rows.push({ consent_id: h.uid(), patient_id: pid, encounter_id: e.encounter_id, form, title, eye, doctor: h.doctor, asked_by: h.desk, asked_at: h.at(ago), signed_at: h.at(ago), signed_how: "tablet", patient_name: `${p.first_name} ${p.last_name}`, signer: `${p.first_name} ${p.last_name}`, signer_is: "patient", ink: INK });
  };
  const selma = () => signed("p16", "cataract", "Cataract operation with a new lens", "OS", 16);      // operated on today, as p12 (demo_surgery.ts)
  if (late) { if (!c.rows.some((r) => r.patient_id === "p16")) selma(); return; }
  for (const [pid, ago] of [["p0", 91], ["p2", 200], ["p4", 196], ["p5", 120], ["p6", 15], ["p7", 90], ["p9", 56], ["p10", 104], ["p3", 0]] as const) signed(pid, "general", "Treatment, privacy and payment", "NA", ago);
  signed("p6", "cataract", "Cataract operation with a new lens", "OD", 15);
  signed("p12", "cataract", "Cataract operation with a new lens", "OD", 20); selma();
  db.consents = c;
}

/** At check-in on the tablet: the general form, when none of this patient counts any more (consents.general). The words are our example unless Settings holds the clinic's own. */
export function askGeneral(db: Db, e: Row, h: Omit<Help, "at"> & { now: string; yearAgo: string }) {
  const c = db.consents;
  if (!c || c.off || c.rows.some((r) => r.patient_id === e.patient_id && r.form === "general" && !r.ended_at && (r.signed_at ? r.signed_at > h.yearAgo : r.encounter_id === e.encounter_id))) return;
  const own = c.texts.filter((t) => t.form === "general").at(-1);
  c.rows.push({ consent_id: h.uid(), patient_id: e.patient_id, encounter_id: e.encounter_id, form: "general", title: "Treatment, privacy and payment", eye: "NA", doctor: h.doctor, asked_by: h.desk, asked_at: h.now, ...(own && { sheet: own.sheet, statement: own.statement, example: false }) });
}

/** The visit a form is signed at: the open one, else the one of today that is signed already (consents._visit). */
export const visitHere = (db: Db, pid: string, today: string) => [...db.encounters].reverse().filter((e) => e.patient_id === pid && (["queued", "in-progress"].includes(e.status) || (["signed", "billed"].includes(e.status) && e.date_of_service === today)))
  .sort((a, b) => Number(b.date_of_service === today) - Number(a.date_of_service === today) || Number(["signed", "billed"].includes(a.status)) - Number(["signed", "billed"].includes(b.status)) || b.date_of_service.localeCompare(a.date_of_service))[0];
export const openForms = (t: Row, e?: Row) => !!e && (t.forms_only ? ["queued", "in-progress", "signed", "billed"] : ["queued", "in-progress"]).includes(e.status);
/** The code of this visit that opens something now (tablet._live). */
export const liveCode = (db: Db & { tablet_off?: boolean }, e: Row) => (db.tablets ?? []).filter((t) => t.encounter_id === e.encounter_id && !t.done_at && !t.closed_at && !t.reviewed_at && openForms(t, e) && !(t.forms_only ? db.consents!.off : db.tablet_off)).at(-1) ?? null;

/** What bridge.py's database knows about one patient's forms. */
export function consentData(db: Db & { tablet_off?: boolean }, pid: string, e: Row | null, iso: (s: string) => string, users: { user_id: string; full_name: string }[]) {
  const c = db.consents!, times = (x: Row) => Object.fromEntries(Object.entries(x).map(([k, v]) => [k, k.endsWith("_at") && typeof v === "string" ? iso(v) : v]));
  return { on: !c.off, rows: c.rows.filter((r) => r.patient_id === pid).map((r) => ({ ...times(r), cancelled: db.encounters.find((x) => x.encounter_id === r.encounter_id)?.status === "cancelled" })), texts: c.texts.map(times), names: Object.fromEntries(users.map((u) => [u.user_id, u.full_name])), code: e ? liveCode(db, e)?.code ?? null : null,
    treatments: (db.treatments ?? []).filter((t) => t.patient_id === pid && !t.removed_at).map((t) => ({ code: t.code ?? null, name: t.name, drug: t.drug ?? null, eye: t.eye, done_on: t.done_on, encounter_id: t.encounter_id ?? null })),
    booked: e ? db.appointments.filter((a) => a.encounter_id === e.encounter_id).map((a) => a.reason) : [], interpreter: !!db.patients.find((p) => p.patient_id === pid)?.needs_interpreter,
    interpreter_said: (db.tablets ?? []).filter((t) => t.patient_id === pid && !t.contact_at && t.answers?.contact?.needs_interpreter != null).at(-1)?.answers.contact.needs_interpreter ?? null,
    note: e ? [...db.notes].filter((n) => n.encounter_id === e.encounter_id && ["ai_draft", "signed"].includes(n.kind)).sort((a, b) => b.version - a.version)[0] ?? null : null };
}
