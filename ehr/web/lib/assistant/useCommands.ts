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
import { command, namesIn, without, type Cmd, type Eye, type Place } from "./commands";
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
  | { is: "task"; p: Patient | null; role: Of<"task">["role"]; title: string }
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

/** otherwise: what is done with the words when they were no command after all (nobody has that name). Undefined: this page has nothing else to offer. */
export function useCommands(o: { me: Role | null; here: Here | null; /** the open visit on the screen */ visit?: boolean; otherwise?: (words: string, how: How) => void }) {
  const [card, setCard] = useState<Card | null>(null), n = useRef(0), now = useRef(o); now.current = o;
  const shown = useRef(card); shown.current = card;
  const put = (mine: number, x: any) => { if (mine === n.current) setCard({ n: mine, words: "", ...x }); };
  const close = () => { n.current++; setCard(null); };
  // an entry that was read and not pressed stands nowhere else
  const waits = card?.is === "add" && !card.done ? `Not added to the chart yet: ${card.rows.map((r) => (r.do === "allergy" ? r.substance : r.do === "medicine" ? r.name : r.description)).join(", ")}, for ${nameOf(card.p)}.` : card?.is === "task" ? `Not sent yet: “${card.title}”.` : "";
  const waiting = useRef(waits); waiting.current = waits;
  useEffect(() => askBeforeLeaving(() => (waiting.current ? `${waiting.current} Leave anyway?` : "")), []);
  useEffect(() => () => { n.current++; }, []);

  /** False: no command. Else it is dealt with, and the answer stands in `card`. */
  const tell = (words: string, how: How = "typed"): boolean => {
    const { me, visit } = now.current; if (!me) return false;
    const all = command(words, { today: local(), visit }); if (!all) return false;
    const mine = ++n.current, c = all[0], say = (...lines: string[]) => put(mine, { is: "say", words, lines }), may = ROLE(me), still = untouched();
    put(mine, { is: "busy", words });
    const stop = (x: unknown) => { still(); put(mine, { is: "say", words, lines: [errText(x)], bad: true }); };
    if (c.do === "help") { still(); put(mine, { is: "help", words }); return true; }
    if (c.do === "page") { still();
      if (!NAV[me].some(([h]) => h === c.path) && !MORE[c.path]?.includes(me)) say("That page is not open to your role.");
      else if (location.pathname.replace(/\/$/, "").endsWith(c.path)) say("You are on that page.");
      else { close(); leaveTo(c.path); }
      return true; }
    if (c.do === "register") { still(); const to = () => { close(); leaveWith("/patients", { to: "register", text: c.text }); }; if (!may.front) say("The front desk registers patients."); else if (how === "typed") to(); else put(mine, { is: "say", words, lines: ["Register a new patient?"], acts: [{ label: c.text ? `Open the form with “${c.text}”` : "Open the form", main: true, go: to }] }); return true; }
    if (c.do === "task") { still(); void task(mine, words, c).catch(stop); return true; }
    void whose(mine, words, c.who, how, c.do, still, (p, pressed) => act(mine, words, all, p, pressed)).catch(stop);
    return true;
  };

  /** The patient who is meant, by name or on the screen. `then` runs at once when there is no doubt; `pressed`: somebody has just chosen the name. */
  async function whose(mine: number, words: string, who: string, how: How, what: Cmd["do"], still: () => boolean, then: (p: Patient, pressed: boolean) => unknown) {
    const { here, visit, otherwise } = now.current, me = here as Patient | null, pick = (p: Patient) => { if (mine === n.current) { put(mine, { is: "busy", words }); void Promise.resolve(then(p, true)).catch((x) => put(mine, { is: "say", words, lines: [errText(x)], bad: true })); } };
    if (!who) { still(); return me ? then(me, false) : put(mine, { is: "who", words, none: "Which patient?", rows: [], pick }); }
    const { rows, sure } = await find(who); if (mine !== n.current) return;
    const moved = !still(), one = sure.length === 1 ? sure[0] : null;
    // going somewhere by itself: typed, one patient, and nothing was pressed or typed since
    if (one && (what !== "open" && what !== "book" && what !== "register" && what !== "call" ? true : how === "typed" && !moved)) return then(one, false);
    if (!rows.length && otherwise && (visit || (me || clinicAsk(words, true)) && (what === "open" || what === "checkin" || what === "call"))) { close(); return otherwise(words, how); }      // no name after all: "find any retinal tear"
    const list = [...(sure.length ? sure : rows)].sort((a, b) => Number(b.patient_id === me?.patient_id) - Number(a.patient_id === me?.patient_id));
    put(mine, { is: "who", words, rows: list.slice(0, 12), pick, none: !rows.length ? `No patient is called “${who}”.` : one ? "Is it this patient?" : sure.length ? `${list.length > 12 ? "The first 12 of several patients" : `${list.length} patients`} with that name. Which one?` : `Nobody is called exactly “${who}”. Is it one of these?`,
      ...(!rows.length && ROLE(now.current.me!).front && /^\p{L}{2}/u.test(who) && { other: { label: `Register “${who}” as a new patient`, go: () => { close(); leaveWith("/patients", { to: "register", text: who }); } } }),
      ...(otherwise && me && what === "open" && { other: { label: `Look it up in ${me.first_name}’s record instead`, go: () => { close(); otherwise(words, how); } } }) });
  }

  async function act(mine: number, words: string, all: Cmd[], p: Patient, pressed: boolean): Promise<unknown> {
    const me = now.current.me!, may = ROLE(me), c = all[0], name = nameOf(p), say = (lines: string[], acts?: Act[]) => put(mine, { is: "say", words, lines, acts });
    const away = (path: string, x?: Parameters<typeof leaveWith>[1]) => { close(); leaveWith(path, x); };
    if (c.do === "open") return open(mine, words, c, p, away, say);
    if (c.do === "book") return may.front ? away("/schedule", { to: "book", p, day: c.day, time: c.time, reason: c.reason, doctor: c.doctor }) : say(["The front desk books visits."]);
    if (c.do === "call") return me === "provider" ? say([`Calls are written down on ${name}’s page by whoever is on the phone. To ask them: “Tell the front desk to call ${name}”.`]) : DEMO ? say([`${NOT_HERE} In the EHR this opens ${name}’s page with the words filled in, and one press sends them to the doctors.`]) : may.front ? away(`/patient?id=${p.patient_id}`, { to: "call", patient_id: p.patient_id, said: c.said }) : say(["The front desk writes calls down."]);
    if (c.do === "walkin") return !may.clinical || me === "admin" ? say(["A doctor or a technician starts a visit. The front desk books the patient and checks them in."]) : say([`Start a visit for ${name} today?`, about(p)], [{ label: `Start a visit for ${name}`, main: true, go: () => startVisit(p.patient_id, me).then((path) => away(path)).catch((x) => put(mine, { is: "say", words, lines: [errText(x)], bad: true })) }]);
    if (c.do === "move" || c.do === "cancel" || c.do === "checkin") {
      if (!may.front) return say(["The front desk does that."]);
      const today = local(), rows: any[] = c.do === "checkin" ? (await api<any[]>(`/appointments?day=${today}`)).filter((a) => a.patient_id === p.patient_id && a.status === "scheduled") : ((await api<any>(`/patients/${p.patient_id}`)).appointments ?? []).filter((a: any) => a.status === "scheduled" && local(new Date(a.starts_at)) >= today).sort((a: any, b: any) => String(a.starts_at).localeCompare(String(b.starts_at)));
      if (!rows.length) return say([c.do === "checkin" ? `${name} has no booking today that is waiting for a check-in.` : `${name} has no booking ahead.`], [{ label: `Book ${name}`, go: () => away("/schedule", { to: "book", p }) }]);
      const row = (a: any) => ({ ...p, ...a, first_name: p.first_name, last_name: p.last_name });
      return put(mine, { is: "booked", words, p, what: c.do, rows, pick: async (a: any) => {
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

  async function open(mine: number, words: string, c: Of<"open">, p: Patient, away: (path: string, x?: Parameters<typeof leaveWith>[1]) => void, say: (lines: string[], acts?: Act[]) => void) {
    const me = now.current.me!, may = ROLE(me), chart = `/patient?id=${p.patient_id}`, then = c.then ? { to: "ask" as const, patient_id: p.patient_id, words: c.then } : undefined, name = nameOf(p), what: Place = c.what;
    const no = (text: string) => say([text], [{ label: `Open ${p.first_name}’s chart`, go: () => away(chart) }]);
    if (what === "statement") return DEMO ? no(`Statements on paper are not in this demo.`) : may.money ? away(`/statement?id=${p.patient_id}`) : no("The front desk and the biller print statements.");
    if (what === "record") return DEMO ? no("A copy of the record is not in this demo.") : may.front ? away(`/record?id=${p.patient_id}`) : no("The front desk makes copies of the record.");
    if (what === "account") return may.money ? away(`${chart}#account`) : no("The front desk and the biller see payments.");
    if (what === "summary") {
      if (DEMO || !may.front) return no(DEMO ? "The page the patient takes home is not in this demo." : "The front desk prints that page.");
      const last = ((await api<any>(`/patients/${p.patient_id}`)).encounters as any[]).filter((e) => ["signed", "billed"].includes(e.status)).sort((a, b) => String(b.date_of_service).localeCompare(String(a.date_of_service)))[0];
      return last ? away(`/summary?id=${last.encounter_id}`) : no(`${name} has no signed visit, so there is no page to take home yet.`);
    }
    if (what === "chart" || !["provider", "technician"].includes(me)) return away(chart, then);
    const today = (await api<any[]>("/encounters")).filter((e) => e.patient_id === p.patient_id && e.status !== "cancelled" && !e.left_unseen), e = today.find((x) => !over(x)) ?? (what === "visit" ? today[0] : undefined);
    if (mine !== n.current) return;
    if (e) return away((me === "technician" && !over(e) ? "/intake?id=" : "/visit?id=") + e.encounter_id, then);
    if (what === "") return away(chart, then);
    return say([`${name} has no visit today.`], [{ label: `Open ${p.first_name}’s chart`, go: () => away(chart), main: true }, { label: "Start a visit now", go: () => startVisit(p.patient_id, me).then((path) => away(path)).catch((x) => put(mine, { is: "say", words, lines: [errText(x)], bad: true })) }]);
  }

  /** "Tell the front desk to call Nora about her glasses": the patient who is named in it, else the one on the screen. */
  async function task(mine: number, words: string, c: Of<"task">) {
    const { here } = now.current; let p = here as Patient | null;
    const with1 = (x: Patient | null) => put(mine, { is: "task", words, p: x, role: c.role, title: c.title });
    for (const q of c.names) {
      const { sure } = await find(q); if (mine !== n.current) return; if (!sure.length) continue;
      const mineToo = here && sure.find((x) => x.patient_id === here.patient_id); if (mineToo && sure.length === 1) { p = mineToo; break; }
      if (sure.length === 1) { p = sure[0]; break; }
      return put(mine, { is: "who", words, none: `Several patients are called “${q}”. Whom is it about?`, rows: sure.slice(0, 12), pick: (x: Patient) => with1(x), other: { label: "About no patient", go: () => with1(null) } });
    }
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
    try { await api("/tasks", { body: { role: c.role, title: title.trim(), patient_id: p?.patient_id ?? null } }); put(c.n, { is: "say", words: c.words, lines: [`On the task list of ${ROLES[c.role]} now: “${title.trim()}”${p ? `, for ${nameOf(p)}` : ""}.`] }); if (p) chartChanged(p.patient_id); return ""; }
    catch (x) { return `Not sent: ${errText(x)}`; }
  };
  return { card, tell, elsewhere, close, add, send, waits, about: (p: Patient | null) => { const c = shown.current; if (c?.is === "task") put(c.n, { ...c, p }); } };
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
/** May a patient be named in these words? Then `named` asks the server. */
export const mayName = (words: string) => namesIn(words, true).length > 0;
/** Patients who are named in a question, other than the one on the screen: "What was Otto's last pressure?" in Nora's chart must not be answered with Nora's. */
export async function named(words: string, here: Here | null): Promise<{ who: string; sure: Patient[] } | null> {
  const plain = words.replace(/\b(?:dr|doctor|prof)\.?\s+[\p{L}'’-]+(?:\s+\p{Lu}[\p{L}'’-]+)?/giu, " "), own = here ? `${here.first_name} ${here.last_name}`.toLowerCase() : "";
  for (const who of namesIn(plain, !!here)) {
    if (own && who.toLowerCase().split(/\s+/).every((w) => own.split(/[\s-]+/).some((x) => x.startsWith(w) || w === `${x}s`))) continue;
    const { sure } = await find(who); if (sure.length && !sure.some((p) => p.patient_id === here?.patient_id)) return { who, sure };
  }
  return null;
}
