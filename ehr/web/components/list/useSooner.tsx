"use client";
// The waiting list (backend/app/waiting.py, lib/waiting.ts): somebody cancelled or moved, and a patient who would like to come sooner gets that time offered. The front desk sees one row,
// calls, and gives it with one press. Nothing moves by itself and nobody is messaged. Who waits is said on their booking, and all of them stand in one folded line under the week.
import { useEffect, useState } from "react";
import { api, errText } from "@/lib/api";
import { clock } from "@/lib/time";
import { offer, type Free, type Waits } from "@/lib/waiting";
import { aboutOf } from "@/lib/visitTypes";
import { alsoThen, dayWords } from "@/components/BookingTime";
import { TryAgain } from "@/components/TryAgain";
import { nameOf, type Item, type Source, Say, Word } from "./Rows";

/** again: the day was read again, and so is this. onGiven: a booking was moved, the day is read again. */
export function useSooner(on: boolean, { again, busy, onGiven }: { again: unknown; busy: boolean; onGiven: () => void }): Source & { fold: React.ReactNode } {
  const [got, setGot] = useState<{ free: Free[]; waiting: Waits[] } | null>(null), [saving, setSaving] = useState(false), [msg, setMsg] = useState<{ text: string; cls: string } | null>(null), [failed, setFailed] = useState("");
  const load = (background: boolean) => api("/waiting", { background }).then((r: any) => { setGot(r); setFailed(""); }).catch((x) => setFailed(errText(x)));
  useEffect(() => { if (on && !saving) void load(true); }, [again, on]);
  const act = async (path: string, body: any, said: (r: any) => string) => {
    setSaving(true); setMsg(null);
    try { const r: any = await api(path, { body }); setMsg({ text: said(r) + alsoThen(r), cls: r?.also_then?.length || r?.unusual ? "warn" : "ok" }); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    await load(false); setSaving(false); onGiven();
  };
  const when = (x: { starts_at: string }) => `${dayWords(x.starts_at)}, ${clock(x.starts_at)}`, one = (w: Waits) => ({ appointment_id: w.appointment_id, starts_at: w.starts_at }), stop = (w: Waits) => act(`/appointments/${w.appointment_id}/sooner`, { sooner: null }, () => `${w.first_name} ${w.last_name} does not wait any more. The booking of ${when(w)} stays.`);
  const all = got?.waiting ?? [], off = busy || saving;
  return {
    items: offer(got?.free ?? [], all).map(({ f, w }): Item => ({
      key: `sooner ${w.appointment_id} ${f.freed_id}`, pid: w.patient_id, p: w as any, testid: "sooner-offer", group: "away", rank: 1, at: f.starts_at, what: `could come sooner, ${when(f)}`,
      line: <><span className="what">{when(f)} with {f.provider} is free again{f.office && ` at ${f.office}`}: offer it</span><span className="sub2">Booked {when(w)}, {aboutOf(w)}{w.late && <span className="warn"> · later than the doctor wanted</span>} · wants to come sooner{w.sooner_note && `: “${w.sooner_note}”`} · {w.phone ?? "no phone on file"}</span></>,
      act: { label: "Give this time", aria: `Give ${nameOf(w as any)} ${when(f)}`, off, run: () => { if (confirm(`Did ${w.first_name} ${w.last_name} say yes to ${when(f)}? The booking of ${when(w)} then moves there.`)) return act(`/freed-times/${f.freed_id}/give`, one(w), () => `${w.first_name} ${w.last_name} now comes ${when(f)}.`); } },
      menu: [{ label: "Did not want it", aria: `${nameOf(w as any)} did not want ${when(f)}`, off, run: () => act(`/freed-times/${f.freed_id}/no`, one(w), () => `${w.first_name} ${w.last_name} keeps ${when(w)} and is asked again when another time opens.`) }, { label: "Stop asking", aria: `Stop asking ${nameOf(w as any)}`, off, run: () => stop(w) }] })),
    busy: false, ready: !on || got !== null || !!failed, lost: !!failed, head: on && <><Say m={msg} /><TryAgain what="Could not check who waits for an earlier time." err={failed} again={() => load(false)} /></>,
    fold: on && all.length > 0 && <details className="card waits" data-testid="waiting"><summary>{all.length === 1 ? "1 patient would like to come sooner" : `${all.length} patients would like to come sooner`}</summary>
      {all.map((w) => <div key={w.appointment_id} className="row"><span className="w"><b>{nameOf(w as any)}</b> · booked {when(w)}, {aboutOf(w)}{w.sooner_note && ` · “${w.sooner_note}”`}{w.late && <span className="warn"> · later than the doctor wanted</span>}{w.not_before && ` · not before ${dayWords(`${w.not_before}T12:00`)}`}</span>
        <Word act={{ label: "Stop asking", aria: `Stop asking ${nameOf(w as any)}`, off, run: () => stop(w) }} /></div>)}</details> };
}
