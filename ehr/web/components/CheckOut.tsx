"use client";
// Check out on one card, above the take-home page (app/summary): the return visit the doctor asked for, the copay if it was not taken yet, and the paper. One press at the end books, records
// and prints. Nothing is answered in advance except the time of the visit, which is the first free one the doctor can accept and is agreed with the patient standing there.
import { useEffect, useRef, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { clock } from "@/lib/time";
import { usd } from "@/components/Account";
import { alsoThen, BookingTime, canBook, dayWords, ymd, type Doctor, type Slot } from "@/components/BookingTime";
import { Receipt, usePaper } from "@/components/Paper";
import { TryAgain } from "@/components/TryAgain";

const METHODS = ["card", "cash", "check"] as const, cap = (s: string) => s[0].toUpperCase() + s.slice(1);
export const money = (x: any) => usd(x).replace(/\.00$/, "");
type Choice = "book" | "use" | "later";

/** print: writes down and prints the take-home page; true when it came out. name: who stands there. */
export function CheckOut({ id, name, print, printed, again }: { id: string; name: string; print: () => Promise<boolean>; printed: boolean; again: () => Promise<unknown> }) {
  const [x, setX] = useState<any>(null), [lost, setLost] = useState(""), [doctors, setDoctors] = useState<Doctor[]>([]), [noDoctors, setNoDoctors] = useState("");
  const [slots, setSlots] = useState<Record<string, Slot>>({}), [how, setHow] = useState<Record<string, Choice>>({});
  const [pay, setPay] = useState<(typeof METHODS)[number] | "later" | "">(printed ? "later" : "");
  const [busy, setBusy] = useState(false), [err, setErr] = useState(""), [did, setDid] = useState<{ text: string; warn?: boolean; receipt?: string }[]>([]);
  const payment = useRef(""), { print: paper, paper: sheet } = usePaper();
  const load = () => api(`/encounters/${id}/checkout`).then((r) => {
    setX(r); setLost("");
    const tomorrow = ymd(new Date(Date.now() + 864e5));
    setSlots((s) => Object.fromEntries(r.returns.map((v: any) => [v.recall_id, s[v.recall_id] ?? { at: `${tomorrow}T09:00`, provider: v.provider_id ?? "", auto: "looking" }])));
  }).catch((e) => setLost(errText(e)));
  const loadDoctors = () => api<Doctor[]>("/providers").then((d) => { setDoctors(d); setNoDoctors(""); }).catch((e) => setNoDoctors(errText(e)));
  useEffect(() => { void load(); void loadDoctors(); }, []);
  const unsaved = useRef(""); unsaved.current = pay && pay !== "later" && x?.copay_due ? `The ${money(x.copay_due)} from ${name} is not recorded yet: that happens with the button "Print and finish". Leave anyway?` : "";
  useEffect(() => askBeforeLeaving(() => unsaved.current), []);

  const booking = () => returns.some((r) => choice(r) !== "later");
  const returns = (x?.returns ?? []) as any[], due = x?.copay_due, todo = returns.length > 0 || due;
  const choice = (r: any): Choice => how[r.recall_id] ?? (printed ? "later" : "book");      // printed before = this is a second sheet, and the patient may not be standing here: nothing is booked unless it is pressed
  const finish = async () => {
    if (busy) return;
    const open = returns.find((r) => choice(r) === "book" && !canBook(slots[r.recall_id]));
    if (open) return setErr(slots[open.recall_id]?.auto === "looking" ? "Still looking for a free time for the next visit. A moment, please." : "Choose a day and time for the next visit, or press Not now.");
    if (due && !pay) return setErr(`Say how the ${money(due)} was paid, or press Not today.`);
    setBusy(true); setErr("");
    const now: typeof did = [];
    let at = "";   // what was being saved when it went wrong
    try {
      for (const r of returns) {
        const c = choice(r), s = slots[r.recall_id]; if (c === "later") continue;
        at = "The next visit was not booked. ";
        const b = await api(`/recalls/${r.recall_id}/schedule`, { body: c === "use" ? { appointment_id: r.other_appointment_id } : { starts_at: new Date(s.at).toISOString(), provider_id: s.provider } });
        now.push({ text: c === "use" ? `${dayWords(r.other_starts_at)}, ${clock(r.other_starts_at)} counts as the visit the doctor asked for.` : `Booked ${dayWords(s.at)}, ${clock(new Date(s.at).toISOString())}.` });
        const odd = (b?.late ? " It is later than the doctor asked, so the physicians were told." : "") + alsoThen(b);
        if (odd) now.push({ text: odd.trim(), warn: true });
      }
      if (due && pay && pay !== "later") {
        at = "The payment was not recorded. ";
        payment.current ||= crypto.randomUUID();      // pressed again after a lost answer, it is the same payment
        await api(`/patients/${x.patient_id}/payments`, { body: { payment_id: payment.current, amount: Number(due), method: pay } });
        now.push({ text: `Took ${money(due)}, ${pay}.`, receipt: payment.current }); payment.current = ""; setPay("");
      }
      at = "";
    } catch (e) { setErr(at + errText(e)); }
    setDid((d) => [...d, ...now]);
    await load();
    if (now.length) await again();      // the page shows the visit that was booked. Not otherwise: a page corrected meanwhile must be seen before it is printed (print() says so)
    if (!at) await print();
    setBusy(false);
  };
  const receipt = async (p: string) => { setBusy(true); setErr(""); await api(`/payments/${p}/receipt`).then((r) => paper(<Receipt r={r} />)).catch((e) => setErr(errText(e))); setBusy(false); };
  const Pick = ({ on, set, children }: { on: boolean; set: () => void; children: React.ReactNode }) => <button type="button" aria-pressed={on} disabled={busy} onClick={() => { setErr(""); set(); }}>{children}</button>;

  return <section className="card checkout" aria-label={`Check out ${name}`} data-testid="checkout">{sheet}
    <TryAgain what="Could not look up what is left to do: the next visit and the copay." err={lost} again={load} />
    <TryAgain what="The list of doctors did not load." err={noDoctors} again={loadDoctors} />
    {did.length > 0 && <ul className="did" role="status" data-testid="did">{did.map((d, i) => <li key={i} className={d.warn ? "warn" : "ok"}>{d.text} {d.receipt && <button type="button" className="mini" disabled={busy} onClick={() => void receipt(d.receipt!)}>Print receipt</button>}</li>)}</ul>}
    {returns.map((r) => { const c = choice(r), set = (v: Choice) => setHow((h) => ({ ...h, [r.recall_id]: v }));
      return <div className="part" key={r.recall_id} data-testid="next-visit"><h2>Next visit</h2><div>
        <p><b>{r.reason || "follow-up"}</b> <span className="muted">wanted by {dayWords(`${r.due_on}T12:00`)}</span></p>
        {r.other_appointment_id && <p>Already booked: {dayWords(r.other_starts_at)}, {clock(r.other_starts_at)} ({r.other_reason ?? "visit"}).</p>}
        {c === "book" && slots[r.recall_id] && <div className="row"><BookingTime due={r.due_on} limit={r.late_after} slot={slots[r.recall_id]} set={(s) => { setErr(""); setSlots((all) => ({ ...all, [r.recall_id]: { ...all[r.recall_id], ...s } })); }} providers={doctors} /></div>}
        {c === "later" && <p className="muted">It stays on the list of return visits to book.</p>}
        <div className="row picks">{r.other_appointment_id && <Pick on={c === "use"} set={() => set("use")}>That one is it</Pick>}{(r.other_appointment_id || c === "later") && <Pick on={c === "book"} set={() => set("book")}>Book this time</Pick>}<Pick on={c === "later"} set={() => set("later")}>Not now</Pick></div>
      </div></div>; })}
    {due && <div className="part" data-testid="to-pay"><h2>To pay today</h2><div><p><b>{money(due)}</b> copay</p>
      <div className="row picks" role="group" aria-label="How was it paid?">{METHODS.map((m) => <Pick key={m} on={pay === m} set={() => setPay(m)}>{cap(m)}</Pick>)}<Pick on={pay === "later"} set={() => setPay("later")}>Not today</Pick>
        <a className="btn mini" href={link(`/patient?id=${x.patient_id}#account`)}>Another amount</a></div></div></div>}
    <div className="part"><h2>To take home</h2><div>
      <div className="row"><button className="primary" disabled={busy || (!x && !lost)} onClick={() => void finish()}>{booking() ? "Book, print and finish" : todo ? "Print and finish" : "Print"}</button>
        {printed && !todo && <a className="btn" href={link("/patients")}>Back to the list</a>}</div>
      {err && <p className="bad" role="alert">{err}</p>}</div></div>
  </section>;
}
