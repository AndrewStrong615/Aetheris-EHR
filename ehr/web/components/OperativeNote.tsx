"use client";
// The operative note: the form of the surgeon, and the signed note on paper (backend/app/surgery.py: problems, look_again, lines).
// What the chart knows stands in the boxes (day, place, anesthesia, diagnosis of this eye); what only the surgeon knows is never answered in advance: which lens, complications, what was done.
import { Fragment, useEffect, useState } from "react";
import { api, errText } from "@/lib/api";
import { axis, cylinder, power } from "@/lib/lens";
import { born } from "@/lib/people";
import { useUnsaved } from "@/lib/unsaved";
import { longDay } from "@/components/Paper";
import { Word } from "@/components/list/Rows";
import { Eye, type Implant, type Operation, type OpNote, type Surgeries } from "@/components/Surgery";

export const Tray = <T extends string>({ label, of, is, set, off }: { label: string; of: readonly (readonly [T, string])[]; is: T | null; set: (x: T) => void; off?: boolean }) =>
  <span className="tray" role="group" aria-label={label}>{of.map(([k, text]) => <button key={k} type="button" aria-pressed={is === k} disabled={off} onClick={() => set(k)}>{text}</button>)}</span>;

const KINDS_OF = ["Topical", "Topical with sedation", "Retrobulbar block", "Peribulbar block", "Sub-Tenon block", "Local", "Sedation", "General"], FROM: Record<string, string> = { topical: "Topical", block: "Block", sedation: "Sedation", general: "General" };
type Lens = "plan" | "box" | "other" | "none";
type F = { day: string; place: string; assistant: string; diagnosis: string; diagnosis_after: string; anesthesia: string; model: string; power: string; cylinder: string; axis: string; serial: string; description: string; complications: string; blood_loss: string; specimens: string; after: string; reason: string };
const str = (n: number | null | undefined) => (n == null ? "" : String(n));
const boxes = (x: Partial<Implant> | null | undefined) => ({ model: x?.model ?? "", power: str(x?.power), cylinder: str(x?.cylinder), axis: str(x?.axis), serial: x?.serial ?? "" });
/** The one press most operations need: it writes exactly these three. */
const SMOOTH = "No complications, no specimen, minimal blood loss";

export function WriteNote({ s, d, fix, close, load, saved }: { s: Operation; d: Surgeries; fix: boolean; close: () => void; load: () => Promise<unknown>; saved: (x: Surgeries) => void }) {
  const was = fix ? s.note!.content : null, of = d.facts?.lens[s.eye], box = of?.check && of.check.result !== "same" ? of.check : null, needsLens = s.has_lens;
  const ill = (d.facts?.problems ?? []).filter((p) => p.eye === s.eye || p.eye === "OU" || !p.eye).map((p) => p.description), known = s.kind === "cataract" ? ill.filter((x) => /cataract|nuclear scler/i.test(x)) : [];
  const [start] = useState<F>(() => ({ day: was?.day ?? (s.planned_on && s.planned_on <= d.today ? s.planned_on : ""), place: (was ? was.place : s.place) ?? "", assistant: was?.assistant ?? "", diagnosis: was?.diagnosis ?? known.join("; "), diagnosis_after: was?.diagnosis_after ?? "",
    anesthesia: was?.anesthesia ?? (s.center?.anesthesia ?? s.anesthesia ? FROM[(s.center?.anesthesia ?? s.anesthesia)!] : ""), ...boxes(was?.implant), description: was?.description ?? "", complications: was?.complications ?? "", blood_loss: was?.blood_loss ?? "", specimens: was?.specimens ?? "", after: was?.after ?? "", reason: "" }));
  const [f, setF] = useState(start), [lens, setLens] = useState<Lens | null>(was ? (was.implant ? "other" : was.no_implant ? "none" : null) : null), [went, setWent] = useState<"smooth" | "write" | null>(was ? "write" : null), [none, setNone] = useState(!!was?.no_complications);
  const [corrects] = useState(fix ? s.note!.version : null), [look, setLook] = useState<string[] | null>(null), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [from, setFrom] = useState("");
  const { mark, ask } = useUnsaved(), key = s.surgery_id, set = (x: Partial<F>) => { setF((y) => ({ ...y, ...x })); setLook(null); };
  const typed = JSON.stringify(f) !== JSON.stringify(start) || !was && (lens !== null || went !== null);
  useEffect(() => { mark(key, typed ? "This operative note is not signed yet. Leave and lose what you typed?" : ""); return () => mark(key, ""); }, [typed]);
  const n = { power: power(f.power), cylinder: cylinder(f.cylinder), axis: axis(f.axis) }, wrong = lens === "other" ? Object.values(n).find((x) => typeof x === "string") as string | undefined : undefined;
  const pick = (x: Lens) => { setLens(x); set(boxes(x === "plan" ? { ...of, serial: f.serial } as any : x === "box" ? { model: box!.model, power: box!.power, cylinder: box!.cylinder, serial: f.serial } : { serial: x === "other" ? f.serial : null })); };
  const mine = async () => { setErr("");
    try { const t = await api<{ text: string; on: string }>(`/surgeries/my-text/${s.kind}`); if (!f.description.trim() || confirm("Replace what you have typed under “What was done”?")) { set({ description: t.text }); setFrom(`Your text of ${longDay(t.on)}, from another patient. Read it and change what was different.`); } } catch (x) { setErr(errText(x)); } };
  const t = (x: string) => x.trim() || null;
  const sign = async () => {
    setBusy(true); setErr("");
    const smooth = went === "smooth", withLens = lens && lens !== "none";
    try {
      const x = await api<Surgeries>(`/surgeries/${s.surgery_id}/note`, { body: { rev: s.rev, day: f.day, place: t(f.place), assistant: t(f.assistant), diagnosis: f.diagnosis.trim(), diagnosis_after: t(f.diagnosis_after), anesthesia: f.anesthesia.trim(),
        implant: withLens ? { model: f.model.trim(), power: n.power, cylinder: n.cylinder, axis: n.axis, serial: t(f.serial) } : null, no_implant: lens === "none", description: f.description.trim(),
        no_complications: smooth || none, complications: smooth || none ? null : t(f.complications), blood_loss: smooth ? "minimal" : t(f.blood_loss), specimens: smooth ? "none" : t(f.specimens), after: t(f.after), reason: fix || s.earlier.length ? t(f.reason) : null, corrects, seen: look ?? [] } });
      mark(key, ""); saved(x);
    } catch (x: any) { if (x?.detail?.code === "look") setLook(x.detail.lines); else { setErr(errText(x)); setLook(null); if (x?.detail?.code === "changed") await load(); } }
    setBusy(false);
  };
  const missing = [!f.day && "the day", f.diagnosis.trim().length < 3 && "the diagnosis", f.anesthesia.trim().length < 3 && "the anesthesia", (needsLens || lens) && (!lens ? "the lens" : lens !== "none" && (!f.model.trim() || n.power === null) && "the lens with its power"), f.description.trim().length < 20 && "what was done",
    (!went || went === "write" && !none && !f.complications.trim()) && "complications", fix && f.reason.trim().length < 3 && "what is corrected"].filter(Boolean);
  const text = (k: keyof F, label: string, more: object = {}) => <label>{label}<input value={f[k]} maxLength={k.startsWith("diagnosis") ? 500 : 120} onChange={(e) => set({ [k]: e.target.value })} disabled={busy} {...more} /></label>;
  const area = (k: keyof F, label: string, rows: number) => <label>{label}<textarea value={f[k]} rows={rows} onChange={(e) => set({ [k]: e.target.value })} disabled={busy} /></label>;
  return <form className="opbody note" data-testid="note-form" onSubmit={(e) => { e.preventDefault(); void sign(); }}>
    <p className="muted">{fix ? "A correction. The note as it was signed stays on file." : <>Operative note, <Eye eye={s.eye} />. Only what the chart knows is filled in.</>}</p>
    <div className="fields three"><label>Day<input type="date" value={f.day} max={d.today} onChange={(e) => set({ day: e.target.value })} disabled={busy || fix} /></label>{text("place", "Where", { list: "places" })}{text("anesthesia", "Anesthesia", { list: "anesthesia", maxLength: 200 })}</div>
    <datalist id="places">{d.places.map((x) => <option key={x} value={x} />)}</datalist><datalist id="anesthesia">{KINDS_OF.map((x) => <option key={x} value={x} />)}</datalist>
    <div className="fields one1">{text("diagnosis", "Diagnosis before the operation", { list: "ill" })}</div><datalist id="ill">{[...new Set(ill)].map((x) => <option key={x} value={x} />)}</datalist>
    {(needsLens || lens || fix) && <fieldset><legend>Lens that was put in</legend>
      <div className="trayrow"><Tray label="Lens that was put in" is={lens} set={pick} off={busy} of={[...(of?.state === "stands" ? [["plan", `As planned: ${of.label}`] as const] : []), ...(box ? [["box", `The lens of the box: ${box.label}`] as const] : []), ["other", was?.implant ? "This lens" : "Another lens"], ["none", "No lens was put in"]]} /></div>
      {lens && lens !== "none" && <div className="fields five">{lens === "other" && <>{text("model", "Model on the box", { maxLength: 60, autoComplete: "off" })}{text("power", "Power", { maxLength: 12, inputMode: "text", autoComplete: "off" })}{text("cylinder", "Cylinder, if toric", { maxLength: 12, autoComplete: "off" })}{text("axis", "Axis, if toric", { maxLength: 4, autoComplete: "off" })}</>}{text("serial", "Serial number", { maxLength: 60, autoComplete: "off" })}</div>}
      {wrong && <p className="warn">{wrong}</p>}</fieldset>}
    {!needsLens && !lens && !fix && <div className="trayrow"><Word act={{ label: "A lens was put in", off: busy, run: () => pick("other") }} /></div>}
    <div>{area("description", "What was done", 9)}<div className="row between"><span className="muted small">{from}</span>{!fix && d.texts?.includes(s.kind) && <Word act={{ label: "Start from my last text", off: busy, run: mine }} />}</div></div>
    <fieldset><legend>How it went</legend><div className="trayrow"><Tray label="How it went" is={went} set={(x) => { setWent(x); setLook(null); }} off={busy} of={[["smooth", SMOOTH], ["write", "Write it down"]]} /></div>
      {went === "write" && <><label className="tick"><input type="checkbox" checked={none} onChange={(e) => { setNone(e.target.checked); setLook(null); }} disabled={busy} /> There were no complications</label>{!none && area("complications", "Complications, and what was done about them", 3)}
        <div className="fields">{text("blood_loss", "Blood loss")}{text("specimens", "Specimens", { maxLength: 500 })}</div></>}</fieldset>
    {area("after", "Plan: drops, shield, what to call about", 3)}
    <details><summary>Assistant, another diagnosis afterwards</summary><div className="fields">{text("assistant", "Assistant")}{text("diagnosis_after", "Diagnosis afterwards, if it is another one")}</div></details>
    {(fix || s.earlier.length > 0) && <div className="fields one1">{text("reason", fix ? "What is corrected?" : "Why is it written again? (the note before was taken back)", { maxLength: 300 })}</div>}
    {look && <div className="callout" role="alert" data-testid="look-again"><b>Please read this again before you sign.</b><ul>{look.map((x) => <li key={x}>{x}</li>)}</ul></div>}
    {err && <p className="bad" role="alert">{err}</p>}
    <div className="acts2"><button className="primary" disabled={busy || missing.length > 0 || !!wrong}>{busy ? "Signing..." : look ? "It is right, sign it" : fix ? "Sign the correction" : "Sign the operative note"}</button>
      <Word act={{ label: "Cancel", off: busy, run: () => { if (ask()) close(); } }} />{missing.length > 0 && <span className="muted small">Still missing: {missing.join(", ")}.</span>}</div>
  </form>;
}

/** The signed note as a sheet of paper, every page with the patient's name on it (paper.css). */
export function NotePaper({ n, s, p }: { n: OpNote; s: Operation; p: any }) {
  const name = `${p.first_name} ${p.last_name}`, who = `${name}, born ${born(p.dob)}`;
  return <article className="sheet" aria-label={`Operative note for ${name}`} data-testid="op-paper"><table className="frame"><thead><tr><td>Operative note · {who}</td></tr></thead><tbody><tr><td>
    <h1>Operative note</h1><p>Patient: <b>{who}</b></p>{n.version > 1 && n.reason && <p className="void">Corrected {longDay(dayOf(n.signed_at))}: {n.reason}</p>}
    <table className="plain"><tbody>{n.lines.map(([k, v]) => <tr key={k}><th>{k}</th><td style={{ whiteSpace: "pre-line" }}>{v}</td></tr>)}</tbody></table>
    <footer>Signed electronically by {n.by}, {longDay(dayOf(n.signed_at))}. Version {n.version}.</footer></td></tr></tbody><tfoot><tr><td /></tr></tfoot></table></article>;
}
const dayOf = (s: string) => new Date(s).toLocaleDateString("en-CA");
