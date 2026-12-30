"use client";
// What the assistant hands to the next page: a form filled in ("Book Maria Garcia tomorrow at 3"), or a question to ask there. Never in the address: servers and the
// browser's history keep addresses, and names do not belong there. It is read once, by the page it was meant for, within a minute, by the person who asked.
import { claim, go } from "@/lib/api";
import { askLeave } from "@/lib/keys";
import type { Patient } from "@/lib/people";

export type Handover =
  | { to: "book"; p: Patient; day?: string; time?: string; reason?: string; doctor?: string }
  | { to: "move"; a: any; day?: string; time?: string }
  | { to: "day"; day: string }
  | { to: "register"; text: string }
  | { to: "call"; patient_id: string; said: string }
  | { to: "ask"; patient_id: string; words: string };
const KEY = "aetheris.handover", GOOD = 60000;

/** Goes to the page, unless something unsaved holds the person here: then nothing is left lying around. */
export function leaveWith(path: string, x?: Handover) {
  if (!askLeave()) return false;
  try { sessionStorage.removeItem(KEY); if (x) sessionStorage.setItem(KEY, JSON.stringify({ x, by: claim("sub"), at: Date.now() })); } catch { /* the page opens with an empty form */ }
  go(path); return true;
}
/** Read once. Another page's stays for a moment (a redirect may lie between), but never longer than a minute. */
export function handed<K extends Handover["to"]>(to: K, mine: (x: Extract<Handover, { to: K }>) => boolean = () => true): Extract<Handover, { to: K }> | null {
  try {
    const raw = sessionStorage.getItem(KEY); if (!raw) return null;
    const { x, by, at } = JSON.parse(raw), good = by === claim("sub") && Date.now() - at < GOOD;
    if (good && (x.to !== to || !mine(x))) return null;
    sessionStorage.removeItem(KEY); return good ? x : null;
  } catch { return null; }
}
