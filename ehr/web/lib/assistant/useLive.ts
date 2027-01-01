"use client";
// The conversation with Claude. The key, the instructions and the list of tools are on our own server (backend/app/converse.py); the words, what was looked up and the answer go through it to Anthropic, and only
// when the clinic turned that on. Claude's tools are carried out HERE, through the same routes as every page and with this person's own sign-in: it sees what they may see, and every look is in the access log.
// What is looked up is handed over in pieces with an address (live.ts), so each sentence of an answer can say where it comes from: this patient's record, a list, or a published article.
// Every page of the EHR is loaded anew, so a tool that opens a page ends this script in the middle of an answer: what was said so far, and the call that is under way, are kept first,
// and the next page answers that call ("the page is open now") and goes on. Kept in this tab only, for the person who is signed in, and gone at sign-out.
// What Claude was told is never changed afterwards, only added to: its own thinking is part of it and counts only while everything before it stays as it was.
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { api, claim, DEMO, errText, lineByLine, type Role } from "@/lib/api";
import { ASSISTANT_ENABLED } from "@/lib/encounter/flag";
import type { Patient } from "@/lib/people";
import type { Here } from "./here";
import { check, countPath, DOING, filler, finished, lines, listPath, piece, sourced, toCmd, type Block, type Got, type Msg, type Result, type Source } from "./live";
import * as thread from "./thread";
import { find, LEAVING, type Commands } from "./useCommands";

type Kept = { by: string | null; messages: Msg[]; /** the last turn of the conversation Claude knows of */ told: number; /** whose records this answer has read */ of?: Patient[]; /** everybody this conversation has read about: a source names its patient by number */ met?: Patient[]; /** when something was said last */ at?: number; running?: { at: number; turn: number };
  /** the page is being left for this call */ pending?: { at: number; id: string; name: string; results: Result[]; /** its words of this answer so far, and where they come from */ said: string; sources: Source[] } };
const KEY = "aetheris.live", ROUNDS = 12, LONG = 150000, OLD = 2 * 3600e3;
const none = (): Kept => ({ by: claim("sub"), messages: [], told: 0 });
let now: Kept | null = null; const seen = new Set<() => void>();
function read(): Kept {
  if (typeof window === "undefined") return none();
  if (!now) try { now = JSON.parse(sessionStorage.getItem(KEY) ?? "null"); } catch { now = null; }
  if (!now || now.by !== claim("sub")) now = none();
  return now;
}
function write(x: Partial<Kept>) {
  now = { ...read(), ...x };
  try { sessionStorage.setItem(KEY, JSON.stringify(now)); } catch { try { sessionStorage.removeItem(KEY); } catch { /* this page only */ } }      // full: it goes on here, and the next page begins anew
}

// ---- is there a conversation at all? Asked once per page load, by the server's own settings
let there: boolean | null = null, asking = false;
const hear = (f: () => void) => { seen.add(f); return () => { seen.delete(f); }; };
function look(me: Role | null) { if (there !== null || asking || !me || DEMO || !ASSISTANT_ENABLED) return; asking = true; api<{ claude: boolean }>("/assistant/about", { background: true }).then((x) => { there = x.claude; }, () => { there = false; }).finally(() => { asking = false; seen.forEach((f) => f()); }); }
export const useClaude = () => useSyncExternalStore(hear, () => !!there, () => false);

const STOPPED = new Error("stopped");
/** Every call has its answer, or the next question is refused: what was stopped says so. */
const closed = (messages: Msg[], results: Result[] = [], why = "Stopped by the user before this was done."): Msg[] => {
  const last = messages.at(-1); if (last?.role !== "assistant") return messages;
  const open = last.content.filter((b): b is Extract<Block, { type: "tool_use" }> => b.type === "tool_use"); if (!open.length) return messages;
  return [...messages, { role: "user", content: open.map((b) => results.find((r) => r.tool_use_id === b.id) ?? { type: "tool_result", tool_use_id: b.id, content: [{ type: "text", text: why }], is_error: true }) }];
};
const pageText = (): Got => {
  const main = document.querySelector<HTMLElement>("main"); if (!main) return { text: "The page is empty." };
  const fields = [...main.querySelectorAll<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>("input:not([type=password]), textarea, select")].filter((e) => e.value && e.type !== "hidden" && !["checkbox", "radio"].includes((e as HTMLInputElement).type) && !e.closest(".askbox, .asstbar, .askzone")).map((e) => `${e.getAttribute("aria-label") ?? e.labels?.[0]?.textContent?.trim() ?? "field"}: ${e.value}`);
  let said = main.innerText; for (const e of main.querySelectorAll<HTMLElement>(".askzone, .askdrop, .asksheet, .talk")) if (e.innerText) said = said.replace(e.innerText, "");      // its own conversation is no part of the page, and may be about somebody else
  const all = said.replace(/\n{2,}/g, "\n").trim(), cut = all.length > 24000;
  return { text: `${cut ? "The page is longer than this; the rest is missing. " : ""}The text of the page:\n${all.slice(0, 24000) || "(nothing)"}${fields.length ? `\nTyped into its fields:\n${fields.join("\n").slice(0, 12000)}` : ""}` };
};
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const today = () => new Date().toLocaleDateString("en-CA");

export type Live = ReturnType<typeof useLive>;
export function useLive(o: { me: Role | null; here: Here | null; cmd: Commands; /** an open visit: one instruction for its note; what the page says to it */ visit?: { open: boolean; note: boolean; tell: (words: string) => string } }) {
  const on = useClaude(), [say, setSay] = useState<{ text: string; sources: Source[]; doing: string } | null>(null), at = useRef(o); at.current = o;
  const run = useRef(0), line = useRef<AbortController | null>(null), who = useRef<Patient | null>(null), sayNow = useRef(say); sayNow.current = say;
  const [fresh, setFresh] = useState(0);      // the last turn that was answered on this page: it stays open here, whoever it is about
  useEffect(() => look(o.me), [o.me]);

  /** What Claude has to know about the screen. It stands in front of the words, in the same message, so that nothing said before is changed. */
  const context = () => {
    const { me, here, visit } = at.current, day = new Date(), turns = thread.all().filter((t) => t.id > read().told && !t.live).slice(0, -1).slice(-8);
    return [`Page: ${document.title.replace(/ · .*$/, "")} (${thread.page()}). Now: ${day.toLocaleDateString("en-US", { weekday: "long", year: "numeric", month: "long", day: "numeric" })} (${today()}), ${day.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })}. The person is signed in as: ${me}.`,
      here ? `Patient on the screen: ${here.first_name} ${here.last_name}, born ${here.dob?.slice(0, 10) ?? "?"}, patient_id ${here.patient_id}.` : "No patient is open on the screen.",
      visit ? visit.open ? `A visit of this patient is open and not signed; ${visit.note ? "its note is made" : "there is no note yet"}.` : "This visit is signed." : "",
      ...(turns.length ? ["Since your last answer the assistant's own commands did this:", ...turns.map((t) => `- “${t.you}” → ${t.it.slice(0, 200) || "(shown on the page)"}`)] : [])].filter(Boolean).join("\n");
  };

  /** over: this answer was stopped, or another question came: then nothing more is opened, prepared or noted down for it. */
  const met = (x: any, over: () => boolean) => { if (over()) throw STOPPED; who.current = { patient_id: x.patient_id, first_name: x.first_name, last_name: x.last_name, dob: x.dob, phone: x.phone } as Patient; const p = who.current, plus = (l: Patient[] = []) => [...l.filter((y) => y.patient_id !== p.patient_id), p]; write({ of: plus(read().of), met: plus(read().met).slice(-40) }); return p; };
  const patient = async (id: unknown, over: () => boolean): Promise<Patient> => met(await api<any>(`/patients/${encodeURIComponent(String(id))}`), over);
  const listed = (x: any, source: string, title: string): Got => { const { lines: all, left } = lines(x); return { text: `${title}: ${all.length} ${all.length === 1 ? "entry" : "entries"}${left ? `; ${left} more did not fit, say so if it may matter` : ""}.`, pieces: [piece(`list/${source}`, title, all)] }; };
  /** One tool. LEAVING: another page is being opened. */
  const use = async (name: string, i: Record<string, unknown>, over: () => boolean): Promise<Got> => {
    const wrong = check(name, i); if (wrong) return { text: wrong, bad: true };
    const { cmd, visit } = at.current;
    try {
      switch (name) {
        case "find_patient": { const { rows } = await find(String(i.query)); return { text: rows.length ? JSON.stringify(rows.slice(0, 12).map((p) => ({ patient_id: p.patient_id, name: `${p.first_name} ${p.last_name}`, born: p.dob?.slice(0, 10), phone: p.phone, ...(p.loose && { note: "not exactly what was asked for" }) }))) + (rows.length > 12 ? ` And ${rows.length - 12} more.` : "") : "No patient fits." }; }
        case "read_record": {
          const r = await api<any>(`/patients/${i.patient_id}/record`, { body: { words: String(i.words ?? "").slice(0, 200) } }), p = met(r.patient, over), name = `${p.first_name} ${p.last_name}, born ${p.dob?.slice(0, 10)}`;
          return { text: [`The record of ${name}.`, ...r.notes].join("\n"), pieces: r.sources.map((s: any) => piece(`chart/${p.patient_id}/${s.source}`, `${name}: ${s.title}`, s.lines)) };
        }
        case "search_references": {
          const r = await api<any>("/assistant/references", { body: { words: String(i.words).slice(0, 200) } });
          return r.passages.length ? { text: `Published literature, nothing about a patient.${r.unknown.length ? ` The library does not hold these words: ${r.unknown.join(", ")}.` : ""}`, pieces: r.passages.map((a: any) => piece(a.url, `${a.title} (${a.authors}, ${a.journal} ${a.year}, ${a.licence})`, [`${a.part ? `${a.part}: ` : ""}${a.text}`])) } : { text: "The library holds nothing about that. Say so; general knowledge is then without a source." };
        }
        case "my_day": { const day = String(i.day || today()); return listed(await api(`/get-ready?day=${day}`), "my_day", `Your patients on ${day}`); }
        case "read_list": { const l = String(i.list), day = String(i.day || today()); return listed(await api(listPath(l, day)), l, { visits_today: "Visits today", bookings: `Bookings on ${day}`, tasks: "Open tasks", calls: "Phone calls", unread_scans: "Scans not read yet", unsigned_visits: "Visits not signed", return_visits: "Return visits to book", claims: "Unpaid claims", balances: "Balances" }[l]!); }
        case "count_patients": return listed(await api(countPath(i)), "count_patients", "Patients of the clinic who fit");
        case "read_page": if (at.current.here) met(at.current.here, over); return pageText();
        case "tell_visit": return visit?.open ? { text: visit.tell(String(i.words)) } : { text: "No visit is open on the screen. Open the patient's visit first.", bad: true };
      }
      const p = i.patient_id ? await patient(i.patient_id, over) : name === "go_to_part" ? (at.current.here as Patient | null) : null; if (over()) throw STOPPED;
      return { text: name === "go_to_part" ? await cmd.goPart(String(i.part), p) : await cmd.carry(toCmd(name, i)!, p) };
    } catch (x: any) { if (x === STOPPED) return { text: "Stopped.", bad: true }; return { text: x?.status === 403 ? "This person's role may not see that." : x?.status === 404 ? "Not found." : errText(x), bad: true }; }
  };

  /** Whom an answer is about: everybody whose record was read for it or stands behind one of its sentences ("and the left eye?" rests on what was read before). Nobody: then no name stands over it, never the one of the page. */
  const whose = (used: Source[]) => { const { of = [], met: all = [] } = read(); return [...of, ...all.filter((p) => !of.some((y) => y.patient_id === p.patient_id) && used.some((s) => s.pid === p.patient_id))]; };
  const used = (it: string, sources: Source[]) => sources.filter((s) => it.includes(`[[${s.n}]]`));
  const came = (it: string, sources: Source[]) => { const s = used(it, sources); thread.came(it, whose(s), { live: true, sources: s }); };
  const end = (it: string, sources: Source[] = []) => { const s = used(it, sources), of = whose(s); came(it, sources); write({ running: undefined, pending: undefined, at: Date.now(), told: thread.all().at(-1)?.id ?? 0 }); setSay(null); line.current = null; setFresh(thread.all().at(-1)?.id ?? 0);
    thread.about({ p: of.length === 1 ? of[0] : of.length ? who.current : s.some((x) => x.kind === "list") ? null : at.current.here, live: true }); };
  /** Asks, does what is asked for, and asks again until there is an answer. */
  const go = useCallback(async (mine: number, said = "", sources: Source[] = []) => {
    const over = () => mine !== run.current;
    try {
      for (let round = 0; round < ROUNDS; round++) {
        setSay({ text: said, sources, doing: "Thinking…" }); const before = said, stop = line.current = new AbortController(); let part = "", done: any = null, bad = "";
        await lineByLine("/assistant/chat", { messages: read().messages }, (x) => { if (over()) return; if (x.text) { part += x.text; setSay({ text: [before, part].filter(Boolean).join("\n\n"), sources, doing: "" }); } else if (x.done) done = x.done; else if (x.error) bad = x.error; }, stop.signal);
        if (over()) return;
        if (!done) throw Object.assign(new Error(bad || "The answer broke off. Ask again."), { status: 0 });
        if (done.stop_reason === "refusal") { write({ messages: [], told: 0 }); return end([before, "Claude declined to answer that. Please ask in another way. The conversation with it begins anew."].filter(Boolean).join("\n\n"), sources); }
        const got = sourced(done.content, sources); sources = got.sources;
        const calls = (done.content as Block[]).filter((b): b is Extract<Block, { type: "tool_use" }> => b.type === "tool_use"); said = [before, calls.length && filler(got.text) ? "" : got.text].filter(Boolean).join("\n\n");
        if (done.content.length) write({ messages: [...read().messages, { role: "assistant", content: done.content }] }); else write({ messages: [], told: 0 });
        if (done.stop_reason !== "tool_use" || !calls.length) {
          write({ messages: closed(read().messages, [], "Not done: the answer was cut off.") });
          if (done.read > LONG) { write({ messages: [], told: 0 }); said += "\n\n(This conversation was very long. A new one begins with your next words.)"; }
          return end(said ? said + (["end_turn", "stop_sequence"].includes(done.stop_reason) ? "" : " … (cut off: ask for the rest)") : "Done.", sources);
        }
        const results: Result[] = [];
        for (const c of calls) {
          setSay({ text: said, sources, doing: DOING[c.name] ?? "Working…" });
          write({ pending: { at: Date.now(), id: c.id, name: c.name, results, said, sources } }); if (said) came(said, sources);      // should this page be left now, the next one knows
          let leaves = false; const off = () => { leaves = true; }; addEventListener("pagehide", off); addEventListener("beforeunload", off);
          let got = await use(c.name, c.input, over);
          if (got.text === LEAVING) { await wait(400); if (leaves) await wait(20000); got = { text: landed() }; }      // still here: it was a place on this page
          removeEventListener("pagehide", off); removeEventListener("beforeunload", off);
          if (over()) return;
          results.push({ type: "tool_result", tool_use_id: c.id, content: [{ type: "text", text: got.text }, ...(got.pieces ?? [])], ...(got.bad && { is_error: true }) });
        }
        write({ pending: undefined, messages: [...read().messages, { role: "user", content: results }] });
      }
      end([said, "I stopped here: that took too many steps. Please ask for one part of it."].filter(Boolean).join("\n\n"), sources);
    } catch (x: any) {
      if (over()) return;
      const m = closed(read().messages); write({ messages: m.at(-1)?.role === "user" ? m.slice(0, -1) : m });      // a question that got no answer is not asked again with the next one
      end([said, x?.status === 404 ? "The conversation with Claude is not turned on any more." : errText(x)].filter(Boolean).join("\n\n"), sources);
    }
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const landed = () => `Done. ${context().split("\n").slice(0, 3).join(" ")}`;

  /** The words are in the conversation already (thread.said). */
  const ask = (words: string) => {
    const mine = halt(); if (Date.now() - (read().at ?? 0) > OLD) write({ messages: [], told: 0, met: [] });      // what was read hours ago does not answer today's question
    write({ messages: [...read().messages, { role: "user", content: [{ type: "text", text: context() }, { type: "text", text: words }] }], of: [], at: Date.now(), running: { at: Date.now(), turn: thread.all().at(-1)?.id ?? 0 } }); who.current = null;
    void go(mine);
  };
  /** Ends what is under way and gives the next one its number. A conversation goes strictly back and forth: a question nobody answered is taken out, results nobody read are closed with a word. */
  const halt = () => {
    const { pending, messages } = read(); line.current?.abort(); line.current = null; let m = closed(messages, pending?.results);
    while (m.at(-1)?.role === "user") m = m.slice(0, -1 - Number((m.at(-1) as Extract<Msg, { role: "user" }>).content.some((b) => b.type === "tool_result")));      // results go with the call they belong to
    write({ messages: m, pending: undefined, running: undefined }); setSay(null); return ++run.current;
  };
  const stop = () => { if (!read().running) return; const s = sayNow.current; halt(); end([finished((s?.text ?? "")), "(Stopped.)"].filter(Boolean).join(" "), s?.sources); };
  const stops = useRef(stop); stops.current = stop;

  // the page Claude opened is there: its call gets its answer, and it goes on. Left in the middle of an answer by somebody's own press: that answer is over
  const begun = useRef(false);
  useEffect(() => {
    if (!on || begun.current || !o.me) return; begun.current = true; const { pending, running, messages } = read(); if (!running) return;
    const last = thread.all().at(-1);
    if (!pending || Date.now() - pending.at > 60000) { halt(); end([last?.live ? last.it : "", "(Not finished: the page was left.)"].filter(Boolean).join(" "), last?.sources); return; }
    const mine = ++run.current; setSay({ text: pending.said, sources: pending.sources, doing: "The page is open…" });
    void (async () => {
      for (let i = 0; i < 25 && !at.current.here && /\/(?:patient|visit|intake)\b/.test(location.pathname); i++) await wait(200);
      await wait(500); if (mine !== run.current) return;
      who.current = (at.current.here as Patient | null) ?? null;
      write({ pending: undefined, messages: closed(messages, [...pending.results, { type: "tool_result", tool_use_id: pending.id, content: [{ type: "text", text: landed() }] }], "Not done: another page was opened first. Do it now if it is still wanted.") });
      void go(mine, pending.said, pending.sources);
    })();
  }, [on, o.me]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const f = () => { halt(); write({ messages: [], told: 0, met: [] }); }; addEventListener("aetheris:forget", f); return () => { removeEventListener("aetheris:forget", f); run.current++; line.current?.abort(); }; }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  return { on, say, busy: !!say, fresh, ask, stop };
}
