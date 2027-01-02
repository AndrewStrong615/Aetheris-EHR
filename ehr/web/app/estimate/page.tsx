"use client";
// What a visit will probably cost, told before it. /estimate?id=<patient>&appt=<booking>&kind=<its kind>. The sheet writes itself from the kind of visit, the clinic's prices and the insurer's last answer;
// the desk looks at it, changes a line if more is planned, and prints it. The server works everything out (backend/app/estimates.py), also after every change.
import { useEffect, useRef, useState } from "react";
import { api, errText, link, qs } from "@/lib/api";
import { usePatientHere } from "@/lib/assistant/here";
import { dateWords } from "@/lib/time";
import { EstimateSheet, type Estimate } from "@/components/CostPapers";
import { LanguageChip } from "@/components/Language";
import { Missing, notPrinted, usd, usePaper } from "@/components/Paper";
import { Loading, Msg, Shell } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";

const KINDS = [["new", "New patient"], ["follow-up", "Follow-up"], ["injection", "Injection"], ["laser", "Laser"], ["testing", "Tests"], ["glasses", "Glasses check"], ["post-op", "After surgery"]];
type Line = { code: string; units: number };
type Want = { kind?: string; lines?: Line[] };      // lines: only once somebody has changed them; else what such a visit usually has

export default function EstimatePage() {
  const [d, setD] = useState<any>(null), [want, setWant] = useState<Want>({}), [busy, setBusy] = useState(false), [lost, setLost] = useState(""), [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const at = useRef({ id: "", appt: null as string | null }), asked = useRef(0), number = useRef(""), { print, paper } = usePaper();
  usePatientHere(d?.patient);
  const look = async (w: Want) => {
    const n = ++asked.current; setWant(w); setBusy(true);
    try { const x = await api(`/patients/${at.current.id}/estimate/look`, { body: { appointment_id: at.current.appt, kind: w.kind ?? null, lines: w.lines ?? null } }); if (n === asked.current) { at.current.id = x.patient.patient_id; setD(x); setLost(""); } }
    catch (x) { if (n === asked.current) setLost(errText(x)); }
    if (n === asked.current) setBusy(false);
  };
  useEffect(() => { at.current = { id: qs("id") ?? "", appt: qs("appt") || null }; const kind = qs("kind"); void look({ kind: KINDS.some(([k]) => k === kind) ? kind! : undefined }); }, []);
  if (!d) return <Shell crumb={<b>Cost estimate</b>}>{!lost && <Loading />}<TryAgain what="The estimate could not be worked out." err={lost} again={() => look(want)} /></Shell>;
  const s: Estimate = d.page, p = d.patient, off = busy || !!lost, lines: Line[] = s.lines.map(({ code, units }) => ({ code, units })), change = (to: Line[]) => { setMsg(null); void look({ kind: s.kind, lines: to }); };
  const askInsurer = async () => { setBusy(true); setMsg(null); try { await api(`/patients/${p.patient_id}/eligibility`, { method: "POST" }); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); } await look(want); };
  const go = async () => {
    setBusy(true); setMsg(null); number.current ||= crypto.randomUUID();      // the same number until an answer comes: pressing again is not a second estimate
    try { const x = await api(`/patients/${p.patient_id}/estimates`, { body: { estimate_id: number.current, appointment_id: at.current.appt, kind: s.kind, lines: want.lines ?? null, version: s.version } }); number.current = ""; setMsg({ text: "Ready for the printer. A copy stays on file.", cls: "ok" }); print(<EstimateSheet s={x} />); }
    catch (x: any) { setMsg({ text: notPrinted(x), cls: "bad" }); if (x?.status && x.status < 500) number.current = ""; }
    await look(want);
  };
  const cover = s.cover, last = d.given[0];
  return (
    <Shell crumb={<><a href={link(`/patient?id=${p.patient_id}`)}>{p.first_name} {p.last_name}</a><span aria-hidden="true">›</span><b>Cost estimate</b></>}>
      <div className="preview est" aria-busy={busy}>
        <h1>Cost estimate for {p.first_name} {p.last_name} <LanguageChip p={p} /></h1>
        <div className="line"><b>Visit</b><select className="bare" aria-label="Kind of visit" value={s.kind} disabled={off} onChange={(e) => { setMsg(null); void look({ kind: e.target.value }); }}>{KINDS.map(([k, name]) => <option key={k} value={k}>{name}</option>)}</select>
          {s.like && <span className="muted">as billed on {dateWords(s.like)}</span>}</div>
        <div className="line" data-testid="cover"><b>Insurance</b><span className={cover.state === "inactive" ? "warn" : ""}>{cover.state === "none" ? "none on file: the patient has a right to this page" : cover.state === "unasked" ? `${cover.payer}, not asked yet` : `${cover.plan ?? cover.payer}, ${cover.state === "active" ? "active" : "not active"}, asked ${dateWords(cover.asked_on!)}`}</span>
          {(cover.state === "unasked" || cover.old) && <button type="button" className="word" disabled={off} onClick={() => void askInsurer()}>Ask the insurer</button>}</div>
        <div className="go"><button className="primary" disabled={off || !s.lines.length} onClick={() => void go()}>Print the estimate</button>
          <span className="muted sm">{!s.lines.length ? "Add what is planned first." : last ? <>Last one: {dateWords(last.given_at)}{last.part !== null && `, ${usd(last.part)}`} <button type="button" className="word" disabled={off} onClick={() => print(<EstimateSheet s={last.content} />)}>Print that one again</button></> : "Nothing is sent from here."}</span></div>
        <Msg m={msg} /><TryAgain what="What stands below may be out of date." err={lost} again={() => look(want)} />
        {d.missing.length > 0 && <Missing keys={d.missing.map((k: string) => (k === "address_line" ? "address" : k))} />}
        <EstimateSheet s={s} edit={(i) => <>{/^[JQ]/.test(s.lines[i].code) && <Units key={`${s.lines[i].code}${s.lines[i].units}`} is={s.lines[i].units} off={off} set={(units) => change(lines.map((x, k) => (k === i ? { ...x, units } : x)))} />}
          <button type="button" className="word" disabled={off} aria-label={`Take off ${s.lines[i].words}`} onClick={() => change(lines.filter((_, k) => k !== i))}>Take off</button></>}
          more={<select className="bare" aria-label="Add a service" value="" disabled={off} onChange={(e) => change([...lines, { code: e.target.value, units: 1 }])}><option value="" disabled>+ Add a service</option>
            {d.choices.filter((c: any) => !lines.some((x) => x.code === c.code)).map((c: any) => <option key={c.code} value={c.code}>{c.words} ({c.code}), {usd(c.price)}</option>)}</select>} />
      </div>{paper}
    </Shell>
  );
}

/** A drug is billed by units; its price is the price of one. */
function Units({ is, set, off }: { is: number; set: (n: number) => void; off: boolean }) {
  const [v, setV] = useState(String(is)), n = Number(v), ok = Number.isInteger(n) && n >= 1 && n <= 200, done = () => (ok ? n !== is && set(n) : setV(String(is)));
  return <input type="number" aria-label="Units" min={1} max={200} value={v} disabled={off} onChange={(e) => setV(e.target.value)} onBlur={done} onKeyDown={(e) => { if (e.key === "Enter") done(); }} />;
}
