"use client";
// The one patient list (andrew, 2026-12-31: "too many lists of people, make it simple, one organized list"). It took the place of Today, Schedule, Tasks and Patients.
// One row per patient, whatever is open for them, from top to bottom: First (must not wait) · Here now · the bookings of the day (front desk) · Not here, needs you (the oldest first) ·
// tasks about nobody · what is over for today, folded. Each kind of work is a source of its own (components/list/use*.tsx) and keeps its own rules; lib/patientList.ts puts them
// together, and its test proves that nobody gets lost there. Anybody else is found with the search in the menu (Ctrl K).
// NOTHING MOVES while a form is open or an answer is begun: what is new is announced at the bottom of the window. After the list has changed, a press within 0.7 seconds does nothing: it was
// meant for what stood there before.
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { api, DEMO, errText, go, qs, role, type Role } from "@/lib/api";
import { awaits, HANDED } from "@/lib/assistant/handover";
import { startVisit } from "@/lib/assistant/useCommands";
import { shortcutBlocked } from "@/lib/keys";
import { elsewhere, arrange, GROUPS, hold, shape, type Group, type Row } from "@/lib/patientList";
import { mayJoin } from "@/components/JoinCharts";
import { AssistantHint, LEFT_OUT } from "@/components/Demo";
import { DemoReset, Shell } from "@/components/Shell";
import { CallWords, NewsBar, useDoctorCalls, useWaitingCalls } from "@/components/Calls";
import { PatientPicker } from "@/components/PatientPicker";
import { nameOf, PatientRow, type Item } from "@/components/list/Rows";
import { useDay } from "@/components/list/useDay";
import { useDesk } from "@/components/list/useDesk";
import { useFaxes } from "@/components/list/useFaxes";
import { useDoubles } from "@/components/list/useDoubles";
import { useFollowUps } from "@/components/list/useFollowUps";
import { useTasks } from "@/components/list/useTasks";
import { useApprovals } from "@/components/list/useApprovals";
import { usePlans } from "@/components/list/usePlans";
import { usePictures } from "@/components/list/usePictures";
import { useSurgery } from "@/components/list/useSurgery";
import { useGlasses } from "@/components/list/useGlasses";
import { useStock } from "@/components/list/useStock";
import { useSooner } from "@/components/list/useSooner";
import { useTexts } from "@/components/list/useTexts";
import { useMessages } from "@/components/list/useMessages";
import { useSurveys } from "@/components/list/useSurveys";
import { useToMove } from "@/components/list/useToMove";
import { useVisits } from "@/components/list/useVisits";
import { minsSince, span } from "@/lib/time";
import { useOffices } from "@/lib/offices";
import { TryAgain } from "@/components/TryAgain";

const AWAY: Partial<Record<Role, string>> = { biller: "To do" };
const WAIT_FOR_ALL = 1500;   // ms: a list that answers later than this comes in by itself; until then one line says "Loading"

// Shell shows its content only once the server has said who is signed in, so everything below knows the role from the beginning.
export default function Patients() { return <Shell crumb={<b>Patients</b>}><List /></Shell>; }

function List() {
  const me = role() ?? "biller", tech = me === "technician", doctor = me === "provider", desk = me === "frontdesk" || me === "admin", clinical = doctor || tech || me === "admin";
  const [day, setDay] = useState(desk || !!qs("call") || qs("show") === "day" || awaits("book", "move", "day"));   // the bookings: the desk's work; anybody else sees them when they ask
  const [pick, setPick] = useState<"" | "walk-in" | "find">(qs("show") === "find" || awaits("register") ? "find" : "");
  const [err, setErr] = useState(""), [folded, setFolded] = useState(true);
  useEffect(() => { const f = () => { if (awaits("book", "move", "day")) setDay(true); }; addEventListener(HANDED, f, true); return () => removeEventListener(HANDED, f, true); }, []);   // told to the assistant while the page is open

  const ups = useFollowUps(desk), tasks = useTasks(me), place = useOffices(), visits = useVisits(clinical, me, place);
  const book = useDay(day, desk, () => { void ups.load(); }, place);
  const toMove = useToMove(desk, { again: book.got, busy: book.adding, onMove: (a) => book.move(a, true) }), sooner = useSooner(desk, { again: book.got, busy: book.adding, onGiven: () => { void book.load(); void ups.load(); } }), doubles = useDoubles(mayJoin()), approvals = useApprovals(desk || me === "biller"), plans = usePlans(desk || me === "biller"), pictures = usePictures(me), stock = useStock(tech || me === "admin"), pairs = useGlasses(desk || tech), surgery = useSurgery(doctor || desk || tech, () => { void ups.load(); }), texts = useTexts(desk, { busy: book.adding, again: () => { void ups.load(); void book.load(); }, move: book.move }), agent = useDesk(desk, () => { void ups.load(); void book.load(); }, texts.told);
  const written = useMessages(desk || me === "biller"), surveys = useSurveys(desk);
  const faxes = useFaxes(desk, (id) => void ups.book(id), () => { void tasks.load(); });
  const waiting = useWaitingCalls(!DEMO && (desk || tech)), calls = useDoctorCalls({ on: !DEMO && doctor, answered: tasks.load });
  const [came] = useState(() => qs("at"));   // "/patients?at=call <id>": one entry, from "What is left before I go home?" (lib/assistant/leftToday.ts). Its row is brought into sight, unfolded, a call with its answer open
  const [answering, setAnswering] = useState<Record<string, boolean>>(came.startsWith("call ") ? { [came.slice(5)]: true } : {});   // the call cards that stand open

  const phone: Item[] = [...calls.open.map((c): Item => {
    const open = !!answering[c.call_id], who = `${c.first_name} ${c.last_name}`;
    return { key: `call ${c.call_id}`, pid: c.patient_id, p: c, testid: "call-row", group: c.first ? "first" : "away", rank: 0, at: c.taken_at, time: span(minsSince(c.taken_at)), what: `called: “${c.said}”`,
      line: <><CallWords c={c} />{!open && calls.begun(c.call_id) && <span className="warn">You have begun an answer: it is not sent yet.</span>}</>,
      pill: c.state === "told" ? ["not told yet", "bad"] : c.state === "callback" ? ["to call back", c.first ? "bad" : "warn"] : c.first ? ["on the phone", "bad"] : ["called"], body: calls.card(c), open,
      act: { label: open ? "Close" : "Answer", aria: `${open ? "Close the call" : "Answer the call"} of ${who}`, open, run: () => setAnswering((x) => ({ ...x, [c.call_id]: !open })) } };
  }), ...waiting.rows.map((c): Item => ({ key: `call ${c.call_id}`, pid: c.patient_id, p: c, testid: "waits-row", group: c.first ? "first" : "away", rank: 1 /* what the staff can do themselves stands before it */, at: c.taken_at, time: span(minsSince(c.taken_at)), what: `called: “${c.said}”`, line: waiting.line(c), pill: ["with the doctor", c.first ? "bad" : ""] }))];

  const shownToo = new Set(book.items.map((x) => `visit ${(x.p as any).encounter_id}`));
  // an administrator sees the bookings and the visits: a visit that has its booking on the list stands there already, unless it must not wait
  const seen = visits.items.filter((x) => me !== "admin" || x.group === "first" || !shownToo.has(x.key) && (book.isToday || x.group !== "done"));
  const sources = [visits, tasks, book, ups, toMove, sooner, doubles, approvals, plans, agent, pictures, stock, pairs, surgery, faxes, texts, written, surveys], every = [...seen, ...phone, ...book.items, ...toMove.items, ...sooner.items, ...tasks.items, ...ups.items, ...doubles.items, ...approvals.items, ...plans.items, ...agent.items, ...pictures.items, ...stock.items, ...pairs.items, ...surgery.items, ...faxes.items, ...texts.items, ...written.items, ...surveys.items];
  // one office is chosen: whoever has nothing but a visit or a booking at another one is not shown. Nobody who must not wait, and never in silence (`far` below)
  const [wide, setWide] = useState(false);      // everybody for a moment: the page still knows where this desk is, or a patient at the wrong one would be checked in without a question
  const far = elsewhere(every, place.mine), off = wide ? new Set<string>() : far, all = every.filter((x) => !off.has(x.pid ?? x.key)), away1 = (e: any) => off.has(e.patient_id);
  const settled = sources.every((x) => x.ready) && waiting.ready && calls.ready && place.ready, lost = [...sources, waiting, calls].some((x) => x.lost), [late, setLate] = useState(false);
  useEffect(() => { const t = setTimeout(() => setLate(true), WAIT_FOR_ALL); return () => clearTimeout(t); }, []);
  const come = useRef(false); come.current ||= settled || late;   // the first picture is whole; later answers never blank the list

  const met = useRef(false); met.current ||= !!came && all.some((x) => x.key === came); const over1 = !!came && settled && !lost && !met.current, reached = useRef(false);
  useEffect(() => { reached.current ||= come.current && met.current; });      // it stands on the page, not only in an answer; brought into sight once, never again when a list is read anew

  // ---------- one row per patient; nothing moves while somebody is in the middle of something
  const busy = sources.some((x) => x.busy) || waiting.busy || calls.busy() || !!pick, view = `${book.view} ${tasks.turn} ${calls.turn} ${faxes.turn} ${day} ${place.mine}`, [shown, show] = useState(0);
  const last = useRef<{ view: string; rows: Row<Item>[]; lost: boolean } | null>(null), was = last.current, here = `${view} ${shown}`;
  let rows: Row<Item>[], fresh: Item[] = [];
  // what did not load at first and is here now, after "Try again", was asked for: it is shown, not announced
  if (busy && come.current && was?.view === here && !(was.lost && !lost)) ({ rows, fresh } = hold(was.rows, all, (a, b) => ({ ...b, next: a.next })));
  else rows = arrange(all);
  if (come.current) last.current = { view: here, rows, lost };
  const hot = fresh.find((x) => x.group === "first" && x.p?.last_name);

  // ---------- a press right after something moved was meant for what stood there before
  const at = useRef("");   // the patient in whose row the cursor stands
  const box = useRef<HTMLDivElement>(null), stood = useRef(""), timer = useRef<ReturnType<typeof setTimeout>>(undefined), look = come.current ? shape(rows) : "";
  useLayoutEffect(() => {
    const el = box.current, now = `${look}\n${el?.offsetTop}`;
    if (el && stood.current && stood.current !== now) { el.dataset.moved = ""; clearTimeout(timer.current); timer.current = setTimeout(() => { delete el.dataset.moved; }, 700); }
    if (look) stood.current = now;
    // the row somebody was working in has moved to another group and was drawn anew: the keyboard goes on from there
    if (el && at.current && document.activeElement === document.body) {
      const li = el.querySelector<HTMLElement>(`.li[data-patient="${at.current}"]`), card = [...(li?.querySelectorAll<HTMLElement>("[data-testid=call]") ?? [])].find((x) => x.offsetParent);
      if (li) { if (!card) li.tabIndex = -1; (card ?? li).focus({ preventScroll: true }); }
    }
  });
  useEffect(() => {
    const f = (e: Event) => { at.current = box.current?.contains(e.target as Node) ? (e.target as Element).closest<HTMLElement>(".li")?.dataset.patient ?? "" : ""; };
    document.addEventListener("focusin", f); document.addEventListener("pointerdown", f); return () => { document.removeEventListener("focusin", f); document.removeEventListener("pointerdown", f); };
  }, []);
  useEffect(() => () => clearTimeout(timer.current), []);

  const next = rows.flatMap((r) => r.items).find((x) => x.next && x.visit && !x.gone);
  useEffect(() => {
    const key = (ev: KeyboardEvent) => { if (ev.key === "n" && next && !shortcutBlocked(ev)) { ev.preventDefault(); next.visit!(); } };
    addEventListener("keydown", key); return () => removeEventListener("keydown", key);
  });

  useEffect(() => { if (book.to && rows.some((r) => r.group === "done" && r.items.some((x) => x.key === book.to!.key))) setFolded(false); }, [book.to, look]);      // pressed in the week, and over already
  const inGroup = (g: Group) => rows.filter((r) => r.group === g), over = inGroup("done");
  const mineToday = (visits.rows ?? []).filter((e) => !away1(e)), day1 = mineToday.filter((e) => !["signed", "billed"].includes(e.status) && !e.left_unseen), signed = mineToday.length - mineToday.filter((e) => !["signed", "billed"].includes(e.status)).length;
  const sent = mineToday.filter((e) => e.intake_done_at).length, isHere = (r: Row<Item>) => r.items.some((x) => x.group === "here" || x.visit && x.group === "first"), needs = rows.filter((r) => ["first", "away", "none"].includes(r.group) && !isHere(r) && r.items.some((x) => x.testid !== "waits-row" /* waits for a doctor, not for them */)).length;
  const absent = needs > 0 && `${needs} not here need${needs === 1 ? "s" : ""} you`, coming = book.rows.filter((a) => a.status === "scheduled" && !away1(a)).length;
  const sub = (doctor ? [`${day1.length} here`, absent, signed > 0 && `${signed} signed`]
    : tech ? [`${day1.filter((e) => !e.intake_done_at).length} wait for you`, absent, sent > 0 && `${sent} sent to the doctor`]
    : desk ? [book.isToday && `${coming} still to come`, needs > 0 && `${needs} to call, book or print`] : [`${needs} to do`]).filter(Boolean);
  const TITLE: Record<Group, ReactNode> = { first: "First", here: "Here now", day: book.title, away: AWAY[me] ?? "Not here, needs you", none: faxes.items.some((x) => x.group === "none") ? "On no chart yet" : "Tasks about nobody in particular",
    done: tech ? "Sent to the doctor today" : doctor ? "Signed today" : book.isToday ? "Checked out, missed or cancelled today" : "Over that day" };
  const walkIn = (pid: string) => startVisit(pid, "provider").then(go).catch((x) => setErr(`${errText(x)}${place.several && !place.mine && x?.status === 422 ? ". Choose yours at the top of this page, then start again." : ""}`));
  // one real button on the page: whoever must not wait, then whoever stands at the desk to leave, then the next one
  const has = (f: (x: Item) => unknown) => rows.find((r) => r.items[0].act && !r.items[0].act.open && !r.items[0].gone && (["first", "here", "day"].includes(r.group) || r.items.length === 1) && f(r.items[0]));
  const solid = has((x) => x.group === "first") ?? has((x) => x.strong) ?? has((x) => x.next);
  const row = (r: Row<Item>) => <PatientRow key={r.id} row={r} n={r.items[0] === next} solid={r === solid} at={book.to?.key ?? (reached.current ? "" : came)} again={book.to?.n} />;
  return <>
    <div className="ph"><div><h1>Patients</h1>
      <div className="sub" data-testid="day-line">{new Date().toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}{come.current && ["", ...(lost ? ["not everything could be loaded"] : sub)].join(" · ")}</div></div>
      <div className="r row">{place.several && <select className="bare" aria-label="Office" data-testid="office" value={place.mine} onChange={(e) => { setWide(false); place.setMine(e.target.value); }}><option value="">All offices</option>{place.all.map((o) => <option key={o.office_id} value={o.office_id}>{o.name}</option>)}</select>}{day && book.tools}{(doctor || tech) && !day && <button className="word" onClick={() => { setDay(true); book.openWeek(); }}>Schedule</button>}{doctor && <button onClick={() => setPick(pick === "walk-in" ? "" : "walk-in")} aria-expanded={pick === "walk-in"}>{pick === "walk-in" ? "Close" : "+ Walk-in"}</button>}{day && book.add}</div></div>
    {pick === "walk-in" && <div className="card"><PatientPicker key="walk-in" action="Start visit" onPick={(p) => walkIn(p.patient_id)} /></div>}
    {pick === "find" && <div className="card"><PatientPicker key="find" action="Open chart" onPick={(p) => go(`/patient?id=${p.patient_id}`)} /><button className="mini" onClick={() => setPick("")}>Close</button></div>}
    {DEMO && doctor && <AssistantHint />}
    <div className="listhead">
      <TryAgain what="Which office each visit is at could not be loaded." err={place.lost} again={place.load} />
      {come.current && wide && far.size > 0 && <p className="muted sm" role="status" data-testid="wide">Patients of all offices are shown. <button type="button" className="word" onClick={() => setWide(false)}>Only {place.name(place.mine)}</button></p>}
      {come.current && off.size > 0 && <p className="muted sm" role="status" data-testid="far">{off.size} {off.size === 1 ? "patient is" : "patients are"} not shown: {off.size === 1 ? "a visit" : "visits"} at another office. <button type="button" className="word" onClick={() => setWide(true)}>Show all offices</button></p>}
      {err && <p className="bad" role="alert">{err}</p>}
      {over1 && <p className="warn" role="status" data-testid="at-gone">What you came for does not stand on this list now: it is finished, or it stands elsewhere, on the patient’s visit for example.</p>}
      {visits.head}{tasks.head}{calls.failed}{waiting.head}{ups.head}{toMove.head}{sooner.head}{doubles.head}{approvals.head}{plans.head}{pictures.head}{faxes.head}{surveys.head}{stock.head}{pairs.head}{surgery.head}{texts.head}{written.head}{agent.head}
    </div>
    {book.head}
    {day && book.weekly}{day && sooner.fold}
    {calls.anything && <section ref={calls.all} tabIndex={-1} aria-label="Answered calls" data-testid="calls-above">{calls.above}</section>}
    {!come.current ? <div className="nextcard skel" aria-busy="true"><span /><span /><span /></div> : (
      <div className="qlist one" ref={box} aria-label="Patients" role="region" data-testid="patient-list">
        {rows.length === 0 && !day && <div className="empty big" data-testid="empty-day"><b>{lost ? "Not everything could be loaded." : settled ? me === "biller" ? "No tasks waiting." : "Nobody is here, and nobody needs you." : "Loading…"}</b>
          <span>{lost ? "So somebody may be waiting. Press Try again above." : clinical ? "Patients appear here as soon as the front desk checks them in." : "New ones appear here by themselves."}</span>
          <span className="row">{doctor && <button className="primary" onClick={() => setPick("walk-in")}>Start a walk-in</button>}{DEMO && <DemoReset className="" />}</span></div>}
        {GROUPS.filter((g) => g !== "done").map((g) => { const some = inGroup(g); return (some.length > 0 || g === "day" && day) && <section key={g} aria-labelledby={`g-${g}`} data-group={g}>
          <h2 className={"grp" + (g === "first" ? " urg" : "")} id={`g-${g}`}>{g === "first" && <i className="sdot urg" aria-hidden="true" />}<span>{TITLE[g]}</span>{some.length > 0 && <em>{some.length}</em>}</h2>
          {some.length > 0 && <div className="rows">{some.map(row)}</div>}</section>; })}
        {over.length > 0 && <section data-group="done"><button className="fold1" aria-expanded={!folded} onClick={() => setFolded(!folded)}><i className="tri" aria-hidden="true" />{TITLE.done} <em>{over.length}</em></button>
          {!folded && <div className="rows">{over.map(row)}</div>}</section>}
      </div>)}
    {come.current && !settled && <p className="muted sm" role="status">Still loading a part of the list…</p>}
    {come.current && agent.line}
    {come.current && pictures.foot}
    {come.current && stock.foot}
    {come.current && pairs.foot}
    {come.current && faxes.foot}
    <p className="wlfoot">{next && <span className="kh"><kbd>N</kbd> opens the next patient</span>}
      {DEMO && <><span style={{ marginLeft: "auto" }}>Demo data lives only in this browser.</span><button className="link" onClick={() => alert(LEFT_OUT)}>What the demo leaves out…</button><DemoReset className="link" /></>}</p>
    <div className="newsbars">{calls.bar}{tasks.news}
      {fresh.length > 0 && <NewsBar hot={!!hot} onShow={() => show((n) => n + 1)}>{hot ? <b>First: {nameOf(hot.p!)}</b> : "The list has changed"}</NewsBar>}</div>
  </>;
}
