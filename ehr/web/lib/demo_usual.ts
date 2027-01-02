// The demo's part of "what this doctor usually writes" (backend/app/usual.py): the signed notes in this browser, and behind them a few that are made up for this alone, so that there is a habit to see.
// The made-up ones belong to nobody: their patients have no chart here, and the page says "made up" beside what it offers. The counting is the server's own code.
type Row = Record<string, any>;
const LID = "Warm compresses and lid hygiene twice a day.", TEARS = "Artificial tears four times a day.", CALL = "Call right away for pain, worse vision, flashes or floaters.", SUN = "Wear sunglasses outdoors.", AREDS = "Continue AREDS2 vitamins.", AMSLER = "Check the Amsler grid daily.";
// [follow-up, drugs (name, directions), lines of the plan]
const NOTES: [string, [string, string][], string[]][] = [
  ["Return in 3 months", [["latanoprost 0.005%", "one drop at bedtime"], ["timolol 0.5%", "one drop twice a day"]], [CALL]],
  ["Return in 3 months", [["latanoprost 0.005%", "one drop at bedtime"], ["timolol 0.5%", "one drop every morning"]], [TEARS]],
  ["Return in 3 months", [["latanoprost 0.005%", "one drop at bedtime"], ["timolol 0.5%", "one drop twice a day"]], [TEARS, SUN]],
  ["Return in 6 months", [["timolol 0.5%", "one drop twice a day"], ["erythromycin ointment", "at bedtime"]], [LID, TEARS]],
  ["Return in 6 months", [["timolol 0.5%", "one drop every morning"], ["erythromycin ointment", "at bedtime"]], [LID, AREDS, AMSLER]],
  ["Return in 6 months", [["timolol 0.5%", "one drop every morning"], ["erythromycin ointment", "at bedtime"]], [LID, AREDS, AMSLER]],
  ["Return in 1 week", [["prednisolone acetate 1%", "one drop four times a day"], ["moxifloxacin 0.5%", "one drop four times a day for 7 days"]], [CALL, SUN]],
  ["Return in 1 week", [["prednisolone acetate 1%", "one drop four times a day"], ["moxifloxacin 0.5%", "one drop four times a day for 7 days"]], [CALL, SUN]],
  ["Return in 1 week", [["prednisolone acetate 1%", "one drop four times a day"], ["moxifloxacin 0.5%", "one drop four times a day for 7 days"]], [CALL]],
  ["Return in 4 weeks", [["prednisolone acetate 1%", "one drop every two hours while awake"]], [AREDS, AMSLER]],
  ["Return in 4 weeks", [["prednisolone acetate 1%", "one drop every two hours while awake"]], [LID]],
  ["Return in 4 weeks", [["prednisolone acetate 1%", "one drop every two hours while awake"]], [CALL]],
  ["Return in 12 months", [], [SUN]], ["Return in 12 months", [], [TEARS]], ["Return in 12 months", [], [LID]],
];
/** The rows of the server's query (usual.py): this doctor's signed notes of a year, without those that were corrected later. */
export function usualRows(encounters: Row[], notes: Row[], me: string, today: string): Row[] {
  const d = new Date(`${today}T12:00:00`); d.setDate(d.getDate() - 365);
  const since = d.toLocaleDateString("en-CA"), own = encounters.filter((e) => e.provider_id === me && ["signed", "billed"].includes(e.status) && e.date_of_service > since).flatMap((e) => {
    const n = notes.filter((x) => x.encounter_id === e.encounter_id), signed = n.find((x) => x.kind === "signed")?.content;
    return !signed || n.some((x) => x.kind === "amendment" && !("glasses" in x.content) && !("billing_codes" in x.content)) ? [] : [{ patient_id: e.patient_id, medications: signed.medications ?? [], follow_up: signed.follow_up ?? null, plan: signed.findings?.plan_text ?? null }];
  });
  return [...own, ...(me === "u-provider" ? NOTES.map(([follow_up, drugs, plan], k) => ({ patient_id: `made-up-${k}`, follow_up, plan: plan.join(" "), medications: drugs.map(([name, sig]) => ({ name, sig, eye: "OU" })) })) : [])];
}
