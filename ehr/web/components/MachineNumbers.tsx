"use client";
// The eye pressure out of the pressure machine's own file, so that nobody types it over (app/machine_routes.py reads the file and stores nothing).
// A file that is plainly this patient's, from today, fills the EMPTY boxes at once: the technician sees the numbers and saves them like typed ones.
// Anything else (no name in the file, another day, a box that holds a number already) is a card first: what the file says, what is not sure, one tick, one
// press. A file that names somebody else is refused by the server and gives no number.
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText } from "@/lib/api";

type Eye = { value: number | null; text: string } | null;
export type Machine = { source: string; eyes: Record<"OD" | "OS", Eye>; other: string[]; doubts: string[]; token: string | null; checked?: boolean };
const EYES = [["OD", "iop_od", "Right eye"], ["OS", "iop_os", "Left eye"]] as const;
/** box -> the file's number */
export const numbers = (m: Machine | null) => Object.fromEntries(EYES.flatMap(([e, k]) => (m?.token && m.eyes[e]?.value != null ? [[k, String(m.eyes[e]!.value)]] : [])));
/** What stands under a pressure box: where the number in it comes from, if it is a file's. */
export function FromMachine({ m, k, v, f }: { m: Machine | null; k: string; v: string; f: any }) {
  const e = k.slice(-2).toUpperCase() as "OD" | "OS", now = numbers(m)[k];
  const text = now && v.trim() === now ? `${m!.source}: ${m!.eyes[e]!.text}` : v.trim() && v.trim() === String(f?.[k] ?? "") ? f?.[`machine_${k.slice(-2)}`] : "";
  return text ? <span className="src" style={{ display: "block", margin: "5px 2px 0" }} data-testid={`from-${k}`}>From the machine: {text}{now && v.trim() === now ? ". Not saved yet" : ""}</span> : null;
}

export function MachineNumbers({ id, name, v, fill, off, onCard }: { id: string; name: string; v: Record<string, string>; fill: (m: Machine) => void; off: boolean; /** a file is being read, or waits for an answer */ onCard: (is: "" | "reading" | "card") => void }) {
  const [m, setM] = useState<Machine | null>(null), [msg, setMsg] = useState(""), [busy, setBusy] = useState(false), [sure, setSure] = useState(false), input = useRef<HTMLInputElement>(null), card = useRef<HTMLDivElement>(null);
  const now = useRef(v); now.current = v;
  const is = busy ? "reading" : m?.token ? "card" : ""; useEffect(() => onCard(is), [is]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (m) card.current?.scrollIntoView({ block: "nearest" }); }, [m]);
  if (DEMO) return null;
  const held = (x: Machine) => Object.entries(numbers(x)).filter(([k, n]) => (now.current[k] ?? "").trim() && now.current[k].trim() !== n);
  async function look(file?: File) {
    if (!file || busy) return;
    setM(null); setMsg(""); setSure(false); setBusy(true);
    try {
      const x = await api<Machine>(`/encounters/${id}/machine-file`, { raw: file, type: "application/octet-stream" });
      if (x.token && !x.doubts.length && !held(x).length) { fill(x); if (x.other.length || EYES.some(([e]) => x.eyes[e]?.value == null)) setMsg(said(x)); }
      else setM(x);
    } catch (x: any) { setMsg(x?.status ? errText(x) : "No answer from the server. Nothing was read: choose the file again, or type the numbers."); }
    finally { setBusy(false); }
  }
  const said = (x: Machine) => [...EYES.filter(([e]) => x.eyes[e]?.value == null).map(([e, k, label]) => `${label}: ${x.eyes[e]?.text ?? "nothing in the file"}.${(now.current[k] ?? "").trim() ? ` ${now.current[k].trim()} stays in its box.` : ""}`), x.other.length ? `Also in the file, not taken: ${x.other.join(", ")}.` : ""].filter(Boolean).join(" ");
  const replaced = m ? held(m) : [];
  return (
    <div style={{ margin: "14px 0" }} data-testid="machine">
      <div className="row"><input ref={input} type="file" hidden accept=".xml,text/xml,application/xml" data-testid="machine-file" onChange={(e) => { void look(e.target.files?.[0]); e.target.value = ""; }} />
        <button className="mini" disabled={off || busy} onClick={() => input.current?.click()}>{busy ? "Reading…" : "Read the pressure machine's file"}</button>
        {msg && <span className="sm" role="status" data-testid="machine-msg">{msg}</span>}</div>
      {m && <div className="callout" role="alert" style={{ marginTop: 10 }} ref={card} data-testid="machine-card">
        <b>{m.token ? "Look at this file before its numbers are used" : "No pressure can be taken from this file"}</b>
        <div>{m.source}</div>
        {EYES.map(([e, k, label]) => <div key={e}><span className={"eyeb " + e.toLowerCase()} aria-hidden="true">{e}</span> {label}: {m.eyes[e]?.value != null ? <><b>{m.eyes[e]!.value} mmHg</b> <span className="muted sm">({m.eyes[e]!.text})</span></> : m.eyes[e]?.text ?? "nothing in the file"}
          {replaced.some(([x]) => x === k) ? <b className="warn"> The box holds {v[k]}.</b> : m.token && m.eyes[e]?.value == null && v[k]?.trim() ? <b className="warn"> {v[k].trim()} stays in its box.</b> : null}</div>)}
        {m.other.length > 0 && <div className="muted sm">Also in the file, not taken: {m.other.join(", ")}.</div>}
        {m.doubts.map((d) => <div key={d} className="warn">{d}</div>)}
        {m.token && m.doubts.length > 0 && <label className="row" style={{ marginTop: 8 }}><input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} /> I checked: this is {name}'s measurement for this visit</label>}
        <div className="row" style={{ marginTop: 10 }}>
          {m.token && <button className="primary mini" disabled={off || (m.doubts.length > 0 && !sure)} onClick={() => { fill({ ...m, checked: sure }); setM(null); }}>{replaced.length ? "Use the file's numbers instead" : "Use these numbers"}</button>}
          <button className="mini" onClick={() => setM(null)}>{m.token ? "Do not use them" : "Close"}</button></div>
      </div>}
    </div>);
}
