// Demo backend that runs in the browser (NEXT_PUBLIC_DEMO=1): the same endpoints as the FastAPI app,
// kept in localStorage with made-up patients. Used for the public demo site, which has no server.
// Everything a doctor's note goes through (note maker, questions, drug checks, codes, what signing refuses and derives) is backend/app itself, run in the
// browser (lib/demo_engine.ts); this file stores the clinic and mirrors the rest (schedule, tasks, claims, payments) in simplified form. It has none of the
// real safeguards (RLS, audit log, real MFA): there is nothing to protect.
export const KEY = "aetheris-demo-v3";
const OLD_KEY = "aetheris-demo-v2";   // its drafts came from the demo's former note maker
const pad = (n: number) => String(n).padStart(2, "0");
const ymd = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const today = () => ymd(new Date());
const addDays = (n: number, from = new Date()) => { const d = new Date(from); d.setDate(d.getDate() + n); return d; };
const now = () => new Date().toISOString();
const uid = () => uuid();

type Row = Record<string, any>;
import { suits } from "@/lib/waiting";
import { doneToday, NEEDS_DRUG } from "./encounter/treatments";
import { detailText } from "./api";
import { engine, engineState, notKept, warm } from "./demo_engine";
import { uuid } from "./encounter/drafts";
import { find, near } from "./demo_patients";
import { askGeneral, consentData, liveCode, openForms, seedConsents, visitHere, type DemoConsents } from "./demo_consents";
import { isOperation, KEYS, notNeeded, putRow, seedSurgery, surgData } from "./demo_surgery";
import { fileOf, fieldFiles, seedScans, studyOf } from "./demo_scans";
import { papers as demoPapers, seedPapers } from "./demo_papers";
import { changeStock, doseBack, drawnFor, givenOf, linkDose, openStock, seedStock, shelf, type DemoStock } from "./demo_stock";
import { remind, texts as textsOf } from "@/lib/demo_reminders";
import { gaveBack, kept as bookingKept, LENGTHS, seedBookings, waiting, week } from "@/lib/demo_booking";
import type { Hours } from "@/lib/hours";
import { ownerNumbers } from "@/lib/demo_reports";
import { qualityScores } from "@/lib/demo_quality";
import { BY_STAFF, seedOnline } from "@/lib/demo_online";
import { brought, notCome, portalRoutes, seedPortal } from "@/lib/demo_portal";
import { usualRows } from "@/lib/demo_usual";
import { costRoutes, seedPlan } from "@/lib/demo_estimates";
import { feedbackOf, feedbackRoutes, mine as aboutFeedback, seedFeedback, type DemoFeedback } from "@/lib/demo_feedback";
import { glassesRoutes, seedGlasses, type DemoGlasses } from "@/lib/demo_glasses";
type Db = Record<"patients" | "encounters" | "appointments" | "eligibility" | "allergies" | "medications" | "problems" |
  "notes" | "tasks" | "recalls" | "claims", Row[]> & { findings: Record<string, Row>; meta?: { days: string[]; rules?: Row }; portal?: { off?: boolean; accounts: Row[]; releases: Row[]; forms: Row[]; pages: Row[] }; freed?: Row[]; booked?: boolean; texts?: Row[]; no_texts?: Record<string, string>; texts_off?: boolean; texts_day?: string; payments?: Row[]; estimates?: Row[]; plans?: Row[]; treatments?: Row[]; scans?: Row[]; papers?: Row[]; stock?: DemoStock; glasses?: DemoGlasses; feedback?: DemoFeedback; consents?: DemoConsents; prescriptions?: Row[]; asked?: Row[]; allergies_off?: Row[]; drafts?: Row[]; kept?: Record<string, Row[]>; next?: Row[]; own_plans?: Row[]; surgeries?: Row[]; surgery_entries?: Row[]; center_off?: boolean; op_day?: string; operative_notes?: Row[]; lens_plans?: Row[]; lens_checks?: Row[]; tablets?: Row[]; histories?: Row[]; tablet_off?: boolean; moved?: Record<string, { version: number; revision: number }>; words?: Record<string, { words: string; draft_version: number; revision: number; saved_at: string | null }>; away?: Record<string, { at: string; gone: { words: string; to: string }[] }>; off_by?: Record<string, string>; checked?: Record<string, { key: string; found: Row }>; bodies?: Record<string, { key: string; version: number; body: Row }> };   // drafts: the newest working copy of each visit; moved: the highest numbers of notes and working copies that went to another patient's visit; bodies: the server's last answer about it
const USERS = ["provider", "technician", "frontdesk", "biller", "admin"].map((r) => ({
  user_id: "u-" + r, email: `${r}@demo.example`, role: r,
  full_name: { provider: "Dr. Demo Provider", technician: "Tia Technician", frontdesk: "Fran Frontdesk", biller: "Bo Biller", admin: "Ann Admin" }[r]!,
}));
const PROVIDER = "u-provider";

// ---- the made-up clinic ----
// Every patient, history entry and visit is fictional. Two layers:
//   1. PATIENTS: the chart of each fictional patient (allergies, medications, problems, earlier signed visits). Added
//      once per patient id, so a browser that already has the demo keeps everything it created and gains new patients.
//   2. TODAY: a clinic day for the browser's LOCAL date (arrivals, finished intakes, one signed visit, later bookings).
//      Added once per date (db.meta.days), so coming back tomorrow (or after a week) opens a full clinic again, while
//      earlier days' visits, notes and claims stay in each chart. A patient who already has a visit or booking today
//      (made by hand in this browser) is skipped, so nothing is duplicated or overwritten.
// Production never runs this file: it is the in-browser backend of NEXT_PUBLIC_DEMO=1 only.
type Hist = { days: number; reason: string; findings: Row; codes?: [string, string, string][]; secs?: number };
type Pt = { id: string; first: string; last: string; dob: string; sex: string; insured?: boolean; language?: string; needs_interpreter?: boolean;
  allergies?: [string, string, string][]; meds?: [string, string, string][]; problems?: [string, string, string, number?][]; history?: Hist[] };
const PATIENTS: Pt[] = [
  { id: "p0", first: "Ada", last: "Synthetic", dob: "1957-03-14", sex: "F", allergies: [["sulfa", "rash", "moderate"]],
    meds: [["latanoprost 0.005%", "OU", "1 drop qHS"]], problems: [["H40.1130", "Primary open-angle glaucoma, stage unspecified", "OU"]],
    history: [{ days: 91, reason: "glaucoma follow-up", secs: 52, codes: [["H40.1130", "Primary open-angle glaucoma, stage unspecified", "OU"]],
      findings: { va_sc_od: "20/25", va_sc_os: "20/30", iop_od: 19, iop_os: 18, optic_nerve_od: "0.6 cup, intact rim", optic_nerve_os: "0.65 cup, intact rim",
        assessment_text: "POAG OU, stable", plan_text: "continue latanoprost OU qHS, return 3 months" } },
      ...([[182, 17, 17], [274, 18, 15]] as const).map(([days, iop_od, iop_os]) => ({ days, reason: "glaucoma follow-up", secs: 50, findings: { va_sc_od: "20/25", va_sc_os: "20/30", iop_od, iop_os,
        assessment_text: "POAG OU, stable", plan_text: "continue latanoprost OU qHS, return 3 months" } }))] },
  { id: "p1", first: "Ben", last: "Placeholder", dob: "1949-11-02", sex: "M",
    meds: [["Albuterol inhaler", "NA", "as needed"], ["aflibercept 2 mg intravitreal", "OS", "every 6 weeks in clinic"]],
    problems: [["J45.909", "Asthma", "NA"], ["H35.3221", "Exudative AMD with active CNV", "OS"]],
    history: [{ days: 42, reason: "wet AMD injection visit", secs: 58, codes: [["H35.3221", "Exudative AMD with active choroidal neovascularization", "OS"]],
      findings: { va_sc_od: "20/30", va_sc_os: "20/70", iop_od: 15, iop_os: 17, macula_od: "drusen, no fluid", macula_os: "trace subretinal fluid; OCT CST 312 µm",
        assessment_text: "Exudative AMD OS, improving; dry AMD OD", plan_text: "aflibercept OS today, return 6 weeks with OCT" } }] },
  { id: "p2", first: "Cleo", last: "Mockridge", dob: "1968-06-21", sex: "F", allergies: [["penicillin", "hives", "moderate"]],
    meds: [["metformin 1000 mg", "NA", "twice daily"], ["lisinopril 10 mg", "NA", "daily"]],
    problems: [["E11.9", "Type 2 diabetes without complications (since 2011)", "NA"]],
    history: [{ days: 364, reason: "diabetic eye exam", secs: 61, codes: [["E11.9", "Type 2 diabetes without complications", "NA"]],
      findings: { va_sc_od: "20/20", va_sc_os: "20/25", iop_od: 16, iop_os: 16, macula_od: "flat, no edema", macula_os: "flat, no edema", periphery_od: "few dot hemorrhages", periphery_os: "flat, no hemorrhages",
        assessment_text: "Mild nonproliferative diabetic retinopathy OD, no macular edema OU; last A1c 7.8%", plan_text: "dilated exam yearly, return 12 months" } }] },
  { id: "p3", first: "Dev", last: "Fakeworth", dob: "1975-01-30", sex: "M", problems: [["H52.13", "Myopia, high (-6.00 OU)", "OU"], ["E11.9", "Type 2 diabetes mellitus without complications", "NA"]] },
  { id: "p4", first: "Eve", last: "Testova", dob: "1983-09-09", sex: "F", insured: false, meds: [["preservative-free artificial tears", "OU", "4 times daily"]],
    problems: [["H04.123", "Dry eye syndrome", "OU"]],
    history: [{ days: 196, reason: "dry eye", secs: 44, codes: [["H04.123", "Dry eye syndrome", "OU"]],
      findings: { va_cc_od: "20/20", va_cc_os: "20/20", cornea_od: "inferior punctate staining", cornea_os: "trace punctate staining", assessment_text: "Dry eye OU, TBUT 6 s",
        plan_text: "preservative-free tears OU qid, warm compresses, return 6 months" } }] },
  { id: "p5", first: "Gus", last: "Exampleton", dob: "1954-08-03", sex: "M",
    meds: [["tamsulosin 0.4 mg", "NA", "daily (floppy-iris risk at surgery)"], ["aspirin 81 mg", "NA", "daily"]],
    problems: [["H25.13", "Age-related nuclear cataract", "OU"]],
    history: [{ days: 380, reason: "annual eye exam", secs: 50, codes: [["H25.13", "Age-related nuclear cataract", "OU"]],
      findings: { va_sc_od: "20/40", va_sc_os: "20/25", iop_od: 16, iop_os: 15, lens_od: "2+ nuclear sclerosis", lens_os: "1+ nuclear sclerosis",
        assessment_text: "Nuclear cataract OU, OD worse", plan_text: "update glasses, return 12 months or sooner if glare worsens" } }] },
  { id: "p6", first: "Hana", last: "Samplewood", dob: "1960-05-27", sex: "F", allergies: [["codeine", "nausea", "mild"]],
    meds: [["prednisolone acetate 1%", "OD", "1 drop 4 times daily"], ["moxifloxacin 0.5%", "OD", "1 drop 4 times daily"]],
    problems: [["Z96.1", "Pseudophakia, cataract surgery yesterday", "OD"], ["H25.12", "Age-related nuclear cataract", "OS"]],
    history: [{ days: 15, reason: "pre-operative cataract visit", secs: 57, codes: [["H25.11", "Age-related nuclear cataract", "OD"]],
      findings: { va_sc_od: "20/80", va_sc_os: "20/30", iop_od: 15, iop_os: 15, lens_od: "3+ nuclear sclerosis", lens_os: "1+ nuclear sclerosis",
        assessment_text: "Visually significant cataract OD", plan_text: "phaco + IOL OD scheduled; post-op day 1 visit" } }] },
  { id: "p7", first: "Ivy", last: "Mockley", dob: "1945-12-11", sex: "F", meds: [["timolol 0.5%", "OU", "1 drop twice daily"]],
    problems: [["H40.013", "Open angle with borderline findings, low risk", "OU"]] },
  { id: "p8", first: "Lena", last: "Sampleton", dob: "1964-02-18", sex: "F", language: "Spanish", needs_interpreter: true },
  { id: "p9", first: "Omar", last: "Testwell", dob: "1951-07-07", sex: "M", allergies: [["povidone-iodine", "skin irritation", "mild"]],
    meds: [["AREDS2 vitamins", "NA", "twice daily"], ["faricimab 6 mg intravitreal", "OD", "every 8 weeks in clinic"], ["apixaban 5 mg", "NA", "twice daily"]],
    problems: [["H35.3211", "Exudative AMD with active CNV", "OD"], ["H35.3122", "Nonexudative AMD, intermediate dry stage", "OS"], ["I48.91", "Atrial fibrillation", "NA"]],
    history: [{ days: 56, reason: "wet AMD injection visit OD", secs: 63, codes: [["H35.3211", "Exudative AMD with active choroidal neovascularization", "OD"]],
      findings: { va_sc_od: "20/60", va_sc_os: "20/25", iop_od: 16, iop_os: 15, macula_od: "intraretinal fluid; OCT CST 344 µm", macula_os: "intermediate drusen, no fluid",
        assessment_text: "Exudative AMD OD, fluid decreasing; dry AMD OS", plan_text: "faricimab OD today, extend to 8 weeks, return with OCT" } }] },
  // the visit assistant has the most to say here (seedNora: what happened between her visits)
  { id: "p10", first: "Nora", last: "Examplewood", dob: "1958-10-02", sex: "F", allergies: [["penicillin", "rash", "moderate"]],
    problems: [["H40.1131", "Primary open-angle glaucoma, mild stage", "OU"], ["Z96.1", "Artificial lens after cataract surgery", "OS"], ["M06.9", "Rheumatoid arthritis", "NA"]],
    history: [...([[104, 16, 15, "Mild glaucoma both eyes, pressure controlled", "continue latanoprost both eyes at bedtime, return in 3 months"], [290, 17, 16, "Mild glaucoma both eyes, timolol burns", "stop timolol, continue latanoprost both eyes at bedtime, return in 6 months"],
      [470, 21, 20, "Mild glaucoma both eyes", "start latanoprost both eyes at bedtime, return in 6 months"]] as const).map(([days, iop_od, iop_os, assessment_text, plan_text]) => ({ days, reason: "glaucoma follow-up", secs: 49, codes: [["H40.1131", "Primary open-angle glaucoma, mild stage", "OU"]] as [string, string, string][],
      findings: { va_sc_od: "20/25", va_sc_os: "20/20", iop_od, iop_os, cornea_od: "clear", cornea_os: "clear", lens_od: "1+ nuclear sclerosis", lens_os: "artificial lens, clear", optic_nerve_od: "0.6 cup, intact rim", optic_nerve_os: "0.55 cup, intact rim", assessment_text, plan_text } }))] },
  // four years of glaucoma and of wet macular degeneration, for the overview of the chart (components/encounter/Glance.tsx; seedWalter adds the drops and treatments)
  { id: "p11", first: "Walter", last: "Fictionby", dob: "1948-04-19", sex: "M", allergies: [["sulfa", "hives", "moderate"]],
    problems: [["H40.1112", "Primary open-angle glaucoma, right eye, moderate stage", "OD", 1462], ["H40.1121", "Primary open-angle glaucoma, left eye, mild stage", "OS", 1462], ["H35.3112", "Nonexudative AMD, intermediate dry stage", "OD", 820], ["H35.3221", "Exudative AMD with active CNV", "OS", 820]],
    history: WALTER().map(([days, reason, iop_od, iop_os, va_sc_od, va_sc_os, more, assessment_text, plan_text]) => ({ days, reason, secs: 52, findings: { va_sc_od, va_sc_os, iop_od, iop_os, ...more, assessment_text, plan_text },
      codes: [["H40.1112", "Primary open-angle glaucoma, right eye, moderate stage", "OD"], ["H40.1121", "Primary open-angle glaucoma, left eye, mild stage", "OS"], ...(days <= 820 ? [["H35.3221", "Exudative AMD with active choroidal neovascularization", "OS"]] : [])] as [string, string, string][] })) },
  { id: "p12", first: "Hugo", last: "Pretendly", dob: "1950-02-11", sex: "M", allergies: [["latex", "rash", "mild"]],      // operated on today (lib/demo_surgery.ts)
    meds: [["tamsulosin 0.4 mg", "NA", "once daily"], ["apixaban 5 mg", "NA", "twice daily"]], problems: [["H25.11", "Age-related nuclear cataract", "OD"]],
    history: [{ days: 20, reason: "cataract evaluation", secs: 54, codes: [["H25.11", "Age-related nuclear cataract", "OD"]],
      findings: { va_sc_od: "20/80", va_sc_os: "20/25", iop_od: 15, iop_os: 14, lens_od: "3+ nuclear sclerosis", lens_os: "trace nuclear sclerosis",
        assessment_text: "Visually significant cataract OD, glare at night", plan_text: "Cataract surgery right eye. Aim for near plano." } }] },
  // the special exams (components/encounter/SpecialExam.tsx): a small child whose eyes cross, a drooping lid, somebody who asks about laser vision correction
  { id: "p13", first: "Milo", last: "Madeupson", dob: "2023-02-11", sex: "M", problems: [["H50.43", "Accommodative component in esotropia", "NA", 190], ["H53.032", "Strabismic amblyopia, left eye", "OS", 190]],
    history: [{ days: 190, reason: "eyes cross since last winter", secs: 58, codes: [["H50.43", "Accommodative component in esotropia", "NA"], ["H53.032", "Strabismic amblyopia, left eye", "OS"]],
      findings: { va_sc_od: "CSM", va_sc_os: "CSNM", cornea_od: "clear", cornea_os: "clear", lens_od: "clear", lens_os: "clear", refraction_od: "+4.00", refraction_os: "+4.50", test_results: "Without glasses, ET 30 at distance, ET 40 at near.", assessment_text: "Accommodative esotropia with amblyopia, left eye", plan_text: "glasses full time, return in 3 months" } },
    { days: 91, reason: "crossed eyes, first check with glasses", secs: 51, codes: [["H50.43", "Accommodative component in esotropia", "NA"], ["H53.032", "Strabismic amblyopia, left eye", "OS"]],
      findings: { va_cc_od: "CSM", va_cc_os: "CSNM", test_results: "With glasses, ET 14 at distance, ET 18 at near. Inferior oblique overaction 2+ both eyes.", assessment_text: "Accommodative esotropia with amblyopia, left eye, better with glasses", plan_text: "glasses full time, patch the right eye 2 hours a day, return in 3 months" } }] },
  { id: "p14", first: "Greta", last: "Makebelieve", dob: "1954-09-27", sex: "F", insured: true, problems: [["H25.13", "Age-related nuclear cataract, bilateral", "OU", 400]],
    history: [{ days: 400, reason: "eye exam", secs: 44, codes: [["H25.13", "Age-related nuclear cataract, bilateral", "OU"]], findings: { va_cc_od: "20/25", va_cc_os: "20/25", iop_od: 15, iop_os: 15, lens_od: "1+ nuclear sclerosis", lens_os: "1+ nuclear sclerosis", special_tests: "MRD1 3 right, 4 left.", assessment_text: "Mild cataract both eyes", plan_text: "return in one year" } }] },
  { id: "p15", first: "Theo", last: "Inventley", dob: "1997-05-06", sex: "M" },
  { id: "p16", first: "Selma", last: "Fableworth", dob: "1951-08-09", sex: "F", allergies: [["penicillin", "hives", "moderate"]],      // operated on today, has just come in (lib/demo_surgery.ts)
    meds: [["semaglutide 1 mg", "NA", "once a week"], ["lisinopril 10 mg", "NA", "once daily"]], problems: [["H25.12", "Age-related nuclear cataract", "OS"]],
    history: [{ days: 16, reason: "cataract evaluation", secs: 52, codes: [["H25.12", "Age-related nuclear cataract", "OS"]],
      findings: { va_sc_od: "20/30", va_sc_os: "20/70", iop_od: 16, iop_os: 15, lens_od: "1+ nuclear sclerosis", lens_os: "3+ nuclear sclerosis",
        assessment_text: "Visually significant cataract OS", plan_text: "Cataract surgery left eye. Aim for near plano." } }] },
];
// His visits: days ago, reason, pressure and vision (right, left), what was seen, assessment, plan. Made up, like everything here.
type Seen = [number, string, number, number, string, string, Row, string, string];
function WALTER(): Seen[] {
  const g = "glaucoma follow-up", inj = "wet AMD injection visit, left eye", dry = "drusen, no fluid";
  return [
    [1462, "new patient: told of high eye pressure", 27, 25, "20/25", "20/25", { optic_nerve_od: "0.65 cup, inferior thinning, average RNFL 82 µm", optic_nerve_os: "0.55 cup, intact rim, average RNFL 91 µm", visual_fields_od: "early superior arcuate defect, 24-2 MD -3.1 dB", visual_fields_os: "full, 24-2 MD -0.8 dB", macula_od: "few drusen", macula_os: "drusen", test_results: "Corneal thickness 548 µm right, 551 µm left. Gonioscopy open to ciliary body band both eyes." }, "Primary open angle glaucoma both eyes", "start latanoprost both eyes at bedtime, return in 3 months"],
    [1371, g, 21, 19, "20/25", "20/25", { optic_nerve_od: "0.65 cup, inferior thinning", optic_nerve_os: "0.55 cup, intact rim" }, "Glaucoma both eyes, pressure lower on latanoprost", "continue latanoprost, return in 6 months with a visual field"],
    [1189, g, 20, 18, "20/25", "20/25", { optic_nerve_od: "0.65 cup, inferior thinning, average RNFL 81 µm", optic_nerve_os: "0.55 cup, intact rim, average RNFL 90 µm", visual_fields_od: "superior arcuate defect, 24-2 MD -3.4 dB", visual_fields_os: "full, 24-2 MD -1.0 dB", macula_od: "drusen", macula_os: "drusen" }, "Glaucoma both eyes", "continue latanoprost, return in 6 months"],
    [1006, g, 23, 19, "20/25", "20/30", { optic_nerve_od: "0.7 cup, inferior thinning, average RNFL 78 µm", optic_nerve_os: "0.55 cup, intact rim", visual_fields_od: "superior arcuate defect, 24-2 MD -4.2 dB", visual_fields_os: "full, 24-2 MD -1.1 dB" }, "Glaucoma both eyes, right eye above where we want it", "add timolol 0.5% both eyes twice a day, return in 3 months"],
    [911, g, 17, 16, "20/25", "20/30", { optic_nerve_od: "0.7 cup, inferior thinning", optic_nerve_os: "0.55 cup, intact rim" }, "Glaucoma both eyes, pressure lower with timolol", "continue latanoprost and timolol, return in 4 months"],
    [820, "straight lines look bent, left eye", 17, 17, "20/25", "20/100", { macula_od: dry, macula_os: "subretinal fluid, small hemorrhage, CST 428 µm" }, "New wet macular degeneration left eye", "aflibercept left eye today, return in 4 weeks"],
    [792, inj, 16, 17, "20/25", "20/80", { macula_os: "subretinal fluid, CST 371 µm" }, "Wet macular degeneration left eye", "aflibercept left eye today, return in 4 weeks"],
    [764, inj, 17, 16, "20/25", "20/60", { macula_os: "trace subretinal fluid, CST 322 µm" }, "Wet macular degeneration left eye", "aflibercept left eye today, return in 6 weeks"],
    [722, inj, 18, 16, "20/25", "20/50", { macula_od: dry, macula_os: "dry, CST 284 µm" }, "Wet macular degeneration left eye", "aflibercept left eye today, return in 8 weeks"],
    [666, inj, 24, 17, "20/30", "20/50", { macula_os: "dry, CST 279 µm", optic_nerve_od: "0.7 cup, inferior notch", optic_nerve_os: "0.55 cup, intact rim" }, "Wet macular degeneration left eye; pressure right eye 24", "aflibercept left eye today, return in 2 weeks for the pressure"],
    [652, g, 29, 17, "20/30", "20/50", { optic_nerve_od: "0.75 cup, inferior notch, disc hemorrhage inferotemporal, average RNFL 71 µm", optic_nerve_os: "0.55 cup, intact rim, average RNFL 89 µm", visual_fields_od: "dense superior arcuate defect, nasal step, 24-2 MD -6.3 dB", visual_fields_os: "full, 24-2 MD -1.2 dB" }, "Glaucoma right eye, pressure 29 on two drops", "SLT right eye today, return in 6 weeks"],
    [610, inj, 19, 16, "20/30", "20/70", { macula_od: dry, macula_os: "subretinal fluid, CST 356 µm" }, "Wet macular degeneration left eye, fluid again after 8 weeks", "aflibercept left eye today, return in 6 weeks"],
    [568, inj, 18, 16, "20/30", "20/60", { macula_os: "subretinal fluid, CST 338 µm" }, "Wet macular degeneration left eye; slow pulse on timolol", "change to faricimab left eye today, stop timolol, start brimonidine right eye twice a day, return in 4 weeks"],
    [540, inj, 17, 17, "20/30", "20/50", { macula_os: "trace subretinal fluid, CST 301 µm" }, "Wet macular degeneration left eye", "faricimab left eye today, return in 4 weeks"],
    [512, inj, 16, 17, "20/30", "20/50", { macula_od: dry, macula_os: "dry, CST 276 µm" }, "Wet macular degeneration left eye", "faricimab left eye today, return in 8 weeks"],
    [456, inj, 16, 16, "20/30", "20/40", { macula_os: "dry, CST 268 µm", optic_nerve_od: "0.75 cup, inferior notch, average RNFL 70 µm", optic_nerve_os: "0.55 cup, intact rim, average RNFL 89 µm", visual_fields_od: "dense superior arcuate defect, nasal step, 24-2 MD -6.5 dB", visual_fields_os: "full, 24-2 MD -1.4 dB" }, "Glaucoma both eyes; wet macular degeneration left eye", "faricimab left eye today, return in 10 weeks"],
    [386, inj, 15, 16, "20/30", "20/40", { macula_od: dry, macula_os: "dry, CST 265 µm" }, "Wet macular degeneration left eye", "faricimab left eye today, return in 12 weeks"],
    [302, inj, 16, 15, "20/30", "20/40", { macula_os: "dry, CST 270 µm", optic_nerve_od: "0.75 cup, inferior notch", optic_nerve_os: "0.6 cup, intact rim" }, "Glaucoma both eyes; wet macular degeneration left eye", "faricimab left eye today, return in 14 weeks with a visual field"],
    [204, inj, 15, 16, "20/30", "20/40", { macula_od: dry, macula_os: "dry, CST 264 µm", optic_nerve_od: "0.75 cup, inferior notch, average RNFL 70 µm", optic_nerve_os: "0.6 cup, intact rim, average RNFL 87 µm", visual_fields_od: "dense superior arcuate defect, nasal step, 24-2 MD -6.4 dB", visual_fields_os: "full, 24-2 MD -1.3 dB" }, "Glaucoma both eyes; wet macular degeneration left eye", "faricimab left eye today, return in 14 weeks"],
    [106, inj, 16, 15, "20/30", "20/40", { macula_od: dry, macula_os: "dry, CST 262 µm", optic_nerve_od: "0.75 cup, inferior notch", optic_nerve_os: "0.6 cup, intact rim" }, "Glaucoma both eyes; wet macular degeneration left eye", "faricimab left eye today, return in 15 weeks with a visual field"],
  ];
}
export const ASSISTANT_PATIENT = "p10";
// One clinic day. ago = minutes since arrival (intake = minutes since the technician finished; none = still in intake);
// later = minutes from now for a booking nobody has checked in yet; signed = seen and signed earlier today.
type Visit = { pid: string; reason: string; ago?: number; intake?: number; later?: number; signed?: boolean; tech?: Row };
const DAY: Visit[] = [
  { pid: "p7", reason: "glaucoma suspect, visual field review", ago: 150, intake: 135, signed: true, tech: { va_sc_od: "20/25", va_sc_os: "20/25", iop_od: 20, iop_os: 19 } },
  { pid: "p0", reason: "glaucoma follow-up", ago: 52, intake: 38, tech: { va_sc_od: "20/25", va_sc_os: "20/40", iop_od: 18, iop_os: 21, pupils_od: "PERRL", pupils_os: "PERRL, no APD" } },
  { pid: "p9", reason: "wet AMD injection visit OD", ago: 44, intake: 29, tech: { va_sc_od: "20/50", va_sc_os: "20/25", iop_od: 15, iop_os: 16, pupils_od: "PERRL", pupils_os: "PERRL" } },
  { pid: "p6", reason: "post-op day 1, cataract surgery OD", ago: 36, intake: 22, tech: { va_sc_od: "20/40", va_sc_os: "20/30", iop_od: 24, iop_os: 15 } },
  { pid: "p2", reason: "diabetic eye exam", ago: 30, intake: 14, tech: { va_sc_od: "20/20", va_sc_os: "20/30", iop_od: 16, iop_os: 17, pupils_od: "PERRL", pupils_os: "PERRL" } },
  { pid: "p5", reason: "cataract evaluation, glare driving at night", ago: 21, intake: 6, tech: { va_sc_od: "20/60", va_sc_os: "20/30", iop_od: 17, iop_os: 16 } },
  { pid: "p10", reason: "glaucoma follow-up", ago: 18, intake: 4, tech: { va_sc_od: "20/30", va_sc_os: "20/20", iop_od: 28, iop_os: 16, pupils_od: "PERRL", pupils_os: "PERRL" } },
  { pid: "p11", reason: "wet AMD injection visit, left eye, and visual field", ago: 15, intake: 3, tech: { va_sc_od: "20/30", va_sc_os: "20/40", iop_od: 16, iop_os: 15, pupils_od: "PERRL", pupils_os: "PERRL" } },
  { pid: "p13", reason: "crossed eyes, check with glasses", ago: 14, intake: 3, tech: { va_cc_od: "CSM", va_cc_os: "CSM" } },
  { pid: "p14", reason: "droopy right upper lid", ago: 13, intake: 2, tech: { va_cc_od: "20/25", va_cc_os: "20/25", iop_od: 15, iop_os: 16, pupils_od: "PERRL", pupils_os: "PERRL",
    special_tests: "MRD1 1 right, 4 left.\nPalpebral fissure 6 right, 9 left.\nLevator function 13 right, 15 left.\nLid crease 11 right, 8 left.\nLagophthalmos none both eyes." } },
  { pid: "p15", reason: "LASIK evaluation", ago: 12, intake: 2, tech: { va_sc_od: "20/400", va_sc_os: "20/400", va_cc_od: "20/20", va_cc_os: "20/25", iop_od: 14, iop_os: 14,
    special_tests: "Keratometry 44.5 / 46.2 right, 44.0 / 47.8 left.\nK max 47.1 right, 50.6 left.\nPachymetry 522 right, 482 left.\nDark pupils 6.5 both eyes.\nContact lenses out for 2 weeks." } },
  { pid: "p4", reason: "dry eye, burning OU", ago: 12 },
  { pid: "p3", reason: "new floaters OD", ago: 4 },
  { pid: "p1", reason: "wet AMD injection visit", later: 5 },     // at the front desk now: check-in, then intake (the demo's walk-through)
  { pid: "p8", reason: "new patient: blurry near vision", later: 40 },
];
const startOfToday = () => { const d = new Date(); d.setHours(0, 0, 0, 0); return d.getTime(); };
// a moment `min` minutes from now, kept inside today (a demo opened just after midnight still gets today's date)
const todayAt = (min: number, k: number) => new Date(Math.min(Math.max(Date.now() + min * 60000, startOfToday() + (k + 1) * 60000), startOfToday() + 86340000 - k * 60000)).toISOString();

function addPatient(db: Db, p: Pt) {
  if (db.patients.some((x) => x.patient_id === p.id)) return;
  db.patients.push({ patient_id: p.id, first_name: p.first, last_name: p.last, dob: p.dob, sex: p.sex, language: p.language ?? null, needs_interpreter: p.needs_interpreter ?? null, phone: `214-555-01${p.id.slice(1).padStart(2, "0")}`,
    insurance_payer_id: "DEMO-PAYER", insurance_member_id: p.insured === false ? null : "M-000-" + p.first, created_at: now() });
  const old = (d: number) => addDays(-d).toISOString();
  for (const [substance, reaction, severity] of p.allergies ?? [])
    db.allergies.push({ allergy_id: uid(), patient_id: p.id, substance, reaction, severity, source: "frontdesk", recorded_at: old(400) });
  for (const [name, eye, sig] of p.meds ?? [])
    db.medications.push({ med_id: uid(), patient_id: p.id, name, eye, sig, status: "active", erx_status: "n/a", source: "signed visit", recorded_at: old(120) });
  for (const [i, [code, description, eye, since]] of (p.problems ?? []).entries())      // a second apart: a list has one order, here and on the server
    db.problems.push({ problem_id: uid(), patient_id: p.id, code, description, eye, status: "active", source: "signed visit", recorded_at: new Date(Date.parse(old(since ?? 400)) + i * 1000).toISOString() });
  for (const h of p.history ?? []) {
    const at = old(h.days), e = { encounter_id: uid(), patient_id: p.id, provider_id: PROVIDER, date_of_service: ymd(addDays(-h.days)), status: "billed",
      chief_complaint: h.reason, created_at: at, signed_at: at, intake_done_at: at, physician_seconds: h.secs ?? 55, edits: 1, uncertain_count: 0 };
    db.encounters.push(e);
    db.findings[e.encounter_id] = h.findings;
    db.notes.push({ note_id: uid(), encounter_id: e.encounter_id, version: 1, kind: "signed", content: { findings: h.findings, billing: { visit_code: null, procedures: [], diagnostics: [], ncci_flags: [], icd10_codes: (h.codes ?? []).map(([code, description, eye]) => ({ code, description, eye })) }, orders: [], medications: [], follow_up: null }, created_at: at, transcript: null });
  }
  if (p.id === "p0") db.recalls.push({ recall_id: uid(), patient_id: "p0", due_on: ymd(addDays(-1)), reason: "POAG OU, stable", status: "due", created_at: old(91) });
}

// Injections given: the last one at the demo's own earlier visit, the ones before typed in from another practice. Also added to a demo opened before this existed.
function seedTreatments(db: Db) {
  if (db.treatments) return;
  db.treatments = [];
  for (const [pid, eye, drug, days] of [["p1", "OS", "aflibercept 2 mg (Eylea)", [42, 84, 119]], ["p9", "OD", "faricimab (Vabysmo)", [56, 98, 126, 154]]] as [string, string, string, number[]][])
    days.forEach((d, i) => {
      const e = i ? undefined : db.encounters.find((x) => x.patient_id === pid && ["signed", "billed"].includes(x.status));
      db.treatments!.push({ treatment_id: uid(), patient_id: pid, encounter_id: e?.encounter_id ?? null, code: e ? "67028" : null, name: "Intravitreal injection", eye, drug, lot: null, done_on: e?.date_of_service ?? ymd(addDays(-d)),
        note: e ? null : "at the previous practice", source: e ? "signed visit" : "technician", recorded_by_name: e ? "Dr. Demo Provider" : "Demo Technician", recorded_at: now() });
    });
}

// Between Nora's visits: a drop against pressure that burned and was stopped, a steroid drop from an urgent care, a visit she missed, and a tablet that has been on her list for years.
function seedNora(db: Db) {
  const at = (days: number) => addDays(-days).toISOString(), seen = (days: number) => db.encounters.find((e) => e.patient_id === "p10" && e.date_of_service === ymd(addDays(-days)))!.encounter_id;
  const add = (name: string, eye: string, sig: string, days: number, source: string, more: Row = {}) => db.medications.push({ med_id: uid(), patient_id: "p10", name, eye, sig, status: "active", erx_status: "n/a", source, recorded_at: at(days), ...more });
  add("hydroxychloroquine 200 mg", "NA", "twice daily", 2200, "technician");
  add("timolol 0.5%", "OU", "1 drop twice daily", 700, "technician", { status: "stopped", stopped_at: at(290), stopped_reason: "burning", stopped_encounter: seen(290), stopped_by_name: "Dr. Demo Provider" });
  add("latanoprost 0.005%", "OU", "1 drop at bedtime", 470, "signed visit", { encounter_id: seen(470) });
  add("prednisolone acetate 1%", "OD", "1 drop 4 times daily", 24, "technician");
  db.appointments.push({ appointment_id: uid(), patient_id: "p10", provider_id: PROVIDER, starts_at: at(12), reason: "glaucoma follow-up", status: "no-show", encounter_id: null });
}

// Walter's drops by the days they stood on his list, his laser and his injections, each on the visit where it was done.
function seedWalter(db: Db) {
  const at = (days: number) => addDays(-days).toISOString(), seen = (days: number) => db.encounters.find((e) => e.patient_id === "p11" && e.date_of_service === ymd(addDays(-days)))!.encounter_id;
  const add = (name: string, eye: string, sig: string, days: number, more: Row = {}) => db.medications.push({ med_id: uid(), patient_id: "p11", name, eye, sig, status: "active", erx_status: "n/a", source: "signed visit", recorded_at: at(days), encounter_id: seen(days), ...more });
  add("latanoprost 0.005%", "OU", "1 drop at bedtime", 1462);
  add("timolol 0.5%", "OU", "1 drop twice daily", 1006, { status: "stopped", stopped_at: at(568), stopped_reason: "slow pulse", stopped_encounter: seen(568), stopped_by_name: "Dr. Demo Provider" });
  add("brimonidine 0.2%", "OD", "1 drop twice daily", 568);
}
const WALTERS: [number, string, string, string, string | null][] = [[652, "65855", "Selective laser trabeculoplasty (SLT)", "OD", null],
  ...[820, 792, 764, 722, 666, 610].map((d) => [d, "67028", "Intravitreal injection", "OS", "aflibercept 2 mg (Eylea)"] as [number, string, string, string, string]), ...[568, 540, 512, 456, 386, 302, 204, 106].map((d) => [d, "67028", "Intravitreal injection", "OS", "faricimab (Vabysmo)"] as [number, string, string, string, string])];
function treatWalter(db: Db) {      // after seedTreatments; counted from his first visit, because the demo may be opened again on another day
  const visits = db.encounters.filter((e) => e.patient_id === "p11" && e.status === "billed").sort((a, b) => b.date_of_service.localeCompare(a.date_of_service)), first = visits.at(-1);
  if (!first || db.treatments!.some((t) => t.patient_id === "p11")) return false;
  for (const [days, code, name, eye, drug] of WALTERS) { const e = visits.find((x) => (Date.parse(x.date_of_service) - Date.parse(first.date_of_service)) / 864e5 === 1462 - days);
    if (e) db.treatments!.push({ treatment_id: uid(), patient_id: "p11", encounter_id: e.encounter_id, code, name, eye, drug, lot: null, done_on: e.date_of_service, note: null, source: "signed visit", recorded_by_name: "Dr. Demo Provider", recorded_at: e.signed_at }); }
  return true;
}

function seedToday(db: Db) {
  db.meta ??= { days: [] };
  const d = today(), opened = db.meta.days.includes(d), late = [ASSISTANT_PATIENT, "p11", "p12", "p13", "p14", "p15", "p16"].filter((id) => !db.patients.some((x) => x.patient_id === id));   // a demo that was opened today before these patients existed gets them as well
  if (opened && !late.length) return false;
  for (const p of PATIENTS) addPatient(db, p);
  if (late.includes(ASSISTANT_PATIENT)) seedNora(db);
  if (late.includes("p11")) seedWalter(db);
  DAY.forEach((v, k) => {
    if (opened && !late.includes(v.pid)) return;
    // someone booked or seen today already (in this browser) keeps that visit: no second one
    if (db.appointments.some((a) => a.patient_id === v.pid && ymd(new Date(a.starts_at)) === d) ||
      db.encounters.some((e) => e.patient_id === v.pid && e.date_of_service === d)) return;
    const arrive = v.later != null ? todayAt(v.later, k) : todayAt(-(v.ago ?? 0), k);
    const slot = new Date(arrive); slot.setMinutes(Math.floor(slot.getMinutes() / 15) * 15, 0, 0);
    const a = { appointment_id: uid(), patient_id: v.pid, provider_id: PROVIDER, starts_at: slot.toISOString(), reason: v.reason, status: "scheduled", encounter_id: null };
    db.appointments.push(a);
    const back = db.recalls.filter((r) => r.patient_id === v.pid && r.status === "due" && r.due_on <= d && !r.surgery_id);      // the return visit that was due is this one: booked from it, so nobody is asked about it again
    if (back.length === 1) Object.assign(a, { recall_id: back[0].recall_id }), back[0].status = "scheduled";
    if (v.later != null) return;
    const { encounter: e } = checkIn(db, a);
    e.created_at = arrive;
    if (v.tech) db.findings[e.encounter_id] = { ...v.tech };
    if (v.intake != null) Object.assign(e, { intake_done_at: todayAt(-v.intake, k), status: "in-progress" });
    if (v.signed) {
      const f = Object.assign(db.findings[e.encounter_id], { optic_nerve_od: "0.5 cup, healthy rim", optic_nerve_os: "0.55 cup, healthy rim", visual_fields: "full OU (24-2, reliable)",
        assessment_text: "Glaucoma suspect OU, low risk; fields full, pressure controlled on timolol", plan_text: "continue timolol OU bid, return 6 months with OCT nerve" });
      const at = todayAt(-(v.intake! - 10), k), dx = [{ code: "H40.013", description: "Open angle with borderline findings, low risk", eye: "OU" }];
      const billing = { visit_code: { code: "92014", description: "Eye exam, established patient", modifiers: [] }, procedures: [], diagnostics: [], icd10_codes: dx, ncci_flags: [] };
      db.notes.push({ note_id: uid(), encounter_id: e.encounter_id, version: 1, kind: "signed", transcript: null, created_at: at,
        content: { findings: f, billing, orders: [], medications: [], follow_up: "6 months", recalls_fulfilled: [], acknowledged: [], draft_simulated: true } });
      Object.assign(e, { status: "signed", signed_at: at, physician_seconds: 47, edits: 1, uncertain_count: 0 });
      db.claims.unshift({ claim_id: uid(), encounter_id: e.encounter_id, total_charges: "165.00", cpt_codes: [billing.visit_code], icd10_codes: dx, clearinghouse_status: "queued",
        review_reasons: [], clearinghouse_ref: null, status_detail: null, created_at: at, created: Date.now(), environment: "test", coding_version: "demo-2026.1 (demo subset, not authoritative)" });
    }
  });
  seedTablets(db, !opened);
  if (!opened) db.meta.days.push(d);
  return true;
}

const FOR_STOCK = { uid, now, today, day: (n: number) => ymd(addDays(n)) };
// Health, family and social history of a few patients, and Dev, who has just handed the tablet back: the technician finds his answers waiting.
const SAID = { health: [], health_none: false, eyes: [], eyes_none: false, operations: [], operations_other: "", operations_none: false, family: [], family_none: false, social: { smoking: null, alcohol: null, driving: null }, other: "" };
function seedTablets(db: Db, newDay: boolean) {
  const add = (patient_id: string, days: number, said: Row, lines: [string, string][]) => db.histories!.push({ history_id: uid(), patient_id, checkin_id: null, said: { ...SAID, ...said }, lines, by: "Demo Technician", recorded_at: addDays(-days).toISOString() });      // lines: as checkin_answers.lines writes them (tests/test_demo_engine.py)
  if (!db.histories) {
    db.histories = [];
    add("p0", 274, { family: [{ what: "glaucoma", who: ["mother", "sibling"] }], social: { smoking: "never", alcohol: "some", driving: "yes" }, operations_none: true }, [["Eye operations", "none"], ["Family", "glaucoma (mother, brother or sister)"], ["Smoking", "never"], ["Alcohol", "sometimes"], ["Driving", "yes"]]);
    add("p10", 290, { operations: [{ what: "cataract", eye: "OS" }], family: [{ what: "glaucoma", who: ["father"] }, { what: "blind", who: ["father"] }], social: { smoking: "former", alcohol: "no", driving: "day" } }, [["Eye operations", "cataract surgery, left eye"], ["Family", "glaucoma (father); blindness (father)"], ["Smoking", "not any more"], ["Alcohol", "no"], ["Driving", "only in daylight"]]);
  }
  const t = newDay && db.tablets?.find((x) => x.patient_id === "p3" && !x.answers);
  if (t) Object.assign(t, { opened_at: now(), saved_at: now(), done_at: now(), shown: { from: [], contact: {}, medications: [], allergies: [] }, contact: [], answers: { contact: { phone: "", email: "", address_line: "", city: "", state: "", zip: "", emergency_contact: "", language: "", needs_interpreter: null }, insurance: "same", reason: "Many small black dots in the right eye since Tuesday",
    meds_added: [{ name: "Metformin 500 mg", how: "twice a day", eye: "NA" }, { name: "Lisinopril 10 mg", how: "once a day", eye: "NA" }], meds_off: [], meds_right: true, allergies_added: [{ substance: "Sulfa", reaction: "rash" }], allergies_wrong: [], allergies_right: true,
    history: { ...SAID, health: ["diabetes", "pressure"], eyes_none: true, operations: [{ what: "lasik", eye: "OU" }], family: [{ what: "retina", who: ["sibling"] }], social: { smoking: "never", alcohol: "some", driving: "yes" } } } });
}

/** Eve wears contact lenses: one prescription, of her last signed visit. */
function seedLenses(db: Db) {
  if (db.prescriptions) return false;
  const e = db.encounters.filter((x) => x.patient_id === "p4" && x.signed_at).sort((a, b) => a.date_of_service.localeCompare(b.date_of_service))[0], note = e && db.notes.find((n) => n.encounter_id === e.encounter_id && n.kind === "signed");
  for (const f of e ? [db.findings[e.encounter_id], note?.content.findings].filter(Boolean) : []) for (const k of ["od", "os"]) if (f["va_sc_" + k]) { f["va_cc_" + k] = f["va_sc_" + k]; delete f["va_sc_" + k]; }      // a demo opened before: 20/20 is with her lenses
  const until = e && new Date(e.date_of_service + "T12:00:00"); until?.setFullYear(until.getFullYear() + 1);
  db.prescriptions = e ? [{ rx_id: uid(), encounter_id: e.encounter_id, kind: "contacts", od: { brand: "Acuvue Oasys 2-Week", bc: 8.4, dia: 14, sph: -2.25 }, os: { brand: "Acuvue Oasys 2-Week", bc: 8.4, dia: 14, sph: -2.75 }, replacement: "2 weeks", notes: null, final: true, withdrawn: false, reason: null, pd_mm: null,
    expires_on: ymd(until!), written_by: PROVIDER, created_at: e.signed_at, note_version: 1 }] : [];
  return true;
}

function empty(): Db {
  return { patients: [], encounters: [], appointments: [], eligibility: [], allergies: [], medications: [], problems: [], notes: [], tasks: [], recalls: [], claims: [], findings: {}, meta: { days: [] } };
}
// Loaded on every call: adds today's clinic the first time the demo is used on a new local date (idempotent).
// the usual hours, closed on two holidays; entering others is not in the demo
const hoursOf = (): Hours => { const y = new Date().getFullYear();
  return { hours: null, types: LENGTHS, closures: [y, y + 1].flatMap((k) => [[`${k}-01-01`, "New Year's Day"], [`${k}-12-25`, "Christmas Day"]]).map(([d, label]) => ({ closure_id: d, provider_id: null, from_day: d, to_day: d, label })) } as Hours; };
const paperHelp = (db: Db) => ({ uid, now, today, ago: (m: number) => new Date(Date.now() - m * 60000).toISOString(), task: (pid: string, kind: string, title: string, r: string, detail: string | null) => void task(db, pid, null, kind, title, null, r, null, detail) });
// a booking is cancelled, as the front desk does it: to be booked again, and its time is free
function cancelled(db: Db, a: Row) {
  const r = db.recalls.find((x) => x.recall_id === a.recall_id && ["due", "scheduled"].includes(x.status));
  if (r) r.status = "due"; else { a.recall_id = uid(); db.recalls.push({ recall_id: a.recall_id, patient_id: a.patient_id, encounter_id: null, due_on: ymd(new Date(a.starts_at)), reason: a.reason ?? "missed appointment", status: "due", created_at: now() }); }
  gaveBack(db, a, uid); a.status = "cancelled";
}
const TEXTS = (db: Db) => ({ uid, provider: PROVIDER, doctor: "Dr. Demo Provider", cancel: (a: Row) => cancelled(db, a) });
function load(): Db {
  let d: Db | null = null;
  try { const x = JSON.parse(page ?? localStorage.getItem(KEY) ?? ""); if (x.appointments) d = x; } catch { /* first visit */ }
  if (!d) try { localStorage.removeItem(OLD_KEY); } catch { /* nothing stored */ }
  d ??= empty();
  const day = seedToday(d), more = seedScans(d, today()) || day || !d.treatments || !d.stock || !d.consents;
  // the visits before today were once stored without these lists, and then their page could not be opened
  for (const n of d.notes) if (n.content?.billing && !n.content.billing.procedures) n.content = { orders: [], medications: [], follow_up: null, ...n.content, billing: { visit_code: null, procedures: [], diagnostics: [], ncci_flags: [], ...n.content.billing } };
  seedTreatments(d); const lenses = seedLenses(d); const walter = treatWalter(d), plan = seedPlan(d, uid, today(), (n) => addDays(-n).toISOString(), (n) => ymd(addDays(n))); seedStock(d, FOR_STOCK); const operated = seedSurgery(d, { uid, today: today(), day: (n) => ymd(addDays(n)), at: (n) => addDays(-n).toISOString(), doctor: USERS[0], technician: USERS[1] }); seedConsents(d, { uid, at: (n) => addDays(-n).toISOString(), doctor: "Dr. Demo Provider", desk: USERS.find((u) => u.role === "frontdesk")!.user_id });
  const came = seedPapers(d, paperHelp(d)), booked = seedBookings(d, uid, hoursOf(), PROVIDER), told = remind(d, TEXTS(d)), home = seedPortal(d, uid, now()), pairs = seedGlasses(d, uid, today(), (n) => new Date(Date.now() - n * 864e5).toISOString()), online = seedOnline(d, uid, hoursOf(), PROVIDER), surveyed = seedFeedback(d, uid, (x) => addPatient(d!, x));
  if (surveyed || pairs || home || online || booked || came || told || walter || plan || operated || lenses || more) save(d);
  return d;
}
/** A short mark of some rows: another mark, other rows (FNV, twice 32 bits). */
const mark = (x: unknown) => { const s = JSON.stringify(x); let a = 0x811c9dc5, b = 0x01000193; for (let i = 0; i < s.length; i++) { a = Math.imul(a ^ s.charCodeAt(i), 0x01000193); b = Math.imul(b ^ s.charCodeAt(i), 0x5bd1e995) + i | 0; } return `${s.length} ${a >>> 0} ${b >>> 0}`; };
let page: string | null = null;   // a browser that cannot store it (full, or switched off): the state lasts as long as this page, and the banner says so
function save(db: Db) {
  const s = JSON.stringify(db);
  try { localStorage.setItem(KEY, s); page = null; } catch { page = s; }
  notKept(page !== null);
}

const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, "");
const tokenFor = (u: (typeof USERS)[number]) => `e30.${b64({ sub: u.user_id, role: u.role })}.demo`;
const who = (auth: string | null) => { try { return JSON.parse(atob(auth!.split(".")[1])); } catch { return null; } };
const fail = (msg: string, status = 400, detail?: any): never => { throw Object.assign(new Error(msg), { status, detail: detail ?? msg }); };
const need = (role: string, ...ok: string[]) => { if (!ok.includes(role)) fail("not allowed for this role", 403); };

const newest = (a: Row, b: Row) => String(a.status ?? "").localeCompare(String(b.status ?? "")) || Date.parse(b.recorded_at ?? b.created_at ?? 0) - Date.parse(a.recorded_at ?? a.created_at ?? 0);   // a chart list as the server reads it: by status, newest first

// The signed visits before this one, newest first.
const earlierVisits = (db: Db, e: Row) => db.encounters.filter((x) => x.patient_id === e.patient_id && x.encounter_id !== e.encounter_id && ["signed", "billed"].includes(x.status) && x.date_of_service <= e.date_of_service)
  .sort((a, b) => b.date_of_service.localeCompare(a.date_of_service) || b.signed_at.localeCompare(a.signed_at));
const LAST = ["lids", "conjunctiva", "cornea", "anterior_chamber", "iris", "lens", "vitreous", "macula", "optic_nerve", "vessels", "periphery"].flatMap((k) => [`${k}_od`, `${k}_os`]);   // unchanged.FIELDS
const signedNote = (db: Db, id: string) => db.notes.find((n) => n.encounter_id === id && n.kind === "signed")?.content ?? null;
const amendedBy = (db: Db, id: string) => db.notes.filter((n) => n.encounter_id === id && n.kind === "amendment");

// ---- notes for the next visit (backend/app/next_time.py) ----
const nextRows = (db: Db, pid: string) => (db.next ?? []).filter((n) => n.patient_id === pid && !["taken back", "said again"].includes(n.end_kind)).map((n): Row => {
  const at = (id?: string | null) => db.encounters.find((e) => e.encounter_id === id) ?? null, said = at(n.encounter_id)!;
  return { next_id: n.next_id, encounter_id: n.encounter_id, words: n.words, said_on: said.date_of_service, visit_status: said.status, by: n.by, written_at: n.written_at, again_on: at(n.again_encounter)?.date_of_service ?? null,
    ended_on: n.ended_at ? ymd(new Date(n.ended_at)) : null, ended_by_name: n.ended_by_name ?? null, end_kind: n.end_kind ?? null };
});
const bareWords = (s: string) => s.replace(/[.,;:!]+(?=\s|$)/g, " ").toLowerCase().split(/\s+/).filter(Boolean).join(" ");
const OPEN_AGAIN = { ended_at: null, ended_encounter: null, ended_by_name: null, end_kind: null };
const nobodySeen = (db: Db, visit: string) => { for (const n of db.next ?? []) { if (n.again_encounter === visit) n.again_encounter = null; if (n.ended_encounter === visit && n.end_kind === "done") Object.assign(n, OPEN_AGAIN); } };      // next_time.visit_cancelled
function nextShown(db: Db, e: Row): Row[] {      // next_time.shown
  return nextRows(db, e.patient_id).flatMap((r) => {
    const n = db.next!.find((x) => x.next_id === r.next_id)!, base = n.again_encounter ?? n.encounter_id, day = r.again_on ?? r.said_on;
    const place = n.ended_at ? (n.ended_encounter === e.encounter_id ? "done" : null) : n.encounter_id === e.encounter_id ? "kept" : base === e.encounter_id ? "later"
      : ["queued", "in-progress"].includes(e.status) && day <= e.date_of_service ? "now" : null;
    return place ? [{ ...r, place }] : [];
  });
}

// ---- the patient's own check-in on the clinic's tablet (backend/app/tablet.py) ----
/** The chart's times as the server's database gives them. */
const timed = (x: Row): Row => Object.fromEntries(Object.entries(x).map(([k, v]) => [k, k.endsWith("_at") && typeof v === "string" ? localIso(v) : v]));
const tabletsOf = (db: Db, pid: string) => (db.tablets ?? []).filter((t) => t.patient_id === pid).map((t) => { const e = db.encounters.find((x) => x.encounter_id === t.encounter_id)!; return timed({ ...t, visit_status: e.status, visit_reason: e.chief_complaint ?? null, filling: !t.done_at && !t.closed_at && Date.parse(t.key_until ?? 0) > Date.now() && openVisit(e), waits: contactOf(db, t.encounter_id, true)?.contact ?? [] }); });
const historiesOf = (db: Db, pid: string) => (db.histories ?? []).filter((h) => h.patient_id === pid).reverse().map(timed);
const wholeOf = (p: Row): Row => ({ phone: null, email: null, address_line: null, city: null, state: null, zip: null, emergency_contact: null, language: null, needs_interpreter: null, insurance_payer_id: null, ...p });
const openVisit = (e?: Row) => !!e && ["queued", "in-progress"].includes(e.status);
/** A code for this visit; an older one is over, what was answered with it stays until somebody has looked at it. */
function tabletCode(db: Db, e: Row, forms_only = false) {
  if (!forms_only && (db.tablet_off || !openVisit(e))) return;
  for (const t of db.tablets ?? []) if (t.encounter_id === e.encounter_id && !t.done_at) t.closed_at ??= now();
  (db.tablets ??= []).push({ checkin_id: uid(), forms_only, patient_id: e.patient_id, encounter_id: e.encounter_id, code: String(1e7 + (crypto.getRandomValues(new Uint32Array(1))[0] % 9e7)), key: null, wrong: 0, answers: null, shown: null, contact: [], contact_state: null,
    made_at: now(), opened_at: null, saved_at: null, done_at: null, closed_at: null, reviewed_at: null, contact_at: null });
  if (!forms_only) askGeneral(db, e, { uid, now: now(), yearAgo: addDays(-365).toISOString(), doctor: "Dr. Demo Provider", desk: USERS.find((u) => u.role === "frontdesk")!.user_id });
}
const tabletOver = (db: Db, t: Row) => !!(t.done_at || t.closed_at || t.reviewed_at) || !openVisit(db.encounters.find((x) => x.encounter_id === t.encounter_id));
/** The new contact details of a visit that wait for the front desk, of its newest check-in that is over (tablet.of_visits). ended: as if the visit were over now. */
function contactOf(db: Db, eid: string | null, ended = false): Row | null {
  const carried = new Set<string>();
  for (const t of (db.tablets ?? []).filter((x) => x.encounter_id === eid).reverse()) {
    if (t.answers && !t.contact_at && t.contact.length && !carried.has(t.checkin_id) && (ended || tabletOver(db, t))) return t;
    if (t.answers) for (const i of t.shown?.from ?? []) carried.add(i);
  }
  return null;
}
/** What the patient list says about it (tablet.shown). */
function tabletAt(db: Db, eid: string | null): Row | null {
  const e = db.encounters.find((x) => x.encounter_id === eid), t = (db.tablets ?? []).filter((x) => x.encounter_id === eid && !x.forms_only).at(-1);
  if (!t) return e && openVisit(e) && !db.tablet_off ? { state: "none", code: null, contact: [] } : null;
  const state = t.done_at ? "done" : tabletOver(db, t) || db.tablet_off ? "over" : t.opened_at ? "filling in" : "waiting", c = contactOf(db, eid);
  return { checkin_id: t.checkin_id, state, code: ["waiting", "filling in"].includes(state) ? t.code : null, done_at: t.done_at, seen: !!t.reviewed_at, contact: c?.contact ?? [], contact_id: c?.checkin_id ?? null, contact_state: c?.contact_state ?? null };
}

// ---- what backend/app is told about one visit (demo_engine/bridge.py: Db) ----
const tasksOf = (db: Db, pid: string) => db.tasks.filter((t) => t.patient_id === pid).sort(newest).map((t) => ({ ...t, created_at: localIso(t.created_at) }));
/** The notes for the next visit as the drug checks read them (next_time.spoken). */
const saidNext = (db: Db, pid: string, here?: string) => (db.next ?? []).filter((n) => n.patient_id === pid && n.end_kind !== "taken back").map((n) => ({ words: n.words, here: n.encounter_id === here,
  counts: !n.ended_at || (n.end_kind === "done" && db.encounters.some((x) => x.patient_id === pid && ["queued", "in-progress"].includes(x.status) && x.created_at <= n.ended_at)) }));
/** What was moved from a visit to another patient's in the last day (backend/app/wrong_chart.py). */
const awayOf = (db: Db, ...ids: string[]) => Object.fromEntries(ids.map((id) => { const a = db.away?.[id]; return [id, a && Date.parse(a.at) > Date.now() - 864e5 ? a.gone : []]; }));
const lastVersion = (db: Db, id: string) => Math.max(0, db.moved?.[id]?.version ?? 0, ...db.notes.filter((n) => n.encounter_id === id).map((n) => n.version));
const seenAt = (db: Db, id: string): string[] => (db.kept?.[id] ?? []).filter((x) => x.kind === "seen" && Date.parse(x.saved_at) > Date.now() - 864e5).map((x) => x.item);
/** What bridge.py's database knows about one patient's contact lenses (backend/app/contact_lens_routes.py). */
function lensData(db: Db, pid: string, e?: Row) {
  const visits = new Map(db.encounters.filter((x) => x.patient_id === pid && x.status !== "cancelled").map((x) => [x.encounter_id as string, x]));
  return { rows: (db.prescriptions ?? []).filter((r) => visits.has(r.encounter_id)).map((r) => { const v = visits.get(r.encounter_id)!; return { ...r, created_at: localIso(r.created_at), patient_id: pid, date_of_service: v.date_of_service, signed_at: v.signed_at ? localIso(v.signed_at) : null, provider_id: v.provider_id, by: "Dr. Demo Provider" }; }),
    amended: db.notes.filter((n) => visits.has(n.encounter_id) && n.kind === "amendment" && !n.content.billing_codes).map((n) => ({ encounter_id: n.encounter_id, version: n.version })),
    numbers: !e ? [] : earlierVisits(db, e).filter((x) => db.findings[x.encounter_id]?.refraction_od || db.findings[x.encounter_id]?.refraction_os).map((x) => ({ encounter_id: x.encounter_id, patient_id: pid, date_of_service: x.date_of_service, refraction_od: db.findings[x.encounter_id].refraction_od ?? null, refraction_os: db.findings[x.encounter_id].refraction_os ?? null, amended: false })) };
}
function visitOf(db: Db, e: Row, user: string) {
  const pid = e.patient_id, pt = db.patients.find((x) => x.patient_id === pid)!, before = [...(pt.corrections ?? [])].reverse();
  const of = (rows: Row[], ...status: string[]) => rows.filter((x) => x.patient_id === pid && (!status.length || status.includes(x.status))).sort(newest);
  const names = (k: string) => [...new Set([pt[k], ...before.map((c: Row) => c[k])])].join("\n");
  const notes = db.notes.filter((x) => x.encounter_id === e.encounter_id), draft = notes.filter((x) => x.kind === "ai_draft").sort((a, b) => b.version - a.version)[0];
  return { today: today(), user, encounter: { ...e, first_name: names("first_name"), last_name: names("last_name"), dob: pt.dob }, patient: { first_name: pt.first_name, last_name: pt.last_name, dob: pt.dob, phone: pt.phone, sex: pt.sex ?? null }, corrections: before,
    findings: db.findings[e.encounter_id] ?? null, allergies: of(db.allergies).reverse(), medications: of(db.medications, "active"), problems: of(db.problems, "active"), recalls: of(db.recalls), tasks: tasksOf(db, pid), next_time: saidNext(db, pid, e.encounter_id),
    tablets: tabletsOf(db, pid), histories: historiesOf(db, pid),
    // for "exam unchanged" (backend/app/unchanged.py: history)
    exams: earlierVisits(db, e).slice(0, 30).map((x) => ({ id: x.encounter_id, on: x.date_of_service, provider: "Dr. Demo Provider", findings: db.findings[x.encounter_id] ?? {}, note: signedNote(db, x.encounter_id),
      amended: amendedBy(db, x.encounter_id).filter((n) => !n.content.billing_codes && !n.content.glasses).map((n) => n.content.text ?? "") })),
    consent: consentData(db, pid, e, localIso, USERS), lenses: lensData(db, pid, e),
    given: (db.treatments ?? []).filter((t) => t.patient_id === pid && !t.removed_at).map((t) => ({ code: t.code, name: t.name, eye: t.eye, on: t.done_on })),
    seen: seenAt(db, e.encounter_id), away: awayOf(db, e.encounter_id), last_revision: db.moved?.[e.encounter_id]?.revision ?? 0, moved_revision: db.moved?.[e.encounter_id]?.revision ?? 0,
    ai_draft: draft ?? null, last_version: lastVersion(db, e.encounter_id), working: db.drafts?.find((x) => x.encounter_id === e.encounter_id) ?? null };
}

// The same moment with this browser's own offset from UTC, as the server's database gives it: its day is the clinic's day, also after 6 PM in Chicago.
/** What the patient said about using a listed medicine (backend/app/told_meds.py). */
const USE = ["use_kind", "use_words", "use_on", "use_by", "use_encounter"], noUse = () => Object.fromEntries(USE.map((k) => [k, null])), ASK_MEDS = "Check the medication list with the patient";
const localIso = (s: string) => { const d = new Date(s), off = -d.getTimezoneOffset(), a = Math.abs(off); return `${new Date(d.getTime() + off * 60000).toISOString().slice(0, -1)}${off < 0 ? "-" : "+"}${pad(Math.floor(a / 60))}:${pad(a % 60)}`; };
// Everything that ever stood on this patient's chart, for the visit assistant alone (bridge.py: Db._chart). A moment comes with its day as this browser's calendar has it.
/** The patient's studies as the server lists them, newest first. */
const scansOf = (db: Db, pid: string) => (db.scans ?? []).filter((s) => s.patient_id === pid).sort((a, b) => b.study_at.localeCompare(a.study_at)).map((s) => studyOf(db, s, localIso));
function chartOf(db: Db, e: Row, asked: Row) {
  const mine = (rows: Row[] | undefined, blank: string[] = []) => (rows ?? []).filter((x) => x.patient_id === e.patient_id).map((x) => {
    const row: Row = { ...Object.fromEntries(blank.map((k) => [k, null])), ...x };
    for (const k of ["recorded_at", "stopped_at", "done_at", "created_at", "starts_at", "signed_at", "removed_at", "ended_at"]) if (k in row) row[k.replace(/_at$/, "_day")] = row[k] ? ymd(new Date(row[k])) : null;
    for (const k in row) if (k.endsWith("_at") && typeof row[k] === "string") row[k] = localIso(row[k]);
    return row;
  });
  const encounters = mine(db.encounters, ["signed_at", "chief_complaint"]), ids = new Set(encounters.map((x) => x.encounter_id));
  return { encounters, findings: Object.fromEntries([...ids].map((id) => [id, db.findings[id] ?? null])), notes: mine(db.notes.filter((n) => ids.has(n.encounter_id)).map((n) => ({ ...n, patient_id: e.patient_id })), ["transcript"]).sort((a, b) => a.version - b.version),
    claims: db.claims.filter((c) => ids.has(c.encounter_id)), treatments: mine(db.treatments, ["removed_at", "note", "drug", "code", "encounter_id"]), allergies: mine(db.allergies), allergies_off: mine(db.allergies_off), medications: mine(db.medications, ["encounter_id", "stopped_at", "stopped_reason", "stopped_encounter", "replaced_by", "mistake", ...USE]),
    problems: mine(db.problems, ["encounter_id", "replaced_by", "code"]), recalls: mine(db.recalls), appointments: mine(db.appointments, ["encounter_id", "reason"]), tasks: mine(db.tasks, ["detail", "resolution", "done_at", "eye", "encounter_id"]),
    next_time: nextRows(db, e.patient_id), imaging: scansOf(db, e.patient_id), field_files: fieldFiles(scansOf(db, e.patient_id)), scans: scansOf(db, e.patient_id).filter((s) => !s.encounter_id || ["signed", "billed"].includes(s.encounter_status)), asked, born: db.patients.find((p) => p.patient_id === e.patient_id)?.dob ?? null,
    patient: { language: null, needs_interpreter: null, primary_care_name: null, referring_name: null, insurance_payer_id: null, insurance_member_id: null, second_payer_id: null, ...db.patients.find((p) => p.patient_id === e.patient_id) },
    eligibility: db.eligibility.filter((x) => x.patient_id === e.patient_id).map((x) => ({ ...x, checked_day: ymd(new Date(x.checked_at)) })), doctors: Object.fromEntries(USERS.map((u) => [u.user_id, u.full_name])) };
}

/** Every patient's rows, flat, as backend/app/ask_all.py reads them out of the database (its SQL says which). `came`: is this visit still on a list? */
function allRows(db: Db, came: (e: Row) => boolean, left: (e: Row) => boolean) {
  const signed = (e?: Row) => !!e && ["signed", "billed"].includes(e.status), at = (x: string) => localIso(x), day = (x: string) => ymd(new Date(x)), old = (l: Row[] | undefined) => [...(l ?? [])].sort((a, b) => a.recorded_at.localeCompare(b.recorded_at)), visit = (id: string) => db.encounters.find((e) => e.encounter_id === id);
  const begun = (a: Row) => db.encounters.some((e) => e.patient_id === a.patient_id && e.provider_id === a.provider_id && e.date_of_service === day(a.starts_at) && e.status !== "cancelled" && (!e.signed_at || e.signed_at > a.created_at) && !db.appointments.some((x) => x.encounter_id === e.encounter_id));
  const real = db.encounters.filter(came);
  return {
    problems: old(db.problems.filter((x) => x.status === "active")).map((x) => ({ problem_id: x.problem_id, patient_id: x.patient_id, code: x.code ?? null, description: x.description })), allergies: old(db.allergies).map((x) => ({ allergy_id: x.allergy_id, patient_id: x.patient_id, substance: x.substance, reaction: x.reaction ?? null })),
    meds: old(db.medications.filter((x) => x.status === "active")).map((x) => ({ med_id: x.med_id, patient_id: x.patient_id, name: x.name, eye: x.eye ?? null, sig: x.sig ?? null, ...Object.fromEntries(USE.map((k) => [k, x[k] ?? null])) })),
    iops: db.encounters.filter((e) => e.status !== "cancelled" && db.findings[e.encounter_id]).map((e) => ({ signed: signed(e), patient_id: e.patient_id, encounter_id: e.encounter_id, on: e.date_of_service, at: at(e.created_at), od: db.findings[e.encounter_id].iop_od ?? null, os: db.findings[e.encounter_id].iop_os ?? null, corrected: db.notes.some((n) => n.encounter_id === e.encounter_id && n.kind === "amendment" && !n.content?.glasses && !n.content?.billing_codes) })), targets: [],
    treatments: (db.treatments ?? []).filter((t) => !t.removed_at).map((t) => ({ treatment_id: t.treatment_id, patient_id: t.patient_id, code: t.code ?? null, name: t.name, eye: t.eye, drug: t.drug ?? null, done_on: t.done_on, doctor: (t.encounter_id && visit(t.encounter_id)?.provider_id) || null })),
    seen: real.map((e) => ({ encounter_id: e.encounter_id, patient_id: e.patient_id, on: e.date_of_service, doctor: e.provider_id, signed: signed(e) })), visits: real.map((e) => ({ patient_id: e.patient_id, provider_id: e.provider_id, signed: signed(e), on: e.date_of_service })),
    boxes: db.encounters.filter((e) => e.status !== "cancelled" && db.findings[e.encounter_id]).map((e) => ({ patient_id: e.patient_id, on: e.date_of_service, findings: db.findings[e.encounter_id] })), billed: db.claims.filter((c) => !c.superseded_at && c.frequency_code !== "8").map((c) => ({ patient_id: visit(c.encounter_id)!.patient_id, on: c.date_of_service ?? visit(c.encounter_id)!.date_of_service, codes: (c.cpt_codes ?? []).map((x: Row) => x.code) })),
    scans: (db.scans ?? []).map((s) => ({ patient_id: s.patient_id, kind: s.kind, on: day(s.study_at) })),
    tasks: db.tasks.filter((t) => ["order", "referral"].includes(t.kind)).map((t) => ({ task_id: t.task_id, patient_id: t.patient_id, kind: t.kind, title: t.title, eye: t.eye ?? null, status: t.status, made: [day(t.created_at), t.encounter_id && visit(t.encounter_id)?.date_of_service].filter(Boolean).sort()[0], detail: t.detail ?? null, resolution: t.resolution ?? null, reported: false })),
    ahead: [...db.appointments.filter((a) => a.status === "scheduled" && day(a.starts_at) >= today() && !begun(a)).map((a) => ({ patient_id: a.patient_id, on: day(a.starts_at), here: false, table: "appointments", id: a.appointment_id })),
      ...db.encounters.filter((e) => e.date_of_service === today() && ["queued", "in-progress"].includes(e.status) && !left(e)).map((e) => ({ patient_id: e.patient_id, on: today(), here: true, table: "encounters", id: e.encounter_id }))].sort((a, b) => a.on.localeCompare(b.on) || Number(b.here) - Number(a.here) || a.id.localeCompare(b.id)),
    returns: db.recalls.filter((x) => x.status === "due").map((x) => ({ recall_id: x.recall_id, patient_id: x.patient_id, due_on: x.due_on })).sort((a, b) => a.due_on.localeCompare(b.due_on) || a.recall_id.localeCompare(b.recall_id)),
    doctors: USERS.map((u) => ({ user_id: u.user_id, full_name: u.full_name })), people: db.patients.map((x) => ({ patient_id: x.patient_id, first_name: x.first_name, last_name: x.last_name, dob: x.dob })), mixed: [],
  };
}

// ---- workflow helpers ----
const NO_INSURER = "no insurance on file: add it to the patient's chart, or bill the patient";
const rules = (db: Db): Row => db.meta?.rules ?? { writeoff_limit: "50.00", self_pay_discount: 0 };
function account(db: Db, pid: string) {   // as the views of migration 023: each visit's newest paid claim, less what came in
  const visits = db.encounters.filter((e) => e.patient_id === pid).flatMap((e) => {
    const c = db.claims.find((x) => x.encounter_id === e.encounter_id && (x.clearinghouse_status === "paid" || (x.self_pay_amount && !x.superseded_at)));   // newest first
    return c ? [{ encounter_id: e.encounter_id, claim_id: c.claim_id, date_of_service: e.date_of_service, share: c.self_pay_amount ?? c.patient_responsibility ?? 0, self_pay: !!c.self_pay_amount, written_off: ((db.payments ?? []).filter((x) => x.for_claim === c.claim_id).reduce((n, x) => n + Math.round(Number(x.amount) * 100), 0) / 100).toFixed(2), posted_at: c.posted_at ?? c.closed_at ?? c.created_at }] : [];
  });
  const payments = (db.payments ?? []).filter((x) => x.patient_id === pid).reverse().map((x): Row => ({ ...x, voided: db.payments!.some((v) => v.voids === x.payment_id), lapsed: !!x.for_claim && !visits.some((v) => v.claim_id === x.for_claim) }));
  const cents = (xs: any[]) => xs.reduce((n, x) => n + Math.round(Number(x) * 100), 0);
  const owed = cents(visits.map((v) => v.share)), received = cents(payments.filter((x) => x.method !== "writeoff" && !x.for_order).map((x) => x.amount)), written = cents(visits.map((v) => v.written_off));
  let sum = 0, since: string | null = null;
  for (const v of [...visits].sort((a, b) => a.posted_at.localeCompare(b.posted_at))) if ((sum += cents([v.share]) - cents([v.written_off])) > received) { since = v.posted_at.slice(0, 10); break; }
  return { patient_id: pid, balance: ((owed - received - written) / 100).toFixed(2), written_off: (written / 100).toFixed(2), owed: (owed / 100).toFixed(2), received: (received / 100).toFixed(2), owed_since: since, visits, payments };
}
/** What the stand-in insurer answers (backend/app/clearinghouse.py). */
function askInsurer(db: Db, p: Row) {
  const active = !!p.insurance_member_id && !String(p.insurance_member_id).toUpperCase().startsWith("X");
  const elig = { check_id: uid(), patient_id: p.patient_id, payer_id: p.insurance_payer_id ?? null, member_id: p.insurance_member_id ?? null, active, plan_name: active ? "DEMO PPO (stub)" : null, copay: active ? 40 : null,
    deductible_remaining: active ? 250 : null, coinsurance: active ? 20 : null, detail: active ? "stub 271: not a real payer response" : "stub 271: no active coverage found for this member ID", checked_at: now() };
  db.eligibility.push(elig); return elig;
}
/** Answered at home already (portal.brought): at check-in, or at the end of a visit that began without one. Complete: the tablet need not ask. Begun and not sent, or too old: the technician sees it, the tablet asks. */
function fromHome(db: Db, e: Row): boolean {
  const home = brought(db, e.patient_id);
  if (home) (db.tablets ??= []).push({ checkin_id: uid(), forms_only: false, patient_id: e.patient_id, encounter_id: e.encounter_id, code: "", key: null, wrong: 0, answers: home.answers, shown: home.shown, contact: home.contact, contact_state: home.contact_state, urgent: !!home.urgent,
    made_at: now(), opened_at: home.saved_at, saved_at: home.saved_at, done_at: home.good ? now() : null, closed_at: home.good ? null : now(), reviewed_at: null, contact_at: null });
  return !!home?.good;
}
function checkIn(db: Db, a: Row) {
  const p = db.patients.find((x) => x.patient_id === a.patient_id)!;
  const elig = askInsurer(db, p);
  const own = db.encounters.find((x) => x.patient_id === a.patient_id && x.provider_id === a.provider_id && x.date_of_service === today()
    && ["queued", "in-progress"].includes(x.status) &&   // (the API also joins one signed meanwhile)
    !db.appointments.some((y) => y.encounter_id === x.encounter_id));
  const e: Row = own ?? { encounter_id: uid(), patient_id: a.patient_id, provider_id: a.provider_id, date_of_service: today(), status: "queued",
    chief_complaint: a.reason, created_at: now(), intake_done_at: null };
  if (own) own.chief_complaint ??= a.reason; else db.encounters.push(e);
  Object.assign(a, { status: "checked-in", encounter_id: e.encounter_id });
  if (!fromHome(db, e)) tabletCode(db, e); else askGeneral(db, e, { uid, now: now(), yearAgo: addDays(-365).toISOString(), doctor: "Dr. Demo Provider", desk: USERS.find((u) => u.role === "frontdesk")!.user_id });
  return { encounter: e, eligibility: elig, joined: !!own };
}
const task = (db: Db, pid: string | null, eid: string | null, kind: string, title: string, eye: string | null, role: string, due: string | null = null, detail: string | null = null, urgent = false) =>
  db.tasks.push({ task_id: uid(), patient_id: pid, encounter_id: eid, kind, title, eye, role, due_on: due, status: "open", created_at: now(), detail, urgent });
// an appointment that carries no open follow-up yet
const free = (db: Db, a: Row) => !db.recalls.some((r) => r.recall_id === a.recall_id && ["due", "scheduled"].includes(r.status));
/** The visit that ordered this return gave an injection into the eye (main.INJECTED). */
const injected = (db: Db, back?: Row) => !!back?.encounter_id && (db.treatments ?? []).some((t) => t.encounter_id === back.encounter_id && t.code === "67028" && !t.removed_at);
const withName = (db: Db, r: Row): Row => { const p = db.patients.find((x) => x.patient_id === r.patient_id)!; return { ...r, first_name: p.first_name, last_name: p.last_name, dob: p.dob, language: p.language ?? null, needs_interpreter: p.needs_interpreter ?? null }; };

// as LATE_AFTER in backend/app/main.py: [days between the visit and the return, the last day it can wait]
const waits = (db: Db, r: Row): [number, string] => {
  const op = r.surgery_id && db.surgeries?.find((s) => s.surgery_id === r.surgery_id)?.planned_on;      // a visit after an operation: counted from its day
  const days = Math.max(0, Math.round((Date.parse(r.due_on) - Date.parse(op || db.encounters.find((e) => e.encounter_id === r.encounter_id)!.date_of_service)) / 864e5));
  return [days, new Date(Date.parse(r.due_on) + Math.min(30, Math.floor(days / 4)) * 864e5).toISOString().slice(0, 10)];
};
const LATE = "Return visit booked late (wanted ";

// as asked() in backend/app/main.py: any allergy word but a plain "no known allergies."; one too many only means asking again
const speaksOfAllergy = (s: string) => /allerg/i.test(s.replace(/"[a-z_]*allerg[a-z_]*":|\b(no|not|denies|without)( any| known| current| drug| food| medication| history of)* allerg\w*( to (any )?(drugs?|medications?|meds|foods?|anything))?(?=[.;"\\]|\s*$)/gi, ""))
  || /allerg[^.;]*[.;]\s*(except|but|other than|apart from|besides|only|just)\b|\b(hives|rash|anaphyla\w*|reacts? to|reactions? to)\b/i.test(s);
// as _said() in backend/app/treatments.py: "unknown" is no answer
const said = (v: any) => { const s = String(v ?? "").trim(); return !s || /^\W*(?:unknown(?: drug)?|not (?:known|recorded|said|sure|given|documented)|unsure|unclear|same|(?:don['’]?t|do not) (?:know|remember|recall)|can(?:['’]?t|not) (?:remember|recall)|none(?: given)?|no drug|nil|tbd|n[/.]?a)?[\W_]*$/i.test(s) ? null : s; };
// CHART_SECTIONS in backend/app/main.py: what the front desk and billing see of a chart
const SECTIONS: Record<string, string[]> = { frontdesk: ["encounters", "appointments", "eligibility", "prior_auths", "prescriptions", "recalls", "allergies", "medications", "asked", "tasks", "calls"],
  biller: ["encounters", "eligibility", "prior_auths", "claims", "tasks"] };

// ---- the endpoints ----
const checking = new Set<string>(), failed = new Map<string, string>();
export async function demoApi(path: string, method: string, body: any, auth: string | null): Promise<any> {
  if (!/\/(process|listen|said-meds|told|correct|own-plans|keep-plan|use-plan|usual-choices|recap|look-up|over-time|get-ready|missing-tests|scan-words|add-words|check-meds|medication-list|physician-draft|sign|ask)(\?|$)/.test(path)) await new Promise((r) => setTimeout(r, 120));   // feel like a network call; these take their own time
  let db = load();
  const url = new URL(path, "http://x"), p = url.pathname.split("/").filter(Boolean), q = url.searchParams;
  const done = <T,>(x: T) => (save(db), x);
  if (path === "/auth/login") {
    const u = USERS.find((x) => x.email === String(body.email).trim().toLowerCase());
    if (!u || !body.password) fail("wrong email or password", 401);
    return { pending_token: tokenFor(u!), mfa_enrolled: false };
  }
  if (path === "/status") return { mode: "demo", scribe: { provider: "mock", model: "mock keyword parser (simulated, not AI)", simulated: true,
    prompt_version: "demo" }, clearinghouse: { name: "demo", environment: "test" }, erx: { live: false }, coding: "demo-2026.1 (demo subset, not authoritative)" };
  if (path === "/auth/mfa/enroll") return { secret: "DEMO-ANY-6-DIGITS", otpauth_uri: "#" };
  if (path === "/auth/mfa/verify") { if (!/^\d{6}$/.test(body.code)) fail("enter any 6 digits", 401); return { access_token: auth }; }
  const tablet = p[0] === "tablet", me = tablet || p[0] === "portal" || p[0] === "feedback" ? { sub: "", role: "" } : who(auth);      // a tablet is not signed in: what it may do stands below (backend/app/tablet.py)
  if (!me) fail("not signed in", 401);
  const role: string = me.role;
  if (path === "/auth/me") return { user_id: me.user_id, role, session_id: "demo", full_name: USERS.find((u) => u.role === role)?.full_name };   // Shell asks this on every page
  const pat = (id: string) => db.patients.find((x) => x.patient_id === id) ?? fail("patient not found", 404);
  const lateOver = (r: Row) => db.tasks.filter((t) => t.status === "open" && t.role === "provider" && t.encounter_id === r.encounter_id && t.title.startsWith(`${LATE}${r.due_on})`))
    .forEach((t) => Object.assign(t, { status: "done", done_at: now(), done_by: me.sub, resolution: "out of date: that booking has ended" }));
  const bookedLate = (r: Row, a: Row) => {   // true when the physicians were told
    const day = ymd(new Date(a.starts_at)), late = !!(r.encounter_id || r.surgery_id) && r.status === "scheduled" && role !== "provider" && day > waits(db, r)[1];
    if (late) task(db, r.patient_id, r.encounter_id, "clinical", `${LATE}${r.due_on}): ${r.reason ?? "follow-up"}`, null, "provider", null,
      `Booked for ${day}. Decide whether the patient can wait until then; if not, ask the front desk for an earlier day.`, waits(db, r)[0] <= 3);
    return late;
  };
  const enc = (id: string) => withName(db, db.encounters.find((x) => x.encounter_id === id) ?? fail("This visit is not in the demo any more: the demo has started afresh. Open Today and choose a visit there.", 404));
  const lists = (pid: string, activeOnly = false) => ({
    allergies: db.allergies.filter((a) => a.patient_id === pid).sort((a, b) => Date.parse(a.recorded_at) - Date.parse(b.recorded_at)),
    medications: db.medications.filter((m) => m.patient_id === pid && (!activeOnly || m.status === "active")).sort(newest),
    problems: db.problems.filter((x) => x.patient_id === pid && (!activeOnly || x.status === "active")).sort(newest),
    asked: Object.fromEntries((db.asked ?? []).filter((a) => a.patient_id === pid).map((a) => [a.list, ((holds, mentioned) => ({ ...a, today: a.asked_on === today(), holds, mentioned, known_none: a.none && holds && !mentioned }))(   // the last one wins
      !(a.list === "allergies" ? db.allergies : db.medications).some((x) => x.patient_id === pid && (x.stopped_at ?? x.recorded_at) > a.reviewed_at),
      a.list === "allergies" && db.notes.some((n) => n.created_at > a.reviewed_at && db.encounters.some((e) => e.encounter_id === n.encounter_id && e.patient_id === pid) && speaksOfAllergy(`${n.transcript ?? ""} ${JSON.stringify(n.content)}`)))])) });
  const treated = (pid: string) => db.treatments!.filter((t) => t.patient_id === pid).sort((a, b) => b.done_on.localeCompare(a.done_on) || b.recorded_at.localeCompare(a.recorded_at)).map((t) => {
    const f: Row = db.findings[t.encounter_id ?? db.encounters.filter((e) => e.patient_id === pid && e.date_of_service === t.done_on && ["signed", "billed"].includes(e.status)).sort((x, y) => y.created_at.localeCompare(x.created_at))[0]?.encounter_id] ?? {}, k = String(t.eye).toLowerCase();
    return { ...t, va: f[`va_cc_${k}`] ?? f[`va_sc_${k}`] ?? null, iop: f[`iop_${k}`] ?? null } as Row;
  });
  const drugAsk = (t: Row) => `Which drug was given? ${t.name}, ${t.eye === "OD" ? "right eye" : t.eye === "OS" ? "left eye" : "eye not recorded"}, ${t.done_on}`;
  // The server's own code answers; what it stores is stored here. It takes a moment, so everything is read again afterwards.
  // `none`: a question about a patient with no visit open (backend/app/ask_chart.py): asked as a visit of today would, which is in no list.
  const ask = async (name: string, data: unknown, eid?: string, about: Row = {}, none?: Row) => {
    const at = none ?? (eid ? enc(eid) : null), visit = at ? visitOf(db, at, me.sub) : null;
    const r = await engine(name, visit ? { ...visit, ...(name === "sign" && { surg_at_sign: surgData(db, USERS, localIso) }), ...(name === "look-up" && { surg: surgData(db, USERS, localIso) }), ...(["listen", "recap", "look-up", "over-time", "missing-tests"].includes(name) && { encounter: { signed_at: null, ...visit.encounter }, chart: chartOf(db, at!, lists(at!.patient_id).asked) }), ...about } : { today: today(), user: me.sub, ...about }, data);
    db = load();
    const at_once = now();   // one answer, one time: rows a moment apart would change places in a list
    if (r.status) fail(detailText(r.detail), r.status, r.detail);
    for (const [table, row] of r.rows ?? []) {
      if (table === "consents") { const c = db.consents!; c.rows = [...c.rows.filter((x) => x.consent_id !== row.consent_id), row]; continue; }
      if (table === "consent_texts") { db.consents!.texts.push(row); continue; }
      if (table === "prescriptions") { (db.prescriptions ??= []).push(row); continue; }
      if (eid) openEnc(eid);
      if (table === "scans") { Object.assign(db.scans!.find((s) => s.study_id === row.study_id)!, row, { reviewed_at: at_once }); continue; }
      if (table === "own_plans") { db.own_plans = [...(db.own_plans ?? []).filter((x) => x.plan_id !== row.plan_id), row]; continue; }
      if (table === "spoken_words") { keep(row.encounter_id, row.words, row.draft_version, true); continue; }      // moved to another visit (wrong_chart.py)
      if (table === "away") { (db.away ??= {})[row.encounter_id] = { at: at_once, gone: row.away }; continue; }
      if (table === "assistant_kept") { if (!seenAt(db, row.encounter_id).includes(row.item)) ((db.kept ??= {})[row.encounter_id] ??= []).push({ item: row.item, kind: "seen", text: null, done: false, saved_at: at_once }); continue; }
      if (table === "moved") {
        const id = row.encounter_id, gone = (v: number) => row.versions.includes(v), wd = db.drafts?.find((x) => x.encounter_id === id), was = db.moved?.[id];
        (db.moved ??= {})[id] = { version: Math.max(was?.version ?? 0, ...row.versions), revision: Math.max(was?.revision ?? 0, wd && gone(wd.source_draft_version) ? wd.revision : 0) };
        db.notes = db.notes.filter((n) => n.encounter_id !== id || n.kind !== "ai_draft" || !gone(n.version)); db.drafts = db.drafts?.filter((x) => x !== wd || !gone(x.source_draft_version)); delete db.bodies?.[id];
        continue;
      }
      if (table in KEYS) {   // the medication list, operations and what hangs on them, as the server's code changed them
        putRow(db, table as keyof typeof KEYS, { ...row, ...(row.stopped_by ? { stopped_by_name: "Dr. Demo Provider" } : {}), ...(["medications", "tasks"].includes(table) && { recorded_at: row.recorded_at ?? at_once }) });
        continue;
      }
      if (table === "notes" ? db.notes.some((x) => x.encounter_id === eid && x.version === row.version) : db.drafts?.some((x) => x.encounter_id === eid && x.revision >= row.revision))
        fail("This visit was changed in another window at the same moment. Try again.", 409);
      if (table === "notes") db.notes.push(row); else db.drafts = [...(db.drafts ?? []).filter((x) => x.encounter_id !== eid), row];
    }
    if (r.rows?.length && name !== "sign") save(db);   // a signature is stored whole, or not at all
    return r.answer;
  };
  /** Contact lenses, the same way. */
  const lenses = (what: string, pid: string, e?: Row | null, more: Row = {}) => ask("contact-lenses", { do: what, role, patient: pid, visit: e?.encounter_id, ...more }, undefined, { ...(e ? visitOf(db, e, me.sub) : { patient: pat(pid) }), ...(e && { encounter: { signed_at: null, ...e }, patient: pat(pid) }), lenses: lensData(db, pid, e ?? undefined) });
  /** Consent forms: every route is the server's own (bridge.py: _consents). pid and e: whose, and at which visit. */
  const consent = (what: string, more: Row = {}, pid?: string, e?: Row | null, tab?: Row) => ask("consents", { do: what, role, patient: pid, ...more }, undefined, { ...(e ? visitOf(db, enc(e.encounter_id), me.sub) : { patient: pid ? pat(pid) : {} }), consent: { ...consentData(db, pid ?? "", e ?? null, localIso, USERS), tablet: tab && { ...timed(tab), dob: pat(tab.patient_id).dob } } });
  /** Operations and lens plans: every route is the server's own (bridge.py: _surgeries). */
  const operate = (what: string, more: Row = {}, pid?: string) => ask("surgery", { do: what, role, patient: pid, ...more }, undefined, { ...(pid ? { ...lists(pid, true), tasks: tasksOf(db, pid), tablets: tabletsOf(db, pid), next_time: saidNext(db, pid), patient: pat(pid) } : { allergies: [], medications: [], problems: [], asked: {}, patient: {} }), consent: consentData(db, pid ?? "", null, localIso, USERS), surg: surgData(db, USERS, localIso) });
  const met = (ids: string[]) => db.tasks.filter((t) => ids.includes(t.task_id)).forEach((t) => Object.assign(t, { status: "done", done_at: now(), done_by: me.sub, resolution: t.title.endsWith(ASK_MEDS) ? "the medication list says so now" : "recorded on the chart" }));
  /** The medication list was changed: the reminder to check it is over when the list says all that was said (the server's words decide). */
  const medsDone = async (pid: string, x: Row) => {
    const tasks = db.tasks.filter((t) => t.patient_id === pid && t.status === "open" && t.title.endsWith(ASK_MEDS));
    if (tasks.length) { save(db); met(await ask("met", {}, undefined, { tasks, allergies: [], problems: [], medications: lists(pid, true).medications }).catch(() => [])); }
    return done(x);
  };
  const textsHere = (pid: string) => textsOf(db, TEXTS(db), role, "GET", ["patients", pid, "texts"], null, fail, () => save(db)) as Row;
  const about1 = (pid: string): [Row, Row] => { const x = pat(pid); return [{ whole: wholeOf(x), patient: { first_name: x.first_name, last_name: x.last_name, dob: x.dob, sex: x.sex } },
    { encounter_id: "none", patient_id: pid, first_name: x.first_name, last_name: x.last_name, dob: x.dob, provider_id: PROVIDER, date_of_service: today(), status: "queued", chief_complaint: null, signed_at: null, intake_done_at: null, created_at: now() }]; };
  if (aboutFeedback(p, path)) return feedbackRoutes({ db: () => db, save: () => save(db), p, path, query: q, method, body, role, name: USERS.find((u) => u.user_id === me.sub)?.full_name ?? "", need, fail, uid, texts: textsHere, engine: (name, data, pid) => ask(name, data, undefined, ...about1(pid)) });      // "How was your visit?" and notices (backend/app/feedback.py)
  if (p[0] === "portal" || p[2] === "portal" || path === "/clinic/portal" || path === "/messages" || p[2] === "messages" || path === "/clinic/online-booking" || path === "/appointments/online") return portalRoutes({
    hours: hoursOf(), doctor: { id: PROVIDER, name: "Dr. Demo Provider" }, limit: (r) => waits(db, r)[1], injected: (r) => injected(db, r), desk: async (path, body) => { save(db); const r = await demoApi(path, "POST", body, tokenFor(USERS.find((u) => u.role === "frontdesk")!)); db = load(); return r; },      // a visit booked at home goes the front desk's way
    name: USERS.find((u) => u.user_id === me.sub)?.full_name ?? "", account: (pid) => account(db, pid), localIso, db: () => db, save: () => save(db), p, path, query: q, method, body, role, need, fail, uid, picture: (s) => ({ id: s.instance_id, eye: s.eye, src: fileOf(db, s.instance_id)! }),      // the patient's own page (backend/app/portal.py)
    engine: (name, data, pid, form) => { const x = pat(pid); return ask(name, data, undefined, { whole: wholeOf(x), patient: { first_name: x.first_name, last_name: x.last_name, dob: x.dob, sex: x.sex }, tablet: timed(form ?? {}) },
      { encounter_id: "none", patient_id: pid, first_name: x.first_name, last_name: x.last_name, dob: x.dob, provider_id: PROVIDER, date_of_service: today(), status: "queued", chief_complaint: null, signed_at: null, intake_done_at: null, created_at: now() }); } });
  if (tablet) {
    const say = (why: string, status: number) => fail(why, status), old = () => say("please start again", 401), able = (t?: Row) => !!t && !t.done_at && !t.closed_at && !t.reviewed_at && !(t.forms_only ? db.consents!.off : db.tablet_off) && openForms(t, db.encounters.find((e) => e.encounter_id === t.encounter_id));
    if (p[1] === "start") { const t = (db.tablets ?? []).find((x) => x.code === String(body.code).replace(/\D/g, "")); if (!able(t)) say("That code is not in use. Please ask at the front desk.", 404); t!.key = null; save(db); return { token: "code " + t!.checkin_id, hint: pat(t!.patient_id).dob }; }
    const open = p[1] === "open", find = () => (db.tablets ?? []).find((x) => (open ? `code ${x.checkin_id}` === auth : !!x.key && x.key === auth && Date.parse(x.key_until) > Date.now())), t = find()!;
    if (p[1] === "done" && t?.done_at && !t.reviewed_at) return { urgent: !!t.urgent, forms: [] };      // asked again, because the first answer got lost
    if (!able(t)) old();
    const more = { whole: wholeOf(pat(t.patient_id)), tablet: timed(t) }, until = (m: number) => new Date(Date.now() + m * 6e4).toISOString(), sent = (x: Row) => ({ t: timed(x) });
    const stored = (x: Row) => { const at = find() ?? old(); if (!able(at)) old(); Object.assign(at!, x); save(db); };      // the note maker took its time: looked up anew
    const waiting = (x: Row) => consent("waiting", {}, x.patient_id, { encounter_id: x.encounter_id }, x);
    if (p[1] === "here") { stored({ key_until: until(15) }); return { ok: true }; }
    if (p[1] === "sign" || p[1] === "question") { const r = await consent(p[1], { body }, t.patient_id, { encounter_id: t.encounter_id }, t); stored({ key_until: until(15) }); return r; }
    if (open) {
      if (pat(t.patient_id).dob !== body.dob) { t.wrong++; if (t.wrong >= 5) t.closed_at = now(); save(db); say(`That is not the birthday we have. Please ${t.wrong < 5 ? "try again" : "ask at the front desk"}.`, 403); }
      const key = "key " + uid();
      if (t.forms_only) { const forms = await waiting(t); stored({ key, key_until: until(15), wrong: 0, opened_at: t.opened_at ?? now() }); return { key, first_name: pat(t.patient_id).first_name, ...forms, forms_only: true }; }
      const forms = await waiting(t), { shown, ...known } = await ask("tablet-known", sent(t), t.encounter_id, more);
      stored({ key, key_until: until(15), wrong: 0, opened_at: t.opened_at ?? now(), shown });
      return { key, ...known, ...forms, forms_only: false };
    }
    if (p[1] === "answers" && t.forms_only) say("there is nothing to answer here", 409);
    if (p[1] === "answers") { const r = await ask("tablet-answers", body, t.encounter_id, more); stored({ answers: r.answers, contact: r.contact, contact_state: r.contact_state, saved_at: now(), key_until: until(15) }); return { urgent: r.urgent, ...(await waiting(find() ?? old()!)) }; }
    if (!t.answers && !t.forms_only) say("nothing has been answered yet", 409);
    const r = t.forms_only ? { contact: [], contact_state: null, urgent: false } : await ask("tablet-done", sent(t), t.encounter_id, more), left = await waiting(t);
    if (left.forms.length) return { urgent: r.urgent, ...left };
    stored({ done_at: now(), contact: r.contact, contact_state: r.contact_state, urgent: r.urgent, key_until: until(5) }); return { urgent: r.urgent, forms: [] };
  }
  if (p[2] === "contact-lenses") {
    need(role, ...(method === "GET" ? ["provider", "technician", "frontdesk", "admin"] : ["provider"]));
    const e = p[0] === "encounters" ? enc(p[1]) : null;
    if (e) return method === "GET" ? lenses("sheet", e.patient_id, e) : done(await lenses("set", e.patient_id, e, { body }));
    const none = !lensData(db, p[1]).rows.length, empty = { rows: [], lenses: {}, mixed: false };
    return none && !q.get("visit") ? empty : none ? lenses("list", p[1]).catch(() => empty) : lenses("list", p[1]);      // nothing on file: no page waits for the server's code, or says that it could not be loaded
  }
  if (path === "/clinic/consents") { need(role, "frontdesk", "technician", "provider", "admin"); if (method === "PUT") { need(role, "admin"); db.consents!.off = !body.on; save(db); } return consent("switch"); }
  if (p[0] === "consent-forms") { need(role, "admin"); return p[1] ? consent("save", { id: p[1], body }) : consent("forms"); }
  if (p[0] === "patients" && p[2] === "consents") {
    need(role, "frontdesk", "technician", "provider", "admin"); pat(p[1]);
    const id = method === "GET" ? q.get("visit") : body.visit, e = id ? enc(id) : visitHere(db, p[1], today()), rows = db.consents!.rows.filter((r) => r.patient_id === p[1]);
    if (method === "GET") return !e && !rows.length ? { on: !db.consents!.off, visit: null, lines: [], code: null, forms: [], interpreter: false, signed: [] } : consent("list", { id }, p[1], e);      // nothing to say: the page does not wait for the server's code
    const r = await consent("ask", { body }, p[1], e), at = enc(e!.encounter_id);
    const live = liveCode(db, at);
    if (!live || (!live.forms_only && !live.answers && !live.key && at.intake_done_at)) { tabletCode(db, at, true); save(db); }      // tablet.for_forms
    return r;
  }
  if (p[0] === "consents") {
    need(role, "frontdesk", "technician", "provider", "admin");
    const c = db.consents!.rows.find((r) => r.consent_id === p[1]) ?? fail("form not found", 404);
    return consent(p[2] ?? "one", { id: p[1], body }, c.patient_id, { encounter_id: c.encounter_id });
  }
  if (p[0] === "documents") { need(role, "frontdesk", "admin"); const r = demoPapers(db, p, q, method, body, { ...paperHelp(db), fail: (why: string, status: number, detail?: any) => fail(why, status, detail) }); return method === "GET" ? r : done(r); }
  if (p[0] === "surgeries") {
    need(role, ...(p[2] === "day" ? ["provider", "technician"] : ["change", "off"].includes(p[2]) || p[1] === "open" ? ["frontdesk", "admin", "technician", "provider"] : ["provider"]));
    if (p[1] === "open") {   // every list of patients asks this, and the server's code takes seconds to start on a new page: the answer stands until one of the rows it is made from changes
      const key = mark([3, today(), surgData(db, USERS, localIso)]), known = db.checked?.[`operations ${role}`];
      if (known?.key === key) return known.found;
      const found = await operate("open"); (db.checked ??= {})[`operations ${role}`] = { key, found }; save(db); return found;
    }
    if (p[1] === "my-text") return operate("my-text", { id: p[2] });
    return operate(p[2] !== "day" ? p[2] : p[3] ? "day-back" : method === "GET" ? "day" : "write-day", { id: p[1], body }, (db.surgeries!.find((s) => s.surgery_id === p[1]) ?? fail("operation not found", 404)).patient_id);
  }
  if (p[0] === "patients" && p[2] === "surgeries") { need(role, ...(method === "GET" ? ["frontdesk", "admin", "technician", "provider", "biller"] : ["provider"])); return operate(method === "GET" ? "page" : "plan", { body }, p[1]); }
  if (p[0] === "patients" && (p[2] === "lens-plan" || p[2] === "lens-check")) { need(role, ...(p[2] === "lens-plan" && method !== "GET" ? ["provider"] : ["provider", "technician"])); return operate(p[2] === "lens-check" ? p[2] : method === "GET" ? "lens-plan" : "set-lens", { body }, p[1]); }
  if (path === "/clinic/surgery-center") { need(role, "frontdesk", "technician", "provider", "admin"); if (method === "PUT") { need(role, "admin"); db.center_off = !body.on; } return done({ on: !db.center_off }); }
  if (path === "/clinic/tablet") { need(role, "frontdesk", "technician", "admin"); if (method === "PUT") { need(role, "admin"); db.tablet_off = !body.on; } return done({ on: !db.tablet_off }); }
  if (p[0] === "encounters" && p[2] === "tablet") {
    need(role, "frontdesk", "technician", "admin"); const e = enc(p[1]);
    if (!openVisit(e)) fail("this visit is closed", 409);
    if (db.tablet_off) fail("Checking in on a tablet is switched off in Settings.", 409);
    tabletCode(db, e); return done(tabletAt(db, p[1]));
  }
  const chartNow = (pid: string) => ({ ...lists(pid, true), tasks: tasksOf(db, pid), tablets: tabletsOf(db, pid), histories: historiesOf(db, pid) });
  const closed = (pid: string, title: string, visit?: string) => db.tasks.filter((x) => x.patient_id === pid && x.title === title && x.status === "open" && (!visit || x.encounter_id === visit)).forEach((x) => Object.assign(x, { status: "done", done_at: now(), done_by: me.sub, resolution: "looked at" }));
  const historyOf = async (pid: string, visit?: string | null): Promise<Row> => {      // only answers that wait need the server's code: every other page of the chart is there at once
    const rows = historiesOf(db, pid).map((h) => ({ history_id: h.history_id, said: h.said, lines: h.lines, by: h.by, recorded_at: h.recorded_at, from_patient: !!h.checkin_id })), waits = (db.tablets ?? []).some((x) => x.patient_id === pid && x.answers && !x.reviewed_at);
    const at = visit ? tabletAt(db, visit) : null;
    return { history: rows[0] ?? null, earlier: rows.slice(1, 20), checkin: waits ? await ask("tablet-waiting", { patient_id: pid }, undefined, chartNow(pid)) : null, tablet: at && { state: at.state, code: at.code } };
  };
  if (p[0] === "patients" && p[2] === "history") {
    need(role, "provider", "technician", "admin"); pat(p[1]);
    if (method === "GET") return historyOf(p[1], q.get("visit"));
    const last = () => (db.histories ?? []).filter((h) => h.patient_id === p[1]).at(-1), r = await ask("history-lines", body);
    if ((last()?.history_id ?? null) !== body.after) fail("Somebody has changed the history meanwhile. Look at it again.", 409);
    if (JSON.stringify(last()?.said) !== JSON.stringify(r.said)) (db.histories ??= []).push({ history_id: uid(), patient_id: p[1], checkin_id: null, ...r, by: USERS.find((u) => u.role === role)!.full_name, recorded_at: now() });
    save(db); return historyOf(p[1]);
  }
  /** The patient has left, or the visit is cancelled: tablet.at_end. Every row has to be looked up anew behind it (ask). */
  const tabletEnd = async (e: Row) => {
    if (fromHome(db, e) || db.tablets?.length) save(db);      // ask() reads everything anew
    if (!(db.tablets ?? []).some((t) => t.patient_id === e.patient_id)) return;
    const tasks = await ask("tablet-end", {}, e.encounter_id);
    for (const [kind, title, eye, to, detail] of tasks) task(db, e.patient_id, e.encounter_id, kind, title, eye, to, null, detail);
    for (const t of db.tablets!) if (t.encounter_id === e.encounter_id && !t.done_at) t.closed_at ??= now();
  };
  if (p[0] === "tablet-checkins") {
    const t = (db.tablets ?? []).find((x) => x.checkin_id === p[1]) ?? fail("check-in not found", 404), pid = t.patient_id, by = USERS.find((u) => u.role === role)!.full_name;
    if (p[2] === "contact") {
      need(role, "frontdesk", "technician", "admin");
      if (!tabletOver(db, t) || t.contact_at || t.contact_state !== body.state) fail("This has changed meanwhile. Look at it again.", 409);
      const take = t.contact.filter((c: Row) => c.key !== "insurance" && body.keep.includes(c.key));
      for (const c of take) pat(pid)[c.key] = c.key === "needs_interpreter" ? c.new === "yes" : c.new;
      const settled = db.tablets!.filter((y) => y.patient_id === pid && !y.contact_at && [t.checkin_id, ...(t.shown?.from ?? [])].includes(y.checkin_id));
      for (const y of settled) { y.contact_at = now(); if (!y.done_at) y.closed_at ??= now(); }
      for (const y of settled) if (!contactOf(db, y.encounter_id)) closed(pid, "The patient wrote new contact details on the tablet", y.encounter_id);
      return done({ changed: take.map((c: Row) => c.key).sort() });
    }
    need(role, "provider", "technician", "admin");
    const x = await ask("tablet-press", { checkin_id: p[1], ...body }, undefined, chartNow(pid)), at = (db.tablets ?? []).find((y) => y.checkin_id === p[1])!, e = db.encounters.find((y) => y.encounter_id === at.encounter_id)!, recorded_at = now();
    if (at.reviewed_at) fail("The answers or the chart have changed meanwhile. Look at the lines again.", 409);
    if (x.reason) e.chief_complaint = x.reason;
    for (const a of x.allergies) db.allergies.push({ allergy_id: uid(), patient_id: pid, ...a, severity: null, source: "patient", recorded_at });
    for (const m of x.medications) db.medications.push({ med_id: uid(), patient_id: pid, ...m, status: "active", erx_status: "n/a", source: "patient", recorded_at });
    for (const m of db.medications.filter((y) => x.off.includes(y.med_id))) Object.assign(m, { use_kind: "not using", use_words: "Said at check-in: does not take it any more", use_on: today(), use_by: me.sub, use_encounter: openVisit(e) ? e.encounter_id : null });
    for (const m of db.medications.filter((y) => x.again.includes(y.med_id))) Object.assign(m, noUse());
    for (const d of x.problems) db.problems.push({ problem_id: uid(), patient_id: pid, code: null, description: d, eye: "NA", status: "active", source: "patient", recorded_at });
    for (const l of x.reviews) (db.asked ??= []).push({ patient_id: pid, ...l, by, asked_on: today(), reviewed_at: now() });
    if (x.said) (db.histories ??= []).push({ history_id: uid(), patient_id: pid, checkin_id: p[1], said: x.said, lines: x.lines, by, recorded_at });
    for (const y of db.tablets!) if (y.patient_id === pid && y.answers && !y.reviewed_at && x.settled.includes(y.checkin_id)) { y.reviewed_at = now(); if (!y.done_at) y.closed_at ??= now(); }
    if (!db.tablets!.some((y) => y.patient_id === pid && y.answers && !y.reviewed_at)) closed(pid, "Look at what the patient answered at check-in");
    save(db); met(await ask("met", {}, undefined, chartNow(pid)));
    save(db); return historyOf(pid, e.encounter_id);
  }
  const openEnc = (id: string) => {
    const e = enc(id);
    if (role !== "provider" || e.provider_id !== me.sub) fail("only the encounter's provider can process or sign it", 403);
    if (!["queued", "in-progress"].includes(e.status)) fail(e.status === "cancelled" ? "this visit was cancelled" : "encounter already signed", 409);
    return e;
  };

  // Dictated words that are in no note yet (backend/app/spoken_words.py): the demo keeps them in this browser, like everything else.
  const oneLine = (s: string) => s.replace(/\s+/g, " ").trim(), isIn = (words: string, note: string) => `${oneLine(note)} `.startsWith(`${oneLine(words)} `);
  const kept = (eid: string) => { const k = db.words?.[eid]; return k?.words && Date.parse(k.saved_at!) > Date.now() - 864e5 ? k : { words: "", draft_version: 0, revision: k?.revision ?? 0, saved_at: null }; };
  const keep = (eid: string, words: string, draft_version = 0, always = false) => { const k = db.words?.[eid]; if (always || words || k?.words) (db.words ??= {})[eid] = { words, draft_version, revision: (k?.revision ?? 0) + 1, saved_at: now() }; };
  // what the assistant keeps with an open visit, for a day
  const held = (eid: string, kind: "reminder" | "seen") => (db.kept?.[eid] ?? []).filter((x) => x.kind === kind && !x.done && Date.parse(x.saved_at) > Date.now() - 864e5);
  const remindersOf = (e: Row) => (e.provider_id === me.sub ? held(e.encounter_id, "reminder").length : 0);
  const wordsKept = (e: Row) => e.provider_id === me.sub && !!kept(e.encounter_id).words;
  const noted = (eid: string, transcript: string) => { if (kept(eid).words && isIn(kept(eid).words, transcript)) { keep(eid, ""); save(db); } };

  if (path === "/providers") return USERS.filter((u) => u.role === "provider");
  if (path === "/clinic/hours") return hoursOf();
  if (path === "/clinic/offices") return { offices: [], plan: {} };      // one office: nothing of several ones stands anywhere
  if (path === "/appointments/to-move") return [];

  // patients + chart
  if (path === "/patients/search") {
    return find(db.patients, body?.q ?? "", (id) => [...db.encounters].reverse().find((e) => e.patient_id === id)?.provider_id ?? null);
  }
  if (p[0] === "patients" && body?.language != null && !(body.language = String(body.language).trim())) fail("language: is empty or only whitespace", 422);
  if (p[0] === "patients" && body?.needs_interpreter != null) body.needs_interpreter = String(body.needs_interpreter) === "true";   // a form sends text
  if (p[0] === "patients" && p.length === 1 && method === "POST") {
    need(role, "frontdesk", "provider", "technician", "admin");
    if (!String(body.first_name ?? "").trim() || !String(body.last_name ?? "").trim() || !body.dob || body.dob > today() || body.dob < "1900") fail("check the name and the birthday", 422);
    const same = near(db.patients, body);
    if (same.length && q.get("confirm_new") !== "true") fail("possible duplicate", 409, { possible_duplicates: same });
    const { seen: _seen, ...data } = body, row = { patient_id: uid(), sex: "U", ...data, created_at: now() };
    db.patients.push(row); return done(row);
  }
  if (p[0] === "patients" && p[2] === "correct") {
    need(role, "frontdesk", "provider", "technician", "admin");
    const pt = pat(p[1]), old = Object.fromEntries(["first_name", "last_name", "dob", "sex"].map((k) => [k, pt[k] ?? "U"])), who = Object.fromEntries(Object.keys(old).map((k) => [k, String(body[k] ?? "").trim()]));
    if (String(body.reason ?? "").trim().length < 3) fail("reason: write why this is changed", 422);
    if (JSON.stringify(old) === JSON.stringify(who)) fail("nothing is different from what is on file", 422);
    if (!who.first_name || !who.last_name || !(who.dob >= "1900" && who.dob <= today())) fail("check the name and the birthday", 422);
    const same = near(db.patients.filter((x) => x !== pt && !near([x], pt).length), { ...who, phone: pt.phone }), other = !near([{ ...pt, phone: "" }], who).length;
    if ((other || same.length) && !body.confirm) fail("Look again before this is saved.", 409, { message: "Look again before this is saved.", different_person: other, possible_duplicates: same });
    (pt.corrections ??= []).unshift({ correction_id: uid(), ...old, reason: String(body.reason).trim(), corrected_at: now(), corrected_by_name: USERS.find((u) => u.role === role)!.full_name });
    return done({ ...Object.assign(pt, who), insurance: null });
  }
  if (p[0] === "patients" && p.length === 2 && method === "PATCH") return done(Object.assign(pat(p[1]), body));
  if (p[0] === "patients" && p.length === 2) {
    const pt = pat(p[1]), encs = db.encounters.filter((e) => e.patient_id === p[1]);
    const ids = new Set(encs.map((e) => e.encounter_id));
    const all: Row = { encounters: [...encs].sort((a, b) => b.created_at.localeCompare(a.created_at)),
      appointments: db.appointments.filter((a) => a.patient_id === p[1]), eligibility: db.eligibility.filter((e) => e.patient_id === p[1]).reverse(),
      prior_auths: [], prescriptions: lensData(db, p[1]).rows.length ? await lenses("chart", p[1]).catch(() => []) : [], imaging: scansOf(db, p[1]), recalls: db.recalls.filter((r) => r.patient_id === p[1]), ...lists(p[1]), treatments: treated(p[1]),
      notes: db.notes.filter((n) => ids.has(n.encounter_id) && n.kind !== "ai_draft").reverse(), next_time: nextRows(db, p[1]),
      tasks: db.tasks.filter((t) => t.patient_id === p[1] && (!SECTIONS[role] || t.role === role)).map((t) => ({ ...t, operation: isOperation(db, t) })), claims: db.claims.filter((c) => ids.has(c.encounter_id)) };
    if (!SECTIONS[role]) return { ...pt, ...all };
    return { ...pt, ...Object.fromEntries(SECTIONS[role].map((k) => [k, all[k]])), sections: SECTIONS[role], encounters: all.encounters.map(({ chief_complaint, ...e }: Row) => e) };
  }
  if (p[0] === "balances" || p[2] === "account" || p[2] === "payments" && p[0] !== "glasses-orders" || p[0] === "payments" && !(db.payments ?? []).some((x) => x.payment_id === p[1] && x.for_order)) need(role, "frontdesk", "biller", "admin");
  if (path === "/clinic/billing-rules") {
    need(role, ...(body ? ["admin"] : ["frontdesk", "biller", "admin"]));
    if (body) { db.meta = { ...db.meta!, rules: { writeoff_limit: Number(body.writeoff_limit).toFixed(2), self_pay_discount: body.self_pay_discount } }; return done(rules(db)); }
    return rules(db);
  }
  if (path === "/clinic/prices") {
    need(role, ...(body ? ["admin"] : ["biller", "admin"]));
    if (body) fail("the demo keeps its sample prices");
    const { prices, names } = await ask("codes", {});
    return Object.entries(prices).filter(([code]) => code !== "99024").map(([code, price]) => ({ code, words: names[code] ?? code, price: Number(price), from: null, source: "sample", next: null, waiting: 0, unit: null, dose: null }));
  }
  const pair = await glassesRoutes({ db: () => db, p, path, method, body, role: role!, need, fail, done, ask, uid, now, today, by: USERS.find((u) => u.user_id === me.sub)!.full_name }); if (pair !== undefined) return pair;
  // what is open for glasses stands beside the balance, never in it
  const forGlasses = async (pid: string) => { const x: any = await glassesRoutes({ db: () => db, p: ["patients", pid, "glasses"], path: "", method: "GET", body: undefined, role: "admin", need: () => {}, fail, done, ask, uid, now, today, by: "" }); return (x.orders ?? []).filter((o: Row) => o.money.left).map((o: Row) => ({ number: o.number, left_to_pay: o.money.left.toFixed(2) })).sort((a: Row, b: Row) => a.number - b.number); };
  const cost = await costRoutes({ db: () => db, p, path, method, body, role: role!, need, fail, pat, ask, done, account, askInsurer, rules, now, localIso, today, me: USERS.find((u) => u.user_id === me.sub)!, users: USERS }); if (cost !== undefined) return p[0] === "patients" && p[2] === "account" ? { ...cost, glasses: await forGlasses(p[1]) } : cost;
  if (p[0] === "patients" && p[2] === "write-offs") {
    need(role, "biller", "admin"); pat(p[1]);
    const all = (db.payments ??= []), a = account(db, p[1]), most = Number(rules(db).writeoff_limit), had = all.find((x) => x.payment_id === body.payment_id);
    if (had) return had;
    const given = a.payments.filter((x) => x.kind === "writeoff" && !x.voided && !x.lapsed).reduce((n, x) => n + Number(x.amount), 0);
    const v = a.visits.find((x) => x.claim_id === body.claim_id) ?? fail("visit not found", 404);
    if (Number(body.amount) > Number(v.share) - Number(v.written_off)) fail("more than this visit still costs the patient cannot be written off; reload the page", 409);
    if (Number(body.amount) > Number(a.balance)) fail("more than the patient owes now cannot be written off", 409);
    if (role !== "admin" && given + Number(body.amount) > most) fail(`an administrator must write this off: a biller may write off $${most.toFixed(2)} per patient in a year, and $${given.toFixed(2)} is used`, 409);
    const row = { payment_id: body.payment_id, patient_id: p[1], kind: "writeoff", amount: Number(body.amount).toFixed(2), method: "writeoff", for_claim: body.claim_id, note: body.reason, voids: null, taken_by_name: USERS.find((u) => u.role === role)!.full_name, taken_at: now() };
    all.push(row); return done(row);
  }
  if ((p[0] === "patients" && p[2] === "payments") || (p[0] === "payments" && p[2] === "void")) {
    const all = (db.payments ??= []), old = p[2] === "void" ? all.find((x) => x.payment_id === p[1]) ?? fail("payment not found", 404) : null;
    const pid = old ? old.patient_id : pat(p[1]).patient_id, amount = old ? -Number(old.amount) : (body.kind === "refund" ? -1 : 1) * Number(body.amount);
    if (all.some((x) => x.payment_id === body.payment_id)) return done(all.find((x) => x.payment_id === body.payment_id)!);
    if (old && all.some((x) => x.voids === old.payment_id)) fail("this payment was already voided", 409);
    if (old?.kind === "writeoff") need(role, "biller", "admin");
    if (old?.kind !== "writeoff" && Number(account(db, pid).received) + amount < 0) fail("more would go back than the patient has paid", 409);
    const row = { payment_id: body.payment_id, patient_id: pid, kind: old ? "void" : body.kind, amount: amount.toFixed(2), method: old?.method ?? body.method, for_claim: old?.for_claim ?? null, note: body.reason ?? body.note,
      voids: old?.payment_id ?? null, taken_by_name: USERS.find((u) => u.role === role)!.full_name, taken_at: now() };
    all.push(row); return done(row);
  }
  if (p[0] === "patients" && ["allergies", "medications", "problems"].includes(p[2])) {
    pat(p[1]); need(role, "provider", "technician", "admin", ...(p[2] === "problems" ? [] : ["frontdesk"]));
    const words = String(body.substance ?? body.name ?? "").toLowerCase().replace(/[./]/g, "").split(/[\s,;:]+/).filter(Boolean);
    if (p[2] !== "problems" && words.some((w) => /^(no|none|nil|na|nk[dfm]?a|denies)$/.test(w)) && words.every((w) => /^(no|none|nil|na|nk[dfm]?a|denies|any|known|current(ly)?|reported|food|drugs?|environmental|other|and|or|to|meds?|medications?|medicines?|allerg(y|ies)|patient|pt)$/.test(w))) fail("if the patient has none, use the button that says so", 422);
    if (p[2] === "problems" ? !body.description || (body.code != null && !/^[A-Z]\d{2}(\.\w{1,4})?$/.test(body.code)) : !words.length) fail(p[2] === "problems" ? "write what it is, and a code like H40.1131 or none" : "write what it is", 422);
    const { unless_listed, ...entry } = body;
    if (unless_listed && db.medications.some((m) => m.patient_id === p[1] && m.status === "active" && m.name.trim().toLowerCase() === body.name.trim().toLowerCase() && m.eye === (body.eye ?? "NA"))) fail("it is on the list already: somebody has put it there meanwhile", 409);
    const nothing = p[2] === "allergies" ? { reaction: null, severity: null } : p[2] === "medications" ? { eye: null, sig: null } : { eye: null, code: null };      // a box nobody filled in is an empty column, as on the server: the engine reads every one
    const row = { ...nothing, patient_id: p[1], source: role, recorded_at: now(), ...entry,
      ...(p[2] === "allergies" ? { allergy_id: uid() } : p[2] === "medications" ? { med_id: uid(), status: "active", erx_status: "n/a", sig: entry.sig ?? null } : { problem_id: uid(), status: "active" }) };
    (db as any)[p[2]].push(row); save(db);
    // what a visit asked to record is on the chart now: its reminder is over (the server's words decide; only asked when there is one)
    const waiting = db.tasks.filter((t) => t.patient_id === p[1] && t.status === "open" && t.role === "technician" && t.kind === "clinical"), l = lists(p[1], true);
    if (waiting.length) {
      met(await ask("met", {}, undefined, { tasks: waiting, allergies: l.allergies, problems: l.problems, medications: l.medications }).catch(() => [])); save(db);
    }
    return row;
  }
  const leftUnseen = (e: Row) => db.appointments.some((a) => a.encounter_id === e.encounter_id && a.status === "left") && !db.notes.some((n) => n.encounter_id === e.encounter_id);
  if (p[0] === "stock" && !body) {
    need(role, "provider", "technician", "admin", ...(p[1] === "open" ? [] : ["biller"]));
    return p[1] === "open" ? openStock(db, leftUnseen, today(), ymd(addDays(30))) : p[1] === "given" ? givenOf(db, q.get("lot_id")) : { products: shelf(db.stock!, today(), ymd(addDays(30))), unbilled: 0 };
  }
  if (p[0] === "stock" || p[2] === "draws" || p[0] === "draws" || p[2] === "box") {
    need(role, "provider", "technician", "admin");
    const x = await changeStock(() => db, p, body, USERS.find((u) => u.role === role)!.full_name, FOR_STOCK, fail, (e, drug, eye) => ask("drawn", { drug, eye }, e.encounter_id),
      (pid, eid, title, eye, detail) => task(db, pid, eid, "clinical", title, eye, "provider", null, detail, true));
    return done(x);
  }
  if (p[2] === "treatments" || p[0] === "treatments") {
    need(role, "provider", "technician", "admin");
    const by = USERS.find((u) => u.role === role)!.full_name;
    if (p[0] === "patients") {
      pat(p[1]);
      if (!said(body.name) || !body.done_on) fail("say what was done and when", 422);
      if (!["OD", "OS", "OU", "NA"].includes(body.eye) || String(body.name).length > 200) fail("which eye?", 422);
      if (body.done_on < (pat(p[1]).dob ?? "1900-01-01")) fail(`the date ${body.done_on} is before the patient was born: check the year`, 422);
      if (body.done_on > today()) fail("the date is in the future: a treatment is recorded once it was given", 422);
      const rows = (body.eye === "OU" ? ["OD", "OS"] : [body.eye]).map((eye: string) => ({ treatment_id: uid(), patient_id: p[1], encounter_id: null, code: null, name: said(body.name), eye, drug: said(body.drug), lot: said(body.lot),
        done_on: body.done_on, note: said(body.note), source: role, recorded_by_name: by, recorded_at: now() }));
      db.treatments!.push(...rows); return done(rows);
    }
    const t = db.treatments!.find((x) => x.treatment_id === p[1] && !x.removed_at) ?? fail("treatment not found or already taken off", 409);
    const answered = (how: string) => db.tasks.filter((x) => x.encounter_id === t.encounter_id && x.title === drugAsk(t) && x.status === "open").forEach((x) => Object.assign(x, { status: "done", done_at: now(), done_by: me.sub, resolution: how }));
    if (p[2] === "fill") {
      if (!said(body.drug) && !said(body.lot)) fail("nothing to add", 422);
      if ((said(body.drug) && t.drug) || (said(body.lot) && t.lot)) fail("already recorded: if it is wrong, take the treatment off with a reason and enter it again", 409);
      const drug = said(body.drug), lot = said(body.lot);
      // nobody could compare it before the signature: the physician hears of a clash with the chart now
      const wrong: string[] = drug ? await ask("filled", { ...t, drug }, undefined, visitOf(db, { ...t }, me.sub)) : [];
      const full = db.treatments!.find((x) => x.treatment_id === t.treatment_id && !x.removed_at && !(drug && x.drug) && !(lot && x.lot));   // read again: while the check ran, another window may have been quicker
      if (!full) return fail("already recorded: if it is wrong, take the treatment off with a reason and enter it again", 409);
      Object.assign(full, { drug: full.drug ?? drug, lot: full.lot ?? lot, filled_at: now() }); linkDose(db, full, FOR_STOCK);
      if (drug) answered(`recorded on the chart: ${full.drug}`);
      if (wrong.length) task(db, t.patient_id, t.encounter_id, "clinical", `Drug warning after the injection: ${full.drug}`, t.eye !== "NA" ? t.eye : null, "provider", null, `The drug was recorded after the visit was signed. ${wrong.join(". ")}.`.slice(0, 2000), true);
      return done(full);
    }
    if (t.surgery_id) fail("This stands here because an operative note says so. The surgeon takes that note back on the page Surgery, and it goes with it.", 409);
    if (String(body.reason).trim().length < 3) fail("give a reason", 422);
    if (role !== "provider" && t.source === "signed visit") fail("this treatment is part of a signed note: only a physician can take it off", 403);
    answered(`taken off the chart: ${body.reason}`); doseBack(db, t.treatment_id);
    return done(Object.assign(t, { removed_at: now(), removed_reason: body.reason, removed_by_name: by }));
  }
  if (p[0] === "problems" && p[2] === "end") {
    need(role, "provider", "technician", "admin");
    const x = db.problems.find((y) => y.problem_id === p[1] && y.status === "active") ?? fail("problem not found or already ended", 409);
    if (String(body.reason).trim().length < 3) fail("give a reason", 422);
    if (role !== "provider" && (x.encounter_id || x.source === "signed visit")) fail("this diagnosis was signed by a physician: only a physician can end it", 403);
    if (role !== "provider") task(db, x.patient_id, null, "clinical", `Problem taken off the list: ${x.description}`, x.eye, "provider", null, `${body.outcome === "resolved" ? "Resolved" : "Entered by mistake"}: ${body.reason}. If that is wrong, record the problem again.`);
    (db.off_by ??= {})[x.problem_id] = me.sub;
    const back = body.outcome === "mistake" ? db.problems.filter((y) => y.replaced_by === x.problem_id && y.status === "replaced") : [];   // the disease does not go with the wrong stage
    for (const y of back) Object.assign(y, { status: "active", ended_at: null, ended_by_name: null, ended_reason: null, replaced_by: null });
    return done({ ...Object.assign(x, { status: body.outcome, ended_at: now(), ended_reason: body.reason }), back_on_list: back });
  }
  if (p[0] === "allergies" && p[2] === "remove") {
    need(role, "provider", "technician", "admin");
    const a = db.allergies.find((x) => x.allergy_id === p[1]) ?? fail("allergy not found or already taken off the list", 409);
    if (String(body.reason).trim().length < 3) fail("give a reason", 422);
    db.allergies = db.allergies.filter((x) => x !== a); (db.off_by ??= {})[a.allergy_id] = me.sub;
    (db.allergies_off ??= []).push({ ...a, removed_at: now(), removed_reason: String(body.reason).trim() });      // for "what changed since ..."; the real server also keeps who
    db.asked = (db.asked ?? []).filter((x) => x.patient_id !== a.patient_id || x.list !== "allergies");
    if (role !== "provider") task(db, a.patient_id, null, "clinical", `Allergy taken off the list: ${a.substance}`, null, "provider", null, `Reason: ${body.reason}. If that is wrong, record the allergy again.`);
    return done(a);
  }
  if (p[0] === "patients" && p[2] === "asked") {
    pat(p[1]);
    const on = (lists(p[1], true) as any)[body.list].map((x: Row) => x.allergy_id ?? x.med_id);
    if (on.length !== body.shown.length || on.some((x: string) => !body.shown.includes(x))) fail("This list has changed since it was opened. Reload it and ask again.", 409);
    (db.asked ??= []).push({ patient_id: p[1], list: body.list, none: !body.shown.length, by: USERS.find((u) => u.role === role)!.full_name, asked_on: today(), reviewed_at: now() });
    return done(lists(p[1]).asked);
  }
  if (p[0] === "medications" && p[2] === "use") {
    need(role, "provider", "technician", "admin");
    if (!body.kind !== !body.words) fail("the words and what they mean belong together", 422);
    if (body.on && body.on > today()) fail("that day is still to come", 422);
    const m = db.medications.find((x) => x.med_id === p[1] && x.status === "active") ?? fail("medication not found or already stopped", 409), stands = m.use_words ?? null;
    if (stands !== (body.seen || null) && stands !== (body.words || null)) fail("somebody has changed what stands on this line meanwhile: look at it again", 409);
    return medsDone(m.patient_id, Object.assign(m, body.kind ? { use_kind: body.kind, use_words: String(body.words).trim(), use_on: body.on ?? today(), use_by: me.sub, use_encounter: body.encounter_id ?? null } : noUse()));
  }
  if (p[0] === "medications" && p[2] === "stop") {
    const m = db.medications.find((x) => x.med_id === p[1] && x.status === "active") ?? fail("medication not found or already stopped", 409);
    need(role, "provider", "technician", "admin");
    const by = USERS.find((u) => u.role === role)!.full_name;
    if (m.source === "signed visit" && m.encounter_id || db.tasks.some((t) => t.refill_of === m.med_id)) {   // prescribed here: it may still wait to be sent, or be at the pharmacy
      const tasks = await ask("stop-med", { reason: body?.reason ?? null }, undefined, { medications: [m, ...db.medications.filter((x) => x.patient_id === m.patient_id && x.status === "active" && x !== m)], tasks: tasksOf(db, m.patient_id), patient: pat(m.patient_id) });
      for (const [kind, title, eye, to, detail] of tasks) task(db, m.patient_id, m.encounter_id, kind, title, eye, to, null, detail);
      return medsDone(m.patient_id, Object.assign(db.medications.find((x) => x.med_id === p[1])!, { stopped_by_name: by }));
    }
    return medsDone(m.patient_id, Object.assign(m, { status: "stopped", stopped_at: now(), stopped_reason: body?.reason ?? null, mistake: !!body?.mistake, stopped_by_name: by }));
  }

  // texts before a visit
  const texted = textsOf(db, TEXTS(db), role, method, p, body, fail, () => save(db)); if (texted !== undefined) return done(p[0] === "patients" && !p[3] ? { ...(texted as Row), ...feedbackOf(db, p[1]) } : texted);

  // scheduling
  const end = (a: Row) => Date.parse(a.starts_at) + (a.minutes ?? 20) * 6e4, alsoThen = (a: Row) => db.appointments.filter((x) => x !== a && x.appointment_id !== a.appointment_id && !["cancelled", "no-show", "left"].includes(x.status) && Date.parse(x.starts_at) < end(a) && Date.parse(a.starts_at) < end(x)).map((x) => withName(db, x));
  if (path.startsWith("/appointments/week")) return week(db, q.get("day")!, "Dr. Demo Provider", (r) => waits(db, r)[1]);
  if (path === "/waiting") return waiting(db, hoursOf(), "Dr. Demo Provider", (r) => waits(db, r)[1]);
  if (p[0] === "appointments" && p[2] === "sooner" || p[0] === "freed-times") {
    const a = db.appointments.find((x) => x.appointment_id === (p[0] === "appointments" ? p[1] : body.appointment_id) && x.status === "scheduled") ?? fail("not an open appointment", 404);
    if (p[0] === "appointments") return done(Object.assign(a, bookingKept({ sooner: body.sooner }, a)));
    if (p[2] === "no") return done(Object.assign(a, { sooner_no: [...new Set([...(a.sooner_no ?? []), p[1]])] }));
    const l = waiting(db, hoursOf(), "Dr. Demo Provider", (r) => waits(db, r)[1]), f = l.free.find((x) => x.freed_id === p[1]), w = l.waiting.find((x) => x.appointment_id === a.appointment_id);
    if (!w || w.starts_at !== body.starts_at) fail("this booking was changed meanwhile: nothing was moved. Look at the list again", 409);
    if (!f || f.room < w!.minutes) fail("this time is taken by now: nothing was moved", 409);
    if (!suits(f as any, w as any)) fail("this time does not suit this patient any more, another booking was made or changed meanwhile: nothing was moved. Look at the list again", 409);
    return demoApi(`/appointments/${a.appointment_id}/move`, "POST", { starts_at: f!.starts_at, provider_id: f!.provider_id, sooner: null }, auth);
  }
  if (path.startsWith("/appointments") && p.length === 1 && method === "GET") {
    const d = q.get("day") ?? today(), late = new Date(Date.now() - 12 * 36e5).toISOString();
    return db.appointments.filter((a) => (q.get("unresolved") === "true" ? (a.status === "scheduled" || (a.status === "checked-in" && !["signed", "billed"].includes(db.encounters.find((e) => e.encounter_id === a.encounter_id)!.status))) && a.starts_at < late : ymd(new Date(a.starts_at)) === d)).sort((a, b) => a.starts_at.localeCompare(b.starts_at)).map((a) => {
      const el = [...db.eligibility].reverse().find((x) => x.patient_id === a.patient_id && x.checked_at.slice(0, 10) === today()), back = db.recalls.find((r) => r.recall_id === a.recall_id && r.encounter_id && r.status === "scheduled");
      return { ...withName(db, a), estimate_due: a.status === "scheduled" && !String(db.patients.find((x) => x.patient_id === a.patient_id)!.insurance_payer_id ?? "").trim() && !(db.estimates ?? []).some((x) => x.appointment_id === a.appointment_id), injected: injected(db, db.recalls.find((r) => r.recall_id === a.recall_id)), visit_begun: a.status === "scheduled" && db.encounters.some((e) => e.patient_id === a.patient_id && e.provider_id === a.provider_id && e.date_of_service === ymd(new Date(a.starts_at)) && e.status !== "cancelled" && (!e.signed_at || e.signed_at > a.created_at) && !db.appointments.some((x) => x.encounter_id === e.encounter_id)), due_on: back?.due_on ?? null, late_after: back ? waits(db, back)[1] : null, provider: "Dr. Demo Provider", days_away: Math.round((Date.parse(ymd(new Date(a.starts_at))) - Date.parse(today())) / 864e5), visit_status: db.encounters.find((e) => e.encounter_id === a.encounter_id)?.status ?? null, note_started: db.notes.some((n) => n.encounter_id === a.encounter_id), intake_done: !!db.encounters.find((e) => e.encounter_id === a.encounter_id)?.intake_done_at, checked_out: false, insurance_active: el?.active ?? null, copay: el?.copay ?? null, balance: account(db, a.patient_id).balance, tablet: tabletAt(db, a.encounter_id) };
    });
  }
  if (p[0] === "appointments" && p.length === 1) {
    pat(body.patient_id);
    const same = db.appointments.filter((x) => x.patient_id === body.patient_id && ["scheduled", "checked-in"].includes(x.status) && ymd(new Date(x.starts_at)) === ymd(new Date(body.starts_at)));
    if (same.length && q.get("confirm_second") !== "true") fail("This patient already has an appointment that day.", 409, { already_booked: same.map((x) => ({ ...x, provider: "Dr. Demo Provider" })) });
    const a = { appointment_id: uid(), patient_id: body.patient_id, provider_id: body.provider_id ?? PROVIDER, starts_at: body.starts_at, reason: body.reason ?? null, status: "scheduled", encounter_id: null, ...bookingKept(body) };
    db.appointments.push(a); return done({ ...a, also_then: alsoThen(a) });
  }
  if (p[0] === "appointments" && p[2] === "move") {
    const a = db.appointments.find((x) => x.appointment_id === p[1]) ?? fail("appointment not found", 404);
    if (a.status !== "scheduled") fail(`appointment is ${a.status}`, 409);
    if (ymd(new Date(a.starts_at)) < today()) fail("that day is over: first say what became of the appointment (no-show or cancelled), then book the follow-up", 409);
    if (ymd(new Date(body.starts_at)) < today()) fail("choose today or a later day", 422);
    const r = ymd(new Date(body.starts_at)) !== ymd(new Date(a.starts_at)) && db.recalls.find((x) => x.recall_id === a.recall_id);
    if (Date.parse(body.starts_at) !== Date.parse(a.starts_at)) gaveBack(db, a, uid);
    if (Date.parse(body.starts_at) !== Date.parse(a.starts_at)) a.confirmed_at = null;
    Object.assign(a, { starts_at: body.starts_at, provider_id: body.provider_id ?? a.provider_id, ...bookingKept(body, a), ...BY_STAFF });
    if (r) lateOver(r);
    return done({ ...a, late: r ? bookedLate(r, a) : false, also_then: alsoThen(a) });
  }
  if (p[0] === "appointments" && p[2] === "check-in") {
    const a = db.appointments.find((x) => x.appointment_id === p[1]) ?? fail("appointment not found", 404);
    if (a.status !== "scheduled") fail(`appointment is ${a.status}`, 409);
    return done(checkIn(db, a));
  }
  if (p[0] === "appointments" && p[2] === "status") {
    if (body.status === "checked-in") {
      const a = db.appointments.find((x) => x.appointment_id === p[1] && x.status === "left" && ymd(new Date(x.starts_at)) === today()), r = a && db.recalls.find((x) => x.recall_id === a.recall_id && x.status === "due");
      if (!a || !r) fail("this cannot be taken back any more: book the patient again and check them in", 409);
      r!.status = "scheduled"; return done(Object.assign(a!, { status: "checked-in" }));
    }
    const booked = () => db.appointments.find((x) => x.appointment_id === p[1] && x.status === (body.status === "left" ? "checked-in" : "scheduled")) ?? fail("only a scheduled appointment can be marked no-show or cancelled", 409); let a = booked();
    if (body.status === "left" && db.notes.some((n) => n.encounter_id === a.encounter_id)) fail("the doctor has started this visit's note: it has to be finished and signed", 409);
    if (body.status === "left" && a.encounter_id) { await tabletEnd(enc(a.encounter_id)); a = booked(); nobodySeen(db, a.encounter_id); }
    // As the API: a missed or cancelled appointment goes on the follow-up list.
    const r = db.recalls.find((x) => x.recall_id === a.recall_id && ["due", "scheduled"].includes(x.status));
    if (r) { r.status = "due"; lateOver(r); notNeeded(db, r, me.sub); }
    else { a.recall_id = uid(); db.recalls.push({ recall_id: a.recall_id, patient_id: a.patient_id, encounter_id: null, due_on: ymd(new Date(a.starts_at)), reason: a.reason ?? "missed appointment", status: "due", created_at: now() }); }
    if (body.status === "cancelled") gaveBack(db, a, uid);
    if (body.status !== "left") notCome(db, a, uid);
    return done(Object.assign(a, { status: body.status }));
  }

  // encounters
  if (p[0] === "encounters" && p.length < 3) need(role, "provider", "technician", "admin");
  if (path === "/encounters" && method === "POST") {
    const e = { encounter_id: uid(), patient_id: body.patient_id, provider_id: body.provider_id ?? (role === "provider" ? me.sub : PROVIDER),
      date_of_service: today(), status: "queued", chief_complaint: null, created_at: now(), intake_done_at: null };
    db.encounters.push(e); return done(e);
  }
  const gone = (e: Row) => leftUnseen(e) && !e.intake_done_at && !db.findings[e.encounter_id] && !db.scans?.some((s) => s.encounter_id === e.encounter_id) && !db.words?.[e.encounter_id]?.words && !held(e.encounter_id, "reminder").length;   // as the API: measured, a physician still has to look
  if (p[0] === "encounters" && p.length === 1) return db.encounters.filter((e) => e.date_of_service === (q.get("day") ?? today()) && e.status !== "cancelled" && !gone(e)).map((e) => ({ ...enc(e.encounter_id), left_unseen: leftUnseen(e), reminders: remindersOf(e), words_kept: wordsKept(e), dilation_time: db.findings[e.encounter_id]?.dilation_time ?? null, note_started: db.notes.some((n) => n.encounter_id === e.encounter_id) }));
  if (path === "/diagnosis-codes") return ask("diagnosis-codes", body);
  if (p[0] === "ask-all") { need(role, "provider"); return ask("ask-all", Object.fromEntries(q), undefined, { all: allRows(db, (e) => e.status !== "cancelled" && !(gone(e) && !e.signed_at), leftUnseen) }); }      // a question about all patients (the visit assistant)
  if (p[0] === "get-ready") {      // "Get me ready for today" (backend/app/get_ready.py): the doctor's visits and bookings of one day, each patient with the whole chart
    need(role, "provider"); const day = q.get("day") ?? today(), until = new Date(); until.setDate(until.getDate() + 31);
    if (day < today() || day > ymd(until)) fail("day must be from today to 31 days ahead", 422);
    const signed = (e: Row) => ["signed", "billed"].includes(e.status), seen = db.encounters.filter((e) => e.provider_id === me.sub && e.date_of_service === day && e.status !== "cancelled" && !gone(e)), visits = seen.filter((e) => !signed(e)).sort((a, b) => a.created_at.localeCompare(b.created_at) || a.encounter_id.localeCompare(b.encounter_id));
    const begun = (a: Row) => db.encounters.some((e) => e.patient_id === a.patient_id && e.provider_id === a.provider_id && e.date_of_service === day && e.status !== "cancelled" && e.signed_at && e.signed_at > a.created_at && !db.appointments.some((x) => x.encounter_id === e.encounter_id));
    const booked = db.appointments.filter((a) => (a.provider_id ?? PROVIDER) === me.sub && a.status === "scheduled" && ymd(new Date(a.starts_at)) === day && !begun(a)).sort((a, b) => a.starts_at.localeCompare(b.starts_at) || a.appointment_id.localeCompare(b.appointment_id)), named = (pid: string) => (({ patient_id, first_name, last_name, dob }) => ({ patient_id, first_name, last_name, dob }))(pat(pid) as any);
    const people = [...new Set([...visits, ...booked].map((x) => x.patient_id as string))].map((pid) => {
      const e: Row = visits.find((x) => x.patient_id === pid) ?? { encounter_id: "00000000-0000-0000-0000-000000000000", patient_id: pid, provider_id: me.sub, date_of_service: day, status: "queued", chief_complaint: null, created_at: now() };
      const v = visitOf(db, e, me.sub); return { ...v, patient_id: pid, encounter: { signed_at: null, ...v.encounter }, next_shown: nextShown(db, e), gone: db.encounters.filter((x) => x.patient_id === pid && gone(x)).map((x) => x.encounter_id), chart: chartOf(db, e, lists(pid).asked) };
    });
    const rows = await ask("get-ready", {}, undefined, { for_day: day, people, booked: booked.map((a) => ({ appointment_id: a.appointment_id, starts_at: localIso(a.starts_at), reason: a.reason ?? null, ...named(a.patient_id) })),
      day_visits: visits.map((e) => { const a = db.appointments.filter((x) => x.encounter_id === e.encounter_id && ["checked-in", "left"].includes(x.status)).sort((x, y) => x.starts_at.localeCompare(y.starts_at))[0]; return { urgent_noted: null, urgent_noted_at: null, signed_at: null, chief_complaint: null, ...e, ...named(e.patient_id), created_at: localIso(e.created_at), starts_at: a ? localIso(a.starts_at) : null, left_unseen: leftUnseen(e), note_started: db.notes.some((n) => n.encounter_id === e.encounter_id) }; }) });
    return { day, signed: seen.length - visits.length, rows };
  }
  if (path === "/missing-tests") {      // tests nobody has done for long, for the technician (backend/app/missing_tests.py)
    need(role, "technician"); const out: Row[] = [];
    for (const e of db.encounters.filter((x) => x.date_of_service === today() && ["queued", "in-progress"].includes(x.status) && !x.intake_done_at && !leftUnseen(x)).sort((a, b) => a.created_at.localeCompare(b.created_at) || a.encounter_id.localeCompare(b.encounter_id))) {
      const { tests } = await ask("missing-tests", {}, e.encounter_id);
      if (tests.length) out.push({ encounter_id: e.encounter_id, patient_id: e.patient_id, tests, failed: false });
    }
    return out;
  }
  if (p[0] === "encounters" && p[2] === "missing-tests") { need(role, "provider", "technician", "admin"); return ["queued", "in-progress"].includes(enc(p[1]).status) ? ask("missing-tests", {}, p[1]) : { tests: [] }; }
  if (path === "/billing-codes") return ask("billing-codes", {});
  if (path === "/encounters/unsigned") return db.encounters.filter((e) => e.provider_id === me.sub && ["queued", "in-progress"].includes(e.status) && e.date_of_service < today()
    && !gone(e))
    .sort((a, b) => (a.date_of_service + a.created_at).localeCompare(b.date_of_service + b.created_at)).map((e) => ({ ...enc(e.encounter_id), left_unseen: leftUnseen(e), reminders: remindersOf(e), words_kept: wordsKept(e), note_started: db.notes.some((n) => n.encounter_id === e.encounter_id) }));
  const pictured = (pid: string) => ({ patient: (({ patient_id, first_name, last_name, dob }) => ({ patient_id, first_name, last_name, dob }))(pat(pid) as any), storage: { backend: "demo", production_ready: false } });
  /** What backend/app/scan_reads.py needs of a visit: its notes and the physician's copy. */
  const scanVisit = (e: Row) => ({ encounter: { ...enc(e.encounter_id) }, notes: db.notes.filter((n) => n.encounter_id === e.encounter_id).map((n) => ({ ...n, created_at: localIso(n.created_at) })), working: db.drafts?.find((x) => x.encounter_id === e.encounter_id) ?? null });
  const contextOf = (e: Row, none?: Row): Row => {      // main.context
    const pid = e.patient_id, l = lists(pid, true);
    const earlier = earlierVisits(db, e)
      .map((x) => ({ ...x, provider: "Dr. Demo Provider", ...(db.findings[x.encounter_id] ?? {}),
        amendments: amendedBy(db, x.encounter_id).map((n) => ({ text: n.content.text, at: n.created_at })) })) as Row[];
    const previous = earlier.slice(0, 3), trend = earlier.slice(0, 8).map((x) => ({ ...x, amended: x.amendments.length > 0 }));
    const exam = earlier.slice(0, 8).find((x) => LAST.some((k) => x[k])), held = exam ? Object.fromEntries([...LAST, "pupils_od", "pupils_os", "eom", "visual_fields_od", "visual_fields_os"].filter((k) => exam[k]).map((k) => [k, exam[k]])) : {};
    const since: Record<string, string> = (exam && signedNote(db, exam.encounter_id)?.unchanged) || {}, told = (x: Row): string[] => amendedBy(db, x.encounter_id).filter((n) => !n.content.glasses && !n.content.billing_codes).map((n) => n.content.text);
    const last_exam = exam ? { encounter_id: exam.encounter_id, on: exam.date_of_service, provider: exam.provider, findings: held, since, amended: [...told(exam), ...earlier.filter((x, n) => x !== exam && (n < earlier.indexOf(exam) || Object.values(since).includes(x.date_of_service))).flatMap((x) => told(x).map((t) => `Visit of ${x.date_of_service}: ${t}`))] } : null;
    const glasses = earlier.find((x) => x.refraction_od || x.refraction_os);
    const el = [...db.eligibility].reverse().find((x) => x.patient_id === pid) ?? null;
    // The chart's own warnings, by the server's code. While that is still loading the page opens without them, says so, and reads the chart again when they are there.
    const about = visitOf(db, e, me.sub), key = JSON.stringify([about.today, e.date_of_service, about.patient.dob, about.allergies, about.medications, about.problems, about.recalls]);
    const known = db.checked?.[pid]?.key === key ? db.checked[pid].found : null;
    if (!known && !checking.has(key) && !failed.has(key)) {
      checking.add(key);
      ask("alerts", {}, none ? undefined : e.encounter_id, {}, none).then((found) => { (db.checked ??= {})[pid] = { key, found }; save(db); })
        .catch((x) => failed.set(key, x.message)).finally(() => { checking.delete(key); dispatchEvent(new Event("demo-checked")); });   // a failure is said too; a reload tries again
    }
    const al: Row[] = known?.alerts ?? [failed.has(key) ? { id: "demo:failed", severity: "warn", message: `This chart was not checked. ${failed.get(key)}`, source: "demo" }
      : { id: "demo:loading", severity: "info", message: engineState === "ready" ? "Checking this chart…" : "The demo is loading the checks of this chart (about 10 MB, once).", source: "demo" }];
    const stopped = db.medications.filter((m) => m.patient_id === pid && m.status === "stopped" && !m.replaced_by && (!previous.length || m.stopped_at.slice(0, 10) >= (previous[0] as Row).date_of_service));
    if (el && !el.active) al.push({ id: "elig", severity: "warn", message: "insurance not active at last check", source: `eligibility ${el.checked_at.slice(0, 10)}` });
    return { ...l, next_time: nextShown(db, e), newer_visit: db.encounters.filter((x) => x.patient_id === pid && ["signed", "billed"].includes(x.status) && x.date_of_service > e.date_of_service).map((x) => x.date_of_service).sort().pop() ?? null, drawn: drawnFor(db.stock!, e.encounter_id), treatments: treated(pid).filter((t) => !t.removed_at), previous, trend, last_exam, last_refraction: glasses ? { on: glasses.date_of_service, od: glasses.refraction_od ?? null, os: glasses.refraction_os ?? null, amended: glasses.amendments.length > 0 } : null, stopped_medications: stopped, recalls: db.recalls.filter((r) => r.patient_id === pid && ["due", "scheduled"].includes(r.status)).map((r) => ({ ...r, booked_for_this_visit: db.appointments.some((a) => a.recall_id === r.recall_id && a.encounter_id === p[1]) })),
        open_tasks: db.tasks.filter((t) => t.patient_id === pid && t.status === "open").map((t) => ({ ...t, operation: isOperation(db, t) })), eligibility: el, alerts: al, rules_version: known?.rules_version ?? null };
  };
  if (p[0] === "encounters" && p.length === 2) {
    const e = enc(p[1]);
    if (role === "provider" && ["queued", "in-progress"].includes(e.status)) warm();
    return { ...e, findings: db.findings[p[1]] ?? null, prescriptions: [], imaging: scansOf(db, e.patient_id).filter((s) => s.encounter_id === p[1]).reverse(), notes: db.notes.filter((n) => n.encounter_id === p[1]).sort((a, b) => a.version - b.version),
      words_revision: db.words?.[p[1]]?.revision ?? 0, context: contextOf(e) };
  }
  if (p[0] === "encounters" && p[2] === "scan-words") { need(role, "provider"); const e = enc(p[1]); return ask("scan-words", {}, undefined, { ...scanVisit(e), scans: scansOf(db, e.patient_id).filter((s) => s.encounter_id === p[1]).reverse() }); }
  if (p[2] === "cancel") {
    openEnc(p[1]);
    const seen: string[] = body.seen ?? [], reason = String(body.reason ?? "").trim();
    if (reason.length < 3) fail("a reason is needed", 422);
    const has = [...(db.findings[p[1]] ? ["measurements"] : []), ...(db.notes.some((n) => n.encounter_id === p[1]) ? ["a draft note"] : []), ...(db.scans?.some((s) => s.encounter_id === p[1]) ? ["an imaging order", "images"] : []), ...(db.consents!.rows.some((r) => r.encounter_id === p[1] && r.signed_at && !r.ended_at) ? ["a signed consent form"] : []), ...(db.prescriptions?.some((r) => r.encounter_id === p[1]) ? ["a glasses or contact lens prescription"] : []), ...(kept(p[1]).words ? ["dictated words"] : []), ...((n) => (n ? [n === 1 ? "a reminder" : `${n} reminders`] : []))(held(p[1], "reminder").length)];
    if (has.some((h) => !seen.includes(h))) { const message = `This visit already has ${has.join(", ")}.`; fail(message, 409, { code: "has_content", message, has }); }
    await tabletEnd(openEnc(p[1]));
    const e = db.encounters.find((x) => x.encounter_id === p[1])!;
    keep(p[1], ""); delete db.kept?.[p[1]];
    nobodySeen(db, p[1]);
    for (const s of db.scans ?? []) if (s.encounter_id === p[1]) s.encounter_id = null;      // pictures stay with the patient
    Object.assign(e, { status: "cancelled", cancelled_at: now(), cancel_reason: reason, cancelled_by_name: "Dr. Demo Provider" });
    const a = db.appointments.find((x) => x.encounter_id === p[1] && x.status === "checked-in");
    if (a) Object.assign(a, { status: "scheduled", encounter_id: null });
    return done({ status: "cancelled", appointment_reopened: !!a });
  }
  if (p[2] === "findings") {
    need(role, "provider", "technician");
    const glasses = Object.fromEntries(["refraction_od", "refraction_os"].filter((k) => body[k] != null).map((k) => [k, body[k]]));
    if (Object.keys(glasses).length) Object.assign(body, await ask("glasses", glasses));   // before the visit is looked at: the note maker may have to start first
    const e = db.encounters.find((x) => x.encounter_id === p[1]);
    if (role === "technician" && Object.keys(body).some((k) => !/^(refraction_o[ds]|va_[sc]c_o[ds]|iop_o[ds]|dilation_time|pupils_o[ds]|eom|visual_fields_o[ds]|special_tests|chief_complaint|replaces)$/.test(k))) fail("technicians enter vitals only", 403);
    if (!e || !["queued", "in-progress"].includes(e.status)) fail("encounter not found, already signed or cancelled", 409);
    for (const k of ["iop_od", "iop_os"]) if (body[k] != null) {
      if (!/^\d{1,2}(\.0*)?$/.test(body[k])) fail(`${k}: a whole number from 0 to 99`, 422);
      body[k] = Number(body[k]);
    }
    for (const k of ["va_sc_od", "va_sc_os", "va_cc_od", "va_cc_os"]) if (body[k] != null) {
      const m = String(body[k]).trim().replace(/^(?:fix(?:es|ates)?|f) ?(?:and|&|\+) ?f(?:ollows?)?$/i, "F&F").toUpperCase().replace(/[−–]/g, "-").replace(/’/g, "'").match(/^(20\/[1-9]\d{1,2})\s*([+-]\s*\d)?$|^(CF|HM)(?:\s*(?:@|AT)?\s*(\d{1,2})\s*('|FT|FEET|IN|CM|M))?$|^(LP|NLP|F&F|CSM|CSNM|CUSUM)$/);
      if (!m) fail(`${k}: write it like 20/25, 20/25-2, CF, CF 3 ft, HM, LP or NLP; a small child: F&F, CSM`, 422);
      body[k] = m![6] ?? (m![1] ? m![1] + (m![2] ? " " + m![2].replace(/\s/g, "") : "") : m![3] + (m![4] ? ` ${m![4]} ${["'", "FEET"].includes(m![5]) ? "FT" : m![5]}` : ""));
    }
    if (body.special_tests != null) body.special_tests = String(body.special_tests).split("\n").map((x) => x.replace(/\s+/g, " ").trim()).filter(Boolean).join("\n") || null;
    if (body.chief_complaint != null) body.chief_complaint = String(body.chief_complaint).trim() || null;
    const old: Row = { ...db.findings[p[1]], chief_complaint: e!.chief_complaint }, conflicts: Row = {}, replaces: Row = body.replaces ?? {}; delete body.replaces;
    for (const [k, v] of Object.entries(body)) if (old[k] != null && String(old[k]) !== String(v) && replaces[k] !== String(old[k])) conflicts[k] = { on_file: String(old[k]), new: v == null ? "" : String(v) };
    if (Object.keys(conflicts).length && q.get("confirm") !== "true") fail("different from what is on file", 409, { conflicts });
    e!.status = "in-progress";
    if ("chief_complaint" in body) e!.chief_complaint = body.chief_complaint;
    delete old.chief_complaint; delete body.chief_complaint;
    if (!Object.keys(body).length) return done({ chief_complaint: e!.chief_complaint });
    db.findings[p[1]] = { ...old, ...body }; return done(db.findings[p[1]]);
  }
  if (p[2] === "intake-done") {
    const f = db.findings[p[1]] ?? {};
    if (!["va_sc_od", "va_sc_os", "va_cc_od", "va_cc_os", "iop_od", "iop_os"].some((k) => f[k] != null)) fail("enter at least vision or pressure before marking intake complete", 422);
    const e = db.encounters.find((x) => x.encounter_id === p[1])!;
    e.intake_done_at = now(); return done(e);
  }
  if (p[2] === "process") { openEnc(p[1]); const preview = q.get("provisional") === "true", a = await ask(preview ? "preview" : "process", body, p[1]); if (!preview) noted(p[1], body.transcript); return a; }
  if (p[0] === "encounters" && ["whose", "move-words", "move"].includes(p[2])) {      // dictated into the wrong chart (backend/app/wrong_chart.py)
    need(role, "provider"); const e = openEnc(p[1]);
    if (p[2] === "whose") return ask("whose", body, p[1]);
    if (p[2] === "move-words") {
      const mine = (rows: Row[] | undefined) => (rows ?? []).filter((x) => x.patient_id === e.patient_id && x.source === "provider" && x.recorded_at >= e.created_at);
      return ask("move-words", body, p[1], { visits: db.encounters.filter((x) => x.provider_id === me.sub && x.encounter_id !== p[1] && x.patient_id !== e.patient_id && x.status !== "cancelled" && [today(), e.date_of_service].includes(x.date_of_service))
        .sort((a, b) => a.created_at.localeCompare(b.created_at)).map((x) => { const { first_name, last_name, dob } = pat(x.patient_id); return { ...x, first_name, last_name, dob, recorded: false, note_started: db.notes.some((n) => n.encounter_id === x.encounter_id) }; }),
        mine: [["allergies", "allergy_id"], ["problems", "problem_id"], ["medications", "med_id"]].flatMap(([t, id]) => mine(db[t as "allergies"]).map((x) => ({ table_name: t, record_id: x[id] }))),
        reminders: held(p[1], "reminder").map((x) => ({ item: x.item, text: x.text })),
        done_here: { imaging_reads: (db.scans ?? []).filter((s) => s.patient_id === e.patient_id && s.reviewed_at && s.reviewed_at >= e.created_at).sort((a, b) => a.reviewed_at.localeCompare(b.reviewed_at)).map((s) => ({ id: s.study_id, text: `what you read on a scan: ${s.interpretation.slice(0, 80)}` })), next_time_notes: (db.next ?? []).filter((n) => n.encounter_id === p[1] && !n.ended_at).map((n) => ({ id: n.next_id, text: n.words })), treatments: mine(db.treatments).filter((t) => !t.removed_at).map((t) => ({ id: t.treatment_id, text: [t.name, t.drug, t.eye].filter(Boolean).join(" ") })),
          drug_draws: drawnFor(db.stock!, p[1]).map((d) => ({ id: d.draw_id, text: `${d.drug}, lot ${d.lot} taken out of the drug stock, ${d.eye}` })),
          chart_reviews: ["allergies", "medications"].flatMap((list) => (db.asked ?? []).filter((a) => a.patient_id === e.patient_id && a.list === list && a.by === "Dr. Demo Provider" && a.reviewed_at >= e.created_at).slice(-1).map(() => ({ id: list, text: `${list} gone through with the patient` }))),
          medications: db.medications.filter((x) => x.patient_id === e.patient_id && x.stopped_by_name === "Dr. Demo Provider" && x.stopped_at >= e.created_at).map((x) => ({ id: x.med_id, text: `${x.name} stopped` })),
          allergies: (db.allergies_off ?? []).filter((x) => x.patient_id === e.patient_id && db.off_by?.[x.allergy_id] === me.sub && x.removed_at >= e.created_at).map((x) => ({ id: x.allergy_id, text: `allergy to ${x.substance} taken off` })),
          problems: db.problems.filter((x) => x.patient_id === e.patient_id && db.off_by?.[x.problem_id] === me.sub && x.ended_at >= e.created_at).map((x) => ({ id: x.problem_id, text: `${x.description} ended` })) } });
    }
    if (body.to === p[1]) fail("That is the visit they are in already.", 422, { code: "same_visit", message: "That is the visit they are in already." });
    const there = visitOf(db, openEnc(body.to), me.sub), row = (id: string) => { const { words, ...k } = kept(id); return { ...k, saved_at: k.saved_at ?? now(), locked: words || null }; };
    return ask("move", body, p[1], { other: { encounter: there.encounter, ai_draft: there.ai_draft }, words: { [p[1]]: row(p[1]), [body.to]: row(body.to) }, away: awayOf(db, p[1], body.to), drafts: db.notes.filter((n) => n.encounter_id === p[1] && n.kind === "ai_draft").sort((a, b) => a.version - b.version) });
  }
  if (p[2] === "check-meds" || p[2] === "medication-list" || p[2] === "add-words") { openEnc(p[1]); const a = await ask(p[2], body, p[1]); if (p[2] === "add-words") noted(p[1], body.transcript); return a; }
  if (p[0] === "patients" && p[2] === "imaging" && method !== "GET") fail("Pictures cannot be added in this demo.", 422);
  if (p[0] === "patients" && p[2] === "imaging" && method === "GET") { need(role, "provider", "technician"); return { ...pictured(p[1]), studies: scansOf(db, p[1]) }; }
  if (p[0] === "patients" && ["ask", "look-up", "over-time"].includes(p[2])) {      // the same questions where no visit is open (backend/app/ask_chart.py)
    need(role, "provider");
    const { patient_id, first_name, last_name, dob } = pat(p[1]), none: Row = { encounter_id: "none", patient_id, first_name, last_name, dob, provider_id: me.sub, date_of_service: today(), status: "queued", chief_complaint: null, signed_at: null, intake_done_at: null, created_at: now() };
    if (p[2] !== "ask") return ask(p[2], body, undefined, {}, none);
    return { patient_id, first_name, last_name, dob, encounter_id: null, date_of_service: today(), findings: null, context: contextOf(none, none),
      unsigned: [...new Set(db.encounters.filter((x) => x.patient_id === patient_id && ["queued", "in-progress"].includes(x.status)).map((x) => x.date_of_service as string))].sort() };
  }
  if (p[2] === "listen" || p[2] === "said-meds" || p[2] === "told" || p[2] === "fact" || (p[0] === "encounters" && p[2] === "correct") || p[2] === "recap" || p[2] === "look-up" || p[2] === "over-time") { need(role, "provider"); openEnc(p[1]); return ask(p[2], body, p[1]); }      // the visit assistant: it only reads
  if (p[0] === "usual-choices") { need(role, "provider"); return ask("usual-choices", {}, undefined, { usual_rows: usualRows(db.encounters, db.notes, me.sub, today()) }); }      // what this doctor usually writes
  if (p[0] === "own-plans" || p[2] === "keep-plan" || p[2] === "use-plan") {      // the doctor's own plans
    need(role, "provider"); const mine = { own_plans: db.own_plans ?? [] }, eid = p[0] === "encounters" ? p[1] : body?.encounter_id;
    if (eid) { openEnc(eid); return ask(p[2] ?? "save-plan", body, eid, mine); }
    return ask(p[2] ? `${p[2]}-plan` : "own-plans", p[2] ? { ...body, plan_id: p[1] } : {}, undefined, mine);
  }
  if (p[2] === "next-time") {      // "remind me next visit to do gonioscopy" (backend/app/next_time.py)
    openEnc(p[1]);
    const e = enc(p[1]), all = (db.next ??= []), words = String(body.words ?? "").trim(), was = all.find((n) => n.next_id === body.next_id), open = all.filter((n) => n.patient_id === e.patient_id && !n.ended_at), same = open.filter((n) => bareWords(n.words) === bareWords(words));
    if (words.length < 2 || words.length > 500) fail("words: 2 to 500 letters", 422);
    if (was) { if (was.encounter_id !== p[1] || was.words !== words) fail("Something else is kept under this number.", 409); }
    else if (same.some((n) => n.encounter_id === p[1])) { /* kept here already */ }
    else if (open.length - same.length >= 6) { const message = "6 notes for the next visit are open for this patient already. Press Done on one that is over, then keep this one."; fail(message, 409, { code: "too_many", message }); }
    else {
      all.push({ next_id: body.next_id, patient_id: e.patient_id, encounter_id: p[1], words, by: "Dr. Demo Provider", written_at: now(), ended_at: null });
      for (const n of same) Object.assign(n, { ended_at: now(), ended_encounter: p[1], end_kind: "said again" });
    }
    return done({ next_time: nextShown(db, e) });
  }
  if (p[0] === "next-time") {
    need(role, "provider", "technician", "admin");
    const it = () => (db.next ?? []).find((x) => x.next_id === p[1]) ?? fail("note not found", 404); let n = it(); const e = body.encounter_id ? enc(body.encounter_id) : null, act = body.do, end = (kind: string) => Object.assign(n, { ended_at: now(), ended_encounter: e?.encounter_id ?? null, ended_by_name: USERS.find((u) => u.role === role)!.full_name, end_kind: kind });
    if (e && e.patient_id !== n.patient_id) fail("This note belongs to another patient. Reload the page.", 409);
    if (e && !["queued", "in-progress"].includes(e.status)) fail(e.status === "cancelled" ? "this visit was cancelled" : "encounter already signed", 409);
    if (act === "done" && !n.ended_at) {
      const none = db.encounters.find((x) => x.encounter_id === n.encounter_id)!;      // an allergy that was only said in it is not forgotten
      for (const [title, detail] of await ask("next-done", { words: n.words }, undefined, {}, none)) if (!db.tasks.some((t) => t.patient_id === n.patient_id && t.kind === "clinical" && t.title === title && (t.status === "open" || t.created_at >= n.written_at))) task(db, n.patient_id, n.encounter_id, "clinical", title, null, "technician", null, detail);
      n = it(); end("done");      // read again: the check took a moment
    } else if (act === "take back" && n.end_kind !== "taken back") {
      if (role !== "provider" || n.encounter_id !== e?.encounter_id) fail("Only the physician can take it back, at the visit at which it was said. Press Done instead.", 403);
      if (n.ended_at) fail("Somebody has pressed Done on this note already.", 409);
      end("taken back");
      const all = db.next ?? [], same = all.slice(0, all.indexOf(n)).filter((x) => x.patient_id === n.patient_id && x.end_kind !== "taken back" && bareWords(x.words) === bareWords(n.words)).at(-1);
      if (same?.end_kind === "said again" && same.ended_encounter === e!.encounter_id && !all.some((x) => x.patient_id === n.patient_id && !x.ended_at && bareWords(x.words) === bareWords(n.words))) Object.assign(same, OPEN_AGAIN);
    } else if (act === "open" && n.ended_at) { if (n.end_kind === "taken back") fail("This note was taken back. Say it again to keep it.", 409); if (n.end_kind === "said again") fail("The same words were said again since, and that note counts now.", 409); if ((db.next ?? []).some((x) => x.patient_id === n.patient_id && !x.ended_at && bareWords(x.words) === bareWords(n.words))) fail("The same words were kept again since, and that note counts now.", 409); Object.assign(n, OPEN_AGAIN); }
    else if (act === "open" && e && n.again_encounter === e.encounter_id) n.again_encounter = null;
    else if (act === "again") {
      if (!e) fail("Only at a visit can it be put off to the next one.", 409);
      if (n.ended_at) fail("Somebody has pressed Done on this note already.", 409);
      if (n.encounter_id !== e!.encounter_id) n.again_encounter = e!.encounter_id;
    }
    return done({ next_time: e ? nextShown(db, e) : nextRows(db, n.patient_id) });
  }
  if (p[2] === "assistant-kept") {      // reminders and lines that were seen (backend/app/assistant_kept.py)
    openEnc(p[1]);
    if (method === "GET") return { reminders: held(p[1], "reminder").map(({ item, text }) => ({ item, text })), seen: held(p[1], "seen").map((x) => x.item).sort() };
    const all = ((db.kept ??= {})[p[1]] ??= []), was = all.find((x) => x.item === body.item);
    if (was && was.kind === "reminder" && body.done) Object.assign(was, { text: null, done: true });
    if (!was) all.push({ item: body.item, kind: body.kind, text: body.kind === "reminder" && !body.done ? String(body.text).trim() : null, done: body.kind === "reminder" && !!body.done, saved_at: now() });
    return done({ kept: body.kind === "seen" || !(body.done || was?.done) });
  }
  if (p[2] === "spoken-words") {
    openEnc(p[1]);
    const k = kept(p[1]), d = db.notes.filter((n) => n.encounter_id === p[1] && n.kind === "ai_draft").sort((a, b) => b.version - a.version)[0];
    if (method === "GET") return k;
    let words = String(body.words ?? "").trim();
    if (words && words !== k.words && awayOf(db, p[1])[p[1]].length && await ask("moved-away", { text: words, known: body.known ?? null }, p[1])) fail("These words were moved to another patient's visit. They are not kept here again.", 409, { code: "moved_away", message: "These words were moved to another patient's visit. They are not kept here again." });
    if (k.revision !== body.expected_revision && k.words !== words) fail("Other words were dictated for this visit in another window.", 409, { code: "newer_words", message: "Other words were dictated for this visit in another window.", kept: k });
    if (words && d && (body.draft_version < d.version ? isIn(words, d.transcript) : oneLine(words) === oneLine(d.transcript))) words = "";
    if (!words || words !== k.words || body.draft_version !== k.draft_version) { keep(p[1], words, body.draft_version, true); save(db); }
    return { revision: db.words?.[p[1]]?.revision ?? 0, saved_at: kept(p[1]).saved_at };
  }
  if (p[2] === "physician-draft") {
    // A page load asks for the working copy first, and the note maker needs seconds to start: while nothing changed the last answer stands. Without the note
    // maker it is shown too, so that saved edits never look lost (signing asks it again anyway).
    // The answer is filed under what was SENT and the copy it holds, never under what another window made of it meanwhile.
    const { ai_draft, working, tasks, ...v } = visitOf(db, enc(p[1]), me.sub), version: number = ai_draft?.version ?? 0, key = (revision?: number) => JSON.stringify([v, revision ?? 0]);
    const had = method === "PUT" ? undefined : db.bodies?.[p[1]];
    if (had && had.key === key(working?.revision) && had.version === version) return had.body;
    try {
      const b = await ask(method === "PUT" ? "put-draft" : "get-draft", body, p[1]);
      if (!b.replayed) { (db.bodies ??= {})[p[1]] = { key: key(b.working?.revision), version, body: b }; save(db); }
      return b;
    } catch (x: any) { if (had && had.version === version && (had.body.working?.revision ?? 0) === (working?.revision ?? 0) && x.status === 503) return had.body; throw x; }
  }
  if (p[2] === "sign") {
    openEnc(p[1]);
    if (kept(p[1]).words && !isIn(kept(p[1]).words, db.notes.find((n) => n.encounter_id === p[1] && n.kind === "ai_draft" && n.version === body.draft_version)?.transcript ?? "")) { const message = "Nothing was signed: words dictated for this visit are in no note yet. Bring them in at the dictation, then add them or leave them out."; fail(message, 409, { code: "words_elsewhere", message }); }
    { const e = enc(p[1]); if (openVisit(e)) { fromHome(db, e); save(db); } }      // a visit that began without the front desk's check-in: what was answered at home (tablet.at_end)
    const x = await ask("sign", body, p[1]);   // every refusal, and what follows from the note; below it is only stored
    const e = openEnc(p[1]), pid = e.patient_id, dos = e.date_of_service, draft = db.notes.find((n) => n.encounter_id === p[1] && n.kind === "ai_draft" && n.version === body.draft_version)!;
    if (db.claims.some((c) => c.encounter_id === p[1])) fail("this visit already has a claim", 409);
    const fulfilled: string[] = x.fulfilled;
    for (const rid of fulfilled)
      if (!db.recalls.some((r) => r.recall_id === rid && r.patient_id === pid && ["due", "scheduled"].includes(r.status)))
        fail(`recall ${rid} is not an open recall of this patient`, 422);
    db.findings[p[1]] = { ...db.findings[p[1]], ...Object.fromEntries(Object.entries(body.findings).filter(([, v]) => v != null && v !== "")) };
    const given = doneToday({ billing: body.billing, treatments: body.treatments }).map((t) => ({ ...t, drug: t.drug?.trim() || null, lot: t.lot?.trim() || null }));
    for (const t of given) {
      db.treatments!.push({ treatment_id: uid(), patient_id: pid, encounter_id: p[1], ...t, done_on: e.date_of_service, note: null, source: "signed visit", recorded_by_name: "Dr. Demo Provider", recorded_at: now() });
      linkDose(db, db.treatments!.at(-1)!, FOR_STOCK);
      if (NEEDS_DRUG.includes(t.code) && !t.drug) task(db, pid, p[1], "clinical", drugAsk({ ...t, done_on: e.date_of_service }), t.eye, "technician", null,
        "The signed note does not say which drug it was. Look it up in the injection log or ask the physician, then add it on the patient's chart under Treatments.");
    }
    const version = lastVersion(db, p[1]) + 1;
    db.notes.push({ note_id: uid(), encounter_id: p[1], version, kind: "signed", transcript: draft?.transcript ?? null, created_at: now(),
      content: { findings: db.findings[p[1]], billing: body.billing, orders: body.orders ?? [], medications: body.medications ?? [], follow_up: body.follow_up,
        treatments: given, recalls_fulfilled: fulfilled, ...(x.told.length && { told: x.told }), acknowledged: x.acknowledged, corrections: x.corrections, unchanged: x.unchanged, draft_version: draft.version, draft_simulated: true, coding_version: x.coding_version } });
    for (const { replaces, ended_reason, ...d } of x.problems) {
      const problem_id = uid();
      db.problems.filter((y) => replaces.includes(y.problem_id)).forEach((y) => Object.assign(y, { status: "replaced", ended_at: now(), ended_by_name: "Dr. Demo Provider", ended_reason, replaced_by: problem_id }));
      db.problems.push({ ...d, problem_id, patient_id: pid, encounter_id: p[1], status: "active", source: "signed visit", recorded_at: now() });
    }
    db.problems.filter((y) => x.confirmed.includes(y.problem_id) && !y.encounter_id).forEach((y) => Object.assign(y, { encounter_id: p[1] }));   // typed by the staff, now the physician's own
    met(x.met);
    db.recalls.filter((r) => fulfilled.includes(r.recall_id))
      .forEach((r) => Object.assign(r, { status: "done", fulfilled_by_encounter: p[1], done_at: now(), done_by: me.sub }));
    db.recalls.filter((r) => fulfilled.includes(r.recall_id)).forEach(lateOver);
    const from = db.appointments.find((a) => a.encounter_id === p[1] && a.status === "checked-in")?.recall_id;   // booked from it, left open: book again
    db.recalls.filter((r) => r.recall_id === from && r.status === "scheduled").forEach((r) => { r.status = "due"; lateOver(r); notNeeded(db, r, me.sub); });
    for (const [title, words, ask] of x.reminders as string[][]) {
      const old = db.tasks.filter((t) => t.patient_id === pid && t.role === "technician" && t.title === title && t.status === "open");
      for (const t of old) t.detail = [t.detail, `Said again on ${today()}: “${words}”`].filter(Boolean).join("\n");
      if (!old.length) task(db, pid, p[1], "clinical", title, null, "technician", null, `Said at the visit: “${words}” Ask the patient and ${ask}; close with what was found.`);
    }
    for (const m of x.overridden) task(db, pid, p[1], "clinical", "Alert overridden at signing: " + m, null, "technician", null,
      "The physician acknowledged this decision-support alert and kept the medication. Confirm with the patient (reaction history) before the prescription leaves the clinic; close with what was found.");
    if (x.taken) {
      const old = db.tasks.find((t) => t.patient_id === pid && t.role === "technician" && t.title === ASK_MEDS && t.status === "open");
      if (old) old.detail = [old.detail, `Said again on ${today()}:`, x.taken].filter(Boolean).join("\n");
      else task(db, pid, p[1], "clinical", ASK_MEDS, null, "technician", null, `Said at the visit, and the list was not changed:\n${x.taken}\nAsk the patient, put the list right on the chart, and close with what was found.`);
    }
    db.medications.filter((m) => x.used.includes(m.med_id)).forEach((m) => Object.assign(m, noUse()));
    for (const q of x.unanswered)
      task(db, pid, p[1], "clinical", `Medication list: is it stopped? ${q.label}`, q.eye, "technician", null, `${q.why} It is still on the patient's list, and nobody said at signing. Ask the physician; if it is stopped, press Stop on the chart. Close with the answer.`);
    if (x.unclear.length)
      task(db, pid, p[1], "clinical", "Medication list: which medication does the plan stop?", null, "technician", null, `The plan: ${x.unclear.map((s: string) => `“${s}”`).join(" ")} No line of the patient's list was recognised in it, and nobody said at signing. Ask the physician; if one is stopped, press Stop on the chart. Close with the answer.`);
    for (const [kind, title, eye, to, detail] of x.tasks) task(db, pid, p[1], kind, title, eye, to, null, detail);   // prescriptions to send, and what the pharmacy must hear
    for (const o of x.orders) {
      const kind = o.kind !== "referral" ? "order" : o.errand ? "clinical" : "referral", plain = (s: string) => s.toLowerCase().replace(/[ .]+$/, ""), soon = o.due;
      // ordered again while the first one is still open: that task stays; a title that names a time can be a second, later order (as in the API)
      const old = o.names_a_time ? [] : db.tasks.filter((t) => t.status === "open" && t.patient_id === pid && t.kind === kind && t.eye === o.eye && plain(t.title) === plain(o.title) && t.encounter_id !== p[1]);
      for (const t of old) Object.assign(t, { detail: [t.detail, `Ordered again on ${today()}.`].filter(Boolean).join("\n"), urgent: t.urgent || !!soon, due_on: t.due_on ? [t.due_on, soon ?? today()].sort()[0] : soon });
      if (!old.length) task(db, pid, p[1], kind, o.title, o.eye, o.kind === "referral" ? "frontdesk" : "technician", soon, null, !!soon);
    }
    const due = x.returns[0] ?? null;
    if (due) for (const day of x.recalls)   // without those that are a visit after an operation anyway; "in 1 week for pressure, then in 6 months": each is a visit of its own
      db.recalls.push({ recall_id: uid(), patient_id: pid, encounter_id: p[1], due_on: day, reason: (body.findings.assessment_text || "follow-up").slice(0, 200), status: "due", created_at: now() });
    else if (!x.planned) task(db, pid, p[1], "follow-up", "No return interval in the signed plan", null, "frontdesk", null,
      "The signed note names no follow-up interval. Check the plan text; if a return visit is expected, book it, otherwise close with 'none needed per plan'.");
    const cover = [...db.eligibility].reverse().find((x) => x.patient_id === pid);
    const b = x.billing, reasons = [...x.claim_reasons, ...(!pat(pid).insurance_payer_id ? [NO_INSURER] : cover?.active === false ? [`insurance was not active when checked on ${ymd(new Date(cover.checked_at))}: update it before sending, or the payer may refuse`] : [])];
    const claim = { claim_id: uid(), encounter_id: p[1], total_charges: Number(x.total_charges).toFixed(2), cpt_codes: [b.visit_code, ...b.procedures, ...b.diagnostics], icd10_codes: b.icd10_codes,
      clearinghouse_status: reasons.length ? "review" : "queued", review_reasons: reasons, clearinghouse_ref: null, status_detail: null, created_at: now(), created: Date.now(),
      environment: "test", coding_version: x.coding_version };
    db.claims.unshift(claim);
    if (reasons.length) task(db, pid, p[1], "claim-review", "Review claim: " + reasons.join("; "), null, "biller", null, "Approve on the Claims page if the codes look right, or correct them there: the physician is asked about any code they did not sign.");
    keep(p[1], "");
    delete db.kept?.[p[1]];
    Object.assign(db.encounters.find((x) => x.encounter_id === p[1])!, { status: "signed", signed_at: now(), physician_seconds: body.telemetry?.active_seconds ?? null,
      edits: body.telemetry?.edits ?? null, uncertain_count: x.acknowledged.length, telemetry: body.telemetry ?? null });
    return done({ status: "signed", note_version: version, claim, ncci_flags: b.ncci_flags, claim_review: reasons, recall_due: due, recalls_due: x.returns, recalls_fulfilled: fulfilled, corrections: x.corrections });
  }
  if (p[2] === "amend") {
    const e = enc(p[1]);
    if (role !== "provider" || !["signed", "billed"].includes(e.status)) fail("only the signing provider can amend a signed note", 409);
    const version = lastVersion(db, p[1]) + 1;
    const n = { note_id: uid(), encounter_id: p[1], version, kind: "amendment", content: { text: body.text }, created_at: now() };
    db.notes.push(n); return done(n);
  }

  // work queues, claims, reports
  // pictures (backend/app/imaging.py): made up, files beside the page (lib/demo_scans.ts). None can be added here; a read is checked and stored by the server's own code.
  if (path === "/imaging/unread") {
    need(role, "provider");
    return (db.scans ?? []).filter((s) => !s.read_revision && !["refill", "insurer", "records"].includes(s.paper) && ["signed", "billed"].includes(db.encounters.find((e) => e.encounter_id === s.encounter_id)?.status ?? "signed")).sort((a, b) => a.created_at.localeCompare(b.created_at))
      .map((s) => ({ ...withName(db, s), read_outdated_at: null, note: null, urgent: false, signed_visit: db.encounters.find((e) => e.encounter_id === s.encounter_id)?.date_of_service ?? null }));
  }
  if (p[0] === "imaging") {
    need(role, ...(method === "PUT" ? ["provider"] : ["provider", "technician"]));
    if (p[1] === "instances" && p[3] === "links") { const at = fileOf(db, p[2]) ?? fail("image not found", 404); return { view_url: at, original_url: null, expires_at: null }; }
    const s = db.scans?.find((x) => x.study_id === p[1]);
    if (!s || p.length > 2 || !["GET", "PUT"].includes(method)) return fail(p.length > 2 || p[1] === "instances" ? "This demo cannot add, replace or remove pictures." : "study not found", p.length > 2 ? 422 : 404);
    if (method === "GET") return { ...studyOf(db, s, localIso), ...pictured(s.patient_id) };
    const e = db.encounters.find((x) => x.encounter_id === s.encounter_id);
    await ask("read-scan", { ...body, study: s.study_id }, undefined, { scans: [studyOf(db, s, localIso)], ...(e && scanVisit(e)) });
    return { ...studyOf(db, db.scans!.find((x) => x.study_id === p[1])!, localIso), ...pictured(s.patient_id) };
  }
  const ASK = "Confirm codes for a corrected claim";
  // Codes (with their side) beyond the last claim the physician confirmed, else the one they signed: backend/app/claims.py.
  const keys = (x: Row) => [...x.cpt_codes.map((l: Row) => [l.code, ...["RT", "LT", "50", "E1", "E2", "E3", "E4"].filter((s) => l.modifiers.includes(s))].join("-")), ...(x.icd10_codes ?? []).map((d: Row) => d.code)].sort() as string[];
  const vouched = (c: Row): string[] => db.notes.filter((n) => n.encounter_id === c.encounter_id && n.content.billing_codes).at(-1)?.content.billing_codes
    ?? keys(db.claims.find((x) => x.encounter_id === c.encounter_id && !x.replaces_claim_id)!);
  const unsigned = (c: Row): string[] => {
    if (!c.replaces_claim_id || c.frequency_code === "8") return [];
    const ok = [...vouched(c)];
    return keys(c).filter((k) => { const i = ok.indexOf(k); if (i >= 0) ok.splice(i, 1); return i < 0; });
  };
  if (path === "/tasks/overlooked") {   // as overlooked() in backend/app/main.py
    need(role, "provider");
    const from = (t: Row) => t.due_on ?? ymd(new Date(t.created_at));
    const N = "(\\d{1,2}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)", OR = `(?: ?(?:-|to|or) ?${N})?[ -]?`;
    const num = (x: string) => (/^\d/.test(x) ? +x : Math.max(1, ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"].indexOf(x.toLowerCase())));
    const unit: Record<string, number> = { day: 1, week: 7, wk: 7, month: 30, mo: 30, year: 365, yr: 365 };
    const after = (t: Row) => {
      if (t.urgent) return 0;
      if (["rx", "clinical"].includes(t.kind)) return 2;
      if (t.due_on) return 14;
      const w = t.title.match(new RegExp(`\\bwithin (?:the next )?${N}${OR}(day|week)s?\\b|\\bthis (week)\\b|\\bby (?:mon|tues|wednes|thurs|fri|satur|sun)(day)\\b`, "i"));
      if (w) return Math.min(14, w[1] ? num(w[2] ?? w[1]) * unit[w[3].toLowerCase()] : 7);
      const l = t.title.match(new RegExp(`^(?!.*\\b(?:return|rtc|see me|back|follow|last|past|none|not?|since|worse)\\b)[^,;:.]* in ${N}${OR}(day|week|wk|month|mo|year|yr)s?\\.?$`, "i"));
      const days = l ? num(l[2] ?? l[1]) * unit[l[3].toLowerCase()] : 14;
      return l ? Math.min(days + Math.min(14, days), t.kind === "referral" ? 14 : 9999) : 14;
    };
    const coming = (a: Row) => a.status === "scheduled" && ymd(new Date(a.starts_at)) >= today();
    const booked = (r: Row) => r.status === "scheduled" && db.appointments.some((a) => a.recall_id === r.recall_id
      && (coming(a) || (a.status === "checked-in" && ["queued", "in-progress"].includes(db.encounters.find((e) => e.encounter_id === a.encounter_id)?.status))));
    // an order "at next visit" is not late while that visit is still to come (VISIT_AHEAD and scan_orders.py)
    const ahead = (t: Row) => {
      if (t.kind !== "order" || t.urgent || t.due_on || !/^(?:repeat )?(?:visual fields?|hvf|oct(?: macula| nerve| optic nerve)?|fundus photos?|dilated exam)(?: ou| od| os| (?:both|right|left) eyes?)? (?:at |on )?(?:the )?next visit\.?$/i.test(t.title)) return false;
      const by = db.encounters.find((e) => e.encounter_id === t.encounter_id), r = db.recalls.filter((x) => x.encounter_id === t.encounter_id && x.status !== "done").sort((a, b) => a.due_on.localeCompare(b.due_on))[0];
      return !!r && r.status !== "closed" && !!by && (booked(r) || waits(db, r)[1] >= today()) && !db.encounters.some((e) => e.patient_id === t.patient_id && e.status !== "cancelled" && e.date_of_service > by.date_of_service && e.date_of_service < today());
    };
    const recalls = db.recalls.filter((r) => (r.encounter_id || r.surgery_id) && (r.status === "due" || (r.status === "scheduled" && !booked(r)))).map((r) => {
      const [days, last] = waits(db, r);
      const next = db.appointments.filter((a) => a.patient_id === r.patient_id && coming(a)).map((a) => ymd(new Date(a.starts_at))).sort()[0];
      return { ...r, last, kind: "recall", title: `Return visit not booked: ${r.reason ?? "follow-up"}`, role: "frontdesk", urgent: days <= 3, detail: [db.patients.find((x) => x.patient_id === r.patient_id)?.phone, next && `has an appointment on ${next}, not booked for this`].filter(Boolean).join(" · ") } as Row;
    }).filter((r) => r.last < today());
    return [...recalls, ...db.tasks.filter((t) => t.status === "open" && !isOperation(db, t) && t.role !== "provider" && ["order", "referral", "rx", "clinical"].includes(t.kind) && (t.urgent || !/^Asked by [^\n]* \((?!physician)[^()\n]*\), not from a visit\./.test(t.detail ?? "")) && from(t) < ymd(addDays(-after(t))) && !ahead(t))]
      .sort((a, b) => Number(b.urgent ?? false) - Number(a.urgent ?? false) || from(a).localeCompare(from(b))).map((t) => withName(db, t));
  }
  if (path === "/tasks" && method === "POST") {   // told to the assistant: "Tell the front desk to call Nora"
    if (!["technician", "frontdesk", "biller", "provider"].includes(body.role) || String(body.title ?? "").trim().length < 3) fail("please say what is to be done");
    task(db, body.patient_id ?? null, null, "clinical", body.title.trim(), null, body.role, null, `Asked by ${USERS.find((u) => u.role === role)!.full_name} (${role === "provider" ? "physician" : role}), not from a visit.`,
      !!body.patient_id && /\b(?:sudden\w*|severe|flash(?:es)?|floaters?|curtain|shadow|pain\w*|(?:lost|loss of|no) vision|vision loss|can(?:no|')t see|chemical|bleeding)\b/i.test(body.title));      // the EHR has the words of the phone calls (call_words.py)
    const made = db.tasks.at(-1)!; return { task_id: made.task_id, urgent: !!made.urgent };
  }
  if (path.startsWith("/tasks") && p.length === 1) {
    if (q.get("role") && q.get("role") !== role && role !== "admin") fail("you can only see your own role's queue", 403);
    return db.tasks.filter((t) => t.role === (q.get("role") ?? role) && t.status === (q.get("status") ?? "open") && !(t.status === "open" && isOperation(db, t)))
      .sort((a, b) => Number(b.urgent ?? false) - Number(a.urgent ?? false) || (a.due_on ?? ymd(new Date(a.created_at))).localeCompare(b.due_on ?? ymd(new Date(b.created_at)))).map((t) => (t.patient_id ? withName(db, t) : t));
  }
  if (p[0] === "tasks" && p[2] === "done") {
    const t = db.tasks.find((x) => x.task_id === p[1] && x.status === "open" && (x.role === role || role === "admin")) ?? fail("task not found, not yours, or already done", 409);
    const what = String(body?.resolution ?? "").trim(), how = body?.outcome ?? "done";
    if (what.length < 2) fail("say what was done", 422);
    if ((how === "waiting") !== !!body?.check_on) fail("check_on goes with outcome 'waiting', and only with it", 422);
    const outdated = (why: string) => db.tasks.filter((x) => x.status === "open" && x.role === "provider" && x.title === `Still waiting: ${t.title}` && x.patient_id === t.patient_id && x.encounter_id === t.encounter_id && x.eye === t.eye)
      .forEach((x) => Object.assign(x, { status: "done", done_at: now(), done_by: me.sub, resolution: `out of date: ${why}` }));
    if (how === "waiting") {
      if (body.check_on < ymd(new Date()) || body.check_on > ymd(addDays(180))) fail("check_on must be from today to 180 days ahead", 422);
      if (t.kind === "call" && body.check_on > ymd(addDays(3))) fail("try again within 3 days", 422);
      if (t.urgent && body.check_on > ymd(addDays(7))) fail("this is urgent: look again within 7 days", 422);
      outdated("put on hold again");
      if (t.urgent && t.role !== "provider" && ["order", "referral", "rx", "clinical"].includes(t.kind))   // the API also tells them after 90 days
        task(db, t.patient_id, t.encounter_id, "clinical", `Still waiting: ${t.title}`, t.eye, "provider", null, `${what} (put on hold until ${body.check_on})\nDecide whether the patient needs something else.`, true);
      return done(Object.assign(t, { due_on: body.check_on, detail: [t.detail, `${ymd(new Date())} ${USERS.find((u) => u.role === role)!.full_name}: ${what}`].filter(Boolean).join("\n") }));
    }
    outdated("the task was closed");
    Object.assign(t, { status: how === "done" ? "done" : "cancelled", done_at: now(), done_by: me.sub, resolution: what + (body?.result_to_read === false ? " (closed as: no result left to read)" : "") });
    const title = !t.patient_id && t.kind === "clinical" ? null : t.kind === "referral" ? (how === "done" ? "Read the report" : "No report") : how === "not-done" && ["order", "rx", "clinical", "call"].includes(t.kind) ? "Not done" : t.kind === "order" && body?.result_to_read !== false ? "Read the result" : null;
    if (title && t.role !== "provider")
      task(db, t.patient_id, t.encounter_id, "clinical", `${title}: ${t.title}`, t.eye, "provider", null, `${what}\nDecide whether the patient needs something else.${t.news ? `\nThe patient does not know yet: ${t.detail.split("\nNumber:")[0]}` : ""}${t.title === ASK_MEDS ? `\n${t.detail}` : ""}`, t.urgent);
    if (t.refill_of) { save(db); await ask("refill-closed", { task_id: t.task_id }, undefined, { tasks: tasksOf(db, t.patient_id), patient: pat(t.patient_id) }); }
    return done(t);
  }
  // no demo claim is old enough to be overdue or stuck
  const attention = (c: Row) => !c.closed_at && ["review", "rejected", "error", "denied"].includes(c.clearinghouse_status);
  if (path === "/claims/count") return { attention: db.claims.filter((c) => !c.superseded_at && attention(c)).length };
  if (path === "/claims") {
    // The "billing worker" + pretend clearinghouse: a queued claim gets its 999 + 277CA a few seconds later.
    for (const c of db.claims) if (["queued", "pending"].includes(c.clearinghouse_status) && Date.now() - c.created > 4000) {
      const e = db.encounters.find((x) => x.encounter_id === c.encounter_id)!, pt = pat(e.patient_id);
      const ok = !!pt.insurance_member_id;
      Object.assign(c, { clearinghouse_status: ok ? "accepted" : "rejected", clearinghouse_ref: "DEMO-" + c.claim_id.slice(0, 8), ack_999: "A (stub)",
        ack_277ca: ok ? "A1:20 accepted for processing (stub)" : "A7:164 rejected: member number missing (stub)", status_detail: "demo clearinghouse: nothing was sent" });
      if (ok) e.status = "billed";
    }
    save(db);
    return db.claims.filter((c) => !c.superseded_at).map((c) => { const e = enc(c.encounter_id); return { ...c, attention: attention(c), waiting_for_confirmation: c.closed_at ? [] : unsigned(c), can_answer: !c.closed_at && role === "provider" && e.provider_id === me.sub && unsigned(c).length > 0, provider_name: "the physician", no_insurer: !pat(e.patient_id).insurance_payer_id, first_name: e.first_name, last_name: e.last_name, date_of_service: e.date_of_service }; });
  }
  if (p[0] === "claims") {
    need(role, ...(p.length === 2 ? ["biller", "admin", "provider"] : p[2] === "answer" ? ["provider"] : ["biller", "admin"]));
    const priced = p[2] === "correct" && await ask("codes", { visit_code: body.cpt_codes[0], procedures: body.cpt_codes.slice(1), diagnostics: [], icd10_codes: body.icd10_codes, ncci_flags: [] });
    const c = db.claims.find((x) => x.claim_id === p[1]) ?? fail("claim not found", 404);
    const closeTasks = () => db.tasks.filter((t) => t.encounter_id === c.encounter_id && t.status === "open" && (t.kind === "claim-review" || t.title === ASK)).forEach((t) => Object.assign(t, { status: "done", done_at: now() }));
    // as claim_cancelled, _standing and _voidable in backend/app/claims.py; db.claims is newest first
    const all = db.claims.filter((x) => x.encounter_id === c.encounter_id), back = (x: Row) => x.frequency_code === "8" && x.clearinghouse_status === "paid";
    const gone = new Set<string>(all.filter(back).map((x) => x.original_ref));
    for (const x of all) if (gone.has(x.payer_claim_number) && x.original_ref) gone.add(x.original_ref);   // what it had replaced
    const cancelled = (x: Row) => gone.has(x.payer_claim_number) || (gone.has(x.original_ref) && (x.clearinghouse_status !== "paid" || x.frequency_code === "8"));
    const standing = all.filter((x) => !cancelled(x) && x.frequency_code !== "8"), live = all.find((x) => !x.superseded_at)!;
    const paidOne = ["review", "rejected", "denied", "paid"].includes(live.clearinghouse_status) && !(live.frequency_code === "8" && live.clearinghouse_status === "review" && !live.closed_at)
      ? standing.find((x) => x.clearinghouse_status === "paid") : undefined;
    const off = rules(db).self_pay_discount, pt = pat(enc(c.encounter_id).patient_id);
    const selfPay = !c.superseded_at && !c.closed_at && c.frequency_code !== "8" && ["review", "rejected", "error"].includes(c.clearinghouse_status) && all.every((x) => x.paid_amount == null && x.clearinghouse_status !== "denied" && !x.payer_claim_number && !x.original_ref)
      ? { unsure: false, charges: c.total_charges, discount: off, no_fee: [], amount: (Math.round(Number(c.total_charges) * (100 - off)) / 100).toFixed(2), insurer: pt.insurance_payer_id || pt.insurance_member_id || null } : null;
    if (p.length === 2) return { ...c, self_pay: selfPay, insurers: [], insurer_changed: false, voidable: paidOne ? [{ payer_id: null, payer_number: paidOne.payer_claim_number, paid_amount: paidOne.paid_amount }] : [], waiting_for_confirmation: unsigned(c), confirmed_codes: vouched(c), claim_codes: keys(c), payer_number: cancelled(c) ? null : c.payer_claim_number ?? c.original_ref, cancelled: cancelled(c), payer_processed: standing.some((x) => x.paid_amount != null), auth_on_file: null, versions: all.map((x) => ({ ...x, cancelled: cancelled(x) })).reverse() };
    if (c.superseded_at) fail("this claim was already replaced by a corrected one; reload the list", 409);
    if (p[2] === "answer") {
      const pid = enc(c.encounter_id).patient_id, codes = unsigned(c);
      if (c.closed_at || c.clearinghouse_status !== "review" || !codes.length) fail("this claim changed or no longer waits for these codes; reload it", 409);
      if (body.supported) db.notes.push({ note_id: uid(), encounter_id: c.encounter_id, kind: "amendment", created_at: now(), content: { text: body.text, billing_codes: keys(c) },
        version: Math.max(0, ...db.notes.filter((n) => n.encounter_id === c.encounter_id).map((n) => n.version)) + 1 });
      c.status_detail = body.supported ? null : `Physician did not support ${codes.join(", ")}: ${body.text}`;
      closeTasks();
      task(db, pid, c.encounter_id, "claim-review", `Physician ${body.supported ? "confirmed" : "did NOT support"} ${codes.join(", ")}`, null, "biller", null, body.text);
      return done({ supported: body.supported });
    }
    if (p[2] === "correct") {   // as backend/app/claims.py, with the demo's shorter code checks
      if (!["review", "rejected", "error", "denied", "paid"].includes(c.clearinghouse_status)) fail(`a claim that is ${c.clearinghouse_status} cannot be corrected yet`, 409);
      const { problems, total } = priced;
      if (problems.length) fail(problems.join("; "), 422);
      const ref = body.payer_claim_number ?? (cancelled(c) ? null : c.payer_claim_number ?? c.original_ref) ?? null;
      const n: Row = { claim_id: uid(), encounter_id: c.encounter_id, cpt_codes: body.cpt_codes, icd10_codes: body.icd10_codes,
        total_charges: Number(total).toFixed(2), clearinghouse_status: "review",
        review_reasons: ["corrected claim: approve before it is sent", ...(pt.insurance_payer_id ? [] : [NO_INSURER])], correction_reason: body.reason, replaces_claim_id: c.claim_id, corrected_by_name: "demo biller",
        frequency_code: ref ? "7" : "1", original_ref: ref, prior_auth_number: body.prior_auth_number, clearinghouse_ref: null, status_detail: null,
        created_at: now(), created: Date.now(), environment: "test", coding_version: c.coding_version };
      c.superseded_at = now(); db.claims.unshift(n);
      const pid = enc(c.encounter_id).patient_id, waiting = unsigned(n);
      closeTasks();
      task(db, pid, c.encounter_id, "claim-review", "Approve corrected claim", null, "biller");
      if (waiting.length) task(db, pid, c.encounter_id, "clinical", ASK, null, "provider", null, `The corrected claim bills ${keys(n).join(", ")}. Signed or confirmed so far: ${vouched(n).join(", ")}. Biller's reason: ${body.reason}`);
      return done({ ...n, waiting_for_confirmation: waiting });
    }
    if (p[2] === "void") {
      if (!paidOne) fail("only a claim the payer paid can be taken back, once, and not while another version is with the payer; reload the list", 409);
      const n: Row = { ...paidOne!, claim_id: uid(), clearinghouse_status: "review", review_reasons: [`takes back payer claim ${paidOne!.payer_claim_number}: the payer will want its ${paidOne!.paid_amount} back`],
        correction_reason: body.reason, replaces_claim_id: c.claim_id, corrected_by_name: "demo biller", frequency_code: "8", original_ref: paidOne!.payer_claim_number, payer_claim_number: null, paid_amount: null,
        patient_responsibility: null, posted_at: null, superseded_at: null, approved_by: null, clearinghouse_ref: null, ack_999: null, ack_277ca: null, status_detail: null, created_at: now(), created: Date.now() };
      c.superseded_at = now(); db.claims.unshift(n);
      closeTasks();
      task(db, enc(c.encounter_id).patient_id, c.encounter_id, "claim-review", "Approve taking back a paid claim", null, "biller");
      return done(n);
    }
    if (p[2] === "bill-patient") {
      if (!selfPay) fail("only a visit that no insurer has received a claim for can be billed to the patient; reload the list", 409);
      if (selfPay!.insurer && !body.not_insured) fail("the patient's chart names an insurer: confirm that it does not cover this visit", 409);
      if (unsigned(c).length) fail(`waiting for the physician: ${unsigned(c).join(", ")}`, 409);
      if (body.amount !== selfPay!.amount) fail("the amount changed: reload the claim", 409);
      Object.assign(c, { closed_at: now(), closed_reason: body.reason, closed_by_name: "demo biller", self_pay_amount: selfPay!.amount });
      closeTasks();
      return done(c);
    }
    if (p[2] === "close") {
      if (c.closed_at || !["review", "rejected", "error", "denied"].includes(c.clearinghouse_status)) fail("this claim is already closed or replaced, is paid, or is still on its way; reload the list", 409);
      Object.assign(c, { closed_at: now(), closed_reason: body.reason, closed_by_name: "demo biller" });
      closeTasks();
      return done(c);
    }
    if (c.closed_at) fail("this claim was closed; correct it to bill it again", 409);
    if (p[2] === "approve") {
      if (c.clearinghouse_status !== "review") fail("claim not waiting for review", 409);
      if (!pt.insurance_payer_id) fail(NO_INSURER, 409);
      if (unsigned(c).length) fail(`waiting for the physician: ${unsigned(c).join(", ")} is not in the signed note's codes`, 409);
      Object.assign(c, { clearinghouse_status: "queued", approved_by: me.sub, created: Date.now(), next_attempt_at: now() });
      closeTasks();
    } else if (p[2] === "exam-separate") {   // the modifier on the visit code (the claim's first line), as main.exam_separate
      const m = (c.review_reasons ?? []).map((x: string) => /add modifier (25|57)/.exec(x)?.[1]).find(Boolean), exam = c.cpt_codes[0];
      if (c.clearinghouse_status !== "review" || !m) fail("this claim has no exam beside a procedure", 409);
      if (!exam.modifiers.includes(m)) exam.modifiers = [m!, ...exam.modifiers.filter((x: string) => x !== "25" && x !== "57")];
    } else if (p[2] === "remit") {
      if (c.clearinghouse_status !== "accepted") fail("only an accepted claim can be paid or denied", 409);
      const t = c.frequency_code === "8" ? 0 : Number(c.total_charges), pr = Math.min(40, t), paid = Math.max(0, Math.round((t * 0.8 - pr) * 100) / 100);
      Object.assign(c, { clearinghouse_status: "paid", paid_amount: paid.toFixed(2), patient_responsibility: pr.toFixed(2), posted_at: now(), payer_claim_number: "DEMO-PCN-" + c.claim_id.slice(0, 8).toUpperCase(), status_detail: c.frequency_code === "8" ? "stub 835: claim taken back, the earlier payment is reversed" : "stub 835: not a real payment" });
    } else if (p[2] === "resubmit") {
      if (!["rejected", "error"].includes(c.clearinghouse_status)) fail("only a rejected or failed (error) claim can be resubmitted as it is; correct a denied one", 409);
      if (!pt.insurance_payer_id) fail(NO_INSURER, 409);
      Object.assign(c, { clearinghouse_status: "queued", created: Date.now(), next_attempt_at: now() });
    }
    return done(c);
  }
  if (path.startsWith("/reports/quality")) { need(role, "admin"); return qualityScores(today(), q, path.startsWith("/reports/quality/rows")); }
  if (path.startsWith("/reports/owner")) { need(role, "admin"); return ownerNumbers(db, today(), gone, (pid) => account(db, pid), path.startsWith("/reports/owner/rows") ? q : null); }
  if (path.startsWith("/reports/metrics")) {
    const from = Date.now() - 30 * 864e5, s = db.encounters.filter((e) => e.signed_at && Date.parse(e.signed_at) > from), t = s.filter((e) => e.physician_seconds != null).map((e) => e.physician_seconds).sort((a, b) => a - b);
    const med = t.length ? (t.length % 2 ? t[(t.length - 1) / 2] : (t[t.length / 2 - 1] + t[t.length / 2]) / 2) : null;
    const avg = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
    const live = db.claims.filter((c) => !c.superseded_at && Date.parse(c.created_at) > from);
    const by: Row = {}; for (const c of live) { const k = c.closed_at ? "closed" : c.frequency_code === "8" && c.clearinghouse_status === "paid" ? "taken back" : c.clearinghouse_status; by[k] = (by[k] ?? 0) + 1; }
    return { days: 30, visits: { signed: s.length, timed: t.length, median_seconds: med, share_under_60s: avg(t.map((x) => +(x < 60))),
      mean_edits: avg(s.filter((e) => e.edits != null).map((e) => e.edits)), share_with_review_items: avg(s.map((e) => +((e.uncertain_count ?? 0) > 0))) },
      claims_by_status: Object.entries(by).map(([status, n]) => ({ status, n })), source: "browser-measured per visit",
      telemetry_medians: Object.fromEntries(["active_seconds", "dictation_seconds", "review_seconds", "idle_seconds", "background_seconds",
        "open_to_context_ms", "dictation_start_ms", "partial_latency_ms", "final_transcript_ms", "structuring_ms", "edits", "manual_entries"]
        .map((k) => { const xs = s.map((e) => e.telemetry?.[k]).filter((x) => x != null).sort((a, b) => a - b);
          return [k, xs.length ? (xs.length % 2 ? xs[(xs.length - 1) / 2] : (xs[xs.length / 2 - 1] + xs[xs.length / 2]) / 2) : null]; })),
      claims_without_manual_touch: avg(live.map((c) => +(!c.approved_by && !c.review_reasons?.length))),
      visits_with_technician_data: avg(s.map((e) => +(db.findings[e.encounter_id]?.iop_od != null || db.findings[e.encounter_id]?.va_sc_od != null))) };
  }
  if (path.startsWith("/recalls") && p.length === 1) {
    return db.recalls.filter((r) => r.status === (q.get("status") ?? "due")).sort((a, b) => a.due_on.localeCompare(b.due_on)).map((r) => {
      const last = db.appointments.filter((a) => a.recall_id === r.recall_id).sort((a, b) => a.starts_at.localeCompare(b.starts_at)).at(-1);
      const nxt = db.appointments.filter((a) => a.patient_id === r.patient_id && free(db, a) && a.status === "scheduled" && a.starts_at > now())
        .sort((a, b) => a.starts_at.localeCompare(b.starts_at))[0];
      return { ...withName(db, r), injected: injected(db, r), phone: pat(r.patient_id).phone, late_after: r.encounter_id || r.surgery_id ? waits(db, r)[1] : null, last_status: last?.status ?? null, last_starts_at: last?.starts_at ?? null, provider_id: PROVIDER,
        other_appointment_id: nxt?.appointment_id ?? null, other_starts_at: nxt?.starts_at ?? null, other_reason: nxt?.reason ?? null };
    });
  }
  if (p[0] === "recalls") {
    const r = db.recalls.find((x) => x.recall_id === p[1] && x.status === "due") ?? fail("follow-up not found, already closed, or booked", 409);
    if (p[2] === "close") {
      const reason = String(body.reason ?? "").trim();
      if (reason.length < 3) fail("say why no visit is needed", 422);
      Object.assign(r, { status: "closed", closed_reason: reason, done_at: now(), done_by: me.sub });
      if ((r.encounter_id || r.surgery_id) && role !== "provider") task(db, r.patient_id, r.encounter_id, "follow-up", `Follow-up closed without a visit: ${reason}`, null, "provider", null,
        `Due ${r.due_on} for ${r.reason}. Decide whether the patient needs contacting.`);
      return done(r);
    }
    const a = body.appointment_id ? db.appointments.find((x) => x.appointment_id === body.appointment_id && x.patient_id === r.patient_id && free(db, x) && x.status === "scheduled") ?? fail("not an upcoming appointment of this patient", 409)
      : { appointment_id: uid(), patient_id: r.patient_id, provider_id: body.provider_id ?? PROVIDER, starts_at: body.starts_at, reason: r.reason, status: "scheduled", encounter_id: null, ...bookingKept(body) };
    if (!body.appointment_id) db.appointments.push(a);
    r.status = "scheduled"; a.recall_id = r.recall_id;
    return done({ ...a, late: bookedLate(r, a), also_then: alsoThen(a) });
  }
  fail("not in the demo", 404);
}
