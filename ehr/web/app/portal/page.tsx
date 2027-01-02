"use client";
// The patient's own page, from home (backend/app/portal.py): next visits, the take-home pages, what the doctor released, and the check-in questions before a visit. Made for a telephone and for people who see badly.
// Nobody of the staff is signed in here, and no number of a patient stands anywhere on this page: whose page it is, the server knows from a cookie that no script can read.
//   - Signing in says the same whether a number is known or not.
//   - Ten minutes without a touch, and the page signs out; the Back button never brings anything back.
//   - A message is read when the clinic is open, and the page says so before anything is typed. What may be urgent makes it say "call us"; the server puts it on the doctors' list (backend/app/portal_messages.py).
//   - Visits are booked, moved and cancelled in Booking.tsx, if the clinic has switched that on.
//   - The bill says only what is certain, in the words of the printed statement. Nothing can be paid here.
import { useEffect, useRef, useState } from "react";
import "@/components/checkin/checkin.css";
import "./portal.css";
import { BASE, DEMO, detailText, qs } from "@/lib/api";
import { demoApi } from "@/lib/demo";
import { dateWords } from "@/lib/time";
import { Questions, type Known } from "@/components/checkin/Questions";
import { SummaryPaper } from "@/components/SummaryPaper";
import { Booking, NOTHING, type Offer } from "./Booking";
import { type Bill, BillCard, Messages, type Written } from "./Talk";

type Result = { study_id: string; kind: string; eye: string; taken_on: string; interpretation: string; words: string | null; released_on: string; by: string | null; pictures: { id: string; eye: string; src?: string }[] };
type Me = { first_name: string; today: string; clinic: { name: string; phone: string | null; address_line: string | null; city: string | null; state: string | null; zip: string | null }; visits: { id: string; at: string; on: string; time: string; doctor: string; office?: string | null }[]; pages: { encounter_id: string; on: string; doctor: string }[]; results: Result[]; form: { begun: boolean; sent_on: string | null } | null };
const KIND: Record<string, string> = { fundus_photo: "Photo of the retina", oct_macula: "Scan of the center of the retina", oct_nerve: "Scan of the optic nerve", visual_field: "Visual field test", autofluorescence: "Photo of the retina, autofluorescence", angiography: "Photo of the blood vessels of the retina", front_photo: "Photo of the front of the eye", topography: "Map of the cornea", ultrasound: "Ultrasound of the eye" };
const SIDE: Record<string, string> = { OD: "right eye", OS: "left eye", OU: "both eyes" };
const weekday = (d: string) => new Date(d + "T12:00:00").toLocaleDateString("en-US", { weekday: "long" });
const NO_ANSWER = "No connection right now. Please try again.", QUIET_MS = 600000;

async function ask(method: string, path: string, body?: unknown): Promise<any> {
  if (DEMO) return demoApi("/portal" + path, method, body, "");
  const stop = new AbortController(), t = setTimeout(() => stop.abort(), 20000);
  try {
    const r = await fetch("/api/portal" + path, { method, credentials: "same-origin", cache: "no-store", signal: stop.signal, headers: { "Content-Type": "application/json", "X-Requested-With": "aetheris" }, body: body ? JSON.stringify(body) : undefined }).catch(() => null);
    const data = await r?.json().catch(() => null);
    if (!r || !data || r.status >= 500) throw new Error(NO_ANSWER);
    if (!r.ok) throw Object.assign(new Error(r.status === 422 ? "Please check what you typed." : detailText(data.detail)), { status: r.status });
    return data;
  } finally { clearTimeout(t); }
}

export default function Portal() {
  const [view, setView] = useState<"" | "lost" | "who" | "code" | "home" | "page" | "ask" | "talk" | "book">(""), [say, setSay] = useState(""), [busy, setBusy] = useState(false);
  const [me, setMe] = useState<Me | null>(null), [paper, setPaper] = useState<{ content: any; handed_on: string; out_of_date: boolean; newer_visit: string | null } | null>(null), [known, setKnown] = useState<Known | null>(null), [urgent, setUrgent] = useState(false), [thanks, setThanks] = useState(false);
  const [to, setTo] = useState(""), [born, setBorn] = useState({ m: "", d: "", y: "" }), [code, setCode] = useState(""), [hint, setHint] = useState("");      // hint: only in the public demo, where no message is sent
  const [talk, setTalk] = useState<Written[] | null>(null), [bill, setBill] = useState<Bill | null>(null), [about, setAbout] = useState<"" | "bill">(""), [draft, setDraft] = useState("");      // null: could not be read right now, which the page says
  const [offer, setOffer] = useState<Offer>(NOTHING), [change, setChange] = useState<Me["visits"][0] | null>(null), [told, setTold] = useState("");      // told: what was just booked, moved or cancelled
  const pen = useRef(""), token = useRef(""), last = useRef<() => Promise<boolean>>(async () => true), touched = useRef(0);
  const out = (why = "") => { setMe(null); setOffer(NOTHING); setChange(null); setTold(""); setTalk(null); setBill(null); setDraft(""); setPaper(null); setKnown(null); setUrgent(false); setThanks(false); setCode(""); setBusy(false); token.current = ""; setSay(why); setView("who"); };
  const failed = (x: any) => { if (x.status === 401) out(view === "" ? "" : "You were signed out. Please sign in again."); else setSay(x.message); };
  const home = async () => { setSay(""); try { const [m, t, b, o] = await Promise.all([ask("GET", "/me"), ask("GET", "/messages").then((x) => x.messages, () => null), ask("GET", "/bill").catch(() => null), ask("GET", "/booking").catch(() => NOTHING)]); setMe(m); setOffer(o); setTalk(t); setBill(b); setPaper(null); setKnown(null); setView("home"); } catch (x: any) { if (x.status) failed(x); else { setSay(x.message); setView((v) => (v === "" ? "lost" : v)); } } };
  useEffect(() => {
    void (async () => { const as = DEMO && qs("as"); if (as) { history.replaceState(null, "", location.pathname); await ask("POST", "/as", { patient_id: as }).catch(() => {}); } void home(); })();
    const back = (e: PageTransitionEvent) => { if (e.persisted) location.reload(); };
    addEventListener("pageshow", back); return () => removeEventListener("pageshow", back);
  }, []);
  useEffect(() => { scrollTo(0, 0); }, [view]);
  const inside = view === "talk" || view === "book" || view === "home" || view === "page" || view === "ask";
  const leave = async (why = "") => { const kept = view !== "ask" || (await Promise.race([last.current(), new Promise<boolean>((f) => setTimeout(f, 4000, false))])); const gone = await ask("POST", "/leave").then(() => true, () => false);
    out(!gone ? "No connection: this device may still be signed in. Please close the browser." : kept ? why : "You are signed out. Your last answers may be missing."); };
  const go = useRef(leave); go.current = leave;
  useEffect(() => {
    if (!inside) return; touched.current = Date.now();
    const f = () => { touched.current = Date.now(); }, all = ["pointerdown", "keydown", "scroll", "touchmove"];
    all.forEach((k) => addEventListener(k, f, true));
    const t = setInterval(() => { if (Date.now() - touched.current >= QUIET_MS) { touched.current = Date.now(); void go.current("You were signed out because nothing was touched for ten minutes."); } }, 5000);
    return () => { all.forEach((k) => removeEventListener(k, f, true)); clearInterval(t); };
  }, [inside]);

  const day = `${born.y}-${born.m.padStart(2, "0")}-${born.d.padStart(2, "0")}`, real = /^(19|20)\d\d-\d\d-\d\d$/.test(day) && new Date(day + "T12:00:00Z").toISOString?.().slice(0, 10) === day;
  const run = async (f: () => Promise<unknown>) => { if (busy) return; setBusy(true); setSay(""); try { await f(); } catch (x: any) { failed(x); } setBusy(false); };
  const send = () => run(async () => { const r = await ask("POST", "/ask", { contact: to.trim(), dob: day }); token.current = r.token; if (DEMO) setHint(r.hint ?? ""); setCode(""); setView("code"); });
  const enter = () => run(async () => { try { await ask("POST", "/enter", { token: token.current, code }); } catch (x: any) { setCode(""); if (x.status === 410) setView("who"); throw x; } setBorn({ m: "", d: "", y: "" }); setTo(""); await home(); });
  const box = (k: "m" | "d" | "y", label: string, n: number, next?: string) => <label>{label}<input id={`p-${k}`} inputMode="numeric" autoComplete="off" maxLength={n} value={born[k]} placeholder={{ m: "MM", d: "DD", y: "YYYY" }[k]}
    onChange={(e) => { const v = e.target.value.replace(/\D/g, ""); setBorn({ ...born, [k]: v }); if (v.length === n && next) document.getElementById(next)?.focus(); }} onKeyDown={(e) => { if (e.key === "Enter" && real && to.trim()) void send(); }} /></label>;
  const questions = () => run(async () => { const k = await ask("POST", "/form", {}); pen.current = k.pen; setThanks(false); setKnown(k); setView("ask"); });      // pen: only the page that opened them last may write
  const booking = (v: Me["visits"][0] | null) => { setSay(""); setTold(""); setChange(v); setView("book"); };
  const write = (b: "" | "bill") => { setSay(""); setAbout(b); setView("talk"); }, news = talk?.filter((m) => m.new) ?? [], lastWords = talk?.at(-1);
  const phone = me?.clinic.phone, tel = phone ? <a href={`tel:${phone.replace(/[^\d+]/g, "")}`}>{phone}</a> : null, wrong = say && <p className="wrong" role="alert">{say}</p>;
  const now = <p className="now" role="alert"><b>Please call us now{phone && <>: {tel}</>}.</b> Do not wait for your visit. If you cannot reach us, go to an emergency room.</p>;

  return <main className="tablet portal" data-testid={`portal-${view || "wait"}`}>
    <header><i className="logo" aria-hidden="true" /><span>{me?.clinic.name ?? "Your eye clinic"}</span>{inside && <button type="button" className="word" disabled={busy} onClick={() => void leave()}>Sign out</button>}</header>
    {view === "lost" && <section><h1>No connection</h1><p>Your page cannot be reached right now.</p><button className="primary" onClick={() => { setView(""); void home(); }}>Try again</button></section>}
    {view === "who" && <section><h1>Your page at the eye clinic</h1><p>We send a code to the phone number or e-mail address the clinic has for you.</p>{wrong}
      <label className="one">Your phone number or e-mail address<input autoComplete="username" maxLength={200} value={to} onChange={(e) => { setSay(""); setTo(e.target.value); }} /></label>
      <div className="bornset" role="group" aria-label="Your birthday"><span>Your birthday</span><div className="born">{box("m", "Month", 2, "p-d")}{box("d", "Day", 2, "p-y")}{box("y", "Year", 4)}</div></div>
      <button className="primary" disabled={!real || !to.trim() || busy} onClick={() => void send()}>Send me a code</button>
      {DEMO && <button type="button" className="word" onClick={() => { setTo("214-555-0101"); setBorn({ m: "11", d: "02", y: "1949" }); }}>Demo: fill in the made-up patient Ben</button>}
      <p className="small">No access yet? Ask at the front desk. Something wrong with your eye now? Call the clinic, or 911 in an emergency.</p></section>}
    {view === "code" && <section><h1>Type the code</h1><p>If this number or address belongs to a patient page, a code with 6 digits is on its way. It is good for 10 minutes.</p>{DEMO && hint && <p className="small">In this demo no message is sent. The code is {hint}.</p>}{wrong}
      <input className="code" aria-label="The 6 digits" inputMode="numeric" autoComplete="one-time-code" autoFocus value={code} onChange={(e) => { setSay(""); setCode(e.target.value.replace(/\D/g, "").slice(0, 6)); }} onKeyDown={(e) => { if (e.key === "Enter" && code.length === 6) void enter(); }} />
      <button className="primary" disabled={code.length !== 6 || busy} onClick={() => void enter()}>Sign in</button><button type="button" className="word" onClick={() => { setSay(""); setView("who"); }}>No code came: check the number or ask the clinic</button></section>}
    {view === "home" && me && <section><h1>Hello, {me.first_name}</h1>{wrong}{urgent && now}{thanks && !urgent && <p role="status"><b>Thank you, your answers are with us.</b> Somebody will go through them with you at your visit.</p>}{told && <p role="status"><b>{told}</b></p>}
      {news.length > 0 && <div className="card fresh" data-testid="p-news"><h2>{news.length === 1 ? "The clinic has written to you" : `${news.length} new messages from the clinic`}</h2><button type="button" className="primary" onClick={() => write(news.at(-1)!.bill ? "bill" : "")}>Read {news.length === 1 ? "it" : "them"}</button></div>}
      <div className="card" data-testid="p-visits"><h2>Your next visit</h2>{me.visits.length ? me.visits.map((v) => <div key={v.id} className="end"><p><b>{weekday(v.on)}, {dateWords(v.on)}, {v.time}</b><br />with {v.doctor}{v.office && <><br /><span data-testid="p-office">{v.office}</span></>}</p>{offer.may[v.id] ? <button type="button" className="word" aria-label={`Change or cancel the visit on ${dateWords(v.on)}`} onClick={() => booking(v)}>Change or cancel</button> : offer.on && <small>To change it, please call us.</small>}</div>) : <p>No visit is booked.{!offer.choices.length && !offer.wanted && " Call us to make one."}</p>}
        {offer.wanted ? <p data-testid="p-wanted"><b>Your doctor wants to see you.</b> Please call us to book it{phone && <>: {tel}</>}.</p> : offer.phone && me.visits.length > 0 && <p>You need another visit? Please call us to book it.</p>}{offer.choices.length > 0 && <button type="button" className={me.visits.length ? "word" : "primary"} onClick={() => booking(null)}>{me.visits.length ? "Book another visit" : "Book a visit"}</button>}
        {me.form && (me.form.sent_on ? <div className="end"><span>Check-in questions: answered</span><button type="button" className="word" disabled={busy} onClick={() => void questions()}>Change my answers</button></div>
          : <><p>Answer the check-in questions now and save time at the clinic. About 5 minutes.</p><button type="button" className="primary" disabled={busy} onClick={() => void questions()}>{me.form.begun ? "Go on with the questions" : "Answer the questions"}</button></>)}</div>
      {me.results.length > 0 && <div className="card" data-testid="p-results"><h2>Your results</h2>{me.results.map((r) => <details key={r.study_id} className="res"><summary><span><b>{KIND[r.kind] ?? "Picture of your eye"}</b><small>{[SIDE[r.eye], dateWords(r.taken_on)].filter(Boolean).join(", ")}</small></span></summary>
        <div>{r.words && <p className="forme">{r.words}</p>}{r.pictures.map((i) => <figure key={i.id}><img loading="lazy" src={i.src ? BASE + i.src : `/api/portal/images/${i.id}`} alt={`${KIND[r.kind] ?? "Picture"}${SIDE[i.eye] ? ", " + SIDE[i.eye] : ""}`} />{SIDE[i.eye] && <figcaption>{SIDE[i.eye]}</figcaption>}</figure>)}
          <h3>What your doctor wrote about it</h3><p className="said">{r.interpretation}</p><p className="small">{r.by && `Read by ${r.by}. `}OD means right eye, OS left eye, OU both eyes. Questions? Call us{phone && <> at {tel}</>}.</p></div></details>)}</div>}
      <div className="card" data-testid="p-pages"><h2>After your visits</h2>{me.pages.length ? me.pages.map((p) => <button key={p.encounter_id} type="button" className="rowb" disabled={busy} onClick={() => void run(async () => { setPaper(await ask("GET", `/summaries/${p.encounter_id}`)); setView("page"); })}><span><b>Visit on {dateWords(p.on)}</b><small>{p.doctor}: medicines, plan, next steps</small></span><i className="tri" aria-hidden="true" /></button>)
        : <p>The page you get after a visit will be here, too.</p>}</div>
      <BillCard bill={bill} day={dateWords} again={() => void home()} question={() => write("bill")} />
      <div className="card" data-testid="p-messages"><h2>Messages</h2>{talk === null ? <p>Your messages cannot be shown right now. <button type="button" className="word" onClick={() => void home()}>Try again</button></p>
        : lastWords ? <button type="button" className="rowb" onClick={() => write("")}><span><b>{lastWords.mine ? "You wrote" : `${lastWords.by ?? "The clinic"} wrote`}</b><small className="cut">{lastWords.words}</small></span><i className="tri" aria-hidden="true" /></button>
        : <><p>A question about a visit, a medicine or a paper? We answer here when the clinic is open.</p><button type="button" className="word" onClick={() => write("")}>Write to us</button></>}</div>
      <p className="help"><b>Something wrong with your eye?</b> Call us{phone ? <> now: {tel}</> : " now"}. In an emergency call 911. Do not write a message for that: nobody may read it for hours.</p></section>}
    {view === "page" && paper && <section><button type="button" className="word back" onClick={() => void home()}>Back</button>{wrong}
      {paper.newer_visit ? <p className="now" data-testid="p-old"><b>You were here again on {paper.newer_visit}.</b> What you were told then counts more than this page. Not sure? Call us{phone && <> at {tel}</>}.</p>
        : paper.out_of_date ? <p className="now" data-testid="p-old"><b>Something has changed since you got this page on {dateWords(paper.handed_on)}.</b> Please call us{phone && <> at {tel}</>} before you follow it.</p> : <p className="small">This is the page you got on {dateWords(paper.handed_on)}.</p>}
      <SummaryPaper c={paper.content} home /></section>}
    {view === "book" && <Booking key={change?.id ?? "new"} offer={offer} visit={change} ask={ask} failed={failed} say={say} setSay={setSay} tel={tel} now={now} back={() => void home()} done={(t) => void home().then(() => setTold(t))} />}
    {view === "talk" && <Messages talk={talk} set={setTalk} about={about} setAbout={setAbout} draft={draft} setDraft={setDraft} ask={ask} failed={failed} say={say} setSay={setSay} tel={tel} back={() => void home()} />}
    {view === "ask" && known && <Questions home now={now} known={known} last={last} urgent={urgent} setUrgent={setUrgent} over={() => out("You were signed out. Please sign in again; your answers are kept.")} idle={() => void go.current("You were signed out because nothing was touched for a while. Your answers are kept.")} toForms={() => void home()}
      ask={async (method, path, body) => (path === "/done" ? { ...(await ask("POST", `/form/send?pen=${pen.current}`, {})), forms: [] } : ask(method, path === "/answers" ? `/form?pen=${pen.current}` : path, body))} done={() => { setThanks(true); void home(); }} />}
  </main>;
}
