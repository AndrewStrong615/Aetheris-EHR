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

/** print: writes down and prints the take-home page; true when it came out. name: who it is. here: this is today's visit and nothing was printed yet, so they are standing there; otherwise (an old
 *  visit, a second sheet) nothing is booked or asked unless it is pressed. again: reads the page anew; false: more has changed in it than the visit that was booked. */
export function CheckOut({ id, name, print, here, again }: { id: string; name: string; print: () => Promise<boolean>; here: boolean; again: () => Promise<boolean> }) {
  const [x, setX] = useState<any>(null), [lost, setLost] = useState(""), [doctors, setDoctors] = useState<Doctor[]>([]), [noDoctors, setNoDoctors] = useState("");
  const [slots, setSlots] = useState<Record<string, Slot>>({}), [how, setHow] = useState<Record<string, Choice>>({});
  const [pay, setPay] = useState<(typeof METHODS)[number] | "later" | "">(here ? "" : "later");
  const [busy, setBusy] = useState(false), [err, setErr] = useState(""), [did, setDid] = useState<{ text: string; warn?: boolean; receipt?: string }[]>([]);
  const payment = useRef(""), { print: paper, paper: sheet } = usePaper();
  const load = () => api(`/encounters/${id}/checkout`).then((r) => {
    setX(r); setLost("");
    const tomorrow = ymd(new Date(Date.now() + 864e5));
    setSlots((s) => Object.fromEntries(r.returns.map((v: any) => [v.recall_id, s[v.recall_id] ?? { at: `${tomorrow}T09:00`, provider: v.provider_id ?? "", auto: "looking" }])));
    return r;
  }).catch((e) => { setLost(errText(e)); return null; });
  const loadDoctors = () => api<Doctor[]>("/providers").then((d) => { setDoctors(d); setNoDoctors(""); }).catch((e) => setNoDoctors(errText(e)));
  useEffect(() => { void load(); void loadDoctors(); }, []);
  const unsaved = useRef(""); unsaved.current = pay && pay !== "later" && x?.copay_due ? `The ${money(x.copay_due)} from ${name} is not recorded yet: that happens with the button "Print and finish". Leave anyway?` : "";
  useEffect(() => askBeforeLeaving(() => unsaved.current), []);

  const returns = (x?.returns ?? []) as any[], due = x?.copay_due, ask = !due && Number(x?.copay_open) > 0 ? x.copay_open : null, todo = returns.length > 0 || due || ask;
  // A visit that stands in the book already may be the one the doctor asked for: then nobody has answered yet, or the patient would have two.
  const choice = (r: any): Choice | "" => how[r.recall_id] ?? (!here ? "later" : r.other_appointment_id ? "" : "book"), booking = returns.some((r) => ["book", "use"].includes(choice(r)));
  const finish = async () => {
    if (busy) return;
    if (returns.some((r) => !choice(r))) return setErr("Say whether the visit that is booked already is the one the doctor asked for.");
    const open = returns.find((r) => choice(r) === "book" && !canBook(slots[r.recall_id]));
    if (open) return setErr(slots[open.recall_id]?.auto === "looking" ? "Still looking for a free time for the next visit. A moment, please." : "Choose a day and time for the next visit, or press Not now.");
    if (due && !pay) return setErr(`Say how the ${money(due)} was paid, or press Not today.`);
    setBusy(true); setErr("");
    const now: typeof did = [];
    let what = "", stored: (r: any) => boolean = () => false, bad: any = null;   // what was being saved when it went wrong, and how the server's own list shows that it was stored all the same
    try {
      for (const r of returns) {
        const c = choice(r), s = slots[r.recall_id]; if (c === "later") continue;
        what = "the next visit"; stored = (n) => !n.returns.some((y: any) => y.recall_id === r.recall_id);
        const b = await api(`/recalls/${r.recall_id}/schedule`, { body: c === "use" ? { appointment_id: r.other_appointment_id } : { starts_at: new Date(s.at).toISOString(), provider_id: s.provider } });
        now.push({ text: c === "use" ? `${dayWords(r.other_starts_at)}, ${clock(r.other_starts_at)} counts as the visit the doctor asked for.` : `Booked ${dayWords(s.at)}, ${clock(new Date(s.at).toISOString())}.` });
        const odd = (b?.late ? " It is later than the doctor asked, so the physicians were told." : "") + alsoThen(b);
        if (odd) now.push({ text: odd.trim(), warn: true });
      }
      if (due && pay && pay !== "later") {
        what = "the payment"; stored = (n) => !n.copay_due;
        payment.current ||= crypto.randomUUID();      // pressed again after a lost answer, it is the same payment
        await api(`/patients/${x.patient_id}/payments`, { body: { payment_id: payment.current, amount: Number(due), method: pay, copay_of: id } });
        now.push({ text: `Took ${money(due)}, ${pay}.`, receipt: payment.current }); payment.current = ""; setPay("");
      }
    } catch (e) { bad = e; }
    setDid((d) => [...d, ...now]);
    const n = await load();
    if (bad) {      // refused by the server = not stored, and it says why. No answer = look at what stands there now
      const refused = bad.status && bad.status < 500;
      if (refused) { setErr(`${what[0].toUpperCase()}${what.slice(1)} was not saved. ${errText(bad)}`); if (what === "the payment") { payment.current = ""; } }
      else setErr(`There was no answer while ${what} was being saved. ${n && stored(n) ? "It was stored: look below and press again for the rest." : n ? "It does not stand there yet: press again, it will not be stored twice." : "Nobody knows yet whether it was stored."}`);
      if (what === "the payment" && n && stored(n)) payment.current = "";
      if (now.length || n && stored(n)) await again();
    } else if (now.length && !await again()) setErr("The page for the patient has changed since it was opened, and it is not printed yet. Read it below, then press Print.");      // the doctor corrected the note meanwhile
    else await print();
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
        <div className="row picks">{r.other_appointment_id && <Pick on={c === "use"} set={() => set("use")}>That one is it</Pick>}{(r.other_appointment_id || c === "later") && <Pick on={c === "book"} set={() => set("book")}>{r.other_appointment_id ? "Book another one" : "Book it"}</Pick>}<Pick on={c === "later"} set={() => set("later")}>Not now</Pick></div>
      </div></div>; })}
    {due && <div className="part" data-testid="to-pay"><h2>To pay today</h2><div><p><b>{money(due)}</b> copay</p>
      <div className="row picks" role="group" aria-label="How was it paid?">{METHODS.map((m) => <Pick key={m} on={pay === m} set={() => setPay(m)}>{cap(m)}</Pick>)}<Pick on={pay === "later"} set={() => setPay("later")}>Not today</Pick>
        <a className="btn mini" href={link(`/patient?id=${x.patient_id}#account`)}>Another amount</a></div></div></div>}
    {ask && <div className="part" data-testid="to-ask"><h2>To pay today</h2><div><p><b>{money(ask)}</b> copay, and the account is not at zero: {Number(x.balance) < 0 ? `${money(-x.balance)} paid ahead` : Number(x.balance) > 0 ? `${money(x.balance)} owed from before` : "something is still open"}.</p>
      <div className="row"><a className="btn mini" href={link(`/patient?id=${x.patient_id}#account`)}>Look at the account</a></div></div></div>}
    <div className="part"><h2>To take home</h2><div>
      <div className="row"><button className="primary" disabled={busy || (!x && !lost)} onClick={() => void finish()}>{booking ? "Book, print and finish" : todo ? "Print and finish" : "Print"}</button>
        {!here && !todo && <a className="btn" href={link("/patients")}>Back to the list</a>}</div>
      {err && <p className="bad" role="alert">{err}</p>}</div></div>
  </section>;
}
