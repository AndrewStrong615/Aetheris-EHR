"use client";
// The caller's work queue as entries of the patient list: orders, referrals, prescriptions to send, claims to review; for a physician also the images nobody has read (GET
// /imaging/unread: each leaves the list only when it is read) and the orders the staff still have open past their time, return visits nobody booked included (GET
// /tasks/overlooked: each leaves when they close it, book it or choose a new day).
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText, go, type Role } from "@/lib/api";
import { Write } from "@/components/Messages";
import { day, EYE } from "@/components/Shell";
import { callsChanged, justMoved, MOVED, moved, NewsBar, TASKS } from "@/components/Calls";
import { leaveWith } from "@/lib/assistant/handover";
import { KINDS } from "@/components/Imaging";
import { TryAgain } from "@/components/TryAgain";
import { byPatient, sameWords } from "@/lib/late";
import { pressing, scanEntries, toClaims } from "@/lib/unfinished";
import { useLists } from "@/lib/useLists";
import { nameOf, Say, type Act, type Item, type Source } from "./Rows";
import { dateWords } from "@/lib/time";

type How = "done" | "waiting" | "not-done";
const ymd = (d: Date) => d.toLocaleDateString("en-CA");   // YYYY-MM-DD, local
const ASKED = ["order", "referral", "rx", "clinical", "letter", "call"];   // a physician must hear if it was not done
// A referral ends when its report is back (a physician then gets the task to read it), not when it was sent: that is Waiting.
type Words = Record<"button" | "ask" | "hint" | "saved" | "save", Record<How, string>>;
const REF: Words = {
  button: { done: "Report is back", waiting: "Waiting", "not-done": "No report" },
  ask: { done: "Who sent the report, and what does it say?", waiting: "What are you waiting for?", "not-done": "Why will no report come?" },
  hint: { done: "e.g. Dr. Lee, faxed today: no tear, return in 6 weeks", waiting: "e.g. sent to Dr. Lee, visit on the 14th", "not-done": "e.g. patient declined, or did not go" },
  saved: { done: "Closed. The report is on the physicians' list to read.", waiting: "Kept here until the day you chose.", "not-done": "Closed. The physicians have a task about it." },
  save: { done: "Report is back", waiting: "Keep waiting", "not-done": "Close without a report" },
};
const ANY: Words = {
  button: { done: "Done", waiting: "Waiting", "not-done": "Not done" },
  ask: { done: "What was done?", waiting: "What are you waiting for?", "not-done": "Why was it not done?" },
  hint: { done: "e.g. OCT taken today, in the chart", waiting: "e.g. machine down, booked for the 14th", "not-done": "e.g. patient declined" },
  saved: { done: "Closed, with what was done.", waiting: "Kept here until the day you chose.", "not-done": "Closed as not done." },
  save: { done: "Mark done", waiting: "Keep waiting", "not-done": "Mark not done" },
};
// An order ends with a result (blood test, MRI, scan). A physician gets a task to read it, unless the box is unticked.
const ORD: Words = {
  ...ANY,
  ask: { ...ANY.ask, done: "What was done, and what is the result?" },
  hint: { ...ANY.hint, done: "e.g. ESR 80, CRP 40, report attached", waiting: "e.g. blood drawn today, result due on the 14th" },
};
// The doctor's answer to a patient's call: the desk tells the patient.
const TELL: Words = {
  button: { done: "Patient told", waiting: "Try again later", "not-done": "Not reached" },
  ask: { done: "What did you tell them?", waiting: "What are you waiting for?", "not-done": "What did you try, and why did it not work?" },
  hint: { done: "e.g. told the daughter, coming at 2", waiting: "e.g. left a message, trying again at noon", "not-done": "e.g. called three times, no answer" },
  saved: { done: "Closed: the patient knows.", waiting: "Kept here.", "not-done": "Closed here. The doctors see the call again, with what you wrote." },
  save: { done: "Patient told", waiting: "Keep it", "not-done": "Tell the doctors" },
};
const words = (kind?: string) => (kind === "call" ? TELL : kind === "referral" ? REF : kind === "order" ? ORD : ANY);

type Form = { id: string; kind: string; how: How; text: string; on: string; urgent: boolean; files: File[]; result: boolean };

export function useTasks(me: Role): Source & { load: () => Promise<unknown>; turn: number } {
  const doctor = me === "provider";
  const [rows, setRows] = useState<any[]>([]);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [unread, setUnread] = useState<any[]>([]), [unreadErr, setUnreadErr] = useState("");
  const [late, setLate] = useState<any[]>([]), [lateErr, setLateErr] = useState("");
  const [fresh, setFresh] = useState<any[] | null>(null);   // a newer list, while a form is open: it waits for "Show"
  const [known, setKnown] = useState(false), [looked, setLooked] = useState(!doctor);   // the tasks have come at least once; the other lists have answered
  const [turn, setTurn] = useState(0);   // "Show" was pressed: the list may move once, although a form is open
  const [stale, setStale] = useState("");   // the list could not be read again: says nothing about what was just saved
  const put = (x: any[]) => { now.current.rows = x; setRows(x); setFresh(null); setStale(""); setKnown(true); return x; };
  const loadUnread = () => api("/imaging/unread").then((x) => { setUnread(x); setUnreadErr(""); }).catch((x) => setUnreadErr(errText(x)));
  const loadLate = () => api("/tasks/overlooked").then((x) => { setLate(x); setLateErr(""); }).catch((x) => setLateErr(errText(x)));
  const load = (): Promise<any[] | void> => Promise.all([api("/tasks").then(put).catch((x) => setStale(errText(x))), ...(doctor ? [loadUnread(), loadLate()] : [])]).then(([x]) => { setLooked(true); return x as any; });
  useEffect(() => void load(), []);
  // the menu reads these every 20 seconds: what a physician has read or the staff have closed elsewhere leaves the list by itself
  useLists("unread", (x) => { setUnread(x); setUnreadErr(""); }); useLists("overlooked", (x) => { setLate(x); setLateErr(""); });
  const read = useRef(0);   // when this list itself last asked: an older answer of the menu's must not bring a closed task back
  const [open, setOpen] = useState<Form | null>(null);
  const [sending, setSending] = useState("");      // the doctor's answer to a call, about to be sent on the patient's own page (portal_messages.py)
  const [busy, setBusy] = useState(false);
  const now = useRef({ open: open || sending, busy, rows, known }); now.current = { open: open || sending, busy, rows, known };   // rows: set by put() as well, or the menu's equal answer, coming before the page is drawn, counts as a changed list and the next press is refused
  useEffect(() => {   // an answer to a call must not wait for a reload. While a form is open nothing moves
    const news = (e: Event) => {
      const x = (e as CustomEvent).detail, n = now.current;
      if (n.busy || Date.now() - read.current < 3000) return;
      if (JSON.stringify(x) === JSON.stringify(n.rows)) return setFresh(null);
      if (n.open) return setFresh(x);
      if (n.known) moved();   // the first answer moves nothing: no task stood there before
      put(x);
    };
    addEventListener(TASKS, news); return () => removeEventListener(TASKS, news);
  }, []);
  // the task of the open form is not in the list any more: closed or changed by somebody else. What was typed is not thrown away in silence
  const over = (x: any[], failed = false) => { if (!open || x.some((t) => t.task_id === open.id)) return ""; setOpen(null); return ` This task is not open any more${failed ? ": it was probably saved, look at the patient's chart" : ""}.${open.text.trim() && open.text !== "Patient told" ? ` You had written: “${open.text.trim()}”` : ""}`; };
  const show = () => { const x = fresh ?? rows, gone = over(x); if (sending && !x.some((t) => t.task_id === sending && t.portal)) { setSending(""); setMsg({ text: "This task has changed or is done meanwhile. Nothing was sent.", cls: "bad" }); } if (gone) setMsg({ text: gone.trim(), cls: "bad" }); moved(); put(x); setTurn((n) => n + 1); };
  // "Try again" while a form is open: the newer list waits for "Show", like the menu's
  const again = () => !now.current.open ? load() : api("/tasks").then((x) => { if (!now.current.open) return void put(x); setStale(""); setFresh(JSON.stringify(x) === JSON.stringify(now.current.rows) ? null : x); }).catch((x) => setStale(errText(x)));
  // Every ending says what happened, and it stays on file (who, when, what). Waiting keeps the task here until a chosen day.
  const save = async () => {
    if (!open || busy) return;
    setBusy(true);
    let failed = "";
    try {
      // page after page; one that is already stored is not stored twice, so after a failure the same form can simply be sent again
      if (open.how === "done") for (const f of open.files) await api(`/tasks/${open.id}/report`, { raw: f, type: f.type });
      const r = await api<any>(`/tasks/${open.id}/done`, { body: { outcome: open.how, resolution: open.text, check_on: open.how === "waiting" ? open.on : undefined, ...(open.kind === "order" && open.how === "done" && !open.result && !open.files.length && { result_to_read: false }) } });
      setOpen(null); setMsg({ text: r.note ?? words(open.kind).saved[open.how] + (open.kind === "order" && open.how === "done" && open.result && !doctor ? " The result is on the physicians' list to read." : "") + (open.urgent && open.how === "waiting" && ASKED.includes(open.kind) && open.kind !== "call" && !doctor ? " It is urgent, so the physicians have been told." : ""), cls: "ok" });
    } catch (x: any) { failed = x?.status ? errText(x) : "No answer from the server."; setMsg({ text: failed, cls: "bad" }); }
    const x = await load(), gone = failed && x ? over(x, failed === "No answer from the server.") : "";
    if (gone) setMsg({ text: failed + gone, cls: "bad" });
    read.current = Date.now(); setBusy(false);
    if (open.kind === "call") callsChanged();
  };
  const today = ymd(new Date());
  const ahead = (days: number) => ymd(new Date(Date.now() + days * 864e5));
  const isToday = (t: any) => t.title === "Call the patient: come today";   // the server allows "later today" only
  const start = (t: any, how: How) => sending ? undefined : justMoved() ? setMsg({ text: MOVED, cls: "bad" }) : setOpen({ id: t.task_id, kind: t.kind, how, text: open?.id === t.task_id && open!.text !== "Patient told" ? open!.text : t.kind === "call" && how === "done" ? "Patient told" : "", on: t.kind === "call" ? (isToday(t) ? today : ahead(1)) : ahead(t.urgent ? 1 : 7), urgent: t.urgent, files: open?.id === t.task_id && open!.how === how ? open!.files : [], result: open?.id === t.task_id ? open!.result : true });   // the same form keeps its file input

  const task = (t: any): Item => {
    const who = `${t.last_name}, ${t.first_name}`, over = t.due_on && t.due_on < today, call = t.kind === "call" ? `, ${t.first_name} ${t.last_name}` : "";
    // from the usual one to the rare ones: the first is the row's button, the others stand behind the three dots
    const acts: Act[] = [
      ...(t.portal ? [{ label: "Send it", aria: `Send the doctor's answer to ${t.first_name} ${t.last_name} on the portal`, open: sending === t.task_id, off: !!sending, run: () => { if (justMoved()) return setMsg({ text: MOVED, cls: "bad" }); setOpen(null); setMsg(null); setSending(t.task_id); } }] : []),
      ...(t.kind === "follow-up" || t.title.startsWith("Call the patient: come") ? [{ label: "Book", aria: `Book ${who}`, run: () => t.call_id ? go(`/patients?call=${t.call_id}&task=${t.task_id}`) : leaveWith("/patients", { to: "book", p: t }) }] : []),
      ...(t.paper_id ? [{ label: "Open paper", aria: `Open the paper of ${who}`, run: () => go(`/paper?id=${t.paper_id}`) }] : []),
      ...(t.letter_id ? [{ label: "Open letter", aria: `Open the letter of ${who}`, run: () => go(`/letter?id=${t.letter_id}`) }] : []),
      ...(t.title.startsWith("Take-home page is out of date") ? [{ label: "Open page", aria: `Open the take-home page of ${who}`, run: () => go(`/summary?id=${t.encounter_id}`) }] : []),
      ...(t.kind === "claim-rejected" ? [{ label: "Claims", run: () => go("/claims") }] : []),
      ...(toClaims(t) ? [{ label: t.kind === "claim-review" ? "Review" : "Answer", run: () => go("/claims") }]
        : (["done", "waiting", "not-done"] as How[]).filter((h) => h === "done" ? t.kind !== "letter" : h !== "not-done" || ASKED.includes(t.kind)).map((h) => ({ label: `${words(t.kind).button[h]}…`, aria: `${words(t.kind).button[h]}… ${t.title}${call}`, open: open?.id === t.task_id && open!.how === h, run: () => start(t, h) }))),
    ];
    return {
      key: `task ${t.task_id}`, pid: t.patient_id, p: t.patient_id ? t : null, name: "System", testid: "pl-task",
      group: pressing(t, today) ? "first" : t.patient_id ? "away" : "none", rank: t.urgent ? 0 : 1, at: t.due_on ?? t.created_at, what: `${t.wait ? "WAIT, ask the doctor: " : ""}${t.title}${t.urgent ? " (urgent)" : over ? " (late)" : ""}`, hot: !!t.wait,
      line: <><span className="what"><b>{t.title}</b> {EYE(t.eye, t.title)}</span>
        {(t.due_on || t.detail) && <span className="sub2" style={{ whiteSpace: "pre-line" }}>{[t.due_on && `${over ? "overdue since" : "due"} ${dateWords(t.due_on)}`, t.detail].filter(Boolean).join(" · ")}</span>}
        {t.wait && <span className="bad sub3" role="alert" data-testid="wait"><b>WAIT, ask the doctor before it is called in.</b> New on the chart since it was ordered: {t.wait}</span>}</>,
      pill: t.urgent ? ["urgent", "bad"] : over ? ["late", "warn"] : undefined, act: acts[0], menu: acts.slice(1),
      form: sending === t.task_id && t.portal ? <Write pid={t.patient_id} name={`${t.first_name} ${t.last_name}`} seen={t.portal.seen} task={t.task_id} start={t.portal.words} label={`To ${t.first_name} ${t.last_name}: the doctor’s answer, as the patient will read it`}
        done={() => { setSending(""); setMsg({ text: `Sent to ${t.first_name} ${t.last_name}. If it is not read within a few hours, you will be asked to call.`, cls: "ok" }); void load(); callsChanged(); }} close={() => { setSending(""); if (fresh) { moved(); put(fresh); } }} /> : open?.id === t.task_id && <form className="row" onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <label style={{ flex: "1 1 240px" }}>{t.kind === "call" && <b>{t.first_name} {t.last_name}: </b>}{words(t.kind).ask[open!.how]}<input key={open!.how} autoFocus required minLength={2} maxLength={500} value={open!.text} placeholder={words(t.kind).hint[open!.how]} onChange={(e) => setOpen({ ...open!, text: e.target.value })} /></label>
        {open!.how === "waiting" && <label>Check again on{t.kind === "call" ? (isToday(t) ? " (today)" : " (within 3 days)") : open!.urgent ? " (within 7 days)" : ""}<input type="date" required min={today} max={t.kind === "call" ? (isToday(t) ? today : ahead(3)) : ahead(open!.urgent ? 7 : 180)} value={open!.on} onChange={(e) => setOpen({ ...open!, on: e.target.value })} /></label>}
        {open!.how === "done" && ["referral", "order"].includes(t.kind) && !DEMO && <label>The report itself (PDF or photos; check the name on it)<input type="file" multiple accept="application/pdf,image/jpeg,image/png" onChange={(e) => setOpen({ ...open!, files: Array.from(e.target.files ?? []) })} /></label>}
        {open!.how === "done" && t.kind === "order" && !doctor && <label className="row"><input type="checkbox" checked={open!.result} onChange={(e) => setOpen({ ...open!, result: e.target.checked })} /> A physician still has to read the result (untick only if there is no result)</label>}
        <button className="primary mini" disabled={busy}>{busy ? "Saving..." : words(t.kind).save[open!.how]}</button>
        <button type="button" className="mini" onClick={() => { setOpen(null); if (fresh) { moved(); put(fresh); } }}>Back</button>
      </form>,
    };
  };
  // Taken, sent or filed outside a visit, or left unread when their visit was signed. Each stays until a physician records a read.
  const scan = (s: any): Item => {
    const n = s.scans.length, kinds = [...new Set(s.scans.map((x: any) => `${KINDS[x.kind] ?? x.kind} ${x.eye}`))].join(", "), one = KINDS[s.kind] ?? s.kind;
    return { key: n ? `scans ${s.encounter_id} ${!!s.urgent}` : `scan ${s.study_id}`, pid: s.patient_id, p: s, testid: "unread-images", group: s.urgent ? "first" : "away", rank: 1, at: s.signed_visit ? day(s.signed_visit) : s.created_at,
      what: n > 1 ? `${n} scans to read` : n ? "1 scan to read" : `${one} to read`,
      line: n ? <><span className="what"><b>{n === 1 ? "1 scan" : `${n} scans`} to read</b> {kinds}</span><span className="sub2">visit of {day(s.signed_visit)}, signed without a read</span></>
        : <><span className="what"><b>{one}</b> {EYE(s.eye)} to read</span><span className="sub2">{s.signed_visit ? `visit of ${day(s.signed_visit)}${s.read_outdated_at ? "" : ", signed without a read"}` : `filed ${day(s.created_at)}`}{s.read_outdated_at ? " · images changed after the read" : ""}{s.description ? ` · ${s.description}` : ""}{s.note ? `: ${s.note}` : ""}</span></>,
      pill: s.urgent ? ["urgent", "bad"] : undefined,
      act: n ? { label: n > 1 ? `Read ${n} scans` : "Read scan", aria: `Read ${n === 1 ? "the scan" : `the ${n} scans`} of ${nameOf(s)}`, run: () => go(`/imaging?visit=${s.encounter_id}`) }
        : { label: s.kind === "outside_report" ? "Read report" : "Read", aria: `Read ${one} ${s.eye} of ${nameOf(s)}`, run: () => go(`/imaging?id=${s.study_id}`) } };
  };
  // Still open with the staff after the day it was wanted or put off to: ask them, or call the patient.
  const behind = ([t, ...more]: any[]): Item => ({
    key: `late ${t.task_id ?? t.recall_id}`, pid: t.patient_id, p: t, testid: "overlooked", group: t.urgent ? "first" : "away", rank: 1, at: t.due_on ?? t.created_at, what: `${t.title} (${t.urgent ? "urgent, " : ""}late with staff)`,
    line: <><span className="what"><b>{t.title}</b> {EYE(t.eye, t.title)}</span><span className="sub2" style={{ whiteSpace: "pre-line" }}>{t.role === "frontdesk" ? "front desk" : t.role}{t.kind === "referral" && " · referral"} · {[t, ...more].map((x) => (x.due_on ? `overdue since ${x.due_on}` : `open since ${day(x.created_at)}`)).join(", ")}{t.detail && t.kind !== "rx" ? ` · ${t.detail}` : ""}</span></>,
    pill: t.urgent ? ["urgent, late with staff", "bad"] : ["late with staff", "warn"], act: { label: "Open chart", aria: `Open the chart of ${nameOf(t)}`, run: () => go(`/patient?id=${t.patient_id}`) } });
  const w = open && fresh?.find((t) => t.task_id === open.id)?.wait, isNew = w && w !== rows.find((t) => t.task_id === open!.id)?.wait;   // the open form is about a drug that the chart has just ruled out
  return {
    items: [...rows.map(task), ...(doctor ? scanEntries(unread).map(scan) : []), ...(doctor ? byPatient(late).flatMap(sameWords).map(behind) : [])],
    busy: !!open || !!sending || busy, turn, load, ready: (known || !!stale) && looked, lost: !!(stale || unreadErr || lateErr),
    news: fresh && open && <NewsBar hot={!!isNew} onShow={show}>{isNew ? <b>WAIT, ask the doctor before it is called in. {w}</b> : "The tasks have changed"}</NewsBar>,
    head: <><Say m={msg} />
      <TryAgain what={known ? "Could not refresh the tasks." : "The tasks could not be loaded."} err={stale} again={again} />
      <TryAgain what="Could not check for unread images." err={unreadErr} again={loadUnread} />
      <TryAgain what="Could not check for overdue orders and return visits." err={lateErr} again={loadLate} /></> };
}
