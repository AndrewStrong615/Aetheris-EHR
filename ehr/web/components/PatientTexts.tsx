"use client";
// One patient's text messages, for the front desk: both directions, and "No texts". It stands on the patient's page once there is something to say. There is no real sender yet, so the
// answer can be typed here in the patient's place (backend/app/reminders.py).
import { useEffect, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { clock, dateWords } from "@/lib/time";
import { Msg } from "@/components/Shell";

export function PatientTexts({ pid, onChange }: { pid: string; onChange?: () => unknown }) {
  const [t, setT] = useState<any>(null), [said, setSaid] = useState(""), [busy, setBusy] = useState(false), [m, setM] = useState<{ text: string; cls: string } | null>(null), [lost, setLost] = useState("");
  const load = () => api(`/patients/${pid}/texts`).then((x) => { setT(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), [pid]);
  const press = async (f: () => Promise<any>, tell: (r: any) => string) => { if (busy) return; setBusy(true); setM(null); try { setM({ text: tell(await f()), cls: "ok" }); onChange?.(); } catch (x) { setM({ text: errText(x), cls: "bad" }); } await load(); setBusy(false); };
  const answer = (x: string) => press(() => api(`/patients/${pid}/texts/answer`, { body: { said: x } }), (r) => { setSaid(""); return { confirmed: "The booking is confirmed.", cancelled: "The booking is cancelled, and the time is free for somebody else.", desk: "This is on the patient list for a person to read." }[r.result as string] ?? "Nothing else happens."; });
  if (lost) return <div className="box calm"><p className="muted sm">Text messages could not be loaded. <button type="button" className="word" onClick={load}>Try again</button></p></div>;
  if (!t || !t.on && !t.texts.length && !t.stop) return null;
  const n = t.texts.length, none = t.stop ? (t.stop === "wrong" ? "No texts: that number is somebody else's" : "No texts: they do not want any") : t.cannot ? `No texts: ${t.cannot}` : "";
  return <div className="box calm" data-testid="patient-texts"><details className="extras"><summary><h3>Text messages <span className="r">{none || (n ? `${n}` : "none yet")}</span></h3></summary>
    {n > 0 && <ol className="texts">{t.texts.map((x: any) => <li key={x.text_id} className={x.way}><p>{x.body}</p><span className="muted sm">{x.way === "in" ? "Patient" : "We"}, {dateWords(x.at)} {clock(x.at)}{x.state === "failed" ? " · did not arrive" : x.state === "open" ? " · nobody has read it yet" : x.result === "confirmed" ? " · confirmed" : x.result === "cancelled" ? " · cancelled the visit" : ""}</span></li>)}</ol>}
    {t.test && <form className="texttest" onSubmit={(e) => { e.preventDefault(); if (said.trim()) void answer(said); }}><label>Answer as the patient (test only)<input value={said} onChange={(e) => setSaid(e.target.value)} placeholder="YES, NO, or anything else" maxLength={1600} /></label><button type="submit" className="mini" disabled={busy || !said.trim()}>Send</button></form>}
    <Msg m={m} />
    {(t.stop ? t.stop !== "stop" : !t.cannot) && <button type="button" className="word" disabled={busy} onClick={() => void press(() => api(`/patients/${pid}/texts`, { method: "PUT", body: { on: !!t.stop } }), (r) => (r.stop ? "They get no more texts. Please call them before a visit." : "They get texts again."))}>{t.stop === "wrong" ? "The number is right" : t.stop ? "Send texts again" : "No more texts"}</button>}
    {(t.offers || !t.stop && !t.cannot) && <p className="muted sm" data-testid="offers">Offers by text: {t.offers ? `signed for on ${dateWords(t.offers)}` : "not signed for"}. <button type="button" className="word" disabled={busy} onClick={() => void press(() => api(`/patients/${pid}/offers`, { method: "PUT", body: { on: !t.offers } }), (r) => (r.offers ? "Noted. Please keep the signed paper." : "They get no more offers. Reminders go on."))}>{t.offers ? "They do not want offers any more" : "They have signed for offers"}</button></p>}
    {t.survey && <p className="muted sm">We have asked how the visit was. <a className="word" href={`${link("/feedback")}#${t.survey.split("#")[1]}`}>Answer as the patient (test only)</a></p>}
    {t.stop === "wrong" && <p className="muted sm">Somebody answered “wrong number” from it. Please ask the patient for the right one.</p>}
    {t.stop === "stop" && <p className="muted sm">They texted STOP. A text START from their phone turns the reminders on again.</p>}
  </details></div>;
}
