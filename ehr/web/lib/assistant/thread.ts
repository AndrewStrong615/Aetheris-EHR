"use client";
// The conversation with the assistant: what was said, what came of it, and what it was about, so that the next sentence can build on it ("and Otto?", "make it Friday", "undo that") on the next
// page, too. It lives in this tab only, for the person who is signed in, and is gone at sign-out, after two hours, and with "clear the conversation". Nothing of it is a record: an answer in it is what was true at the time that stands beside it, and it is asked anew with one press.
import { useSyncExternalStore } from "react";
import { claim, link } from "@/lib/api";
import type { Cmd } from "./commands";
import type { Here } from "./here";
import type { Source } from "./live";

/** Something that was stored and can be taken back. */
export type Did = { what: "allergies" | "medications" | "problems"; id: string; label: string; p: Here } | { what: "tasks"; id: string; label: string; p: Here | null; /** whose list it stands on: only they can take it off */ role: string; title: string } | { what: "cancelled"; label: string; p: Here; /** to book it again */ slot: { day: string; time: string; reason: string } };
export type Turn = { id: number; at: number; you: string; it: string; /** whose record the answer came from: their names, and their numbers. It never stands open on another patient's page */ who?: string; pids?: string[]; /** Claude answered, and from where: the numbers in the text, "[[1]]" */ live?: boolean; sources?: Source[] };
/** What the last words were about. page: where they were said. */
export type Last = { at: number; page: string; p?: Here | null; cmd?: Cmd; /** a question about a record, without the name */ q?: string; /** the booking that was made or moved with the form: "no, Friday" moves that very one */ booked?: string; /** Claude answered it (live.ts) */ live?: boolean };
type Talked = { by: string | null; turns: Turn[]; last: Last | null; /** what was stored last */ did?: { at: number; all: Did[] }; /** the last chart that was on the screen */ saw?: { at: number; p: Here }; /** pages in the order they were seen, for "go back" */ trail: string[]; /** up to this turn the conversation was closed by hand */ shut?: number };
const KEY = "aetheris.talk", KEEP = 30, HOURS = 2 * 3600e3, RECENT = 10 * 60e3, NONE: Talked = { by: null, turns: [], last: null, trail: [] };
let now: Talked | null = null;
const seen = new Set<() => void>();
function read(): Talked {
  if (typeof window === "undefined") return NONE;
  const me = claim("sub");
  if (!now) try { now = JSON.parse(sessionStorage.getItem(KEY) ?? "null"); } catch { now = null; }
  if (!now || now.by !== me) now = { by: me, turns: [], last: null, trail: [] };
  if (now.turns.length && Date.now() - now.turns[0].at > HOURS) now = { ...now, turns: now.turns.filter((t) => Date.now() - t.at <= HOURS) };
  return now;
}
function write(x: Partial<Talked>) { now = { ...read(), ...x }; try { sessionStorage.setItem(KEY, JSON.stringify(now)); } catch { /* it still works on this page */ } seen.forEach((f) => f()); }
const watch = (f: () => void) => { seen.add(f); return () => { seen.delete(f); }; };
export const useThread = () => useSyncExternalStore(watch, () => read().turns, () => NONE.turns);

/** The page without the folder the demo stands in, as `go` wants it. */
export const page = () => location.pathname.slice(link("/").length - 1).replace(/\/$/, "") + location.search;
/** Somebody said or typed this. */
export function said(you: string) { const t = read().turns; write({ turns: [...t, { id: (t.at(-1)?.id ?? 0) + 1, at: Date.now(), you: you.slice(0, 400), it: "" }].slice(-KEEP) }); }
/** What came of it. A later word about the same sentence takes the place of the earlier one ("Add ...?" becomes "Added ..."). whose: the patients it speaks of. turn: another sentence than the last one. */
export function came(it: string, whose: readonly (Named | null | undefined)[] = [], x: { live?: boolean; sources?: Source[]; turn?: number } = {}) {
  const t = read().turns, i = x.turn === undefined ? t.length - 1 : t.findIndex((y) => y.id === x.turn), old = t[i]; if (!old || !it) return;
  const all = whose.filter((p, k, a): p is Named => !!p && a.findIndex((y) => y?.patient_id === p.patient_id) === k), pids = all.map((p) => p.patient_id); if (old.it === it && pids.join() === (old.pids ?? []).join()) return;
  const { who: _, pids: __, sources: ___, ...rest } = old; write({ turns: t.map((y, k) => (k !== i ? y : { ...rest, it: x.live && it.length > 20000 ? `${it.slice(0, 20000)} … (longer than this page keeps: ask for the rest)` : it.slice(0, x.live ? 20000 : 600), ...(all.length && { who: all.map((p) => `${p.first_name} ${p.last_name}`).join(", "), pids }), ...(x.live && { live: true, sources: x.sources }) })) });
}
type Named = { patient_id: string; first_name: string; last_name: string };
/** The turn these words stand in already, else a new one. The visit's own assistant answers in its own time, also when something else was said meanwhile. */
export function turnOf(words: string): number {
  const flat = (s: string) => s.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim(), w = flat(words), x = w && read().turns.slice(-3).reverse().find((t) => !t.live && Date.now() - t.at < 60e3 && (flat(t.you) === w || flat(t.you).includes(w)));
  if (!x) said(words); return x ? x.id : read().turns.at(-1)!.id;
}
/** These words were for somebody else after all (dictation): they are no part of the conversation. */
export function unsay() { const t = read().turns; if (t.length && !t.at(-1)!.it) write({ turns: t.slice(0, -1) }); }
export const useShut = () => useSyncExternalStore(watch, () => read().shut ?? 0, () => 0);
export const shut = () => write({ shut: read().turns.at(-1)?.id ?? 0 });
export const all = () => read().turns;
export const forget = () => write({ turns: [], last: null, shut: 0, did: undefined, saw: undefined });
/** The words before these, if they were said just now. */
export const last = (): Last | null => { const l = read().last; return l && Date.now() - l.at < RECENT ? l : null; };
export const about = (x: Omit<Last, "at" | "page">) => write({ last: { ...x, at: Date.now(), page: page() } });
/** What was stored just now and can be taken back. It stays that while other things are asked and opened. */
export const did = (d: Did[]) => write({ did: { at: Date.now(), all: d } });
export const undoable = (): { at: number; all: Did[] } | null => { const d = read().did; return d?.all.length && Date.now() - d.at < RECENT ? d : null; };
/** The booking form was used for the patient it was filled in for: what follows is about that booking as it stands now, not about the words it began with. */
export function booked(patient_id: string, id: string, day: string, time: string) { const l = last(); if (l?.p?.patient_id === patient_id && (l.cmd?.do === "book" || l.cmd?.do === "move")) write({ last: { ...l, at: Date.now(), booked: id, cmd: { do: "move", who: "", day, time } } }); }
/** This patient's chart or visit is on the screen. */
export const saw = (p: Here) => write({ saw: { at: Date.now(), p } });
export const seenLast = () => { const s = read().saw; return s && Date.now() - s.at < RECENT ? s : null; };

/** Every page says that it was opened. A page that was only loaded again is no step. */
export function step() { const t = read().trail, at = page(); if (t.at(-1) !== at) write({ trail: [...t, at].slice(-20) }); }
/** The page before this one, and forgets this one: "go back" said twice goes two pages back. */
export function before(): string | null { const t = read().trail.filter((x, i, all) => x !== all[i - 1]), to = t.at(-2); if (!to) return null; write({ trail: t.slice(0, -2) }); return to; }
