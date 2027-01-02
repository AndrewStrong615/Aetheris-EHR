// The clinic's numbers for whoever runs it (backend/app/owner.py), pure: adds the server's groups up, and says them in words. It never works anything out that the server did not count:
// a number on the page is a sum of groups, and the patients below it are asked for with the same words (`ask`).
import { whyDenied } from "@/lib/claimList";

export type Kind = "money" | "refused" | "visits" | "missed" | "waiting" | "owed" | "unbilled";
export type Group = { kind: Kind; month: string | null; age: number | null; doctor: string | null; payer: string | null; why: string | null; since: string | null; n: number; amount: number | string };
export type Time = { signed: number; timed: number; median_seconds: number | null; under_60s: number; with_questions: number; claims: number; untouched: number };
export type Owner = { today: string; months: string[]; groups: Group[]; of: { answered: Record<string, number>; booked: Record<string, number> }; doctors: Record<string, string>; time: Record<string, Time> };
/** By what a number can be taken apart. */
export type Cut = "payer" | "doctor" | "why" | "age";
export const CUTS: Record<Kind, Cut[]> = { money: ["payer", "doctor"], refused: ["why", "payer"], visits: ["doctor", "why"], missed: ["why", "doctor"], unbilled: ["why", "doctor"], waiting: ["age", "payer"], owed: ["age"] };
export const CUT: Record<Cut, string> = { payer: "By who paid", doctor: "By doctor", why: "By reason", age: "By age" };
export const MONTHLY: Kind[] = ["money", "refused", "visits", "missed"];
const AGES = ["Up to 30 days", "31 to 60 days", "61 to 90 days", "More than 90 days"];

const cents = (x: unknown) => Math.round(Number(x ?? 0) * 100);
/** "$1,234.50", "−$20.00": with its sign, because money is also given back. */
export const money = (x: unknown) => (cents(x) < 0 ? "−" : "") + "$" + (Math.abs(cents(x)) / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const monthWords = (m: string, short?: boolean) => new Date(`${m}-15T12:00:00`).toLocaleDateString("en-US", { month: short ? "short" : "long", ...(short ? {} : { year: "numeric" }) });
export const some = (n: number, one: string, many = one + "s") => `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
/** The month the page opens with: in its first week the running one has nothing to tell yet. */
export const firstMonth = (o: Owner) => o.months[Number(o.today.slice(8)) <= 7 ? o.months.length - 2 : o.months.length - 1];

export type Sum = { n: number; amount: number };
export const sum = (gs: Group[]): Sum => ({ n: gs.reduce((a, g) => a + g.n, 0), amount: gs.reduce((a, g) => a + cents(g.amount), 0) / 100 });
export const of = (o: Owner, kind: Kind, month?: string) => o.groups.filter((g) => g.kind === kind && (!MONTHLY.includes(kind) || g.month === month));

export type Part = Sum & { key: string; label: string; ask: Record<string, string> };
/** One number taken apart: its parts add up to it. The largest first, ages in their order. */
export function parts(o: Owner, gs: Group[], cut: Cut): Part[] {
  const by = new Map<string, Group[]>();
  for (const g of gs) { const k = String(g[cut] ?? "") || (cut === "doctor" && g.payer === "Glasses" ? "|glasses" : ""); by.set(k, [...(by.get(k) ?? []), g]); }
  return [...by].map(([k, xs]) => ({ key: "=" + k /* never empty: "" is everything */, ...sum(xs), label: label(o, cut, k, xs[0].kind), ask: cut === "doctor" && (!k || k === "|glasses") ? { payer: k ? "Glasses" : "Patients" } : { [cut]: k } }))   // no doctor: what patients paid, for visits and for glasses, which names none
    .sort((a, b) => (cut === "age" ? a.key.localeCompare(b.key) : b.amount - a.amount || b.n - a.n || a.label.localeCompare(b.label)));
}
function label(o: Owner, cut: Cut, k: string, kind: Kind) {
  if (cut === "age") return AGES[Number(k)];
  if (cut === "doctor") return k === "|glasses" ? "Glasses sold" : k ? o.doctors[k] ?? "A doctor who is no longer listed" : "Paid by patients, no doctor named";
  const w = kind === "refused" && cut === "why" ? whyDenied(k) : k;
  return w ? w[0].toUpperCase() + w.slice(1) : "Not named";
}
/** What stands beside a patient's name in the list. */
export const rowWords = (kind: Kind, r: { payer?: string | null; why?: string | null; since?: string | null; doctor_name?: string | null }) =>
  (kind === "money" ? [r.payer === "Patients" ? "Paid by the patient" : r.payer === "Glasses" ? "Paid for glasses" : r.payer, r.why, r.since] : kind === "refused" ? [whyDenied(r.why), r.payer, r.since] : kind === "owed" ? [] : kind === "missed" ? [r.since, r.why] : [r.why, r.payer, r.since])
    .concat(kind === "owed" || kind === "refused" ? [] : [r.doctor_name]).filter(Boolean).map((x, k) => (k ? x! : x![0].toUpperCase() + x!.slice(1))).join(" · ");
/** What the day in front of a name is. */
export const DAY: Record<Kind, string> = { money: "day of the payment", refused: "day of the answer", visits: "day of the visit", missed: "day of the booking", waiting: "day of the visit", owed: "day since when it is owed", unbilled: "day of the visit" };

/** One line of the page: its number, and what an owner asks next about it. */
export function line(o: Owner, kind: Exclude<Kind, "money">, month: string): { title: string; big: string; sub: string; none: boolean } {
  const gs = of(o, kind, month), t = sum(gs), count = (f: (g: Group) => boolean) => sum(gs.filter(f)).n, old = count((g) => (g.age ?? 0) >= 2), none = !t.n;
  const late = old ? ` · ${old.toLocaleString("en-US")} ${kind === "owed" ? "for longer than 60 days" : "from more than 60 days ago"}` : "";      // the age of a claim is that of its visit: nobody says how long the insurer has had it
  const say = (title: string, big: string, sub: string) => ({ title, big, sub, none });
  if (kind === "refused") {
    const all = o.of.answered[month] ?? 0, still = count((g) => g.since === "Still refused" || g.since === "Being corrected");
    return say("Refused by insurers", none ? "None" : money(t.amount), all ? `${t.n.toLocaleString("en-US")} of ${some(all, "answer")}${still ? ` · ${still.toLocaleString("en-US")} still open` : ""}` : "No insurer has answered in this month.");
  }
  if (kind === "visits") { const first = count((g) => g.why === "First visit here"); return say("Visits", t.n.toLocaleString("en-US"), none ? "Nobody was seen in this month." : first ? `${some(first, "patient")} here for the first time` : "Nobody was here for the first time"); }
  if (kind === "missed") { const all = o.of.booked[month] ?? 0, lost = count((g) => g.why === "Not booked again"); return say("Did not come", t.n.toLocaleString("en-US"), all ? `of ${all.toLocaleString("en-US")} booked${none ? "" : lost ? ` · ${lost.toLocaleString("en-US")} not booked again` : " · all booked or seen again"}` : "Nobody was booked in this month."); }
  if (kind === "waiting") return say("Waiting for insurers", money(t.amount), none ? "No claim is waiting for its answer." : some(t.n, "claim") + late);
  if (kind === "owed") return say("Owed by patients", money(t.amount), none ? "Nobody owes anything." : some(t.n, "patient") + late);
  const open = count((g) => g.why === "Visit not signed"), claims = t.n - open;
  return say("Billing not finished", t.n.toLocaleString("en-US"), none ? "Every visit is signed, and no claim is stuck." : [open && `${some(open, "visit")} not signed`, claims && `${some(claims, "claim")} not sent, refused or being corrected`].filter(Boolean).join(" · ") + late);
}
