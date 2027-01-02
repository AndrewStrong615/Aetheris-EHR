"use client";
// Consent forms for the staff (backend/app/consents.py): which form today's visit needs, whether it is signed, and the code under which the patient reads and signs it on the clinic's tablet.
// One quiet line per form, with its next step as a word at the end; everything rare stands behind "More". It never holds anything up. Used on the technician's slip, on the open visit
// (only while there is something to say) and on the patient's page, where the front desk has a form signed after the visit and the signed ones are kept.
import { useEffect, useRef, useState } from "react";
import "./consent.css";
import { api, errText, link, role } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { whenFree } from "@/lib/urgent";
import { useReturn } from "@/lib/useReturn";
import { dateWords } from "@/lib/time";
import { TryAgain } from "@/components/TryAgain";
import { named } from "./Text";

type Line = { form: string; eye: "OD" | "OS" | "OU" | "NA" | null; title: string; state: "missing" | "waiting" | "question" | "signed"; id: string | null; on: string | null; note: string };
type Signed = { id: string; title: string; eye: string; signed_on: string; signed_how: string; signer: string | null; relation: string | null; doctor: string; example: boolean; ended_kind: string | null; ended_why: string | null };
type Of = { on: boolean; visit: string | null; lines: Line[]; code: string | null; forms: { form: string; title: string; sides: "one" | "any" | null }[]; interpreter: boolean; signed: Signed[] };
const spaced = (c: string) => `${c.slice(0, 4)} ${c.slice(4)}`;

export function Consents({ pid, visit, where, turn, calm }: { pid: string; visit?: string; where: "slip" | "visit" | "chart"; /** read again when it changes */ turn?: unknown; /** the doctor's chart: words instead of small buttons */ calm?: boolean }) {
  const [of, setOf] = useState<Of | null>(null), [lost, setLost] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [pick, setPick] = useState<{ form: string; eye: string | null } | null>(null), [why, setWhy] = useState<{ id: string; kind: string; text: string } | null>(null);
  const n = useRef(0), typed = useRef(false); typed.current = !!why?.text.trim();
  const load = (background = false) => { const k = ++n.current; return api<Of>(`/patients/${pid}/consents${visit ? `?visit=${visit}` : ""}`, { background }).then((x) => whenFree(() => { if (k === n.current) { setOf(x); setLost(""); } })).catch((x) => { if (k === n.current && !background) setLost(errText(x)); }); };
  useEffect(() => void (pid && load()), [pid, visit, turn]);
  useReturn(() => void load(true));
  const waits = !!of?.lines.some((l) => l.state === "waiting");      // while the patient reads, the staff see it come
  useEffect(() => { if (!waits) return; const t = setInterval(() => { if (document.visibilityState === "visible") void load(true); }, 15000); return () => clearInterval(t); }, [waits]);
  useEffect(() => askBeforeLeaving(() => (typed.current ? "The reason why this form counts no more is not saved yet. Leave without saving it?" : "")) as () => void, []);
  if (!of) return where === "visit" ? null : <TryAgain what="The consent forms could not be loaded." err={lost} again={() => load()} />;
  const press = async (path: string, body: unknown = {}) => { if (busy) return; setBusy(true); setErr(""); n.current++; try { await api(path, { body }); setPick(null); setWhy(null); } catch (x) { setErr(errText(x)); } await load(); setBusy(false); };
  const ask = (form: string, eye: string, talked = false) => press(`/patients/${pid}/consents`, { form, eye, visit: of.visit, ...(talked && { talked }) });
  const clinical = ["technician", "provider", "admin"].includes(role() ?? ""), lines = of.lines, step = where === "chart" && !calm ? "link" : "word";
  if (!of.on && !of.signed.length || where !== "chart" && (!of.visit || (where === "visit" && !lines.length))) return null;
  const word = (text: string, label: string, f: () => void) => <button type="button" className={step} disabled={busy} aria-label={`${text}: ${label}`} onClick={f}>{text}</button>;
  const eyes = (l: { form: string }, f: (eye: string) => void, is?: string | null) => <span className="tray" role="group" aria-label="Which eye?">{["OD", "OS", ...(of.forms.find((x) => x.form === l.form)?.sides === "any" ? ["OU"] : [])].map((e) => <button key={e} type="button" disabled={busy} aria-pressed={is === e} onClick={() => f(e)}>{{ OD: "Right", OS: "Left", OU: "Both" }[e]}</button>)}</span>;
  const rare = (l: Line) => <details className="crare"><summary>More</summary><div className="crare-in"><a className={step} href={link(`/consent?id=${l.id}`)}>Print it to sign on paper</a>{word("It was signed on paper", named(l), () => { if (confirm(`${named(l)}: has the patient signed the printed form, and do you have the sheet?`)) void press(`/consents/${l.id}/paper`); })}{word("Not needed", named(l), () => void press(`/consents/${l.id}/end`, { kind: "not needed" }))}</div></details>;
  return <section className={(where === "slip" ? "part " : "") + "cons " + where} aria-label="Consent forms" data-testid="consents">
    {lines.map((l) => <div key={`${l.form} ${l.eye} ${l.id}`} className="line" data-testid="consent-line" data-state={l.state}><div className="what">{(l === lines[0] || where === "visit") && <h3>Consent</h3>}
      <div>{named(l)}{l.state === "signed" ? <>: <a href={link(`/consent?id=${l.id}`)}>signed {dateWords(l.on!)}</a></> : l.state === "missing" ? <span className="muted">: not signed</span> : ""}</div>
      {l.note && <div className="ask">{l.note}</div>}{l.state === "question" && <div className="ask">The patient wants to ask something before signing.</div>}
      {l.state === "waiting" && <div className="muted">{of.code ? <>To sign on the tablet: <b className="code8">{spaced(of.code)}</b></> : "The code has run out."}{of.interpreter && " The form is in English only: an interpreter has to read it out."}</div>}
      {(l.state === "waiting" || l.state === "question") && rare(l)}</div>
      <div className="steps">{l.state === "missing" ? (l.eye ? word("Have it signed", named(l), () => void ask(l.form, l.eye!)) : eyes(l, (e) => void ask(l.form, e))) : l.state === "question" ? word("Talked about it: sign now", named(l), () => void ask(l.form, l.eye!, true)) : l.state === "waiting" && !of.code ? word("New code", named(l), () => void ask(l.form, l.eye!)) : null}</div></div>)}
    {where !== "visit" && of.visit && <div className="line"><div className="what">{!lines.length && <h3>Consent</h3>}{!lines.length && !pick && <span className="muted">No form is needed today.</span>}
      {pick && <div className="cpick"><label>Which form?<select value={pick.form} disabled={busy} onChange={(e) => setPick({ form: e.target.value, eye: null })}><option value="">Choose...</option>{of.forms.map((f) => <option key={f.form} value={f.form}>{f.title}</option>)}</select></label>
        {pick.form && of.forms.find((f) => f.form === pick.form)?.sides && eyes(pick, (eye) => setPick({ ...pick, eye }), pick.eye)}
        <button type="button" disabled={busy || !pick.form || (!!of.forms.find((f) => f.form === pick.form)?.sides && !pick.eye)} onClick={() => void ask(pick.form, pick.eye ?? "NA")}>Have it signed</button></div>}</div>
      <div className="steps"><button type="button" className={step} disabled={busy} aria-expanded={!!pick} onClick={() => setPick(pick ? null : { form: "", eye: null })}>{pick ? "Cancel" : lines.length ? "Another form" : "Choose a form"}</button></div></div>}
    {where === "chart" && of.signed.length > 0 && <details className="extras"><summary>Signed forms ({of.signed.length})</summary><ul className="csigned">{of.signed.map((s) => <li key={s.id}><a href={link(`/consent?id=${s.id}`)}>{s.ended_kind ? <s>{named(s)}</s> : named(s)}</a>
      {" "}<span className="src">{dateWords(s.signed_on)}{s.signed_how === "paper" ? ", on paper" : s.relation ? `, by ${s.signer} (${s.relation})` : ""}{s.ended_kind && ` · ${s.ended_kind === "withdrawn" ? "withdrawn" : "a mistake"}: ${s.ended_why}`}</span>
      {clinical && !s.ended_kind && (why?.id === s.id ? <span className="cwhy"><span className="tray" role="group" aria-label="Why does it count no more?">{[["withdrawn", "Patient withdrew it"], ["mistake", "Signed by mistake"]].map(([k, t]) => <button key={k} type="button" aria-pressed={why.kind === k} onClick={() => setWhy({ ...why, kind: k })}>{t}</button>)}</span>
        <label>Reason<input maxLength={500} value={why.text} onChange={(e) => setWhy({ ...why, text: e.target.value })} /></label><button type="button" disabled={busy || !why.kind || why.text.trim().length < 3} onClick={() => void press(`/consents/${s.id}/end`, { kind: why.kind, why: why.text })}>Save</button><button type="button" className={step} onClick={() => setWhy(null)}>Cancel</button></span>
        : <button type="button" className={step} aria-label={`Counts no more: ${named(s)}`} onClick={() => setWhy({ id: s.id, kind: "", text: "" })}>Counts no more</button>)}</li>)}</ul></details>}
    {err && <p className="bad" role="alert">{err}</p>}<TryAgain what="The consent forms may be out of date." err={lost} again={() => load()} />
  </section>;
}
