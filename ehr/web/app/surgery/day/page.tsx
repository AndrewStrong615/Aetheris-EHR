"use client";
// The day of ONE operation in the clinic's own surgery center, /surgery/day?id=<patient>&op=<operation>: arrival, anesthesia, time-out, in the room, going home (backend/app/surgery_day.py has the rules).
// Five lines, one of them open: the step that comes now, with the one black button of the page. What speaks against the operation stands on top until it is settled.
// At the arrival and at the time-out the birthday and the eye are typed from the wristband and the mark: as long as that form is open, the page does not show them.
import { Fragment, useEffect, useRef, useState } from "react";
import { api, errText, link, qs, role } from "@/lib/api";
import { chartChanged, usePatientHere } from "@/lib/assistant/here";
import { born } from "@/lib/people";
import { useUnsaved } from "@/lib/unsaved";
import { dayName, type DayEntry, type DayStep, type SurgeryDay } from "@/lib/surgery";
import { clock, dateWords } from "@/lib/time";
import { Loading, Shell } from "@/components/Shell";
import { Arrow, onRow, Word } from "@/components/list/Rows";
import { TryAgain } from "@/components/TryAgain";
import { ChartLists } from "@/components/ChartLists";
import { longDay, Sheet, usePaper } from "@/components/Paper";
import { Eye } from "@/components/Surgery";
import { ArrivalForm, AnesthesiaForm, HomeForm, InRoom, Lines, ReleaseForm, TimeOutForm, type Write } from "@/components/SurgeryDay";
import "../surgery.css";

const PARTS: Record<DayStep["key"], string[]> = { arrival: ["arrival"], anesthesia: ["anesthesia"], timeout: ["timeout"], room: ["moment", "vitals", "drug"], home: ["release", "home"] };

export default function DayPage() {
  const [d, setD] = useState<SurgeryDay | null>(null), [lost, setLost] = useState(""), [open, setOpen] = useState<DayStep["key"] | null>(null), [fix, setFix] = useState<DayEntry | null>(null), [anew, setAnew] = useState(false), [lists, setLists] = useState<any>(null), [msg, setMsg] = useState(""), [err, setErr] = useState(""), [news, setNews] = useState("");
  const op = useRef(""), pid = useRef(""), got = useRef(0), { ask } = useUnsaved(), { print, paper } = usePaper(), doctor = role() === "provider";
  usePatientHere(d?.patient);
  const take = (x: SurgeryDay) => { got.current = Date.now(); setD(x); setLost(""); };
  const begin = (x: SurgeryDay) => { setFix(null); setAnew(false); setOpen(x.steps.find((s) => s.state === "next")?.key ?? null); };
  const load = (first = false) => api<SurgeryDay>(`/surgeries/${op.current}/day`).then((x) => { take(x); if (first) begin(x); }, (x) => setLost(errText(x)));
  useEffect(() => { op.current = qs("op") ?? ""; pid.current = qs("id") ?? ""; void load(true); }, []);
  const again = <TryAgain what={d ? "What stands below may be out of date." : "The day of this operation could not be loaded."} err={lost} again={() => load(!d)} />, title = <b>Day of surgery</b>;
  if (!d) return <Shell crumb={title}>{!lost && <Loading />}{again}</Shell>;
  const o = d.operation, p = d.patient, name = `${p.first_name} ${p.last_name}`, off = o.status === "off";
  // why nothing can be written here; null = it can
  const shut = !d.on ? "The surgery center is switched off in Settings." : !o.planned_on ? "This operation has no day yet." : o.planned_on > d.today ? `This operation is planned for ${dayName(o.planned_on)}. Its record begins on that day.`
    : !d.charts_ok ? "Two charts were joined or separated after this was planned. The surgeon has to say first whose operation it is." : null;
  // the birthday and the eye are typed blind while one of these two is being written, the time-out also when it is corrected
  const blind = !shut && !off && (fix ? fix.part === "timeout" : open === "arrival" && anew || (open === "arrival" || open === "timeout") && d.steps.find((s) => s.key === open)!.state !== "done");
  /** Saves one entry. Lines to read come back as an answer, everything else that is refused as an error. */
  const write: Write = async (body, said) => { setMsg(""); setErr(""); setNews("");
    const x = await api<SurgeryDay>(`/surgeries/${o.surgery_id}/day`, { body: { rev: o.rev, ...body } });
    take(x); setMsg(said); chartChanged(p.patient_id); begin(x); if (PARTS.room.includes(body.part)) setOpen("room"); };      // in the room one thing follows the other
  const changed = async (x: any) => { if (x?.detail?.code !== "changed") return false; setNews(errText(x)); await load(); return true; };      // what is typed stays; said by the page, because the form may be gone once the page is read again
  const back = async (e: DayEntry, reason: string) => { const x = await api<SurgeryDay>(`/surgeries/${o.surgery_id}/day/take-back`, { body: { rev: o.rev, entry_id: e.entry_id, reason } }); take(x); begin(x); setMsg("Taken back. It stays on file as taken back."); chartChanged(p.patient_id); };
  const flip = (k: DayStep["key"]) => { if (ask()) { setFix(null); setAnew(false); setMsg(""); setNews(""); setOpen(open === k ? null : k); } };
  const of = (k: DayStep["key"]) => d.entries.filter((e) => PARTS[k].includes(e.part)), entry = (part: string) => d.entries.find((e) => e.part === part) ?? null;
  /** The time on the clinic's clock now; null once the day is over: then it has to be typed. */
  const now = () => { if (o.planned_on !== d.today) return null; const m = Number(d.clock.slice(0, 2)) * 60 + Number(d.clock.slice(3)) + Math.floor((Date.now() - got.current) / 6e4); return m > 1439 ? null : `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`; };
  const all = { d, write, changed, now };
  const lens = d.lens && <>{d.lens.state === "stands" ? <>{d.lens.label}, target {d.lens.aim}</> : <span className="look">{d.lens.state === "none" ? "no lens planned" : "the lens plan does not count any more"}</span>}
    {d.lens.check?.today && <span className={d.lens.check.result === "same" ? "ok" : d.lens.check.result === "stop" ? "bad" : "look"}> {d.lens.check.result === "same" ? "box compared: the same" : d.lens.check.result === "backup" ? "box compared: the backup lens" : "box compared: NOT the planned lens"}</span>}</>;
  const body = (s: DayStep) => {
    if (fix && PARTS[s.key].includes(fix.part)) { const how = { ...all, was: fix, close: () => { if (ask()) setFix(null); } };
      return fix.part === "arrival" ? <ArrivalForm {...how} /> : fix.part === "anesthesia" ? <AnesthesiaForm {...how} /> : fix.part === "timeout" ? <TimeOutForm {...how} /> : fix.part === "release" ? <ReleaseForm {...how} /> : fix.part === "home" ? <HomeForm {...how} /> : <InRoom {...how} />; }
    const mine = of(s.key), may = !shut && (!off || s.key === "home" || s.key === "room");
    return <>{mine.length > 0 && !(anew && s.key === "arrival") && <Lines entries={mine} can={!shut} fix={(e) => ask() && setFix(e)} back={back} />}
      {may && (s.key === "arrival" ? entry("arrival") && !anew ? d.again && <Word act={{ label: "The patient is here again", run: () => setAnew(true) }} /> : <ArrivalForm {...all} /> : s.key === "anesthesia" ? !entry("anesthesia") && (doctor ? <AnesthesiaForm {...all} /> : <p className="muted">{o.anesthetist_name ?? "A physician"} writes this.</p>)
        : s.key === "timeout" ? !entry("timeout") && <TimeOutForm {...all} /> : s.key === "room" ? <InRoom {...all} /> : <>
          {!d.released && !entry("home") && d.kind !== "topical" && !off && (doctor ? <ReleaseForm {...all} /> : <p className="muted">{o.anesthetist_name ?? "A physician"} writes first that the patient may go home.</p>)}
          {!entry("home") && !(doctor && !d.released && d.kind !== "topical" && !off) && <HomeForm {...all} />}</>)}</>;
  };
  return <Shell crumb={<><a href={link(`/patient?id=${p.patient_id}`)}>{p.last_name}, {p.first_name}</a><span aria-hidden="true">›</span><a href={link(`/surgery?id=${p.patient_id}&op=${o.surgery_id}`)}>Surgery</a><span aria-hidden="true">›</span>{title}</>}>
    <div className="surg calm surgday" data-testid="surgery-day-page" data-blind={blind || undefined}>
      <div className="ph"><div><h1>{name}</h1><p className="muted" data-testid="whose">{blind ? "Birthday and eye: look at the wristband and at the mark." : <>born {born(p.dob)} · {o.name}, <Eye eye={o.eye} /> · {[o.planned_on && o.planned_on !== d.today && dayName(o.planned_on), o.surgeon_name, o.place].filter(Boolean).join(" · ")}</>}</p></div></div>
      <div className="known" data-testid="known"><b>Allergies</b> {d.allergies.map((a, i) => <span key={i} className="chip bad">{a.substance}{a.reaction && `: ${a.reaction}`}</span>)}{d.said_allergies.map((a) => <span key={a} className="chip bad">{a} (said, not on the list yet)</span>)}
        {!d.allergies.length && !d.said_allergies.length && <span className={d.no_allergies ? "" : "look"}>{d.no_allergies ? "none known" : "none written down, nobody asked"}</span>}
        {!shut && <Word act={{ label: lists ? "Close the lists" : d.asked ? "Open the lists" : "Go through them with the patient", open: !!lists, run: async () => { if (lists) { setLists(null); return; } setErr(""); try { setLists(await api(`/patients/${p.patient_id}`)); } catch (x) { setErr(errText(x)); } } }} />}</div>
      {lists?.allergies && <div className="box"><ChartLists calm pid={p.patient_id} lists={lists} canStop={!lists.sections} onChange={() => { void api(`/patients/${p.patient_id}`).then(setLists, (x) => setErr(errText(x))); void load(); }} /></div>}
      {msg && <p className="ok" role="status" data-testid="day-said">{msg}</p>}{err && <p className="bad" role="alert">{err}</p>}{again}
      {off && <p className="bad"><b>Called off:</b> {o.off_reason}</p>}{shut && <p className="warn" data-testid="day-shut">{shut}</p>}
      {!blind && !shut && d.watch.length > 0 && <ul className="watch" data-testid="watch">{d.watch.map((w) => <li key={w.what + w.text} className={w.level === "stop" ? "bad" : "look"}><b>{w.what}</b> <span>{w.text}</span></li>)}</ul>}
      <div className="box op">
        {d.steps.map((s) => { const on = open === s.key, can = !shut || of(s.key).length > 0;
          return <section key={s.key} className={"part step " + s.state} data-testid={`step-${s.key}`} data-state={s.state}>
            <div className={"line" + (can ? " goes" : "")} onClick={can ? onRow(() => flip(s.key)) : undefined}><span className="what"><b>{s.name}</b><span className={s.state === "open" ? "look" : s.state === "done" ? "" : "muted"}>{blind && s.state === "done" ? "written" : s.line ?? (s.state === "open" ? "not written" : s.state === "next" ? "now" : s.state === "skip" ? "not needed" : "")}</span></span>
              {can && <Arrow open={on} of={s.name} flip={() => flip(s.key)} />}</div>
            {on && can && <div className="stepbody">{body(s)}{news && <p className="bad" role="alert">{news}</p>}</div>}</section>; })}
        {lens && !blind && <div className="part"><div className="line"><span className="what"><b>Lens</b><span>{lens}</span></span>{!shut && !off && <a className="word" href={link(`/lens?id=${p.patient_id}&check=1&op=${o.surgery_id}`)}>Compare the box</a>}</div></div>}
        <div className="part"><div className="line"><span className="what"><b>Operative note</b><span className={o.status === "done" ? "" : "muted"}>{o.status === "done" ? "signed" : `${o.surgeon_name} writes it`}</span></span><a className="word" href={link(`/surgery?id=${p.patient_id}&op=${o.surgery_id}`)}>Open</a></div></div>
      </div>
      {d.past.length > 0 && !blind && <details className="old-entries"><summary>Corrected, taken back or of another day ({d.past.length})</summary>{d.past.map((e) => <div key={e.entry_id} className="old"><p><b>{e.gone ? "Taken back" : e.why ? "Corrected" : `Of ${dateWords(e.day)}`}</b>{e.why && `: ${e.why}`}</p><dl>{e.lines.map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>)}</dl><p className="muted small">{e.by}, {dateWords(e.recorded_at)}, {clock(e.recorded_at)}</p></div>)}</details>}
      <div className="foot acts2">{d.entries.length > 0 && !blind && <Word act={{ label: "Print the record", run: () => print(<DayPaper d={d} />) }} />}<span className="muted small">It lists what was written here. It does not say that anything else is fine.</span></div>
    </div>{paper}</Shell>;
}

/** The record of the day on paper, with who wrote what. */
function DayPaper({ d }: { d: SurgeryDay }) {
  const p = d.patient, o = d.operation, who = `${p.first_name} ${p.last_name}, born ${born(p.dob)}`;
  return <Sheet data-testid="day-paper" what="Day of surgery" who={who}><h1>Day of surgery</h1><p>Patient: <b>{who}</b></p><p>{o.name}, {o.eye === "OD" ? "right eye" : "left eye"}, {longDay(o.planned_on!)}. {[o.surgeon_name, o.place].filter(Boolean).join(", ")}</p>
    <p>Allergies: {[...d.allergies.map((a) => a.substance), ...d.said_allergies.map((a) => `${a} (said, not on the list yet)`)].join(", ") || (d.no_allergies ? "none known" : "none written down, nobody asked")}</p>
    {o.status === "off" && <p><b>This operation was called off: {o.off_reason}</b></p>}{d.watch.length > 0 && <><h2>Open when this was printed</h2><ul>{d.watch.map((w) => <li key={w.what + w.text}>{w.what}: {w.text}</li>)}</ul></>}
    <table className="plain"><tbody>{d.entries.flatMap((e) => e.lines.map(([k, v], i) => <tr key={e.entry_id + k}><th>{k}</th><td>{v}{i === e.lines.length - 1 && <small> ({e.by}{e.reason && `; corrected: ${e.reason}`}{e.late && `; written on ${dateWords(e.late)}`})</small>}</td></tr>))}</tbody></table></Sheet>;
}
