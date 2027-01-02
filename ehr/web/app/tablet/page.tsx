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
import { Diseases, EYES, Family, NOTHING_SAID, Operations, Pick, Social, Tray, type Eye, type Said } from "@/components/checkin/parts";

type Med = { name: string; how: string; eye: Eye | null };
type AllergyIn = { substance: string; reaction: string };
type Answers = { contact: Record<string, any>; insurance: string | null; reason: string; meds_added: Med[]; meds_off: string[]; meds_right: boolean; allergies_added: AllergyIn[]; allergies_wrong: string[]; allergies_right: boolean; history: Said };
type Known = Who & { key: string; first_name: string; /** consent forms to read and sign */ forms: Form[]; /** the questions are answered: this code opens the forms alone */ forms_only: boolean; quiet: boolean; ask_pregnant: boolean; /** the answers were given here, not at an earlier check-in */ mine: boolean; contact: Record<string, any>; insured: boolean | null; medications: { id: string; name: string; eye: string; how: string }[]; allergies: { id: string; substance: string }[]; history: Said | null; answers: Answers | null };

const IDLE_MS = 180000, READ_MS = 360000 /* a form is read slowly, or read out by an interpreter */, BYE_MS = 20000, NO_ANSWER = "No connection right now.", LOST = "There was no connection. Your last answers may be missing: please tell the front desk.";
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
    {view === "ask" && known && <Questions known={known} last={last} idle={(kept) => again("born", kept ? "Are you still there? Please type your birthday to go on. Your answers are kept." : LOST)} over={() => again("code", "Please type the code again. If it does not work, ask at the front desk.")} urgent={urgent} setUrgent={setUrgent} toForms={(f, w) => { setKnown({ ...known, ...w }); setForms(f); setView("forms"); }} done={() => { setKnown(null); keep(""); setView("done"); }} />}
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

const STEPS = ["reason", "contact", "medicines", "allergies", "health", "eyes", "family", "habits"] as const;
type Step = (typeof STEPS)[number] | "end";
const OVER = "Please type the code again. If it does not work, ask at the front desk.";
const NAME: Record<(typeof STEPS)[number], string> = { reason: "Why you are here", contact: "Your contact details", medicines: "Your medicines", allergies: "Your allergies", health: "Your health", eyes: "Your eyes", family: "Your family", habits: "Smoking, alcohol, driving" };

function Questions({ known, idle, over, done, toForms, urgent, setUrgent, last }: { known: Known; last: { current: () => Promise<boolean> }; idle: (kept: boolean) => void; over: () => void; done: () => void; toForms: (f: Form[], who: Who) => void; urgent: boolean; setUrgent: (x: boolean) => void }) {
  const was = known.answers;
  const [a, setA] = useState<Answers>(() => ({ contact: { ...known.contact, ...Object.fromEntries(Object.entries(was?.contact ?? {}).filter(([, v]) => v !== "" && v != null)) }, insurance: was?.insurance ?? null, reason: was?.reason ?? "",
    meds_added: was?.meds_added ?? [], meds_off: (was?.meds_off ?? []).filter((i) => known.medications.some((m) => m.id === i)), meds_right: was?.meds_right ?? false,
    allergies_added: was?.allergies_added ?? [], allergies_wrong: (was?.allergies_wrong ?? []).filter((i) => known.allergies.some((m) => m.id === i)), allergies_right: was?.allergies_right ?? false, history: was?.history ?? known.history ?? NOTHING_SAID }));
  const [step, setStep] = useState<Step>("reason"), [trouble, setTrouble] = useState(""), [ending, setEnding] = useState(false), [seen, setSeen] = useState(!!was?.contact?.phone);
  const begun = useRef(a), now = useRef(a), saved = useRef(""), run = useRef<Promise<boolean> | null>(null), moved = useRef(0), touched = useRef(0), gone = useRef(false);
  now.current = a;
  const set = (x: Partial<Answers>) => setA((o) => ({ ...o, ...x }));
  const said = (x: Partial<Said>) => setA((o) => ({ ...o, history: { ...o.history, ...x } }));
  /** What goes to the server: only the lines that hold something. */
  const filled = (x: Answers) => ({ ...x, meds_added: x.meds_added.filter((m) => m.name.trim()), allergies_added: x.allergies_added.filter((m) => m.substance.trim()) });
  const failed = (x: any) => { if (x.status === 401) { gone.current = true; over(); } else setTrouble(x.status ? `This could not be saved: ${x.message}` : "No connection right now. Your answers are not saved yet; trying again..."); return false; };
  /** Saves until what is saved is what stands on the screen; one request at a time, so that an older one never lands on a newer one. */
  const save = (): Promise<boolean> => (run.current ??= (async () => {
    for (;;) {
      const body = filled(now.current), text = JSON.stringify(body);
      if (text === saved.current) return true;
      try { const r = await ask("PUT", "/answers", known.key, body); if (gone.current) return false; saved.current = text; setTrouble(""); setUrgent(r.urgent); } catch (x: any) { return gone.current ? false : failed(x); }
    }
  })().finally(() => { run.current = null; }));
  last.current = () => (was || JSON.stringify(a) !== JSON.stringify(begun.current) ? save() : Promise.resolve(true));
  const first = useRef(true);
  useEffect(() => { if (first.current) { first.current = false; if (known.mine) saved.current = JSON.stringify(filled(a)); else if (was) void save(); return; } const t = setTimeout(() => void save(), 700); return () => clearTimeout(t); }, [a]);
  useEffect(() => { if (!trouble.startsWith("No connection")) return; const t = setInterval(() => void save(), 4000); return () => clearInterval(t); }, [trouble]);
  useEffect(() => {      // nobody has touched it for three minutes: what is on the screen is saved and goes away
    touched.current = Date.now();
    const f = () => { touched.current = Date.now(); }, all = ["pointerdown", "keydown", "scroll"];
    all.forEach((k) => addEventListener(k, f, true));
    const t = setInterval(async () => { if (Date.now() - touched.current < IDLE_MS || gone.current) return; const kept = await last.current(); if (!gone.current && (kept ? Date.now() - touched.current >= IDLE_MS : Date.now() - touched.current > IDLE_MS * 2)) { gone.current = true; idle(kept); } }, 5000);
    return () => { gone.current = true; all.forEach((k) => removeEventListener(k, f, true)); clearInterval(t); };
  }, []);
  useEffect(() => { const t = setInterval(() => { if (Date.now() - touched.current < 60000 && saved.current) { saved.current = ""; void save(); } }, 240000); return () => clearInterval(t); }, []);      // somebody reads slowly: the key stays good while the page is used
  const h = a.history;
  const answered: Record<(typeof STEPS)[number], boolean> = { reason: !!a.reason.trim(), contact: seen, medicines: a.meds_right || a.meds_off.length > 0 || a.meds_added.some((m) => m.name.trim()), allergies: a.allergies_right || a.allergies_wrong.length > 0 || a.allergies_added.some((m) => m.substance.trim()),
    health: h.health_none || h.health.length > 0 || !!h.other.trim(), eyes: (h.eyes_none || h.eyes.length > 0) && (h.operations_none || h.operations.length > 0 || !!h.operations_other.trim()), family: h.family_none || h.family.length > 0, habits: !!h.social.smoking && !!h.social.alcohol && !!h.social.driving };
  const to = (s: Step) => { if (Date.now() - moved.current < 500) return; moved.current = Date.now(); void save(); setStep(s); scrollTo(0, 0); };      // the second tap of a double tap never skips a page
  const at = step === "end" ? STEPS.length : STEPS.indexOf(step), next = STEPS[at + 1] ?? "end", left = STEPS.filter((s) => !answered[s]);
  const finish = async () => {
    if (ending || Date.now() - moved.current < 500) return; setEnding(true);
    if (!saved.current) saved.current = "-";      // nothing was typed at all: that is saved, too
    if (await save()) try { const r = await ask("POST", "/done", known.key); setUrgent(r.urgent); gone.current = true; return r.forms.length ? toForms(r.forms, { minor: r.minor, interpreter: r.interpreter }) : done(); } catch (x: any) { failed(x); }
    setEnding(false);
  };
  const contact = (k: string, label: string, max: number, more: object = {}) => <label className={k}>{label}<input autoComplete="off" maxLength={max} value={a.contact[k] ?? ""} {...more} onChange={(e) => set({ contact: { ...a.contact, [k]: e.target.value } })} /></label>;
  const med = (i: number, x: Partial<Med>) => set({ meds_added: a.meds_added.map((m, n) => (n === i ? { ...m, ...x } : m)), meds_right: false }), al = (i: number, x: Partial<AllergyIn>) => set({ allergies_added: a.allergies_added.map((m, n) => (n === i ? { ...m, ...x } : m)), allergies_right: false });
  const flip = (all: string[], i: string) => (all.includes(i) ? all.filter((x) => x !== i) : [...all, i]);
  return <section data-step={step}>
    <div className="far" role="progressbar" aria-label="How far you are" aria-valuemin={0} aria-valuemax={STEPS.length} aria-valuenow={at}><i style={{ width: `${(at / STEPS.length) * 100}%` }} /></div>
    {urgent && <Now />}{trouble && <p className="wrong" role="alert">{trouble}</p>}
    {step === "reason" && <><h1>What brings you in today?</h1><p>In your own words. Which eye, and since when?</p><textarea aria-label="What brings you in today?" autoComplete="off" maxLength={300} value={a.reason} onChange={(e) => set({ reason: e.target.value })} /></>}
    {step === "contact" && <><h1>Is this still right?</h1><p>Please correct what has changed.</p><div className="boxes">{contact("phone", "Phone", 40, { inputMode: "tel" })}{contact("email", "E-mail", 120, { inputMode: "email" })}{contact("address_line", "Street address", 200)}{contact("city", "City", 80)}{contact("state", "State", 2)}{contact("zip", "ZIP code", 10, { inputMode: "numeric" })}
      {contact("emergency_contact", "Whom may we call in an emergency? Name and phone", 200)}{contact("language", "Language you speak best", 60)}</div>
      <Tray label="Do you need an interpreter?" of={[["yes", "Yes"], ["no", "No"]]} is={a.contact.needs_interpreter == null ? null : a.contact.needs_interpreter ? "yes" : "no"} set={(x) => set({ contact: { ...a.contact, needs_interpreter: x === null ? null : x === "yes" } })} />
      {known.insured ? <Tray label="Is your health insurance still the same?" of={[["same", "The same"], ["changed", "It has changed"], ["none", "I have none now"]]} is={a.insurance} set={(x) => set({ insurance: x })} /> : <Tray label="Do you have health insurance?" of={[["changed", "Yes"], ["none", "No"]]} is={a.insurance} set={(x) => set({ insurance: x })} />}</>}
    {step === "medicines" && <><h1>Which medicines do you take?</h1><p>Eye drops, tablets, and what you buy without a prescription.</p>
      {known.medications.map((m) => { const off = a.meds_off.includes(m.id); return <div key={m.id} className={"have" + (off ? " off" : "")}><span><b>{m.name}</b>{[EYES.find(([k]) => k === m.eye)?.[1].toLowerCase(), m.how].filter(Boolean).map((x) => <small key={x}>{x}</small>)}</span><button type="button" aria-pressed={off} onClick={() => set({ meds_off: flip(a.meds_off, m.id), meds_right: false })}>{off ? "Not any more ✓" : "Not any more"}</button></div>; })}
      {a.meds_added.map((m, i) => <div key={i} className="add"><label>Name<input autoComplete="off" autoFocus={!m.name} maxLength={120} value={m.name} onChange={(e) => med(i, { name: e.target.value })} /></label><label>How much and how often<input autoComplete="off" maxLength={200} value={m.how} onChange={(e) => med(i, { how: e.target.value })} /></label>
        <Tray label="For which eye?" of={[...EYES, ["NA", "Not for the eye"]]} is={m.eye} set={(eye) => med(i, { eye })} /><button type="button" className="word" onClick={() => set({ meds_added: a.meds_added.filter((_, n) => n !== i), meds_right: false })}>Take this line out</button></div>)}
      {a.meds_added.length < 25 && !a.meds_added.some((m) => !m.name.trim()) && <button type="button" onClick={() => set({ meds_added: [...a.meds_added, { name: "", how: "", eye: null }], meds_right: false })}>{known.medications.length + a.meds_added.length ? "+ Another medicine" : "+ Add a medicine"}</button>}
      <div className="picks2 one1"><Pick on={a.meds_right} press={() => set({ meds_right: !a.meds_right, ...(!a.meds_right && { meds_added: a.meds_added.filter((m) => m.name.trim()) }) })}>{known.medications.length || a.meds_added.some((m) => m.name.trim()) ? "That is everything I take" : "I take no medicines"}</Pick></div></>}
    {step === "allergies" && <><h1>Are you allergic to anything?</h1><p>Medicines, eye drops, latex, iodine, foods.</p>
      {known.allergies.map((m) => { const off = a.allergies_wrong.includes(m.id); return <div key={m.id} className={"have" + (off ? " off" : "")}><b>{m.substance}</b><button type="button" aria-pressed={off} onClick={() => set({ allergies_wrong: flip(a.allergies_wrong, m.id), allergies_right: false })}>{off ? "Not right ✓" : "Not right"}</button></div>; })}
      {a.allergies_added.map((m, i) => <div key={i} className="add"><label>Allergic to<input autoComplete="off" autoFocus={!m.substance} maxLength={120} value={m.substance} onChange={(e) => al(i, { substance: e.target.value })} /></label><label>What happened?<input autoComplete="off" maxLength={200} value={m.reaction} onChange={(e) => al(i, { reaction: e.target.value })} /></label>
        <button type="button" className="word" onClick={() => set({ allergies_added: a.allergies_added.filter((_, n) => n !== i), allergies_right: false })}>Take this line out</button></div>)}
      {a.allergies_added.length < 25 && !a.allergies_added.some((m) => !m.substance.trim()) && <button type="button" onClick={() => set({ allergies_added: [...a.allergies_added, { substance: "", reaction: "" }], allergies_right: false })}>{known.allergies.length + a.allergies_added.length ? "+ Another allergy" : "+ Add an allergy"}</button>}
      <div className="picks2 one1"><Pick on={a.allergies_right} press={() => set({ allergies_right: !a.allergies_right, ...(!a.allergies_right && { allergies_added: a.allergies_added.filter((m) => m.substance.trim()) }) })}>{known.allergies.length || a.allergies_added.some((m) => m.substance.trim()) ? "I have no other allergies" : "I have no allergies"}</Pick></div></>}
    {known.history && ["health", "eyes", "family", "habits"].includes(step) && <p className="small">Your answers from last time are filled in. Please correct what has changed.</p>}
    {step === "health" && <><h1>Do you have any of these?</h1><p>Press all that are true.</p><Diseases said={h} set={said} part="health" pregnant={known.ask_pregnant} /><label>Any other disease<input autoComplete="off" maxLength={300} value={h.other} onChange={(e) => said({ other: e.target.value })} /></label></>}
    {step === "eyes" && <><h1>And your eyes?</h1><p>Has a doctor ever told you that you have one of these?</p><Diseases said={h} set={said} part="eyes" /><h2>Have your eyes been operated on?</h2><Operations said={h} set={said} /></>}
    {step === "family" && <><h1>Your family</h1><p>Does or did a blood relative have one of these?</p><Family said={h} set={said} /></>}
    {step === "habits" && <><h1>Three last questions</h1><Social said={h} set={said} /></>}
    {step === "end" && <><h1>{left.length ? "Almost done" : "All done"}</h1>{left.length > 0 ? <><p>You left these out. You can answer them now, or tell us later.</p><div className="lefts">{left.map((s) => <button key={s} type="button" onClick={() => to(s)}>{NAME[s]}</button>)}</div></> : <p>Thank you. You can go back and change anything, or finish now.</p>}</>}
    <footer>{at > 0 && <button type="button" onClick={() => to(STEPS[at - 1])}>Back</button>}
      {step === "end" ? <button type="button" className="primary" disabled={ending} onClick={() => void finish()}>{ending ? "Saving..." : "Finish"}</button>
        : <button type="button" className="primary" onClick={() => { if (step === "contact") setSeen(true); to(next); }}>{answered[step] || step === "contact" ? (step === "contact" && !seen ? "This is right" : "Next") : "Skip this"}</button>}</footer>
  </section>;
}
