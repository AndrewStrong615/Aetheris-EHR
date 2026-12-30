"use client";
// The conversation with Claude in the public demo (live.ts says what it may do and why it is nowhere else). The key, the conversation and its cost live in this tab only and are gone at sign-out;
// the key goes to api.anthropic.com and nowhere else.
// Every page of the EHR is loaded anew, so a tool that opens a page ends this script in the middle of an answer: what was said so far, and the call that is under way, are kept first,
// and the next page answers that call ("the page is open now") and goes on.
// What Claude was told is never changed afterwards, only added to: its own thinking is part of it and counts only while everything before it stays as it was.
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import type Anthropic from "@anthropic-ai/sdk";
import { api, claim, errText, type Role } from "@/lib/api";
import { askChart } from "@/lib/encounter/adapter";
import type { Patient } from "@/lib/people";
import type { Here } from "./here";
import { check, compact, costOf, DOING, LIVE, MODELS, SYSTEM, tokensIn, toCmd, TOOLS, whyNot } from "./live";
import * as thread from "./thread";
import { find, LEAVING, type Commands } from "./useCommands";

type Msg = Anthropic.MessageParam; type Result = Anthropic.ToolResultBlockParam;
type Kept = { by: string | null; key: string; model: string; cost: number; messages: Msg[]; /** the last turn of the conversation Claude knows of */ told: number;
  /** whose records this answer has read */ of?: Patient[]; running?: { at: number; turn: number }; /** the page is being left for this call */ pending?: { at: number; id: string; name: string; results: Result[]; /** its words of this answer so far */ said: string } };
const KEY = "aetheris.live", ROUNDS = 10, LONG = 150000;
const none = (): Kept => ({ by: claim("sub"), key: "", model: MODELS[0].id, cost: 0, messages: [], told: 0 });
let now: Kept | null = null; const seen = new Set<() => void>();
function read(): Kept {
  if (typeof window === "undefined") return none();
  if (!now) try { now = JSON.parse(sessionStorage.getItem(KEY) ?? "null"); } catch { now = null; }
  if (!now || now.by !== claim("sub")) now = none();
  return now;
}
function write(x: Partial<Kept>) {
  now = { ...read(), ...x };
  try { sessionStorage.setItem(KEY, JSON.stringify(now)); } catch { now = { ...now, messages: [], told: 0, pending: undefined }; try { sessionStorage.setItem(KEY, JSON.stringify(now)); } catch { /* this page only */ } }      // full: the conversation begins anew, the key stays
  seen.forEach((f) => f());
}
const EMPTY = none(), watch = (f: () => void) => { seen.add(f); return () => { seen.delete(f); }; };
/** An answer that is still coming ends first: it runs with the key and the model it began with, and its half would stand in the new conversation. */
const halts = () => dispatchEvent(new Event("aetheris:halt"));
export const setKey = (key: string, model: string) => { halts(); const old = read(); write({ key: key.trim(), model, ...(old.model !== model && { messages: [], told: 0 }) }); };      // another model cannot read what this one thought
export const dropKey = () => { halts(); write({ key: "", messages: [], told: 0, running: undefined, pending: undefined }); };

/** A key stands in this tab: the demo's banner says where the questions go. */
export const useTalking = () => LIVE && !!useSyncExternalStore(watch, read, () => EMPTY).key;

/** Every call has its answer, or the next question is refused: what was stopped says so. */
const closed = (messages: Msg[], results: Result[] = [], why = "Stopped by the user before this was done."): Msg[] => {
  const last = messages.at(-1); if (last?.role !== "assistant" || !Array.isArray(last.content)) return messages;
  const open = last.content.filter((b): b is Anthropic.ToolUseBlockParam => b.type === "tool_use"); if (!open.length) return messages;
  return [...messages, { role: "user", content: open.map((b) => results.find((r) => r.tool_use_id === b.id) ?? { type: "tool_result", tool_use_id: b.id, content: why, is_error: true }) }];
};
const pageText = () => {
  const main = document.querySelector<HTMLElement>("main"); if (!main) return "The page is empty.";
  const fields = [...main.querySelectorAll<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>("input:not([type=password]), textarea, select")].filter((e) => e.value && e.type !== "hidden" && !["checkbox", "radio"].includes((e as HTMLInputElement).type) && !e.closest(".askbox")).map((e) => `${e.getAttribute("aria-label") ?? e.labels?.[0]?.textContent?.trim() ?? "field"}: ${e.value}`);
  return compact(main.innerText.replace(/\n{2,}/g, "\n").slice(0, 20000), 24000) + (fields.length ? `\nTyped into the fields:\n${fields.join("\n").slice(0, 12000)}` : "");
};
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

export type Live = ReturnType<typeof useLive>;
export function useLive(o: { me: Role | null; here: Here | null; cmd: Commands; /** an open visit: one instruction for its note; what the page says to it */ visit?: { open: boolean; note: boolean; tell: (words: string) => string } }) {
  const kept = useSyncExternalStore(watch, read, () => EMPTY), [say, setSay] = useState<{ text: string; doing: string } | null>(null), at = useRef(o); at.current = o;
  const run = useRef(0), stream = useRef<{ abort: () => void } | null>(null), who = useRef<Patient | null>(null), sayNow = useRef(say); sayNow.current = say;
  const on = LIVE && !!kept.key;

  /** What Claude has to know about the screen. It stands in front of the words, in the same message, so that nothing said before is changed. */
  const context = () => {
    const { me, here, visit } = at.current, day = new Date(), turns = thread.all().filter((t) => t.id > read().told && !t.live).slice(0, -1).slice(-8);
    return [`Page: ${document.title.replace(/ · .*$/, "")} (${thread.page()}). Now: ${day.toLocaleDateString("en-US", { weekday: "long", year: "numeric", month: "long", day: "numeric" })} (${day.toLocaleDateString("en-CA")}), ${day.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })}. The person is signed in as: ${me}.`,
      here ? `Patient on the screen: ${here.first_name} ${here.last_name}, born ${here.dob?.slice(0, 10) ?? "?"}, patient_id ${here.patient_id}.` : "No patient is open on the screen.",
      visit ? visit.open ? `A visit of this patient is open and not signed; ${visit.note ? "its note is made" : "there is no note yet"}.` : "This visit is signed." : "",
      ...(turns.length ? ["Since your last answer the assistant's own commands did this:", ...turns.map((t) => `- “${t.you}” → ${t.it.slice(0, 200) || "(shown on the page)"}`)] : [])].filter(Boolean).join("\n");
  };

  const patient = async (id: unknown): Promise<Patient> => { const x = await api<any>(`/patients/${encodeURIComponent(String(id))}`); who.current = { patient_id: x.patient_id, first_name: x.first_name, last_name: x.last_name, dob: x.dob, phone: x.phone } as Patient; write({ of: [...(read().of ?? []).filter((y) => y.patient_id !== x.patient_id), who.current] }); return who.current; };
  /** One tool. LEAVING: another page is being opened. */
  const use = async (name: string, i: Record<string, unknown>): Promise<{ text: string; bad?: boolean }> => {
    const wrong = check(name, i); if (wrong) return { text: wrong, bad: true };
    const { me, cmd, visit } = at.current;
    try {
      if (name === "find_patient") { const { rows } = await find(String(i.query)); return { text: rows.length ? JSON.stringify(rows.slice(0, 12).map((p) => ({ patient_id: p.patient_id, name: `${p.first_name} ${p.last_name}`, born: p.dob?.slice(0, 10), phone: p.phone, ...(p.loose && { note: "not exactly what was asked for" }) }))) : "No patient fits." }; }
      if (name === "read_chart") { const p = await patient(i.patient_id); return { text: compact(me === "provider" ? await askChart(p.patient_id) : await api(`/patients/${p.patient_id}`)) }; }
      if (name === "read_list") { const day = String(i.day || new Date().toLocaleDateString("en-CA")); return { text: compact(await api({ today: "/encounters", schedule: `/appointments?day=${day}`, tasks: "/tasks", claims: "/claims", balances: "/balances" }[i.list as "today"])) }; }
      if (name === "read_page") return { text: pageText() };
      if (name === "tell_visit") return visit?.open ? { text: visit.tell(String(i.words)) } : { text: "No visit is open on the screen. Open the patient's visit first.", bad: true };
      const p = i.patient_id ? await patient(i.patient_id) : name === "go_to_part" ? (at.current.here as Patient | null) : null;
      if (name === "go_to_part") return { text: await cmd.goPart(String(i.part), p) };
      return { text: await cmd.carry(toCmd(name, i)!, p) };
    } catch (x: any) { return { text: x?.status === 403 ? "This user's role may not see that." : x?.status === 404 ? "Not found, or not in this demo." : errText(x), bad: true }; }
  };

  /** Everybody whose record was read for this answer, else the patient on the screen. */
  const whose = () => { const of = read().of ?? []; return of.length ? of : [at.current.here]; };
  const end = (it: string, live = true) => { thread.came(it, whose(), { live }); write({ running: undefined, pending: undefined, told: thread.all().at(-1)?.id ?? 0 }); setSay(null); stream.current = null; if (live) thread.about({ p: who.current ?? at.current.here, live: true }); };
  /** Asks, does what is asked for, and asks again until there is an answer. */
  const go = useCallback(async (mine: number, said = "") => {
    try {
      const { default: Claude } = await (process.env.NEXT_PUBLIC_DEMO === "1" ? import("@anthropic-ai/sdk") : Promise.reject(new Error("only in the demo")));
      const claude = new Claude({ apiKey: read().key, dangerouslyAllowBrowser: true });      // the key is the visitor's own, typed here by them
      for (let round = 0; round < ROUNDS; round++) {
        const model = read().model; setSay({ text: said, doing: said ? "" : "Thinking…" });
        const s = claude.messages.stream({ model, max_tokens: 8000, system: SYSTEM, tools: TOOLS as Anthropic.Tool[], messages: read().messages, cache_control: { type: "ephemeral" }, output_config: { effort: "low" } });
        stream.current = s; const before = said; let part = "";
        s.on("text", (d) => { if (mine !== run.current) return; part += d; setSay({ text: [before, part].filter(Boolean).join("\n\n"), doing: "" }); });
        const r = await s.finalMessage(); if (mine !== run.current) return;
        write({ cost: read().cost + costOf(model, r.usage) });
        if (r.stop_reason === "refusal") { write({ messages: [], told: 0 }); return end("Claude declined to answer that. Please ask in another way. The conversation with it begins anew."); }
        const words = r.content.flatMap((b) => (b.type === "text" ? [b.text.trim()] : [])).filter(Boolean).join("\n\n"); said = [before, words].filter(Boolean).join("\n\n");
        write({ messages: [...read().messages, { role: "assistant", content: r.content.length ? (r.content as Msg["content"]) : "(no answer)" }] });
        const calls = r.content.filter((b): b is Anthropic.ToolUseBlock => b.type === "tool_use");
        if (r.stop_reason !== "tool_use" || !calls.length) {
          write({ messages: closed(read().messages, [], "Not done: the answer was cut off.") });
          if (tokensIn(r.usage) > LONG) { write({ messages: [], told: 0 }); said += "\n\n(This conversation was very long. Claude begins a new one with your next words.)"; }
          return end(said ? said + (r.stop_reason === "max_tokens" ? " … (cut off: ask for the rest)" : "") : "Done.");
        }
        const results: Result[] = [];
        for (const c of calls) {
          setSay({ text: said, doing: DOING[c.name] ?? "Working…" });
          write({ pending: { at: Date.now(), id: c.id, name: c.name, results, said } }); if (said) thread.came(said, whose(), { live: true });      // should this page be left now, the next one knows
          let leaves = false; const off = () => { leaves = true; }; addEventListener("pagehide", off); addEventListener("beforeunload", off);
          let got = await use(c.name, c.input as Record<string, unknown>);
          if (got.text === LEAVING) { await wait(400); if (leaves) { await wait(20000); } got = { text: landed() }; }      // still here: it was a place on this page
          removeEventListener("pagehide", off); removeEventListener("beforeunload", off);
          if (mine !== run.current) return;
          results.push({ type: "tool_result", tool_use_id: c.id, content: got.text, ...(got.bad && { is_error: true }) });
        }
        write({ pending: undefined, messages: [...read().messages, { role: "user", content: results }] });
      }
      end([said, "I stopped here: that took too many steps. Please ask for one part of it."].filter(Boolean).join("\n\n"));
    } catch (x: any) {
      if (mine !== run.current) return;
      if (x?.status === 401) write({ key: "" }); write({ messages: closed(read().messages) }); end([said, whyNot(x)].filter(Boolean).join("\n\n"));
    }
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const landed = () => `Done. ${context().split("\n").slice(0, 3).join(" ")}`;

  /** The words are in the conversation already (thread.said). */
  const ask = (words: string) => {
    const mine = halt(); write({ messages: [...closed(read().messages), { role: "user", content: [{ type: "text", text: context() }, { type: "text", text: words }] }], of: [], running: { at: Date.now(), turn: thread.all().at(-1)?.id ?? 0 } }); who.current = null;
    void go(mine);
  };
  /** Ends what is under way and gives the next one its number. */
  const halt = () => { const { pending } = read(); stream.current?.abort(); stream.current = null; write({ messages: closed(read().messages, pending?.results), pending: undefined, running: undefined }); setSay(null); return ++run.current; };
  const stop = () => { if (!read().running) return; const text = sayNow.current?.text ?? ""; halt(); end([text, "(Stopped.)"].filter(Boolean).join(" ")); };

  const stops = useRef(stop); stops.current = stop;

  // the page Claude opened is there: its call gets its answer, and it goes on. Left in the middle of an answer by somebody's own press: that answer is over
  const begun = useRef(false);
  useEffect(() => {
    if (!on || begun.current || !o.me) return; begun.current = true; const { pending, running, messages } = read(); if (!running) return;
    if (!pending || Date.now() - pending.at > 60000) { write({ messages: closed(messages, pending?.results) }); end([thread.all().at(-1)?.live ? thread.all().at(-1)!.it : "", "(Not finished: the page was left.)"].filter(Boolean).join(" ")); return; }
    const mine = ++run.current; setSay({ text: pending.said, doing: "The page is open…" });
    void (async () => {
      for (let i = 0; i < 25 && !at.current.here && /\/(?:patient|visit|intake)\b/.test(location.pathname); i++) await wait(200);
      await wait(500); if (mine !== run.current) return;
      who.current = (at.current.here as Patient | null) ?? null;
      write({ pending: undefined, messages: closed(messages, [...pending.results, { type: "tool_result", tool_use_id: pending.id, content: landed() }], "Not done: another page was opened first. Do it now if it is still wanted.") });
      void go(mine, pending.said);
    })();
  }, [on, o.me]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const f = () => { halt(); write({ messages: [], told: 0 }); }; const end = () => stops.current(); addEventListener("aetheris:halt", end); addEventListener("aetheris:forget", f); return () => { removeEventListener("aetheris:halt", end); removeEventListener("aetheris:forget", f); run.current++; stream.current?.abort(); }; }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  return { on, /** for the settings, to keep it with another model */ key: () => read().key, say, busy: !!say, ask, stop, cost: kept.cost, model: kept.model };
}
