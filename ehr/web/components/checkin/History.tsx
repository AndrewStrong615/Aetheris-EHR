"use client";
// Health, family and social history, and what the patient has just typed on the clinic's tablet (backend/app/tablet.py). One line in the chart's own words; while answers wait, they stand
// above it, compared with the chart: untick what is not right, one press puts the rest onto the chart. Used by the technician's intake (`calm`), the patient page, the doctor's chart and the
// visit. A line to ask about (amber) cannot be put onto the chart by a press: somebody has to ask, and change the list by hand.
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import "./checkin.css";
import { api, errText, link } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { whenFree } from "@/lib/urgent";
import { useReturn } from "@/lib/useReturn";
import { dateWords } from "@/lib/time";
import { TryAgain } from "@/components/TryAgain";
import { Family, NOTHING_SAID, Operations, Social, type Said } from "./parts";

type Row = { id: string; kind: string; text: string };
type Of = { history: { history_id: string; said: Said; lines: [string, string][]; by: string; recorded_at: string; from_patient: boolean } | null; earlier: any[]; checkin: { checkin_id: string; rows: Row[]; state: string; filling: boolean; saved_at: string } | null; tablet: { state: string; code: string | null } | null; outside?: Outside | null };
/** A record from another practice that nobody has compared with the chart yet (backend/app/outside_records.py). */
type Outside = { document_id: string; study_id: string; from: string | null; made: string | null; state: string; quiet: string[]; rows: { id: string; kind: string; of: string; text: string; why: string | null; on: boolean }[] };
const spaced = (c: string) => `${c.slice(0, 4)} ${c.slice(4)}`;

/** visit: of an open visit, so that the tablet can be offered and followed. turn: read again when it changes. read: nothing to write here. */
export function History({ pid, visit, top, calm, read, brief, turn, onChange, onTyping }: { pid: string; visit?: string; /** where the waiting answers stand instead: on top of the technician's slip, because they fill half of it */ top?: HTMLElement | null; calm?: boolean; read?: boolean; /** on the visit: nothing at all while there is nothing to say; changed on the chart */ brief?: boolean; turn?: unknown; onChange?: () => unknown; onTyping?: (unsaved: boolean) => void }) {
  const [of, setOf] = useState<Of | null>(null), [lost, setLost] = useState(""), [err, setErr] = useState(""), [off, setOff] = useState<string[]>([]), [busy, setBusy] = useState(false), [sooner, setSooner] = useState(false), [turned, setTurned] = useState<Record<string, boolean>>({});
  const [edit, setEdit] = useState<Said | null>(null), n = useRef(0), was = useRef(""), seen = useRef("");
  const show = (x: Of) => { setOf(x); setLost(""); if (`${x.outside?.document_id} ${x.outside?.state}` !== seen.current) { seen.current = `${x.outside?.document_id} ${x.outside?.state}`; setTurned({}); } if (x.checkin?.checkin_id !== was.current) { was.current = x.checkin?.checkin_id ?? ""; setOff([]); setSooner(false); } };
  const load = (background = false) => { const k = ++n.current; return api<Of>(`/patients/${pid}/history${visit ? `?visit=${visit}` : ""}`, { background }).then((x) => whenFree(() => { if (k === n.current && !(background && top && document.activeElement?.matches("input, textarea"))) show(x); })).catch((x) => { if (k === n.current && !background) setLost(errText(x)); }); };
  useEffect(() => void (pid && load()), [pid, visit, turn]);
  useReturn(() => void load(true));
  const going = !!visit && !!calm && ["waiting", "filling in"].includes(of?.tablet?.state ?? "");      // while the patient is at it, the technician sees it come
  useEffect(() => { if (!going) return; const t = setInterval(() => { if (document.visibilityState === "visible") void load(true); }, 20000); return () => clearInterval(t); }, [going]);
  const typed = !!edit && JSON.stringify(edit) !== JSON.stringify(of?.history?.said ?? NOTHING_SAID), now = useRef(false); now.current = typed;
  useEffect(() => { onTyping?.(typed); }, [typed]);
  useEffect(() => askBeforeLeaving(() => (now.current ? "The family and social history is not saved yet. Leave without saving it?" : "")) as () => void, []);
  if (!of) return <TryAgain what="The health history could not be loaded." err={lost} again={() => load()} />;
  const press = async (f: () => Promise<Of>) => { if (busy) return; setBusy(true); setErr(""); n.current++; try { show(await f()); setEdit(null); } catch (x) { setErr(errText(x)); await load(); } await onChange?.(); setBusy(false); };
  const c = of.checkin, h = of.history, t = of.tablet, can = c?.rows.filter((r) => r.kind !== "ask") ?? [], keep = can.filter((r) => !off.includes(r.id)), lines = h?.lines ?? [];
  const step = calm ? "word" : "link";
  const ask = calm && t && (!c || c.filling) && t.state !== "done" && <p className="muted" data-testid="tablet-code">{t.code ? <>On the tablet: <b className="code8">{spaced(t.code)}</b>{t.state === "filling in" ? ", the patient is filling it in" : ", not begun yet"}</> : "The patient can answer these on the tablet."}{" "}
    {!t.code && <button type="button" className="word" disabled={busy} onClick={() => void press(async () => { await api(`/encounters/${visit}/tablet`, { method: "POST" }); return api(`/patients/${pid}/history?visit=${visit}`); })}>Get a code</button>}</p>;
  const o = of.outside ?? null, asOn = (r: Outside["rows"][number]) => turned[r.id] ?? r.on, put = o?.rows.filter((r) => r.kind !== "ask" && asOn(r)) ?? [], offered = o?.rows.filter((r) => r.kind !== "ask").length ?? 0;
  if (brief && !c && !o && !lines.length) return null;
  return <section className={(calm ? "part " : "") + "hx"} aria-label="Health and family history" data-testid="history">
    {c && ((x: React.ReactNode) => (top ? createPortal(x, top) : x))(<div className="typed" data-testid="from-patient"><h3>{c.filling ? "The patient is answering on the tablet" : "Answered by the patient at check-in"}</h3>
      {c.rows.length === 0 ? <p className="muted">{c.filling ? "Nothing new so far." : "Everything matches the chart."}</p> : <ul>{c.rows.map((r) => <li key={r.id} className={r.kind === "ask" ? "ask" : undefined}>{r.kind === "ask" ? <>{r.text}. <b>Ask the patient.</b></>
        : read ? r.text : <label><input type="checkbox" checked={!off.includes(r.id)} disabled={busy} onChange={() => setOff(off.includes(r.id) ? off.filter((x) => x !== r.id) : [...off, r.id])} />{r.text}</label>}</li>)}</ul>}
      {!read && c.filling && !sooner && c.rows.length > 0 && <button type="button" className={step} onClick={() => setSooner(true)}>Do not wait for the tablet</button>}
      {!read && (!c.filling || sooner) && <button type="button" disabled={busy} data-testid="take-over" onClick={() => void press(() => api(`/tablet-checkins/${c.checkin_id}/review`, { body: { keep: keep.map((r) => r.id), state: c.state } }))}>{keep.length ? `Put ${keep.length === can.length ? (keep.length === 1 ? "this" : "these") : keep.length} on the chart` : can.length ? "Put nothing on the chart" : "Looked at"}</button>}
      <p className="muted sm">{c.rows.length ? "The drug checks count this already." : ""}</p></div>)}
    {o && ((x: React.ReactNode) => (top ? createPortal(x, top) : x))(<div className="typed" data-testid="from-outside"><h3>Record from {o.from ?? "another practice"}{o.made && <span className="muted"> · {dateWords(o.made)}</span>}</h3>
      {([["allergies", "Allergies"], ["medications", "Medicines"], ["problems", "Diagnoses"]] as const).map(([k, name]) => { const of1 = o.rows.filter((r) => r.of === k); return of1.length > 0 && <div key={k}><p className="muted sm">{name}</p><ul>{of1.map((r) => <li key={r.id} className={r.kind === "ask" ? "ask" : undefined}>{r.kind === "ask" ? <>{r.text}. <b>Ask the patient.</b>{r.why && <span className="sub2">{r.why}</span>}</>
        : read ? <>{r.text}{r.why && <span className="sub2">{r.why}</span>}</> : <label><input type="checkbox" checked={asOn(r)} disabled={busy} onChange={() => setTurned({ ...turned, [r.id]: !asOn(r) })} /><span>{r.text}{r.why && <span className="sub2">{r.why}</span>}</span></label>}</li>)}</ul></div>; })}
      {!o.rows.length && <p className="muted">Nothing new for the lists here.</p>}{o.quiet.map((x) => <p key={x} className="muted sm">{x}</p>)}
      {!read && <button type="button" disabled={busy} data-testid="take-record" onClick={() => void press(() => api(`/outside-records/${o.document_id}/review${visit ? `?visit=${visit}` : ""}`, { body: { keep: put.map((r) => r.id), state: o.state } }))}>{put.length ? `Put ${put.length === offered ? (put.length === 1 ? "this" : "these") : put.length} on the chart` : offered ? "Put nothing on the chart" : "Looked at"}</button>}
      <p className="muted sm"><a href={link(`/imaging?id=${o.study_id}`)}>Read the whole record</a>{o.rows.length ? ". The drug checks count this already." : ""}</p></div>)}
    <div className="line"><div className="what"><h3>History</h3>
      {edit ? null : lines.length ? <>{lines.filter(([l]) => l !== "Denied").map(([l, x]) => <div key={l}><span className="muted">{l}:</span> {x}</div>)}{lines.filter(([l]) => l === "Denied").map(([l, x]) => <details key={l}><summary>Denied</summary>{x}</details>)}
        <span className="src">{h!.from_patient ? `From the patient, checked by ${h!.by}` : h!.by} · {dateWords(h!.recorded_at)}</span></> : <span className="muted">Family, operations, smoking: not asked yet.</span>}{ask}</div>
      {!read && !brief && <div className="steps"><button type="button" className={step} disabled={busy} aria-expanded={!!edit} aria-label={`${edit ? "Cancel" : lines.length ? "Change" : "Write"}: family and social history`} onClick={() => setEdit(edit ? null : { ...NOTHING_SAID, ...h?.said })}>{edit ? "Cancel" : lines.length ? "Change" : "Write"}</button></div>}</div>
    {edit && <fieldset disabled={busy} className="hxform" data-testid="history-form">
      <h4>Eye operations</h4><Operations said={edit} set={(x) => setEdit({ ...edit, ...x })} /><h4>Family</h4><Family said={edit} set={(x) => setEdit({ ...edit, ...x })} /><Social said={edit} set={(x) => setEdit({ ...edit, ...x })} />
      <button type="button" className={calm ? "" : "primary"} onClick={() => void press(() => api(`/patients/${pid}/history`, { body: { after: h?.history_id ?? null, said: edit } }))}>Save history</button></fieldset>}
    {err && <p className="bad" role="alert">{err}</p>}<TryAgain what="The history may be out of date." err={lost} again={() => load()} />
  </section>;
}
