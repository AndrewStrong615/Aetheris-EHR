"use client";
// The physician encounter workspace: one screen for context, measurements, dictation, the draft and signing.
// The middle of the page always holds what the physician reads next: before there is a note the last visit, the treatments and the
// scans, then the note with the scans under it. Beside it (below it on an upright tablet) the dictation, then what needs an answer.
// Nothing is behind a drawer. All server decisions stay on the server (review items, laterality, coding, signing); this file only arranges what it returns.
import { useEffect, useRef, useState } from "react";
import { claim, DEMO, leaveTo, link, role } from "@/lib/api";
import { useDictation } from "@/lib/useDictation";
import { useEncounter } from "@/lib/encounter/useEncounter";
import { Shell } from "@/components/Shell";
import { Header } from "./Header";
import { Context } from "./Context";
import { NoteColumn, NoteReview } from "./Note";
import { useTakes } from "@/lib/encounter/useTakes";
import { useAssistant } from "@/lib/assistant/useAssistant";
import { wrongChart } from "@/lib/assistant/wrongChart";
import { mayName, named, useCommands } from "@/lib/assistant/useCommands";
import { bare } from "@/lib/assistant/ask";
import { VALUE } from "@/lib/assistant/press";
import { useChartChanged, usePatientHere } from "@/lib/assistant/here";
import { handed } from "@/lib/assistant/handover";
import { instructions } from "@/lib/assistant/doing";
import * as thread from "@/lib/assistant/thread";
import { PARTS } from "@/lib/assistant/talk";
import { showPart } from "@/lib/assistant/onPage";
import { Cards } from "../assistant/Cards";
import { Talk, TalkItems } from "../assistant/Talk";
import { useLive, type Live } from "@/lib/assistant/useLive";
import { ReaderItem, ReaderLine } from "../assistant/Reader";
import { readable } from "@/lib/assistant/reader";
import { missed, offer, readAs, reading, reads, replied } from "@/lib/assistant/useReader";
import { Assistant, Reminders } from "./Assistant";
import { MyPlans } from "./MyPlans";
import { Ready } from "./Ready";
import { Told } from "./Told";
import { MovedAway, WrongChart } from "./WrongChart";
import { Corrections } from "./Corrections";
import { ForPatient } from "./ForPatient";
import { History } from "@/components/checkin/History";
import { Consents } from "@/components/consent/Consents";
import { NextTime } from "./NextTime";
import { NotApproved } from "@/components/Approvals";
import { SurgeryLine } from "@/components/Surgery";
import { Recap } from "./Recap";
import { Dictation, phaseOf } from "./Dictation";
import { EncounterImaging } from "./Imaging";
import { ContactLenses } from "./ContactLenses";
import { ActionBar, SaveState, SaveExit } from "./Actions";
import { SignedView } from "./Signed";
import { startWriting } from "./WriteRx";
import { GlanceDialog, yearsOf } from "./Glance";
import { Menu, MenuItem, MenuLink } from "./Menu";
import { CancelVisit, CancelledView } from "@/components/CancelVisit";
import { saidAll, type Writing } from "@/lib/encounter/model";
import { askBeforeLeaving } from "@/lib/keys";
import { useAmbient } from "@/lib/ambient/useAmbient";
import { AMBIENT_ENABLED } from "@/lib/encounter/flag";
import { AmbientPanel, IdentityBanner, ConversationEvidence } from "./Ambient";
import "./encounter.css";

function useMedia(q: string) {
  const [m, setM] = useState(false);
  useEffect(() => { const l = window.matchMedia(q), f = () => setM(l.matches); f(); l.addEventListener("change", f); return () => l.removeEventListener("change", f); }, [q]);
  return m;
}

export function EncounterWorkspace({ id }: { id: string }) {
  // key=id: opening another encounter starts a fresh instance, so nothing of the previous patient can remain on screen
  return <Inner key={id} id={id} />;
}

function ConflictBanner({ w }: { w: ReturnType<typeof useEncounter> }) {
  const c = w.conflict!, diff = w.mineVsTheirs(c.working);
  const text = c.kind === "signed" ? "This visit was signed or cancelled in another window. Your unsaved edits here were not saved."
    : c.kind === "source" ? "A newer AI draft replaced the one you were editing. Your edits were not saved to it."
    : c.kind === "stale_sign" ? "Nothing was signed: a newer saved version exists than the one on this screen."
    : c.kind === "remote" ? "This visit was changed in another window."
    : "A newer saved version exists (another window or session saved first). Nothing was overwritten.";
  return (
    <div className="banner2 warn" role="alert" data-testid="conflict"><span><b>{text}</b>
      {diff.length > 0 && <ul style={{ margin: "4px 0 0" }}>{diff.slice(0, 8).map((d) => <li key={d.field}>{d.field.replace(/_/g, " ")}: yours “{d.mine || "empty"}” · saved “{d.theirs || "empty"}”</li>)}</ul>}</span>
      <button onClick={() => w.loadServerVersion()} data-testid="load-theirs">{c.kind === "signed" ? "Reload visit" : "Load the saved version"}</button>
      {(c.kind === "revision" || c.kind === "remote" || c.kind === "stale_sign") && w.provider && <button onClick={w.overwriteServer} data-testid="keep-mine">Keep mine and save it as the new version</button>}
    </div>);
}

function Inner({ id }: { id: string }) {
  const w = useEncounter(id);
  const other = useRef<((words: string, known: boolean, aloud?: boolean) => boolean) | null>(null), claude = useRef<Live | null>(null);
  const takes = useTakes(w), helper = useAssistant(w, takes.heard, other);
  // "Open Otto Beispiel", "Add sulfa to her allergies": what the assistant does on every page (useCommands.ts), told in the visit. What it does not know goes to the visit's own assistant
  const here = w.enc ? { patient_id: w.enc.patient_id, first_name: w.enc.first_name, last_name: w.enc.last_name, dob: w.enc.dob, phone: w.enc.phone } : null; usePatientHere(here); useChartChanged(w.enc?.patient_id, () => w.refreshChart());
  const cmd = useCommands({ me: "provider", here, visit: true, otherwise: (words) => helper.type(words), live: () => !!claude.current?.on, undoes: () => { const d = w.fixes.done; return d ? { label: d.say, go: () => { w.fixes.undo(); } } : null; }, earlier: () => dispatchEvent(new Event("aetheris:earlier")) }), asks = useRef(0);
  // The conversation of every page goes on here (thread.ts). Claude answers what the visit's own assistant does not know, and what follows on an answer of Claude's; an instruction, a fact,
  // a correction and everything that is dictated stay where they were
  const [first] = useState(() => thread.all().at(-1)?.id ?? 0), [isRead, setReads] = useState(false);
  const talker = useLive({ me: w.enc ? "provider" : null, here, cmd, visit: { open: w.open, note: !!w.note, tell: (words) => { const how = helper.fromClaude(words); if (how === "no") return "Not understood by the visit as ONE order, refill, prescription, return visit, referral or letter and nothing else. Nothing was done. Put it in the plain words of the tool's examples, without a reason; allergies, diseases, findings and reasons the doctor says or types themselves.";
    return how === "there" ? "These words stand in the dictated text already. Nothing was added." : "It stands on the screen as a line that waits for the doctor's press. NOTHING is in the note before that press."; } } }); claude.current = talker;
  // What the visit's own assistant does not know goes to the reading model first (reader.ts), which may know it in other words: a command, or a question for the record. Whatever it says, the record is asked with the words as they were said
  // go: not as if it had been typed, so that a visit is never left on a guess; aloud: the words were spoken, so the answer is said, too
  // how: a chart opens by itself only for a name that was typed; words that came by voice (or from who knows where) end at a press
  const read = (words: string, mine: number, else_: (say?: string) => void, how: "typed" | "said" = "said", aloud = false) => { const go = (say: string) => helper.asRead(say, undefined, aloud ? "read" : ""); setReads(true); void reading(words, { today: new Date().toLocaleDateString("en-CA"), visit: true }).then((r) => { if (mine !== asks.current) return; setReads(false);
    if (r && !r.ask && !r.sure) offer(words, r.say, () => { if (cmd.tell(r.say, "typed")) helper.close(); else go(r.say); });      // it was read on the screen, so it counts as typed
    else if (r && !r.ask) { readAs({ said: words, say: r.say }); if (cmd.tell(r.say, how)) helper.close(); else go(r.say); } else else_(r?.ask ? r.say : undefined); }); };
  other.current = (words, known, aloud) => {
    if (talker.on) { if (known && !thread.last()?.live) return false; thread.turnOf(words); talker.ask(words); return true; }
    if (known || !readable(words)) return false; if (!reads()) { missed(words); return false; }
    thread.turnOf(words); read(words, ++asks.current, (say) => helper.asRead(words, say, aloud ? "own" : ""), "said", aloud); return true; };
  const row = helper.asked.at(-1), rowed = useRef({ row: 0, turn: 0 });      // each answer stands under its own words, also when it comes after something else was said
  useEffect(() => { if (!row) return; if (rowed.current.row !== row.id) rowed.current = { row: row.id, turn: thread.turnOf(row.words) }; thread.came([...(row.today ?? []), ...row.lines].join(" "), [here], { turn: rowed.current.turn }); }, [row?.id, row?.lines.join()]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!w.enc) return; thread.step(); const x = handed("part"), p = x && PARTS.find((y) => y.key === x.part); if (p) void showPart(p); }, [!!w.enc]);
  const ask = (words: string) => {
    if (talker.busy) { talker.stop(); if (/^(?:stop|never ?mind|cancel|wait)\W*$/i.test(words)) return; } thread.said(words); if (replied(words)) return; readAs(null); setReads(false);
    const mine = ++asks.current, own = () => helper.type(words); if (wrongChart(bare(words)) !== null) { cmd.drop(); return own(); }      // "Move this note to Maria Garcia" is about these words, not about that chart
    if (cmd.tell(words, "typed")) return helper.close(); cmd.drop();
    if (!mayName(words)) return own();
    const whose = () => void named(words, here).then((x) => { if (mine === asks.current) { if (x) { helper.close(); if (talker.on) talker.ask(words); else cmd.elsewhere(words, x.who, x.sure, own); } else own(); } }, () => mine === asks.current && own());      // nobody could look the name up: this patient's record, whose name stands over the answer
    if (talker.on || !reads() || instructions(bare(words)).does.length) whose(); else read(words, mine, whose, "typed");
  };
  // "Open Nora and show me her last pressure", said on another page: the question came along (handover.ts)
  useEffect(() => { const e = w.enc; if (!e || !helper.can) return; const x = handed("ask", (y) => y.patient_id === e.patient_id); if (x) ask(x.words); }, [w.enc?.encounter_id, helper.can]);   // eslint-disable-line react-hooks/exhaustive-deps
  // the words first, then what comes of them; dictated words that are no command are no part of the conversation
  const tells = (text: string) => { thread.said(text); const yes = replied(text) || told.current.cmd.tell(text, "said"); if (!yes) thread.unsay(); return yes; };
  const told = useRef({ helper, cmd, here, w }); told.current = { helper, cmd, here, w };
  const spoken = useRef({ ...helper.assist,
    // asked with the assistant's own button: never a part of the note
    heard: (text: string, live: boolean, part: boolean) => { const { helper, cmd, here } = told.current, on = helper.can && helper.mode !== "off" && wrongChart(bare(text)) === null; asks.current++; if (on && !part && !/[\ue000-\uf8ff]/.test(text) && tells(text)) { helper.close(); const cut = live ? text.search(/[,;]/) : -1, tail = cut < 0 ? "" : text.slice(cut + 1).trim(); return VALUE(tail) ? tail : ""; }      // "Book Otto Friday for pain, cornea clear left eye": the finding is dictated, too. Twice is seen, not at all is lost
      cmd.drop(); const mine = asks.current; if (on && !live && mayName(text)) void named(text, here).then((x) => { if (x && mine === asks.current) { helper.close(); cmd.elsewhere(text, x.who, x.sure, () => helper.type(text)); } }, () => {});
      return helper.assist.heard(text, live, part); },
    // "Chart, open Otto Beispiel." in the middle of the dictation, as a passage of its own. "Chart open angles both eyes." begins the same way, so the words STAY in the text; only when a patient has
    // exactly this name is the chart offered, and choosing it takes them out
    take: (text: string, waits: boolean, fresh: boolean, began: number) => { const left = helper.assist.take(text, waits, fresh, began), { helper: h, cmd } = told.current, t = bare(text);
      if (left.trim() && waits && h.can && h.mode !== "off" && t !== text.trim()) cmd.offer(t, async () => { const { w } = told.current, at = w.transcript.lastIndexOf(left.trim()), drawn = () => new Promise((r) => setTimeout(r, 60)); if (at < 0) return;
        w.setText((w.transcript.slice(0, at).trimEnd() + " " + w.transcript.slice(at + left.trim().length).trimStart()).trim()); await drawn(); await told.current.w.words.flush(3000); await drawn(); });      // kept first: else leaving asks about words that are saved a second later
      return left; } }).current;
  const dict = useDictation(w.onCommit, helper.can ? spoken : undefined);
  const [cancelling, setCancelling] = useState(false), [years, setYears] = useState(false);
  const [finishing, setFinishing] = useState<false | "make" | "add" | "auto" | "said">(false);   // what happens once the last words are written down
  // Ambient conversation capture (flag + server capability). Its blockers join the ONE readiness answer, listed first.
  const amb = useAmbient({ enabled: AMBIENT_ENABLED, encounterId: id, open: w.open, provider: w.provider, note: w.note, edits: w.corrections, finalizeBasis: w.finalizeBasis, structure: w.structure, reloadLatest: w.reloadLatest, loadDraft: () => w.load() });
  const blockKey = JSON.stringify(amb.blockers);
  const listening = dict.status === "listening", live = listening || dict.status === "loading";
  const [dictateInstead, setDictateInstead] = useState(false);
  // a running microphone keeps its panel (and its Stop button) on the page: the conversation panel only takes over when nothing is being dictated
  useEffect(() => { if (dict.pending) setDictateInstead(true); }, [dict.pending]);
  useEffect(() => { if ((w.words.back !== undefined || w.words.other) && ["idle", "stopped", "discarded", "withdrawn"].includes(amb.phase)) setDictateInstead(true); }, [w.words.back, !!w.words.other]);   // eslint-disable-line react-hooks/exhaustive-deps
  // (words that came back stand in the dictation box: it must be the one that is shown)
  const ambientOn = amb.phase !== "off" && amb.phase !== "checking" && w.open && w.provider && !dictateInstead && !dict.pending;
  const [recSecs, setRecSecs] = useState(0);
  const [form, setForm] = useState<{ draft: number | null; v: Writing } | null>(null);      // a prescription being written (WriteRx.tsx), asked for in the review or in the signing window
  const [lensMenu, setLensMenu] = useState(0), [lensForm, setLensForm] = useState(false);      // contact lenses: asked for in the menu, and a form that is open
  const made = w.note?.draft_version ?? null, writing = w.note && w.editable && form?.draft === made ? form.v : null, setWriting = (v: Writing | null) => setForm(v && { draft: made, v });      // a newer note may say another eye: its own words are laid out again
  useEffect(() => { if (form && form.draft !== made) { setForm(null); w.setNotice("The prescription you were writing was closed, because the note has changed. Its words are asked about again."); } }, [made]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { w.setExternal([...amb.blockers, ...(w.whose.holds && w.note ? [{ id: "state:chart", group: "state" as const, fix: "none" as const, message: "Is this the right chart? The question stands over the dictated words." }] : []), ...(dict.pending && w.note ? [{ id: "state:dictating", group: "state" as const, fix: "none" as const, message: live ? "You are dictating. Stop, then sign." : "Your last words are still being written down." }] : []),
    ...(helper.prepared.length ? [{ id: "state:ready", group: "state" as const, fix: "none" as const, message: `Not decided yet: “${helper.prepared[0].say}”` }] : []),
    ...(helper.told.waits ? [{ id: "state:told", group: "state" as const, fix: "none" as const, message: `Being checked: “${helper.told.waits}”` }] : []),
    ...(cmd.waits ? [{ id: "state:cmd", group: "state" as const, fix: "none" as const, message: cmd.waits }] : []),
    ...(helper.own.waits ? [{ id: "state:plan", group: "state" as const, fix: "none" as const, message: helper.own.waits }] : []),
    ...(writing ? [{ id: "state:writing", group: "state" as const, fix: "none" as const, message: "Prescribe or cancel the open prescription." }] : []), ...(lensForm ? [{ id: "state:lenses", group: "state" as const, fix: "none" as const, message: "Save or cancel the contact lenses you are writing." }] : [])]); }, [blockKey, dict.pending, live, !!w.note, !!writing, lensForm, cmd.waits, helper.prepared[0]?.say, helper.own.waits, helper.told.waits, w.whose.holds]);   // eslint-disable-line react-hooks/exhaustive-deps
  const mid = useMedia("(min-width: 1100px)");
  const { tm, setListening } = w;

  useEffect(() => { setListening(listening); if (listening) { const c = tm.current; if (c.startAt && c.startMs == null) c.startMs = Math.round(performance.now() - c.startAt); const t = setInterval(() => setRecSecs((s) => s + 1), 1000); return () => clearInterval(t); } }, [listening]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const c = tm.current; if (dict.partial && c.startAt && c.partialMs == null) c.partialMs = Math.round(performance.now() - c.startAt); }, [dict.partial]);   // eslint-disable-line react-hooks/exhaustive-deps
  const begun = useRef({ text: "", typed: 0 });   // the box when the microphone went on, and how often it was typed into when it went off
  const hit = useRef(-1e9), once = () => { const t = performance.now(); if (t - hit.current < 450) return false; hit.current = t; return true; };      // a double click on a button of the assistant is one press
  const start = () => { begun.current.text = w.transcript; Object.assign(tm.current, { startAt: performance.now(), startMs: null, partialMs: null, stopAt: 0, finalMs: null }); setFinishing(false); dict.start(); };
  const stop = () => { tm.current.stopAt = performance.now(); dict.stop(); };
  // The first note makes itself after Stop (model.saidAll). Not when nothing new was heard, somebody stands in the text to correct it, or there is a recorded
  // conversation this would leave out; then the button is there, as always.
  const stopped = () => { stop(); begun.current.typed = tm.current.manual; if (!w.note && !w.fromRecording && (amb.phase === "off" || !amb.session?.transcript_revision)) setFinishing("auto"); };
  useEffect(() => { if (!w.open && live) dict.stop(); }, [w.open, live]);   // signed or cancelled elsewhere: nobody is dictating any more   // eslint-disable-line react-hooks/exhaustive-deps
  // "Finish" while recording: stop, let the last words arrive, then structure. When they cannot arrive, the panel says so and the physician decides.
  const finish = () => { stop(); setFinishing("make"); };
  // Words for a note that is there already: the same, then only they are added to it.
  const unclear = !w.fromRecording && dict.asks(w.transcript, w.note && w.transcript.startsWith(w.made) ? w.made.length : 0).length > 0;
  const addWords = () => { if (!dict.pending) return unclear ? undefined : void w.addWords(); stop(); setFinishing("add"); };
  useEffect(() => w.setHold(!!finishing), [finishing]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!finishing || dict.pending) return;
    setFinishing(false); if (finishing === "auto" && (w.note || w.transcript === begun.current.text || tm.current.manual !== begun.current.typed || document.activeElement?.id === "tx" || helper.prepared.length || helper.told.waits || !saidAll(w.transcript))) return;
    if ((dict.status !== "error" || finishing === "said") && !unclear) void (finishing === "add" || finishing === "said" ? w.addWords() : w.structure(undefined, undefined, finishing === "auto"));   // a question about the words themselves comes first. "said" = a ready line was pressed: nothing was being heard, so a microphone that failed before does not matter
  }, [finishing, dict.pending, dict.status, w.structure, w.addWords]);   // eslint-disable-line react-hooks/exhaustive-deps

  // Unsaved work is never dropped silently: every way off the page asks first (lib/keys.ts), also while a signature is on its way.
  const recording = ["opening", "recording", "pausing", "stopping"].includes(amb.phase) || amb.unsent > 0;
  const lose = useRef("");
  lose.current = w.whose.gone ? "" : w.sign.status === "submitting" ? "The note is being signed. Leave anyway?" : recording ? "The conversation is being recorded. Leave and stop the recording?" : writing ? "You are writing a prescription. Leave and lose it?" : !w.dirty && !dict.pending ? ""
    : w.mode === "on" || !w.note ? "Your latest words or edits are not saved yet. Leave and lose them?" : "You have edits that are not saved on the server. Leave and lose them?";
  useEffect(() => askBeforeLeaving(() => lose.current), []);

  // the note was made from the conversation: the text of it as it is here then. The server joins its sentences a little differently, so the two are
  // not compared; editing it in the dictation box, or a newer note, ends that.
  const conv = useRef<{ note: number; text: string } | null>(null);
  if (w.note?.draft_version && conv.current?.note !== w.note.draft_version) conv.current = amb.fromThis ? { note: w.note.draft_version, text: w.made } : null;
  // own: while the visit is loading the bar of the other pages does not stand here for a moment either. Words typed into it were lost when the visit's own line took its place, or left the visit without the press
  if (!w.enc) return <Shell wide own={!w.loadError}><div className="ws">{w.loadError ? <div className="banner2 bad" role="alert" data-testid="load-error"><span>{w.loadError}</span><button onClick={() => w.load()}>Try again</button></div> : <p className="muted">Loading…</p>}</div></Shell>;
  if (w.whose.gone) return <Shell wide><div className="ws"><MovedAway w={w} /></div></Shell>;
  const { enc } = w, phase = phaseOf(w, dict);
  // Layout: the page is a sheet of paper (patient, today's measurements, then `center`); beside it the margin with the dictation, the
  // questions about the draft and, once the middle belongs to the note, what came before. Everything is on the page exactly once.
  const draft = w.open && !!w.note, before = <Context enc={enc} wide={!draft} recalls={!draft} top={<><NotApproved rows={enc.context.approvals} /><SurgeryLine pid={enc.patient_id} lens={w.open} /><NextTime rows={enc.context.next_time} visit={id} today={enc.date_of_service} provider={w.provider} off={!w.open} change={(rows) => w.setNextTime(id, rows)} reload={w.refreshChart} /><History brief pid={enc.patient_id} read={!w.open || !w.provider} onChange={() => w.refreshChart()} /><Consents pid={enc.patient_id} visit={id} where="visit" turn={w.savedAt} />
    {!draft && helper.can && helper.mode !== "off" && enc.provider_id === claim("sub") && <Recap enc={enc} />}</>} />;
  // why nothing that was said may stand as the read of a scan right now (components/ScanReads.tsx notCurrent)
  const scanWait = dict.pending || !!finishing || w.gen.status === "processing" ? "What you say about these scans appears here once the note is made."
    : !ambientOn || ["idle", "discarded", "withdrawn"].includes(amb.phase) ? "" : amb.openHolds.length ? "The conversation may be about another patient, so its words are not used here."
    : amb.phase !== "stopped" || (amb.fromThis ? amb.changedSince : (amb.session?.transcript_revision ?? 0) > 0) ? "What was said in the conversation appears here once the note is made from it." : "";
  // The assistant is a line across the page, the dictation a card beside the note: two things (andrew, 2026-12-29). They know of each other: "Chart, ..." while dictating is answered, and what is
  // said is compared with the chart. That comparison stands with the dictated words; when these are below the note (one column), right under the assistant's line instead.
  const assistant = helper.can && !ambientOn, under = !mid && !!w.note;
  // a correction of the note is one row beside the words it was said in (Corrections.tsx)
  const fixes = w.open && w.note && !ambientOn && <Corrections w={w} off={dict.pending ? live ? "You are dictating. Stop, then press." : "Your last words are still being written down." : phase === "processing" || w.sign.status === "submitting" || unclear} />;
  const dictation = ambientOn ? <AmbientPanel a={amb} onDictate={() => setDictateInstead(true)} />
    : <>{dictateInstead && amb.phase !== "off" && <p className="small"><button className="link" onClick={() => setDictateInstead(false)} disabled={dict.pending} data-testid="amb-back">Back to conversation recording</button></p>}
      <Dictation chart={<WrongChart w={w} live={dict.pending} stop={() => { setFinishing(false); if (live) stop(); }} on={(what) => what && setFinishing(what)} />} w={w} dict={dict} phase={phase} onStop={stopped} onStart={start} onFinish={finish} onSkip={finishing && w.note ? () => setFinishing(false) : undefined} recSecs={recSecs} helper={helper} takes={takes} differs={!under} />{!assistant && fixes}</>;
  const side = w.open && (w.provider || draft);   // nobody else dictates or answers questions: the page takes the whole width
  const review = <NoteReview w={w} writing={writing} setWriting={setWriting} answers={helper.answers} add={{ go: addWords, live: dict.pending, unclear: unclear && !dict.pending, waiting: finishing === "add" || w.adding }} />;
  const evidence = amb.phase !== "off" && w.open ? <ConversationEvidence a={amb} /> : null;
  const off = phase === "processing" || w.sign.status === "submitting", waits = dict.pending || w.gen.status === "processing" || w.sign.status === "submitting";
  const menu = <Menu label="More for this visit" testId="visit-menu">
    <MenuLink href={link(`/patient?id=${enc.patient_id}`)}>Open full chart</MenuLink>
    {w.provider && yearsOf(enc) && <MenuItem onClick={() => setYears(true)} data-testid="glance-open">{yearsOf(enc)}</MenuItem>}
    {w.open && w.provider && enc.provider_id === claim("sub") && <MenuItem onClick={() => setLensMenu((k) => k + 1)} disabled={waits} data-testid="lenses-open">Contact lenses</MenuItem>}
    <MenuLink href={link(`/lens?id=${enc.patient_id}`)}>Cataract lens plan</MenuLink>
    <MenuLink href={link(`/surgery?id=${enc.patient_id}${w.provider ? `&plan=1&visit=${id}` : ""}`)}>{w.provider ? "Plan an operation" : "Surgery"}</MenuLink>
    {draft && <SaveExit w={w} />}
    {w.open && w.provider && <MenuItem onClick={() => setCancelling(true)} disabled={waits} hint="Opened by mistake, or the patient was not seen" data-testid="cancel-open">Cancel this visit</MenuItem>}
    <MenuLink href={link(`/visit?id=${id}&view=classic`)}>Use the old visit screen</MenuLink></Menu>;
  const center = (
    <div className="col-note">
      {w.open && amb.phase !== "off" && <IdentityBanner a={amb} enc={enc} />}
      {w.notice && <div className="banner2 warn" role="status" data-testid="sync-notice"><span>{w.notice}</span><button onClick={() => w.setNotice("")}>Dismiss</button></div>}
      {w.conflict && w.open && <ConflictBanner w={w} />}
      {w.staleSource && w.open && <div className="banner2 warn" role="status" data-testid="stale-source"><span><b>An earlier saved draft exists for an older AI version.</b> It was not applied to this newer draft. {w.staleSource.mine.length ? "It differed in: " + w.staleSource.mine.map((d) => `${d.field.replace(/_/g, " ")} (“${d.mine || "empty"}”)`).join("; ") + "." : ""}</span></div>}
      {w.sign.status === "signed" && <div className="banner2 ok" role="status" data-testid="signed-banner"><span><b>Signed.</b> {w.sign.claim} Your active time on this visit: {Math.floor(w.secs / 60)}:{String(w.secs % 60).padStart(2, "0")}.</span>
        {w.next && <button className="primary" onClick={() => leaveTo("/visit?id=" + w.next.encounter_id)}>Open next: {w.next.last_name}</button>}</div>}
      {!assistant && <Reminders a={helper} />}
      {w.sign.status === "rejected" && !w.note && <div className="banner2 bad" role="alert" data-testid="sign-rejected"><span><b>The server did not sign this note.</b><ul style={{ margin: "4px 0 0" }}>{w.sign.problems?.map((p) => <li key={p}>{p}</li>)}</ul></span></div>}
      {w.sign.status === "stale" && <div className="banner2 warn" role="alert" data-testid="sign-stale"><span><b>This draft is no longer the latest.</b> {w.sign.message} Your corrections are not merged: loading the latest draft lists them so you can re-enter them.</span><button className="primary" onClick={w.reloadLatest} data-testid="load-latest">Load latest draft</button></div>}
      {w.sign.status === "failed" && <div className="banner2 bad" role="alert" data-testid="sign-failed"><span>{w.sign.code !== "open" && <b>Not signed.</b>} {w.sign.message}</span></div>}
      {w.sign.status === "unknown" && <div className="banner2 bad" role="alert" data-testid="sign-unknown"><span><b>Signed or not? The answer was lost.</b> {w.sign.message}</span></div>}
      {w.rescued.length > 0 && <div className="banner2 warn" role="status" data-testid="rescued"><span><b>Your earlier entries were not applied to the newer draft.</b> Re-enter them if still right: {w.rescued.map((r) => `${r.field.replace(/_/g, " ")}: “${r.value ?? "(removed)"}”`).join("; ")}.</span><button onClick={() => w.setRescued([])}>Dismiss</button></div>}
      {phase === "processing" && !w.note && <p className="making" role="status" data-testid="making">Making the note from your dictation…</p>}
      {!w.open && (enc.status === "cancelled" ? <CancelledView enc={enc} /> : <SignedView w={w} />)}
      {!draft && enc.status !== "cancelled" && w.open && before}
      {w.open && <NoteColumn w={w} beside={helper.can && helper.mode !== "off"} />}
      {enc.status !== "cancelled" && role() !== "biller" && <ContactLenses key="lenses" pid={enc.patient_id} visit={{ id, open: w.open, mine: w.provider && enc.provider_id === claim("sub") }} show={lensMenu} writing={setLensForm} turn={`${w.open}|${enc.notes?.length}`} about={[enc.chief_complaint, w.transcript, w.note?.findings.plan_text].filter(Boolean).join(". ")} glasses={{ od: w.note?.findings.refraction_od, os: w.note?.findings.refraction_os }} />}
      {/* always the same place in the tree, so making the note or signing it never loads the scans again */}
      <EncounterImaging key="scans" patientId={enc.patient_id} encounterId={enc.encounter_id} note={w.note} editable={w.editable} open={w.open} transcript={conv.current?.text === w.transcript ? null : w.transcript} wait={scanWait} again={`${w.enc.notes?.length}|${amb.openHolds.length}|${amb.phase === "discarded"}`} />
      {(draft ? !mid : !w.open) && before}
    </div>);
  return (
    <Shell wide own={assistant || ambientOn} right={draft ? <SaveState w={w} />
      : w.open && w.dirty && w.words.trouble ? <span className="warn" role="status" data-testid="unsaved">Not saved on the server until you make the note.</span> : undefined} crumb={<><a href={link("/patients")}>Patients</a><span aria-hidden="true">›</span><b>{enc.last_name}, {enc.first_name}</b></>}>
      <div className="ws" data-testid="workspace" data-encounter={enc.encounter_id} data-patient={enc.patient_id} data-stage={!w.open ? "closed" : draft ? "note" : "before"}>
        {/* One tree for both widths, so turning the tablet never rebuilds the header, the note or the scans (the dictation and the questions move, their words are kept). In one column (upright tablet,
            200% zoom) the dictation comes first only until there is a draft; then the review and the exam lead. */}
        {assistant && <Assistant a={helper} enc={enc} live={live} off={off} mic={dict} beside={mid && side} made={!!w.note} differs={under} ask={ask} once={once}
          menu={<><TalkItems live={talker} /><ReaderItem /></>}
          ready={<><Talk live={talker} only={first} here={w.enc.patient_id} ask={ask} off={off} />{isRead && <p className="muted small" role="status">Reading that…</p>}<ReaderLine again={ask} /><Cards c={cmd} off={off} /><MyPlans own={helper.own} made={!!w.note} off={off} /><Told a={helper} off={off} /><Ready a={helper} made={!!w.note} off={off} add={() => { if (w.note && !dict.pending) setFinishing("said"); }} />{fixes}</>} />}
        <div className={mid ? "paperlay" + (side ? "" : " closed") : "onecol"}>
          <div className="paper"><Header enc={enc} open={w.open} secs={w.secs} provider={w.provider} refresh={w.refreshChart} menu={menu} />
            {!mid && w.open && (!w.note || ambientOn) && dictation}{!mid && w.open && review}{!mid && evidence}
            {center}
            {!mid && w.open && w.note && !ambientOn && dictation}</div>
          {mid && side && <aside className="margin" aria-label="Dictation and review">{dictation}{review}{evidence}{draft && <section className="sec ctxbox">{before}</section>}</aside>}
        </div>
        {helper.shield && <div className="shield" />}{helper.facing && <ForPatient key={helper.facing.n} a={helper} enc={enc} f={helper.facing} />}
        {w.open && w.provider && <CancelVisit id={id} unsaved={w.dirty} busy={waits} shown={cancelling} onClose={() => setCancelling(false)} />}
        {years && <GlanceDialog enc={enc} onClose={() => setYears(false)} />}
        <ActionBar w={w} live={live} facts={helper.current} reminders={helper.reminders} medsLeft={takes.left} onWrite={(x) => setWriting(startWriting([x]))} />
      </div>
    </Shell>
  );
}
