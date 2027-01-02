// The one patient list (andrew, 2026-12-31): who stands where. Pure, so that a test can prove that nobody is ever lost (e2e/patient_list_unit.mjs).
// Every source of work (visits, bookings, tasks, calls, scans, follow-ups ...) hands over its entries; here they become one row per patient.
export type Group = "first" | "here" | "day" | "away" | "none" | "done";
export const GROUPS: Group[] = ["first", "here", "day", "away", "none", "done"];   // from top to bottom, the strongest first; day: the bookings of the day that is shown; none: tasks about no patient
/** rank, then `at` (a day or a moment): the order inside a group, the lowest and the oldest first. `at` "": not known, after the others of its rank. */
/** here: the patient is in the clinic now, and this is their visit or booking of today: their row says that first, and an urgent task about them behind it (the row stands among the first all the same).
 *  held: the group it had when the list last stood still by itself (hold). */
export type Entry = { key: string; pid: string | null; group: Group; rank: number; at: string; here?: boolean; gone?: boolean; held?: Group; grown?: string; office?: string | null };   // office: only a visit or a booking that may be left out while another office is shown (lib/offices.ts)
     // grown: words of this entry that arrive after its row and may push the rows below it down
export type Row<T extends Entry> = { id: string; group: Group; items: T[] };   // items[0] is what the row says first

const moment = (s: string) => (s ? s.length === 10 ? new Date(s + "T00:00:00").getTime() : new Date(s).getTime() : Infinity);
export const compare = (a: Entry, b: Entry) => GROUPS.indexOf(a.group) - GROUPS.indexOf(b.group) || a.rank - b.rank || (moment(a.at) === moment(b.at) ? 0 : moment(a.at) - moment(b.at)) || a.key.localeCompare(b.key);

/** One row per patient, in the strongest group any of their entries has; every entry stands on exactly one row. The same key twice is the same thing: once. */
export function arrange<T extends Entry>(entries: T[]): Row<T>[] {
  const rows = new Map<string, T[]>(), had = new Set<string>();
  for (const e of entries) {
    if (had.has(e.key)) continue;
    had.add(e.key);
    const id = e.pid ?? e.key;
    rows.set(id, [...(rows.get(id) ?? []), e]);
  }
  return [...rows].map(([id, some]) => { const items = some.sort(compare); return { id, top: items[0], items: [...items.filter((e) => e.here), ...items.filter((e) => !e.here)] }; })
    .sort((a, b) => compare(a.top, b.top)).map(({ id, top, items }) => ({ id, group: top.group, items }));
}

/** While somebody types nothing may move: the rows stay as they stood, with each entry as it is now (`same`: what must stay as it was all the same). What ended meanwhile keeps its place,
 *  marked `gone`: it can be read, not pressed. What is new, and what has become urgent, is handed back in `fresh`: it is announced, and shown in its place as soon as the list may move again. */
export function hold<T extends Entry>(was: Row<T>[], entries: T[], same: (was: T, now: T) => T = (_, now) => now): { rows: Row<T>[]; fresh: T[] } {
  const now = new Map(entries.map((e) => [e.key, e])), stood = new Set(was.flatMap((r) => r.items.map((e) => e.key)));
  const rows = was.map((r) => ({ ...r, items: r.items.map((e) => ({ ...(now.has(e.key) ? same(e, now.get(e.key)!) : { ...e, gone: true }), held: e.held ?? e.group })) }));
  return { rows, fresh: [...rows.flatMap((r) => r.items.filter((e) => !e.gone && e.group === "first" && e.held !== "first")), ...[...now.values()].filter((e) => !stood.has(e.key))] };
}

/** Which rows, and what stands on each: when this changes, something has moved under the finger. */
export const shape = (rows: Row<Entry>[]) => rows.map((r) => `${r.group} ${r.id}: ${r.items.map((e) => e.key + (e.grown ?? "")).join(" ")}`).join("\n");

/** The number beside "Patients": people who need this role now (and tasks about nobody). The same person is one, whatever is open for them. */
export const people = (...lists: any[][]) => new Set(lists.flat().map((x) => x.patient_id ?? x.task_id)).size;

/** Who is not shown while one office is chosen: a patient of whom every entry is a visit or a booking at another office, and none of them urgent. Calls, tasks and messages belong to no office, so whoever has one stays.
 *  Pure: e2e/patient_list_unit.mjs. */
export function elsewhere<T extends { key: string; pid: string | null; group: string; office?: string | null }>(items: T[], mine: string): Set<string> {
  const of = new Map<string, T[]>();
  for (const x of items) of.set(x.pid ?? x.key, [...(of.get(x.pid ?? x.key) ?? []), x]);
  return new Set(mine ? [...of].filter(([, some]) => some.every((x) => x.office && x.office !== mine && x.group !== "first")).map(([id]) => id) : []);
}
