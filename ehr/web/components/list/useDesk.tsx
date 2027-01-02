"use client";
// What the front desk agent found and did (backend app/desk.py). It has no page of its own: whoever comes in the next days with a plan that is not active stands on the patient list like
// everybody who needs a call, and one line under the list says how many things were done today. That line opens the record: what, for whom, why, and "Take back" where something was changed.
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText, go, link, role } from "@/lib/api";
import { clock } from "@/lib/time";
import { dayWords } from "@/components/BookingTime";
import { TryAgain } from "@/components/TryAgain";
import type { Told } from "./useTexts";
import { nameOf, type Item, type Source, Say } from "./Rows";

const when = (s: string) => `${dayWords(s)}, ${clock(s)}`;
const LOOK = 300_000;   // ms: the agent works every ten minutes

/** texts: what the texts before visits did today (useTexts): one line says both. */
export function useDesk(wanted: boolean, again: () => unknown, texts: Told | null): Source & { line: React.ReactNode } {
  const on = wanted && !DEMO;
  const [rows, setRows] = useState<any[] | null>(null), [online, setOnline] = useState<any[]>([]), [done, setDone] = useState<any>(null), [lost, setLost] = useState("");
  const [open, setOpen] = useState(false), [busy, setBusy] = useState(false), [msg, setMsg] = useState<{ text: string; cls: string } | null>(null), [said, setSaid] = useState<{ text: string; cls: string } | null>(null);
  const turn = useRef(0);
  const load = (background = false) => { const n = ++turn.current;
    return Promise.all([on ? api("/desk/insurance", { background }) : [], on ? api("/desk/done", { background }) : null, api("/appointments/online", { background })]).then(([r, d, o]) => { if (n === turn.current) { setRows(r); setDone(d); setOnline(o); setLost(""); } }).catch((x) => { if (n === turn.current && !background) setLost(errText(x)); }); };
  useEffect(() => {
    if (!wanted) return;
    void load(); const back = () => void load(true), t = setInterval(back, LOOK);
    addEventListener("focus", back); return () => { clearInterval(t); removeEventListener("focus", back); };
  }, []);
  const press = async (path: string, body: any, tell: (m: { text: string; cls: string }) => void, text: string) => {
    if (busy) return;
    setBusy(true); tell({ text: "", cls: "" });
    try { await api(path, body === undefined ? { method: "POST" } : body); tell({ text, cls: "ok" }); } catch (x) { tell({ text: errText(x), cls: "bad" }); }
    await load(); again(); setBusy(false);
  };
  const items = (rows ?? []).map((a): Item => ({ key: `plan ${a.appointment_id}`, pid: a.patient_id, p: a, testid: "plan-row", group: "away", rank: 1, at: a.starts_at, what: "insurance not active",
    line: <><span className="what">Insurance not active for the visit on {when(a.starts_at)}: ask for the new card</span><span className="sub2">{a.phone ?? "no phone on file"} · on file: {a.payer}</span></>,
    act: { label: "Enter the card", aria: `Enter the insurance card of ${nameOf(a)}`, off: busy, run: () => go(`/patient?id=${a.patient_id}`) },
    menu: [{ label: "Ask the insurer again", off: busy, run: () => press(`/patients/${a.patient_id}/eligibility`, undefined, setMsg, `Asked again about ${nameOf(a)}: if the plan is active now, the row is gone.`) },
      { label: "The patient knows", off: busy, run: () => press(`/desk/insurance/${a.appointment_id}/known`, undefined, setMsg, `${nameOf(a)}: nobody is reminded before this visit any more.`) }] }));

  const admin = role() === "admin", list = (done?.rows ?? []) as any[], today = list.filter((x) => x.today), missed = list.filter((x) => x.kind === "missed"), plans = list.filter((x) => x.kind === "insurance"), bad = plans.filter((x) => x.result === "inactive"), good = plans.filter((x) => x.result === "active");
  const name = (x: any) => <a className="nmlink" href={link(`/patient?id=${x.patient_id}`)}>{nameOf(x)}</a>;
  const flip = (to: boolean) => press("/desk/agent", { method: "PUT", body: { on: to } }, setSaid, to ? "Switched on. It begins within ten minutes." : "Switched off. Nothing is done by itself any more: missed visits and insurance stand where the staff did them before.");
  const agent = on && done && (list.length > 0 || done.trouble || admin), more = wanted && texts?.used ? texts : null, n = (agent ? today.length : 0) + (more?.today ?? 0) + online.length;
  const line = (agent || more || online.length > 0) && <section className="didit" data-testid="desk-done">
    <button type="button" className="fold1" aria-expanded={open} onClick={() => setOpen(!open)}><i className="tri" aria-hidden="true" />
      <span>{agent && !done.on && !more ? "The front desk agent is off" : n ? `${n} thing${n === 1 ? " was" : "s were"} done for you today` : !agent ? "Nothing was done by itself today" : list.length ? `${list.length} missed visit${list.length === 1 ? "" : "s"} marked for you this week` : done.trouble ? "The front desk agent has stopped" : !done.ran ? "The front desk agent has not begun yet" : "Nothing was done by itself today"}{!!more?.call && ` · ${more.call} to call before their visit`}</span>{(agent && done.on && done.trouble || more?.trouble) && <b className="warn">Look</b>}</button>
    {open && <div className="card">
      {more?.body}
      {online.length > 0 && <div data-testid="online-done"><h3>Done by patients on their own page</h3><ul>{online.map((x) => <li key={x.appointment_id}><span>{name(x)} <span className="muted">{x.by_patient === "cancelled" ? `cancelled ${when(x.starts_at)}` : x.by_patient === "moved" ? `moved to ${when(x.starts_at)}${x.patient_was ? `, was ${when(x.patient_was)}` : ""}` : `booked ${when(x.starts_at)}`}</span></span></li>)}</ul></div>}
      {agent && <>
      {done.trouble && <p className="warn" role="status">{done.trouble}</p>}
      <Say m={said?.text ? said : null} />
      {missed.length > 0 && <><h3>Did not come</h3><p className="muted sm">Booked, never checked in, and not seen that day. They stand under the return visits to book.</p>
        <ul>{missed.map((x) => <li key={x.action_id}><span>{name(x)} <span className="muted">{when(x.starts_at)}</span>{x.over_at && <span className="muted"> · taken back by {x.over_by}</span>}</span>
          {x.can_undo && <button type="button" className="word" disabled={busy} aria-label={`Take back: ${nameOf(x)} did not come`} onClick={() => press(`/desk/actions/${x.action_id}/undo`, undefined, setSaid, `${nameOf(x)}: taken back. Say on the list what happened.`)}>Take back</button>}</li>)}</ul></>}
      {bad.length > 0 && <><h3>Insurance not active</h3><ul>{bad.map((x) => <li key={x.action_id}><span>{name(x)} <span className="muted">visit on {when(x.starts_at)}</span></span></li>)}</ul></>}
      {good.length > 0 && <><h3>Insurance active</h3><p>{good.map((x, i) => <span key={x.action_id}>{i > 0 && " · "}{name(x)}</span>)}</p></>}
      <p className="muted sm">By fixed rules: it asks the insurer up to three days before a visit, and marks who never came the day after. It books, cancels and charges nothing.</p>
      {admin && <button type="button" className="word" disabled={busy} onClick={() => void flip(!done.on)}>{done.on ? "Switch it off" : "Switch it on"}</button>}</>}
    </div>}
  </section>;
  return { items, line, busy: false, ready: !wanted || rows !== null || !!lost, lost: !!lost, head: wanted && <><Say m={msg?.text ? msg : null} /><TryAgain what={DEMO ? "Could not check what patients booked themselves." : "Could not check whose insurance is not active before their visit."} err={lost} again={() => load()} /></> };
}
