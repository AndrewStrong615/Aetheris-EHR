// A practice with several offices (backend/app/offices.py). A clinic with one office has an empty list or one entry here, and then nothing of this stands on any page.
import { useEffect, useState } from "react";
import { api, errText, role } from "@/lib/api";

export type Days = ([string, string] | null)[];
export type Office = { office_id: string; name: string; address_line: string | null; city: string | null; state: string | null; zip: string | null; phone: string | null; hours: { days: Days; lunch?: [string, string] | null } | null };
export type Offices = { offices: Office[]; plan: Record<string, (string | null)[]> };

/** Where this computer stands, as somebody chose on the patient list. A doctor goes from office to office with theirs: for them it counts for the day. */
const KEY = "aetheris_office", today = () => new Date().toLocaleDateString("en-CA");
export function myOffice(): string { try { const x = JSON.parse(localStorage.getItem(KEY) ?? "null"); return x && (role() !== "provider" || x.day === today()) ? x.id : ""; } catch { return ""; } }
const keep = (id: string) => { try { if (id) localStorage.setItem(KEY, JSON.stringify({ id, day: today() })); else localStorage.removeItem(KEY); } catch {} };

/** The offices, when there are several. mine: the one that was chosen here, "" = all. where: the name of another office, to be said beside a patient. */
export function useOffices() {
  const [all, setAll] = useState<Office[] | null>(null), [mine, set] = useState(""), [lost, setLost] = useState("");
  const load = () => api<Offices>("/clinic/offices").then(({ offices }) => { const some = offices.length > 1 ? offices : []; if (!some.some((o) => o.office_id === myOffice())) keep(""); set(myOffice()); setAll(some); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const name = (id?: string | null) => all?.find((o) => o.office_id === id)?.name ?? "";
  return { all: all ?? [], several: !!all?.length, mine, name, where: (id?: string | null) => (id && id !== mine ? name(id) : ""), setMine: (id: string) => { keep(id); set(id); }, ready: all !== null || !!lost, lost, load };
}
export type Where = ReturnType<typeof useOffices>;

/** Who is not shown while one office is chosen: a patient of whom every entry is a visit or a booking at another office, and none of them urgent. Calls, tasks and messages belong to no office, so whoever has one stays.
 *  Pure: e2e/offices_unit.mjs. */
export function elsewhere<T extends { key: string; pid: string | null; group: string; office?: string | null }>(items: T[], mine: string): Set<string> {
  const of = new Map<string, T[]>();
  for (const x of items) of.set(x.pid ?? x.key, [...(of.get(x.pid ?? x.key) ?? []), x]);
  return new Set(mine ? [...of].filter(([, some]) => some.every((x) => x.office && x.office !== mine && x.group !== "first")).map(([id]) => id) : []);
}
