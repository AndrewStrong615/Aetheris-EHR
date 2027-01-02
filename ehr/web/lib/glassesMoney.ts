// What a pair of glasses costs (backend/app/glasses_money.py), while somebody types and for the public demo. Pure, in whole cents. The server works every price out again and stores only its own.
// backend/tests/glasses_money_cases.json holds both to the same answers (e2e/glasses_money_unit.mjs): change it first.
export type Line = [key: string, name: string, amount: string, byHand: boolean];
export type Price = { lines: Line[]; discount: string; why: string | null; rate: string; tax: string; plan: string | null; plan_pays: string; pays: string };
export type Ask = { typed?: Record<string, string | number>; items?: [string, string | number][]; discount?: string | number; why?: string | null; plan?: string | null; plan_pays?: string | number };
/** {"distance": "120.00", ..., "tax": "8.25"}: what the clinic has entered. What is missing is never 0. */
export type PriceList = Record<string, string | number>;

export const NAMES: Record<string, string> = { distance: "Distance lenses", reading: "Reading lenses", bifocal: "Bifocal lenses", progressive: "Progressive lenses", polycarbonate: "Polycarbonate", trivex: "Trivex", "high index": "High index",
  "anti-reflective": "Anti-reflective coating", "light-adaptive": "Light-adaptive", tinted: "Tint", polarized: "Polarized" };
const ADDED = ["anti-reflective", "light-adaptive", "tinted", "polarized"];
export const cents = (x: string | number) => Math.round(Number(x) * 100), money = (c: number) => (c / 100).toFixed(2);

/** The lines of this pair's bill. `frame`: one of ours, by name. */
export const parts = (use: string, material: string, extras: string[], frame: string | null): [string, string][] =>
  [...(frame ? [["frame", `Frame: ${frame}`]] : []), [use, NAMES[use]], ...(material !== "plastic" ? [[material, NAMES[material]]] : []), ...ADDED.filter((x) => extras.includes(x)).map((x) => [x, NAMES[x]])] as [string, string][];

export function price(of: [string, string][], listed: PriceList, was: Pick<Price, "lines" | "rate"> | null, ask: Ask): Price | { missing: string[] } | { error: string } {
  const agreed: PriceList = Object.fromEntries((was?.lines ?? []).filter((l) => !l[3]).map((l) => [l[0], l[2]])), byUs: PriceList = Object.fromEntries((was?.lines ?? []).filter((l) => l[3] && l[0] !== "item").map((l) => [l[0], l[2]])), rate = Number((was ? was.rate : listed.tax) || 0), lines: Line[] = [], missing: string[] = [];
  for (const [key, name] of of) { const ours = key in byUs, a = ours ? ask.typed?.[key] ?? byUs[key] : agreed[key] ?? listed[key] ?? ask.typed?.[key]; if (a == null) missing.push(name); else lines.push([key, name, money(cents(a)), ours || !(key in agreed) && !(key in listed)]); }
  if (missing.length) return { missing };
  for (const [what, a] of ask.items ?? []) lines.push(["item", what, money(cents(a)), true]);
  const full = lines.reduce((n, l) => n + cents(l[2]), 0), less = cents(ask.discount || 0), plan = cents(ask.plan_pays || 0);
  if (less > full) return { error: "the discount is larger than the price" };
  if (less && !ask.why) return { error: "say why there is a discount" };
  const tax = Math.floor(((full - less) * Math.round(rate * 1000) * 2 + 100_000) / 200_000);      // half a cent goes up
  if (plan > full - less + tax) return { error: "the vision plan pays more than the glasses cost" };
  if (plan && !ask.plan) return { error: "which vision plan?" };
  return { lines, discount: money(less), why: less ? ask.why! : null, rate: String(rate), tax: money(tax), plan: plan ? ask.plan! : null, plan_pays: money(plan), pays: money(full - less + tax - plan) };
}
