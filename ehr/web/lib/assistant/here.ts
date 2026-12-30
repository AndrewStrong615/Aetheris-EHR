"use client";
// Who the page is about, for the assistant's bar on top of it (components/assistant/AssistantBar.tsx): "add sulfa to her allergies" means this patient. A page says so once it
// has loaded somebody; it is gone with the page. Never taken from the address or from a list: only from what the page itself shows as its patient.
import { useEffect, useSyncExternalStore } from "react";
import { saw } from "./thread";

export type Here = { patient_id: string; first_name: string; last_name: string; dob?: string; phone?: string | null };
let now: Here | null = null;
const seen = new Set<() => void>(), tell = () => seen.forEach((f) => f());
const watch = (f: () => void) => { seen.add(f); return () => { seen.delete(f); }; };
export const useHere = () => useSyncExternalStore(watch, () => now, () => null);
/** Called by a page with the patient it shows, or null while there is none. */
export function usePatientHere(p: Here | null | undefined) {
  const { patient_id, first_name, last_name, dob, phone } = p ?? ({} as Partial<Here>);
  useEffect(() => {
    if (!patient_id) return;
    const mine: Here = { patient_id, first_name: first_name!, last_name: last_name!, dob, phone }; now = mine; tell(); saw(mine);
    return () => { if (now === mine) { now = null; tell(); } };
  }, [patient_id, first_name, last_name, dob, phone]);
}

/** Something was added to this patient's chart by the bar: the page below reads it again. */
const CHANGED = "aetheris:chart-changed";
export const chartChanged = (patient_id: string) => dispatchEvent(new CustomEvent(CHANGED, { detail: patient_id }));
export function useChartChanged(patient_id: string | undefined, load: () => unknown) {
  useEffect(() => {
    const f = (e: Event) => { if (patient_id && (e as CustomEvent).detail === patient_id) void load(); };
    addEventListener(CHANGED, f); return () => removeEventListener(CHANGED, f);
  });
}
