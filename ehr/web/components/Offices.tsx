"use client";
// One line of the Settings page for a practice with several offices (backend/app/offices.py). With one office it says so, and behind it stands only the form that adds a second one.
// With several: each office with its details and hours, and a table that says which doctor is where on which weekday, so that booking knows the place without asking.
import { useEffect, useState } from "react";
import { api, errText } from "@/lib/api";
import type { Days, Office, Offices as All } from "@/lib/offices";
import { Setting, useSaved } from "@/components/Setting";
import { inWords } from "@/components/ClinicHours";
import { Word } from "@/components/list/Rows";
import { Msg } from "@/components/Shell";
import type { Doctor } from "@/components/BookingTime";

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"], WEEK = [1, 2, 3, 4, 5, 6, 0];
const FIELDS = [["name", "Name, as patients call it", 40], ["phone", "Phone", 40], ["address_line", "Street", 120], ["city", "City", 60], ["state", "State (2 letters)", 2], ["zip", "ZIP", 10]] as const;
type Key = (typeof FIELDS)[number][0];
type M = { text: string; cls: string } | null;
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
const Boxes = ({ v, set }: { v: Partial<Record<Key, string | null>>; set: (k: Key, s: string) => void }) => <div className="boxes2">{FIELDS.map(([k, l, max]) => <label key={k}>{l}<input required={k === "name"} maxLength={max} value={v[k] ?? ""} onChange={(e) => set(k, k === "state" ? e.target.value.toUpperCase() : e.target.value)} /></label>)}</div>;

export function Offices({ said }: { said: (some: Office[]) => void }) {
  const [x, setX] = useState<All | null>(null), [docs, setDocs] = useState<Doctor[]>([]), [lost, setLost] = useState(""), [m, setM] = useState<M>(null), [busy, setBusy] = useState(false), [open, setOpen] = useState("");
  const [half, setHalf] = useState<Record<string, boolean>>({});      // which form holds something that is not saved
  const load = () => Promise.all([api<All>("/clinic/offices"), api<Doctor[]>("/providers")]).then(([a, d]) => { show(a); setDocs(d); setLost(""); }).catch((e) => setLost(errText(e)));
  const show = (a: All) => { setX(a); said(a.offices.length > 1 ? a.offices : []); };
  useEffect(() => void load(), []);
  const unsaved = Object.values(half).some(Boolean);
  useSaved(unsaved, "What you changed about your offices is not saved yet. Leave without saving it?");
  const mark = (k: string) => (on: boolean) => setHalf((h) => (!!h[k] === on ? h : { ...h, [k]: on }));
  const save: Save = async (path, method, body, text) => {
    if (busy) return false;
    setBusy(true); setM(null);
    try { show(await api<All>(path, { method, body })); setM({ text, cls: "ok" }); return true; } catch (e) { setM({ text: errText(e), cls: "bad" }); return false; } finally { setBusy(false); }
  };
  const all = x?.offices ?? [], several = all.length > 1, none = docs.filter((d) => !x?.plan[d.user_id]), toggle = (k: string) => () => { setM(null); setOpen(open === k ? "" : k); };
  return <Setting id="offices" name="Offices" says={x && (several ? all.map((o) => o.name).join(", ") : "One office.")} unsaved={unsaved} lost={lost} again={load}
    warn={several && none.length > 0 && `Nobody has said yet on which days ${none.map((d) => d.full_name).join(" and ")} ${none.length === 1 ? "is" : "are"} where: booking asks every time.`}>
    {x && <div data-testid="offices" className="offices">
      {several ? <><p className="muted sm">Every booking, visit, closed day and box of injection drugs belongs to one office. A patient has one chart in all of them, and calls, tasks and messages are seen everywhere.</p>
        {all.map((o) => <div key={o.office_id} className="thing" data-testid="office-row" data-office={o.name}><div className="w"><b>{o.name}</b><br /><span className="muted">{[o.address_line, o.city, o.phone].filter(Boolean).join(", ") || "No address yet"} · {o.hours ? inWords({ days: o.hours.days, lunch: o.hours.lunch }) : "the clinic’s opening hours"}</span></div><span className="s" />
          <Word act={{ label: open === o.office_id ? "Close" : "Change", aria: `${open === o.office_id ? "Close" : "Change"} ${o.name}`, run: toggle(o.office_id) }} />
          {open === o.office_id && <div className="more"><One key={o.office_id} o={o} busy={busy} save={save} mark={mark} gone={() => setOpen("")} /></div>}</div>)}
        <h3>Which doctor is where</h3>
        <Plan x={x} docs={docs} busy={busy} save={save} half={mark("plan")} /></> : <p className="muted sm">Does your practice have a second office? Then add it here: booking, the patient list, closed days and the drug stock will know which one is meant. With one office nothing changes.</p>}
      {open === "new" || !several ? <Add first={!all.length} busy={busy} save={save} half={mark("new")} done={() => setOpen("")} /> : <Word act={{ label: "Add an office", run: toggle("new") }} />}
      <Msg m={m} /></div>}</Setting>;
}
type Save = (path: string, method: "POST" | "PUT" | "PATCH", body: unknown, text: string) => Promise<boolean>;

function Add({ first, busy, save, half, done }: { first: boolean; busy: boolean; save: Save; half: (on: boolean) => void; done: () => void }) {
  const [v, setV] = useState<Partial<Record<Key, string>>>({}), [present, setPresent] = useState("");
  useEffect(() => half(!!present || Object.values(v).some(Boolean)), [v, present]);
  return <form data-testid="add-office" onSubmit={(e) => { e.preventDefault(); void save("/clinic/offices", "POST", { ...Object.fromEntries(Object.entries(v).filter(([, s]) => s)), name: v.name, ...(first ? { present } : {}) }, `${v.name} is added.${first ? ` Everything that is booked and in the drug stock so far is in ${present}.` : ""}`).then((ok) => { if (ok) { setV({}); setPresent(""); half(false); done(); } }); }}>
    {first && <label style={{ display: "block", marginBottom: 12 }}>What do you call the office you have now?<input required maxLength={40} value={present} placeholder="e.g. Plano" onChange={(e) => setPresent(e.target.value)} /></label>}
    <p className="sm" style={{ margin: "0 0 6px" }}><b>The new office</b></p><Boxes v={v} set={(k, s) => setV({ ...v, [k]: s })} />
    <div style={{ marginTop: 10 }}><button className="primary" disabled={busy}>Add this office</button></div></form>;
}

function One({ o, busy, save, mark, gone }: { o: Office; busy: boolean; save: Save; mark: (k: string) => (on: boolean) => void; gone: () => void }) {
  const [v, setV] = useState<Partial<Record<Key, string | null>>>(o), [days, setDays] = useState<Days | null>(o.hours?.days ?? null), [lunch, setLunch] = useState<[string, string] | null>(o.hours?.lunch ?? null);
  const body = Object.fromEntries(FIELDS.map(([k]) => [k, v[k]?.trim() || null]).filter(([k, s]) => s !== (o[k as Key] ?? null))), hours = days && { days, lunch: lunch?.[0] || lunch?.[1] ? lunch : null }, other = !same(hours, o.hours && { days: o.hours.days, lunch: o.hours.lunch ?? null });
  const about = mark(`about ${o.office_id}`), when = mark(`hours ${o.office_id}`);
  useEffect(() => { about(Object.keys(body).length > 0); when(other); });
  useEffect(() => () => { about(false); when(false); }, []);
  const set = (i: number, d: [string, string] | null) => setDays(days!.map((x, k) => (k === i ? d : x)));
  return <>
    <form onSubmit={(e) => { e.preventDefault(); if (Object.keys(body).length) void save(`/clinic/offices/${o.office_id}`, "PATCH", body, "Saved."); }}><Boxes v={v} set={(k, s) => setV({ ...v, [k]: s })} /><div style={{ margin: "10px 0 16px" }}><button disabled={busy || !Object.keys(body).length}>Save details</button></div></form>
    <form onSubmit={(e) => { e.preventDefault(); void save(`/clinic/offices/${o.office_id}/hours`, "PUT", { hours, was: o.hours }, `Opening hours of ${o.name} saved.`); }} style={{ display: "grid", gap: 8 }}>
      <span className="tray" role="group" aria-label={`Opening hours of ${o.name}`}><button type="button" aria-pressed={!days} onClick={() => { setDays(null); setLunch(null); }}>The clinic’s hours</button><button type="button" aria-pressed={!!days} onClick={() => days || setDays(o.hours?.days ?? [null, ...Array(5).fill(["09:00", "17:00"]), null])}>Its own hours</button></span>
      {days && WEEK.map((i) => { const d = days[i]; return <div key={i} className="row" style={{ gap: 10, minHeight: 36 }}><label className="row" style={{ width: 130, gap: 8 }}><input type="checkbox" checked={!!d} onChange={(e) => set(i, e.target.checked ? ["09:00", "17:00"] : null)} />{DAYS[i]}</label>
        {d ? <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><input type="time" required aria-label={`${o.name}, ${DAYS[i]} from`} value={d[0]} onChange={(e) => set(i, [e.target.value, d[1]])} style={{ width: 130 }} /> to <input type="time" required aria-label={`${o.name}, ${DAYS[i]} to`} value={d[1]} onChange={(e) => set(i, [d[0], e.target.value])} style={{ width: 130 }} /></span> : <span className="muted">closed</span>}</div>; })}
      {days && <div className="row" style={{ gap: 10 }}><span style={{ width: 130 }}>Lunch</span><span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><input type="time" aria-label={`${o.name}, lunch from`} required={!!lunch} value={lunch?.[0] ?? ""} onChange={(e) => setLunch([e.target.value, lunch?.[1] ?? ""])} style={{ width: 130 }} /> to <input type="time" aria-label={`${o.name}, lunch to`} required={!!lunch} value={lunch?.[1] ?? ""} onChange={(e) => setLunch([lunch?.[0] ?? "", e.target.value])} style={{ width: 130 }} /></span>{lunch ? <button type="button" className="mini" onClick={() => setLunch(null)}>No lunch</button> : <span className="muted sm">empty: no break</span>}</div>}
      <div><button disabled={busy || !other}>Save hours of {o.name}</button></div></form>
    <Word act={{ label: `Close ${o.name} for good`, run: async () => { if (confirm(`Close ${o.name} for good? Nobody can be booked there any more. What happened there stays on file.`) && await save(`/clinic/offices/${o.office_id}/close`, "POST", {}, `${o.name} is closed.`)) gone(); } }} /></>;
}

function Plan({ x, docs, busy, save, half }: { x: All; docs: Doctor[]; busy: boolean; save: Save; half: (on: boolean) => void }) {
  const [v, setV] = useState<Record<string, (string | null)[] | null>>({});      // only the doctors whose days were touched
  const of = (id: string) => (id in v ? v[id] : x.plan[id] ?? null), touched = docs.filter((d) => d.user_id in v && !same(v[d.user_id], x.plan[d.user_id] ?? null));
  useEffect(() => half(touched.length > 0), [touched.length]);
  const set = (id: string, i: number, to: string) => { const days = [...(of(id) ?? Array(7).fill(null))]; days[i] = to || null; setV({ ...v, [id]: days.some(Boolean) ? days : null }); };
  return <form data-testid="office-plan" onSubmit={async (e) => { e.preventDefault(); for (const d of touched) { const now = v[d.user_id]; if (!await save(`/clinic/offices/plan/${d.user_id}`, "PUT", { days: now, was: x.plan[d.user_id] ?? null }, "Saved. Booking knows the office from the day now.")) return; setV(({ [d.user_id]: _, ...rest }) => rest); } }}>
    <p className="muted sm">Booking fills in the office from this. Another one can still be chosen for a single booking. A doctor with no office on any day: the office is asked every time.</p>
    <div className="scroll"><table><thead><tr><th scope="col">Doctor</th>{WEEK.map((i) => <th key={i} scope="col">{DAYS[i].slice(0, 3)}</th>)}</tr></thead>
      <tbody>{docs.map((d) => <tr key={d.user_id}><th scope="row">{d.full_name}</th>{WEEK.map((i) => <td key={i}><select aria-label={`${d.full_name}, ${DAYS[i]}`} disabled={busy} value={of(d.user_id)?.[i] ?? ""} onChange={(e) => set(d.user_id, i, e.target.value)}><option value="">{of(d.user_id) ? "Nobody seen" : "Ask"}</option>{x.offices.map((o) => <option key={o.office_id} value={o.office_id}>{o.name}</option>)}</select></td>)}</tr>)}</tbody></table></div>
    <div style={{ marginTop: 10 }}><button disabled={busy || !touched.length}>Save days</button></div></form>;
}
