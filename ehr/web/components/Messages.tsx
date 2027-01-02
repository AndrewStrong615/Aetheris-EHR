"use client";
// What a patient and the clinic wrote to each other on the patient's own page (backend/app/portal_messages.py): the bubbles, the box to write in, and the conversation on the patient's chart.
// An answer names the newest message that stood on the screen (`seen`): one that came meanwhile is read first, and the server refuses it otherwise.
import { useEffect, useRef, useState } from "react";
import "./messages.css";
import { api, DEMO, errText, link } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { ago } from "@/lib/messages";

export type Msg = { id: string; theirs: boolean; by: string | null; about: string; words: string; at: string; eye: boolean | null; settled: string | null; doctors: boolean; read_at: string | null; told_at: string | null; taken_back: boolean };
export type Talk = { messages: Msg[]; reach: boolean; was_read?: boolean };
const SETTLED: Record<string, string> = { answered: "answered", nothing: "no answer needed", told: "told by phone", doctors: "asked the doctors" };
/** What became of a message, in a few words. */
const became = (m: Msg) => m.taken_back ? "taken back" : m.theirs ? [m.eye && "says that something is new or worse", m.doctors ? (DEMO ? "a call, first in the list" : "on the doctors’ list") : m.settled ? SETTLED[m.settled] : "waits for an answer"].filter(Boolean).join(", ") : m.read_at ? "read" : m.told_at ? "told by phone" : "not read yet";

export function Bubbles({ of, name, back }: { of: Msg[]; /** the patient */ name: string; /** takes one of ours back */ back?: (m: Msg) => unknown }) {
  return <ul className="talk">{of.map((m) => <li key={m.id} className={`${m.theirs ? "theirs" : "ours"}${m.taken_back ? " gone" : ""}`} data-testid="bubble"><p>{m.words}</p>
    <small>{m.theirs ? name : m.by} · {ago(m.at)}{m.about === "bill" && " · about a bill"} · {became(m)}{back && !m.theirs && !m.taken_back && <> <button type="button" className="word" aria-label={`Take back: ${m.words.slice(0, 60)}`} onClick={() => back(m)}>Take back</button></>}</small></li>)}</ul>;
}

/** One box and one button. What is typed stays until it has gone; the same words sent again after a lost answer are one message. */
export function Write({ pid, name, about = "", seen, task, start = "", label, typed, done, close }: { pid: string; name: string; about?: string; /** the newest message on the screen */ seen: string | null; task?: string; start?: string; label: string; /** hears what stands in the box, so that it is not lost with the row */ typed?: { current: string }; done: (t: Talk) => unknown; close?: () => void }) {
  const [words, setWords] = useState(start), [busy, setBusy] = useState(false), [err, setErr] = useState(""), knew = useRef(seen), one = useRef({ id: "", words: "" });
  const open = useRef(""); open.current = words.trim() && words !== start ? words : ""; if (typed) typed.current = open.current;
  useEffect(() => askBeforeLeaving(() => (open.current ? `Your message to ${name} is not sent yet. Leave without it?` : "")) as () => void, [name]);
  const send = async () => {
    const w = words.trim(); if (!w || busy) return;
    if (knew.current !== seen) { knew.current = seen; return setErr("Something was written here meanwhile. Read it above, then press again."); }
    if (one.current.words !== w) one.current = { id: crypto.randomUUID(), words: w };
    setBusy(true); setErr("");
    try { const t = await api<Talk>(`/patients/${pid}/messages`, { body: { message_id: one.current.id, words: w, about, seen, task_id: task } }); setWords(""); open.current = ""; done(t); } catch (x) { setErr(errText(x)); }
    setBusy(false);
  };
  return <form className="writebox" onSubmit={(e) => { e.preventDefault(); void send(); }}><label>{label}<textarea autoFocus={!!close} rows={3} maxLength={1000} value={words} onChange={(e) => setWords(e.target.value)} /></label>
    {err && <p className="bad" role="alert">{err}</p>}
    <div className="words"><button className="primary mini" disabled={busy || !words.trim()}>{busy ? "Sending..." : "Send"}</button>{close && <button type="button" className="word" onClick={() => { if (!open.current || confirm("Your words are not sent yet. Close without them?")) close(); }}>Cancel</button>}
      <span className="muted">{name} reads it on the portal and gets a notice that something is there.</span></div></form>;
}

/** On the patient's chart, in the portal's box: one line, the conversation behind it. */
export function Conversation({ pid, name, calm }: { pid: string; name: string; calm?: boolean }) {
  const [t, setT] = useState<Talk | null>(null), [open, setOpen] = useState(false), [about, setAbout] = useState<"" | "bill" | null>(null), [err, setErr] = useState(""), [say, setSay] = useState("");
  const load = () => api<Talk>(`/patients/${pid}/messages`).then((x) => { setT(x); setErr(""); }).catch((x) => setErr(errText(x)));
  const back = async (m: Msg) => { if (!confirm(m.read_at ? "The patient has read this already. Take it back, and have the front desk call?" : "Take this message back? The patient does not see it any more.")) return;
    try { const r = await api<Talk>(`/patients/${pid}/messages/${m.id}/take-back`, { method: "POST" }); setT(r); setErr(""); setSay(r.was_read ? "Taken back. The patient had read or heard it: the front desk has an urgent call to make." : "Taken back. What it had answered waits again."); } catch (x) { setErr(errText(x)); void load(); } };
  const newest = (a: string) => t?.messages.filter((m) => m.about === a).at(-1)?.id ?? null, step = calm ? "word" : "link";
  return <div className="line"><div className="what"><h3>Messages</h3>
    {open && t && <>{t.messages.length ? <Bubbles of={t.messages} name={name} back={back} /> : <div className="muted">Nothing was written yet</div>}
      {about !== null ? <Write key={about} pid={pid} name={name} about={about} seen={newest(about)} label={about ? `To ${name}, about a bill` : `To ${name}`} done={(r) => { setT(r); setAbout(null); setSay("Sent."); }} close={() => setAbout(null)} />
        : t.reach ? <div className="words"><button type="button" className={step} onClick={() => { setSay(""); setAbout(""); }}>Write a message</button>{t.messages.some((m) => m.about) && <button type="button" className={step} onClick={() => { setSay(""); setAbout("bill"); }}>Write about the bill</button>}</div> : <div className="muted">No message can reach this patient now. Please call.</div>}</>}
    {say && <div className="muted" role="status">{say}</div>}{err && <div className="bad" role="alert">{err} <button type="button" className={step} onClick={() => void load()}>Try again</button></div>}</div>
    <div className="acts"><button type="button" className={step} aria-expanded={open} onClick={() => { if (!open) void load(); else if (about !== null && !confirm("Close the messages? What you typed and did not send is gone.")) return; setAbout(null); setSay(""); setOpen(!open); }}>{open ? "Close" : "Show messages"}</button></div></div>;
}
