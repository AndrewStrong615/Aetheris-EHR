"use client";
// Check out on one slip, above the take-home page (app/summary): the return visit the doctor asked for, the copay if it was not taken yet, and the paper. One press at the end books, records
// and prints. Nothing is answered in advance except the time of the visit, which is the first free one the doctor can accept and is agreed with the patient standing there. One line for each thing;
// its words open what can be changed in it (components/list/DESIGN.md).
import { useEffect, useRef, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { clock } from "@/lib/time";
import { usd } from "@/components/Account";
import { alsoThen, BookingTime, canBook, dayWords, slotBody, ymd, type Doctor, type Slot } from "@/components/BookingTime";
import { Receipt, usePaper } from "@/components/Paper";
import { TryAgain } from "@/components/TryAgain";

const METHODS = ["card", "cash", "check"] as const, cap = (s: string) => s[0].toUpperCase() + s.slice(1);
export const money = (x: any) => usd(x).replace(/\.00$/, "");
type Choice = "book" | "use" | "later";
const searching = (s?: Slot) => s?.auto === "looking" && !!s.provider;      // the doctor who asked for it may have left: then nobody searches, and somebody chooses

/** print: writes down and prints the take-home page; true when it came out. name: who it is. here: this is today's visit and nothing was printed yet, so they are standing there; otherwise (an old
 *  visit, a second sheet) nothing is booked or asked unless it is pressed. again: reads the page anew; false: more has changed in it than the visit that was booked. */
export function CheckOut({ id, name, print, here, again }: { id: string; name: string; print: () => Promise<boolean>; here: boolean; again: () => Promise<boolean> }) {
  const [x, setX] = useState<any>(null), [lost, setLost] = useState(""), [doctors, setDoctors] = useState<Doctor[]>([]), [noDoctors, setNoDoctors] = useState("");
  const [slots, setSlots] = useState<Record<string, Slot>>({}), [how, setHow] = useState<Record<string, Choice>>({}), [wide, setWide] = useState("");      // wide: the visit whose day and doctor are being changed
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
  const unsaved = useRef(""); unsaved.current = pay && pay !== "later" && x?.copay_due ? `The ${money(x.copay_due)} from ${name} is not recorded yet: that happens with the button "Take ${money(x.copay_due)} and print". Leave anyway?` : "";
  useEffect(() => askBeforeLeaving(() => unsaved.current), []);

  const returns = (x?.returns ?? []) as any[], due = x?.copay_due, ask = !due && Number(x?.copay_open) > 0 ? x.copay_open : null, todo = returns.length > 0 || due || ask;
  // A visit that stands in the book already may be the one the doctor asked for: then nobody has answered yet, or the patient would have two.
  const choice = (r: any): Choice | "" => how[r.recall_id] ?? (!here ? "later" : r.other_appointment_id ? "" : "book"), booking = returns.some((r) => ["book", "use"].includes(choice(r)));
  const finish = async () => {
    if (busy) return;
    if (returns.some((r) => !choice(r))) return setErr("Say whether the visit that is booked already is the one the doctor asked for.");
    const open = returns.find((r) => choice(r) === "book" && !canBook(slots[r.recall_id]));
    if (open) return setErr(searching(slots[open.recall_id]) ? "Still looking for a free time for the next visit. A moment, please." : "Choose a doctor, a day and a time for the next visit, or press Do not book now.");
    if (due && !pay) return setErr(`Say how the ${money(due)} was paid, or press Not today.`);
    setBusy(true); setErr("");
    const now: typeof did = [];
    let what = "", stored: (r: any) => boolean = () => false, bad: any = null;   // what was being saved when it went wrong, and how the server's own list shows that it was stored all the same
    try {
      for (const r of returns) {
        const c = choice(r), s = slots[r.recall_id]; if (c === "later") continue;
        what = "the next visit"; stored = (n) => !n.returns.some((y: any) => y.recall_id === r.recall_id);
        const b = await api(`/recalls/${r.recall_id}/schedule`, { body: c === "use" ? { appointment_id: r.other_appointment_id } : slotBody(s, r.reason) });
        now.push({ text: c === "use" ? `${dayWords(r.other_starts_at)}, ${clock(r.other_starts_at)}${r.other_office ? ` at ${r.other_office}` : ""} counts as the visit the doctor asked for.` : `Booked ${dayWords(s.at)}, ${clock(new Date(s.at).toISOString())}.` });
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
  // the button says everything it does
  const steps = [booking && "book", due && pay && pay !== "later" && `take ${money(due)}`, "print"].filter(Boolean) as string[], does = cap(steps.length > 2 ? `${steps[0]}, ${steps[1]} and print` : steps.join(" and "));
  const Pick = ({ on, set, children }: { on: boolean; set: () => void; children: React.ReactNode }) => <button type="button" aria-pressed={on} disabled={busy} onClick={() => { setErr(""); set(); }}>{children}</button>;

  return <section className="card checkout" aria-label={`Check out ${name}`} data-testid="checkout">{sheet}
    <TryAgain what="Could not look up what is left to do: the next visit and the copay." err={lost} again={load} />
    <TryAgain what="The list of doctors did not load." err={noDoctors} again={loadDoctors} />
    {did.length > 0 && <ul className="did" role="status" data-testid="did">{did.map((d, i) => <li key={i} className={d.warn ? "warn" : "ok"}>{d.text} {d.receipt && <button type="button" className="word" disabled={busy} onClick={() => void receipt(d.receipt!)}>Print receipt</button>}</li>)}</ul>}
    {returns.map((r) => { const c = choice(r), s = slots[r.recall_id], set = (v: Choice) => { setErr(""); setHow((h) => ({ ...h, [r.recall_id]: v })); }, looking = searching(s), ok = s && canBook(s), open = c === "book" && !!s && (!ok && !looking || wide === r.recall_id);
      const wanted = `${r.reason || "follow-up"}, wanted by ${dayWords(`${r.due_on}T12:00`)}`, doctor = doctors.find((d) => d.user_id === s?.provider)?.full_name;
      return <div className="part" key={r.recall_id} data-testid="next-visit">
        <div className="line"><div className="what">
          <b>{c === "book" && s ? looking ? "Looking for a free time…" : ok ? `Next visit ${dayWords(s.at)}, ${clock(new Date(s.at).toISOString())}` : s.provider ? "Next visit: choose a day" : "Next visit: choose a doctor" : c === "use" || !c ? `Booked already: ${dayWords(r.other_starts_at)}, ${clock(r.other_starts_at)}${r.other_office ? `, ${r.other_office}` : ""}` : "Next visit: not booked now"}</b>
          <span>{c === "book" && ok && doctor && !looking && `with ${doctor}, `}{c === "use" || !c ? `${r.other_reason ?? "visit"}. The doctor asked for: ${wanted}` : c === "later" ? `${wanted}. It stays on the list of return visits to book.` : wanted}</span></div>
          {r.other_appointment_id ? <span className="tray" role="group" aria-label="Is that the visit the doctor asked for?"><Pick on={c === "use"} set={() => set("use")}>That one is it</Pick><Pick on={c === "book"} set={() => set("book")}>Book another one</Pick><Pick on={c === "later"} set={() => set("later")}>Not now</Pick></span>
            : c === "later" ? <button type="button" className="word" disabled={busy} onClick={() => set("book")}>Book it</button>
            : open && ok ? <button type="button" className="word" onClick={() => setWide("")}>Done</button> : !open && <button type="button" className="word" disabled={busy || looking} aria-expanded={false} onClick={() => setWide(r.recall_id)}>Change<i className="tri" aria-hidden="true" /></button>}</div>
        {c === "book" && s && <div className={"row slot" + (open ? "" : " shut")}><BookingTime due={r.due_on} limit={r.late_after} reason={r.reason} slot={s} set={(n) => { setErr(""); if (open) setWide(r.recall_id); /* it never closes under somebody's hands */ setSlots((all) => ({ ...all, [r.recall_id]: { ...all[r.recall_id], ...n } })); }} providers={doctors} />
          {open && !r.other_appointment_id && <button type="button" className="word" disabled={busy} onClick={() => set("later")}>Do not book now</button>}</div>}
      </div>; })}
    {due && <div className="part" data-testid="to-pay"><div className="line"><div className="what"><b>{money(due)} copay</b>{!pay && <span>How was it paid? <a href={link(`/patient?id=${x.patient_id}#account`)}>Another amount</a></span>}{pay === "later" && <span>Nothing is recorded, it stays open.</span>}</div>
      <span className="tray" role="group" aria-label="How was it paid?">{METHODS.map((m) => <Pick key={m} on={pay === m} set={() => setPay(m)}>{cap(m)}</Pick>)}<Pick on={pay === "later"} set={() => setPay("later")}>Not today</Pick></span></div></div>}
    {ask && <div className="part" data-testid="to-ask"><div className="line"><div className="what"><b>{money(ask)} copay</b><span>The account is not at zero: {Number(x.balance) < 0 ? `${money(-x.balance)} paid ahead` : Number(x.balance) > 0 ? `${money(x.balance)} owed from before` : "something is still open"}.</span></div>
      <a className="word" href={link(`/patient?id=${x.patient_id}#account`)}>Look at the account</a></div></div>}
    <div className="end"><button className="primary big" disabled={busy || (!x && !lost)} onClick={() => void finish()}>{does}</button>
      {!here && !todo && <a className="word" href={link("/patients")}>Back to the list</a>}
      {err && <p className="bad" role="alert">{err}</p>}</div>
  </section>;
}
