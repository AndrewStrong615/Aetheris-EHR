"use client";
// Does what lib/assistant/commands.ts understood: finds the patient, opens pages, fills forms, and shows one card where something is stored.
// Three rules. (1) WHO: a name opens a chart by itself only when it was typed and exactly one patient has it; everybody else is chosen by a press, with birthday and phone beside the name.
// (2) NOTHING IS STORED WITHOUT A PRESS on a button that says what and for whom; going somewhere, or a form that is filled in, stores nothing. (3) The forms, checks and
// refusals are the ones the EHR has anyway: a possible double chart, a second booking on one day, a role that may not. This file adds no way around any of them.
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText, leaveTo, NAV, type Role } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import type { Patient } from "@/lib/people";
import { clinicAsk } from "./clinic";
import { command, namesIn, ordinary, without, type Cmd, type Eye, type Place } from "./commands";
import { chartChanged, type Here } from "./here";
import { leaveWith } from "./handover";
import { untouched } from "./useAssistant";

export type How = "typed" | "said";
type Of<K extends Cmd["do"]> = Extract<Cmd, { do: K }>;
export type Entry = Of<"allergy"> | Of<"medicine"> | Of<"problem">;
type Act = { label: string; go: () => unknown; main?: boolean };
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
const MORE: Record<string, Role[]> = { "/schedule": ["provider", "technician"], "/claims/prices": ["admin"], "/sessions": ["provider", "technician", "frontdesk", "biller", "admin"], ...(!DEMO && { "/bring": ["admin"] }) };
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
export function useCommands(o: { me: Role | null; here: Here | null; /** the open visit on the screen */ visit?: boolean; otherwise?: (words: string, how: How) => void }) {
  const [card, setCard] = useState<Card | null>(null), [held, setHeld] = useState(""), n = useRef(0), now = useRef(o); now.current = o;
  const shown = useRef(card); shown.current = card;
  const put = (mine: number, x: any) => { if (mine === n.current) setCard({ n: mine, words: "", ...x }); };
  const close = () => { n.current++; setHeld(""); setCard(null); };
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
    const all = command(words, { today: local(), visit }); if (!all) return false;
    if (waiting.current) { setHeld(words); return true; }
    const mine = ++n.current, c = all[0], say = (...lines: string[]) => put(mine, { is: "say", words, lines }), may = ROLE(me), still = untouched();
    put(mine, { is: "busy", words });
    const stop = (x: unknown) => { put(mine, { is: "say", words, lines: [errText(x)], bad: true }); };
    if (c.do === "help") { put(mine, { is: "help", words }); return true; }
    if (c.do === "page") { const day = c.day;
      if (!NAV[me].some(([h]) => h === c.path) && !MORE[c.path]?.includes(me)) say("That page is not open to your role.");
      else if (day) { close(); leaveWith(c.path, { to: "day", day }); }
      else if (location.pathname.replace(/\/$/, "").endsWith(c.path)) say("You are on that page.");
      else { close(); leaveTo(c.path); }
      return true; }
    if (c.do === "register") { const to = () => { close(); leaveWith("/patients", { to: "register", text: c.text }); }; if (!may.front) say("The front desk registers patients."); else if (how === "typed") to(); else put(mine, { is: "say", words, lines: ["Register a new patient?"], acts: [{ label: c.text ? `Open the form with “${c.text}”` : "Open the form", main: true, go: to }] }); return true; }
    if (c.do === "task") { void task(mine, words, c).catch(stop); return true; }
    void whose(mine, words, c.who, how, c.do, still, (p, pressed) => act(mine, words, all, p, pressed ? untouched() : still)).catch(stop);
    return true;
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
    if (!who) { return me ? then(me, false) : put(mine, { is: "who", words, none: "Which patient?", rows: [], pick }); }
    const { rows, sure } = await find(who); if (mine !== n.current) return;
    const one = sure.length === 1 && exact(sure[0], who) ? sure[0] : null;
    // going somewhere by itself: typed, one patient, and nothing was pressed or typed since
    if (one && (what !== "open" && what !== "book" && what !== "register" && what !== "call" ? true : how === "typed" && still())) return then(one, false);
    if (!rows.length && otherwise && (visit || (me || clinicAsk(words, true)) && (what === "open" || what === "checkin" || what === "call"))) { close(); return otherwise(words, how); }      // no name after all: "find any retinal tear"
    const list = [...(sure.length ? sure : rows)].sort((a, b) => Number(b.patient_id === me?.patient_id) - Number(a.patient_id === me?.patient_id));
    put(mine, { is: "who", words, rows: list.slice(0, 12), pick, none: !rows.length ? `No patient is called “${who}”.` : sure.length === 1 ? "Is it this patient?" : sure.length ? `${list.length > 12 ? "The first 12 of several patients" : `${list.length} patients`} with that name. Which one?` : `Nobody is called exactly “${who}”. Is it one of these?`,
      ...(!rows.length && ROLE(now.current.me!).front && /^\p{L}{2}/u.test(who) && { other: { label: `Register “${who}” as a new patient`, go: () => { close(); leaveWith("/patients", { to: "register", text: who }); } } }),
      ...(otherwise && me && what === "open" && { other: { label: `Look it up in ${me.first_name}’s record instead`, go: () => { close(); otherwise(words, how); } } }) });
  }

  async function act(mine: number, words: string, all: Cmd[], p: Patient, still: () => boolean): Promise<unknown> {
    const me = now.current.me!, may = ROLE(me), c = all[0], name = nameOf(p), say = (lines: string[], acts?: Act[]) => put(mine, { is: "say", words, lines, acts });
    const away = (path: string, x?: Parameters<typeof leaveWith>[1]) => { close(); leaveWith(path, x); };
    // a slow answer never takes the page away under somebody who has gone on typing or pressing: then it is a button
    if (c.do === "open") return open(mine, words, c, p, (path, x) => (mine !== n.current ? undefined : still() ? away(path, x) : say([`${name} is found.`], [{ label: `Open ${name}`, main: true, go: () => away(path, x) }])), away, say);
    if (c.do === "phone") return say([`${name}: ${[p.phone ? `phone ${p.phone}` : "no phone number on file", p.dob && `born ${p.dob.slice(5, 7)}/${p.dob.slice(8, 10)}/${p.dob.slice(0, 4)}`].filter(Boolean).join(", ")}.`]);
    if (c.do === "book") return may.front ? away("/schedule", { to: "book", p, day: c.day, time: c.time, reason: c.reason, doctor: c.doctor }) : say(["The front desk books visits."]);
    if (c.do === "call") return me === "provider" ? say([`Calls are written down on ${name}’s page by whoever is on the phone. To ask them: “Tell the front desk to call ${name}”.`]) : DEMO ? say([`${NOT_HERE} In the EHR this opens ${name}’s page with the words filled in, and one press sends them to the doctors.`]) : may.front ? away(`/patient?id=${p.patient_id}`, { to: "call", patient_id: p.patient_id, said: c.said }) : say(["The front desk writes calls down."]);
    if (c.do === "walkin") return !may.clinical || me === "admin" ? say(["A doctor or a technician starts a visit. The front desk books the patient and checks them in."]) : say([`Start a visit for ${name} today?`, about(p)], [{ label: `Start a visit for ${name}`, main: true, go: () => startVisit(p.patient_id, me).then((path) => away(path)).catch((x) => put(mine, { is: "say", words, lines: [errText(x)], bad: true })) }]);
    if (c.do === "move" || c.do === "cancel" || c.do === "checkin") {
      if (!may.front) return say(["The front desk does that."]);
      const today = local(), rows: any[] = c.do === "checkin" ? (await api<any[]>(`/appointments?day=${today}`)).filter((a) => a.patient_id === p.patient_id && a.status === "scheduled") : ((await api<any>(`/patients/${p.patient_id}`)).appointments ?? []).filter((a: any) => a.status === "scheduled" && local(new Date(a.starts_at)) >= today).sort((a: any, b: any) => String(a.starts_at).localeCompare(String(b.starts_at))), on = c.do === "cancel" && c.day ? rows.filter((a) => local(new Date(a.starts_at)) === c.day) : [];      // "on Friday": that one, if there is one
      if (!rows.length) return say([c.do === "checkin" ? `${name} has no booking today that is waiting for a check-in.` : `${name} has no booking ahead.`], [{ label: `Book ${name}`, go: () => away("/schedule", { to: "book", p }) }]);
      const row = (a: any) => ({ ...p, ...a, first_name: p.first_name, last_name: p.last_name });
      return put(mine, { is: "booked", words, p, what: c.do, rows: on.length ? on : rows, pick: async (a: any) => {
        if (c.do === "move") return away("/schedule", { to: "move", a: row(a), day: c.day, time: c.time });
        try {
          const r: any = c.do === "cancel" ? await api(`/appointments/${a.appointment_id}/status`, { body: { status: "cancelled" } }) : await api(`/appointments/${a.appointment_id}/check-in`, { method: "POST" });
          say(c.do === "cancel" ? [`Cancelled. ${name} is on the list of follow-ups to book.`] : [`${name} is checked in.`, ...(!r.eligibility ? ["The insurance could not be checked: it is on the task list."] : r.eligibility.active ? [] : ["The insurance is NOT active. Please collect payment details."])], [{ label: "Open the schedule", go: () => leaveTo("/schedule") }]);
        } catch (x: any) { put(mine, { is: "say", words, bad: true, lines: [x?.detail?.seen_by ? "The doctor has seen this patient today already. Please check in on the schedule, where you can say which visit it is." : errText(x)], acts: [{ label: "Open the schedule", go: () => leaveTo("/schedule") }] }); }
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
    if (what === "last" && may.clinical) {
      const last = ((await api<any>(`/patients/${p.patient_id}`)).encounters as any[]).filter((e) => ["signed", "billed"].includes(e.status)).sort((a, b) => String(b.date_of_service).localeCompare(String(a.date_of_service)))[0];
      return last ? away(`/visit?id=${last.encounter_id}`, then) : no(`${name} has no signed visit yet.`);
    }
    if (what === "chart" || what === "last" || !["provider", "technician"].includes(me)) return away(chart, then);
    const today = (await api<any[]>("/encounters")).filter((e) => e.patient_id === p.patient_id && e.status !== "cancelled" && !e.left_unseen), e = today.find((x) => !over(x)) ?? (what === "visit" ? today[0] : undefined);
    if (e) return away((me === "technician" && !over(e) ? "/intake?id=" : "/visit?id=") + e.encounter_id, then);
    if (what === "") return away(chart, then);
    return say([`${name} has no visit today.`], [{ label: `Open ${p.first_name}’s chart`, go: () => goes(chart), main: true }, { label: "Start a visit now", go: () => startVisit(p.patient_id, me).then((path) => goes(path)).catch((x) => put(mine, { is: "say", words, lines: [errText(x)], bad: true })) }]);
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
    const c = shown.current; if (c?.is !== "add") return ""; const to = `/patients/${c.p.patient_id}`, left = [...rows], did: string[] = [];
    try {
      for (const r of rows) {
        if (r.do === "allergy") await api(`${to}/allergies`, { body: { substance: r.substance.trim(), ...(r.reaction.trim() && { reaction: r.reaction.trim() }) } });
        else if (r.do === "medicine") await api(`${to}/medications`, { body: { name: r.name.trim(), eye: r.eye, sig: r.sig.trim() || null, unless_listed: true } });
        else await api(`${to}/problems`, { body: { description: r.description.trim(), eye: r.eye } });
        did.push(entry(r)); left.shift();
      }
      put(c.n, { is: "say", words: c.words, lines: [`Added to the chart of ${nameOf(c.p)}: ${did.join(", ")}.`], acts: now.current.here?.patient_id === c.p.patient_id ? [] : [{ label: `Open ${c.p.first_name}’s chart`, go: () => leaveTo(`/patient?id=${c.p.patient_id}`) }] });
      return "";
    } catch (x) { if (did.length) put(c.n, { ...c, rows: left }); return `${did.length ? `Added: ${did.join(", ")}. ` : ""}Not added: ${entry(left[0])}. ${errText(x)}`; }
    finally { if (did.length) chartChanged(c.p.patient_id); }
  };
  const send = async (title: string, p: Patient | null): Promise<string> => {
    const c = shown.current; if (c?.is !== "task") return "";
    try { const r: any = await api("/tasks", { body: { role: c.role, title: title.trim(), patient_id: p?.patient_id ?? null } }); put(c.n, { is: "say", words: c.words, lines: [`On the task list of ${ROLES[c.role]} now: “${title.trim()}”${p ? `, for ${nameOf(p)}` : ""}.`, ...(r?.urgent ? [`It is marked urgent and stands first. If ${p?.first_name ?? "the patient"} is on the phone or here now, please also tell a doctor yourself.`] : [])] }); if (p) chartChanged(p.patient_id); return ""; }
    catch (x) { return `Not sent: ${errText(x)}`; }
  };
  return { card, tell, offer, elsewhere, close, drop, /** words that wait until the entry on the card is decided */ held, press: () => setHeld(" "), add, send, waits, about: (p: Patient | null) => { const c = shown.current; if (c?.is === "task") put(c.n, { ...c, p, not: "" }); } };
}
export type Commands = ReturnType<typeof useCommands>;
const EYES: Record<Eye, string> = { OD: ", right eye", OS: ", left eye", OU: ", both eyes", NA: "" };
export const entry = (r: Entry) => r.do === "allergy" ? `allergy to ${r.substance}${r.reaction ? ` (${r.reaction})` : ""}` : r.do === "medicine" ? `${r.name}${EYES[r.eye]}${r.sig ? `, ${r.sig}` : ""}` : `${r.description}${EYES[r.eye]}`;
export const about = (p: { dob?: string; phone?: string | null }) => [p.dob && `born ${p.dob.slice(5, 7)}/${p.dob.slice(8, 10)}/${p.dob.slice(0, 4)}`, p.phone].filter(Boolean).join(" · ");

/** One arrival, one visit: a patient who is checked in to this doctor already gets that visit, never a second one beside it. */
export async function startVisit(pid: string, me: Role): Promise<string> {
  const [now, who] = await Promise.all([api<any[]>("/encounters"), api("/auth/me")]), mine = now.find((e) => e.patient_id === pid && e.provider_id === who.user_id && !over(e)), at = me === "technician" ? "/intake?id=" : "/visit?id=";
  return at + (mine ?? (await api("/encounters", { body: { patient_id: pid } }))).encounter_id;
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
