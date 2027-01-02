"use client";
// The lens a surgeon has chosen for a cataract operation (backend/app/lens_plan.py): typed once per eye, and compared with the lens box on the day of surgery. It calculates and recommends nothing.
// `LensLine` is the one line on the chart and the visit; the rest stands on a page of its own (app/lens/page.tsx).
import { useEffect, useRef, useState } from "react";
import { api, errText, link, role } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { axis, cylinder, power, signed, target } from "@/lib/lens";
import { clock, dateWords } from "@/lib/time";
import { TryAgain } from "@/components/TryAgain";

export type LensEye = "OD" | "OS";
export const SIDE: Record<LensEye, string> = { OD: "right eye", OS: "left eye" };
export type LensCheck = { check_id: string; eye: LensEye; result: "same" | "backup" | "stop"; why: string[]; checked_at: string; by: string | null; label: string };
export type OnePlan = { plan_id: string; model: string | null; power: number; cylinder: number | null; axis: number | null; target: number; backup_model: string | null; backup_power: number | null; set_at: string; by: string; label: string | null; aim: string | null; backup: string | null };
export type OneEye = { state: "none" | "stands" | "done" | "doubt"; why: string | null; plan: OnePlan | null; facts: string[]; earlier: OnePlan[]; check: LensCheck | null; checks: LensCheck[] };
export type Lenses = { patient: any; eyes: Record<LensEye, OneEye>; /** a mark of every join and separation of this chart */ charts: string; words: { on: string; by: string; words: string; corrected: string[] }[]; offer: boolean; models: string[] };

const Eye = ({ eye }: { eye: LensEye }) => <span className={"eye " + eye.toLowerCase()}>{SIDE[eye]}</span>;
export const when = (t: string) => `${dateWords(t)}, ${clock(t)}`;
/** What came of the newest comparison with the plan that counts now. */
export const CheckedLine = ({ c }: { c: LensCheck | null }) => c && <span className={c.result === "same" && !c.why.length ? "ok" : c.result === "stop" ? "bad" : "warn"} data-testid="lens-checked">
  {c.result === "same" ? "Lens box compared: the same" + (c.why.length ? ". " + c.why.join(" ") : "") : c.result === "backup" ? "Lens box compared: the BACKUP lens" : "Lens box compared: NOT this plan"} ({when(c.checked_at)}{c.by && `, ${c.by}`})</span>;

/** One line on the chart (`offer`: also for a patient with a cataract and no plan yet) and on the visit. Nothing for everybody else. */
export function LensLine({ pid, offer, skip = [] }: { pid: string; offer?: boolean; /** eyes whose operation stands above and says the lens itself (Surgery.tsx) */ skip?: LensEye[] }) {
  const [d, setD] = useState<Lenses | null>(null), [lost, setLost] = useState("");
  const load = () => api(`/patients/${pid}/lens-plan`).then((x) => { setD(x); setLost(""); }, (x) => setLost(errText(x)));
  useEffect(() => { void load(); }, [pid]);
  const some = (["OD", "OS"] as const).filter((e) => d && d.eyes[e].state !== "none" && !skip.includes(e));
  if (!d || (!some.length && !(offer && d.offer))) return <TryAgain what="The cataract lens plan could not be loaded." err={lost} again={load} />;
  return <section className="line" data-testid="lens-line"><h3>Cataract lens plan</h3>
    {some.map((e) => <div key={e} className="item"><Eye eye={e} />{" "}
      {d.eyes[e].state === "stands" ? <><b>{d.eyes[e].plan!.label}</b>, target {d.eyes[e].plan!.aim} <CheckedLine c={d.eyes[e].check} /></>
        : d.eyes[e].state === "done" ? <span className="muted">{d.eyes[e].plan!.label}. {d.eyes[e].why}</span> : <span className="bad">Do not use the lens plan from before. {d.eyes[e].why}</span>}</div>)}
    {!some.length && <div className="item muted">No lens planned.</div>}
    <div style={{ marginTop: 6 }}><a className="btn mini" href={link(`/lens?id=${pid}`)}>{some.length || role() !== "provider" ? "Open the lens plan" : "Plan a lens"}</a></div></section>;
}

type F = { model: string; power: string; target: string; cylinder: string; axis: string; backup_model: string; backup_power: string };
const EMPTY: F = { model: "", power: "", target: "", cylinder: "", axis: "", backup_model: "", backup_power: "" };

/** One eye: what is planned, and for the surgeon the form. */
export function EyePlan({ pid, eye, d, charts, models, saved, other }: { pid: string; eye: LensEye; d: OneEye; charts: string; models: string[]; /** the new state, or null = read it again; answers what the page shows now */ saved: (x: Lenses | null) => Promise<Lenses | null>; /** the other eye's form is open: one at a time, so that no number goes into the wrong one */ other: [boolean, (on: boolean) => void] }) {
  const [f, setF] = useState<F | null>(null), [news, setNews] = useState(false), [busy, setBusy] = useState(false), [err, setErr] = useState(""), [look, setLook] = useState<string[] | null>(null);
  const was = useRef<{ was: string | null; charts: string }>({ was: null, charts }), p = d.plan?.model ? d.plan : null, surgeon = role() === "provider", side = SIDE[eye];
  useEffect(() => askBeforeLeaving(() => (f && Object.values(f).some((x) => x.trim()) ? `The lens typed for the ${side} is not saved. Leave and lose it?` : "")), [f, side]);
  // always empty, and without example numbers in the boxes: a number that stands there already is not read again, or is taken for the patient's. What was planned before stays beside it.
  const open = () => { was.current = { was: d.plan?.plan_id ?? null, charts }; setErr(""); setLook(null); setF(EMPTY); other[1](true); };
  const shut = () => { setF(null); setLook(null); setErr(""); other[1](false); };
  const n = f && { power: power(f.power), target: target(f.target), cylinder: cylinder(f.cylinder), axis: axis(f.axis), backup_power: power(f.backup_power) };
  const wrong = n ? Object.fromEntries(Object.entries(n).filter(([, v]) => typeof v === "string")) as Partial<Record<keyof F, string>> : {};
  const ok = !!f && !!n && !Object.keys(wrong).length && f.model.trim() !== "" && n.power !== null && n.target !== null && (n.cylinder === null) === (n.axis === null) && !!f.backup_model.trim() === (n.backup_power !== null);
  const says = ok ? `${f!.model.trim().toUpperCase()} ${signed(n!.power as number)} D${n!.cylinder ? `, cylinder ${n!.cylinder} at ${n!.axis}°` : ""}, target ${signed(n!.target as number)}${n!.backup_power !== null ? `, backup ${f!.backup_model.trim().toUpperCase()} ${signed(n!.backup_power as number)} D` : ""}` : "";
  const send = async (body: object) => {
    if (busy) return;
    setBusy(true); setErr("");
    try { const x = await api(`/patients/${pid}/lens-plan`, { body: { eye, ...was.current, ...body } }); shut(); await saved(x); }
    catch (x: any) {
      if (x?.detail?.code === "look") setLook(x.detail.lines);
      else { setErr(errText(x)); setLook(null); if (x?.detail?.code === "changed") { const now = await saved(null); if (now) was.current = { was: now.eyes[eye].plan?.plan_id ?? null, charts: now.charts }; setNews(true); setTimeout(() => setNews(false), 1500); } }   // the new plan stands above the form now: what was typed can be saved over it, but not by the second half of a double click
    }
    setBusy(false);
  };
  const save = (seen: string[] = []) => ok && send({ model: f!.model, ...n, backup_model: f!.backup_model.trim() || null, seen });
  const away = () => { was.current = { was: d.plan!.plan_id, charts }; if (confirm(`Take the plan away: ${side}, ${p!.label}? It stays under "Earlier".`)) void send({ take_away: true }); };
  const edit = (k: keyof F, v: string) => { setF({ ...f!, [k]: v }); setLook(null); setErr(""); };
  const field = (k: keyof F, label: string, more: object = {}) => <label>{label}<input value={f![k]} autoComplete="off" autoCapitalize="characters" aria-invalid={!!wrong[k] && f![k] !== ""} onChange={(e) => edit(k, e.target.value)} {...more} />{wrong[k] && f![k].trim() && <small className="warn">{wrong[k]}</small>}</label>;
  const old = d.state !== "stands";
  return <section className={"box of-" + eye.toLowerCase()} data-testid={"lens-" + eye.toLowerCase()} aria-label={`Lens plan, ${side}`}>
    <h2><Eye eye={eye} /></h2>
    {p ? <div className={old ? "old" : undefined}><p className="big" data-testid="lens-planned">{p.model} {signed(Number(p.power))} D</p>
      <p className="facts">{p.cylinder && <>Cylinder {Number(p.cylinder)} at <b>{p.axis}°</b> · </>}Target <b>{p.aim}</b>{p.backup && <><br />Backup lens: {p.backup}</>}</p>
      <p className="muted sm" style={{ margin: "4px 0 0" }}>Set {when(p.set_at)} by {p.by}</p></div>
      : <p className="muted" style={{ margin: 0 }}>No lens planned.</p>}
    {d.why && <div className={"callout" + (d.state === "doubt" ? " r" : "")} data-testid="lens-why">{d.why}</div>}
    {d.state !== "done" && d.facts.map((x) => <div key={x} className="callout" data-testid="lens-fact">{x}</div>)}
    {d.state === "stands" && d.check && <p style={{ margin: "10px 0 0" }}><CheckedLine c={d.check} /></p>}
    {surgeon && !f && <div className="acts"><button className={p ? "mini" : undefined} disabled={other[0] || busy} onClick={open}>{p ? "Change" : "Plan a lens"}</button>{p && <button className="mini" disabled={other[0] || busy} onClick={away}>Take away</button>}</div>}
    {f && <form style={{ marginTop: 14 }} data-testid="lens-form" onSubmit={(e) => { e.preventDefault(); if (!look) void save(); }}>
      {field("model", `Lens model for the ${side}, as printed on the box`, { autoFocus: true, list: "lens-models", maxLength: 40 })}<datalist id="lens-models">{models.map((m) => <option key={m} value={m} />)}</datalist>
      <div className="pair">{field("power", "Power (D)")}{field("target", "Target, with its sign", { placeholder: "+ or -" })}</div>
      <details><summary>Toric lens</summary><div className="pair">{field("cylinder", "Cylinder on the box")}{field("axis", "Axis it has to lie at", { inputMode: "numeric" })}</div></details>
      <details><summary>Backup lens</summary><div className="pair">{field("backup_model", "Model", { list: "lens-models", maxLength: 40 })}{field("backup_power", "Power (D)")}</div></details>
      {look && <div className="callout" role="alert" data-testid="lens-look"><b>Please read this again:</b>{look.map((x) => <div key={x}>{x}</div>)}</div>}
      <div className="acts" style={{ marginTop: 0 }}>
        {look ? <button type="button" key="yes" className="primary" disabled={busy} onClick={() => void save(look)}>It is right: save {says} for the {side.toUpperCase()}</button>
          : <button key="save" className="primary" disabled={busy || news || !ok}>{ok ? `Save for the ${side.toUpperCase()}: ${says}${p && !old ? `, instead of ${p.label}` : ""}` : "Save"}</button>}
        <button type="button" disabled={busy} onClick={shut}>Do not save</button></div></form>}
    {err && <p className="bad" role="alert">{err}</p>}
    {(d.earlier.length > 0 || d.checks.length > 0) && <details><summary>Earlier</summary>
      {d.checks.map((c) => <p key={c.check_id}>{when(c.checked_at)}, {c.by}: lens box {c.label}. {c.result === "same" ? "The same as the plan of then." + c.why.map((x) => " " + x).join("") : c.why.join(" ")}</p>)}
      {d.earlier.map((x) => <p key={x.plan_id}>{when(x.set_at)}, {x.by}: {x.model ? `planned ${x.label}, target ${x.aim}${x.backup ? `, backup ${x.backup}` : ""}` : "took the plan away"}</p>)}</details>}
  </section>;
}

/** On the day of surgery: the box is typed first, and only then is the plan shown. */
export function LensBox({ pid, name, done }: { pid: string; name: string; done: () => unknown }) {
  const blank = { birthday: "", eye: "" as "" | LensEye, model: "", power: "", cylinder: "" };
  const [f, setF] = useState(blank), [r, setR] = useState<(LensCheck & { plan: OnePlan | null }) | null>(null), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const head = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (r) head.current?.focus(); }, [r]);
  const n = { power: power(f.power), cylinder: cylinder(f.cylinder) }, ok = f.birthday > "1900" && f.eye && f.model.trim() && typeof n.power === "number" && typeof n.cylinder !== "string";
  const set = (x: Partial<typeof blank>) => { setF({ ...f, ...x }); setErr(""); };
  const go = async () => {
    if (!ok || busy) return;
    setBusy(true); setErr("");
    try { setR(await api(`/patients/${pid}/lens-check`, { body: { birthday: f.birthday, eye: f.eye, model: f.model, power: n.power, cylinder: n.cylinder } })); void done(); } catch (x) { setErr(errText(x)); }
    setBusy(false);
  };
  if (r) return <><div className={"result " + (r.result === "same" && r.why.length ? "backup" : r.result)} role="alert" data-testid="lens-result">
    <h2 tabIndex={-1} ref={head}>{r.result === "same" ? (r.why.length ? "The same as the plan, but read this" : "The same as the plan") : r.result === "backup" ? "This is the backup lens" : "Stop"}</h2>
    {r.result !== "same" && <p><b>Ask the surgeon before this lens is opened.</b></p>}
    {r.why.map((x) => <p key={x}>{r.result === "same" ? <b>{x}</b> : x}</p>)}
    <p>Typed from the box: <b>{r.label}</b>, for the <b>{SIDE[r.eye].toUpperCase()}</b> of {name}.</p>
    {r.plan && <p>Planned: <b>{r.plan.label}</b>, target {r.plan.aim}.</p>}
    {r.result === "same" && r.plan!.axis && <p>It has to lie at <b>{r.plan!.axis}°</b>.</p>}
    <p className="muted">Only what was typed was compared. This does not replace the surgeon&apos;s own look at the box and the time-out.</p></div>
    <div className="acts"><button onClick={() => { setR(null); setF(blank); }}>Compare another box</button><a className="btn" href={link(`/lens?id=${pid}`)}>Show the plan</a></div></>;
  return <form className="box check" data-testid="lens-check" onSubmit={(e) => { e.preventDefault(); void go(); }}>
    <label>Birthday on the patient&apos;s wristband<input type="date" required value={f.birthday} min="1900-01-01" onChange={(e) => set({ birthday: e.target.value })} /></label>
    <fieldset><legend>Eye marked for surgery today</legend><div className="pair">{(["OD", "OS"] as const).map((e) => <label key={e} className="pick"><input type="radio" name="eye" checked={f.eye === e} onChange={() => set({ eye: e })} /> <Eye eye={e} /></label>)}</div></fieldset>
    <label>Lens model on the box<input required value={f.model} maxLength={40} autoComplete="off" autoCapitalize="characters" onChange={(e) => set({ model: e.target.value })} /></label>
    <div className="pair"><label>Power on the box (D)<input required value={f.power} autoComplete="off" onChange={(e) => set({ power: e.target.value })} />{typeof n.power === "string" && <small className="warn">{n.power}</small>}</label>
      <label>Cylinder, only if the box names one<input value={f.cylinder} autoComplete="off" onChange={(e) => set({ cylinder: e.target.value })} />{typeof n.cylinder === "string" && <small className="warn">{n.cylinder}</small>}</label></div>
    {err && <p className="bad" role="alert" style={{ margin: 0 }}>{err}</p>}
    <div className="acts" style={{ marginTop: 0 }}><button className="primary" disabled={!ok || busy}>Compare with the plan</button></div></form>;
}
