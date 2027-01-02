"use client";
// Who owes the clinic money, oldest first, and who paid ahead (a copay before the payer answered, or money due back).
import { useEffect, useState } from "react";
import { api, DEMO, errText, link, role } from "@/lib/api";
import { Msg, Shell } from "@/components/Shell";
import { LanguageChip } from "@/components/Language";
import { owes, rulesInWords, usd } from "@/components/Account";
import { Missing, notPrinted, Statement, usePaper } from "@/components/Paper";
import { PlanWords } from "@/components/PayInParts";
import { clock, dateWords } from "@/lib/time";
import { TryAgain } from "@/components/TryAgain";

export default function Balances() {
  const [rows, setRows] = useState<any[] | null>(null);
  const [ahead, setAhead] = useState(false);
  const [lost, setLost] = useState("");   // why it could not be loaded
  const [st, setSt] = useState<any>(null);      // statements: who is due, who had one when
  const load = () => api("/balances").then((x) => { setRows(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const of = (a: boolean) => (rows ?? []).filter((r) => (Number(r.balance) < 0) === a);
  const shown = of(ahead);
  return (
    <Shell crumb={<b>Balances</b>}>
      <div className="ph"><div><h1>Balances</h1><div className="sub">{rows ? `${usd(of(false).reduce((n, r) => n + Number(r.balance), 0))} owed by patients` : !lost && "Loading..."}</div></div></div>
      <TryAgain what="The balances could not be loaded." err={lost} again={load} />
      {!DEMO && <Statements st={st} setSt={setSt} />}
      <div className="tabs" role="tablist">{[false, true].map((a) => <button key={String(a)} role="tab" aria-selected={ahead === a} className={ahead === a ? "on" : ""} onClick={() => setAhead(a)}>{a ? "Paid ahead" : "Owes"}{rows && <b>{of(a).length}</b>}</button>)}</div>
      <table>
        <thead><tr><th>Patient</th><th>Phone</th><th>Balance</th><th>{ahead ? "" : "Owed since"}</th>{!DEMO && !ahead && <th className="wideonly">Statement</th>}</tr></thead>
        <tbody>{shown.map((r) => <tr key={r.patient_id}><td><a className="nmlink" href={link(`/patient?id=${r.patient_id}`)}>{r.last_name}, {r.first_name}</a></td>
          <td className="muted">{r.phone} <LanguageChip p={r} /></td><td className="mono">{owes(r.balance)}{Number(r.waiting) > 0 && <div className="muted sm">{usd(r.waiting)} waits for a second insurer</div>}{r.plans.map((x: any) => <div key={x.plan_id} className="muted sm"><PlanWords x={x} /></div>)}</td><td className="muted">{!ahead && r.owed_since}</td>{!DEMO && !ahead && <td className="wideonly"><Had s={st?.patients.find((s: any) => s.patient_id === r.patient_id)} pid={r.patient_id} /></td>}</tr>)}</tbody>
      </table>
      {rows && !shown.length && <p className="muted" style={{ padding: "12px 10px" }}>{ahead ? "Nobody has paid ahead." : "No patient owes anything."}</p>}
      {ahead && shown.length > 0 && <p className="muted sm">Usually a copay taken before the insurance answered. If the claim is finished and nothing waits for a second insurer, the money is due back: open the patient and record the refund.</p>}
      <Rules />
    </Shell>
  );
}

// what one patient had on paper, in the list of who owes
function Had({ s, pid }: { s: any; pid: string }) {
  if (!s) return null;
  return <><a className="btn sm" href={link(`/statement?id=${pid}`)}>Statement</a> <span className={s.last?.too_much ? "warn sm" : "muted sm"}>{s.last?.too_much ? `The one of ${dateWords(s.last.day)} asks for too much` : s.last ? `Printed ${dateWords(s.last.day)}` : Number(s.ask) > 0 ? "Not printed yet" : "Nothing certain yet"}
    {Number(s.on_hold) > 0 && Number(s.ask) > 0 && `, asks for ${usd(s.ask)}`}</span></>;
}

// one press prints a page for everybody who owes something certain and had none for 30 days; who that is, is the server's to say (app/statements.py)
function Statements({ st, setSt }: { st: any; setSt: (x: any) => void }) {
  const [busy, setBusy] = useState(false), [lost, setLost] = useState("");
  const [m, setM] = useState<{ text: string; cls: string } | null>(null);
  const [toHand, setToHand] = useState<string[]>([]);      // whose page has no complete address
  const [batch, setBatch] = useState("");      // the number of a press that got no answer yet: pressing again prints the same people, not the next ones
  const { print, paper } = usePaper();
  const load = () => api("/statements").then((x) => { setSt(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const go = async (again?: string) => {
    if (busy) return;
    const number = again ?? (batch || crypto.randomUUID());
    setBusy(true); setM(null); setToHand([]);
    try {
      const x = await api("/statements", { body: { batch: number } }), n = x.pages.length;
      setBatch(""); setToHand(x.pages.filter((p: any) => p.no_address).map((p: any) => p.patient));
      setM({ cls: "ok", text: [n ? `${n} ${n === 1 ? "statement is" : "statements are"} ready for the printer.` : x.left_out ? "" : "Nothing to print: another desk may just have printed them.", x.left_out && `${x.left_out} left out: nothing to ask for any more, or a newer page was printed.`].filter(Boolean).join(" ") });
      if (n) print(<>{x.pages.map((p: any) => <Statement key={p.statement_id} s={p} />)}</>);
      await load();
    } catch (x: any) { setM({ text: notPrinted(x), cls: "bad" }); setBatch(x?.status && x.status < 500 ? "" : number); }
    setBusy(false);
  };
  const back = st?.patients.filter((p: any) => p.takes_back) ?? [], presses = st?.batches ?? [];
  if (st && !st.patients.length && !presses.length && !lost && !m && !batch) return null;      // nobody owes, nobody had one
  return <div className="box" style={{ marginBottom: 18 }} data-testid="statements">
    <TryAgain what="The statements could not be loaded." err={lost} again={load} />
    {st && <><div className="row" style={{ gap: 12, alignItems: "center" }}>
      {(st.due > 0 || batch) && <button className="primary" disabled={busy} onClick={() => void go()}>{batch ? "Print again" : `Print ${st.due} ${st.due === 1 ? "statement" : "statements"}`}</button>}
      <span className="muted sm">{st.due > 0 || batch ? <>For everybody who owes and had none for 30 days. Nothing is sent from here.{(st.due > 1 || batch) && <b> Set the printer to one-sided, or two patients share a sheet.</b>}</> : "No statement is due. Each patient who owes gets one every 30 days."}</span></div>
      {back.length > 0 && <p className="warn sm" data-testid="takes-back">Among them a letter that takes back an earlier statement: {back.map((p: any, i: number) => <span key={p.patient_id}>{i > 0 && ", "}<a href={link(`/statement?id=${p.patient_id}`)}>{p.first_name} {p.last_name}</a></span>)}.</p>}
      {st.due > 0 && st.missing.length > 0 && <Missing keys={st.missing} />}
      {!batch && presses.map((b: any) => <p key={b.batch} className="muted sm" data-testid="last-batch">Printed {dateWords(b.printed_at)}, {clock(b.printed_at)}: {b.pages} {b.pages === 1 ? "page" : "pages"} by {b.printed_by}. <button className="mini" disabled={busy} onClick={() => void go(b.batch)}>Print them again</button></p>)}</>}
    <Msg m={m} />{toHand.length > 0 && <p className="warn" data-testid="to-hand">No complete address: {toHand.join(", ")}. Hand these over, or enter the address and print again.</p>}{paper}
  </div>;
}

// the clinic's two rules in one sentence; an administrator changes them on the Settings page
function Rules() {
  const [r, setR] = useState<any>(null), [lost, setLost] = useState("");
  const load = () => api("/clinic/billing-rules").then((x) => { setR(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  return !r ? <TryAgain what="The billing rules could not be loaded." err={lost} again={load} /> : <section aria-label="Billing rules" data-testid="billing-rules" style={{ marginTop: 22 }}><p className="muted sm">{rulesInWords(r)} {role() === "admin" ? <>Both are set in <a href={link("/settings#rules")}>Settings</a>.</> : "Set by your administrator."}</p></section>;
}
