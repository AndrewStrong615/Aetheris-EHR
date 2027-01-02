"use client";
// The patient checks in on the clinic's tablet. Nobody is signed in here: the 8 digits from the front desk and the birthday open this one check-in and nothing else (backend/app/tablet.py).
// The tablet goes from hand to hand, so:
//   - a tablet that is still signed in as staff is never used: the page asks to be signed out first (`staff`);
//   - what opens the answers (`key`) stands in the memory of this page alone. Three minutes without a touch, a reload or the Back button, and the birthday is asked again;
//   - when it is finished nothing of the patient stays on the screen, and no box offers what somebody else has typed (autoComplete="off", no form that is sent);
//   - there is no link to any other page.
// Every answer is saved as it is given. Nothing is chosen in advance; a step without an answer says "Skip", and the last page names what was skipped.
import { useEffect, useRef, useState } from "react";
import "@/components/checkin/checkin.css";
import { DEMO, detailText, qs, refreshSession, signOut } from "@/lib/api";
import { demoApi } from "@/lib/demo";
import { Forms, type Who } from "@/components/consent/Forms";
import type { Form } from "@/components/consent/Text";
import { Questions, type Known } from "@/components/checkin/Questions";


const READ_MS = 360000 /* a form is read slowly, or read out by an interpreter */, BYE_MS = 20000, NO_ANSWER = "No connection right now.", LOST = "There was no connection. Your last answers may be missing: please tell the front desk.";
const TOKEN = "aetheris.tablet";      // the code was right: says nothing about anybody, and asks for the birthday again
/** One request, without the signed-in part of lib/api.ts: this page has no session. */
async function ask(method: string, path: string, bearer: string, body?: unknown): Promise<any> {
  if (DEMO) return demoApi("/tablet" + path, method, body, bearer);
  const stop = new AbortController(), t = setTimeout(() => stop.abort(), 15000);
  try {
    const r = await fetch("/api/tablet" + path, { method, credentials: "omit", cache: "no-store", signal: stop.signal, headers: { "Content-Type": "application/json", "X-Requested-With": "aetheris", Authorization: `Bearer ${bearer}` }, body: body ? JSON.stringify(body) : undefined }).catch(() => null);
    const data = await r?.json().catch(() => null);
    if (!r || !data || r.status >= 500) throw new Error(NO_ANSWER);
    if (!r.ok) throw Object.assign(new Error(detailText(data.detail)), { status: r.status });
    return data;
  } finally { clearTimeout(t); }
}
const spaced = (d: string) => d.replace(/^(\d{4})(\d)/, "$1 $2");

export default function Tablet() {
  const [view, setView] = useState<"" | "lost" | "staff" | "code" | "born" | "ask" | "forms" | "done">(""), [say, setSay] = useState("");
  const [code, setCode] = useState(""), [born, setBorn] = useState({ m: "", d: "", y: "" }), [busy, setBusy] = useState(false);
  const [known, setKnown] = useState<Known | null>(null), [urgent, setUrgent] = useState(false);
  const [forms, setForms] = useState<Form[]>([]), only = useRef(false);
  const token = useRef(""), [hint, setHint] = useState("");      // hint: only in the public demo, where nobody knows the made-up birthdays
  const keep = (t: string) => { token.current = t; if (t) sessionStorage.setItem(TOKEN, t); else sessionStorage.removeItem(TOKEN); };
  const again = (v: "code" | "born", why = "") => { setKnown(null); setForms([]); setBorn({ m: "", d: "", y: "" }); setCode(""); setUrgent(false); setBusy(false); if (v === "code") keep(""); setSay(why); setView(v); };
  const look = async () => {      // is somebody of the staff signed in on this device?
    setView("");
    const t = sessionStorage.getItem(TOKEN) ?? "", staff = DEMO ? false : await refreshSession();
    if (staff !== false) return setView(staff ? "staff" : "lost");
    token.current = t; setView(t ? "born" : "code");
  };
  useEffect(() => {
    if (DEMO && qs("code")) { keep(""); setCode(qs("code")); history.replaceState(null, "", location.pathname); }
    void look();
    const back = (e: PageTransitionEvent) => { if (e.persisted) location.reload(); };      // the Back button never brings somebody's answers back
    addEventListener("pageshow", back); return () => removeEventListener("pageshow", back);
  }, []);
  useEffect(() => { if (view !== "done") return; const t = setTimeout(() => again("code"), BYE_MS); return () => clearTimeout(t); }, [view]);
  useEffect(() => { scrollTo(0, 0); }, [view]);

  const start = async () => {
    if (busy) return; setBusy(true); setSay("");
    if (!DEMO && (await refreshSession()) !== false) { setBusy(false); return void look(); }
    try { const r = await ask("POST", "/start", "", { code }); keep(r.token); if (DEMO) setHint(String(r.hint).replace(/(\d+)-(\d+)-(\d+)/, "$2/$3/$1")); setView("born"); } catch (x: any) { setSay(x.message); if (x.status) setCode(""); }
    setBusy(false);
  };
  const day = `${born.y}-${born.m.padStart(2, "0")}-${born.d.padStart(2, "0")}`, real = /^(19|20)\d\d-\d\d-\d\d$/.test(day) && new Date(day + "T12:00:00Z").toISOString?.().slice(0, 10) === day;
  const open = async () => {
    if (busy) return; setBusy(true); setSay("");
    try { const k = await ask("POST", "/open", token.current, { dob: day }); setKnown(k); setForms(k.forms); only.current = k.forms_only; setView(k.forms_only ? (k.forms.length ? "forms" : "done") : "ask"); }
    catch (x: any) { if (x.status === 401) return again("code", "Please type the code again. If it does not work, ask at the front desk."); setSay(x.message); setBorn({ m: "", d: "", y: "" }); }
    setBusy(false);
  };
  const last = useRef<() => Promise<boolean>>(async () => true);      // saves what stands on the screen (Questions)
  /** Put down in the middle: what was answered is saved first, and the patient hears it when it could not be. */
  const stop = async () => {
    setBusy(true); const kept = await Promise.race([last.current(), new Promise<boolean>((f) => setTimeout(f, 4000, false))]);
    again("code", kept ? "" : LOST);
  };
  const box = (k: "m" | "d" | "y", label: string, n: number, to?: string) => <label>{label}<input id={`b-${k}`} inputMode="numeric" autoComplete="off" maxLength={n} value={born[k]} placeholder={{ m: "MM", d: "DD", y: "YYYY" }[k]} autoFocus={k === "m"}
    onChange={(e) => { const v = e.target.value.replace(/\D/g, ""); setBorn({ ...born, [k]: v }); if (v.length === n && to) document.getElementById(to)?.focus(); }} onKeyDown={(e) => { if (e.key === "Enter" && real) void open(); }} /></label>;

  return <main className="tablet" data-testid={`tablet-${view || "wait"}`}>
    <header><i className="logo" aria-hidden="true" />{known && (view === "ask" || view === "forms") ? <span>Hello, {known.first_name}</span> : <span>Check in</span>}{view === "ask" && <button type="button" className="word" disabled={busy} onClick={() => void stop()}>Stop</button>}{view === "forms" && <button type="button" className="word" onClick={() => again("code")}>Stop</button>}</header>
    {view === "lost" && <section><h1>No connection</h1><p>The clinic's server cannot be reached right now.</p><button className="primary" onClick={() => void look()}>Try again</button></section>}
    {view === "staff" && <section><h1>This device is signed in as staff</h1><p>Before a patient may use it, it must be signed out. Otherwise the patient could open other people's charts.</p>
      <button className="primary" onClick={async () => { await signOut(); }}>Sign out</button><p className="small">Then open this page again: {typeof location !== "undefined" && location.host + location.pathname}</p></section>}
    {view === "code" && <section><h1>Welcome</h1><p>Please type the 8 digits you got at the front desk.</p>
      <input className="code" aria-label="The 8 digits" inputMode="numeric" autoComplete="off" autoFocus value={spaced(code)} onChange={(e) => { setSay(""); setCode(e.target.value.replace(/\D/g, "").slice(0, 8)); }} onKeyDown={(e) => { if (e.key === "Enter" && code.length === 8) void start(); }} />
      {say && <p className="wrong" role="alert">{say}</p>}<button className="primary" disabled={code.length !== 8 || busy} onClick={() => void start()}>Next</button></section>}
    {view === "born" && <section><h1>When were you born?</h1><p>So that we open the right record.</p>{DEMO && hint && <p className="small">In this demo: {hint}</p>}<div className="born">{box("m", "Month", 2, "b-d")}{box("d", "Day", 2, "b-y")}{box("y", "Year", 4)}</div>
      {say && <p className="wrong" role="alert">{say}</p>}<button className="primary" disabled={!real || busy} onClick={() => void open()}>Next</button><button type="button" className="word" onClick={() => again("code")}>This is not my tablet: type another code</button></section>}
    {view === "ask" && known && <Questions ask={(method, path, body) => ask(method, path, known.key, body)} now={<Now />} known={known} last={last} idle={(kept) => again("born", kept ? "Are you still there? Please type your birthday to go on. Your answers are kept." : LOST)} over={() => again("code", "Please type the code again. If it does not work, ask at the front desk.")} urgent={urgent} setUrgent={setUrgent} toForms={(f, w) => { setKnown({ ...known, ...w }); setForms(f); setView("forms"); }} done={() => { setKnown(null); keep(""); setView("done"); }} />}
    {view === "forms" && known && <Signing known={known} forms={forms} over={() => again("code", OVER)} idle={() => again("born", "Are you still there? Please type your birthday to go on.")} done={(u) => { setUrgent(u || urgent); setKnown(null); keep(""); setView("done"); }} more={(f, w) => { setKnown({ ...known, ...w }); setForms(f); }} />}
    {view === "done" && <section><h1>Thank you</h1>{urgent && <Now />}<p>That is all. Please give the tablet back at the front desk.{!only.current && " Somebody will go through your answers with you."}</p><button className="primary" onClick={() => again("code")}>Finish</button></section>}
  </main>;
}
/** The consent forms: behind the questions, or alone. Six quiet minutes, and the birthday is asked again; a signature that was begun is gone then, one that was saved stays. */
function Signing({ known, forms, idle, over, done, more }: { known: Known; forms: Form[]; idle: () => void; over: () => void; done: (urgent: boolean) => void; more: (f: Form[], who: Who) => void }) {
  const touched = useRef(Date.now());
  useEffect(() => {
    const f = () => { touched.current = Date.now(); }, all = ["pointerdown", "pointermove", "keydown", "scroll"];
    all.forEach((k) => addEventListener(k, f, true));
    const t = setInterval(() => { if (Date.now() - touched.current >= READ_MS) idle(); }, 5000);
    const on = setInterval(() => { void ask("POST", "/here", known.key).catch((x) => { if (x.status === 401) over(); }); }, 240000);      // the key stays good as long as the page is open
    return () => { all.forEach((k) => removeEventListener(k, f, true)); clearInterval(t); clearInterval(on); };
  }, []);
  const [say, setSay] = useState(""), signed = useRef(false);
  const next = async () => { setSay(""); try { const r = await ask("POST", "/done", known.key); if (r.forms.length) more(r.forms, { minor: r.minor, interpreter: r.interpreter }); else done(r.urgent); } catch (x: any) { if (x.status === 401) over(); else setSay(x.message); } };
  return <>{say ? <section><p className="wrong" role="alert">{say}</p>{signed.current && <p>Your signature is saved.</p>}<footer><button type="button" className="primary" onClick={() => void next()}>Try again</button></footer></section>
    : <Forms forms={forms} who={known} send={async (path, body) => { const r = await ask("POST", path, known.key, body); signed.current = path === "/sign"; return r; }} next={next} over={over} />}</>;
}
const Now = () => <p className="now" role="alert"><b>Please tell somebody at the front desk now what is wrong with your eye.</b> Do not wait until you are called.</p>;
const OVER = "Please type the code again. If it does not work, ask at the front desk.";
