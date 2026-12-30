"use client";
// The assistant on every page of the EHR (Shell.tsx puts it under the page's head), for every role: open a patient, book, add to a chart, go to a page, by typing or by voice.
// On a patient's page it knows that patient (lib/assistant/here.ts); a doctor's questions are answered there from the record, elsewhere from the clinic's lists or from the record of the
// patient who is named. In an open visit the visit's own assistant stands in this place (encounter/Assistant.tsx): it also knows the dictation and the note.
// It is not the dictation: nothing said here goes into a note.
import { useEffect, useRef, useState } from "react";
import { DEMO, errText, type Role } from "@/lib/api";
import { clinicAsk } from "@/lib/assistant/clinic";
import { without } from "@/lib/assistant/commands";
import { handed } from "@/lib/assistant/handover";
import { useHere, type Here } from "@/lib/assistant/here";
import { nameOf, named, useCommands, type How } from "@/lib/assistant/useCommands";
import { forClinic, modeOf, saveMode, type Assist, type Mode } from "@/lib/assistant/useAssistant";
import { askChart } from "@/lib/encounter/adapter";
import { dialogOpen, shortcutBlocked } from "@/lib/keys";
import type { Patient } from "@/lib/people";
import { useDictation } from "@/lib/useDictation";
import { Answer, type Asked } from "../encounter/AskChart";
import { MIC, Round, SEND, SPARK, Svg } from "../encounter/Assistant";
import { ClinicAnswer, useClinic } from "../encounter/Clinic";
import { Menu, MenuItem } from "../encounter/Menu";
import { PatientPicker, Who } from "../PatientPicker";
import { Cards, Help } from "./Cards";
import "../encounter/encounter.css";

const NOBODY: string[] = [];
export function AssistantBar({ me, page }: { me: Role; page: string }) {
  const [mode, setMode] = useState<Mode>("off"); useEffect(() => setMode(modeOf()), []);
  const change = (m: Mode) => { saveMode(m); setMode(m); };
  return mode === "off" ? <div className="ws asstbar off" data-testid="assistant-bar" data-mode="off"><button className="mini" onClick={() => change("screen")} data-testid="bar-on"><Svg d={SPARK} /> Turn on the assistant</button></div> : <Bar me={me} page={page} off={() => change("off")} />;
}

type Choice = { words: string; rows: Patient[]; none: string } | null;
function Bar({ me, page, off }: { me: Role; page: string; off: () => void }) {
  const here = useHere(), doctor = me === "provider", today = page === "/worklist";
  const [q, setQ] = useState(""), [asked, setAsked] = useState<Asked | null>(null), [open, setOpen] = useState(false), [waits, setWaits] = useState(false), [note, setNote] = useState(""), [read, setRead] = useState(""), [err, setErr] = useState(""), [choice, setChoice] = useState<Choice>(null), [help, setHelp] = useState<"" | "asked" | "wanted">("");
  const n = useRef(0), root = useRef<HTMLDivElement>(null), box = useRef<HTMLInputElement>(null), shown = useRef("");
  const clinic = useClinic(null, today);
  const clear = () => { n.current++; clinic.close(); setOpen(false); setWaits(false); setErr(""); setRead(""); setNote(""); setChoice(null); setHelp(""); };

  // ---- questions: only a doctor's
  /** From the record of one patient, whose name stands in the answer. It is read anew for every question. */
  const askOf = async (p: { patient_id: string }, words: string, own = false) => {
    clear(); const mine = n.current; setWaits(true);
    try { const enc = await askChart(p.patient_id); if (n.current === mine) { setAsked({ n: mine, words, enc, own }); setOpen(true); } } catch (x) { if (n.current === mine) { setErr(`Not answered: “${words}”. ${errText(x)}`); setQ((old) => (old.trim() ? old : words)); } }
    if (n.current === mine) setWaits(false);
  };
  const question = async (words: string) => {
    clear(); const mine = n.current, day = here ? forClinic(words) : clinicAsk(words, true);
    if (!doctor) return setHelp("asked");
    if (day && (here || day.kind !== "none")) return void clinic.ask(words, day);
    // somebody else is named: this patient's record must not answer for them
    setWaits(true); let who: Awaited<ReturnType<typeof named>> = null; try { who = await named(words, here); } catch (x) { if (!here && n.current === mine) { setErr(`Not answered: “${words}”. ${errText(x)}`); setWaits(false); return; } }
    if (n.current !== mine) return; setWaits(false);
    if (!who) return here ? askOf(here, words) : day ? void clinic.ask(words, day) : setChoice({ words, rows: [], none: "About which patient? Choose one, or say the name in the question." });
    const about = without(words, who.who);
    if (!here && who.sure.length === 1) return askOf(who.sure[0], about);
    setChoice({ words: about, rows: [...who.sure.slice(0, 12), ...(here ? [here as Patient] : [])], none: here ? `This page is about ${nameOf(here)}. Whose record do you mean?` : "Several patients have that name. Which one?" });
  };

  // ---- what it is told to do
  const now = useRef({ question, here }); now.current = { question, here };
  const cmd = useCommands({ me, here, otherwise: doctor ? (words) => void now.current.question(words) : undefined });
  const run = (words: string, how: How) => { const t = words.trim(); if (!t) return; clear(); cmd.close(); if (!cmd.tell(t, how)) void question(t); };
  const type = () => { if (!q.trim()) return; run(q, "typed"); setQ(""); shown.current = ""; };

  // ---- by voice: one press, one sentence. The microphone is closed again behind it
  const talk = useRef(run); talk.current = run;
  const assist = useRef<Assist>({ on: () => true, take: (t) => t, early: () => {}, awaits: () => false, hushed: () => false, playing: () => null, echoed: () => {}, begin: () => {}, hush: () => {}, free: { current: () => false }, sorry: (why) => setNote(why),
    heard: (text, _live, part) => { const t = text.replace(/[\ue000-\uf8ff]/g, " ").replace(/\s+/g, " ").trim(); shown.current = t; setQ(t); if (!t) setNote("Nothing was heard. Please press again."); else if (part) setNote("Some of the words were not heard. Please correct them here and press Enter."); else talk.current(t, "said"); return ""; } }).current;
  const mic = useDictation(() => {}, assist), hears = mic.asking === "hearing";
  useEffect(() => mic.tell(here ? [here.first_name, here.last_name] : NOBODY), [here?.patient_id]);   // eslint-disable-line react-hooks/exhaustive-deps
  const some = open || waits || !!err || !!choice || !!help || !!clinic.x || !!cmd.card || !!note;
  const close = (back = false) => { clear(); cmd.close(); if (back && !matchMedia("(pointer: coarse)").matches) box.current?.focus(); };
  const keys = useRef({ mic, close, some }); keys.current = { mic, close, some };
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (e.key === "Escape") { if (e.defaultPrevented || dialogOpen()) return; if (keys.current.mic.unask()) e.preventDefault(); else if (keys.current.some) { e.preventDefault(); keys.current.close(root.current?.contains(document.activeElement)); } else if (document.activeElement === box.current) box.current?.blur(); }
      else if (!e.shiftKey && ((e.key.toLowerCase() === "a" && !shortcutBlocked(e)) || (e.key === "F9" && !shortcutBlocked(e, { allowTyping: true })))) { e.preventDefault(); keys.current.mic.question(); }
    };
    addEventListener("keydown", k); return () => removeEventListener("keydown", k);
  }, []);
  // "Open Nora and show her last pressure": the second half waits for the page it was meant for
  useEffect(() => { if (!here) return; const x = handed("ask", (y) => y.patient_id === here.patient_id); if (x) run(x.words, "typed"); }, [here?.patient_id]);   // eslint-disable-line react-hooks/exhaustive-deps
  // another patient came onto this page: an answer about the one before does not stay
  const was = useRef(here?.patient_id); useEffect(() => { if (was.current && was.current !== here?.patient_id) close(); was.current = here?.patient_id; }, [here?.patient_id]);   // eslint-disable-line react-hooks/exhaustive-deps
  // the button that was pressed is gone: with the cursor nowhere the next letter would be a shortcut of the page. Never when the page opens
  const used = useRef(false); if (some) used.current = true;
  useEffect(() => { if (used.current && !cmd.card && (!document.activeElement || document.activeElement === document.body)) (matchMedia("(pointer: coarse)").matches ? root : box).current?.focus({ preventScroll: true }); }, [open, waits, clinic.x?.n, !!choice, !!cmd.card]);

  return <div ref={root} tabIndex={-1} className="ws askchart asstbar" data-testid="assistant-bar" data-mode="on" data-patient={here?.patient_id ?? ""} data-asking={mic.asking}>
    <form className={"askbox" + (hears ? " hears" : "")} onSubmit={(e) => { e.preventDefault(); type(); }}><Svg d={SPARK} />{hears && <b className="hearnow" role="status">Listening…</b>}
      <input ref={box} value={q} onChange={(e) => setQ(e.target.value)} onFocus={(e) => { if (q && q === shown.current) e.target.select(); }} maxLength={400} autoComplete="off" aria-label="Ask the assistant, or tell it what to do"
        placeholder={hears ? "" : mic.asking === "opening" ? "Opening the microphone…" : mic.asking === "reading" ? "Reading what you said…" : here ? doctor ? `Ask about ${here.first_name}, or tell me what to do` : `Tell me what to do for ${here.first_name}, or open another patient` : doctor ? "Ask, open a patient, or tell me what to do" : "Open a patient, or tell me what to do"} data-testid="bar-box" />
      {q.trim() && !hears && <button className="primary round" aria-label="Go" title="Go" data-testid="bar-go"><Svg d={SEND} /></button>}
      {hears || mic.asking === "opening" ? <button type="button" onClick={mic.unask} data-testid="bar-never">Never mind</button> : <Round d={MIC} name="Ask by voice (A)" onClick={mic.question} disabled={mic.asking === "reading"} data-testid="bar-voice" />}
      <Menu label="Assistant settings" testId="bar-menu"><MenuItem onClick={() => { close(); setHelp("wanted"); }} data-testid="bar-help">What can it do?</MenuItem><MenuItem onClick={() => { mic.unask(); off(); }} data-testid="bar-off">Turn off the assistant</MenuItem></Menu></form>
    <div className="sr" role="status" data-testid="bar-said">{waits ? "Looking for it…" : read}</div>
    {mic.fetching && !!mic.asking && <p className="muted small" role="status">The speech engine is being loaded{DEMO ? " (once, about 94 MB)" : ""}. What you say is kept.</p>}
    {waits && <p className="muted small" aria-hidden="true">Looking for it…</p>}
    {err && <p className="bad small" role="alert" data-testid="bar-error">{err}{q.trim() && err.includes(`“${q.trim()}”`) && " The question stands in the box."}</p>}
    {note && <p className="warn small" role="status" data-testid="bar-note">{note}</p>}
    <Cards c={cmd} examples={(e) => { setQ(e); cmd.close(); box.current?.focus(); }} />
    {help && !cmd.card && <section className="cmd">{help === "asked" && <p className="ans warn" role="status" data-testid="bar-not">I did not understand that as something to do. Questions about a patient’s record are answered for doctors only.</p>}<Help examples={(e) => { setQ(e); setHelp(""); box.current?.focus(); }} /></section>}
    {choice && <section className="cmd" data-testid="bar-choose"><p className="ans" role="status">{choice.none}</p>{choice.rows.length > 0 ? <ul className="people">{choice.rows.map((p) => <li key={p.patient_id}><button onClick={() => void askOf(p, choice.words)} data-testid="bar-pick" data-patient={p.patient_id}><Who p={p} /></button></li>)}</ul> : <PatientPicker find action="Ask about" onPick={(p) => askOf(p, choice.words)} />}<p className="q small muted">You asked: “{choice.words}”</p></section>}
    <ClinicAnswer a={clinic} hide={!!here} {...(here && { own: { id: here.patient_id, name: here.first_name, ask: () => clinic.x && void askOf(here, clinic.x.words, true) } })} close={() => close(true)} />
    {asked && <Answer key="answer" x={asked} open={open} ask={(t) => void askOf(asked.enc as Here, t)} close={(back) => close(back)} read={setRead} />}
  </div>;
}
