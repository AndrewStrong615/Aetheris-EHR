// The glasses shop (backend/app/glasses_shop.py): what a pair of glasses looks like to the page, and its words. Pure.
import type { Price, PriceList } from "./glassesMoney";
export type Use = "distance" | "reading" | "bifocal" | "progressive";
export type PairState = "lab" | "came" | "told" | "picked" | "cancelled";
export type Step = { n: number; kind: string; due: string | null; reason: string | null; facts: any; done_at: string; by: string | null };
export type Pair = {
  order_id: string; number: number; encounter_id: string; rx_id: string; patient_id: string; first_name: string; last_name: string; dob: string | null; phone: string | null; language?: string | null; needs_interpreter?: boolean | null;
  doctor: string | null; date_of_service: string; expires_on: string; use: Use; material: string; extras: string[]; pd_od: number; pd_os: number; height_od: number | null; height_os: number | null; frame_id: string | null; own_frame: string | null; frame: string; note: string | null;
  state: PairState; due: string; since: string; frame_back: boolean; ordered_at: string; instead_of: string | null; instead_of_number: number | null; /** made in its place, and not cancelled */ replaced_by: number | null; can_go_back: boolean;
  od: string; os: string; /** what the lens itself is to hold */ right: string; left: string; cells: string[][]; steps: Step[]; came: any;
  kept: Record<string, { reason: string; by: string | null; on: string }>; /** holds: this order carries the bill. left: still to pay, less than 0 = to give back, null = no price yet */ money: { holds: boolean; price: Price | null; paid: number | null; due: number | null; left: number | null; payments: { payment_id: string; kind: "payment" | "refund"; amount: string; method: string; day: string; by: string | null }[] }; over: "cancelled" | "returned" | null;
  changed: { what: string; says: string; mark: string; firm: boolean } | null; /** about: what "kept" answers */ todo: { what: "changed" | "apart" | "late" | "tell" | "waiting" | "give" | "owes"; says: string; hot: boolean; about: string | null } | null };
export type Frame = { frame_id: string; brand: string; model: string; colour: string; size: string; barcode: string | null; price: number | null; left: number; used: number; name: string };
export type Rx = { encounter_id: string; rx_id: string; on: string; until: string; why: string | null; od: string | null; os: string | null; uses: Use[] };
export type OfPatient = { on: boolean; first_name: string; last_name: string; dob: string | null; age: number | null; mixed: boolean; prices: PriceList; rx: Rx | null; orders: Pair[] };

export const USE: Record<Use, string> = { distance: "Distance", reading: "Reading", bifocal: "Bifocal", progressive: "Progressive" };
export const MATERIAL: Record<string, string> = { plastic: "Plastic", polycarbonate: "Polycarbonate", trivex: "Trivex", "high index": "High index" };
export const EXTRAS = ["anti-reflective", "light-adaptive", "tinted", "polarized"];
export const STATE: Record<PairState, string> = { lab: "At the lab", came: "Ready", told: "Patient told", picked: "Picked up", cancelled: "Cancelled" };
/** The newest step on the screen: a press on an old one does nothing. */
export const at = (o: Pair) => o.steps[o.steps.length - 1].n;
/** Somebody has looked at the change of the prescription and decided. */
export const settled = (o: Pair) => !o.changed || !!o.kept[o.changed.mark];
/** May these be handed over, or made once more? Not while the prescription is withdrawn, corrected or in doubt. Worn ones are over once the patient knows. */
export const stopped = (o: Pair) => (o.state === "picked" || o.state === "cancelled" ? !!o.todo?.hot : !!o.changed && (o.changed.firm || !settled(o)));
/** "Progressive, polycarbonate, anti-reflective" */
export const lensWords = (o: Pick<Pair, "use" | "material" | "extras">) => [USE[o.use], o.material, ...o.extras].join(", ");
export const SAID: Record<string, string> = { lab: "Ordered", later: "Expected later", came: "Came from the lab", again: "Sent back to be made again", told: "Patient told", picked: "Picked up", kept: "Looked at, and noted", cancelled: "Cancelled", returned: "Returned", price: "Price", back: "Last step taken back" };
/** Frames that fit what was typed or scanned: every word somewhere in the name, or the barcode. */
export const findFrames = (all: Frame[], text: string): Frame[] => {
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const code = all.filter((f) => f.barcode && f.barcode === text.trim());
  return code.length ? code : words.length ? all.filter((f) => words.every((w) => f.name.toLowerCase().includes(w))) : [];
};
