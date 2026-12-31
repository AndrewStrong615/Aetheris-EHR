"use client";
// Patients who are booked at a time when the clinic is closed or their doctor away, because that was entered after they were booked (GET
// /appointments/to-move). Nobody else would notice before they stand at a locked door. Off the list once moved, cancelled, or kept on purpose.
import { useEffect, useState } from "react";
import { api, errText } from "@/lib/api";
import { clock } from "@/lib/time";
import { dayWords } from "@/components/BookingTime";
import { Msg } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";
import { nameOf, type Item, type Source } from "./Rows";

/** again: the day was read again, and so is this. busy: a booking form is open. */
export function useToMove(on: boolean, { again, busy, onMove }: { again: unknown; busy: boolean; onMove: (a: any) => void }): Source {
  const [rows, setRows] = useState<any[] | null>(null);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [failed, setFailed] = useState("");
  const load = (background: boolean) => api<any[]>("/appointments/to-move", { background }).then((r) => { setRows(r); setFailed(""); }).catch((x) => setFailed(errText(x)));   // tried again with the next refresh of the day
  useEffect(() => { if (on) void load(true); }, [again]);
  const keep = async (a: any) => {
    if (!confirm(`Does ${a.first_name} ${a.last_name} come on ${dayWords(a.starts_at)} at ${clock(a.starts_at)} all the same? ${a.why} The appointment stays as it is and leaves this list.`)) return;
    setSaving(true); setMsg(null);
    try { await api(`/appointments/${a.appointment_id}/keep`, { body: { starts_at: a.starts_at, provider_id: a.provider_id, keys: a.why_keys } }); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    await load(false);
    setSaving(false);
  };
  return {
    items: (rows ?? []).map((a): Item => ({
      key: `move ${a.appointment_id}`, pid: a.patient_id, p: a, testid: "to-move", group: "away", rank: 0, at: a.starts_at, what: "booked when nobody can see them",
      line: <><span className="what">Booked {dayWords(a.starts_at)} {clock(a.starts_at)}{a.reason ? `, ${a.reason}` : ""}: call and move</span><span className="sub2"><span className="warn">{a.why}</span> · {a.phone ?? "no phone on file"}</span></>,
      act: { label: "Move", aria: `Move ${nameOf(a)}`, off: busy || saving, run: () => onMove(a) }, menu: [{ label: "Keep this time", off: busy || saving, run: () => keep(a) }] })),
    busy: false, ready: !on || rows !== null || !!failed, lost: !!failed, head: on && <><Msg m={msg} /><TryAgain what="Could not check whether patients are booked on closed days." err={rows?.length ? "" : failed} again={() => load(false)} /></> };
}
