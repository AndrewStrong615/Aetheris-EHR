"use client";
// Where the reading model runs (reader.ts says what it may do). Two places, the same check of its answer behind both:
//   "device"  in this browser (reader.worker.ts): the public demo, after one press, because it is a download of about 123 MB; nothing that is said leaves the device.
//   "server"  a server of the clinic, or one it rents for itself (backend/app/reader.py, docs/ASSISTANT_SERVER.md). The browser asks our own API only, and the API asks that server. Off until an administrator sets its address.
// Without a model everything is as it was: words that are not understood are said to be not understood.
import { useSyncExternalStore } from "react";
import { api, DEMO, role } from "@/lib/api";
import { readerModelMB } from "./readerModel";
import { checked, readable, type Reading } from "./reader";
import { talk } from "./talk";
import * as thread from "./thread";
import { ASSISTANT_ENABLED } from "@/lib/encounter/flag";

type State = { /** off: nobody has asked for it. none: this clinic has no server for it */ is: "off" | "loading" | "ready" | "failed" | "none"; progress: number; /** words that were not understood while it was off: the offer stands beside them */ missed: string; /** how the last words were read */ as: { said: string; say: string } | null; /** "Did you mean ...?": waits for a yes */ offer: { said: string; say: string; go: () => void } | null };
const DEVICE = (process.env.NEXT_PUBLIC_READER || (DEMO ? "device" : "server")) === "device", KEY = "aetheris.reader";
const START: State = { is: "off", progress: 0, missed: "", as: null, offer: null };
let now = START, worker: Worker | null = null, n = 0; const seen = new Set<() => void>(), waits = new Map<number, (line: string | null) => void>();
const set = (x: Partial<State>) => { now = { ...now, ...x }; seen.forEach((f) => f()); };
const chosen = () => { try { return localStorage.getItem(KEY) === "1"; } catch { return false; } };
const choose = (on: boolean) => { try { if (on) localStorage.setItem(KEY, "1"); else localStorage.removeItem(KEY); } catch { /* this page only */ } };

function begin(): Worker {
  if (worker) return worker;
  set({ is: "loading", progress: 0 }); const w = new Worker(new URL("./reader.worker.ts", import.meta.url), { type: "module" }); worker = w;
  const fail = () => { waits.forEach((f) => f(null)); waits.clear(); w.terminate(); if (worker === w) worker = null; set({ is: "failed" }); };
  w.onerror = fail;
  w.onmessage = ({ data }) => { if (data.type === "loading") { if (now.is === "loading") set({ progress: data.progress }); } else if (data.type === "ready") set({ is: "ready", progress: 100 }); else if (data.type === "line") { waits.get(data.id)?.(data.line); waits.delete(data.id); } else fail(); };
  w.postMessage({ id: 0 }); return w;
}
/** The press on "Understand free wording". It stays switched on for this browser. */
export const turnOn = () => { choose(true); set({ missed: "" }); begin(); };
export const turnOff = () => { choose(false); waits.forEach((f) => f(null)); waits.clear(); worker?.terminate(); worker = null; set(START); };
/** Is there a model to ask? On this device it is loaded when it is needed for the first time on a page (from the browser's own store: a second or two). */
export const reads = () => ASSISTANT_ENABLED && (DEVICE ? now.is !== "failed" && chosen() : now.is !== "none");
export const missed = (words: string) => { if (DEVICE && ASSISTANT_ENABLED && !chosen() && now.missed !== words) set({ missed: words }); };
export const readAs = (as: State["as"]) => { if (now.as !== as || now.missed || now.offer) set({ as, missed: "", offer: null }); };
/** Something would come of these words: the person reads them in our wording first. go: what a yes does (the usual card, with its own button). */
export const offer = (said: string, say: string, go: () => void) => { set({ as: null, missed: "", offer: { said, say, go } }); thread.came(`Did you mean: “${say}”?`); };
export const settle = (yes: boolean) => { const o = now.offer; if (!o) return; readAs(yes ? { said: o.said, say: o.say } : null); if (yes) o.go(); else thread.came("Nothing was done. Please say it in other words."); };
/** "Yes" and "no", typed or said, while that question is open. "Yes, book it" beside an offer to cancel is no yes. */
export const replied = (words: string): boolean => {
  if (!now.offer) return false; const t = talk(words, { today: "2000-01-01" }); if (t?.do !== "yes" && t?.do !== "no") return false;
  if (t.do === "yes" && t.verb && !["it", "do"].includes(t.verb) && !now.offer.say.toLowerCase().includes(t.verb)) return false;
  settle(t.do === "yes"); return true; };

/** What the words mean in our own wording, or null: not understood, no model, or it took too long. Never throws. */
export async function reading(said: string, o: { today: string; visit?: boolean }): Promise<Reading | null> {
  if (!reads() || !readable(said)) return null;
  const line = DEVICE ? await new Promise<string | null>((ok) => {
    const id = ++n, w = begin(); const end = setTimeout(() => { waits.delete(id); ok(null); }, now.is === "ready" ? 12000 : 180000); waits.set(id, (l) => { clearTimeout(end); ok(l); }); w.postMessage({ id, words: said });
  }) : await api<{ line: string }>("/assistant/read", { body: { words: said }, once: true }).then((x) => { if (now.is !== "ready") set({ is: "ready" }); return x.line; }, (e: any) => { if ([403, 404].includes(e?.status)) set({ is: "none" }); return null; });
  return line ? checked(said, line, { ...o, role: role() ?? undefined }) : null;
}
export const useReader = () => ({ ...useSyncExternalStore((f) => { seen.add(f); return () => { seen.delete(f); }; }, () => now, () => START), device: DEVICE, mb: readerModelMB, chosen: DEVICE && typeof window !== "undefined" && chosen() });
