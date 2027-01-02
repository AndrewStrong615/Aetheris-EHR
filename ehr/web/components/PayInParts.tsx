"use client";
// A balance that is paid in parts (backend/app/payment_plans.py). No card is kept and nothing is charged: the patient pays as always. How a plan stands is worked out from the account, so a payment needs no second entry here.
import { useRef, useState } from "react";
import { api, errText } from "@/lib/api";
import { dateWords } from "@/lib/time";
import { PlanSheet } from "./CostPapers";
import { usd } from "./Paper";

export type Plan = { plan_id: string; total: string; monthly: string; first_on: string; agreed_on: string; agreed_by: string; left: string; late: string; late_since: string | null; next: { day: string; amount: string } | null; last_day: string | null; waits?: boolean; look_again_on: string | null };

/** One line for a list: "$55.00 a month, next Jan 12". Late stands in colour and never alone. */
export const PlanWords = ({ x }: { x: Plan }) => <span data-testid="plan-words">{usd(x.monthly)} a month{x.waits && ", one bill is being checked again"}{x.next && `, next ${dateWords(x.next.day)}`}{x.late_since && <span className="warn">, {usd(x.late)} due since {dateWords(x.late_since)}</span>}</span>;

const local = (d: Date) => d.toLocaleDateString("en-CA");
const nextMonth = () => { const d = new Date(), day = d.getDate(); d.setDate(1); d.setMonth(d.getMonth() + 1); d.setDate(Math.min(day, new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate())); return local(d); };
/** So much a month that n payments are enough: rounded up to the cent. */
export const perMonth = (balance: string, n: number) => (Math.ceil(Math.round(Number(balance) * 100) / n) / 100).toFixed(2);

export function Plans({ plans, print, again, off }: { plans: Plan[]; print: (x: React.ReactNode) => void; again: () => Promise<unknown>; off: boolean }) {
  const [ending, setEnding] = useState<{ id: string; reason: string } | null>(null), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const paper = async (id: string) => { setBusy(true); setErr(""); try { print(<PlanSheet s={await api(`/payment-plans/${id}/paper`)} />); } catch (x) { setErr(errText(x)); } setBusy(false); };
  const end = async () => { setBusy(true); setErr(""); try { await api(`/payment-plans/${ending!.id}/end`, { body: { reason: ending!.reason } }); setEnding(null); } catch (x) { setErr(errText(x)); } await again(); setBusy(false); };
  return <>{plans.map((x) => <div key={x.plan_id} className="planline" data-testid="plan"><div><b>Pays in parts:</b> <PlanWords x={x} /><span className="muted sm" style={{ display: "block" }}>{usd(x.left)} of {usd(x.total)} left{x.last_day && `, done ${dateWords(x.last_day)}`}. Agreed {dateWords(x.agreed_on)}{x.agreed_by && ` with ${x.agreed_by}`}.</span></div>
    {ending?.id === x.plan_id ? <form onSubmit={(e) => { e.preventDefault(); void end(); }}><label>Why does it end? Everything that is left is due then.<input autoFocus required minLength={3} maxLength={300} value={ending.reason} onChange={(e) => setEnding({ ...ending, reason: e.target.value })} /></label>
      <div className="words"><button className="word" disabled={busy}>End the plan</button><button type="button" className="word" disabled={busy} onClick={() => setEnding(null)}>Keep it</button></div></form>
      : <div className="words"><button type="button" className="word" disabled={busy} onClick={() => void paper(x.plan_id)}>Print the plan</button><button type="button" className="word" disabled={busy || off} onClick={() => { setErr(""); setEnding({ id: x.plan_id, reason: "" }); }}>End it</button></div>}</div>)}
    {err && <div className="alert bad" role="alert">{err}</div>}</>;
}

/** The agreement: in how many parts (never chosen in advance), from which day on. `changes`: a plan stands already and ends with this one. */
export function PlanForm({ pid, balance, instead, print, close, done }: { pid: string; balance: string; instead: string[]; print: (x: React.ReactNode) => void; close: () => void; done: () => Promise<unknown> }) {
  const [parts, setParts] = useState<number | "other" | null>(null), [own, setOwn] = useState(""), [first, setFirst] = useState(nextMonth), [busy, setBusy] = useState(false), [err, setErr] = useState(""), id = useRef(crypto.randomUUID());
  const monthly = parts === "other" ? (Number(own) > 0 ? Number(own).toFixed(2) : "") : parts ? perMonth(balance, parts) : "", n = monthly ? Math.ceil(Math.round(Number(balance) * 100) / Math.round(Number(monthly) * 100)) : 0, rest = monthly ? (Number(balance) - Number(monthly) * (n - 1)).toFixed(2) : "";
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { await api(`/patients/${pid}/payment-plans`, { body: { plan_id: id.current, balance, monthly, first_on: first, instead } }); }
    catch (x: any) { setErr(errText(x)); if (x?.status && x.status < 500) id.current = crypto.randomUUID(); if (x?.status === 409) await done(); return setBusy(false); }
    await api(`/payment-plans/${id.current}/paper`).then((x) => print(<PlanSheet s={x} />)).catch(() => {});      // it stands: "Print the plan" is beside it if the printer got nothing
    await done(); close();
  };
  return <form className="planform" data-testid="plan-form" onSubmit={save}>
    <b id="parts">{usd(balance)} in how many parts?</b>
    <span className="tray" role="group" aria-labelledby="parts">{[2, 3, 4].map((k) => <button key={k} type="button" aria-pressed={parts === k} disabled={busy} onClick={() => setParts(k)}>{k} × {usd(perMonth(balance, k))}</button>)}<button type="button" aria-pressed={parts === "other"} disabled={busy} onClick={() => setParts("other")}>Other amount</button></span>
    {parts === "other" && <label>A month ($)<input autoFocus required type="number" min={Math.min(5, Number(balance))} step="0.01" max={balance} value={own} onChange={(e) => setOwn(e.target.value)} /></label>}
    <label>First payment<input type="date" required value={first} onChange={(e) => setFirst(e.target.value)} /></label>
    {n > 0 && first && <p data-testid="plan-says">{n === 1 ? `One payment of ${usd(balance)}` : `${n} payments, one a month: ${usd(monthly)}${rest === monthly ? " each" : `, the last one ${usd(rest)}`}`}, from {dateWords(first)} on. No interest, no fee.{instead.length > 0 && " The plan that stands now ends."}</p>}
    {err && <div className="alert bad" role="alert">{err}</div>}
    <div className="words"><button className="primary mini" disabled={busy || !n}>Agree and print</button><button type="button" className="word" disabled={busy} onClick={close}>Cancel</button></div>
  </form>;
}
