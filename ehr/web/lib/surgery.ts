// Operations as the screens tell them (backend/app/surgery.py has the rules). Pure. What is unfinished is worked out HERE for the patient list (components/list/useSurgery.tsx)
// and for "What is left before I go home?" (lib/assistant/leftToday.ts), so that the two can never disagree.
import { dateWords } from "./time.ts";

export type OpenSurgery = { surgery_id: string; patient_id: string; first_name: string; last_name: string; dob: string; phone: string | null; language?: string | null; needs_interpreter?: boolean | null; eye: "OD" | "OS"; kind: string; name: string; called: string;
  wanted_by: string | null; planned_on: string | null; place: string | null; surgeon: string; surgeon_name: string; surgeon_gone: boolean; rev: number; ordered_on: string; lens: { state: string; label?: string | null } | null };
/* lens: null = an operation without one */
export type OpenSurgeries = { today: string; rows: OpenSurgery[]; /** empty without a surgery center */ days: DayRow[] };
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
  if (s.planned_on === today) return { what: "today", text: `Operation today: ${s.called}`, sub: sub(s.place ?? "", lensWords(s.lens)), hot: false };
  if (s.planned_on < today) return { what: "note", text: `Operative note missing: ${s.called}`, sub: sub(`planned for ${dateWords(s.planned_on)}`), hot: true };
  if (s.lens && s.lens.state !== "stands" && daysFrom(today, s.planned_on) <= NEAR) return { what: "lens", text: `No lens planned: ${s.called}`, sub: sub(`operation ${dayName(s.planned_on)}`), hot: daysFrom(today, s.planned_on) <= 2 };
  return null;
}
export const lensWords = (x: OpenSurgery["lens"]) => (!x ? "" : x.state === "stands" ? `lens ${x.label}` : x.state === "none" ? "no lens planned" : "the lens plan does not count any more");

// ---------- the day of an operation in the clinic's own surgery center (backend/app/surgery_day_routes.py) ----------
export type DayStep = { key: "arrival" | "anesthesia" | "timeout" | "room" | "home"; name: string; state: "done" | "next" | "later" | "open" | "skip"; line: string | null };
export type DayEntry = { entry_id: string; part: string; content: Record<string, any>; day: string; by: string; recorded_at: string; reason: string | null; late: string | null; lines: [string, string][]; why?: string | null; gone?: boolean };
export type ToRead = { what: string; text: string; level: "stop" | "look" };
export type SurgeryDay = { patient: any; /** the day its record stands under: the planned one, or the evening before when it was past midnight */ day: string | null; /** a physician's "may go home" that counts: after the operation and the last sedative */ released: boolean; /** gone home without an operation: a new arrival begins anew */ again: boolean; on: boolean; today: string; clock: string; charts_ok: boolean; kind: string | null; allergies: { substance: string; reaction: string | null }[]; said_allergies: string[]; no_allergies: boolean; asked: boolean;
  operation: { surgery_id: string; eye: "OD" | "OS"; kind: string; name: string; called: string; planned_on: string | null; place: string | null; anesthesia: string | null; surgeon: string; surgeon_name: string; anesthetist: string | null; anesthetist_name: string | null; status: string; off_reason: string | null; rev: number; has_lens: boolean };
  lens: { state: string; label?: string | null; aim?: string | null; check?: { result: string; on: string; today?: boolean } | null } | null; watch: ToRead[]; steps: DayStep[]; waits: Waits; entries: DayEntry[]; past: DayEntry[] };
type Waits = "nurse" | "anesthesia" | "release" | null;
/** Who is operated on today, and who came on another day and was never written down as gone home (GET /surgeries/open, `days`). */
export type DayRow = { surgery_id: string; patient_id: string; first_name: string; last_name: string; dob: string; phone: string | null; language?: string | null; needs_interpreter?: boolean | null; called: string; planned_on: string; place: string | null; surgeon: string; surgeon_name: string; anesthetist: string | null; status: string;
  day: string; next: DayStep["key"] | null; waits: Waits; arrived: string | null; home: string | null; operated: boolean; anesthesia: string | null; stops: string[]; words: string };
const NEXT: Record<DayStep["key"], string> = { arrival: "Write the arrival", anesthesia: "Write the anesthesia", timeout: "Write the time-out", room: "In the room", home: "Going home" };
/** What the day of this operation needs from this person: the nurse's steps, or the anesthesia (`mine`); the surgeon and who gives the anesthesia also hear how far it is. */
export function dayOf(s: DayRow, role: string | null, me: string | null, today: string): { mine: boolean; text: string; sub: string; hot: boolean; step: string } | null {
  const over = s.day < today && !s.home, doctor = role === "provider", gives = s.anesthetist ?? s.surgeon, asks = s.waits === "anesthesia" || s.waits === "release", hot = s.stops.length > 0 || over;
  const mine = doctor ? asks && gives === me && !!s.arrived : role === "technician" && !!s.next && !asks;
  if (role !== "technician" && !(doctor && (mine || (s.surgeon === me || gives === me) && (hot || (s.surgeon === me ? s.status === "planned" : !s.arrived))))) return null;
  const waits = s.waits === "release" ? "a physician says whether they may go home" : asks && s.arrived ? "waits for the anesthesia" : "";
  return { mine, hot, text: s.home && !s.operated ? `Went home without the operation: ${s.called}` : over ? `Not written down as gone home: ${s.called}` : s.arrived ? `Here for surgery: ${s.called}` : `Operation today: ${s.called}`, sub: [...s.stops, s.words, waits].filter(Boolean).join(" · ") || [s.surgeon_name, s.place].filter(Boolean).join(" · "), step: mine ? NEXT[s.next!] : "Open the day" };
}
export type Work = { s: OpenSurgery | DayRow; w: Left; day?: DayRow; step?: string; mine?: boolean };
/** Everything about operations that this person has to do or know now. One operation stands there once: on its day in the surgery center it is that row which also leads to the surgeon's note. */
export function surgeryWork(x: OpenSurgeries, role: string | null, me: string | null): Work[] {
  const days = (x.days ?? []).flatMap((s): Work[] => { const d = dayOf(s, role, me, x.today); return d ? [{ s, day: s, mine: d.mine, step: d.step, w: { what: "today", text: d.text, sub: d.sub, hot: d.hot } }] : []; }), have = new Set(days.map((d) => d.s.surgery_id));
  return [...days, ...x.rows.flatMap((s): Work[] => { const w = left(s, role, me, x.today); return w && !(w.what === "today" && have.has(s.surgery_id)) ? [{ s, w }] : []; })];
}
