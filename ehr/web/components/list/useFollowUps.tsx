"use client";
// The front desk's follow-ups as entries of the patient list: every return visit a signed plan asked for, and every missed or cancelled appointment, until it is booked, or closed
// with a reason; and past appointments of which nobody said what happened. The server decides what is on it (GET /recalls, GET /appointments?unresolved=true).
import { useEffect, useRef, useState } from "react";
import { api, errText } from "@/lib/api";
import { clock, dateWords } from "@/lib/time";
import { days } from "@/lib/hours";
import { alsoThen, BookingTime, canBook, slotBody, ymd, type Doctor, type Slot } from "@/components/BookingTime";
import { TryAgain } from "@/components/TryAgain";
import { useLists } from "@/lib/useLists";
import { nameOf as name, type Item, type Source, Say } from "./Rows";

const when = (s: string) => `${new Date(s).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" })} ${clock(s)}`;
const LAST: Record<string, string> = { "no-show": "Missed", cancelled: "Cancelled", "checked-in": "Seen, follow-up left open,", left: "Left without being seen" };

export const TOLD = " It is later than the doctor asked, so the physicians were told.";
const LABEL: Record<string, string> = { "no-show": "No-show", cancelled: "Cancelled", left: "Left without being seen" };

export function useFollowUps(on: boolean): Source & { load: () => unknown; /** its booking form opens as soon as it is on the list */ book: (recall_id: string) => unknown } {
  const [rows, setRows] = useState<any[] | null>(null);
  const [past, setPast] = useState<any[]>([]);
  const [providers, setProviders] = useState<Doctor[]>([]);
  const [open, setOpen] = useState<Slot & { id: string; who: string; how: "book" | "close"; reason: string; n: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const form = useRef({ open, busy }); form.current = { open, busy };
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState(""), [noDoctors, setNoDoctors] = useState("");   // why the lists, or the doctors, could not be loaded
  // the menu reads both lists every 20 seconds. While a form is open or a save is under way nothing changes here
  const read1 = useLists("recalls", (x) => { if (on && !form.current.open && !form.current.busy) { setRows(x); setLost(""); } }), read2 = useLists("past", (x) => { if (on && !form.current.open && !form.current.busy) setPast(x); });
  const load = (unsure = false) => !on ? undefined : Promise.all([   // unsure: a save has just got no answer
    api("/recalls"), api("/appointments?unresolved=true")]).then(([r, a]) => {
    const o = form.current.open;   // closed or booked by somebody else while the form stood open: what was typed is not thrown away in silence
    if (o && !r.some((x: any) => x.recall_id === o.id)) { setOpen(null); setMsg((m) => ({ text: `${unsure ? "No answer from the server. " : m?.cls === "bad" ? m.text.replace(/[^.!?]$/, "$&.") + " " : ""}${o.who}: this follow-up is not open any more${unsure ? ", so it was probably saved: look at the patient's chart" : ""}.${o.reason.trim() ? ` You had written: “${o.reason.trim()}”` : ""}`, cls: "bad" })); }
    setRows(r); setPast(a); setLost(""); read1(); read2();
  }).catch((x) => setLost(errText(x)));
  const loadDoctors = () => api("/providers").then((x) => { setProviders(x); setNoDoctors(""); }).catch((x) => setNoDoctors(errText(x)));
  useEffect(() => { if (on) { void load(); void loadDoctors(); } }, []);
  // One request at a time; the list is read again afterwards, also when the server refused (someone else was faster).
  const act = async (path: string, body: any, ok: string) => {
    if (busy) return;
    setBusy(true);
    let unsure = false;
    try { const x = await api(path, { body }); setMsg({ text: ok + (x?.late ? TOLD : "") + alsoThen(x), cls: x?.also_then?.length || x?.unusual ? "warn" : "ok" }); setOpen(null); } catch (x: any) { unsure = !x?.status || x.status >= 500; setMsg({ text: errText(x), cls: "bad" }); }
    await load(unsure);
    setBusy(false);
  };
  const start = (r: any, how: "book" | "close") => {   // from tomorrow on; BookingTime goes to the day it is due, or the nearest open one
    const now = ymd(new Date()), urgent = r.due_on <= now && r.late_after && (r.late_after === now || days(r.due_on, r.late_after) < 3);   // today is its last day, or it was wanted within days
    const provider = r.provider_id ?? providers[0]?.user_id ?? "";
    setOpen({ id: r.recall_id, who: name(r), how, at: `${urgent ? now : ymd(new Date(Date.now() + 864e5))}T09:00`, provider, reason: "", auto: "looking", n: Date.now() });
  };
  const [wanted, setWanted] = useState("");
  useEffect(() => { const r = wanted && !open && !busy && rows?.find((x) => x.recall_id === wanted); if (r) { setWanted(""); start(r, "book"); } }, [wanted, rows, open, busy]);      // eslint-disable-line react-hooks/exhaustive-deps
  const today = ymd(new Date());
  const late = (r: any, at: string) => r.late_after && at.slice(0, 10) > r.late_after;   // later than the plan can wait: the server tells the physicians
  const missed = past.map((a): Item => ({
    key: `past ${a.appointment_id}`, pid: a.patient_id, p: a, testid: "unresolved", group: "away", rank: 1, at: a.starts_at, what: "what happened to an appointment?",
    line: <><span className="what">{a.status === "scheduled" ? "Never checked in" : "Checked in, visit never signed"}: {when(a.starts_at)}</span><span className="sub2">{a.reason ?? "visit"}</span></>,
    pill: a.note_started ? ["the doctor must finish and sign the note", "warn"] : undefined, menuText: "What happened?",
    menu: a.note_started ? undefined : (a.status === "scheduled" ? ["no-show", "cancelled"] : ["left"]).map((s) => ({ label: LABEL[s], off: busy, run: () => act(`/appointments/${a.appointment_id}/status`, { status: s }, `${name(a)}: now in the follow-ups to book.`) })),
  }));
  const due = (rows ?? []).map((r): Item => ({
    key: `recall ${r.recall_id}`, pid: r.patient_id, p: r, testid: "follow-up", group: "away", rank: 1, at: r.due_on, what: r.surgery_id ? `visit to book, ${r.reason}` : `return visit to book${r.reason ? `, ${r.reason}` : ""}`,
    line: <><span className="what">{r.encounter_id || r.surgery_id || !/^Referr(ed|al)\b/.test(r.reason ?? "") ? "Return visit: " : "To book: "}{r.reason || "follow-up"}, <span className={r.due_on < today ? "bad" : ""}>{r.due_on < today ? "overdue since" : "due"} {dateWords(r.due_on)}</span></span>
      <span className="sub2">{r.phone ?? "no phone on file"}{r.last_status && ` · ${LAST[r.last_status] ?? r.last_status} ${when(r.last_starts_at)}`}
        {r.other_appointment_id && <> · already has {when(r.other_starts_at)} ({r.other_reason ?? "visit"}) <button className="mini" disabled={busy}
          onClick={() => act(`/recalls/${r.recall_id}/schedule`, { appointment_id: r.other_appointment_id }, `${name(r)}: that appointment now covers this follow-up.`)}>Use it for this</button>{late(r, ymd(new Date(r.other_starts_at))) && <span className="warn"> later than the doctor asked: the physicians will be told</span>}</>}</span></>,
    pill: r.due_on < today ? ["late", "warn"] : undefined,
    act: { label: "Book", aria: `Book ${name(r)}`, off: busy, open: open?.id === r.recall_id && open!.how === "book", run: () => { if (open?.id !== r.recall_id || open?.how !== "book") start(r, "book"); /* open already: what was typed stays, "Back" closes it */ } }, menu: [{ label: "Close…", off: busy, run: () => start(r, "close") }],
    form: open?.id === r.recall_id && <form className="row" onSubmit={(e) => { e.preventDefault(); open!.how === "book"
      ? act(`/recalls/${r.recall_id}/schedule`, slotBody(open!, r.reason), `Booked ${name(r)}, ${when(open!.at)}.`)
      : act(`/recalls/${r.recall_id}/close`, { reason: open!.reason }, `${name(r)}: follow-up closed.` + (r.encounter_id ? " The physicians were told." : "")); }}>
      {open!.how === "book" ? <>
        <BookingTime key={open!.n} autoFocus due={r.due_on} limit={r.late_after} reason={r.reason} slot={open!} set={(x) => setOpen((o) => o && { ...o, ...x })} providers={providers} />
        <button className="primary mini" disabled={busy || !canBook(open!)}>Book it</button></> : <>
        <label style={{ flex: 1 }}>Why is no visit needed?<input autoFocus required minLength={3} maxLength={300} value={open!.reason} placeholder="e.g. moved away, declined" onChange={(e) => setOpen({ ...open!, reason: e.target.value })} /></label>
        <button className="primary mini" disabled={busy}>Close follow-up</button></>}
      <button type="button" className="mini" disabled={busy} onClick={() => setOpen(null)}>Back</button>
    </form>,
  }));
  return { items: [...missed, ...due], load, book: (id: string) => { setWanted(id); return load(); }, busy: !!open || busy, ready: !on || rows !== null || !!lost, lost: !!lost, head: on && <><Say m={msg} />
    <TryAgain what={rows ? "The follow-ups to book may be out of date." : "The follow-ups to book could not be loaded."} err={lost} again={() => load()} />
    <TryAgain what="The list of doctors did not load." err={noDoctors} again={loadDoctors} /></> };
}
