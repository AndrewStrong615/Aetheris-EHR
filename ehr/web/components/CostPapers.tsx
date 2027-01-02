"use client";
// Two sheets for the patient: what a visit will probably cost (backend/app/estimates.py), and what was agreed about paying in parts (payment_plans.py). The server's rules say what is on them.
// The estimate is the same sheet on the screen and on paper; on the screen its lines can be taken off and others added (`edit`), so that nothing stands on that page twice.
import type { ReactNode } from "react";
import { Head, longDay, Sheet, usd } from "./Paper";

export type Estimate = { patient: string; born: string; clinic: any; provider: { full_name: string; npi: string | null } | null; visit: string; kind: string; on: string | null; day: string; lines: { code: string; words: string; units: number; charge: string | null }[]; like: string | null; total: string;
  steps: { what: string; amount: string }[]; part: string | null; at_least: boolean; missing: string[]; unknown: string[]; cover: { state: "none" | "unasked" | "inactive" | "active"; payer?: string; plan?: string | null; asked_on?: string; old?: boolean }; second: string | null; version: string };

const signed = (x: string) => (x.startsWith("-") ? `−${usd(x.slice(1))}` : usd(x));

export function EstimateSheet({ s, edit, more }: { s: Estimate; edit?: (i: number) => ReactNode; more?: ReactNode }) {
  const own = s.cover.state === "none" || s.cover.state === "inactive", about = s.at_least ? "at least" : "about";
  return (
    <Sheet data-testid="estimate-paper" what={`Cost estimate of ${longDay(s.day)}`} who={s.patient}>
      <Head c={s.clinic} />
      {own && (s.clinic.npi || s.clinic.tax_id) && <p className="muted">{[s.clinic.npi && `NPI ${s.clinic.npi}`, s.clinic.tax_id && `Tax ID ${s.clinic.tax_id}`].filter(Boolean).join(", ")}</p>}
      <h1>What your visit will probably cost</h1>
      <p>{s.visit}{s.on && ` on ${longDay(s.on)}`}{s.provider && ` with ${s.provider.full_name}`}{own && s.provider?.npi && ` (NPI ${s.provider.npi})`}. Patient: {s.patient}, born {longDay(s.born)}.</p>
      {s.part !== null ? <p className="ask" data-testid="your-part"><span>You will probably pay {about}</span> <b>{usd(s.part)}</b></p>
        : s.lines.length > 0 && <p className="ask" data-testid="your-part"><span>We do not know yet what you will pay yourself{s.cover.state === "unasked" ? ": we have not asked your insurer" : ""}.</span></p>}
      {(s.lines.length > 0 || more) && <table className="plain costs"><tbody>
        {s.lines.map((x, i) => <tr key={`${i}${x.code}`}><td>{x.words}{x.units > 1 && `, ${x.units} units`} <span className="code">({x.code})</span>{edit?.(i)}</td><td>{x.charge === null ? "no price yet" : usd(x.charge)}</td></tr>)}
        {more && <tr className="adds"><td colSpan={2}>{more}</td></tr>}
        {s.lines.length > 0 && <tr className="sum"><th>Together</th><th>{s.lines.every((x) => x.charge === null) ? "not known yet" : usd(s.total)}</th></tr>}
        {s.steps.map((x) => <tr key={x.what}><td>{x.what}</td><td>{signed(x.amount)}</td></tr>)}</tbody></table>}
      {s.missing.map((x) => <p key={x} className="void"><b>Not in this sum:</b> {x}</p>)}
      {s.unknown.length > 0 && s.part !== null && <p className="void"><b>Your insurer did not tell us</b> {s.unknown.join(" and ")}, so it may be more.</p>}
      {s.cover.state === "active" && <p>Your insurance: {s.cover.plan ?? s.cover.payer}, as it answered on {longDay(s.cover.asked_on!)}. We used our own prices. Insurers have usually agreed on lower ones, so your part is often less.{s.second && " What your second insurance may pay is not taken off here."}</p>}
      {s.cover.state === "inactive" && <p>Your insurer told us on {longDay(s.cover.asked_on!)} that this insurance is not active. If you have another card, please show it to us: then you may pay less.</p>}
      <section><h2>Good to know</h2><ul>
        <li>This is an estimate, not a bill. Please do not pay it now{s.cover.state === "active" ? ", except a copay we ask for at the visit" : ""}.</li>
        <li>The doctor decides at the visit what you need. Other tests or treatments cost extra.</li>
        {own && <><li>What somebody else plans or bills for the same visit, such as a surgery center, an anesthesiologist or a laboratory, is not in this sum. Please ask them for an estimate, too.</li>
          <li>You have the right to this estimate before your visit, and it does not oblige you to come.</li>
          <li>If you are billed $400 or more above it, you can dispute the bill within 120 days: www.cms.gov/nosurprises or 1-800-985-3059. Please keep this page.</li>
          <li>The diagnosis is made at the visit, so no diagnosis code stands here.</li></>}</ul></section>
      <section><h2>Questions?</h2><p>{s.clinic.phone ? <>Call us: <b>{s.clinic.phone}</b>.</> : <>Ask at our front desk.</>} {"If it is too much at once, ask us about paying in parts."}</p></section>
    </Sheet>
  );
}

export type PlanPaper = { patient: string; clinic: any; day: string; agreed_by: string; total: string; monthly: string; ended: boolean; payments: { day: string; amount: string }[] };
export function PlanSheet({ s }: { s: PlanPaper }) {
  return (
    <Sheet data-testid="plan-paper" what={`Payment plan of ${longDay(s.day)}`} who={s.patient}>
      <Head c={s.clinic} />
      <h1>Your payment plan</h1>
      {s.ended && <p className="void">This plan has ended.</p>}
      <p>Agreed on {longDay(s.day)} with {s.agreed_by}. Patient: {s.patient}</p>
      <p className="ask"><span>You pay {usd(s.total)} in {s.payments.length === 1 ? "one payment" : `${s.payments.length} payments`}</span></p>
      <table className="plain costs"><tbody>{s.payments.map((x, i) => <tr key={i}><td>{longDay(x.day)}</td><td>{usd(x.amount)}</td></tr>)}</tbody></table>
      <section><h2>Good to know</h2><ul>
        <li>No interest and no fee. You may pay more or earlier at any time.</li>
        <li>Nothing is taken from your card or account by itself: please pay at our front desk{s.clinic.address_line && <>, or by check to the address above</>}.</li>
        <li>It is for visits that are on your account already. A later visit is not part of it.</li></ul></section>
      <section><h2>Cannot pay in time?</h2><p>Please tell us before the day. {s.clinic.phone ? <>Call us: <b>{s.clinic.phone}</b>.</> : <>Ask at our front desk.</>}</p></section>
    </Sheet>
  );
}
