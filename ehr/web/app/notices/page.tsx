"use client";
// A short text from an administrator to a group of patients (backend/app/feedback.py): "we are closed on Monday". Reached from Settings. Only the test sender exists, nothing leaves this system.
// The groups are never made from a diagnosis: who got the text would say who is ill. An offer goes only to patients who signed for offers. The button says to how many it goes, and the server refuses another number.
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText, link, role } from "@/lib/api";
import { asText, GROUP } from "@/lib/feedback";
import { clock, dateWords } from "@/lib/time";
import { useSaved } from "@/components/Setting";
import { Loading, Msg, Shell } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";
import "./notices.css";

type Kind = "news" | "offer";
type Past = { notice_id: string; kind: Kind; who: string; words: string; planned: number; state: "going" | "done" | "stopped"; made_at: string; by: string; doctor: string | null; sent: number; failed: number };
type All = { possible: boolean; phone: boolean; clinic: { name: string; phone: string | null }; rows: Past[]; doctors: { user_id: string; full_name: string }[] };
type Reach = { ask: string; get: number; cannot: { why: string; n: number }[] };
const people = (n: number) => `${n.toLocaleString("en-US")} ${n === 1 ? "patient" : "patients"}`, LONGEST = 300;

export default function Notices() { return <Shell crumb={<><a href={link("/settings")}>Settings</a> / <b>Notices to patients</b></>}><Page /></Shell>; }

function Page() {
  const may = role() === "admin", [all, setAll] = useState<All | null>(null), [lost, setLost] = useState(""), [m, setM] = useState<{ text: string; cls: string } | null>(null), [busy, setBusy] = useState(false);
  const [kind, setKind] = useState<Kind | "">(""), [who, setWho] = useState(""), [doctor, setDoctor] = useState(""), [words, setWords] = useState(""), [unpaid, setUnpaid] = useState(false), [look, setLook] = useState<string[]>([]);
  const [reach, setReach] = useState<Reach | null>(null), [noReach, setNoReach] = useState(""), id = useRef("");
  const load = (background = false) => api<All>("/notices", { background }).then((x) => { setAll(x); setLost(""); }).catch((x) => { if (!background) setLost(errText(x)); });
  useEffect(() => { if (may) void load(); }, [may]);
  const going = !!all?.rows.some((x) => x.state === "going");
  useEffect(() => { if (!going) return; const t = setInterval(() => void load(true), 30_000); return () => clearInterval(t); }, [going]);
  const ask = kind && who && (who !== "doctor" || doctor) ? `kind=${kind}&who=${who}${who === "doctor" ? `&provider_id=${doctor}` : ""}` : "", now = useRef(ask); now.current = ask;
  const count = () => { const a = ask; setNoReach(""); return api<Omit<Reach, "ask">>(`/notices/reach?${a}`).then((r) => { if (now.current === a) setReach({ ...r, ask: a }); }).catch((x) => { if (now.current === a) setNoReach(errText(x)); }); };
  useEffect(() => { setLook([]); if (ask) void count(); }, [ask]);      // eslint-disable-line react-hooks/exhaustive-deps
  const text = words.trim(), r = reach?.ask === ask ? reach : null, ready = !!r?.get && text.length >= 10 && unpaid;
  useSaved(!!text, "The notice was not sent. Leave without sending it?");
  if (!may) return <p className="muted">An administrator writes these.</p>;
  if (!all) return <>{!lost && <Loading />}<TryAgain what="The notices could not be loaded." err={lost} again={() => load()} /></>;
  const send = async () => {
    if (busy || !r) return; setBusy(true); setM(null); id.current ||= crypto.randomUUID();      // one number for this notice: sent twice by mistake, it is still one
    try { await api("/notices", { body: { notice_id: id.current, kind, who, provider_id: who === "doctor" ? doctor : null, words: text, unpaid, planned: r.get, sure: look.length > 0 } });
      id.current = ""; setKind(""); setWho(""); setDoctor(""); setWords(""); setUnpaid(false); setLook([]); setM({ text: `On its way to ${people(r.get)}, between 9 AM and 7 PM, for 3 days at most. You can stop it below.`, cls: "ok" }); }
    catch (x: any) { if (x.detail?.look) setLook(x.detail.look); else { setM({ text: errText(x), cls: "bad" }); setLook([]); void count(); } }
    await load(true); setBusy(false);
  };
  const stop = async (x: Past) => { if (busy) return; setBusy(true); setM(null); try { await api(`/notices/${x.notice_id}/stop`, { body: {} }); setM({ text: "Stopped. Nobody else gets it.", cls: "ok" }); } catch (e) { setM({ text: errText(e), cls: "bad" }); } await load(true); setBusy(false); };
  const edit = (f: () => void) => { f(); setLook([]); setM(null); };
  return <>
    <div className="ph"><div><h1>Notices to patients</h1><div className="sub">One short text to many patients. Test only: no real message leaves this system.</div></div></div>
    {!all.possible ? <p className="callout">There is no real text message service yet, so nothing can be sent here.</p> : !all.phone ? <p className="callout">Patients need a number to call. Please enter the clinic&apos;s phone in <a href={link("/settings#clinic")}>Settings</a> first.</p> :
      <div className="card slip notice">
        <div className="part"><h3>What is it?</h3><span className="tray" role="group" aria-label="What is it?">{([["News of the clinic", "news"], ["An offer", "offer"]] as const).map(([t, k]) => <button key={k} type="button" aria-pressed={kind === k} onClick={() => edit(() => setKind(k))}>{t}</button>)}</span>
          {kind === "news" && <p className="muted sm">Hours, a closed day, a new phone number, a new doctor. Nothing that wants to sell something.</p>}
          {kind === "offer" && <p className="muted sm">Only patients who have signed that they want offers by text get it. That is noted on the patient&apos;s page, under Text messages.</p>}</div>
        <div className="part"><h3>Who gets it?</h3><span className="tray" role="group" aria-label="Who gets it?">{([["Everybody", "seen"], ["One doctor's", "doctor"], ["Not seen for a year", "away"]] as const).map(([t, k]) => <button key={k} type="button" aria-pressed={who === k} title={GROUP[k]} onClick={() => edit(() => setWho(k))}>{t}</button>)}</span>
          {who === "doctor" && <label>Which doctor<select value={doctor} onChange={(e) => edit(() => setDoctor(e.target.value))}><option value="">Choose</option>{all.doctors.map((d) => <option key={d.user_id} value={d.user_id}>{d.full_name}</option>)}</select></label>}
          {who && <p className="muted sm">{GROUP[who]}{who === "away" ? ", and no visit booked" : who === "doctor" ? ", seen in the last 3 years" : ""}. Groups by illness do not exist: who gets such a text would tell others who is ill.</p>}</div>
        <div className="part"><label><h3>What does it say?</h3><textarea rows={3} maxLength={LONGEST} value={words} onChange={(e) => edit(() => setWords(e.target.value))} placeholder="We are closed on Monday, January 18." /></label>
          {text && <><p className="muted sm">This is how it arrives ({LONGEST - words.length} letters left):</p><p className="texts"><span className="out" data-testid="preview">{asText(all.clinic, text)}</span></p></>}
          <label className="row"><input type="checkbox" checked={unpaid} onChange={(e) => edit(() => setUnpaid(e.target.checked))} /> No company pays the clinic for this message</label></div>
        {ask && <div className="part" data-testid="reach"><TryAgain what="Could not count who gets it." err={noReach} again={count} />{!r ? !noReach && <span className="muted">Counting...</span> : <><b>{r.get ? `${people(r.get)} get${r.get === 1 ? "s" : ""} it` : "Nobody of this group can get it"}</b>
          {r.cannot.length > 0 && <ul>{r.cannot.map((c) => <li key={c.why}>{people(c.n)}: {c.why}</li>)}</ul>}</>}</div>}
        {look.length > 0 && <div className="callout" role="alert" data-testid="look"><b>Please read it once more. Nothing was sent yet.</b><ul>{look.map((x) => <li key={x}>{x}</li>)}</ul></div>}
        <div className="endbar"><button type="button" className="primary" disabled={busy || !ready} onClick={() => void send()}>{r?.get ? `${look.length ? "Send it all the same" : "Send"} to ${people(r.get)}` : "Send"}</button></div>
      </div>}
    <Msg m={m} /><TryAgain what="The notices could not be loaded." err={lost} again={() => load()} />
    {all.rows.length > 0 && <div className="qlist one"><section><h2 className="grp">Sent before</h2><div className="rows">{all.rows.map((x) => <div key={x.notice_id} className="li note1" data-testid="notice-row"><span className="w"><b>“{x.words}”</b>
      <span className="sub2">{dateWords(x.made_at)} {clock(x.made_at)}, {x.by}. {x.kind === "offer" ? "Offer" : "News"}, {x.who === "doctor" ? `patients of ${x.doctor}` : GROUP[x.who].toLowerCase()}. {x.state === "going" ? `On its way: ${x.sent} of ${x.planned}` : x.state === "stopped" ? `Stopped after ${people(x.sent)}` : `Sent to ${people(x.sent)}`}{x.failed > 0 && `, ${x.failed} did not arrive`}.</span></span>
      {x.state === "going" && <span className="a"><button type="button" className="word" disabled={busy} aria-label={`Stop the notice “${x.words.slice(0, 40)}”`} onClick={() => void stop(x)}>Stop</button></span>}</div>)}</div></section></div>}
    {DEMO && <p className="muted sm">Demo: a notice stands at once on the pages of the made-up patients, under Text messages.</p>}
  </>;
}
