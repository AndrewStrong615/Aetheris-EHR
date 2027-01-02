"use client";
// The patient's own answers, one question on the page: on the clinic's tablet (app/tablet) and at home before the visit (app/portal).
// Every answer is saved as it is given. Nothing is chosen in advance; a step without an answer says "Skip", and the last page names what was skipped.
import { useEffect, useRef, useState } from "react";
import "./checkin.css";
import type { Who } from "@/components/consent/Forms";
import type { Form } from "@/components/consent/Text";
import { Diseases, EYES, Family, NOTHING_SAID, Operations, Pick, Social, Tray, type Eye, type Said } from "./parts";

type Med = { name: string; how: string; eye: Eye | null };
type AllergyIn = { substance: string; reaction: string };
type Answers = { contact: Record<string, any>; insurance: string | null; reason: string; meds_added: Med[]; meds_off: string[]; meds_right: boolean; allergies_added: AllergyIn[]; allergies_wrong: string[]; allergies_right: boolean; history: Said };
export type Known = Who & { key: string; first_name: string; /** consent forms to read and sign */ forms: Form[]; /** the questions are answered: this code opens the forms alone */ forms_only: boolean; quiet: boolean; ask_pregnant: boolean; /** the answers were given here, not at an earlier check-in */ mine: boolean; contact: Record<string, any>; insured: boolean | null; medications: { id: string; name: string; eye: string; how: string }[]; allergies: { id: string; substance: string }[]; history: Said | null; answers: Answers | null };

const ALL = ["reason", "contact", "medicines", "allergies", "health", "eyes", "family", "habits"] as const;
type Step = (typeof ALL)[number] | "end";
const NAME: Record<(typeof ALL)[number], string> = { reason: "Why you are here", contact: "Your contact details", medicines: "Your medicines", allergies: "Your allergies", health: "Your health", eyes: "Your eyes", family: "Your family", habits: "Smoking, alcohol, driving" };

/** `ask`: how the page that holds them talks to its server. `home`: answered at home before the visit (the patient's own page): no reason for the visit is asked, because nobody would read it in time. `now`: what stands on top when something typed should not wait. */
export function Questions({ ask, home, now: call, known, idle, over, done, toForms, urgent, setUrgent, last }: { ask: (method: string, path: string, body?: unknown) => Promise<any>; home?: boolean; now: React.ReactNode; known: Known; last: { current: () => Promise<boolean> }; idle: (kept: boolean) => void; over: () => void; done: () => void; toForms: (f: Form[], who: Who) => void; urgent: boolean; setUrgent: (x: boolean) => void }) {
  const IDLE_MS = home ? 590000 : 180000;      // in the waiting room somebody else picks the tablet up
  const was = known.answers, STEPS = home ? ALL.slice(1) : ALL;
  const [a, setA] = useState<Answers>(() => ({ contact: { ...known.contact, ...Object.fromEntries(Object.entries(was?.contact ?? {}).filter(([, v]) => v !== "" && v != null)) }, insurance: was?.insurance ?? null, reason: was?.reason ?? "",
    meds_added: was?.meds_added ?? [], meds_off: (was?.meds_off ?? []).filter((i) => known.medications.some((m) => m.id === i)), meds_right: was?.meds_right ?? false,
    allergies_added: was?.allergies_added ?? [], allergies_wrong: (was?.allergies_wrong ?? []).filter((i) => known.allergies.some((m) => m.id === i)), allergies_right: was?.allergies_right ?? false, history: was?.history ?? known.history ?? NOTHING_SAID }));
  const [step, setStep] = useState<Step>(STEPS[0]), [trouble, setTrouble] = useState(""), [ending, setEnding] = useState(false), [seen, setSeen] = useState(!!was?.contact?.phone);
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
      try { const r = await ask("PUT", "/answers", body); if (gone.current) return false; saved.current = text; setTrouble(""); setUrgent(r.urgent); } catch (x: any) { return gone.current ? false : failed(x); }
    }
  })().finally(() => { run.current = null; }));
  last.current = () => (was || JSON.stringify(a) !== JSON.stringify(begun.current) ? save() : Promise.resolve(true));
  const first = useRef(true);
  useEffect(() => { if (first.current) { first.current = false; if (known.mine) saved.current = JSON.stringify(filled(a)); else if (was) void save(); return; } const t = setTimeout(() => void save(), 700); return () => clearTimeout(t); }, [a]);
  useEffect(() => { if (!trouble.startsWith("No connection")) return; const t = setInterval(() => void save(), 4000); return () => clearInterval(t); }, [trouble]);
  useEffect(() => {      // nobody has touched it for a while: what is on the screen is saved and goes away
    touched.current = Date.now();
    const f = () => { touched.current = Date.now(); }, all = ["pointerdown", "keydown", "scroll"];
    all.forEach((k) => addEventListener(k, f, true));
    const t = setInterval(async () => { if (Date.now() - touched.current < IDLE_MS || gone.current) return; const kept = await last.current(); if (!gone.current && (kept ? Date.now() - touched.current >= IDLE_MS : Date.now() - touched.current > IDLE_MS * 2)) { gone.current = true; idle(kept); } }, 5000);
    return () => { gone.current = true; all.forEach((k) => removeEventListener(k, f, true)); clearInterval(t); };
  }, []);
  useEffect(() => { const t = setInterval(() => { if (Date.now() - touched.current < 60000 && saved.current) { saved.current = ""; void save(); } }, 240000); return () => clearInterval(t); }, []);      // somebody reads slowly: the key stays good while the page is used
  const h = a.history;
  const answered: Record<(typeof ALL)[number], boolean> = { reason: !!a.reason.trim(), contact: seen, medicines: a.meds_right || a.meds_off.length > 0 || a.meds_added.some((m) => m.name.trim()), allergies: a.allergies_right || a.allergies_wrong.length > 0 || a.allergies_added.some((m) => m.substance.trim()),
    health: h.health_none || h.health.length > 0 || !!h.other.trim(), eyes: (h.eyes_none || h.eyes.length > 0) && (h.operations_none || h.operations.length > 0 || !!h.operations_other.trim()), family: h.family_none || h.family.length > 0, habits: !!h.social.smoking && !!h.social.alcohol && !!h.social.driving };
  const to = (s: Step) => { if (Date.now() - moved.current < 500) return; moved.current = Date.now(); void save(); setStep(s); scrollTo(0, 0); };      // the second tap of a double tap never skips a page
  const at = step === "end" ? STEPS.length : STEPS.indexOf(step), next = STEPS[at + 1] ?? "end", left = STEPS.filter((s) => !answered[s]);
  const finish = async () => {
    if (ending || Date.now() - moved.current < 500) return; setEnding(true);
    if (!saved.current) saved.current = "-";      // nothing was typed at all: that is saved, too
    if (await save()) try { const r = await ask("POST", "/done"); setUrgent(r.urgent); gone.current = true; return r.forms.length ? toForms(r.forms, { minor: r.minor, interpreter: r.interpreter }) : done(); } catch (x: any) { failed(x); }
    setEnding(false);
  };
  const contact = (k: string, label: string, max: number, more: object = {}) => <label className={k}>{label}<input autoComplete="off" maxLength={max} value={a.contact[k] ?? ""} {...more} onChange={(e) => set({ contact: { ...a.contact, [k]: e.target.value } })} /></label>;
  const med = (i: number, x: Partial<Med>) => set({ meds_added: a.meds_added.map((m, n) => (n === i ? { ...m, ...x } : m)), meds_right: false }), al = (i: number, x: Partial<AllergyIn>) => set({ allergies_added: a.allergies_added.map((m, n) => (n === i ? { ...m, ...x } : m)), allergies_right: false });
  const flip = (all: string[], i: string) => (all.includes(i) ? all.filter((x) => x !== i) : [...all, i]);
  return <section data-step={step}>
    <div className="far" role="progressbar" aria-label="How far you are" aria-valuemin={0} aria-valuemax={STEPS.length} aria-valuenow={at}><i style={{ width: `${(at / STEPS.length) * 100}%` }} /></div>
    {urgent && call}{trouble && <p className="wrong" role="alert">{trouble}</p>}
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
