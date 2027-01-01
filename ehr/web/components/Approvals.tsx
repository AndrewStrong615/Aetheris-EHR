"use client";
// Insurer approvals (prior authorizations; backend/app/approvals.py): what the insurer's letter says is typed in once on the patient's page. The server puts the number on the right claim, counts
// the treatments and says in time that one runs out. "Ask the insurer" sends the facts of the last signed visit electronically (ask_insurer.py; a pretend insurer so far); an approval then stands here by itself.
import { useEffect, useRef, useState } from "react";
import { api, errText, link, qs, role } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { dateWords } from "@/lib/time";
import { TryAgain } from "@/components/TryAgain";

/** One that needs somebody: `for` "Eylea, right eye", `text` "ends on Jan 20, 2027, in 20 days". */
export type Need = { auth_id: string; patient_id: string; for: string; kind: string; text: string; number: string; until: string; next_visit: string | null; too_late: boolean; asked_on: string | null; look_again_on: string | null; drug: string; eye: string | null; can_ask: boolean };
const EYES: [string, string][] = [["OD", "Right eye"], ["OS", "Left eye"], ["OU", "Both eyes"], ["none", "The letter names no eye"]];
const NAMES = ["Eylea", "Eylea HD", "Vabysmo", "Avastin", "Lucentis", "Byooviz", "Cimerli", "Pavblu", "Beovu", "Syfovre", "Izervay", "Ozurdex", "Iluvien", "Yutiq", "Triesence", "Xipere", "Susvimo", "Durysta", "iDose TR",
  "Laser trabeculoplasty (SLT)", "Panretinal laser (PRP)", "YAG capsulotomy", "Laser iridotomy", "Cataract surgery", "Restasis", "Xiidra"];

/** Before the needle: on the page of a visit, only when the approval on file does not hold today. */
export function NotApproved({ rows }: { rows: (Need & { asked?: string })[] | undefined }) {
  return !rows?.length ? null : <div className="callout" style={{ marginBottom: 14 }} data-testid="not-approved">
    <b>Insurer approval: ask the front desk or the biller before {rows.length > 1 ? "these are" : "this is"} given today.</b>
    {rows.map((r) => <div key={r.auth_id}>{r.for}: {r.asked ?? `the approval on file ${r.text}`}.{r.asked_on && ` The insurer was asked for a new one on ${dateWords(r.asked_on)}.`}</div>)}</div>;
}

export const askedInsurer = (id: string) => api(`/approvals/${id}/asked`, { body: {} });
export const askInsurer = (pid: string, drug: string, eye: string | null) => api(`/patients/${pid}/approvals/ask`, { body: { drug, eye } });
export const notNeeded = (r: { auth_id: string; for: string }) => confirm(`No new approval is needed for ${r.for}? Nobody will be reminded of it any more.`) ? api(`/approvals/${r.auth_id}/not-needed`, { method: "POST" }) : null;

// ask: the form is for the insurer's question, not for its letter: a drug and an eye
type F = { ask?: boolean; drug: string; eye: string; auth_number: string; valid_from: string; valid_until: string; treatments_allowed: string; plan: string };
const EMPTY: F = { drug: "", eye: "", auth_number: "", valid_from: "", valid_until: "", treatments_allowed: "", plan: "" };

/** plans: the insurers on the chart as the page has them: when they change, what is shown here is asked again. */
export function Approvals({ pid, plans, changed }: { pid: string; plans: string; changed: () => unknown }) {
  const [d, setD] = useState<any>(null), [lost, setLost] = useState(""), [f, setF] = useState<F | null>(null), [off, setOff] = useState<{ id: string; reason: string } | null>(null);
  const [busy, setBusy] = useState(false), [err, setErr] = useState(""), begun = useRef(""), box = useRef<HTMLDivElement>(null);
  const desk = ["frontdesk", "biller", "admin"].includes(role() ?? "");
  const open = (x: Partial<F>) => { const v = { ...EMPTY, ...x }; begun.current = JSON.stringify(v); setErr(""); setOff(null); setF(v); };
  const load = () => api(`/patients/${pid}/approvals`).then((x) => { setD(x); setLost(""); return x; }).catch((x) => { setLost(errText(x)); return null; });
  useEffect(() => { void load().then((x) => {        // "/patient?id=...&renew=<approval>": from the patient list, the form stands open with what stays the same
    const old = x?.approvals.find((a: any) => a.auth_id === qs("renew"));
    if (!old) return;
    open({ drug: old.name, eye: old.eye ?? "none" }); setTimeout(() => box.current?.scrollIntoView({ block: "center" }));
    history.replaceState(null, "", link(`/patient?id=${pid}`));       // reloaded later, a letter that is typed in must not be asked for again
  }); }, [pid, plans]);
  useEffect(() => askBeforeLeaving(() => (f && JSON.stringify(f) !== begun.current ? "The approval you are typing in is not saved. Leave and lose it?" : "")), [f]);
  const act = async (what: () => Promise<unknown> | null) => {
    setBusy(true); setErr("");
    try { if (await what()) { setF(null); setOff(null); } } catch (x) { setErr(errText(x)); }
    await load(); await changed(); setBusy(false);
  };
  const save = () => act(() => api(`/patients/${pid}/approvals`, { body: { drug: f!.drug, eye: f!.eye === "none" ? null : f!.eye, auth_number: f!.auth_number.trim(), valid_from: f!.valid_from, valid_until: f!.valid_until,
    treatments_allowed: f!.treatments_allowed ? Number(f!.treatments_allowed) : null, plan: f!.plan ? Number(f!.plan) : null, payer: d.plans[f!.plan ? Number(f!.plan) - 1 : 0]?.payer ?? null } }));
  const ask = (drug: string, eye: string | null) => act(() => askInsurer(pid, drug, eye));
  const again = <TryAgain what={d ? "The approvals below may be out of date." : "The insurer approvals could not be loaded."} err={lost} again={load} />;
  const now = (d?.approvals ?? []).filter((a: any) => a.needs || !a.over && !a.closed_at), old = (d?.approvals ?? []).filter((a: any) => !now.includes(a));
  const field = (k: Exclude<keyof F, "ask">, label: string, more: object = {}) => <label>{label}<input required value={f![k]} onChange={(e) => setF({ ...f!, [k]: e.target.value })} {...more} /></label>;
  const row = (a: any) => <div key={a.auth_id} data-testid="approval" style={{ padding: "8px 0", borderBottom: "1px solid var(--line2)", fontSize: 13 }}>
    <b>{a.for}</b> · {a.auth_number}
    <span className="muted sm" style={{ display: "block" }}>{a.valid_from ? `${dateWords(a.valid_from)} to ` : "until "}{dateWords(a.valid_until)}{a.payer_id && ` · ${a.payer_id}`}
      {a.unknown ? " · we cannot count what is given under this name, only its last day is watched" : a.treatments_allowed ? ` · ${a.used + a.perhaps} of ${a.treatments_allowed} treatments counted here` : a.used ? ` · ${a.used} given` : ""}{a.closed_at && " · no new one needed"}</span>
    {a.needs && <span className="warn" style={{ display: "block" }}>This approval {a.needs.text}.{a.needs.next_visit && ` Next visit booked ${dateWords(a.needs.next_visit)}.`}{a.asked_on && ` The insurer was asked on ${dateWords(a.asked_on)}.`}</span>}
    {!f && off?.id !== a.auth_id && <div className="row" style={{ marginTop: 6 }}>
      {a.can_ask && desk && <button className="mini" disabled={busy} onClick={() => void ask(a.needs.drug, a.needs.eye)}>Ask the insurer</button>}
      {a.needs && <button className="mini" disabled={busy} onClick={() => open({ drug: a.name, eye: a.eye ?? "none" })}>Enter the new one</button>}
      {a.needs && desk && !a.can_ask && <button className="mini" disabled={busy} onClick={() => void act(() => askedInsurer(a.auth_id))}>Asked the insurer</button>}
      {a.needs && a.needs.kind !== "begins" && desk && <button className="mini" disabled={busy} onClick={() => void act(() => notNeeded(a.needs))}>Not needed any more</button>}
      <button className="mini" disabled={busy} onClick={() => { setErr(""); setOff({ id: a.auth_id, reason: "" }); }}>Entered by mistake</button></div>}
    {off?.id === a.auth_id && <form onSubmit={(e) => { e.preventDefault(); void act(() => api(`/approvals/${a.auth_id}/remove`, { body: { reason: off!.reason } })); }}>
      <label>What was wrong<input autoFocus required minLength={3} maxLength={300} value={off!.reason} onChange={(e) => setOff({ ...off!, reason: e.target.value })} /></label>
      <div className="row" style={{ marginTop: 6 }}><button className="primary mini" disabled={busy}>Take it off</button><button type="button" className="mini" disabled={busy} onClick={() => setOff(null)}>Keep it</button></div></form>}</div>;
  return <div className="box" ref={box} data-testid="approvals"><h3>Insurer approvals</h3>{again}
    {!d && !lost && <p className="muted">Loading...</p>}
    {d && <>
      {!d.approvals.length && !d.awaited.length && !d.requests.length && !f && <p className="muted sm" style={{ margin: "0 0 8px" }}>None on file.</p>}
      {d.requests.map((r: any) => <div key={r.request_id} data-testid="approval-request" style={{ padding: "8px 0", borderBottom: "1px solid var(--line2)", fontSize: 13 }}><b>{r.for}</b>: {r.text}.{r.late && " Call them."}
        {!f && <div className="row" style={{ marginTop: 6 }}>{r.can_ask && desk && <button className="mini" disabled={busy} onClick={() => void ask(r.drug, r.eye)}>Ask again</button>}
          {["waiting", "asks", "denied"].includes(r.status) && <button className="mini" disabled={busy} onClick={() => open({ drug: r.drug, eye: r.eye })}>Enter the approval</button>}
          {r.sent && <a className="btn mini" href={link(`/paper?id=${r.paper_id}`)}>What was sent</a>}</div>}</div>)}
      {d.awaited.map((t: any, i: number) => <div key={i} style={{ padding: "8px 0", fontSize: 13 }}>Answer awaited: {t.drug}{t.eye && `, ${EYES.find(([k]) => k === t.eye)?.[1].toLowerCase()}`} {!f && <button className="mini" onClick={() => open({ drug: t.drug, eye: t.eye ?? "" })}>Enter it</button>}</div>)}
      {now.map(row)}
      {old.length > 0 && <details className="fold"><summary>Earlier ones ({old.length})</summary>{old.map(row)}</details>}
      {f ? <form data-testid="approval-form" style={{ display: "grid", gap: 8, marginTop: 10 }} onSubmit={(e) => { e.preventDefault(); if (!busy) void (f.ask ? ask(f.drug.trim(), f.eye) : save()); }}>
        <p className="muted sm" style={{ margin: 0 }}>{f.ask ? "The facts of the last signed visit go along." : "As the insurer's letter says it."}</p>
        {field("drug", f.ask ? "For which drug or treatment" : "What was approved (drug or treatment)", { list: "approved-names", maxLength: 80, minLength: 2, autoFocus: !f.drug })}<datalist id="approved-names">{NAMES.map((n) => <option key={n} value={n} />)}</datalist>
        <label>Eye<select required value={f.eye} onChange={(e) => setF({ ...f, eye: e.target.value })}><option value="" disabled>Choose</option>{EYES.filter(([k]) => !f.ask || k !== "none").map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        {!f.ask && <>
        {field("auth_number", "Approval number", { maxLength: 50, autoFocus: !!f.drug })}
        {field("valid_from", "First day", { type: "date" })}{field("valid_until", "Last day", { type: "date" })}
        {field("treatments_allowed", "How many treatments (empty: the letter names no number)", { type: "number", min: 1, max: 99, required: false })}
        {d.plans.length > 1 ? <label>Which insurer<select required value={f.plan} onChange={(e) => setF({ ...f, plan: e.target.value })}><option value="" disabled>Choose</option>{d.plans.map((p: any, i: number) => <option key={i} value={i + 1}>{p.payer} · {p.member}</option>)}</select></label>
          : <p className="muted sm" style={{ margin: 0 }}>{d.plans.length ? `Insurer on the chart: ${d.plans[0].payer}. If the letter is from another one, change the insurance first.` : "No insurer is on this chart: enter the insurance first."}</p>}</>}
        {err && <p className="bad" role="alert" style={{ margin: 0 }}>{err}</p>}
        <div className="row"><button className="primary mini" disabled={busy}>{f.ask ? "Ask the insurer" : "Save approval"}</button><button type="button" className="mini" disabled={busy} onClick={() => { setF(null); setErr(""); }}>Cancel</button></div></form>
        : <>{err && <p className="bad" role="alert">{err}</p>}<div className="row" style={{ marginTop: 10 }}><button className="mini" disabled={busy} onClick={() => open({})}>Enter an approval</button>
          {d.electronic && desk && <button className="mini" disabled={busy} onClick={() => open({ ask: true })}>Ask for one</button>}</div>
          {d.electronic && d.test && <p className="muted sm" style={{ margin: "8px 0 0" }}>Test insurer: requests do not leave this clinic.</p>}</>}
    </>}</div>;
}
