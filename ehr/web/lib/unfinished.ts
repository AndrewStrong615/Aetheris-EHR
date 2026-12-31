// What still needs a doctor, told in ONE place: the patient list (components/list) and the answer to "What is left before I go home?" (lib/assistant/leftToday.ts) both read these rules, so the
// two can never disagree. Pure.
export const signed = (e: any) => e.status === "signed" || e.status === "billed";
/** Where a visit of today stands. "left": the patient went before being seen; the visit still has to be finished or cancelled. */
export const stage = (e: any): string => signed(e) ? e.status : e.left_unseen ? "left" : e.intake_done_at ? "ready" : "intake";
/** Answered on the Claims page, which closes the task. The title is ASK in backend/app/claims.py. */
export const toClaims = (t: any) => t.kind === "claim-review" || t.title === "Confirm codes for a corrected claim";
/** An urgent task that waits for a later day is not urgent today. `today`: YYYY-MM-DD. */
export const pressing = (t: any, today: string): boolean => !!t.urgent && !(t.due_on > today);
/** The scans left unread by one signed visit are one entry (`scans`): they are read together (/imaging?visit=...). A read that went out of date, and whatever was filed outside a visit,
 *  is opened on its own. Urgent ones first, never hidden among the others. */
export const scanEntries = (all: any[]): any[] => [all.filter((s) => s.urgent), all.filter((s) => !s.urgent)].flatMap((some) => some.reduce((out: any[], s) => {
  if (!s.signed_visit || !s.encounter_id || s.read_outdated_at) return [...out, { ...s, scans: [] }];
  const same = out.find((x) => x.scans.length && x.encounter_id === s.encounter_id);
  if (same) { same.scans.push(s); return out; }
  return [...out, { ...s, scans: [s] }];
}, []));
