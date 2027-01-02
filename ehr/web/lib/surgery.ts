// Operations as the screens tell them (backend/app/surgery.py has the rules). Pure. What is unfinished is worked out HERE for the patient list (components/list/useSurgery.tsx)
// and for "What is left before I go home?" (lib/assistant/leftToday.ts), so that the two can never disagree.
import { dateWords } from "./time.ts";

export type OpenSurgery = { surgery_id: string; patient_id: string; first_name: string; last_name: string; dob: string; phone: string | null; language?: string | null; needs_interpreter?: boolean | null; eye: "OD" | "OS"; kind: string; name: string; called: string;
  wanted_by: string | null; planned_on: string | null; place: string | null; surgeon: string; surgeon_name: string; surgeon_gone: boolean; rev: number; ordered_on: string; lens: { state: string; label?: string | null } | null };
export type OpenSurgeries = { today: string; rows: OpenSurgery[] };
export type Left = { what: "book" | "note" | "today" | "lens" | "noday"; text: string; sub: string; hot: boolean };

const at = (s: string) => new Date(s + "T12:00:00");
export const daysFrom = (a: string, b: string) => Math.round((at(b).getTime() - at(a).getTime()) / 864e5);
/** "Fri, Jan 9", with the year when it is another one. */
export const dayName = (s: string) => `${at(s).toLocaleDateString("en-US", { weekday: "short" })}, ${dateWords(s)}`;
export const away = (today: string, s: string) => { const n = daysFrom(today, s); return n === 0 ? "today" : n === 1 ? "tomorrow" : n === -1 ? "yesterday" : n > 0 ? `in ${n} days` : `${-n} days ago`; };

const SLOW = 14, NEAR = 7;      // ours: days until the surgeon hears that an operation has no day yet; days before it when a missing lens is told
/** What this operation needs from this person now, or nothing. The front desk books, the surgeon writes; of a surgeon who has left every doctor hears. */
export function left(s: OpenSurgery, role: string | null, me: string | null, today: string): Left | null {
  const late = !!s.wanted_by && s.wanted_by < today, soon = !!s.wanted_by && daysFrom(today, s.wanted_by) <= 3, by = s.wanted_by ? `wanted by ${dateWords(s.wanted_by)}` : "";
  if (role === "frontdesk" || role === "admin")
    return s.planned_on ? null : { what: "book", text: `Operation to book: ${s.called}`, sub: [by, `ordered ${dateWords(s.ordered_on)} by ${s.surgeon_name}`].filter(Boolean).join(" · "), hot: late || soon };
  if (role !== "provider" || s.surgeon !== me && !s.surgeon_gone) return null;
  const gone = s.surgeon_gone ? `${s.surgeon_name} can no longer sign` : "", sub = (...x: string[]) => [...x, gone].filter(Boolean).join(" · ");
  if (!s.planned_on) return late || daysFrom(s.ordered_on, today) >= SLOW ? { what: "noday", text: `No day yet: ${s.called}`, sub: sub(by, `ordered ${dateWords(s.ordered_on)}`), hot: late } : null;
  if (s.planned_on === today) return { what: "today", text: `Operation today: ${s.called}`, sub: sub(s.place ?? "", s.kind === "cataract" ? lensWords(s.lens) : ""), hot: false };
  if (s.planned_on < today) return { what: "note", text: `Operative note missing: ${s.called}`, sub: sub(`planned for ${dateWords(s.planned_on)}`), hot: true };
  if (s.kind === "cataract" && s.lens?.state !== "stands" && daysFrom(today, s.planned_on) <= NEAR) return { what: "lens", text: `No lens planned: ${s.called}`, sub: sub(`operation ${dayName(s.planned_on)}`), hot: daysFrom(today, s.planned_on) <= 2 };
  return null;
}
export const lensWords = (x: OpenSurgery["lens"]) => (!x ? "" : x.state === "stands" ? `lens ${x.label}` : x.state === "none" ? "no lens planned" : "the lens plan does not count any more");
