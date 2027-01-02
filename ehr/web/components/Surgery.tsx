"use client";
// Operations of a patient (backend/app/surgery.py): `SurgeryLine` is the one line on the chart and the visit, the rest stands on a page of its own (app/surgery/page.tsx).
import { useEffect, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { away, dayName, daysFrom } from "@/lib/surgery";
import { dateWords } from "@/lib/time";
import { TryAgain } from "@/components/TryAgain";
import { LensLine, SIDE, type LensEye } from "@/components/LensPlan";

export type Before = { what: string; text: string; level: "" | "look" | "stop"; go: "lens" | "mine" | null };
export type VisitAfter = { recall_id: string; name: string; due_on: string; status: string; starts_at: string | null; booked: string | null; seen_on: string | null };
export type Implant = { model: string; power: number; cylinder?: number | null; axis?: number | null; serial?: string | null };
export type NoteContent = { day: string; place: string | null; assistant: string | null; diagnosis: string; diagnosis_after: string | null; anesthesia: string; implant: Implant | null; no_implant: boolean; description: string; no_complications: boolean; complications: string | null; blood_loss: string | null; specimens: string | null; after: string | null; surgeon: string };
export type OpNote = { op_note_id: string; version: number; content: NoteContent; lines: [string, string][]; reason: string | null; withdrawn: boolean; signed_at: string; by: string };
export type Operation = { surgery_id: string; encounter_id: string | null; eye: LensEye; kind: string; name: string; called: string; has_lens: boolean; wanted_by: string | null; planned_on: string | null; place: string | null; anesthesia: string | null; anesthetist?: string | null; surgeon: string; surgeon_name: string; surgeon_gone: boolean;
  after_days: number[]; status: "planned" | "done" | "off"; off_reason: string | null; rev: number; day: string | null; before: Before[]; visits: VisitAfter[]; note: OpNote | null; earlier: OpNote[]; consent?: { state: string; on: string | null; id: string | null; note: string } | null;
  /** its day in the clinic's own surgery center (app/surgery/day); null: none, or not yet */ center?: { next: string | null; waits: string | null; arrived: string | null; home: string | null; anesthesia: string | null; stops: string[]; words: string } | null };
export type Surgeries = { patient: any; today: string; operations: Operation[]; places: string[]; kinds?: { kind: string; name: string }[]; surgeons?: { user_id: string; full_name: string }[]; surgery_center?: boolean; texts?: string[];
  facts?: { lens: Record<LensEye, { state: string; label?: string; aim?: string; model?: string; power?: number; cylinder?: number | null; axis?: number | null; check?: { result: string; on: string; label: string; model: string; power: number; cylinder: number | null } | null }>; problems: { description: string; eye: string | null }[] } | null };

export const Eye = ({ eye }: { eye: LensEye }) => <span className={"eye " + eye.toLowerCase()}>{SIDE[eye]}</span>;
/** How long an operation stays in sight on the chart and the visit: longer than the usual 90 days in which everything about the eye belongs to it. Ours. */
const RECENT = 120;
const said = (s: Operation, label: string) => s.note?.lines.find(([k]) => k === label)?.[1];

/** What is planned, and what was done lately: "Day 1 after cataract surgery, left eye". Nothing for everybody else. `lens`: the cataract lens plan stands below it, unless the operation says the lens itself. */
export function SurgeryLine({ pid, lens }: { pid: string; lens?: boolean }) {
  const [d, setD] = useState<Surgeries | null>(null), [lost, setLost] = useState("");
  const load = () => api(`/patients/${pid}/surgeries`).then((x) => { setD(x); setLost(""); }, (x) => setLost(errText(x)));
  useEffect(() => { void load(); }, [pid]);
  const rows = (d?.operations ?? []).filter((s) => s.status === "planned" || s.status === "done" && s.day && daysFrom(s.day, d!.today) <= RECENT);
  const told = rows.filter((s) => s.has_lens).map((s) => s.eye);
  return <>
    <TryAgain what="The operations could not be loaded." err={lost} again={load} />
    {rows.length > 0 && <section className="line" data-testid="surgery-line"><h3>Surgery</h3>
      {rows.map((s) => { const n = s.day ? daysFrom(s.day, d!.today) : 0, trouble = said(s, "Complications"), stops = s.before.filter((b) => b.level === "stop");
        return <div key={s.surgery_id} className="item" data-status={s.status}>
          {s.status === "done" ? <><b>{n === 0 ? "Today" : n === 1 ? "Day 1" : n < 14 ? `Day ${n}` : `${Math.floor(n / 7)} weeks`}</b>{n === 0 ? ": " : " after "}{s.name.toLowerCase()}, <Eye eye={s.eye} /> <span className="muted">({dateWords(s.day!)}{said(s, "Lens") && `, ${said(s, "Lens")}`})</span>
              {trouble && trouble !== "none" && <div className="warn">Complications: {trouble}</div>}</>
            : <>{s.name}, <Eye eye={s.eye} />: {s.planned_on ? <><b>{dayName(s.planned_on)}</b> <span className={s.planned_on < d!.today ? "bad" : "muted"}>({away(d!.today, s.planned_on)}{s.planned_on < d!.today && ", no operative note"})</span></> : <b>no day yet</b>}{s.place && ` · ${s.place}`}
              {s.before.filter((b) => b.what === "Lens" && b.level === "").map((b) => <span key={b.text}> · lens {b.text}</span>)}
              {s.before.filter((b) => b.what === "Lens" && b.level === "look").map((b) => <div key={b.text} className="warn">Lens: {b.text}</div>)}
              {stops.map((b) => <div key={b.text} className="bad">{b.text}</div>)}</>}</div>; })}
      <div style={{ marginTop: 6 }}><a className="btn mini" href={link(`/surgery?id=${pid}`)}>Open surgery</a></div></section>}
    {lens && (d || lost) && <LensLine pid={pid} offer={!told.length} skip={told} />}</>;
}
