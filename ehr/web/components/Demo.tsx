"use client";
// What only the public demo shows (NEXT_PUBLIC_DEMO=1).
import { useEffect, useState } from "react";
import { ASSISTANT_PATIENT } from "@/lib/demo";
import { ASSISTANT_ENABLED, WORKSPACE_ENABLED } from "@/lib/encounter/flag";
import { Menu, MenuItem } from "@/components/encounter/Menu";
import { engineState, kept, NOT_HERE, NOT_KEPT } from "@/lib/demo_engine";

// Everything a visitor could look for and not find. A part that is added to the demo leaves this sentence.
export const LEFT_OUT = "The note, its questions, the drug checks and the codes come from the real system's own code, running in your browser (its simple note maker, not the AI one). The assistant works by its own rules here; the real conversation with Claude, which looks things up in the chart and in medical references, needs a server with a key. The eye pictures are made up as well, drawn by our own program, and cannot be added, replaced or taken off here. Not in this demo: reading the numbers out of the pressure and visual field machines' files, letters to other doctors, notes for work or school, fact sheets for the insurer, the insurer's approvals, the front desk agent and the check out page, " +
  "a real fax line and adding a scanned paper (the papers that wait there are made up, and a refill a pharmacy asks for becomes a task, not a call), the patient's take-home page and glasses prescription (the glasses shop works with a few made-up ones, and nobody can correct these; the patient's own page at home shows a made-up one; no message is sent, its code stands on the screen; what patients say is worse when they book there becomes a task of the front desk, not a call), a copy of the record for the patient, statements and receipts on paper, target pressures with the corneal thickness and angle of earlier visits, the warnings while a technician types (urgent pressure or vision, dilating drops), moving urgent patients to the top, billing of the injected drug itself, joining two charts of one person, bringing patients from an old system, records from and for another practice's computer, a second insurer or a plan held by somebody else, patients' phone calls to the doctor (so a worrying answer to a visit reminder stays with the front desk here), real text messages, entering opening hours and days away, staff accounts and the record of who opened a chart. Schedule, tasks, claims and payments are simplified.";

export function DemoBanner() {
  const [s, set] = useState<string>(engineState);
  useEffect(() => { const f = () => set(kept ? engineState : "full"); f(); addEventListener("demo-engine", f); return () => removeEventListener("demo-engine", f); }, []);
  return <span role="status">{s === "full" ? NOT_KEPT : s === "loading" ? "DEMO: loading the note maker and its checks (about 10 MB, once)…" : s === "broken" ? NOT_HERE
    : "DEMO: runs only in your browser with made-up patients. No server, nothing is sent or billed."}</span>;
}

// Three dictations to try without typing. They name no measurements, so they fit every patient of the demo; the last one holds two mistakes for the checks to find.
export const READY: [string, string][] = [
  ["Dry eye check", "Lids clear both eyes. Cornea OD 2+ punctate staining, OS 1+ punctate staining. Anterior chamber deep and quiet both eyes. Lens clear both eyes. Assessment: dry eye OU. Plan: start cyclosporine 0.05% OU twice daily. Warm compresses at night. Return in 3 months."],
  ["Eye injection", "Macula OD subretinal fluid. Macula OS few drusen. OCT macula done today. Eylea injection OD today, tolerated well. Assessment: wet AMD OD. Plan: return in 4 weeks."],
  ["With two mistakes to catch", "Patient reports a sulfa allergy. Cornea clear both eyes. Optic nerve OD 0.7 cup, OS 0.6 cup. Assessment: open angle glaucoma OU, corneal abrasion OS. Plan: start dorzolamide 2% OS three times daily. Return in 6 weeks."],
];
// For the patient the visit assistant knows most about: her chart says otherwise three times.
const FOR_ASSISTANT: [string, string] = ["For the assistant: differs from the chart",
  "Glaucoma follow-up. No known allergies. Cornea clear both eyes. Lens OS 2+ nuclear sclerosis. Optic nerve OD 0.6 cup, OS 0.55 cup. Assessment: mild open angle glaucoma both eyes. Plan: start timolol 0.5% both eyes twice daily."];
// Today's visit of the patients one is likely to open: the words fit the chart (the reason, last time's drugs, the allergy on file), so that the whole visit can be shown from the door to the signature.
const nerve = "Cornea clear both eyes. Anterior chamber deep and quiet both eyes. ";
const TODAY: Record<string, string> = {
  p0: nerve + "Lens 1+ nuclear sclerosis both eyes. Optic nerve OD 0.6 cup, OS 0.7 cup. Macula flat both eyes. Assessment: primary open-angle glaucoma OU, moderate stage, stable. Plan: continue the same drops. Return in 4 months.",
  p9: "Cornea clear both eyes. Lens 1+ nuclear sclerosis both eyes. Macula OD trace intraretinal fluid. Macula OS drusen, no fluid. Vabysmo injection OD today, tolerated well. Assessment: wet AMD OD, improving. Dry AMD OS, intermediate. Plan: return in 10 weeks with OCT.",
  p10: nerve + "Optic nerve OD 0.6 cup, OS 0.5 cup. Assessment: mild open-angle glaucoma OU. Steroid response OD. Plan: stop prednisolone. Start timolol 0.5% OD twice daily. Return in 4 weeks.",
  p5: "Cornea clear both eyes. Lens OD 3+ nuclear sclerosis, OS 2+ nuclear sclerosis. Macula flat both eyes. Optic nerve 0.3 cup both eyes. Assessment: nuclear cataract OU, visually significant OD. Plan: cataract surgery right eye. Order biometry both eyes.",
  p11: "Cornea clear both eyes. Macula OD intermediate drusen, no fluid. Macula OS dry, no fluid. Optic nerve OD 0.75 cup, inferior notch. Optic nerve OS 0.6 cup. Vabysmo injection OS today, tolerated well. Assessment: wet AMD OS, no fluid at 15 weeks. Dry AMD OD, intermediate. Glaucoma both eyes, pressures controlled. Plan: continue the same drops. Return in 15 weeks with OCT and visual field.",
  p2: "Type 2 diabetes. Cornea clear both eyes. Lens clear both eyes. Macula flat both eyes, no edema. Periphery OD few dot hemorrhages, OS flat. Fundus photos done today. Assessment: mild nonproliferative diabetic retinopathy OD without macular edema. Plan: letter to primary care. Return in 12 months.",
  p3: "Cornea clear both eyes. Lens clear both eyes. Vitreous OD posterior vitreous detachment, no pigment. Macula flat both eyes. Periphery flat both eyes, no tear. Assessment: posterior vitreous detachment OD. Plan: call at once for new flashes, floaters or a curtain. Return in 4 weeks for a dilated exam.",
  p4: "Lids OU meibomian gland plugging. Cornea OD 2+ punctate staining, OS 1+ punctate staining. Anterior chamber deep and quiet both eyes. Lens clear both eyes. Assessment: dry eye OU. Plan: start cyclosporine 0.05% OU twice daily. Warm compresses at night. Return in 3 months.",
  p6: "Feels well, no pain. Cornea OD trace edema. Anterior chamber OD deep, 1+ cell. Lens OD intraocular lens centered. Assessment: one day after cataract surgery OD, doing well. Pressure mildly elevated OD. Plan: start timolol 0.5% OD twice daily. Keep the other drops as they are.",
};
// The three patients with a special exam (lib/demo.ts p13 to p15): what their doctor would say.
const SPECIAL: Record<string, [string, string]> = {
  p13: ["Crossed eyes of a child", "With glasses, ET 8 at distance, 10 at near. Right gaze ET 8, left gaze ET 8, upgaze ET 4, downgaze ET 14. Inferior oblique overaction 1 plus both eyes. Stereo 400 seconds. Cornea clear both eyes. Lens clear both eyes. Assessment: accommodative esotropia with amblyopia, left eye. Plan: continue glasses full time. Patch the right eye 2 hours a day. Return in 3 months."],
  p14: ["Drooping eyelid", "Lids OD ptosis. Cornea clear both eyes. Lens 1+ nuclear sclerosis both eyes. Assessment: involutional ptosis, right upper eyelid. Plan: visual field with lids taped and untaped. Return in 4 weeks."],
  p15: ["Before laser vision correction", "Right eye dominant. Flap 110 microns, ablation depth 75 right and 85 left. Cornea clear both eyes. Lens clear both eyes. Assessment: myopia both eyes, suspicious topography left eye. Plan: no laser surgery. Repeat topography in 6 months. Return in 6 months."],
};
export function ReadyDictations({ onPick, patient }: { onPick: (text: string) => void; patient?: string }) {
  const own: [string, string][] = patient && TODAY[patient] ? [["This visit, as a doctor would say it", TODAY[patient]]] : patient && SPECIAL[patient] ? [SPECIAL[patient]] : [];
  return <div className="ready"><Menu label="Dictations to try" text="Try an example" left testId="ready-dictations">{[...own, ...(patient === ASSISTANT_PATIENT ? [FOR_ASSISTANT] : []), ...READY].map(([name, text]) => <MenuItem key={name} onClick={() => onPick(text)}>{name}</MenuItem>)}</Menu></div>;
}

// The visit assistant without a microphone: the same questions as spoken ones. Which patient it knows most about stands in lib/demo.ts (ASSISTANT_PATIENT).
const ASK = ["last pressure, right eye?", "allergies?", "last injection?", "last visit?", "why was timolol stopped?", "can she take Diamox?", "which pressure drops are left?", "what does the insurer need for Rhopressa?", "show the patient the pressure"];
/** Where to try it. */
export const AssistantHint = () => ASSISTANT_ENABLED && WORKSPACE_ENABLED
  ? <p className="muted sm" data-testid="assistant-hint">Try the line at the bottom: “Open Nora Examplewood” or “Book Nora tomorrow at 3 for a pressure check”.</p> : null;
export function AskByPress({ a, live }: { a: { press: (words: string, live: boolean) => void }; live: boolean }) {
  return <p className="small ready" data-testid="ask-by-press">{ASK.map((q) => <button key={q} type="button" className="mini" onClick={() => a.press(`Chart, ${q}`, live)}>{q[0].toUpperCase() + q.slice(1)}</button>)}</p>;
}
