"use client";
// What the billing agent did today (backend app/bill_agent.py): one quiet line under the claims that opens its record. It has no page of its own, like the front desk agent's (components/list/useDesk.tsx).
import { useState } from "react";
import { api, errText, link, role } from "@/lib/api";
import { usd } from "@/components/Account";
import { Say } from "@/components/list/Rows";
import { whyDenied } from "@/lib/claimList";
import { dateWords } from "@/lib/time";

const KINDS: [string, string, (x: any) => boolean, (x: any) => string][] = [
  ["Paid", "The insurers' answers, recorded.", (x) => x.kind === "answer" && x.result !== "denied", (x) => (x.result === "taken back" ? "taken back" : usd(x.amount))],
  ["Denied", "Recorded. They stand under Needs you.", (x) => x.result === "denied", (x) => whyDenied(x.detail)],
  ["Not recorded", "The answer does not add up. They stand under Needs you, or are a task of the biller.", (x) => x.kind === "odd", (x) => x.detail],
  ["Asked where the answer is", "No answer for 30 days or more.", (x) => x.kind === "asked", (x) => (x.result === "open" ? "they are working on it" : "they have no such claim")],
  ["Sent again", "Refused for the member number, which was corrected on the chart since.", (x) => x.kind === "resent", () => ""],
];

export function BillingDone({ done, again }: { done: any; again: () => Promise<unknown> }) {
  const [open, setOpen] = useState(false), [busy, setBusy] = useState(false), [said, setSaid] = useState<{ text: string; cls: string } | null>(null), [week, setWeek] = useState(false);
  const all = (done?.rows ?? []) as any[], today = all.filter((x) => x.today), rows = week ? all : today, admin = role() === "admin";
  if (!done || !(all.length || done.trouble || admin)) return null;
  const flip = async (on: boolean) => {
    setBusy(true);
    try { await api("/billing/agent", { method: "PUT", body: { on } }); setSaid({ text: on ? "Switched on. It begins within ten minutes." : "Switched off. The insurers' answers are read by hand again: in each claim's menu.", cls: "ok" }); } catch (x) { setSaid({ text: errText(x), cls: "bad" }); }
    await again(); setBusy(false);
  };
  return <section className="didit" data-testid="billing-done">
    <button type="button" className="fold1" aria-expanded={open} onClick={() => setOpen(!open)}><i className="tri" aria-hidden="true" />
      <span>{!done.on ? "The billing agent is off" : today.length ? `${today.length} thing${today.length === 1 ? " was" : "s were"} done for you today` : done.trouble ? "The billing agent has stopped" : !done.ran ? "The billing agent has not begun yet" : "Nothing was done by itself today"}</span>{done.on && done.trouble && <b className="warn">Look</b>}</button>
    {open && <div className="card">
      {done.trouble && <p className="warn" role="status">{done.trouble}</p>}
      <Say m={said} />
      {KINDS.map(([title, words, is, what]) => { const mine = rows.filter(is); return mine.length > 0 && <div key={title}><h3>{title} ({mine.length})</h3><p className="muted sm">{words}</p>
        <ul>{mine.map((x) => <li key={x.action_id}><span><a className="nmlink" href={link(`/patient?id=${x.patient_id}`)}>{x.last_name}, {x.first_name}</a> <span className="muted">visit of {dateWords(x.date_of_service)}{x.second && ", second insurer"}{!x.today && `, done ${dateWords(x.done_at.slice(0, 10))}`}</span></span><span>{what(x)}</span></li>)}</ul></div>; })}
      {all.length > today.length && <p><button type="button" className="word" onClick={() => setWeek(!week)}>{week ? "Only today" : "The last week"}</button></p>}
      <p className="muted sm">By fixed rules: it reads the insurers&apos; answers, asks about claims that got none for 30 days, and sends a claim once more when a wrong member number was corrected. It changes no code and no price, and bills no patient.</p>
      {admin && <button type="button" className="word" disabled={busy} onClick={() => void flip(!done.on)}>{done.on ? "Switch it off" : "Switch it on"}</button>}
    </div>}
  </section>;
}
