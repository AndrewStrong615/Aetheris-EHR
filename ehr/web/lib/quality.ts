// Medicare's quality measures in plain words (backend/app/quality.py counts). Pure. `asks` = what Medicare wants, in short; `sees` = what is looked for in the chart, and what cannot be seen there.
export const GROUPS = ["not", "look", "time", "met", "out"] as const;
export type Group = (typeof GROUPS)[number];
export type Measure = { id: string; averages: [number, string][]; of: number } & Record<Group, number>;
export type Quality = { today: string; year: number; years: number[]; defined: number; measures: Measure[] };
export type Case = { patient_id: string | null; first_name: string; last_name: string; on: string | null; doctor: string | null; words: string };

type Words = { title: string; one: string; many: string; asks: string; sees: string };
export const WORDS: Record<string, Words> = {
  "012": { title: "Optic nerve described", one: "patient", many: "patients", asks: "Adults with primary open-angle glaucoma: the size of the cup and the look of the disc are written down at a visit of the year.",
    sees: "Read in the optic nerve boxes of signed notes, for each eye that the diagnosis names. Counted when every word there is understood; the rest needs a look." },
  "141": { title: "Pressure lowered, or a plan for it", one: "patient", many: "patients", asks: "Adults with primary open-angle glaucoma: the pressure is at least 20% lower than before treatment, or the note holds a plan, such as a pressure check at a named time, a test, or a referral.",
    sees: "The plan of the last glaucoma visit counts when it names the check or test and its time. Which pressure was the one before treatment is written nowhere, so those patients stand under “Please look”." },
  "117": { title: "Retina examined in diabetes", one: "patient", many: "patients", asks: "Patients with diabetes, 18 to 75: an exam or photo of the retina this year, or the year before if there is no retinopathy.",
    sees: "Read in the boxes of the retina and in photos a physician has read. An exam by another office counts only once a person has looked." },
  "019": { title: "Retinopathy told to the diabetes doctor", one: "patient", many: "patients", asks: "Adults with diabetic retinopathy: what the exam of the retina showed goes to the doctor who treats the diabetes, at least once a year.",
    sees: "Counted when a letter to primary care is recorded as mailed or faxed. A letter to somebody else needs a look." },
  "191": { title: "20/40 or better within 90 days", one: "operation", many: "operations", asks: "Cataract operations from January to September: best corrected vision of 20/40 or better in that eye within 90 days.",
    sees: "The best vision of that eye at any signed visit in the 90 days. With another disease of the eye on file the operation is not counted, or needs a look. One known only from an operative note counts as ordinary cataract surgery." },
  "389": { title: "Glasses as planned", one: "operation", many: "operations", asks: "Cataract operations from January to September: the glasses measured within 90 days are no more than 1 diopter from what was planned.",
    sees: "The target of the lens plan against the last glasses measurement in the 90 days." },
  "130": { title: "Medication list gone through", one: "visit", many: "visits", asks: "Every visit: the list of medicines is brought up to date that day.",
    sees: "Counted when a doctor or technician recorded that day that the list was gone through with the patient." },
  "374": { title: "Report back from the specialist", one: "patient", many: "patients", asks: "The first referral of each patient from January to October: the specialist's report comes back in the same year.",
    sees: "Counted when the report was filed, or the referral was closed with words that say it is here." },
};
export const SECTIONS: [string, string[]][] = [["Glaucoma", ["012", "141"]], ["Diabetes", ["117", "019"]], ["Cataract surgery", ["191", "389"]], ["Every visit, and referrals", ["130", "374"]]];
/** What each group is called. `not` is not a fault yet while the year is running. */
export const called = (g: Group, running: boolean) => ({ met: "Done", not: running ? "Not done yet" : "Not done", look: "Please look", time: "Still has time", out: "Not counted" })[g];
export const WHY: Partial<Record<Group, string>> = { look: "The chart does not say it clearly enough to count, so these stand as not done. A person has to read them.", time: "The 90 days are not over. Not counted yet.", out: "Medicare leaves these out, or may leave them out." };

/** Rounded down, so that a hundred means every one of them. */
export const percent = (m: Measure) => (m.of ? Math.floor((100 * m.met) / m.of) : null);
export const some = (n: number, w: Words) => `${n.toLocaleString("en-US")} ${n === 1 ? w.one : w.many}`;
export function line(m: Measure): string {
  const w = WORDS[m.id];
  if (!m.of) return m.time || m.out ? `None to count yet. ${m.time ? `${some(m.time, w)} still ${m.time === 1 ? "has" : "have"} time.` : ""}`.trim() : `No ${w.many} this year`;
  return `${m.met.toLocaleString("en-US")} of ${some(m.of, w)}${m.look ? ` · ${m.look.toLocaleString("en-US")} to look at` : ""}`;
}
