"use client";
// The assistant on every page of the EHR (Shell.tsx puts it under the page's head), for every role: open a patient, book, add to a chart, go to a page, by typing or by voice.
// On a patient's page it knows that patient (lib/assistant/here.ts); a doctor's questions are answered there from the record, elsewhere from the clinic's lists or from the record of the
// patient who is named. In an open visit the visit's own assistant stands in this place (encounter/Assistant.tsx): it also knows the dictation and the note.
// It is not the dictation: nothing said here goes into a note.
// It stands at the bottom of the screen on every page; what comes of the words opens above it, over the page (bar.css).
// Where the clinic has turned the conversation on (backend/app/converse.py), Claude answers everything these rules do not know.
import { useEffect, useRef, useState } from "react";
import { DEMO, errText, leaveTo, NAV, type Role } from "@/lib/api";
import { clinicAsk } from "@/lib/assistant/clinic";
import { without } from "@/lib/assistant/commands";
import { heard } from "@/lib/assistant/press";
import { handed } from "@/lib/assistant/handover";
import { useHere, type Here } from "@/lib/assistant/here";
import { nameOf, named, useCommands, type Commands, type How } from "@/lib/assistant/useCommands";
import { ofTheHour, READY } from "@/lib/assistant/leftToday";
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
import * as thread from "@/lib/assistant/thread";
import { PARTS } from "@/lib/assistant/talk";
import { showPart } from "@/lib/assistant/onPage";
import { Cards, Help } from "./Cards";
import { Talk, TalkItems } from "./Talk";
import { useLive, type Live } from "@/lib/assistant/useLive";
import { ReaderItem, ReaderLine } from "./Reader";
import { missed, offer, readAs, reading, reads, replied } from "@/lib/assistant/useReader";
import "../encounter/encounter.css";

const NOBODY: string[] = [], /** what is asked most, one press away: on the patient list, and on a patient's page */ TODAY = ["Who is next?", "What is still open today?"], HERE = ["Catch me up", "What changed since the last visit?", "What is still open?"];
export function AssistantBar({ me, page }: { me: Role; page: string }) {
  const [mode, setMode] = useState<Mode>("off"); useEffect(() => setMode(modeOf()), []);
  const change = (m: Mode) => { saveMode(m); setMode(m); };
  return mode === "off" ? <div className="ws asstbar off" data-testid="assistant-bar" data-mode="off"><button className="mini" onClick={() => change("screen")} data-testid="bar-on"><Svg d={SPARK} /> Turn on the assistant</button></div> : <Bar me={me} page={page} off={() => change("off")} />;
}

const UNREAD = /^\s*(?:please\s+|(?:can|could) you\s+)*(?:add|put|enter|record|write down|book|schedule|reschedule|cancel|move|register|make (?:an?|the) app)\b|\b(?:is|was) (?:also )?(?:not )?allergic to\b/i;
type Choice = { words: string; said?: string; /** the same in our own wording */ say?: string; rows: Patient[]; none: string } | null;
function Bar({ me, page, off }: { me: Role; page: string; off: () => void }) {
  const here = useHere(), doctor = me === "provider", today = page === "/patients";
  // a page of one patient, also while it is still loading and `here` is not known: nothing of the clinic is named there without a press, and "what is still open?" means that patient
  const hers = !!here || !["/patients", "/claims", "/sessions", "/staff", "/settings", "/reports", "/balances", "/bring"].includes(page);
  const [q, setQ] = useState(""), [asked, setAsked] = useState<Asked | null>(null), [open, setOpen] = useState(false), [waits, setWaits] = useState(false), [note, setNote] = useState(""), [read, setRead] = useState(""), [err, setErr] = useState(""), [choice, setChoice] = useState<Choice>(null), [help, setHelp] = useState<"" | "asked" | "lists" | "unread" | "wanted">("");
  const page0 = useRef(""); page0.current = here?.patient_id ?? "";
  const n = useRef(0), root = useRef<HTMLDivElement>(null), box = useRef<HTMLInputElement>(null), shown = useRef("");
  const clinic = useClinic(null, today);
  const clear = () => { n.current++; clinic.close(); setOpen(false); setWaits(false); setErr(""); setRead(""); setNote(""); setChoice(null); setHelp(""); };

  // ---- questions: only a doctor's
  /** From the record of one patient, whose name stands in the answer. It is read anew for every question. */
  const askOf = async (p: { patient_id: string }, words: string, own = false, said = words, say?: string) => {
    clear(); const mine = n.current; setWaits(true); thread.about({ p: p as Here, q: words });
    try { const enc = await askChart(p.patient_id); if (n.current === mine) { setAsked({ n: mine, words, enc, own, said, say }); setOpen(true); } } catch (x) { if (n.current === mine) { setErr(`Not answered: “${said}”. ${errText(x)}`); setQ((old) => (old.trim() ? old : said)); } }
    if (n.current === mine) setWaits(false);
  };
  const question = async (words: string, here: Here | null, how: How = "typed") => {
    if (claude.current?.on) { clear(); return claude.current.ask(words); }      // everything that is no command
    clear(); const mine = n.current; let day = hers ? forClinic(words) : clinicAsk(words, true), say: string | undefined;
    // Words that no rule here knows: the reading model may know them in our own wording (reader.ts). A command goes the way of every command; a question is asked as it was said, and in that wording only if the record does not understand it
    if ((!day || day.kind === "none") && !(doctor && heard(words, false).asks.some((q) => q.what !== "free"))) { if (!reads()) missed(words); else {
      setWaits(true); const r = await reading(words, { today: new Date().toLocaleDateString("en-CA") }); if (n.current !== mine) return; setWaits(false);
      if (r && !r.ask && !r.sure) return offer(words, r.say, () => { if (cmdNow.current.tell(r.say, "typed")) clear(); });      // it was read on the screen, so it counts as typed
      if (r && !r.ask && cmdNow.current.tell(r.say, how)) return readAs({ said: words, say: r.say });
      if (r?.ask) { say = r.say; const other = hers ? forClinic(say) : clinicAsk(say, true); if (doctor && other && other.kind !== "none") { day = other; readAs({ said: words, say }); return void clinic.ask(say, day); } }
    } }
    // told to be entered and not understood: never a search, which would look as if something had been done
    if (UNREAD.test(words) && !/\?\s*$/.test(words)) { setHelp("unread"); setQ((old) => (old.trim() ? old : words)); return; }
    if (!doctor) return setHelp(clinicAsk(words, true) && clinicAsk(words, true)!.kind !== "none" ? "lists" : "asked");
    if (day && (here || day.kind !== "none")) return void clinic.ask(words, day);
    // somebody else is named: this patient's record must not answer for them
    setWaits(true); let who: Awaited<ReturnType<typeof named>> = null; try { who = await named(words, here); } catch (x) { if (!here && n.current === mine) { setErr(`Not answered: “${words}”. ${errText(x)}`); setWaits(false); return; } }
    if (n.current !== mine) return; setWaits(false);
    if (!who) return here ? askOf(here, words, false, words, say) : day ? void clinic.ask(words, day) : setChoice({ words, rows: [], none: "About which patient? Choose one, or say the name in the question." });
    const about = without(words, who.who); if (say) say = without(say, who.who);
    if (!here && who.sure.length === 1 && who.exact) return askOf(who.sure[0], about, false, words, say);
    setChoice({ words: about, said: words, say, rows: [...who.sure.slice(0, 12), ...(here ? [here as Patient] : [])], none: here ? `${here.patient_id === page0.current ? "This page" : "The answer before"} is about ${nameOf(here)}. Whose record do you mean?` : who.sure.length === 1 ? "Is it this patient?" : "Several patients have that name. Which one?" });
  };

  // ---- what it is told to do
  // While an answer about somebody else stands open, "and the left eye?" and "add sulfa to his allergies" mean that person; closed, the patient of the page counts again
  const about = asked && open && asked.enc.patient_id !== here?.patient_id ? (({ patient_id, first_name, last_name, dob, phone }: any) => ({ patient_id, first_name, last_name, dob, phone }) as Here)(asked.enc) : here;
  const now = useRef({ question, about }); now.current = { question, about };
  const of = useRef(about);      // whom the last words were about
  const claude = useRef<Live | null>(null), cmdNow = useRef<Commands>(null!);
  const cmd = useCommands({ me, here: about, otherwise: doctor || claude.current?.on ? (words) => void now.current.question(words, of.current) : undefined, live: () => !!claude.current?.on,
    again: (words, p) => void askOf(p, words), earlier: () => dispatchEvent(new Event("aetheris:earlier")), fill: (words) => { setQ(words); box.current?.focus(); } });
  cmdNow.current = cmd; const live = useLive({ me, here, cmd }); claude.current = live;
  const run = (words: string, how: How) => { const t = words.trim(); if (!t) return; if (live.busy) { live.stop(); if (/^(?:stop|never ?mind|cancel|wait)\W*$/i.test(t)) return; } thread.said(t); if (replied(t)) return; readAs(null); of.current = now.current.about; if (cmd.tell(t, how)) clear(); else { cmd.drop(); void question(t, of.current, how); } };      // the card stays until it is known that these words are no answer to it
  const type = () => { if (!q.trim()) return; run(q, "typed"); setQ(""); shown.current = ""; };

  // ---- by voice: one press, one sentence. The microphone is closed again behind it
  const talk = useRef(run); talk.current = run;
  const assist = useRef<Assist>({ on: () => true, take: (t) => t, early: () => {}, awaits: () => false, hushed: () => false, playing: () => null, echoed: () => {}, begin: () => {}, hush: () => {}, free: { current: () => false }, sorry: (why) => setNote(why),
    heard: (text, _live, part) => { const t = text.replace(/[\ue000-\uf8ff]/g, " ").replace(/\s+/g, " ").trim(); shown.current = t; setQ(t); if (!t) setNote("Nothing was heard. Please press again."); else if (part) setNote("Some of the words were not heard. Please correct them here and press Enter."); else talk.current(t, "said"); return ""; } }).current;
  const mic = useDictation(() => {}, assist), hears = mic.asking === "hearing";
  useEffect(() => mic.tell(here ? [here.first_name, here.last_name] : NOBODY), [here?.patient_id]);   // eslint-disable-line react-hooks/exhaustive-deps
  const some = open || waits || !!err || !!choice || !!help || !!clinic.x || !!cmd.card || !!note;
  const close = (back = false) => { clear(); cmd.close(); if (back && !matchMedia("(pointer: coarse)").matches) box.current?.focus(); };
  const keys = useRef({ mic, close, some, waits: cmd.waits, press: cmd.press }); keys.current = { mic, close, some, waits: cmd.waits, press: cmd.press };      // Escape never throws an entry away that nobody has decided about
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (e.key === "Escape") { if (e.defaultPrevented || dialogOpen()) return; if (keys.current.mic.unask()) e.preventDefault(); else if (keys.current.some) { e.preventDefault(); if (keys.current.waits) keys.current.press(); else keys.current.close(root.current?.contains(document.activeElement)); } else if (document.activeElement === box.current) box.current?.blur(); }
      else if (!e.shiftKey && ((e.key.toLowerCase() === "a" && !shortcutBlocked(e)) || (e.key === "F9" && !shortcutBlocked(e, { allowTyping: true })))) { e.preventDefault(); keys.current.mic.question(); }
    };
    addEventListener("keydown", k); return () => removeEventListener("keydown", k);
  }, []);
  // "Open Nora and show her last pressure": the second half waits for the page it was meant for
  useEffect(() => { if (!here) return; const x = handed("ask", (y) => y.patient_id === here.patient_id); if (x) run(x.words, "typed"); }, [here?.patient_id]);   // eslint-disable-line react-hooks/exhaustive-deps
  // what came of the words, for the conversation: the answer itself, and never of whom it does not say so
  useEffect(() => { if (read) thread.came(read, [asked?.enc]); }, [read]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (clinic.x?.c?.line) thread.came(clinic.x.c.line); }, [clinic.x?.c?.line, clinic.x?.n]);
  useEffect(() => { const say = err || choice?.none || (help === "unread" ? "Not understood, nothing was done." : help === "asked" ? "Not understood." : help === "lists" ? "The patient list shows that." : ""); if (say) thread.came(say); }, [err, choice, help]);
  // "Go to her insurance", said on another page; and which pages were seen, for "go back"
  useEffect(() => { thread.step(); const x = handed("part"), p = x && PARTS.find((y) => y.key === x.part); 
    // somebody who has just typed here and was taken to this page goes on typing; not on a tablet (its keyboard would cover the page), and not when the page put the cursor into a form
    const t = thread.all().at(-1); if (t?.it && Date.now() - t.at < 15000 && !matchMedia("(pointer: coarse)").matches) setTimeout(() => { if (document.activeElement === document.body) box.current?.focus({ preventScroll: true }); }, 600);
    if (p) void showPart(p).then((there) => { if (!there) setNote(`This page shows no part called “${p.label}” now.`); }); }, []);
  // another patient came onto this page: an answer about the one before does not stay
  const was = useRef(here?.patient_id); useEffect(() => { if (was.current && was.current !== here?.patient_id) close(); was.current = here?.patient_id; }, [here?.patient_id]);   // eslint-disable-line react-hooks/exhaustive-deps
  // the button that was pressed is gone: with the cursor nowhere the next letter would be a shortcut of the page. Never when the page opens
  const used = useRef(false); if (some) used.current = true;
  useEffect(() => { if (used.current && !cmd.card && (!document.activeElement || document.activeElement === document.body)) (matchMedia("(pointer: coarse)").matches ? root : box).current?.focus({ preventScroll: true }); }, [open, waits, clinic.x?.n, !!choice, !!cmd.card]);

  return <div ref={root} tabIndex={-1} className="ws askchart asstbar" data-testid="assistant-bar" data-mode="on" data-patient={here?.patient_id ?? ""} data-asking={mic.asking}>
    <div className="asksheet" data-testid="bar-sheet">
      <div className="sr" role="status" data-testid="bar-said">{waits ? "Looking for it…" : read}</div>
      {mic.fetching && !!mic.asking && <p className="muted small" role="status">The speech engine is being loaded{DEMO ? " (once, about 94 MB)" : ""}. What you say is kept.</p>}
      {waits && <p className="muted small" aria-hidden="true">Looking for it…</p>}
      {err && <p className="bad small" role="alert" data-testid="bar-error">{err}{q.trim() && err.includes(`“${q.trim()}”`) && " The question stands in the box."}</p>}
      {note && <p className="warn small" role="status" data-testid="bar-note">{note}</p>}
      <Talk live={live} hide={some} here={here?.patient_id} ask={(t) => run(t, "typed")} />
      <Cards c={cmd} examples={(e) => { setQ(e); cmd.close(); box.current?.focus(); }} />
      {help && !cmd.card && <section className="cmd">{help !== "wanted" && <p className="ans warn" role="status" data-testid="bar-not">{help === "unread" ? "Nothing was done: I could not read all of that. Please say one thing at a time, in simple words." : help === "lists" ? "The patient list shows that." : "I did not understand that as something to do. Questions about a patient’s record are answered for doctors only."}</p>}{help === "lists" && <p className="acts"><button onClick={() => leaveTo("/patients")} data-testid="bar-list">Open the patient list</button></p>}<Help examples={(e) => { setQ(e); setHelp(""); box.current?.focus(); }} /></section>}
      {choice && <section className="cmd" data-testid="bar-choose"><p className="ans" role="status">{choice.none}</p>{choice.rows.length > 0 ? <ul className="people">{choice.rows.map((p) => <li key={p.patient_id}><button onClick={() => void askOf(p, choice.words, false, choice.said, choice.say)} data-testid="bar-pick" data-patient={p.patient_id}><Who p={p} /></button></li>)}</ul> : <PatientPicker find action="Ask about" onPick={(p) => askOf(p, choice.words)} />}<p className="q small muted">You asked: “{choice.said ?? choice.words}”</p></section>}
      <ClinicAnswer a={clinic} hide={hers || !today} {...(here && { own: { id: here.patient_id, name: here.first_name, ask: () => clinic.x && void askOf(here, clinic.x.words, true) } })} close={() => close(true)} />
      {asked && <Answer key="answer" x={asked} open={open} ask={(t) => void askOf(asked.enc as Here, t)} close={(back) => close(back)} read={setRead} />}
      <ReaderLine again={(t) => run(t, "typed")} />
    </div>
    {doctor && !some && !hears && !live.busy && <div className="chips" onPointerDown={(e) => e.preventDefault()}>{today ? <button onClick={() => run(ofTheHour(), "typed")} data-testid={ofTheHour() === READY ? "bar-ready" : "bar-left"}>{ofTheHour()}</button> : null}{(today ? TODAY : here ? HERE : []).map((t) => <button key={t} onClick={() => run(t, "typed")} data-testid="bar-chip">{t}</button>)}</div>}
    <form className={"askbox" + (hears ? " hears" : "")} onSubmit={(e) => { e.preventDefault(); type(); }}><Svg d={SPARK} />{hears && <b className="hearnow" role="status">Listening…</b>}
      <input ref={box} value={q} onChange={(e) => setQ(e.target.value)} onFocus={(e) => { if (q && q === shown.current) e.target.select(); }} maxLength={400} autoComplete="off" aria-label="Ask the assistant, or tell it what to do"
        placeholder={hears ? "" : mic.asking === "opening" ? "Opening the microphone…" : mic.asking === "reading" ? "Reading what you said…" : about ? doctor ? `Ask about ${about.first_name}, or tell me what to do` : `Tell me what to do for ${about.first_name}, or open another patient` : doctor ? "Ask, open a patient, or tell me what to do" : "Open a patient, or tell me what to do"} data-testid="bar-box" />
      {q.trim() && !hears && <button className="primary round" aria-label="Go" title="Go" data-testid="bar-go"><Svg d={SEND} /></button>}
      {hears || mic.asking === "opening" ? <button type="button" onClick={mic.unask} data-testid="bar-never">Never mind</button> : <Round d={MIC} name="Ask by voice (A)" onClick={mic.question} disabled={mic.asking === "reading"} data-testid="bar-voice" />}
      <Menu label="Assistant settings" testId="bar-menu"><MenuItem onClick={() => { close(); setHelp("wanted"); }} data-testid="bar-help">What can it do?</MenuItem><TalkItems live={live} /><ReaderItem /><MenuItem onClick={() => { mic.unask(); off(); }} data-testid="bar-off">Turn off the assistant</MenuItem></Menu></form>
  </div>;
}
