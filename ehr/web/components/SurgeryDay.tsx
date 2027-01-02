"use client";
// The forms of the day of an operation (page app/surgery/day, rules backend/app/surgery_day.py). Nothing that is a fact is answered in advance. The time is "now" unless somebody writes another one.
// Before something is saved that the chart or the day speaks against, the server answers with lines to read (409 "look"); the second press says that they were read. At the time-out a stop needs a reason as well.
import { Fragment, useEffect, useState } from "react";
import { errText } from "@/lib/api";
import { born } from "@/lib/people";
import { dateWords } from "@/lib/time";
import { useUnsaved } from "@/lib/unsaved";
import type { DayEntry, SurgeryDay, ToRead } from "@/lib/surgery";
import { Tray } from "@/components/OperativeNote";
import { Word } from "@/components/list/Rows";

export type Write = (body: Record<string, any> & { part: string }, said: string) => Promise<void>;
/** was: the entry that is corrected. now(): the clinic's clock, null when the day is over. changed(): true = somebody else has written meanwhile; the page says so and is read again. */
/** The public demo has no wristband to look at. */
const Wrist = ({ d }: { d: SurgeryDay }) => process.env.NEXT_PUBLIC_DEMO === "1" ? <p className="muted small">In this demo the wristband says {born(d.patient.dob)}, and the {d.operation.eye === "OD" ? "right" : "left"} eye is marked.</p> : null;
type All = { d: SurgeryDay; write: Write; changed: (x: any) => Promise<boolean>; now: () => string | null; was?: DayEntry; close?: () => void };
const SIDES = [["OD", "Right eye"], ["OS", "Left eye"]] as const;
/** A whole number that was typed: null = left empty, undefined = not a number. */
const whole = (s: string) => (!s.trim() ? null : /^\d{1,4}$/.test(s.trim()) ? Number(s) : undefined);
const t = (s: string) => s.trim() || null, str = (x: any) => (x == null ? "" : String(x));

/** What every form here has: the time, a remark, what is corrected, the lines to read, and the press that saves. */
function useEntry(a: All, part: string, name: string) {
  const late = a.now() === null, [at, setAt] = useState<string | null>(a.was ? a.was.content.at : late ? "" : null), [note, setNote] = useState<string | null>(a.was?.content.note ?? null), [reason, setReason] = useState("");
  const [look, setLook] = useState<{ lines: ToRead[]; message: string; stops: boolean } | null>(null), [stop, setStop] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [despite, setDespite] = useState(""), { mark } = useUnsaved();
  const touched = () => { setLook(null); setStop(""); setErr(""); };
  const send = async (body: object, said: string) => { if (busy) return; const time = at ?? a.now(); if (!time) { setAt(""); return setErr("Write the time, please."); }
    setBusy(true); setErr(""); setStop("");
    try { await a.write({ part, at: time, note: t(note ?? ""), ...(a.was ? { corrects: a.was.entry_id, reason: reason.trim() } : {}), seen: look?.lines.map((x) => x.text) ?? [], ...(look?.stops && part === "timeout" ? { despite: despite.trim() } : {}), ...body }, said); mark(part, ""); setLook(null); setAt(late ? "" : null); setNote(null); setBusy(false); return true; }
    catch (x: any) { const c = x?.detail?.code; if (c === "look") setLook(x.detail); else if (c === "stop") { setStop(x.detail.message); setLook(null); } else { setLook(null); if (!await a.changed(x)) setErr(errText(x)); } setBusy(false); } };
  const typed = (yes: boolean) => useEffect(() => { mark(part, yes || !!note && note !== (a.was?.content.note ?? null) ? `${name} is not saved yet. Leave and lose what you typed?` : ""); return () => mark(part, ""); }, [yes, note]);
  /** Time and remark: one quiet line until somebody needs them. */
  const more = <div className="small2">{at === null ? <Word act={{ label: "Another time than now", off: busy, run: () => setAt("") }} /> : <label>Time<input type="time" value={at} onChange={(e) => { setAt(e.target.value); touched(); }} disabled={busy} /></label>}
    {note === null ? <Word act={{ label: "Add a remark", off: busy, run: () => setNote("") }} /> : <label className="wide">Remark<input value={note} maxLength={1000} onChange={(e) => setNote(e.target.value)} disabled={busy} /></label>}</div>;
  const read = <>{stop && <div className="callout bad" role="alert" data-testid="day-stop"><b>{stop}</b></div>}
    {look && <div className="callout" role="alert" data-testid="day-look"><b>{look.message}</b><ul>{look.lines.map((x) => <li key={x.text} className={x.level === "stop" ? "bad" : ""}><b>{x.what}:</b> {x.text}</li>)}</ul>
      {look.stops && part === "timeout" && <label>Why does it go on all the same?<input value={despite} maxLength={500} onChange={(e) => setDespite(e.target.value)} disabled={busy} /></label>}</div>}
    {err && <p className="bad" role="alert">{err}</p>}</>;
  const fixing = a.was && <label>What is corrected?<input value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} disabled={busy} /></label>;
  /** The button, and why it cannot be pressed yet. */
  const button = (label: string, missing: (string | false)[], plain = false) => { const no = [...missing, at === "" && "the time", a.was && reason.trim().length < 3 && "what is corrected", look?.stops && part === "timeout" && despite.trim().length < 3 && "why it goes on"].filter(Boolean);
    return <div className="acts2"><button className={plain ? "" : "primary"} disabled={busy || no.length > 0}>{busy ? "Saving..." : look ? "Read, save it" : a.was ? "Save the correction" : label}</button>{a.close && <Word act={{ label: "Cancel", run: a.close, off: busy }} />}{no.length > 0 && <span className="muted small">Still missing: {no.join(", ")}.</span>}</div>; };
  return { send, typed, more, read, fixing, button, busy, touched, looking: !!look };
}

type Nums = { sys: string; dia: string; pulse: string; spo2: string; sugar: string };
const NAMES: [keyof Nums, string][] = [["sys", "Blood pressure, upper"], ["dia", "lower"], ["pulse", "Pulse"], ["spo2", "Oxygen (%)"], ["sugar", "Blood sugar"]];
const numsOf = (c?: Record<string, any>): Nums => Object.fromEntries(NAMES.map(([k]) => [k, str(c?.[k])])) as Nums;
const readNums = (n: Nums) => Object.fromEntries(NAMES.map(([k]) => [k, whole(n[k])])), badNums = (n: Nums) => NAMES.some(([k]) => whole(n[k]) === undefined) && "whole numbers in the boxes";
const NumBoxes = ({ n, set, off }: { n: Nums; set: (n: Nums) => void; off: boolean }) => <div className="nums">{NAMES.map(([k, label]) => <label key={k}>{label}<input inputMode="numeric" value={n[k]} maxLength={4} autoComplete="off" onChange={(e) => set({ ...n, [k]: e.target.value })} disabled={off} /></label>)}</div>;

export function ArrivalForm(a: All) {
  const c = a.was?.content, e = useEntry(a, "arrival", "The arrival"), start = { birthday: "", says: c?.says ?? null, marked: (c ? c.marked ?? "no" : null) as string | null, ate: str(c?.ate), drank: str(c?.drank), escort: str(c?.escort) };
  const [f, setF] = useState(start), [n, setN] = useState(numsOf(c)), set = (x: Partial<typeof start>) => { setF({ ...f, ...x }); e.touched(); }, food = a.d.kind !== "topical";
  e.typed(JSON.stringify(f) !== JSON.stringify(start) || JSON.stringify(n) !== JSON.stringify(numsOf(c)));
  return <form data-testid="arrival-form" onSubmit={(x) => { x.preventDefault(); void e.send({ birthday: f.birthday || null, says: f.says, marked: f.marked === "no" ? null : f.marked, ate: f.ate || null, drank: f.drank || null, escort: t(f.escort), ...readNums(n) }, "The arrival is written down."); }}>
    <label className="short">Birthday on the wristband<input type="date" min="1900-01-01" value={f.birthday} onChange={(x) => set({ birthday: x.target.value })} disabled={e.busy} /></label><Wrist d={a.d} />
    <fieldset><legend>“Which eye is operated on today?” The patient says</legend><Tray label="The patient says" of={SIDES} is={f.says} set={(says) => set({ says })} off={e.busy} /></fieldset>
    <fieldset><legend>Marked with the pen</legend><Tray label="Marked with the pen" of={[...SIDES, ["no", "Not marked yet"]]} is={f.marked} set={(marked) => set({ marked })} off={e.busy} /></fieldset>
    <div className="fields three">{food && <><label>Last ate at<input type="time" value={f.ate} onChange={(x) => set({ ate: x.target.value })} disabled={e.busy} /></label><label>Last drank at<input type="time" value={f.drank} onChange={(x) => set({ drank: x.target.value })} disabled={e.busy} /></label></>}
      <label>Who takes them home<input value={f.escort} maxLength={120} placeholder="Name, phone" onChange={(x) => set({ escort: x.target.value })} disabled={e.busy} /></label></div>
    <NumBoxes n={n} set={(x) => { setN(x); e.touched(); }} off={e.busy} />{e.more}{e.fixing}{e.read}
    {e.button("Save the arrival", [!a.was && f.birthday < "1900" && "the birthday", !f.says && "what the patient says", !f.marked && "the mark", badNums(n)])}</form>;
}

const KINDS = [["topical", "Topical"], ["block", "Block"], ["sedation", "Sedation"], ["general", "General"]] as const, ASA = ["1", "2", "3", "4", "5"].map((x) => [x, x] as const);
export function AnesthesiaForm(a: All) {
  const c = a.was?.content, e = useEntry(a, "anesthesia", "The anesthesia"), start = { kind: (c?.kind ?? null) as string | null, asa: c ? str(c.asa) : null as string | null, airway: c?.airway ? str(c.airway) : null as string | null, exam: str(c?.exam), earlier: str(c?.earlier), agreed: !!c?.agreed };
  const [f, setF] = useState(start), set = (x: Partial<typeof start>) => { setF({ ...f, ...x }); e.touched(); };
  e.typed(JSON.stringify(f) !== JSON.stringify(start));
  return <form data-testid="anesthesia-form" onSubmit={(x) => { x.preventDefault(); void e.send({ kind: f.kind, asa: Number(f.asa), airway: f.airway ? Number(f.airway) : null, exam: t(f.exam), earlier: t(f.earlier), agreed: f.agreed }, "The anesthesia is written down."); }}>
    <fieldset><legend>Kind{a.d.operation.anesthesia && !a.was ? `, planned: ${KINDS.find(([k]) => k === a.d.operation.anesthesia)![1].toLowerCase()}` : ""}</legend><Tray label="Kind of anesthesia" of={KINDS} is={f.kind as any} set={(kind) => set({ kind })} off={e.busy} /></fieldset>
    <div className="trays"><fieldset><legend>ASA class</legend><Tray label="ASA class" of={ASA} is={f.asa} set={(asa) => set({ asa })} off={e.busy} /></fieldset>
      <fieldset><legend>Airway (Mallampati)</legend><Tray label="Airway (Mallampati)" of={ASA.slice(0, 4)} is={f.airway} set={(airway) => set({ airway })} off={e.busy} /></fieldset></div>
    <div className="fields"><label>Heart and lungs<input value={f.exam} maxLength={1000} onChange={(x) => set({ exam: x.target.value })} disabled={e.busy} /></label><label>Earlier anesthesia, and how it went<input value={f.earlier} maxLength={1000} onChange={(x) => set({ earlier: x.target.value })} disabled={e.busy} /></label></div>
    <label className="tick"><input type="checkbox" checked={f.agreed} onChange={(x) => set({ agreed: x.target.checked })} disabled={e.busy} /> Plan and risks explained, the patient agrees</label>
    {e.more}{e.fixing}{e.read}{e.button("Save the anesthesia", [!f.kind && "the kind", !f.asa && "the ASA class"])}</form>;
}

export function TimeOutForm(a: All) {
  const c = a.was?.content, e = useEntry(a, "timeout", "The time-out"), start = { birthday: "", eye: null as "OD" | "OS" | null, present: str(c?.present) };
  const [f, setF] = useState(start), set = (x: Partial<typeof start>) => { setF({ ...f, ...x }); e.touched(); };
  e.typed(JSON.stringify(f) !== JSON.stringify(start));
  return <form data-testid="timeout-form" onSubmit={(x) => { x.preventDefault(); void e.send({ birthday: f.birthday, eye: f.eye, present: f.present.trim() }, "The time-out is written down."); }}>
    <p className="muted">Everybody stops. Look at the wristband and at the mark once more.</p>
    <label className="short">Birthday on the wristband<input type="date" min="1900-01-01" value={f.birthday} onChange={(x) => set({ birthday: x.target.value })} disabled={e.busy} /></label><Wrist d={a.d} />
    <fieldset><legend>The marked eye</legend><Tray label="The marked eye" of={SIDES} is={f.eye} set={(eye) => set({ eye })} off={e.busy} /></fieldset>
    <label>Who is in the room<input value={f.present} maxLength={300} onChange={(x) => set({ present: x.target.value })} disabled={e.busy} /></label>
    {e.more}{e.fixing}{e.read}{e.button("Compare with the plan", [f.birthday < "1900" && "the birthday", !f.eye && "the marked eye", f.present.trim().length < 2 && "who is in the room"])}</form>;
}

const MOMENTS = [["in_room", "In the room"], ["anesthesia_start", "Anesthesia begun"], ["surgery_start", "Operation begun"], ["surgery_end", "Operation ended"], ["out_of_room", "Out of the room"]] as const, WAYS = [["drops", "Drops"], ["eye", "Into the eye"], ["iv", "Into a vein"], ["mouth", "By mouth"], ["other", "Other"]] as const;
/** Times, medicines and measurements: the next time is the black button, the two others stand as words beside it and open their boxes. */
export function InRoom(a: All) {
  const [form, setForm] = useState<"" | "drug" | "vitals" | "moment">(a.was ? a.was.part as any : ""), { ask } = useUnsaved(), have = new Set(a.d.entries.filter((e) => e.part === "moment").map((e) => e.content.what)), off = a.d.operation.status === "off";
  const last = MOMENTS.reduce((at, [k], i) => (have.has(k) ? i : at), -1), next = off ? undefined : MOMENTS.find(([k], i) => i > last && !(k === "anesthesia_start" && a.d.kind === "topical")), missed = off ? [] : MOMENTS.filter(([k], i) => i < last && !have.has(k) && !(k === "anesthesia_start" && a.d.kind === "topical"));
  const close = a.close ?? (() => { if (ask()) setForm(""); }), how = { ...a, close }, done = async (...x: Parameters<Write>) => { await a.write(...x); setForm(""); };
  if (form === "drug") return <DrugForm {...how} write={done} />;
  if (form === "vitals") return <VitalsForm {...how} write={done} />;
  if (a.was) return <MomentForm {...how} what={a.was.content.what} label={MOMENTS.find(([k]) => k === a.was!.content.what)![1]} />;
  return <div className="inroom">{next && <MomentForm key={next[0]} {...a} what={next[0]} label={next[1]} />}
    <div className="acts2"><Word act={{ label: "Give a medicine", run: () => ask() && setForm("drug") }} /><Word act={{ label: "Measure", run: () => ask() && setForm("vitals") }} /></div>
    {missed.length > 0 && <details><summary>A time that was left out</summary>{missed.map(([k, label]) => <MomentForm key={k} {...a} what={k} label={label} plain />)}</details>}</div>;
}

function MomentForm({ what, label, plain, ...a }: All & { what: string; label: string; plain?: boolean }) {
  const e = useEntry(a, "moment", label); e.typed(false);
  return <form data-testid={`moment-${what}`} onSubmit={(x) => { x.preventDefault(); void e.send({ what }, `${label}: written down.`); }}>{a.was && <b>{label}</b>}{e.more}{e.fixing}{e.read}{e.button(label, [], plain)}</form>;
}

function DrugForm(a: All) {
  const c = a.was?.content, e = useEntry(a, "drug", "The medicine"), start = { name: str(c?.name), dose: str(c?.dose), route: (c?.route ?? null) as string | null }, [f, setF] = useState(start), set = (x: Partial<typeof start>) => { setF({ ...f, ...x }); e.touched(); };
  e.typed(JSON.stringify(f) !== JSON.stringify(start));
  return <form data-testid="drug-form" onSubmit={(x) => { x.preventDefault(); void e.send({ name: f.name.trim(), dose: f.dose.trim(), route: f.route }, `${f.name.trim()} ${f.dose.trim()}: written down.`); }}>
    <div className="fields"><label>Medicine<input value={f.name} maxLength={120} autoFocus autoComplete="off" onChange={(x) => set({ name: x.target.value })} disabled={e.busy} /></label><label>Dose<input value={f.dose} maxLength={80} placeholder="1 mg, 2 drops" autoComplete="off" onChange={(x) => set({ dose: x.target.value })} disabled={e.busy} /></label></div>
    <Tray label="How it is given" of={WAYS} is={f.route as any} set={(route) => set({ route })} off={e.busy} />{e.more}{e.fixing}{e.read}{e.button("Compare and save", [f.name.trim().length < 2 && "the medicine", !f.dose.trim() && "the dose", !f.route && "how it is given"])}
    <p className="muted small">It is compared with the allergies and a few diseases first. Write it before it is given.</p></form>;
}

function VitalsForm(a: All) {
  const c = a.was?.content, e = useEntry(a, "vitals", "The measurement"), [n, setN] = useState(numsOf(c));
  e.typed(JSON.stringify(n) !== JSON.stringify(numsOf(c)));
  return <form data-testid="vitals-form" onSubmit={(x) => { x.preventDefault(); void e.send(readNums(n), "The measurement is written down."); }}><NumBoxes n={n} set={(x) => { setN(x); e.touched(); }} off={e.busy} />{e.more}{e.fixing}{e.read}{e.button("Save the numbers", [NAMES.every(([k]) => !n[k].trim()) && "a number", badNums(n)])}</form>;
}

export function ReleaseForm(a: All) {
  const e = useEntry(a, "release", "The release"); e.typed(false);
  return <form data-testid="release-form" onSubmit={(x) => { x.preventDefault(); void e.send({}, "The patient may go home."); }}>{e.more}{e.fixing}{e.read}{e.button("The patient may go home", [])}</form>;
}

export function HomeForm(a: All) {
  const c = a.was?.content, e = useEntry(a, "home", "Going home"), came = a.d.entries.find((x) => x.part === "arrival")?.content.escort, start = { escort: str(c?.escort), pain: str(c?.pain), told: !!c?.told }, [f, setF] = useState(start), set = (x: Partial<typeof start>) => { setF({ ...f, ...x }); e.touched(); };
  e.typed(JSON.stringify(f) !== JSON.stringify(start));
  const pain = whole(f.pain);
  return <form data-testid="home-form" onSubmit={(x) => { x.preventDefault(); void e.send({ escort: t(f.escort), pain, told: f.told }, "Gone home: written down."); }}>
    <div className="fields"><label>Goes home with<input value={f.escort} maxLength={120} placeholder={came ? `At the arrival: ${came}` : ""} onChange={(x) => set({ escort: x.target.value })} disabled={e.busy} />{came && !f.escort && <Word act={{ label: `${came} is here`, off: e.busy, run: () => set({ escort: came }) }} />}</label><label>Pain, 0 to 10<input inputMode="numeric" maxLength={2} value={f.pain} onChange={(x) => set({ pain: x.target.value })} disabled={e.busy} /></label></div>
    <label className="tick"><input type="checkbox" checked={f.told} onChange={(x) => set({ told: x.target.checked })} disabled={e.busy} /> Instructions explained and given in writing</label>
    {e.more}{e.fixing}{e.read}{e.button("Gone home", [(pain === undefined || (pain ?? 0) > 10) && "pain from 0 to 10"])}</form>;
}

/** What was written, each entry with the two steps that are needed rarely. */
export function Lines({ entries, can, fix, back }: { entries: DayEntry[]; can: boolean; fix: (e: DayEntry) => void; back: (e: DayEntry, reason: string) => Promise<void> }) {
  const [of, setOf] = useState(""), [away, setAway] = useState(""), [why, setWhy] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const go = async (e: DayEntry) => { setBusy(true); setErr(""); try { await back(e, why.trim()); setAway(""); setWhy(""); } catch (x) { setErr(errText(x)); } setBusy(false); };
  return <div className="entries">{entries.map((e) => { const on = of === e.entry_id, [first] = e.lines;
    return <div key={e.entry_id} className="entry" data-testid={`entry-${e.part}`}><dl>{e.lines.map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd className={k === "Given although" || k === "Went on because" ? "look" : ""}>{v}</dd></Fragment>)}</dl>
      <p className="muted small">{e.by}{e.reason && `. Corrected: ${e.reason}`}{e.late && `. Written on ${dateWords(e.late)}`}{can && <> <Word act={{ label: on ? "Close" : "Change", aria: `Change: ${first[0]} ${first[1]}`, open: on, run: () => { setOf(on ? "" : e.entry_id); setAway(""); } }} /></>}
        {on && <> <Word act={{ label: "Correct it", run: () => fix(e) }} /><Word act={{ label: "Take it back", run: () => { setAway(e.entry_id); setWhy(""); } }} /></>}</p>
      {on && away === e.entry_id && <form onSubmit={(x) => { x.preventDefault(); void go(e); }}><label>Why is it taken back?<input value={why} maxLength={300} autoFocus onChange={(x) => setWhy(x.target.value)} disabled={busy} /></label>{err && <p className="bad" role="alert">{err}</p>}<div className="acts2"><button disabled={busy || why.trim().length < 3}>{busy ? "Saving..." : "Take it back"}</button></div></form>}</div>; })}</div>;
}
