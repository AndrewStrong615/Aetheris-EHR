"use client";
// What patients write on their own page (GET /messages): one row for each patient and matter until somebody has answered, called, or said that no answer is needed. An answer nobody read comes back as a row, too.
// Words that may be urgent are on the doctors' call list by themselves and never here; the billing sees what is about a bill.
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText } from "@/lib/api";
import { minsSince, span } from "@/lib/time";
import { TryAgain } from "@/components/TryAgain";
import { Bubbles, type Msg, Write } from "@/components/Messages";
import { nameOf, type Act, type Item, type Source, Say } from "./Rows";

const LOOK = 60_000;
type Talk = { patient_id: string; about: "" | "bill"; first_name: string; last_name: string; dob: string; phone: string | null; waits: Msg[]; unread: Msg[]; before: Msg[]; seen: string; reach: boolean; at: string; late: boolean; unsure: boolean };
const short = (s: string) => (s.length > 90 ? s.slice(0, 88) + "…" : s);

export function useMessages(on: boolean): Source {
  const [rows, setRows] = useState<Talk[] | null>(null), [lost, setLost] = useState(""), [saving, setSaving] = useState(false), [msg, setMsg] = useState<{ text: string; cls: string } | null>(null), [open, setOpen] = useState(""), turn = useRef(0), typed = useRef(""), at = useRef(open); at.current = open;
  const load = (background = false) => { const n = ++turn.current; return api<Talk[]>("/messages", { background }).then((r) => { if (n !== turn.current) return; setRows(r); setLost("");
    // somebody else has dealt with it while an answer was being written here: what was typed is not thrown away in silence
    if (at.current && !r.some((x) => `${x.patient_id} ${x.about}` === at.current)) { setOpen(""); setMsg({ text: `A colleague has dealt with this message meanwhile.${typed.current.trim() ? ` You had written: “${typed.current.trim()}”` : ""}`, cls: "bad" }); } }).catch((x) => { if (n === turn.current) setLost(errText(x)); }); };
  useEffect(() => {
    if (!on) return;
    void load(); const back = () => void load(true), t = setInterval(back, LOOK);
    addEventListener("focus", back); return () => { clearInterval(t); removeEventListener("focus", back); };
  }, [on]);
  const over = async (x: Talk, how: string, said: string) => {
    if (saving) return;
    setSaving(true); setMsg(null);
    try { await api(`/patients/${x.patient_id}/messages/over`, { body: { about: x.about, seen: x.seen, how } }); setMsg({ text: said, cls: "ok" }); } catch (e) { setMsg({ text: errText(e), cls: "bad" }); }
    await load(); setSaving(false);
  };
  return { items: (rows ?? []).map((x): Item => {
    const who = `${x.first_name} ${x.last_name}`, key = `${x.patient_id} ${x.about}`, waits = x.waits.length > 0, off = saving || (!!open && open !== key), last = (waits ? x.waits : x.unread).at(-1)!;
    const answer: Act = { label: open === key ? "Close" : "Answer", aria: `${open === key ? "Close the answer to" : "Answer"} ${who}`, off, open: open === key, run: () => { if (open === key && typed.current && !confirm("Close it? What you typed and did not send is gone.")) return; setMsg(null); setOpen(open === key ? "" : key); } };
    const told: Act = { label: "Told by phone", aria: `${who} was told by phone`, off, run: () => over(x, "told", `${who} was told by phone.`) };
    return { key: `message ${key}`, pid: x.patient_id, p: x, testid: "message-row", group: "away", rank: x.unsure ? 0 : 1, at: x.at, time: minsSince(x.at)! < 1440 ? span(minsSince(x.at)) : `${Math.floor(minsSince(x.at)! / 1440)} d`, long: x.late, hot: x.unsure, what: waits ? `wrote: “${short(last.words)}”` : "has not read our answer",
      line: <>{waits ? x.waits.map((m) => <span key={m.id} className="what said">{m === x.waits[0] && (x.about ? "Wrote about the bill: " : "Wrote: ")}“{m.words}”</span>) : null}
        {x.unread.map((m) => <span key={m.id} className={waits ? "sub2" : "what said"}>{waits ? "Not read yet, tell them too" : "Has not read our answer"}: “{m.words}”</span>)}
        {x.unsure && <span className="sub2 warn">Did not say whether the eye is worse. {DEMO ? "If it may be, call now." : "If it may be, ask the doctors or call now."}</span>}
        {(!waits || !x.reach) && <span className="sub2">{x.reach ? "Please call" : "Cannot read an answer on the portal any more, please call"}: {x.phone ?? "no phone on file"}</span>}</>,
      act: waits && x.reach ? answer : told,
      menu: [...(waits && !DEMO ? [{ label: "Ask the doctors", aria: `Show the doctors what ${who} wrote`, off, run: () => over(x, "doctors", `The doctors see what ${who} wrote. Tell one yourself as well if it cannot wait.`) }] : []), ...(waits && x.reach ? [told] : []), ...(waits ? [{ label: "No answer needed", aria: `The message of ${who} needs no answer`, off, run: () => over(x, "nothing", `${nameOf(x)}: done.`) }] : [])],
      form: open === key && <>{x.before.length > 0 && <Bubbles of={x.before} name={x.first_name} />}<Write pid={x.patient_id} name={who} about={x.about} seen={x.seen} typed={typed} label={`To ${who}`} done={() => { at.current = ""; setOpen(""); setMsg({ text: `Sent to ${who}.`, cls: "ok" }); void load(); }} /></> };
  }), busy: !!open || saving, ready: !on || rows !== null || !!lost, lost: !!lost, head: on && <><Say m={msg} /><TryAgain what="Could not check what patients wrote on the portal." err={lost} again={() => load()} /></> };
}
