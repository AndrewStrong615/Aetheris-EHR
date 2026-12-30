"use client";
// What the assistant shows for something it was told to do (lib/assistant/useCommands.ts): the patient to choose, or the entry to check and add. Every button says what it does and for whom.
import { useEffect, useRef, useState } from "react";
import { PatientPicker, Who } from "@/components/PatientPicker";
import { noRepeat } from "@/lib/keys";
import type { Patient } from "@/lib/people";
import { clock } from "@/lib/time";
import { noEye, type Eye } from "@/lib/assistant/commands";
import { about, entry, nameOf, ROLES, type Commands, type Entry } from "@/lib/assistant/useCommands";
import { CLOSE, Round } from "../encounter/Assistant";
import "./bar.css";

export const EXAMPLES = ["Open Nora Examplewood", "Book Nora next Tuesday at 10:30 for a pressure check", "Add an allergy to sulfa (hives) for Nora", "Nora takes latanoprost at bedtime, both eyes", "Tell the front desk to call Nora about her glasses", "Check in Nora", "Move Nora’s appointment to Friday", "Register Maria Garcia 3/14/1950", "Open the schedule"];
const EYES: [Eye, string][] = [["OD", "Right"], ["OS", "Left"], ["OU", "Both"], ["NA", "No eye"]];
const day = (s: string) => new Date(s).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });

export function Cards({ c, off, examples }: { c: Commands; /** something else is being saved */ off?: boolean; examples?: (words: string) => void }) {
  const card = c.card, box = useRef<HTMLElement>(null);
  // the pressed button is gone: with the cursor nowhere the next letter would be a shortcut of the page (J, K = another patient)
  useEffect(() => { if (card && card.is !== "busy" && (!document.activeElement || document.activeElement === document.body)) box.current?.focus({ preventScroll: true }); }, [card?.n, card?.is]);
  if (!card) return <div className="sr" role="status" />;
  const words = card.words && <p className="q small muted">You said: “{card.words}”</p>;
  return <section ref={box} tabIndex={-1} className="cmd" aria-label="The assistant" onKeyDown={(e) => { noRepeat(e); if (e.key.length === 1 && e.key !== " " && !e.ctrlKey && !e.metaKey && !e.altKey && !/^(INPUT|TEXTAREA|SELECT)$/.test((e.target as Element).tagName)) e.preventDefault(); }} data-testid="cmd" data-is={card.is}>
    <Round d={CLOSE} name="Close" onClick={c.close} data-testid="cmd-close" />
    {card.is === "busy" && <p className="muted" role="status">One moment…</p>}
    {card.is === "help" && <Help examples={examples} />}
    {card.is === "say" && <div role={card.bad ? "alert" : "status"}>{card.lines.map((l, i) => <p key={l} className={i ? "muted" : "ans" + (card.bad ? " bad" : "")} data-testid="cmd-line">{l}</p>)}</div>}
    {card.is === "say" && !!card.acts?.length && <p className="acts">{card.acts.map((a) => <Press key={a.label} label={a.label} main={a.main} go={a.go} />)}</p>}
    {card.is === "who" && <><p className="ans" role="status" data-testid="cmd-line">{card.none}</p>
      {card.rows.length > 0 && <ul className="people">{card.rows.map((p) => <li key={p.patient_id}><button onClick={(e) => { if (e.detail < 2) card.pick(p); }} data-testid="cmd-pick" data-patient={p.patient_id}><Who p={p} /></button></li>)}</ul>}
      {card.other && <p className="acts"><button className="mini" onClick={card.other.go} data-testid="cmd-other">{card.other.label}</button></p>}
      {!card.rows.length && <PatientPicker find action="Choose" onPick={card.pick} />}</>}
    {card.is === "booked" && <><p className="ans" data-testid="cmd-line">{{ move: "Move which booking of", cancel: "Cancel which booking of", checkin: "Check in" }[card.what]} {nameOf(card.p)}? <span className="muted small">{about(card.p)}</span></p>
      <ul className="people">{card.rows.map((a) => <li key={a.appointment_id}><Press label={`${{ move: "Move", cancel: "Cancel", checkin: "Check in" }[card.what]}: ${day(a.starts_at)}, ${clock(a.starts_at)}${a.reason ? ` · ${a.reason}` : ""}`} go={() => card.pick(a)} /></li>)}</ul></>}
    {card.is === "add" && <Add key={card.n} c={c} p={card.p} first={card.rows} off={off} />}
    {card.is === "task" && <Task key={card.n} c={c} p={card.p} role={card.role} first={card.title} not={card.not} off={off} />}
    {c.hint && <p className="warn" role="alert" data-testid="cmd-hint">{c.hint}</p>}
    {c.held && <p className="bad" role="alert" data-testid="cmd-held">{c.held.trim() ? `“${c.held}” was not done. ` : ""}First decide about this: press one of the two buttons.</p>}
    {words}
  </section>;
}
export const Help = ({ examples }: { examples?: (words: string) => void }) => <div data-testid="cmd-help"><p className="ans">I open patients and pages, fill in forms and add to a chart. For example:</p>
  <ul>{EXAMPLES.map((e) => <li key={e}>{examples ? <button className="mini" onClick={() => examples(e)}>{e}</button> : e}</li>)}</ul>
  <p className="muted small">On a patient’s page “her” and “him” mean that patient. Nothing is stored before you press the button that says so.</p></div>;

/** One press, one action: a second press while it runs does nothing. */
function Press({ label, main, go, off, id = "cmd-act" }: { label: string; main?: boolean; go: () => unknown; off?: boolean; id?: string }) {
  const [busy, setBusy] = useState(false), here = useRef(true); useEffect(() => { here.current = true; return () => { here.current = false; }; }, []);
  return <button className={main ? "primary" : undefined} disabled={busy || off} onClick={async (e) => { if (e.detail > 1) return; setBusy(true); try { await go(); } finally { if (here.current) setBusy(false); } }} data-testid={id}>{busy ? "One moment…" : label}</button>;
}

/** What goes onto the lists of the chart: read from the words, corrected here, stored by the one button. */
function Add({ c, p, first, off }: { c: Commands; p: Patient; first: Entry[]; off?: boolean }) {
  const [rows, setRows] = useState(first), [eyes, setEyes] = useState<(Eye | "")[]>(first.map((r) => (r.do === "allergy" ? "NA" : r.eye !== "NA" ? r.eye : r.do === "problem" || noEye(r) ? "NA" : ""))), [err, setErr] = useState("");
  // some were stored before one failed: only what is left stands here
  useEffect(() => { if (first.length < rows.length) { setEyes((e) => e.slice(e.length - first.length)); setRows((r) => r.slice(r.length - first.length)); } }, [first]);   // eslint-disable-line react-hooks/exhaustive-deps
  // what stands in the form is the entry: "for Ben" said now takes these words along, not the ones that were heard first
  const tell = (all: Entry[], at: (Eye | "")[]) => c.edit(all.map((r, i) => (r.do === "allergy" ? r : { ...r, eye: at[i] || "NA" })));
  const set = (i: number, x: object) => { setErr(""); const next = rows.map((r, k) => (k === i ? { ...r, ...x } as Entry : r)); setRows(next); tell(next, eyes); };
  const see = (i: number, k: Eye) => { setErr(""); const next = eyes.map((x, j) => (j === i ? k : x)); setEyes(next); tell(rows, next); };
  const what = { allergy: "allergies", medicine: "medication list (already takes it)", problem: "problem list" }[first[0].do], missing = rows.some((r) => !(r.do === "allergy" ? r.substance : r.do === "medicine" ? r.name : r.description).trim()), blind = rows.some((r, i) => r.do === "medicine" && !eyes[i]);
  return <form onSubmit={(e) => e.preventDefault()}>
    <p className="ans" data-testid="cmd-line">Add to the {what} of {nameOf(p)}? <span className="muted small">{about(p)}</span></p>
    {rows.map((r, i) => <div key={i} className="grid">
      {r.do === "allergy" ? <><label>Allergy to<input value={r.substance} maxLength={200} onChange={(e) => set(i, { substance: e.target.value })} data-testid="cmd-what" /></label><label>Reaction<input value={r.reaction} maxLength={200} placeholder="not said" onChange={(e) => set(i, { reaction: e.target.value })} data-testid="cmd-more" /></label></>
        : r.do === "medicine" ? <><label>Medicine<input value={r.name} maxLength={200} onChange={(e) => set(i, { name: e.target.value })} data-testid="cmd-what" /></label><label>How it is taken<input value={r.sig} maxLength={200} placeholder="not said" onChange={(e) => set(i, { sig: e.target.value })} data-testid="cmd-more" /></label></>
          : <label>Problem<input value={r.description} maxLength={200} onChange={(e) => set(i, { description: e.target.value })} data-testid="cmd-what" /></label>}
      {r.do !== "allergy" && <span className="eyes" role="group" aria-label="Eye">{EYES.map(([k, l]) => <button key={k} type="button" className="mini" aria-pressed={eyes[i] === k} onClick={() => see(i, k)} data-testid={`cmd-eye-${k}`}>{l}</button>)}</span>}
    </div>)}
    {err && <p className="bad" role="alert" data-testid="cmd-err">{err}</p>}
    <p className="acts"><Press main id="cmd-add" off={off || missing || blind} label={missing ? "First: fill in the empty box" : blind ? "First: which eye?" : `Add for ${nameOf(p)}: ${rows.map((r, i) => entry(r.do === "allergy" ? r : { ...r, eye: eyes[i] || "NA" })).join(" and ")}`} go={async () => setErr(await c.add(rows.map((r, i) => (r.do === "allergy" ? r : { ...r, eye: eyes[i] || "NA" }))))} /> <button type="button" onClick={c.close} data-testid="cmd-cancel">Don’t add</button></p>
  </form>;
}

function Task({ c, p, role, first, not, off }: { c: Commands; p: Patient | null; role: keyof typeof ROLES; first: string; not?: string; off?: boolean }) {
  const [title, setTitle] = useState(first), [err, setErr] = useState(""), [choose, setChoose] = useState(false);
  return <form onSubmit={(e) => e.preventDefault()}>
    <p className="ans" data-testid="cmd-line">A task for {ROLES[role]}?</p>
    <div className="grid"><label>What<input value={title} maxLength={300} onChange={(e) => { setErr(""); setTitle(e.target.value); }} data-testid="cmd-what" /></label></div>
    <p>{p ? <>About <b>{nameOf(p)}</b> <span className="muted">{about(p)}</span></> : not ? <>No patient is called “{not}”, so this is about no patient.</> : "About no patient."} {!choose && <button type="button" className="mini" onClick={() => setChoose(true)} data-testid="cmd-about">{p ? "Another patient" : "Choose a patient"}</button>} {p && <button type="button" className="mini" onClick={() => c.about(null)}>No patient</button>}</p>
    {choose && <PatientPicker find action="Choose" onPick={(x) => { c.about(x); setChoose(false); }} />}
    {err && <p className="bad" role="alert" data-testid="cmd-err">{err}</p>}
    <p className="acts"><Press main id="cmd-add" off={off || title.trim().length < 3} label={`Send to ${ROLES[role]}${p ? `, about ${nameOf(p)}` : ""}`} go={async () => setErr(await c.send(title, p))} /> <button type="button" onClick={c.close} data-testid="cmd-cancel">Don’t send</button></p>
  </form>;
}
