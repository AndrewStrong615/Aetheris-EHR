"use client";
// Does what lib/assistant/commands.ts understood: finds the patient, opens pages, fills forms, and shows one card where something is stored.
// Three rules. (1) WHO: a name opens a chart by itself only when it was typed and exactly one patient has it; everybody else is chosen by a press, with birthday and phone beside the name.
// (2) NOTHING IS STORED WITHOUT A PRESS on a button that says what and for whom; going somewhere, or a form that is filled in, stores nothing. (3) The forms, checks and
// refusals are the ones the EHR has anyway: a possible double chart, a second booking on one day, a role that may not. This file adds no way around any of them.
import { myOffice } from "@/lib/offices";
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText, go, leaveTo, NAV, signOut, type Role } from "@/lib/api";
import { askBeforeLeaving, askLeave } from "@/lib/keys";
import type { Patient } from "@/lib/people";
import { clinicAsk } from "./clinic";
import { command, namesIn, ordinary, without, type Cmd, type Eye, type Place } from "./commands";
import { chartChanged, type Here } from "./here";
import { leaveWith } from "./handover";
import { untouched } from "./useAssistant";
import { pressCard, pressEye, showPart } from "./onPage";
import { narrow, nearly, PARTS, talk, VISIT_PARTS, type Part, type Talk } from "./talk";
import * as thread from "./thread";

export type How = "typed" | "said";
/** Pages by the names people give them, for a name that is nearly one of these. */
export const PAGES: Record<string, string> = { schedule: "/patients?show=day", calendar: "/patients?show=day", patients: "/patients", tasks: "/patients", claims: "/claims", balances: "/balances", reports: "/reports", staff: "/staff", settings: "/settings", sessions: "/sessions", today: "/patients", worklist: "/patients" };
type Of<K extends Cmd["do"]> = Extract<Cmd, { do: K }>;
export type Entry = Of<"allergy"> | Of<"medicine"> | Of<"problem">;
type Act = { label: string; go: () => unknown; main?: boolean; /** the press stores something: a "yes" that was only heard is not enough */ stores?: boolean };
export type Card = { n: number; words: string } & (
  | { is: "busy" }
  | { is: "say"; lines: string[]; bad?: boolean; acts?: Act[] }
  | { is: "help" }
  | { is: "who"; none: string; rows: Patient[]; pick: (p: Patient) => unknown; other?: Act }
  | { is: "add"; p: Patient; rows: Entry[]; done?: string }
  | { is: "task"; p: Patient | null; role: Of<"task">["role"]; title: string; /** a name in it that no patient has */ not?: string }
  | { is: "booked"; p: Patient; what: "move" | "cancel" | "checkin"; rows: any[]; pick: (a: any) => unknown });
export const ROLES: Record<Of<"task">["role"], string> = { frontdesk: "the front desk", technician: "the technician", biller: "the biller", provider: "the doctor" };
export const nameOf = (p: { first_name: string; last_name: string }) => `${p.first_name} ${p.last_name}`;
const local = (d = new Date()) => d.toLocaleDateString("en-CA"), over = (e: any) => ["signed", "billed", "cancelled"].includes(e.status);
/** Which pages a role may open beside its own menu. */
const MORE: Record<string, Role[]> = { "/claims/prices": ["admin"], "/sessions": ["provider", "technician", "frontdesk", "biller", "admin"], ...(!DEMO && { "/bring": ["admin"], "/staff": ["admin"] }) };
export const mayOpen = (me: Role, path: string) => NAV[me].some(([h]) => h === path.split("?")[0]) || !!MORE[path]?.includes(me);
const ROLE = (me: Role) => ({ clinical: ["provider", "technician", "admin"].includes(me), front: me !== "biller", money: ["frontdesk", "biller", "admin"].includes(me) });
const NOT_HERE = "Not in this demo.";

/** Looks a name up. sure: nobody typed something that stands on no name of that chart (backend/app/patients.py `loose`). */
export async function find(who: string): Promise<{ rows: Patient[]; sure: Patient[] }> {
  const ask = (q: string) => api<Patient[]>("/patients/search", { body: { q } });
  let rows = await ask(who); if (!rows.length && /[a-z]s$/i.test(who)) rows = await ask(who.slice(0, -1));      // "open noras chart"
  return { rows, sure: rows.filter((p) => !p.loose) };
}

const bits = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/[’]/g, "'").split(/[\s,.-]+/).filter((w) => w.length > 1 && !/\d/.test(w));
/** Every word is a whole word of this name: "Ros" is not Rosalind. An s too many is the 's somebody left out. */
export const exact = (p: { first_name: string; last_name: string }, who: string) => { const of = bits(nameOf(p)), said = bits(who); return said.length > 0 && said.every((w) => of.includes(w) || (w.endsWith("s") && of.includes(w.replace(/'?s$/, "")))); };

/** otherwise: what is done with the words when they were no command after all (nobody has that name). Undefined: this page has nothing else to offer. */
export function useCommands(o: { me: Role | null; here: Here | null; /** the open visit on the screen */ visit?: boolean; otherwise?: (words: string, how: How) => void;
  /** a question asked before, now about this patient */ again?: (q: string, p: Patient) => void; /** shows the whole conversation */ earlier?: () => void; /** puts an example into the box */ fill?: (words: string) => void; /** the visit can undo a correction of its note, too */ undoes?: () => { label: string; go: () => void } | null; /** Claude answers (live.ts): what this file does not know goes there */ live?: () => boolean }) {
  const [card, setCard] = useState<Card | null>(null), [held, setHeld] = useState(""), [hint, setHint] = useState(""), n = useRef(0), now = useRef(o); now.current = o;
  const shown = useRef(card); shown.current = card;
  const since = useRef(0);      // when the card that stands there was shown: an answer counts only for a card somebody can have read
  const put = (mine: number, x: any) => { if (mine !== n.current) return; const c = { n: mine, words: "", ...x } as Card; if (shown.current?.n !== mine || shown.current.is !== c.is) { since.current = Date.now(); setHint(""); } shown.current = c; setCard(c); if (c.is !== "busy") thread.came(inWords(c), ["add", "task", "booked"].includes(c.is) ? [(c as { p: Patient | null }).p] : c.is === "say" && whom.current.n === c.n ? [whom.current.p] : []); };
  const whom = useRef<{ n: number; p: Patient | null }>({ n: -1, p: null });      // whom the running command is about
  /** The form of an entry was corrected: from here on that is the entry, whatever is said next ("for Ben"). */
  const edit = (rows: Entry[]) => { const c = shown.current; if (c?.is === "add") { const x = { ...c, rows }; shown.current = x; setCard(x); } };
  const storing = useRef(false);      // the press on the card is on its way
  const close = () => { n.current++; setHeld(""); setHint(""); shown.current = null; setCard(null); };
  // an entry that was read and not pressed stands nowhere else
  const waits = card?.is === "add" && !card.done ? `Not added to the chart yet: ${card.rows.map((r) => (r.do === "allergy" ? r.substance : r.do === "medicine" ? r.name : r.description)).join(", ")}, for ${nameOf(card.p)}.` : card?.is === "task" ? `Not sent yet: “${card.title}”.` : "";
  const waiting = useRef(waits); waiting.current = waits;
  /** Something else is said, asked or done: an entry nobody has decided about stays where it is. Only its own buttons end it. */
  const drop = () => { if (!waiting.current) close(); };
  useEffect(() => askBeforeLeaving(() => (waiting.current ? `${waiting.current} Leave anyway?` : "")), []);
  useEffect(() => () => { n.current++; }, []);

  /** False: no command. Else it is dealt with, and the answer stands in `card`. */
  const tell = (words: string, how: How = "typed"): boolean => {
    const { me, visit } = now.current; if (!me) return false;
    const o = { today: local(), visit, role: me }, t = talk(words, o); if (answers(t, words, how)) return true;
    const all = command(words, o), at = all?.[0];
    // "go to opening hours" is no patient called Opening Hours; and the account stands on the chart, which may be open already
    if (!all || (t?.do === "part" && t.go && at?.do === "open" && (at.what === "" ? !t.who : at.what === "account" && t.part.key === "account" && ROLE(me).money))) return t ? converse(t, words, how) : false;
    if (waiting.current) { setHeld(words); return true; }
    const mine = ++n.current, c = all[0], say = (...lines: string[]) => put(mine, { is: "say", words, lines }), may = ROLE(me), still = untouched();
    put(mine, { is: "busy", words });
    const stop = (x: unknown) => { put(mine, { is: "say", words, lines: [errText(x)], bad: true }); };
    if (c.do === "help") { put(mine, { is: "help", words }); return true; }
    if (c.do === "page") { const day = c.day; if (c.path === "/settings" && me !== "admin") c.path = "/sessions";      // "open settings": everybody else has only their own sign-in
      if (!mayOpen(me, c.path)) say("That page is not open to your role.");
      else if (day) { close(); thread.came(`Opened: ${pageName(me, c.path)}, ${dayWords(day)}.`); leaveWith(c.path, { to: "day", day }); }
      else if (on(c.path)) say("You are on that page.");
      else { close(); thread.came(`Opened: ${pageName(me, c.path)}.`); leaveTo(c.path); }
      return true; }
    if (c.do === "register") { const to = () => { close(); leaveWith("/patients", { to: "register", text: c.text }); }; if (!may.front) say("The front desk registers patients."); else if (how === "typed") to(); else put(mine, { is: "say", words, lines: ["Register a new patient?"], acts: [{ label: c.text ? `Open the form with “${c.text}”` : "Open the form", main: true, go: to }] }); return true; }
    if (c.do === "task") { void task(mine, words, c).catch(stop); return true; }
    void whose(mine, words, c.who, how, c.do, still, (p, pressed) => act(mine, words, all, p, pressed ? untouched() : still)).catch(stop);
    return true;
  };

  /** "Yes, add it", "no", "the second one", "born 1950", "left eye": an answer presses the buttons that stand on the card, there is no second way to do anything. A "yes" that was only HEARD stores nothing
   *  unless it says what ("yes, add it"): a cough or a word to the patient sounds like one. False: these words are no answer to this card. */
  const answers = (t: Talk | null, words: string, how: How): boolean => {
    const c = shown.current; if (!c || c.is === "busy" || c.is === "help") return false;
    const stores = c.is === "add" || c.is === "task" || (c.is === "booked" && c.what !== "move") || (c.is === "say" && !!c.acts?.some((a) => a.stores)), choice = c.is === "who" || c.is === "booked", tip = (s: string) => { setHeld(""); setHint(s); return true; };
    // Claude asked something after this card was shown: then nobody can tell which of the two a "yes" is for
    const both = () => { const x = thread.all().at(-2); return !!x?.live && /\?/.test(x.it) && thread.all().at(-1)!.at >= since.current; };
    const press = (k?: number) => { if (storing.current) return tip("One moment, please."); if (Date.now() - since.current < 700) return tip("This came up only just now. Please read it, then say it again."); const got = pressCard(k); return got === "done" ? (setHeld(""), setHint(""), true) : got === "none" ? false : tip(got); };
    if (c.is === "say" && !c.acts?.length) return false;
    if (c.is === "booked" && c.what === "cancel" && /^\W*(?:please )?cancel\b/i.test(words) && !(t?.do === "yes" && t.verb !== "cancel")) return command(words, { today: local(), visit: now.current.visit }) ? false : tip("Which one? Press the booking to cancel, or say “no”.");
    if (t?.do === "no") { const add = c.is === "add" || c.is === "task"; close(); thread.came(add ? "Not done. Nothing was stored." : "Closed."); return true; }
    if (t?.do === "yes") {
      const fits: Record<string, string[]> = { add: ["add"], task: ["send", "add"], who: ["open", "add"], booked: c.is === "booked" ? [{ move: "move", cancel: "cancel", checkin: "check" }[c.what]] : [], say: ["open", "start", "add", "cancel"] };
      if (t.verb && t.verb !== "it" && !fits[c.is]?.includes(t.verb)) return tip("That does not fit what stands here. Please press the button.");
      if (t.weak && !t.verb) return tip(choice ? "Which one? Press it, or say “the second one”." : c.is === "task" ? "To send it: say “yes, send it”, or press the button." : "To do it: say “yes, do it”, or press the button.");
      if (!t.verb && both()) return tip("Is that “yes” for this, or for the question below? Please press the button here, or say “yes, do it”.");
      if (stores && how === "said" && !t.verb) return tip(c.is === "task" ? "To be sure: say “yes, send it”, or press the button." : "To be sure: say “yes, do it”, or press the button.");
      return press() || tip(choice ? "Which one? Press it, or say “the second one”." : "Please press the button.");
    }
    if (t?.do === "nth" && choice) return stores && how === "said" ? tip("Please press the one you mean.") : press(t.n) || tip("There are not that many.");
    if (t?.do === "eye" && c.is === "add") return pressEye(t.eye) ? (setHeld(""), setHint(""), true) : tip("Please press the eye for each line.");
    if (t?.do === "other" && c.is === "add") {      // "for Otto": the same entry, as it stands in the form now. It stays with the patient it has until exactly one other one is found
      if (storing.current) return tip("One moment, please.");
      const stays = ` This entry is still for ${nameOf(c.p)}.`; void find(t.who).then(({ sure }) => { const now = shown.current, one = sure.length === 1 ? sure[0] : sure.filter((p) => exact(p, t.who)).length === 1 ? sure.find((p) => exact(p, t.who))! : null; if (now?.is !== "add" || now.n !== c.n || storing.current) return;
        if (!one) return void tip((sure.length ? `Several patients are called “${t.who}”. Please say the whole name.` : `No patient is called “${t.who}”.`) + stays); const mine = ++n.current; setHeld(""); put(mine, { is: "add", words: now.words, p: one, rows: now.rows }); }, (x) => void tip(errText(x) + stays)); return true; }
    if (c.is === "who" && c.rows.length > 1 && !command(words, { today: local(), visit: true })) { const rows = narrow(c.rows, words); if (rows?.length === 1) { c.pick(rows[0]); return true; } if (rows && rows.length < c.rows.length) { put(c.n, { ...c, rows }); return true; } }
    return false;
  };

  /** The small words that belong to the conversation (talk.ts). False: they are for somebody else (a question, Claude, the visit's own assistant). */
  const converse = (t: Talk, words: string, how: How): boolean => {
    const { visit, here, live, me } = now.current, l = thread.last(), alive = !!live?.();
    if (waiting.current) { if (["say", "scroll", "earlier"].includes(t.do)) { /* these take nothing away */ } else { setHeld(words); return true; } }
    const mine = () => ++n.current, say = (lines: string[], acts?: Act[]) => { if (!waiting.current) put(mine(), { is: "say", words, lines, acts }); else thread.came(lines[0]); return true; };
    if (t.do === "scroll") { const at = document.scrollingElement ?? document.documentElement, top = { top: 0, bottom: at.scrollHeight, up: at.scrollTop - innerHeight * 0.8, down: at.scrollTop + innerHeight * 0.8 }[t.to]; scrollTo({ top, behavior: "smooth" }); return true; }
    if (t.do === "back") { const to = thread.before(); if (!to) return say(["There is no page before this one."]); close(); thread.came("Went back."); if (askLeave()) go(to); return true; }
    if (t.do === "refresh") { close(); if (askLeave()) location.reload(); return true; }
    if (t.do === "signout") return say(["Sign out?"], [{ label: "Sign out", main: true, go: () => signOut() }]);
    if (t.do === "earlier") { if (alive) return false; now.current.earlier?.(); return true; }
    if (t.do === "clear") { close(); thread.forget(); dispatchEvent(new Event("aetheris:forget")); return true; }
    if (t.do === "part") return part(t, words, how);
    if (t.do === "say") return alive ? false : say(t.lines);
    if (visit && t.do !== "undo") return false;
    if (t.do === "how") { const h = t.how; if (alive) return false; if (!h) return say(["I cannot explain that. This is what I can do:"], [{ label: "Show me", main: true, go: () => put(++n.current, { is: "help", words }) }]);
      const p = h.part && PARTS.find((x) => x.key === h.part), path = p ? p.at : h.path;
      return say(h.lines, [...(h.example ? [{ label: `Try: “${h.example}”`, go: () => { close(); now.current.fill?.(h.example!); } }] : []), ...(path && mayOpen(me!, path) && !on(path) ? [{ label: h.label ?? "Open it", go: () => { close(); leaveWith(path, p ? { to: "part", part: p.key } : undefined); } }] : [])]); }
    if (t.do === "undo") {
      const d = thread.undoable()?.all; if (!d) return alive || visit ? false : say(["Nothing was added just now that I could take back."]);
      const own = now.current.undoes?.(); if (own) return say(["Take back what?"], [{ label: `Undo in the note: ${own.label}`, go: () => { close(); own.go(); } }, { label: `Take off the chart: ${d.map((x) => x.label).join(" and ")}`, go: () => undo(d, words) }]);
      return undo(d, words);
    }
    if (alive && l?.live) return false;      // the words before were answered by Claude: so are these
    // "no, Friday", "an hour later", "and Otto?": what was told last, changed in one point
    if ((t.do === "when" || t.do === "shift") && l?.p && (l.cmd?.do === "book" || l.cmd?.do === "move")) {
      const c = l.cmd; let { day, time } = c;
      if (t.do === "when") { day = t.day ?? day; time = t.time ?? time; }
      else { if (t.days && !day || t.minutes && !time) return say(["From which day and time? Please say it, like “Friday at 3”."]);
        const at = new Date(`${day ?? local()}T${time ?? "09:00"}`); if (t.days) at.setDate(at.getDate() + t.days); if (t.minutes) at.setMinutes(at.getMinutes() + t.minutes); day = local(at); if (time) time = at.toTimeString().slice(0, 5); }
      const m = mine(), who = l.p as Patient; put(m, { is: "busy", words });
      void (async () => {      // booked already, on whatever day the form had in the end: then that very booking is moved, and no second one is made beside it
        const old = l.booked ? ((await api<any>(`/patients/${who.patient_id}`)).appointments ?? []).find((a: any) => a.status === "scheduled" && a.appointment_id === l.booked) : null; if (m !== n.current) return;
        if (!old || !ROLE(me!).front) return act(m, words, [{ ...c, ...(l.booked && { do: "book" }), day, time } as Cmd], who, () => true);
        thread.about({ p: who, cmd: { do: "move", who: "", day, time } }); close(); thread.came(goneTo("/patients", nameOf(who), { to: "move" }), [who]); leaveWith("/patients", { to: "move", a: { ...who, ...old, first_name: who.first_name, last_name: who.last_name }, day, time });
      })().catch((x) => put(m, { is: "say", words, lines: [errText(x)], bad: true })); return true;
    }
    if (t.do === "other" && (l?.q || l?.cmd)) {
      const { q, cmd: c } = l, m = mine(), still = untouched(); put(m, { is: "busy", words });
      void find(t.who).then(({ rows }) => rows.length || !now.current.otherwise ? whose(m, words, t.who, how, q ? "phone" : c!.do, still, (p) => (q ? (close(), now.current.again?.(q, p)) : act(m, words, [{ ...c!, who: t.who } as Cmd], p, still))) : m === n.current && (close(), now.current.otherwise(words, how))).catch((x) => put(m, { is: "say", words, lines: [errText(x)], bad: true })); return true;
    }
    if (["yes", "no", "nth"].includes(t.do)) return alive ? false : t.do === "no" ? (now.current.otherwise ? (close(), true) : true) : t.do === "yes" && t.weak ? say(["Good."]) : say([here && l?.p ? "I did not ask anything just now. Please say what to do." : "Nothing is waiting for an answer. Please say what to do."]);
    return false;
  };

  const undo = (d: thread.Did[], words: string): boolean => {
    const { me } = now.current, m = ++n.current, say = (lines: string[], acts?: Act[]) => { whom.current = { n: m, p: d[0].p as Patient | null }; put(m, { is: "say", words, lines, acts }); return true; };
    const gone = d[0]; if (gone.what === "cancelled") return say([`A cancelled booking cannot be taken back. Book ${gone.p.first_name} again for the same time?`], [{ label: "Open the form, filled in", main: true, go: () => { close(); leaveWith("/patients", { to: "book", p: gone.p as Patient, ...gone.slot }); } }]);
    // a task belongs to whoever has it on the list: the others can only be told
    if (gone.what === "tasks" && gone.role !== me && me !== "admin") return say([`That stands on the list of ${ROLES[gone.role as "biller"]} already. Only they can take it off.`], [{ label: `Tell ${ROLES[gone.role as "biller"]} that it is not needed`, main: true, go: () => { const k = ++n.current; put(k, { is: "task", words, p: gone.p as Patient | null, role: gone.role, title: `Not needed any more, sent by mistake: ${gone.title}`.slice(0, 300) }); } }]);
    if (!ROLE(me!).clinical && gone.what !== "tasks") return say(["A technician or a doctor takes that off the chart again."], [{ label: "Tell the technician", main: true, go: () => { const k = ++n.current; put(k, { is: "task", words, p: gone.p as Patient | null, role: "technician", title: `Please take off again, entered by mistake: ${d.map((x) => x.label).join(", ")}` }); } }]);
    return say([`Take back: ${d.map((x) => x.label).join(" and ")}${gone.p ? `, for ${nameOf(gone.p)}` : ""}?`], [{ label: "Take it back", main: true, stores: true, go: () => takeBack(d as Extract<thread.Did, { id: string }>[]) }]);
  };

  /** "Go to her insurance": on this page it is shown; on another one it is opened there. It presses nothing. */
  const part = (t: Extract<Talk, { do: "part" }>, words: string, how: How): boolean => {
    const { me, visit, live } = now.current, p = placed(t.part, me);
    if (!t.go && (me === "provider" || live?.())) return false;      // "show me her allergies" is a question: the record answers
    const m = ++n.current, say = (lines: string[], acts?: Act[]) => put(m, { is: "say", words, lines, acts });
    const show = async () => { close(); const k = n.current; if (await showPart(p, 3000)) thread.came(`Here: ${p.label}.`); else if (k === n.current) put(++n.current, { is: "say", words, lines: [`This page shows no part called “${p.label}” now.`] }); };
    if (p.at === "visit") { void show(); return true; }
    if (p.at !== "chart") { if (!mayOpen(me!, p.at)) say(["That page is not open to your role."]); else if (on(p.at)) void show(); else { close(); thread.came(`Opened: ${p.label}.`); leaveWith(p.at, { to: "part", part: p.key }); } return true; }
    if (visit && !t.who) { void show(); return true; }
    put(m, { is: "busy", words });
    void whose(m, words, t.who, how, "open", untouched(), (x) => toPart(p, x, show)).catch((x) => put(m, { is: "say", words, lines: [errText(x)], bad: true }));
    return true;
  };
  const toPart = (p: Part, x: Patient, show: () => unknown) => { if (on("/patient") && now.current.here?.patient_id === x.patient_id) return show(); close(); thread.about({ p: x }); thread.came(`Opened: ${p.label} of ${nameOf(x)}.`, [x]); return leaveWith(`/patient?id=${x.patient_id}`, { to: "part", part: p.key }); };

  /** Takes back what was just added here. Each row by the way the chart itself has for a mistake. */
  const takeBack = async (d: Extract<thread.Did, { id: string }>[]) => {
    const m = ++n.current, done: string[] = []; put(m, { is: "busy", words: "" });
    try {
      for (const x of d) { const why = "Entered by mistake, taken back at once";
        if (x.what === "allergies") await api(`/allergies/${x.id}/remove`, { body: { reason: why } });
        else if (x.what === "medications") await api(`/medications/${x.id}/stop`, { body: { reason: why, mistake: true } });
        else if (x.what === "problems") await api(`/problems/${x.id}/end`, { body: { outcome: "mistake", reason: why } });
        else await api(`/tasks/${x.id}/done`, { body: { outcome: "not-done", resolution: why } });
        done.push(x.label); }
      put(m, { is: "say", words: "", lines: [`Taken back: ${done.join(" and ")}.`] }); thread.did([]);
    } catch (x) { put(m, { is: "say", words: "", bad: true, lines: [`${done.length ? `Taken back: ${done.join(" and ")}. ` : ""}Not taken back: ${d.slice(done.length).map((y) => y.label).join(" and ")}. ${errText(x)}`] }); thread.did(d.slice(done.length)); }
    finally { if (d[0].p) chartChanged(d[0].p.patient_id); }
  };

  /** Dictated, and perhaps "open Otto Beispiel": offered only if a patient has exactly this name; nothing happens to the words before somebody has chosen (chosen()). */
  const offer = (words: string, chosen: () => Promise<unknown>) => {
    const all = command(words, { today: local(), visit: true }), c = all?.[0]; if (c?.do !== "open" || !c.who || waiting.current) return;
    const at = n.current; void find(c.who).then(({ sure }) => { const rows = sure.filter((p) => exact(p, c.who)); if (!rows.length || at !== n.current || waiting.current) return;
      const mine = ++n.current; put(mine, { is: "who", words, rows: rows.slice(0, 12), none: "Open this chart? Your words stay in the text unless you choose.", pick: (p: Patient) => { if (mine !== n.current) return; put(mine, { is: "busy", words }); void chosen().then(() => act(mine, words, all!, p, () => mine === n.current)).catch((x) => put(mine, { is: "say", words, lines: [errText(x)], bad: true })); } }); }, () => {});
  };

  /** The patient who is meant, by name or on the screen. `then` runs at once when there is no doubt; `pressed`: somebody has just chosen the name. */
  async function whose(mine: number, words: string, who: string, how: How, what: Cmd["do"], still: () => boolean, then: (p: Patient, pressed: boolean) => unknown) {
    const { here, visit, otherwise } = now.current, me = here as Patient | null, pick = (p: Patient) => { if (mine === n.current) { put(mine, { is: "busy", words }); void Promise.resolve(then(p, true)).catch((x) => put(mine, { is: "say", words, lines: [errText(x)], bad: true })); } };
    if (!who) {      // "her": the patient of the page, and on a page without one, whoever was spoken of just now. Two who may be meant are asked about
      const l = thread.last(), before = l?.p as Patient | undefined, seen = thread.seenLast();
      // another chart was on the screen since then, opened by hand: nobody can tell which of the two is meant
      if (!me && seen && seen.p.patient_id !== before?.patient_id && seen.at > (l?.at ?? 0)) return put(mine, { is: "who", words, none: before ? "Whom do you mean?" : "Is it this patient?", rows: [seen.p as Patient, ...(before ? [before] : [])], pick });
      if (me && before && before.patient_id !== me.patient_id && l!.page === thread.page()) return put(mine, { is: "who", words, none: "Whom do you mean?", rows: [before, me], pick });
      return me ? then(me, false) : before ? then(before, false) : put(mine, { is: "who", words, none: "Which patient?", rows: [], pick });
    }
    const { rows, sure } = await find(who); if (mine !== n.current) return;
    const one = sure.length === 1 && exact(sure[0], who) ? sure[0] : null;
    // going somewhere by itself: typed, one patient, and nothing was pressed or typed since
    if (one && (what !== "open" && what !== "book" && what !== "register" && what !== "call" ? true : how === "typed" && still())) return then(one, false);
    if (!rows.length && otherwise && (visit || (me || clinicAsk(words, true)) && (what === "open" || what === "checkin" || what === "call"))) { close(); return otherwise(words, how); }      // no name after all: "find any retinal tear"
    const list = [...(sure.length ? sure : rows)].sort((a, b) => Number(b.patient_id === me?.patient_id) - Number(a.patient_id === me?.patient_id));
    const near = !rows.length && what === "open" ? nearly(who, Object.keys(PAGES).filter((k) => mayOpen(now.current.me!, PAGES[k]))) : null;      // "open scedule"
    put(mine, { is: "who", words, rows: list.slice(0, 12), pick, none: !rows.length ? `No patient is called “${who}”.` : sure.length === 1 ? "Is it this patient?" : sure.length ? `${list.length > 12 ? "The first 12 of several patients" : `${list.length} patients`} with that name. Which one?` : `Nobody is called exactly “${who}”. Is it one of these?`,
      ...(!rows.length && ROLE(now.current.me!).front && /^\p{L}{2}/u.test(who) && { other: { label: `Register “${who}” as a new patient`, go: () => { close(); leaveWith("/patients", { to: "register", text: who }); } } }),
      ...(near && { other: { label: `Open the page “${near}”`, go: () => { close(); leaveTo(PAGES[near]); } } }),
      ...(!near && otherwise && me && what === "open" && { other: { label: `Look it up in ${me.first_name}’s record instead`, go: () => { close(); otherwise(words, how); } } }) });
  }

  async function act(mine: number, words: string, all: Cmd[], p: Patient, still: () => boolean): Promise<unknown> {
    const me = now.current.me!, may = ROLE(me), c = all[0], name = nameOf(p), say = (lines: string[], acts?: Act[]) => put(mine, { is: "say", words, lines, acts });
    thread.about({ p, cmd: c }); whom.current = { n: mine, p };
    const away = (path: string, x?: Parameters<typeof leaveWith>[1]) => { close(); thread.came(goneTo(path, name, x), [p]); return leaveWith(path, x); };
    // a slow answer never takes the page away under somebody who has gone on typing or pressing: then it is a button
    if (c.do === "open") return open(mine, words, c, p, (path, x) => (mine !== n.current ? undefined : still() ? away(path, x) : say([`${name} is found.`], [{ label: `Open ${name}`, main: true, go: () => away(path, x) }])), away, say);
    if (c.do === "phone") return say([`${name}: ${[p.phone ? `phone ${p.phone}` : "no phone number on file", p.dob && `born ${p.dob.slice(5, 7)}/${p.dob.slice(8, 10)}/${p.dob.slice(0, 4)}`].filter(Boolean).join(", ")}.`]);
    if (c.do === "book") return may.front ? away("/patients", { to: "book", p, day: c.day, time: c.time, reason: c.reason, doctor: c.doctor }) : say(["The front desk books visits."]);
    if (c.do === "call") return me === "provider" ? say([`Calls are written down on ${name}’s page by whoever is on the phone. To ask them: “Tell the front desk to call ${name}”.`]) : DEMO ? say([`${NOT_HERE} In the EHR this opens ${name}’s page with the words filled in, and one press sends them to the doctors.`]) : may.front ? away(`/patient?id=${p.patient_id}`, { to: "call", patient_id: p.patient_id, said: c.said }) : say(["The front desk writes calls down."]);
    if (c.do === "walkin") return !may.clinical || me === "admin" ? say(["A doctor or a technician starts a visit. The front desk books the patient and checks them in."]) : say([`Start a visit for ${name} today?`, about(p)], [{ label: `Start a visit for ${name}`, main: true, stores: true, go: () => startVisit(p.patient_id, me).then((path) => away(path)).catch((x) => put(mine, { is: "say", words, lines: [errText(x)], bad: true })) }]);
    if (c.do === "move" || c.do === "cancel" || c.do === "checkin") {
      if (!may.front) return say(["The front desk does that."]);
      const today = local(), rows: any[] = c.do === "checkin" ? (await api<any[]>(`/appointments?day=${today}`)).filter((a) => a.patient_id === p.patient_id && a.status === "scheduled") : ((await api<any>(`/patients/${p.patient_id}`)).appointments ?? []).filter((a: any) => a.status === "scheduled" && local(new Date(a.starts_at)) >= today).sort((a: any, b: any) => String(a.starts_at).localeCompare(String(b.starts_at))), on = c.do === "cancel" && c.day ? rows.filter((a) => local(new Date(a.starts_at)) === c.day) : [];      // "on Friday": that one, if there is one
      if (!rows.length) return say([c.do === "checkin" ? `${name} has no booking today that is waiting for a check-in.` : `${name} has no booking ahead.`], [{ label: `Book ${name}`, go: () => away("/patients", { to: "book", p }) }]);
      const row = (a: any) => ({ ...p, ...a, first_name: p.first_name, last_name: p.last_name });
      return put(mine, { is: "booked", words, p, what: c.do, rows: on.length ? on : rows, pick: async (a: any) => {
        if (c.do === "move") return away("/patients", { to: "move", a: row(a), day: c.day, time: c.time });
        try {
          const r: any = c.do === "cancel" ? await api(`/appointments/${a.appointment_id}/status`, { body: { status: "cancelled" } }) : await api(`/appointments/${a.appointment_id}/check-in${myOffice() && `?desk=${myOffice()}`}`, { method: "POST" });
          if (c.do === "cancel") thread.did([{ what: "cancelled", label: "the booking", p, slot: { day: local(new Date(a.starts_at)), time: new Date(a.starts_at).toTimeString().slice(0, 5), reason: a.reason ?? "" } }]);
          say(c.do === "cancel" ? [`Cancelled. ${name} is on the list of follow-ups to book.`] : [`${name} is checked in.`, ...(!r.eligibility ? ["The insurance could not be checked: a task for it is on the list."] : r.eligibility.active ? [] : ["The insurance is NOT active. Please collect payment details."])], [{ label: "Open the schedule", go: () => leaveTo("/patients?show=day") }]);
        } catch (x: any) { put(mine, { is: "say", words, bad: true, lines: [x?.detail?.seen_by ? "The doctor has seen this patient today already. Please check in on the schedule, where you can say which visit it is." : x?.detail?.booked_at ? `${name}: ${x.detail.message} Please look at the schedule.` : errText(x)], acts: [{ label: "Open the schedule", go: () => leaveTo("/patients?show=day") }] }); }
      } });
    }
    // what stands on the lists of the chart
    const rows = all as Entry[]; if (!may.front || (rows[0].do === "problem" && !may.clinical)) return say([rows[0].do === "problem" ? "A technician or a doctor adds to the problem list." : "The front desk, a technician or a doctor adds that."]);
    return put(mine, { is: "add", words, p, rows });
  }

  async function open(mine: number, words: string, c: Of<"open">, p: Patient, away: (path: string, x?: Parameters<typeof leaveWith>[1]) => void, goes: (path: string, x?: Parameters<typeof leaveWith>[1]) => void, say: (lines: string[], acts?: Act[]) => void) {
    const me = now.current.me!, may = ROLE(me), chart = `/patient?id=${p.patient_id}`, then = c.then ? { to: "ask" as const, patient_id: p.patient_id, words: c.then } : undefined, name = nameOf(p), what: Place = c.what;
    const no = (text: string) => say([text], [{ label: `Open ${p.first_name}’s chart`, go: () => goes(chart) }]);
    if (what === "statement") return DEMO ? no(`Statements on paper are not in this demo.`) : may.money ? away(`/statement?id=${p.patient_id}`) : no("The front desk and the biller print statements.");
    if (what === "record") return DEMO ? no("A copy of the record is not in this demo.") : may.front ? away(`/record?id=${p.patient_id}`) : no("The front desk makes copies of the record.");
    if (what === "account") return may.money ? away(`${chart}#account`) : no("The front desk and the biller see payments.");
    if (what === "summary") {
      if (DEMO || !may.front) return no(DEMO ? "The page the patient takes home is not in this demo." : "The front desk prints that page.");
      const last = ((await api<any>(`/patients/${p.patient_id}`)).encounters as any[]).filter((e) => ["signed", "billed"].includes(e.status)).sort((a, b) => String(b.date_of_service).localeCompare(String(a.date_of_service)))[0];
      return last ? away(`/summary?id=${last.encounter_id}`) : no(`${name} has no signed visit, so there is no page to take home yet.`);
    }
    if (what === "last" && !may.clinical) return no("The notes of a visit are for the doctors and technicians.");
    if (what === "last") {
      const last = ((await api<any>(`/patients/${p.patient_id}`)).encounters as any[]).filter((e) => ["signed", "billed"].includes(e.status)).sort((a, b) => String(b.date_of_service).localeCompare(String(a.date_of_service)))[0];
      return last ? away(`/visit?id=${last.encounter_id}`, then) : no(`${name} has no signed visit yet.`);
    }
    if (what === "chart" || !["provider", "technician"].includes(me)) return away(chart, then);
    const today = (await api<any[]>("/encounters")).filter((e) => e.patient_id === p.patient_id && e.status !== "cancelled" && !e.left_unseen), e = today.find((x) => !over(x)) ?? (what === "visit" ? today[0] : undefined);
    if (e) return away((me === "technician" && !over(e) ? "/intake?id=" : "/visit?id=") + e.encounter_id, then);
    if (what === "") return away(chart, then);
    return say([`${name} has no visit today.`], [{ label: `Open ${p.first_name}’s chart`, go: () => goes(chart), main: true }, { label: "Start a visit now", stores: true, go: () => startVisit(p.patient_id, me).then((path) => goes(path)).catch((x) => put(mine, { is: "say", words, lines: [errText(x)], bad: true })) }]);
  }

  /** "Tell the front desk to call Nora about her glasses": the patient who is named in it, else the one on the screen. */
  async function task(mine: number, words: string, c: Of<"task">) {
    const { here } = now.current; let p = here as Patient | null;
    const with1 = (x: Patient | null, not = "") => put(mine, { is: "task", words, p: x, role: c.role, title: c.title, not });
    for (const q of c.names) {
      const { sure } = await find(q); if (mine !== n.current) return; if (!sure.length) continue;
      const mineToo = here && sure.find((x) => x.patient_id === here.patient_id); if (mineToo && sure.length === 1) { p = mineToo; break; }
      if (sure.length === 1) { p = sure[0]; break; }
      return put(mine, { is: "who", words, none: `Several patients are called “${q}”. Whom is it about?`, rows: sure.slice(0, 12), pick: (x: Patient) => with1(x), other: { label: "About no patient", go: () => with1(null) } });
    }
    // somebody is named and is no patient here: then it is surely not about the one on the screen, unless the words say "her"
    const own = here ? nameOf(here) : "", other = namesIn(c.title.replace(DOCTOR, " "), true).find((w) => !here || !exact(here, w) || !own), titled = other && new RegExp(`\\b(?:mrs?|ms|miss)\\.?\\s+${other.split(" ")[0]}`, "i").test(c.title);
    if (other && (titled || other.includes(" ") || !/\b(?:her|his|him|she|he|their|them|the patient)\b/i.test(c.title))) return with1(null, other);
    with1(p);
  }

  /** Somebody else is named in a question asked in an open visit (typed: before it is answered; said: beside the answer). Their record is asked on their own page. */
  const elsewhere = (words: string, who: string, sure: Patient[], own: () => void) => { const { here } = now.current; put(++n.current, { is: "who", words, rows: sure.slice(0, 12), none: here ? `This visit is ${nameOf(here)}’s. Open this chart and ask there?` : "Whose record?",
    pick: (p: Patient) => { close(); leaveWith(`/patient?id=${p.patient_id}`, { to: "ask", patient_id: p.patient_id, words: without(words, who) }); }, ...(here && { other: { label: `No, it is about ${here.first_name}`, go: () => { close(); own(); } } }) }); };

  /** The press on the card. Gives back what went wrong. */
  const add = async (rows: Entry[]): Promise<string> => {
    const c = shown.current; if (c?.is !== "add" || storing.current) return ""; storing.current = true; whom.current = { n: c.n, p: c.p }; const to = `/patients/${c.p.patient_id}`, left = [...rows], did: string[] = [], took: thread.Did[] = [];
    try {
      for (const r of rows) {
        let x: any; if (r.do === "allergy") x = await api(`${to}/allergies`, { body: { substance: r.substance.trim(), ...(r.reaction.trim() && { reaction: r.reaction.trim() }) } });
        else if (r.do === "medicine") x = await api(`${to}/medications`, { body: { name: r.name.trim(), eye: r.eye, sig: r.sig.trim() || null, unless_listed: true } });
        else x = await api(`${to}/problems`, { body: { description: r.description.trim(), eye: r.eye } });
        did.push(entry(r)); left.shift(); const id = x?.allergy_id ?? x?.med_id ?? x?.problem_id; if (id) took.push({ what: r.do === "allergy" ? "allergies" : r.do === "medicine" ? "medications" : "problems", id, label: entry(r), p: c.p });
      }
      put(c.n, { is: "say", words: c.words, lines: [`Added to the chart of ${nameOf(c.p)}: ${did.join(", ")}.`], acts: now.current.here?.patient_id === c.p.patient_id ? [] : [{ label: `Open ${c.p.first_name}’s chart`, go: () => leaveTo(`/patient?id=${c.p.patient_id}`) }] });
      return "";
    } catch (x) { if (did.length) put(c.n, { ...c, rows: left }); return `${did.length ? `Added: ${did.join(", ")}. ` : ""}Not added: ${entry(left[0])}. ${errText(x)}`; }
    finally { storing.current = false; if (took.length) thread.did(took); if (did.length) chartChanged(c.p.patient_id); }
  };
  const send = async (title: string, p: Patient | null): Promise<string> => {
    const c = shown.current; if (c?.is !== "task" || storing.current) return ""; storing.current = true; whom.current = { n: c.n, p };
    try { const r: any = await api("/tasks", { body: { role: c.role, title: title.trim(), patient_id: p?.patient_id ?? null } }); if (r?.task_id) thread.did([{ what: "tasks", id: r.task_id, label: `the task “${title.trim()}”`, title: title.trim(), role: c.role, p }]); put(c.n, { is: "say", words: c.words, lines: [`On the task list of ${ROLES[c.role]} now: “${title.trim()}”${p ? `, for ${nameOf(p)}` : ""}.`, ...(r?.urgent ? [`It is marked urgent and stands first. If ${p?.first_name ?? "the patient"} is on the phone or here now, please also tell a doctor yourself.`] : [])] }); if (p) chartChanged(p.patient_id); return ""; }
    catch (x) { return `Not sent: ${errText(x)}`; }
    finally { storing.current = false; }
  };
  /** Claude's hands (live.ts): a command that is worked out already, for a patient who was looked up by number. The same cards, the same presses. Gives back what the page shows now, or that it is being left. */
  const carry = async (c: Cmd, p: Patient | null): Promise<string> => {
    if (waiting.current) return `Not done: this waits for the user's own press first: ${waiting.current}`;
    const m = ++n.current; put(m, { is: "busy", words: "" });
    try {
      if (c.do === "task") put(m, { is: "task", words: "", p, role: c.role, title: c.title });
      else if (c.do === "register") { close(); return leaveWith("/patients", { to: "register", text: c.text }) ? LEAVING : STAYED; }
      else if (c.do === "page") { if (!mayOpen(now.current.me!, c.path)) { close(); return "That page is not open to this user's role."; } if (on(c.path) && !c.day) { close(); return "The user is on that page already."; } close(); return leaveWith(c.path, c.day ? { to: "day", day: c.day } : undefined) ? LEAVING : STAYED; }
      else if (p) { const went = await act(m, "", [c], p, () => true); if (went === true) return LEAVING; if (went === false) return STAYED; }
    } catch (x) { close(); return `That failed: ${errText(x)}`; }
    const s = shown.current as Card | null; return s ? `${inWords(s)}${["add", "task", "booked", "who"].includes(s.is) || (s.is === "say" && s.acts?.length) ? " (This stands on the screen as a card with its buttons. NOTHING is stored until the user presses.)" : ""}` : "Done.";
  };
  /** Shows a part of a page or of a chart. */
  const goPart = async (key: string, p: Patient | null): Promise<string> => {
    const { visit, me } = now.current, it = (visit && VISIT_PARTS.find((y) => y.key === key)) || PARTS.find((y) => y.key === key), x = it && placed(it, me); if (!x) return "There is no such part.";
    const show = async () => ((await showPart(x, 3000)) ? `The page shows “${x.label}” now.` : `This page has no part called “${x.label}” now.`);
    if (x.at === "visit") return show();
    if (waiting.current && !(x.at === "chart" ? on("/patient") && p && now.current.here?.patient_id === p.patient_id : on(x.at))) return `Not done: this waits for the user's own press first: ${waiting.current}`;
    if (x.at !== "chart") { if (!mayOpen(now.current.me!, x.at)) return "That page is not open to this user's role."; return on(x.at) ? show() : leaveWith(x.at, { to: "part", part: x.key }) ? LEAVING : STAYED; }
    if (!p) return "Say which patient (patient_id)."; let there: unknown; const got = await toPart(x, p, async () => { there = await show(); return true; }); return typeof there === "string" ? there : got ? LEAVING : STAYED;
  };
  return { card, tell, carry, goPart, offer, elsewhere, close, drop, edit, /** words that wait until the entry on the card is decided */ held, /** what an answer in words still lacks */ hint, press: () => setHeld(" "), add, send, waits, about: (p: Patient | null) => { const c = shown.current; if (c?.is === "task") put(c.n, { ...c, p, not: "" }); } };
}
export const LEAVING = "leaving", STAYED = "The page was not left: something on it is not saved, and the user chose to stay.";
const on = (path: string) => location.pathname.replace(/\/$/, "").endsWith(path);
/** Where a part stands for this role: the settings of the clinic are the administrator's, everybody else has their own sign-in and reads the billing rules on Balances. */
const placed = (p: Part, me: Role | null | undefined): Part => (me === "admin" ? p : p.key === "settings" ? PARTS.find((x) => x.key === "password")! : p.key === "rules" ? { ...p, at: "/balances" } : p);
const pageName = (me: Role, path: string) => NAV[me].find(([h]) => h === path)?.[1] ?? { "/patients?show=day": "Schedule", "/claims/prices": "Prices", "/sessions": "Sessions", "/staff": "Staff", "/bring": "Bring patients over" }[path] ?? path.slice(1);
const dayWords = (d: string) => new Date(`${d}T12:00`).toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
/** What stands in the conversation when a page is left for another one. */
const goneTo = (path: string, name: string, x?: { to: string; day?: string; time?: string }) => x?.to === "book" ? `Opened the booking form for ${name}${x.day ? `, ${dayWords(x.day)}` : ""}${x.time ? ` at ${new Date(`2000-01-01T${x.time}`).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}` : ""}. Nothing is booked before you press Book.` : x?.to === "move" ? `Opened the booking of ${name} to move it.` : `Opened: ${name}${/^\/visit|^\/intake/.test(path) ? ", the visit" : /^\/(statement|record|summary)/.test(path) ? `, ${path.slice(1).split("?")[0]}` : ", the chart"}.`;
/** A card in one line, for the conversation and for Claude. */
export const inWords = (c: Card): string => c.is === "busy" ? "" : c.is === "help" ? "What I can do." : c.is === "say" ? c.lines.join(" ") : c.is === "who" ? `${c.none}${c.rows.length ? ` ${c.rows.map(nameOf).join(", ")}` : ""}` : c.is === "add" ? `Add for ${nameOf(c.p)}: ${c.rows.map(entry).join(" and ")}? Waits for your press.` : c.is === "task" ? `A task for ${ROLES[c.role]}: “${c.title}”? Waits for your press.` : `Which booking of ${nameOf(c.p)}? ${c.rows.length} to choose from.`;
export type Commands = ReturnType<typeof useCommands>;
const EYES: Record<Eye, string> = { OD: ", right eye", OS: ", left eye", OU: ", both eyes", NA: "" };
export const entry = (r: Entry) => r.do === "allergy" ? `allergy to ${r.substance}${r.reaction ? ` (${r.reaction})` : ""}` : r.do === "medicine" ? `${r.name}${EYES[r.eye]}${r.sig ? `, ${r.sig}` : ""}` : `${r.description}${EYES[r.eye]}`;
export const about = (p: { dob?: string; phone?: string | null }) => [p.dob && `born ${p.dob.slice(5, 7)}/${p.dob.slice(8, 10)}/${p.dob.slice(0, 4)}`, p.phone].filter(Boolean).join(" · ");

/** One arrival, one visit: a patient who is checked in to this doctor already gets that visit, never a second one beside it. */
export async function startVisit(pid: string, me: Role): Promise<string> {
  const [now, who] = await Promise.all([api<any[]>("/encounters"), api("/auth/me")]), mine = now.find((e) => e.patient_id === pid && e.provider_id === who.user_id && !over(e)), at = me === "technician" ? "/intake?id=" : "/visit?id=";
  return at + (mine ?? (await api("/encounters", { body: { patient_id: pid, office_id: myOffice() || undefined } }))).encounter_id;
}
const DOCTOR = /\b(?:dr|doctor|prof)\.?\s+[\p{L}'’-]+(?:\s+\p{Lu}[\p{L}'’-]+)?/giu;
/** May a patient be named in these words? Then `named` asks the server. */
export const mayName = (words: string) => namesIn(words.replace(DOCTOR, " ")).length > 0;
/** Patients who are named in a question, other than the one on the screen: "What was Otto's last pressure?" in Nora's chart must not be answered with Nora's, and just as little "last pressure otto".
 *  What is written like a name (a capital, an 's, "Mrs.") may be its beginning; any other word counts only if a patient has exactly this name. exact: one may go there without asking. */
export async function named(words: string, here: Here | null): Promise<{ who: string; sure: Patient[]; exact: boolean } | null> {
  const plain = words.replace(DOCTOR, " "), written = namesIn(plain, true), runs = [...written.map((who) => ({ who, part: !ordinary(who) })), ...namesIn(plain).filter((w) => !written.includes(w)).map((who) => ({ who, part: false }))];
  const tries = [...runs, ...runs.filter((r) => r.who.includes(" ")).flatMap((r) => r.who.split(" ").filter((w) => w.length > 2).map((who) => ({ who, part: false })))].filter((r, i, all) => all.findIndex((x) => x.who === r.who) === i).slice(0, 8);
  const got = await Promise.all(tries.map(async ({ who, part }) => { const { sure } = await find(who), whole = sure.filter((p) => exact(p, who)); return { who, sure: whole.length ? whole : part ? sure : [], exact: whole.length > 0 }; }));
  // the patient on the screen, too, is meant only by a name that nobody else has more exactly
  const mine = got.filter((g) => here && g.sure.some((p) => p.patient_id === here.patient_id)).map((g) => g.who.toLowerCase());
  return got.find((g) => g.sure.length && !g.sure.some((p) => p.patient_id === here?.patient_id) && !mine.some((m) => m.split(" ").includes(g.who.toLowerCase()))) ?? null;
}
