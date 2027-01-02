"use client";
// A patient books, moves or cancels their own visit (backend/app/online_booking.py). One question on the page at a time.
//   - Before any time is shown: "is something new or worse with your eyes?" A yes books nothing. The doctors have it at once, and the page says "call us now".
//   - Only times that are free stand here. When somebody else was quicker, the page says so and shows the times anew.
//   - What cannot be done here is said as "please call us", without a reason.
import { Fragment, type ReactNode, useEffect, useRef, useState } from "react";
import { dateWords } from "@/lib/time";

export type Offer = { on: boolean; may: Record<string, string>; keep: string[]; choices: Choice[]; wanted: boolean; phone: boolean };
type Choice = { what: string; kind: "return" | "checkup" | "glasses"; due: string | null; doctor: string | null };
type Slot = { at: string; time: string; provider: string; doctor: string; office_id?: string | null; office?: string | null; city?: string | null };      // office: only in a practice with several
type Days = { days: { day: string; times: Slot[] }[]; later: string | null };
type Visit = { id: string; on: string; time: string; doctor: string; office?: string | null };
type Ask = (method: string, path: string, body?: unknown) => Promise<any>;
export const NOTHING: Offer = { on: false, may: {}, keep: [], choices: [], wanted: false, phone: false };

const NAME = { return: "Your return visit", checkup: "An eye exam", glasses: "Glasses or contact lenses" };
const there = (s: Slot) => !s.office ? "" : (s.city && s.city.toLowerCase() !== s.office.toLowerCase() ? `${s.office}, ${s.city}` : s.office);
const long = (d: string) => `${new Date(d + "T12:00:00").toLocaleDateString("en-US", { weekday: "long" })}, ${dateWords(d)}`;

/** visit: the one that is changed; without it a new one is booked. was: its time as the server knows it. done: what the first page says then. */
export function Booking({ offer, visit, ask, failed, say, setSay, tel, now, back, done }: { offer: Offer; visit: Visit | null; ask: Ask; failed: (x: any) => void; say: string; setSay: (s: string) => void; tel: ReactNode; now: ReactNode; back: () => void; done: (said: string) => void }) {
  const was = visit ? offer.may[visit.id] : "", only = offer.choices.length === 1 ? offer.choices[0] : null;
  const [step, setStep] = useState<"change" | "cancel" | "worse" | "call" | "what" | "times" | "sure">(visit ? "change" : "worse"), [choice, setChoice] = useState<Choice | null>(only), [got, setGot] = useState<Days | null>(null), [from, setFrom] = useState("");
  const [slot, setSlot] = useState<Slot | null>(null), [words, setWords] = useState(""), [busy, setBusy] = useState(false), [today, setToday] = useState(false), id = useRef(crypto.randomUUID()), top = useRef<HTMLHeadingElement>(null);
  const call = tel ? <>call us: {tel}</> : "call us", wrong = say && <p className="wrong" role="alert">{say}</p>;
  useEffect(() => { scrollTo(0, 0); top.current?.focus(); }, [step]);
  const run = async (f: () => Promise<unknown>) => { if (busy) return; setBusy(true); setSay(""); try { await f(); } catch (x: any) { failed(x); } setBusy(false); };
  const find = async (what: string, start = "") => { const d: Days = await ask("GET", `/times?what=${what}${start ? `&start=${start}` : ""}`); setGot(d); setFrom(start); setStep("times"); return d; };
  const what = visit?.id ?? choice?.what ?? "";
  const worse = () => run(async () => { await ask("POST", "/book/worse", { message_id: id.current }); setToday(false); setStep("call"); });
  const fine = () => (what ? run(() => find(what)) : Promise.resolve(setStep("what")));
  const book = () => run(async () => {
    if (!slot) return;
    const b = { at: slot.at, provider: slot.provider, worse: false, ...(slot.office_id ? { office: slot.office_id } : {}) }, where = there(slot) ? ` Please come to our ${there(slot)} office.` : "";
    try {
      if (visit) { await ask("POST", `/visits/${visit.id}/move`, { ...b, was }); done(`Your visit is now on ${long(slot.at.slice(0, 10))}, ${slot.time}.${where}`); return; }
      const r = await ask("POST", "/book", { ...b, what, words: choice?.kind === "return" ? "" : words.trim() });
      if (!r.booked) { setToday(r.call === "today"); setStep("call"); return; }
      done(`Your visit is booked: ${long(slot.at.slice(0, 10))}, ${slot.time}.${where}`);
    } catch (x: any) { if (x.status !== 409) throw x; const d = await find(what, from); setSlot(null); if (!d.days.length) return done(`${x.message} This is how your visits stand now.`); setSay(x.message); }      // somebody was quicker: the times as they are now. None left: perhaps it was booked and the answer got lost
  });
  const cancel = () => run(async () => { await ask("POST", `/visits/${visit!.id}/cancel`, { was }); done("Your visit is cancelled."); });
  const head = (t: string) => <h1 ref={top} tabIndex={-1}>{t}</h1>, out = (to: () => void) => <button type="button" className="word back" disabled={busy} onClick={() => { setSay(""); to(); }}>Back</button>;
  const at = visit && <p><b>{long(visit.on)}, {visit.time}</b><br />with {visit.doctor}{visit.office && <><br />{visit.office}</>}</p>;

  if (step === "call") return <section data-testid="b-call">{out(back)}{head("Please call us")}
    {today ? <p className="now" role="alert"><b>Please call us today{tel && <>: {tel}</>}.</b> If it gets worse, call at once.</p> : now}
    <p>{visit ? "Your visit was not changed." : "No visit was booked."} The doctors can read what you told us, but do not wait for an answer here.</p></section>;
  if (step === "change") return <section data-testid="b-change">{out(back)}{head("Your visit")}{at}{wrong}
    <button type="button" className="primary" disabled={busy} onClick={() => setStep("worse")}>Choose another time</button>{offer.keep.includes(visit!.id) ? <p className="small">Your doctor wanted this visit soon. To cancel it, please {call}.</p> : <button type="button" className="word" disabled={busy} onClick={() => setStep("cancel")}>Cancel this visit</button>}</section>;
  if (step === "cancel") return <section data-testid="b-cancel">{out(() => setStep("change"))}{head("Cancel this visit?")}{at}{wrong}
    <p>Something new or worse with your eye? Then do not cancel, {call}.</p>
    <button type="button" className="primary" disabled={busy} onClick={() => void cancel()}>{busy ? "One moment..." : "Yes, cancel it"}</button><button type="button" className="word" disabled={busy} onClick={back}>Keep my visit</button></section>;
  if (step === "worse") return <section data-testid="b-worse">{out(visit ? () => setStep("change") : back)}{head("Is something new or worse with your eyes?")}{wrong}
    <p>For example pain, flashes, new floaters, a shadow, redness, or you see less.</p>
    <div className="picks2"><button type="button" disabled={busy} onClick={() => void worse()}>Yes</button><button type="button" disabled={busy} onClick={() => void fine()}>No</button></div></section>;
  if (step === "what") return <section data-testid="b-what">{out(() => setStep("worse"))}{head("What is the visit for?")}{wrong}
    <div className="card">{offer.choices.map((c) => <button key={c.what} type="button" className="rowb" disabled={busy} onClick={() => { setChoice(c); void run(() => find(c.what)); }}><span><b>{NAME[c.kind]}</b><small>{[c.due && `your doctor wants to see you around ${dateWords(c.due)}`, c.doctor && `with ${c.doctor}`].filter(Boolean).join(", ")}</small></span><i className="tri" aria-hidden="true" /></button>)}</div></section>;
  if (step === "times") return <section data-testid="b-times">{out(() => setStep(visit || only ? "worse" : "what"))}{head("Choose a time")}{choice && <p>{NAME[choice.kind]}</p>}{wrong}
    {got?.days.length ? <div className="card">{got.days.map((d, i) => <details key={d.day} className="res" name="day" open={i === 0}><summary><span><b>{long(d.day)}</b><small>{d.times.length === 1 ? "1 time" : `${d.times.length} times`}, {d.times[0].time}{d.times.length > 1 && ` to ${d.times.at(-1)!.time}`}</small></span></summary>
      {[...new Set(d.times.map(there))].map((o) => <Fragment key={o || "one"}>{o && <p data-testid="b-office"><b>At {o}</b></p>}<div className="slots">{d.times.filter((t) => there(t) === o).map((t) => <button key={t.at} type="button" disabled={busy} onClick={() => { setSay(""); setSlot(t); setStep("sure"); }}>{t.time}</button>)}</div></Fragment>)}</details>)}
      {(got.later || from) && <div className="end">{from ? <button type="button" className="word" disabled={busy} onClick={() => void run(() => find(what))}>First days</button> : <span />}{got.later && <button type="button" className="word" disabled={busy} onClick={() => void run(() => find(what, got.later!))}>Later days</button>}</div>}</div>
      : <p>There is no free time here that fits. Please {call}.</p>}
    {!!got?.days.length && <p className="small">Nothing that suits you? Please {call}.</p>}</section>;
  return <section data-testid="b-sure">{out(() => setStep("times"))}{head(visit ? "Move your visit?" : "Book this visit?")}{wrong}
    {slot && <p><b>{long(slot.at.slice(0, 10))}, {slot.time}</b><br />{choice && `${NAME[choice.kind]}, `}with {slot.doctor}{there(slot) && <><br />at our <b>{there(slot)}</b> office</>}</p>}{visit && <p className="small">Instead of {long(visit.on)}, {visit.time}.</p>}
    {!visit && choice && choice.kind !== "return" && <label className="one">What is it about? You may leave this empty.<input maxLength={150} value={words} onChange={(e) => { setSay(""); setWords(e.target.value); }} /></label>}
    <button type="button" className="primary" disabled={busy} onClick={() => void book()}>{busy ? "One moment..." : visit ? "Move my visit" : "Book it"}</button></section>;
}
