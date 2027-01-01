// The conversation with Claude, the pure part: how the input of its tools is checked, what they mean in the assistant's own commands, and how what was found is handed over in pieces, so that the page can show
// where each sentence came from. The instructions, the list of tools and the key are on our own server (backend/app/converse.py); useLive.ts carries the tools out with the sign-in of the person at the screen.
// Claude READS and OPENS; whatever stores something is only prepared as the assistant's ordinary card, and the person presses. There is no tool that stores, signs, bills or sends.
import type { Cmd, Eye } from "./commands.ts";
import { PARTS, VISIT_PARTS } from "./talk.ts";

// ---------- what goes back and forth (the shape the Messages API wants) ----------
export type Cite = { type: string; source?: string; title?: string | null; cited_text?: string };
export type Block = { type: "text"; text: string; citations?: Cite[] | null } | { type: "tool_use"; id: string; name: string; input: Record<string, unknown> } | { type: "thinking" | "redacted_thinking" | "fallback" };
export type Piece = { type: "search_result"; source: string; title: string; content: { type: "text"; text: string }[]; citations: { enabled: true } };
export type Result = { type: "tool_result"; tool_use_id: string; content: ({ type: "text"; text: string } | Piece)[]; is_error?: true };
export type Msg = { role: "user"; content: ({ type: "text"; text: string } | Result)[] } | { role: "assistant"; content: Block[] };
/** What one tool found or did. */
export type Got = { text: string; pieces?: Piece[]; bad?: boolean };

const ACTIONS = ["book", "move", "cancel", "check_in", "start_visit", "register", "add_allergy", "add_medicine", "add_problem", "task"] as const, STAFF = ["frontdesk", "technician", "biller", "provider"] as const;
const PAGES_OF = { patients: "/patients", schedule: "/patients?show=day", tasks: "/patients", claims: "/claims", balances: "/balances", reports: "/reports" } as const, PLACES = ["chart", "visit", "last", "account"] as const;
const LISTS = ["visits_today", "bookings", "tasks", "calls", "unread_scans", "unsigned_visits", "return_visits", "claims", "balances"] as const;
const ASKED = ["problem", "drug", "allergy", "target", "above", "given", "of", "seen", "untested", "away", "unbooked", "referrals", "planned", "when"] as const;
type In = Record<string, unknown>;
const text = (x: unknown, max = 300) => (typeof x === "string" ? x.trim().slice(0, max) : ""), isDay = (s: string) => /^\d{4}-\d\d-\d\d$/.test(s) && !Number.isNaN(Date.parse(s)) && new Date(`${s}T00:00Z`).toISOString().startsWith(s), isTime = (s: string) => /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(s);
/** The input of a tool, checked: a model may leave something out or make something up. A string = what is wrong, said to Claude. */
export function check(name: string, i: In): string {
  const need = (...k: string[]) => { const no = k.filter((x) => !text(i[x])); return no.length ? `Missing: ${no.join(", ")}.` : ""; }, one = (k: string, of: readonly string[]) => (of.includes(i[k] as string) ? "" : `${k} must be one of: ${of.join(", ")}.`);
  const id = () => need("patient_id") || (/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(text(i.patient_id)) ? "" : "patient_id is not one. Use find_patient.");
  const days = (i.day !== undefined && i.day !== "" && !isDay(text(i.day)) ? "day must be a real day, YYYY-MM-DD." : "") || (i.time !== undefined && i.time !== "" && !isTime(text(i.time)) ? "time must be HH:MM, 24 hours." : "");
  if (days) return days;
  switch (name) {
    case "find_patient": return need("query");
    case "read_record": return id();
    case "search_references": return need("words");
    case "my_day": case "read_page": return "";
    case "read_list": return one("list", LISTS);
    case "count_patients": return ASKED.some((k) => k !== "when" && k !== "of" && i[k] !== undefined && i[k] !== "" && i[k] !== false) ? "" : "At least one condition is needed.";
    case "open_page": return one("page", Object.keys(PAGES_OF));
    case "open_patient": return id() || one("place", PLACES);
    case "go_to_part": return [...PARTS, ...VISIT_PARTS].some((p) => p.key === i.part) ? (i.patient_id ? id() : "") : "There is no part of that name.";
    case "tell_visit": return need("words");
    case "prepare": {
      const a = i.action as string; if (one("action", ACTIONS)) return one("action", ACTIONS);
      if (a === "register") return need("text"); if (a === "task") return need("text") || one("to", STAFF) || (i.patient_id ? id() : "");
      return id() || (a.startsWith("add_") ? need("what") : "") || (i.eye !== undefined && i.eye !== "" ? one("eye", ["OD", "OS", "OU", "NA"]) : "");
    }
  }
  return "There is no such tool.";
}
/** What `prepare`, `open_page` and `open_patient` mean in the assistant's own commands: the same cards and forms, the same checks, the same presses (useCommands.ts `carry`). */
export function toCmd(name: string, i: In): Cmd | null {
  const day = text(i.day) || undefined, time = text(i.time) || undefined, eye = (text(i.eye) || "NA") as Eye, who = "", what = text(i.what, 200);
  if (name === "open_page") return { do: "page", path: PAGES_OF[i.page as keyof typeof PAGES_OF], go: true, ...(i.page === "schedule" && day && { day }) };
  if (name === "open_patient") return { do: "open", who, what: i.place as "chart" };
  if (name !== "prepare") return null;
  switch (i.action as (typeof ACTIONS)[number]) {
    case "book": return { do: "book", who, day, time, reason: text(i.reason) || undefined };
    case "move": return { do: "move", who, day, time };
    case "cancel": return { do: "cancel", who, day };
    case "check_in": return { do: "checkin", who };
    case "start_visit": return { do: "walkin", who };
    case "register": return { do: "register", text: text(i.text, 200) };
    case "add_allergy": return { do: "allergy", who, substance: what, reaction: text(i.reaction, 200) };
    case "add_medicine": return { do: "medicine", who, name: what, eye, sig: text(i.directions, 200) };
    case "add_problem": return { do: "problem", who, description: what, eye };
    case "task": return { do: "task", who, role: i.to as "frontdesk", title: text(i.text), names: [] };
  }
}
/** The address a list is read from. */
export const listPath = (list: string, day: string) => ({ visits_today: "/encounters", bookings: `/appointments?day=${day}`, tasks: "/tasks", calls: "/calls", unread_scans: "/imaging/unread", unsigned_visits: "/encounters/unsigned", return_visits: "/recalls", claims: "/claims", balances: "/balances" })[list] ?? "/encounters";
export const countPath = (i: In) => "/ask-all?" + new URLSearchParams(ASKED.filter((k) => i[k] !== undefined && i[k] !== "" && i[k] !== false).map((k) => [k, String(i[k])])).toString();
/** What stands on the page while a tool works. */
export const DOING: Record<string, string> = { find_patient: "Looking the patient up…", read_record: "Reading the record…", search_references: "Looking it up in the references…", my_day: "Reading your day…", read_list: "Reading the list…", count_patients: "Going through the charts…", read_page: "Reading this page…", open_page: "Opening the page…", open_patient: "Opening the patient…", go_to_part: "Going there…", prepare: "Preparing it…", tell_visit: "Telling the visit…" };

// ---------- what was found, in pieces with an address ----------
const MAX = 40000, LINE = 1500;
export const piece = (source: string, title: string, lines: string[]): Piece => ({ type: "search_result", source, title, content: (lines.filter((l) => l.trim()).length ? lines.filter((l) => l.trim()) : ["Nothing is on file here."]).map((t) => ({ type: "text", text: t })), citations: { enabled: true } });

const CUT = " (cut here: it is longer)", short = (t: string, max: number) => (t.length > max ? t.slice(0, max) + CUT : t);
/** One thing of a list in words: "last name: Garcia; due on: 2026-12-30". Without empty fields and inner numbers; patient_id stays, to open the chart with. */
const words = (v: unknown, k = ""): string => {
  if (v === null || v === undefined || v === "") return "";
  if (Array.isArray(v)) return v.map((x) => words(x)).filter(Boolean).join(", ");
  if (typeof v === "object") return Object.entries(v).filter(([n, x]) => n === "patient_id" || !/(?:_id|_ids|revision|version|token|sha256|fingerprint)$/.test(n) && !(typeof x === "string" && /^[0-9a-f]{8}-[0-9a-f-]{27}$/i.test(x))).map(([n, x]) => { const s = words(x, n); return s && `${n.replace(/_/g, " ").replace("patient id", "patient_id")}: ${s}`; }).filter(Boolean).join("; ");
  return v === true ? "yes" : v === false ? "no" : short(String(v), LINE);      // "no" is said: left out, it would read like "nobody looked"
};
/** An answer of the server as lines that can be named one by one. What did not fit is said, so that nobody takes a part for the whole. */
export function lines(x: any): { lines: string[]; left: number } {
  const all: string[] = []; const put = (v: any, head = "") => {
    if (Array.isArray(v)) v.forEach((y) => put(y, head)); else if (v && typeof v === "object" && Object.values(v).some((y) => Array.isArray(y) && y.some((z) => z && typeof z === "object")) && !("patient_id" in v)) for (const [k, y] of Object.entries(v)) put(y, k.replace(/_/g, " "));
    else { const s = words(v); if (s) all.push(head ? `${head}: ${s}` : s); } };
  put(x); let room = MAX; const out = all.map((l) => short(l, 3 * LINE)).filter((l) => (room -= l.length) > 0); return { lines: out, left: all.length - out.length };
}

// ---------- an answer with its sources ----------
/** chart: this patient's own record. list: a list of the clinic. ref: medical literature, which says nothing about the patient. */
export type Source = { n: number; kind: "chart" | "list" | "ref"; title: string; /** the words it rests on */ quote: string; /** whose record */ pid?: string; /** a page of ours, or the article's own address */ path?: string; url?: string };
const ID = "[0-9a-f-]{36}", CHART = new RegExp(`^chart/(${ID})/(?:visit/(${ID})|list/.+)$`), REF = /^https:\/\/(?:pmc\.ncbi\.nlm\.nih\.gov|www\.ncbi\.nlm\.nih\.gov|doi\.org)\/[\w./%()-]+$/;
/** Words that only bridge a look-up ("Let me check her record."): they are said by the line that is shown meanwhile, and are no part of the answer. Anything with a number, a source or a question stays. */
export const filler = (t: string) => t.length < 90 && !/[\d?]/.test(t) && /^(?:let me|i(?:'|’)?ll|i will|i(?:'|’)m going to|one moment|looking|checking|sure|okay|ok|now)\b/i.test(t) && /\b(?:look|check|read|search|find|open|pull|see|get|moment|looking|checking)\b/i.test(t) && t.split(/[.!]\s/).length < 3;
/** The only sentences Claude may hand to an open visit: one order, refill, prescription, return visit, referral or letter, as a WHOLE known form. After the press they count as the doctor's own words in every check, so nothing else may ride along
 *  ("..., she is allergic to sulfa", "and cancel the OCT"). A form has no room for a reason, a person or a finding. To allow more, add a whole form or a name of a test, never a free word. */
const ONE_EYE = "(?:,? (?:in |of |for )?(?:the )?(?:right eye|left eye|both eyes))?", A_TEST = "(?:oct|optical coherence tomography|visual field|humphrey visual field|24-2 visual field|10-2 visual field|(?:color )?fundus photos?|fundus photography|optic nerve photos?|external photos?|fluorescein angiogra(?:m|phy)|gonioscopy|pachymetry|corneal topography|topography|specular microscopy|b-scan|b-scan ultrasound|biometry|iol calculations?|fundus autofluorescence|schirmer test)", A_PLACE = "(?:macula|retina|optic nerve|nerve|nerve fiber layer|cornea|anterior segment)", DRUG = "[a-z][a-z-]{3,24}(?:[ -]timolol| acetate| tartrate| phosphate)?(?: \\d{1,2}(?:\\.\\d{1,3})?%)?", COUNT = "(?:\\d{1,2}|one|two|three|four|five|six|eight|ten|twelve)";
const MAY_TELL = [`(?:order|repeat|schedule) (?:an? |the )?(?:${A_PLACE} )?${A_TEST}(?: of the ${A_PLACE})?${ONE_EYE}`, `refill (?:all drops|${DRUG})${ONE_EYE}`, `(?:prescribe|start) ${DRUG}(?:,? (?:one|1) drop)?,? (?:once|twice|two times|three times|four times) (?:a day|daily)${ONE_EYE}`, `(?:prescribe|start) ${DRUG}(?:,? (?:one|1) drop)?,? (?:daily|nightly|at bedtime|every night|every morning)${ONE_EYE}`, `(?:return|follow up|see (?:him|her|them) back|bring (?:him|her|them) back) in ${COUNT} (?:day|week|month|year)s?`,
  "refer to (?:the )?(?:retina|cornea|glaucoma|oculoplastics|neuro-ophthalmology|neurology|rheumatology|optometry|low vision)(?: specialist| service| clinic)?" + ONE_EYE, "(?:a )?letter to (?:(?:his|her|their|the) )?(?:pcp|primary care(?: (?:doctor|physician|provider))?|referring (?:doctor|physician))"].map((f) => new RegExp(`^${f}[.]?$`, "i"));
export const mayTell = (words: string) => { const t = words.trim().replace(/\s+/g, " "); return MAY_TELL.some((f) => f.test(t)) && !/\ballerg|\basthma/i.test(t); };
/** What is left of an answer that was stopped: only sentences and lines that were finished. "20/20" may have been the beginning of "20/200". */
export const finished = (t: string) => /^[\s\S]*(?:[.!?](?:\[\[\d+\]\])*(?=\s)|\n)/.exec(t)?.[0].trimEnd() ?? "";
/** The number of a source stands behind what it belongs to: inside the cell of a table, not behind its border, and behind bold words, not in them. */
const placed = (t: string) => t.split("\n").map((l) => { const p = l.replace(/\s*\|\s*((?:\[\[\d+\]\])+)/g, (_, n) => ` ${n} |`).split("**"); for (let i = 1; i < p.length - 1; i += 2) { const m = /^(.*?)((?:\[\[\d+\]\])+)$/.exec(p[i]); if (m && m[1]) { p[i] = m[1]; p[i + 1] = m[2] + p[i + 1]; } } return p.join("**"); }).join("\n");
/** The text of an answer with "[[1]]" behind what comes from source 1. Only what our own tools handed over counts as a source; anything else gets no number, and a number Claude wrote itself is taken out. */
export function sourced(content: readonly Block[], had: readonly Source[] = []): { text: string; sources: Source[] } {
  const all = [...had]; let out = "";
  for (const b of content) {
    if (b.type !== "text") continue; const ns: number[] = [];
    for (const c of b.citations ?? []) {
      const s = c.source ?? "", chart = CHART.exec(s), kind = chart ? "chart" : REF.test(s) ? "ref" : /^list\/[\w ]+$/.test(s) ? "list" : null; if (!kind) continue;
      const title = (c.title ?? "").slice(0, 300), said = (c.cited_text ?? "").replace(/\s+/g, " ").trim(), /* a long quote ends behind a whole word, and says that it goes on */ quote = said.length > 300 ? said.slice(0, 300).replace(/\s+\S*$/, "") + " …" : said, path = chart ? (chart[2] ? `/visit?id=${chart[2]}` : `/patient?id=${chart[1]}`) : ""; let x = all.find((y) => y.title === title && y.kind === kind && (kind === "ref" ? y.url === s : y.quote === quote && y.pid === chart?.[1] && y.path === path));
      if (!x) all.push(x = { n: all.length + 1, kind, title, quote, ...(kind === "ref" ? { url: s } : { path, ...(chart && { pid: chart[1] }) }) });
      if (!ns.includes(x.n)) ns.push(x.n);
    }
    const t = b.text.replace(/\[\[\d+\]\]/g, ""), tail = /\s*$/.exec(t)![0]; out += t.slice(0, t.length - tail.length) + ns.map((n) => `[[${n}]]`).join("") + tail;
  }
  return { text: placed(out.trim()), sources: all };
}
