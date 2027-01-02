"use client";
// Operations. /surgery?id=<patient>: what is planned (day, place, lens, what to look at before), the operative note, the visits afterwards; &plan=1 opens the form of a new one (&visit=<the visit it comes from>).
// /surgery alone: every planned operation of the clinic by day. One operation is open at a time, so that nothing is typed about the wrong eye. The pattern of the rows: components/list/DESIGN.md.
import { Fragment, useEffect, useRef, useState } from "react";
import { api, claim, errText, link, qs, role } from "@/lib/api";
import { chartChanged, usePatientHere } from "@/lib/assistant/here";
import { born } from "@/lib/people";
import { away, dayName, lensWords, type OpenSurgeries } from "@/lib/surgery";
import { clock, dateWords } from "@/lib/time";
import { Loading, Shell } from "@/components/Shell";
import { Arrow, onRow, Word } from "@/components/list/Rows";
import { TryAgain } from "@/components/TryAgain";
import { usePaper } from "@/components/Paper";
import { Eye, type Operation, type OpNote, type Surgeries } from "@/components/Surgery";
import { NotePaper, Tray, WriteNote } from "@/components/OperativeNote";
import { useUnsaved } from "@/lib/unsaved";
import "./surgery.css";

export default function SurgeryPage() {
  const [pid, setPid] = useState<string | null>(null);
  useEffect(() => setPid(qs("id")), []);
  return pid === null ? <Shell crumb={<b>Surgery</b>}><Loading /></Shell> : pid ? <OfPatient pid={pid} /> : <AllPlanned />;
}

/** One line that says its answer; the boxes stand behind the word. */
function Line({ name, says, word, open, flip, children }: { name: string; says: React.ReactNode; word?: string; open?: boolean; flip?: () => void; children?: React.ReactNode }) {
  return <div className="part"><div className="line"><span className="what"><b>{name}</b><span>{says}</span></span>
    {flip && <button type="button" className="word" aria-expanded={!!open} aria-label={`${word}: ${name}`} onClick={flip}>{open ? "Close" : word}</button>}</div>{open && children}</div>;
}


function OfPatient({ pid }: { pid: string }) {
  const [d, setD] = useState<Surgeries | null>(null), [lost, setLost] = useState(""), [open, setOpen] = useState<string | null>(null), [plan, setPlan] = useState(false), [msg, setMsg] = useState("");
  const { ask } = useUnsaved(), first = useRef(true), { print, paper } = usePaper(), doctor = role() === "provider";
  usePatientHere(d?.patient);
  const take = (x: Surgeries) => { setD(x); setLost(""); };
  // What stands open at first is decided by the first answer that comes, also when that is the one of "Try again".
  const begin = (x: Surgeries) => { first.current = false; const want = qs("op");
    setOpen((x.operations.find((s) => s.surgery_id === want) ?? x.operations.find((s) => s.status === "planned") ?? x.operations[0])?.surgery_id ?? null);
    setPlan(role() === "provider" && (qs("plan") === "1" && !x.operations.some((s) => s.encounter_id && s.encounter_id === qs("visit")) || !x.operations.length)); };
  const load = () => api<Surgeries>(`/patients/${pid}/surgeries`).then((x) => { take(x); if (first.current) begin(x); }, (x) => setLost(errText(x)));
  useEffect(() => { void load(); }, []);
  const again = <TryAgain what={d ? "What stands below may be out of date." : "The operations could not be loaded."} err={lost} again={load} />;
  if (!d) return <Shell crumb={<b>Surgery</b>}>{!lost && <Loading />}{again}</Shell>;
  const p = d.patient, name = `${p.first_name} ${p.last_name}`;
  // saved: the whole page as it is now. `said` stands above the rows, because the row below may have moved.
  const done = (x: Surgeries, said: string) => { take(x); setMsg(said); chartChanged(pid); };
  return <Shell crumb={<><a href={link(`/patient?id=${pid}`)}>{p.last_name}, {p.first_name}</a><span aria-hidden="true">›</span><b>Surgery</b></>}>
    <div className="surg calm">
      <div className="ph"><div><h1>Surgery</h1><p className="muted">{name}, born {born(p.dob)}</p></div>
        {doctor && !plan && <span className="acts2"><Word act={{ label: "Plan an operation", run: () => ask() && setPlan(true) }} /></span>}</div>
      {msg && <p className="ok" role="status" data-testid="surgery-said">{msg}</p>}{again}
      {plan && <PlanOne d={d} pid={pid} close={() => setPlan(false)} done={(x, id) => { done(x, "Planned. The front desk sees it and gives it a day."); setPlan(false); setOpen(id); }} />}
      {!d.operations.length && !plan && <p className="muted">No operation is planned or written up here.</p>}
      {d.operations.map((s) => { const on = open === s.surgery_id, flip = () => { if (ask()) { setOpen(on ? null : s.surgery_id); setMsg(""); } };
        return <section key={s.surgery_id} className={"box op of-" + s.eye.toLowerCase()} data-testid="operation" data-status={s.status} data-eye={s.eye}>
          <div className="ophead" onClick={onRow(flip)}><h2>{s.name}, <Eye eye={s.eye} /></h2><span className="state">{state(s, d.today)}</span><Arrow open={on} of={s.called} flip={flip} /></div>
          {on && <One s={s} d={d} done={done} load={load} print={(n) => print(<NotePaper n={n} s={s} p={p} />)} />}</section>; })}
      <p className="foot muted">Nothing is sent or billed from here. <a href={link("/surgery")}>All planned operations</a></p>
    </div>{paper}</Shell>;
}

const state = (s: Operation, today: string) => s.status === "off" ? <span className="muted">called off</span>
  : s.status === "done" ? <>done {dateWords(s.day!)}</>
  : !s.planned_on ? <span className="warn">no day yet</span>
  : <>{dayName(s.planned_on)} <span className={s.planned_on < today ? "bad" : "muted"}>{away(today, s.planned_on)}{s.planned_on < today && ", no operative note"}</span></>;

function PlanOne({ d, pid, close, done }: { d: Surgeries; pid: string; close: () => void; done: (x: Surgeries, open: string) => void }) {
  const [kind, setKind] = useState(""), [name, setName] = useState(""), [eye, setEye] = useState<"OD" | "OS" | "OU" | null>(null), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const { mark } = useUnsaved(); useEffect(() => { mark("plan", kind || name || eye ? "The operation you began to plan is not saved. Leave and lose it?" : ""); return () => mark("plan", ""); }, [kind, name, eye]);
  const save = async () => { setBusy(true); setErr("");
    try { const was = new Set(d.operations.map((s) => s.surgery_id)), x = await api<Surgeries>(`/patients/${pid}/surgeries`, { body: { kind, eye, encounter_id: qs("visit") || null, ...(kind === "other" ? { name } : {}) } }); mark("plan", ""); done(x, x.operations.find((s) => !was.has(s.surgery_id))!.surgery_id); }
    catch (x) { setErr(errText(x)); setBusy(false); } };
  return <form className="box op" data-testid="plan-form" onSubmit={(e) => { e.preventDefault(); void save(); }}><h2>Plan an operation</h2>
    <div className="fields"><label>Operation<select value={kind} onChange={(e) => setKind(e.target.value)} disabled={busy}><option value="" disabled>Choose</option>{d.kinds!.map((k) => <option key={k.kind} value={k.kind}>{k.name || "Another operation"}</option>)}</select></label>
      {kind === "other" && <label>Its name<input value={name} maxLength={120} onChange={(e) => setName(e.target.value)} disabled={busy} /></label>}</div>
    <div className="trayrow"><Tray label="Which eye?" of={[["OD", "Right eye"], ["OS", "Left eye"], ["OU", "Both, one after the other"]]} is={eye} set={setEye} off={busy} /></div>
    {err && <p className="bad" role="alert">{err}</p>}
    <div className="acts2"><button className="primary" disabled={busy || !kind || !eye || kind === "other" && name.trim().length < 3}>{busy ? "Saving..." : "Plan it"}</button><Word act={{ label: "Cancel", run: close, off: busy }} /></div></form>;
}

/** Does the front desk have a visit after this operation on its list now? */
const toBook = (x: Surgeries, s: Operation) => x.operations.find((y) => y.surgery_id === s.surgery_id)?.visits.some((v) => v.status === "due");
const ANESTHESIA = [["topical", "Topical"], ["block", "Block"], ["sedation", "Sedation"], ["general", "General"]] as const;
function One({ s, d, done, load, print }: { s: Operation; d: Surgeries; done: (x: Surgeries, said: string) => void; load: () => Promise<unknown>; print: (n: OpNote) => void }) {
  const doctor = role() === "provider", planned = s.status === "planned", mine = doctor && s.surgeon === claim("sub"), tech = role() === "technician";
  const [form, setForm] = useState<"" | "day" | "more" | "note" | "fix" | "off" | "back">(planned && !s.planned_on && role() !== "biller" && !tech ? "day" : ""), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const [day, setDay] = useState(s.planned_on ?? ""), [place, setPlace] = useState(s.place ?? ""), [why, setWhy] = useState(""), [visits, setVisits] = useState(s.after_days.join(", ")), [an, setAn] = useState(s.anesthesia), [by, setBy] = useState(s.surgeon), [gives, setGives] = useState(s.anesthetist ?? "");
  const { mark, ask } = useUnsaved(), key = s.surgery_id;
  const typed = form === "day" ? day !== (s.planned_on ?? "") || place !== (s.place ?? "") : form === "more" ? visits !== s.after_days.join(", ") || an !== s.anesthesia || by !== s.surgeon || gives !== (s.anesthetist ?? "") : (form === "off" || form === "back") && !!why.trim();
  useEffect(() => { if (form !== "note" && form !== "fix") mark(key, typed ? `What you changed about the ${s.called} is not saved. Leave and lose it?` : ""); return () => mark(key, ""); }, [typed, form]);
  const show = (f: typeof form) => { if (!ask()) return; setErr(""); setWhy(""); setDay(s.planned_on ?? ""); setPlace(s.place ?? ""); setVisits(s.after_days.join(", ")); setAn(s.anesthesia); setBy(s.surgeon); setGives(s.anesthetist ?? ""); setForm(form === f ? "" : f); };
  const send = async (path: string, body: object, said: string) => { setBusy(true); setErr("");
    try { const x = await api<Surgeries>(`/surgeries/${s.surgery_id}/${path}`, { body: { rev: s.rev, ...body } }); mark(key, ""); setForm(""); done(x, said); }
    catch (x: any) { setErr(errText(x)); if (x?.detail?.code === "changed") await load(); }      // what is typed stays
    setBusy(false); };
  const days = visits.split(/[\s,;]+/).filter(Boolean).map(Number), daysOk = days.length <= 6 && days.every((n) => Number.isInteger(n) && n >= 1 && n <= 365);
  const write = planned && mine && (!s.planned_on || s.planned_on <= d.today), n = s.note;
  if (form === "note" || form === "fix") return <WriteNote s={s} d={d} fix={form === "fix"} close={() => setForm("")} load={load} saved={(x) => { setForm(""); done(x, form === "fix" ? "The correction is signed. The biller is told." : `The operative note is signed. The biller is told.${toBook(x, s) ? " The front desk books the visits afterwards." : ""}`); }} />;
  return <div className="opbody">
    {err && <p className="bad" role="alert">{err}</p>}
    {planned && <>
      <Line name="Day and place" says={s.planned_on ? <>{dayName(s.planned_on)}{s.place ? `, ${s.place}` : ", no place yet"}</> : s.wanted_by ? `no day yet, wanted by ${dateWords(s.wanted_by)}` : "no day yet"} {...(role() !== "biller" && !tech ? { word: "Change", open: form === "day", flip: () => show("day") } : {})}>
        <form onSubmit={(e) => { e.preventDefault(); void send("change", { ...(day !== (s.planned_on ?? "") ? { planned_on: day || null } : {}), ...(place.trim() !== (s.place ?? "") ? { place: place.trim() || null } : {}) }, day ? `The ${s.called} is on ${dayName(day)}.` : `The ${s.called} has no day now.`); }}>
          <div className="fields"><label>Day of the operation<input type="date" value={day} onChange={(e) => setDay(e.target.value)} disabled={busy} /></label>
            <label>Where<input list="places" value={place} maxLength={120} onChange={(e) => setPlace(e.target.value)} disabled={busy} /></label><datalist id="places">{d.places.map((x) => <option key={x} value={x} />)}</datalist></div>
          <button className={s.planned_on ? "" : "primary"} disabled={busy || !typed}>{busy ? "Saving..." : "Save the day"}</button></form></Line>
      {s.before.length > 0 && <div className="part" data-testid="before"><b className="lead">Before the operation</b><dl className="before">{s.before.map((b, i) => <Fragment key={i}><dt>{b.what}</dt><dd className={b.level === "stop" ? "bad" : b.level === "look" ? "look" : ""}>{b.text}
        {b.go === "lens" && <> <a className="word" href={link(`/lens?id=${d.patient.patient_id}${b.what === "Lens" && b.level === "" && s.planned_on === d.today ? "&check=1" : ""}`)}>{b.what === "Lens" && b.level === "" ? s.planned_on === d.today ? "Compare the lens box" : "Open" : doctor ? "Open the lens plan" : "Open"}</a></>}
        {b.go === "mine" && doctor && <> <Word act={{ label: "It is this patient’s", off: busy, run: () => send("change", { mine: true }, "Noted. Look at the day and the lens again.") }} /></>}</dd></Fragment>)}</dl>
        <p className="muted small">Taken from the chart. It does not say that anything else is fine.</p></div>}
      {s.consent && <Line name="Consent form" says={s.consent.state === "signed" ? <><a href={link(`/consent?id=${s.consent.id}`)}>signed {dateWords(s.consent.on!)}</a>{s.consent.note && ` ${s.consent.note}`}</>
        : <><span className="look">not signed{s.consent.note ? "." : ""}</span>{s.consent.note && ` ${s.consent.note}`} <a className="word" href={link(`/patient?id=${d.patient.patient_id}`)}>Have it signed from the chart</a></>} />}
      <Line name="Surgeon" says={<>{s.surgeon_name}{s.surgeon_gone && <span className="bad"> can no longer sign</span>}{s.anesthesia && `, ${ANESTHESIA.find(([k]) => k === s.anesthesia)![1].toLowerCase()} anesthesia`}{s.anesthetist && d.surgeons && `, given by ${d.surgeons.find((x) => x.user_id === s.anesthetist)?.full_name ?? "a physician who has left"}`}</>} {...(doctor ? { word: "Change", open: form === "more", flip: () => show("more") } : {})}>
        <form onSubmit={(e) => { e.preventDefault(); void send("change", { ...(by !== s.surgeon ? { surgeon: by } : {}), ...(an !== s.anesthesia ? { anesthesia: an } : {}), ...(gives !== (s.anesthetist ?? "") ? { anesthetist: gives || null } : {}), ...(visits !== s.after_days.join(", ") ? { after_days: days } : {}) }, "Saved."); }}>
          <div className="fields"><label>Surgeon<select value={by} onChange={(e) => setBy(e.target.value)} disabled={busy}>{!(d.surgeons ?? []).some((x) => x.user_id === by) && <option value={by}>{s.surgeon_name}</option>}{(d.surgeons ?? []).map((x) => <option key={x.user_id} value={x.user_id}>{x.full_name}</option>)}</select></label>
            <label>Visits afterwards, in days after the operation<input value={visits} onChange={(e) => setVisits(e.target.value)} disabled={busy} inputMode="numeric" /></label>
            {d.surgery_center && <label>Who gives the anesthesia<select value={gives} onChange={(e) => setGives(e.target.value)} disabled={busy}><option value="">The surgeon</option>{(d.surgeons ?? []).filter((x) => x.user_id !== by).map((x) => <option key={x.user_id} value={x.user_id}>{x.full_name}</option>)}</select></label>}</div>
          <div className="trayrow"><Tray label="Anesthesia" of={ANESTHESIA} is={an as any} set={setAn} off={busy} /></div>
          {!daysOk && <p className="warn">Write up to six whole numbers, for example 1, 7, 30.</p>}
          <button disabled={busy || !typed || !daysOk}>{busy ? "Saving..." : "Save"}</button></form></Line></>}
    {s.status === "off" && <p>Called off: {s.off_reason}</p>}
    {s.center && <div className="part" data-testid="center-line"><div className="line"><span className="what"><b>Day of surgery</b><span>{s.center.words || <span className="muted">not begun</span>}</span></span><a className="word" href={link(`/surgery/day?id=${d.patient.patient_id}&op=${s.surgery_id}`)}>{s.center.home || !s.center.next ? "Open" : "Go on"}</a></div>{s.center.stops.map((x) => <p key={x} className="bad">{x}</p>)}</div>}
    {n && <div className="part" data-testid="op-note">{n.version > 1 && n.reason && <p><b>Corrected {dateWords(n.signed_at)}:</b> {n.reason}</p>}
      <dl className="opnote">{n.lines.map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd className={k === "Complications" && v !== "none" ? "look" : ""}>{v}</dd></Fragment>)}</dl>
      <p className="muted small">Signed {dateWords(n.signed_at)}, {clock(n.signed_at)}, {n.by}</p></div>}
    {(s.status !== "off" || s.visits.length > 0) && <div className="part"><b className="lead">Visits afterwards</b>
      {s.visits.length ? <ul className="after" data-testid="visits-after">{s.visits.map((v) => <li key={v.recall_id}><b>{v.name}</b> <span>{v.seen_on ? <span className="ok">seen {dateWords(v.seen_on)}</span> : v.starts_at ? <>{dayName(v.booked!)}, {clock(v.starts_at)}</> : v.status === "done" ? <span className="ok">done</span> : <>about {dayName(v.due_on)}, <span className={v.due_on < d.today ? "bad" : "muted"}>not booked</span></>}</span></li>)}</ul>
        : <p className="muted">{s.status === "planned" && !s.planned_on && s.after_days.length ? `They come onto the front desk's list with the day of the operation: after ${s.after_days.join(", ")} days.` : "None."}</p>}</div>}
    {s.earlier.length > 0 && <details className="part"><summary>Earlier versions of the note ({s.earlier.length})</summary>{s.earlier.map((x) => <div key={x.op_note_id} className="old"><p><b>{x.withdrawn ? "Taken back" : x.version === 1 ? "As signed" : "Corrected"} {dateWords(x.signed_at)}, {x.by}</b>{x.reason && `: ${x.reason}`}</p>
      {!x.withdrawn && <dl className="opnote">{x.lines.map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>)}</dl>}</div>)}</details>}
    {(form === "off" || form === "back") && <form className="part" onSubmit={(e) => { e.preventDefault(); void send(form === "off" ? "off" : "take-back", { reason: why }, form === "off" ? `The ${s.called} is called off.` : "The note is taken back. It stays on file as taken back."); }}>
      <label>{form === "off" ? "Why is it called off?" : "Why is the note taken back? For example the wrong patient, eye or day."}<input value={why} maxLength={300} autoFocus onChange={(e) => setWhy(e.target.value)} disabled={busy} /></label>
      <div className="acts2"><button disabled={busy || why.trim().length < 3}>{busy ? "Saving..." : form === "off" ? "Call it off" : "Take the note back"}</button><Word act={{ label: "Cancel", run: () => show(form), off: busy }} /></div></form>}
    {form !== "off" && form !== "back" && <div className="acts2">
      {write && <button className="primary" onClick={() => show("note")} disabled={busy}>Write the operative note</button>}
      {planned && doctor && !mine && <span className="muted small">{s.surgeon_name} writes the operative note. If you operate, change the surgeon.</span>}
      {n && role() !== "biller" && <Word act={{ label: "Print", run: () => print(n) }} />}
      {n && mine && <><Word act={{ label: "Correct the note", run: () => show("fix") }} /><Word act={{ label: "Take it back", run: () => show("back") }} /></>}
      {planned && role() !== "biller" && !tech && <Word act={{ label: "Call it off", run: () => show("off"), off: busy }} />}</div>}
  </div>;
}

function AllPlanned() {
  const [d, setD] = useState<OpenSurgeries | null>(null), [lost, setLost] = useState("");
  const load = () => api("/surgeries/open").then((x) => { setD(x); setLost(""); }, (x) => setLost(errText(x)));
  useEffect(() => { void load(); }, []);
  const again = <TryAgain what="The planned operations could not be loaded." err={lost} again={load} />;
  if (!d) return <Shell crumb={<b>Surgery</b>}>{!lost && <Loading />}{again}</Shell>;
  const groups = new Map<string, OpenSurgeries["rows"]>(); for (const s of d.rows) { const k = s.planned_on ?? ""; groups.set(k, [...(groups.get(k) ?? []), s]); }
  const keys = [...groups.keys()].sort((a, b) => (a || "9").localeCompare(b || "9"));      // without a day: at the end
  return <Shell crumb={<b>Surgery</b>}><div className="surg calm"><div className="ph"><div><h1>Planned operations</h1><p className="muted">{d.rows.length || "None"}{d.rows.length > 0 && " planned"}</p></div></div>{again}
    {keys.map((k) => <section key={k} className="box op day" data-testid="surgery-day"><h2>{k ? <>{dayName(k)} <span className={k < d.today ? "bad" : "muted"}>{away(d.today, k)}{k < d.today && ", no operative note"}</span></> : <>No day yet</>}</h2>
      {groups.get(k)!.map((s) => <div key={s.surgery_id} className="oprow"><a href={link(`/surgery?id=${s.patient_id}&op=${s.surgery_id}`)}>{s.last_name}, {s.first_name}</a>
        <span>{s.name}, <Eye eye={s.eye} /></span><span className="muted">{[s.surgeon_name, s.place, s.lens?.state === "stands" && lensWords(s.lens)].filter(Boolean).join(" · ")}{s.lens && s.lens.state !== "stands" && <span className="warn"> · {lensWords(s.lens)}</span>}</span></div>)}</section>)}
  </div></Shell>;
}
