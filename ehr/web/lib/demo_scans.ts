// The made-up pictures of the public demo (demo_scans/make.py draws them, demo_files.mjs puts them beside the page): whose they are, when they were taken and what was read.
// Every picture is drawn by our own program: no photo of a real eye, no real patient. Their sizes in millimetres are the ones they were drawn with, so measuring on them is measuring for real.
type Row = Record<string, any>;
import { sheet } from "./demo_papers";
import SIZES from "../demo_scans/scans.json" with { type: "json" };

/** visit: which of the patient's earlier signed visits, oldest first; "today" = the visit of this clinic day; before = days before the oldest one, brought from another practice. */
type Made = { file: string; pid: string; kind: string; eye: "OD" | "OS"; visit?: number | "today"; before?: number; read?: string };
const ELSEWHERE = "Brought from the previous practice";
// (Ada's visual fields are older than a year and a half on purpose: the demo also shows how a missing test is told.)
const MADE: Made[] = [
  { file: "omar-oct-od-1", pid: "p9", kind: "oct_macula", eye: "OD", before: 98, read: "Subretinal fluid, CST 431 µm." },
  { file: "omar-oct-od-2", pid: "p9", kind: "oct_macula", eye: "OD", visit: 0, read: "Intraretinal fluid, less than before, CST 344 µm." },
  { file: "omar-oct-os-1", pid: "p9", kind: "oct_macula", eye: "OS", visit: 0, read: "Drusen, no fluid." },
  { file: "omar-photo-os-1", pid: "p9", kind: "fundus_photo", eye: "OS", visit: 0, read: "Intermediate drusen, no hemorrhage." },
  { file: "omar-faf-os-1", pid: "p9", kind: "autofluorescence", eye: "OS", visit: 0, read: "No area of atrophy." },
  { file: "omar-oct-od-3", pid: "p9", kind: "oct_macula", eye: "OD", visit: "today" },
  { file: "omar-oct-os-2", pid: "p9", kind: "oct_macula", eye: "OS", visit: "today" },
  { file: "ben-oct-os-1", pid: "p1", kind: "oct_macula", eye: "OS", before: 42, read: "Subretinal fluid, CST 356 µm." },
  { file: "ben-oct-os-2", pid: "p1", kind: "oct_macula", eye: "OS", visit: 0, read: "Trace subretinal fluid, CST 312 µm." },
  { file: "ada-disc-od-1", pid: "p0", kind: "fundus_photo", eye: "OD", visit: 0, read: "Cup 0.6, rim intact." },
  { file: "ada-disc-os-1", pid: "p0", kind: "fundus_photo", eye: "OS", visit: 0, read: "Cup 0.6, rim intact." },
  { file: "ada-field-od-1", pid: "p0", kind: "visual_field", eye: "OD", before: 480, read: "Full, reliable." },
  { file: "ada-field-os-1", pid: "p0", kind: "visual_field", eye: "OS", before: 480, read: "Early superior nasal loss, reliable." },
  { file: "ada-disc-od-2", pid: "p0", kind: "fundus_photo", eye: "OD", visit: "today" },
  { file: "ada-disc-os-2", pid: "p0", kind: "fundus_photo", eye: "OS", visit: "today" },
  { file: "cleo-photo-od-1", pid: "p2", kind: "fundus_photo", eye: "OD", visit: 0, read: "A few dot hemorrhages, macula flat." },
  { file: "cleo-photo-os-1", pid: "p2", kind: "fundus_photo", eye: "OS", visit: 0, read: "No hemorrhages." },
  { file: "cleo-photo-od-2", pid: "p2", kind: "fundus_photo", eye: "OD", visit: "today" },
  { file: "cleo-photo-os-2", pid: "p2", kind: "fundus_photo", eye: "OS", visit: "today" },
  { file: "ivy-field-od-1", pid: "p7", kind: "visual_field", eye: "OD", visit: "today", read: "Full, reliable." },
  { file: "ivy-field-os-1", pid: "p7", kind: "visual_field", eye: "OS", visit: "today", read: "Full, reliable." },
];
const MODALITY: Record<string, string> = { oct_macula: "OPT", visual_field: "OPV" }, MIN = 60000;
/** The demo's own ids, the same at every visit to the page: nothing is filed twice. */
const idOf = (file: string, day: string, what: string) => { let a = 2166136261, b = 5381; for (const c of `${what} ${file} ${day}`) { a = Math.imul(a ^ c.charCodeAt(0), 16777619) >>> 0; b = (Math.imul(b, 33) + c.charCodeAt(0)) >>> 0; } const h = (n: number) => n.toString(16).padStart(8, "0"); return `${h(a)}-${h(b).slice(0, 4)}-4${h(b).slice(5)}-8${h((a ^ b) >>> 0).slice(0, 3)}-${h(Math.imul(a, 31) >>> 0)}${h((b ^ 0x5bd1e995) >>> 0).slice(0, 4)}`; };

/** Also for a demo that was opened before it had pictures. True when something was added. */
export function seedScans(db: Row, today: string): boolean {
  const scans: Row[] = (db.scans ??= []), had = scans.length;
  for (const [n, m] of MADE.entries()) {
    const seen = db.encounters.filter((e: Row) => e.patient_id === m.pid && ["signed", "billed"].includes(e.status) && e.date_of_service < today).sort((a: Row, b: Row) => a.created_at.localeCompare(b.created_at));
    const e = m.visit === "today" ? db.encounters.find((x: Row) => x.patient_id === m.pid && x.date_of_service === today && x.status !== "cancelled") : seen[m.visit ?? 0];
    if (!e || m.visit !== "today" && scans.some((s) => s.file === m.file)) continue;
    const id = idOf(m.file, e.date_of_service, "study");
    if (scans.some((s) => s.study_id === id)) continue;
    // taken a few minutes after they came, each at its own moment
    const at = new Date(Date.parse(e.created_at) - (m.before ?? 0) * 1440 * MIN + (m.visit === "today" ? 3 * MIN : -20 * MIN) + n * 1000).toISOString();
    scans.push({ study_id: id, instance_id: idOf(m.file, e.date_of_service, "picture"), file: m.file, patient_id: m.pid, encounter_id: m.before ? null : e.encounter_id, kind: m.kind, eye: m.eye, description: m.before ? ELSEWHERE : null, study_at: at, created_at: at,
      interpretation: m.read ?? null, reviewed_at: m.read ? new Date(Date.parse(at) + 2 * MIN).toISOString() : null, read_revision: m.read ? 1 : null });
  }
  return scans.length > had;
}

/** One study as GET /imaging/{id} gives it (backend/app/imaging.py, studies). iso: a moment as the server's database gives it. */
export function studyOf(db: Row, s: Row, iso: (t: string) => string): Row {
  const { file, instance_id, ...row } = s, size = (SIZES as Record<string, any>)[file] ?? { width: 850, height: 1100 }, e = db.encounters.find((x: Row) => x.encounter_id === s.encounter_id), t = (x: string | null | undefined) => (x ? iso(x) : null);
  const by = s.read_revision ? "Dr. Demo Provider" : null, read = s.read_revision ? "current" : "none", modality = MODALITY[s.kind] ?? "OP";
  return { ...row, modality, study_at: t(s.study_at), study_local: null, created_at: t(s.created_at), reviewed_at: t(s.reviewed_at), image_revision: 1, read_outdated_at: null, no_images_reason: null, provenance: {}, accession_number: null, study_instance_uid: null,
    date_of_service: e?.date_of_service ?? null, encounter_status: e?.status ?? null, read_after_signing: !!(s.reviewed_at && e?.signed_at && s.reviewed_at > e.signed_at), ordering_provider: null, created_by_name: s.sheets ? "Fran Frontdesk" : "Tia Technician", reviewed_by_name: by, status: "available", read: read === "current", read_status: read,
    has_images: true, no_images_left: false, reads: s.read_revision ? [{ read_id: s.study_id, study_id: s.study_id, image_revision: 1, kind: "read", interpretation: s.interpretation, reason: null, reviewed_by_name: by, recorded_at: t(s.reviewed_at) }] : [],
    instances: (s.sheets ?? [{ instance_id }]).map((one: Row, i: number) => ({ instance_id: one.instance_id, study_id: s.study_id, status: "stored", ...(s.sheets ? { format: "png", content_type: "image/png" } : { format: "dicom", content_type: "application/dicom" }), laterality: s.eye, laterality_source: "file", acquired_local: null, created_at: t(s.created_at), created_by_name: s.sheets ? "Fran Frontdesk" : "Tia Technician", replaces: null, removed_at: null, removed_reason: null,
      size_bytes: null, sha256: "", file_deletion: null, has_preview: true, preview_note: "made-up picture", identity_check: "match", identity_detail: {},
      metadata: { Modality: modality, Rows: size.height, Columns: size.width, ...(size.mm && { PixelSpacingMm: size.mm }), ...(size.nominal && { PixelSpacingNominal: true }), ...(size.words && { VisualField: size.words }) } })) };
}
/** What the made-up field machine wrote into its files (backend/app/glance.py, field_files). */
export const fieldFiles = (studies: Row[]): Row[] => studies.flatMap((s) => s.instances.filter((i: Row) => s.kind === "visual_field" && i.metadata.VisualField).map((i: Row) => ({ eye: i.laterality, on: localDay(s.study_at), line: i.metadata.VisualField })));
const localDay = (at: string) => new Date(at).toLocaleDateString("sv");
export const fileOf = (db: Row, instance: string): string | null => { const s = (db.scans ?? []).find((x: Row) => x.instance_id === instance || x.sheets?.some((y: Row) => y.instance_id === instance)), one = s?.sheets?.find((y: Row) => y.instance_id === instance); return one ? sheet(one.paper, one.page) : s ? `/scans/${s.file}.webp` : null; };
