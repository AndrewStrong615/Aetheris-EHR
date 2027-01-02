"use client";
// Two parts of the patient's own page: the messages to and from the clinic, and the bill (backend/app/portal_messages.py).
import { useEffect, useRef, useState, type ReactNode } from "react";
import "@/components/messages.css";
import { longDay, usd } from "@/components/Paper";
import { dateWords } from "@/lib/time";

export type Written = { id: string; mine: boolean; by: string | null; words: string; bill: boolean; doctors: boolean; new: boolean; on: string; time: string };
export type Bill = { ask: string; plan: { now: string; by: string; monthly: string; rest: string } | null; visits: { day: string; charged: string; insurance: string | null; taken_off: string; together?: string; not_charged: string; paid: string; left: string }[]; unknown: { day: string; why: string }[]; replaces: { day: string; amount: string }[]; payments: { day: string; kind: string; amount: string }[] };
type Ask = (method: string, path: string, body?: unknown) => Promise<any>;

/** What is certain to be owed, and nothing that is not. No button to pay: that is done at the clinic. */
export function BillCard({ bill, day, again, question }: { bill: Bill | null; day: (d: string) => string; again: () => void; question: () => void }) {
  if (!bill) return <div className="card" data-testid="p-bill"><h2>Your bill</h2><p>Your bill cannot be shown right now. <button type="button" className="word" onClick={again}>Try again</button></p></div>;
  const owes = Number(bill.ask) > 0, now = bill.plan ? bill.plan.now : bill.ask, due = Number(now) > 0;
  return <div className="card" data-testid="p-bill"><h2>Your bill</h2>
    {due ? <p className="sum"><b>{usd(now)}</b> to pay{bill.plan && ` by ${day(bill.plan.by)}`}</p> : <p>Nothing to pay right now.</p>}
    {bill.plan && owes && <p>You agreed to pay {bill.plan.monthly.split(" and ").map(usd).join(" and ")} a month. You still owe {usd(bill.ask)} in all.</p>}
    {bill.replaces.map((x) => <p key={x.day + x.amount}>Our page of {longDay(x.day)} asked for {usd(x.amount)}. <b>Please do not pay that amount.</b></p>)}
    {bill.unknown.length > 0 && <div><p><b>Not known yet</b></p>{bill.unknown.map((x, i) => <p key={i}>Visit on {longDay(x.day)}: {x.why}</p>)}</div>}
    {(bill.visits.length > 0 || bill.payments.length > 0) && <details className="res"><summary><span><b>{owes ? "What this is for" : "Your last payments"}</b></span></summary><div>
      {bill.visits.map((v, i) => <dl key={i} className="sums"><dt className="of">Visit on {longDay(v.day)}</dt><dt>Charge</dt><dd>{usd(v.charged)}</dd>
        {v.together != null ? <><dt>Insurance and discount</dt><dd>{usd(Number(v.together) + Number(v.not_charged))}</dd></> : <><dt>Insurance paid</dt><dd>{v.insurance === null ? "not billed" : usd(v.insurance)}</dd><dt>Discount</dt><dd>{usd(Number(v.taken_off) + Number(v.not_charged))}</dd></>}
        <dt>You paid</dt><dd>{usd(v.paid)}</dd><dt><b>Left to pay</b></dt><dd><b>{usd(v.left)}</b></dd></dl>)}
      {bill.payments.length > 0 && <dl className="sums"><dt className="of">Your last payments</dt>{bill.payments.flatMap((y, i) => [<dt key={`a${i}`}>{longDay(y.day)}{y.kind === "refund" && ", given back to you"}</dt>, <dd key={`b${i}`}>{usd(y.amount)}</dd>])}</dl>}</div></details>}
    {due && <p className="small">Pay at the front desk or by check. You cannot pay on this page yet.</p>}
    {(owes || bill.unknown.length > 0 || bill.replaces.length > 0) && <button type="button" className="word" onClick={question}>Ask about this bill</button>}</div>;
}

export function Messages({ talk, set, about, setAbout, draft, setDraft, ask, failed, say, setSay, tel, back }: { talk: Written[] | null; set: (t: Written[]) => void; about: "" | "bill"; setAbout: (a: "" | "bill") => void; draft: string; setDraft: (s: string) => void;
  ask: Ask; failed: (x: any) => void; say: string; setSay: (s: string) => void; tel: ReactNode; back: () => void }) {
  const [busy, setBusy] = useState(false), [call, setCall] = useState<"" | "now" | "today">(""), [asked, setAsked] = useState(""), [sent, setSent] = useState(false), one = useRef({ id: "", words: "", about: "" as "" | "bill", lost: false }), box = useRef(draft), end = useRef<HTMLLIElement>(null), top = useRef<HTMLDivElement>(null);
  const seen = useRef(new Set<string>()), fresh = (talk ?? []).filter((m) => m.new && !seen.current.has(m.id)).map((m) => m.id).join(" ");
  box.current = draft;
  const load = () => ask("GET", "/messages").then((r) => { set(r.messages); setSay(""); }).catch(failed);
  useEffect(() => { if (!talk) void load(); }, []);
  // an answer counts as read once it stands here, in a page somebody looks at
  useEffect(() => {
    if (!fresh) return;
    const read = () => { if (document.visibilityState !== "visible") return; const ids = fresh.split(" "); void ask("POST", "/messages/read", { message_ids: ids }).then(() => ids.forEach((i) => seen.current.add(i)), () => {}); };
    read(); document.addEventListener("visibilitychange", read); return () => document.removeEventListener("visibilitychange", read);
  }, [fresh]);
  useEffect(() => { const t = setInterval(() => { if (document.visibilityState === "visible" && !busy) void ask("GET", "/messages").then((r) => set(r.messages)).catch((x) => { if (x.status === 401) failed(x); }); }, 30000); return () => clearInterval(t); }, [busy]);
  useEffect(() => { end.current?.scrollIntoView({ block: "center" }); }, [talk?.length]);
  useEffect(() => { if (call || asked) top.current?.scrollIntoView({ block: "center" }); }, [call, asked]);
  const run = async (f: () => Promise<any>) => { if (busy) return; setBusy(true); setSay(""); try { const r = await f(); set(r.messages); setCall(r.call); return r; } catch (x: any) { failed(x); } finally { setBusy(false); } };
  const send = async () => {
    const words = draft.trim(); if (!words) return;
    if (one.current.words !== words || one.current.about !== about) one.current = { id: crypto.randomUUID(), words, about, lost: false };      // pressed again after a lost answer it is the same message
    await post();
  };
  const post = async () => {
    const { id, words, about: its } = one.current; one.current.lost = true; setSent(false); const r = await run(() => ask("POST", "/messages", { message_id: id, words, about: its }));
    if (r) { one.current.lost = false; if (box.current.trim() === words) setDraft(""); setAsked(r.ask ? id : ""); setSent(true); }
  };
  // it had arrived, only the answer was lost: asked for once more, because that answer may say "call us now"
  useEffect(() => { if (!busy && one.current.lost && talk?.some((m) => m.id === one.current.id)) void post(); }, [talk]);
  const eye = async (worse: boolean) => { if (await run(() => ask("POST", "/messages/eye", { message_id: asked, worse }))) setAsked(""); };
  return <section><button type="button" className="word back" onClick={back}>Back</button><h1>{about ? "Your question about the bill" : "Messages"}</h1>
    <p className="help"><b>Something new or worse with your eye?</b> Do not write, call us{tel ? <>: {tel}</> : ""}. In an emergency call 911.</p>
    {talk === null ? <p>Your messages cannot be shown right now. <button type="button" className="word" onClick={() => void load()}>Try again</button></p>
      : talk.length > 0 && <ul className="talk" aria-label="Messages">{talk.map((m, i) => <li key={m.id} ref={i === talk.length - 1 ? end : undefined} className={m.mine ? "ours" : "theirs"} data-testid="p-message"><p>{m.words}</p><small>{m.mine ? "You" : m.by ?? "The clinic"}, {dateWords(m.on)}, {m.time}{m.bill && ", about the bill"}{m.doctors && ". The doctors have been told."}</small></li>)}</ul>}
    <div ref={top} className="after" aria-live="assertive">
      {call === "now" && <p className="now" role="alert"><b>Please call us now{tel && <>: {tel}</>}.</b> Your message is with the doctors, but do not wait for an answer here. If you cannot reach us, go to an emergency room.</p>}
      {call === "today" && <p className="now" role="alert"><b>Please call us today{tel && <>: {tel}</>}.</b> Your message is with the doctors, but do not wait for an answer here. If it gets worse, call at once.</p>}
      {asked && !call && <div className="card" data-testid="p-eye"><p><b>Your message is sent. One question: is something new or worse with your eye?</b></p><div className="picks2"><button type="button" disabled={busy} onClick={() => void eye(true)}>Yes</button><button type="button" disabled={busy} onClick={() => void eye(false)}>No</button></div></div>}
      {sent && !asked && !call && <p role="status"><b>Sent.</b> We answer here when the clinic is open. You will get a notice.</p>}{say && <p className="wrong" role="alert">{say}</p>}</div>
    {!asked && <><label className="one">{about ? "What would you like to know about the bill?" : "Your message"}<textarea rows={3} maxLength={1000} value={draft} onChange={(e) => { setSay(""); setSent(false); setDraft(e.target.value); }} /></label>
      <button type="button" className="primary" disabled={busy || !draft.trim()} onClick={() => void send()}>{busy ? "Sending..." : "Send"}</button>{about && <button type="button" className="word" onClick={() => setAbout("")}>It is about something else</button>}</>}</section>;
}
