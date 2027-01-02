"use client";
// The cataract lens plan of one patient, /lens?id=<patient>; with &check=1 the comparison of the lens box, which shows the plan only afterwards (components/LensPlan.tsx).
import { useEffect, useState } from "react";
import { api, errText, link, qs, role } from "@/lib/api";
import { usePatientHere } from "@/lib/assistant/here";
import { born } from "@/lib/people";
import { dateWords } from "@/lib/time";
import { Loading, Shell } from "@/components/Shell";
import { EyePlan, LensBox, type LensEye, type Lenses } from "@/components/LensPlan";
import { TryAgain } from "@/components/TryAgain";
import "./lens.css";

export default function LensPage() {
  const [pid, setPid] = useState(""), [check, setCheck] = useState(false), [d, setD] = useState<Lenses | null>(null), [lost, setLost] = useState(""), [form, setForm] = useState<LensEye | null>(null);
  usePatientHere(check ? null : d?.patient);
  const load = (id = pid): Promise<Lenses | null> => api(`/patients/${id}/lens-plan`).then((x) => { setD(x); setLost(""); return x; }, (x) => { setLost(errText(x)); return null; });
  useEffect(() => { const id = qs("id"); setPid(id); setCheck(qs("check") === "1"); void load(id); }, []);
  const again = <TryAgain what={d ? "The plan below may be out of date." : "The lens plan could not be loaded."} err={lost} again={load} />;
  const title = check ? "Compare the lens box" : "Cataract lens plan";
  if (!d) return <Shell crumb={<b>{title}</b>}>{!lost && <Loading />}{again}</Shell>;
  const p = d.patient, name = `${p.first_name} ${p.last_name}`, any = (["OD", "OS"] as const).some((e) => d.eyes[e].state !== "none"), [first, ...rest] = d.words;
  const said = (w: Lenses["words"][number]) => <div key={w.on + w.words}><p className="said">{w.words}</p>{w.corrected.map((c, i) => <p key={i} className="said"><b>Corrected later:</b> {c}</p>)}<p className="muted sm">Visit of {dateWords(w.on)}, {w.by}</p></div>;
  return <Shell crumb={<><a href={link(`/patient?id=${pid}`)}>{p.last_name}, {p.first_name}</a><span aria-hidden="true">›</span><b>{title}</b></>}>
    <div className="lens">
      <h1>{title}</h1>
      {check ? <><p className="big">{name}</p><p className="muted">Is this the name on the wristband? Then type what the wristband and the lens box say. The plan is shown afterwards.</p>{again}<LensBox pid={pid} name={name} done={load} />{qs("op") && <p><a href={link(`/surgery/day?id=${pid}&op=${qs("op")}`)}>Back to the day of surgery</a></p>}</> : <>
        <p className="muted">{name}, born {born(p.dob)}. The surgeon types the chosen lens. Nothing is calculated or recommended here.</p>{again}
        {any && !form && <a className="btn" href={link(`/lens?id=${pid}&check=1`)}>Day of surgery: compare the lens box</a>}
        <div className="two">{(["OD", "OS"] as const).map((e) => <EyePlan key={e} pid={pid} eye={e} d={d.eyes[e]} charts={d.charts} models={d.models} other={[form !== null && form !== e, (on) => setForm(on ? e : null)]} saved={async (x) => { if (x) setD(x); return x ?? load(); }} />)}</div>
        {first && role() === "provider" && <div className="box" data-testid="lens-words"><h3>Your signed notes about it</h3>{said(first)}{rest.length > 0 && <details><summary>Earlier notes ({rest.length})</summary>{rest.map(said)}</details>}</div>}</>}
    </div></Shell>;
}
