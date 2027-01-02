"use client";
// "How was your visit?": the page behind the link in the text after a visit (backend/app/feedback.py). Nobody is signed in and nothing of the patient stands here, only the clinic's name and the day: somebody else may open the link.
//   - Two questions and a box, nothing chosen in advance, every one may be left out.
//   - Nobody reads it at once, and the page says so before anything is typed. "Worse", or words the server knows to be bad, make it say "call us now"; the doctors have it at once.
//   - EVERYBODY who has answered sees the same way to a public review, in the same words, whatever the answer was. Nothing is given for it. No review site is connected yet.
import { useEffect, useRef, useState } from "react";
import "@/components/checkin/checkin.css";
import "./feedback.css";
import { DEMO, detailText } from "@/lib/api";
import { demoApi } from "@/lib/demo";
import { RATING } from "@/lib/feedback";

type Shown = { clinic: string; phone: string | null; day: string; answered: boolean; review: boolean; urgent?: boolean };
const NO_ANSWER = "No connection right now. Nothing you typed is lost: please press Send again.";

async function ask(path: string, body: unknown): Promise<Shown> {
  if (DEMO) return demoApi("/feedback" + path, "POST", body, "");
  const stop = new AbortController(), t = setTimeout(() => stop.abort(), 20000);
  try {
    const r = await fetch("/api/feedback" + path, { method: "POST", credentials: "omit", cache: "no-store", referrerPolicy: "no-referrer", signal: stop.signal, headers: { "Content-Type": "application/json", "X-Requested-With": "aetheris" }, body: JSON.stringify(body) }).catch(() => null);
    const data = await r?.json().catch(() => null);
    if (!r || !data || r.status >= 500) throw new Error(NO_ANSWER);
    if (!r.ok) throw Object.assign(new Error(r.status === 422 ? "Please answer one of the questions first." : detailText(data.detail)), { status: r.status });
    return data;
  } finally { clearTimeout(t); }
}

export default function Feedback() {
  const key = useRef(""), [s, setS] = useState<Shown | null>(null), [lost, setLost] = useState(""), [say, setSay] = useState(""), [busy, setBusy] = useState(false), [form, setForm] = useState(true), [urgent, setUrgent] = useState(false);
  const [rating, setRating] = useState<number | null>(null), [worse, setWorse] = useState<boolean | null>(null), [words, setWords] = useState("");
  const open = async () => { setLost(""); key.current = location.hash.slice(1);      // behind the "#": a browser sends that to nobody, so it stands in no log
    try { const x = await ask("/open", { key: key.current.padEnd(20, "-").slice(0, 60) }); setS(x); setForm(!x.answered); } catch (x: any) { setLost(x.status === 404 ? "gone" : "line"); } };
  useEffect(() => { void open(); const f = () => location.reload(), back = (e: PageTransitionEvent) => { if (e.persisted) location.reload(); }; addEventListener("hashchange", f); addEventListener("pageshow", back); return () => { removeEventListener("hashchange", f); removeEventListener("pageshow", back); }; }, []);
  const send = async () => {
    if (busy) return; setBusy(true); setSay("");
    try { const x = await ask("/send", { key: key.current, rating, worse, words: words.trim() || null }); setS(x); setUrgent(urgent || !!x.urgent); setForm(false); setRating(null); setWorse(null); setWords(""); scrollTo(0, 0); } catch (x: any) { setSay(x.message); }
    setBusy(false);
  };
  const tel = s?.phone ? <a href={`tel:${s.phone.replace(/[^\d+]/g, "")}`}>{s.phone}</a> : null;
  return <main className="tablet feedback" data-testid={`feedback-${lost ? "lost" : !s ? "wait" : form ? "ask" : "done"}`}>
    <header><i className="logo" aria-hidden="true" /><span>{s?.clinic ?? "Your eye clinic"}</span></header>
    {lost === "line" && <section><h1>No connection</h1><p>The page cannot be reached right now.</p><button className="primary" onClick={() => void open()}>Try again</button></section>}
    {lost === "gone" && <section><h1>This link is not in use any more</h1><p>A link is good for 14 days. Is there something you want to tell us? Please call the clinic. In an emergency call 911.</p></section>}
    {s && form && <section><h1>{s.answered ? "Anything to add?" : "How was your visit?"}</h1><p>{s.answered ? "What you told us before is with us. This comes on top of it." : `You were here on ${s.day}. Answer what you like, it takes one minute.`}</p>
      {!s.answered && <fieldset className="rate"><legend>The visit was</legend><div className="tray" role="group" aria-label="The visit was">{[5, 4, 3, 2, 1].map((n) => <button key={n} type="button" aria-pressed={rating === n} onClick={() => setRating(rating === n ? null : n)}>{RATING[n]}</button>)}</div></fieldset>}
      <fieldset className="rate"><legend>Has anything with your eyes become worse since that visit?</legend><div className="tray" role="group" aria-label="Worse since that visit">{([["No", false], ["Yes", true]] as const).map(([t, x]) => <button key={t} type="button" aria-pressed={worse === x} onClick={() => setWorse(worse === x ? null : x)}>{t}</button>)}</div>
        {worse && <p className="now" role="alert"><b>Please call us now{tel && <>: {tel}</>}.</b> If you cannot reach us, go to an emergency room. Send this page as well.</p>}</fieldset>
      <label>{s.answered ? "What you want to add" : "What was good, what was not?"}<textarea rows={4} maxLength={1500} value={words} onChange={(e) => setWords(e.target.value)} /></label>
      <p className="small">We read this when the clinic is open, not right away. {tel && <>Something wrong with your eye? Call {tel}. </>}In an emergency call 911.</p>
      {say && <p className="wrong" role="alert">{say}</p>}
      <button className="primary" disabled={busy || (rating === null && worse === null && !words.trim())} onClick={() => void send()}>Send</button></section>}
    {s && !form && <section>{urgent && <p className="now" role="alert"><b>Please call us now{tel && <>: {tel}</>}.</b> Do not wait for us to read this. If you cannot reach us, go to an emergency room or call 911.</p>}
      <h1>Thank you</h1><p role="status">Your answer is with us.</p>{!urgent && <p>Something wrong with your eye? Do not wait for us{tel && <>: call {tel}</>}. In an emergency call 911.</p>}<button type="button" className="word" onClick={() => setForm(true)}>Add something</button>
      {s.review && <div className="review" data-testid="review"><h2>Would you like to tell others, too?</h2><p>You can also write a public review of the clinic. Everybody we ask gets this invitation, whatever the answer was. Nothing is given for it, and it changes nothing about your care.</p><p>Please do not write about your health there: everybody can read it, for a long time.</p><p className="small"><b>No review site is connected yet.</b> This is where the link will be.</p></div>}</section>}
  </main>;
}
