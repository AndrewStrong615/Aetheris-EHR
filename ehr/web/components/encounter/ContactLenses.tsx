"use client";
// Contact lenses (backend/app/contact_lenses.py): tried, prescribed, corrected and renewed by the physician of the visit. One quiet line on the visit and the chart; whoever has nothing to do with
// contact lenses never sees it. The physician types what the lens box says. Nothing is taken out of the dictation, from the glasses or from the other eye's power.
import { useEffect, useRef, useState } from "react";
import "./lenses.css";
import { api, errText, link, role } from "@/lib/api";
import { askBeforeLeaving, noRepeat } from "@/lib/keys";
import { dateWords } from "@/lib/time";
import { whenFree } from "@/lib/urgent";
import { useReturn } from "@/lib/useReturn";
import { TryAgain } from "@/components/TryAgain";
import { EyeB } from "./Header";

const KEYS = ["brand", "bc", "dia", "sph", "cyl", "axis", "add"] as const;
type Key = (typeof KEYS)[number];
export type LensEye = Record<Key, string>;
export type LensRow = { rx_id: string; encounter_id: string; final: boolean | null; withdrawn: boolean; replacement: string | null; notes: string | null; expires_on: string; created_at: string; reason: string | null; by: string | null; mine: boolean;
  standing: { state: string | null; on: string | null; visit: string | null }; on: string; signed: boolean; od: LensEye | null; os: LensEye | null; powers: [string, string] };
type Answer = { rows: LensRow[]; lenses: Record<string, { bc: string[]; dia: string[]; replacement: string }>; mixed: boolean };
type Side = "od" | "os";
type Form = { od: LensEye; os: LensEye; final: boolean | null; replacement: string; notes: string; reason: string; /** the day of the lenses it was filled in from */ from: string };

export const REPLACED: Record<string, string> = { day: "every day", "2 weeks": "every 2 weeks", month: "every month", quarter: "every 3 months", year: "once a year" };
const SIDE = { od: "right eye", os: "left eye" }, BOX: Record<Key, string> = { brand: "Lens", bc: "Base curve", dia: "Diameter", sph: "Power", cyl: "Cylinder", axis: "Axis", add: "Add" };
const NO_EYE: LensEye = { brand: "", bc: "", dia: "", sph: "", cyl: "", axis: "", add: "" }, NEW: Form = { od: NO_EYE, os: NO_EYE, final: null, replacement: "", notes: "", reason: "", from: "" };
const some = (e: LensEye) => KEYS.some((k) => e[k].trim());
/** What these lenses are worth today, in words. */
export const lensWorth = (r: { final: boolean | null; expires_on: string; standing?: { state: string | null; on: string | null } }): string => ({
  open: r.final ? "counts once the visit is signed" : "lenses to try, no prescription", trial: "lenses to try, no prescription", withdrawn: "withdrawn", back: "taken back", newer: `there is a newer one, of ${dateWords(r.standing?.on ?? "")}`, expired: `expired ${dateWords(r.expires_on)}`,
  again: "the later one was withdrawn: not printed until the physician says that this one is right", held: "the note was corrected afterwards: not printed until the physician says that it is still right", unsigned: "typed at the visit, never confirmed as a prescription" }[r.standing?.state ?? ""] ?? `good until ${dateWords(r.expires_on)}`);
const Eyes = ({ r }: { r: LensRow }) => <div className="cl-eyes">{(["od", "os"] as Side[]).map((s, i) => <div key={s}><EyeB eye={s.toUpperCase()} /> {r[s] ? <><b>{r[s]!.brand}</b> <span className="num">{r.powers[i]}</span> <span className="muted">base curve {r[s]!.bc || "?"}, diameter {r[s]!.dia || "?"}</span></> : <span className="muted">no lens</span>}</div>)}</div>;
const more = (r: LensRow) => [r.replacement && `New lenses ${REPLACED[r.replacement]}`, r.notes].filter(Boolean).join(". ");
/** Words that say that this visit is about fitting or prescribing contact lenses. Only whether the empty line is offered: "contact lens wearer" alone is no reason, and the menu always has it. */
export const aboutLenses = (t: string) => /\b(?:contact lens(?:es)?|contacts|cls?) (?:re-?fit|fit|trial|prescription|rx|exam|evaluation|renew|refill|check|follow)|\b(?:re-?fit|fitt?(?:ed|ing)?|trials?|renew|prescri|wants?|interested in|try|trying|new|update[ds]?|order(?:ed)?)\b[^.]{0,30}\b(?:contact lens|contacts\b)/i.test(t);

/** `visit`: on the visit, where its own physician writes them. Without it: what is on file, on the chart. */
export function ContactLenses({ pid, visit, about, show, turn, glasses, writing, boxed }: { pid: string; visit?: { id: string; open: boolean; mine: boolean }; /** words of this visit that may speak of a fitting */ about?: string; /** counts up when "Contact lenses" is pressed in the menu */ show?: number;
  /** read again when it changes */ turn?: unknown; /** today's glasses numbers, to look at */ glasses?: { od?: string | null; os?: string | null }; /** a form is open: it holds the signature */ writing?: (on: boolean) => void; /** a card of its own, on the staff's patient page */ boxed?: boolean }) {
  const [d, setD] = useState<Answer | null>(null), [lost, setLost] = useState(""), [f, setF] = useState<Form | null>(null), [act, setAct] = useState<"withdraw" | null>(null), [why, setWhy] = useState("");
  const [busy, setBusy] = useState(false), [err, setErr] = useState(""), [look, setLook] = useState<string[] | null>(null), [seen, setSeen] = useState(false);
  const n = useRef(0), at = useRef(0), hand = useRef(new Set<string>()), was = useRef<string | null>(null), box = useRef<HTMLElement>(null), first = useRef<HTMLInputElement>(null);
  const load = (background = false) => { const k = ++n.current; return api<Answer>(`/patients/${pid}/contact-lenses${visit ? `?visit=${visit.id}` : ""}`, { background }).then((x) => whenFree(() => { if (k === n.current) { setD(x); setLost(""); } }), (x) => { if (k === n.current && !background) setLost(errText(x)); }); };
  useEffect(() => { void load(); }, [pid, visit?.id, turn]);   // eslint-disable-line react-hooks/exhaustive-deps
  useReturn(() => void load(true));
  const begin = (from?: LensRow, final: boolean | null = null, reason = "") => { setErr(""); setLook(null); setAct(null); hand.current = new Set(); was.current = here?.rx_id ?? null;
    setF(from ? { od: from.od ?? NO_EYE, os: from.os ?? NO_EYE, final, replacement: from.replacement ?? "", notes: from.notes ?? "", reason, from: from.encounter_id === visit?.id ? "" : from.on } : NEW); };
  const here = visit && d?.rows.find((r) => r.encounter_id === visit.id), last = d?.rows.find((r) => r.encounter_id !== visit?.id && r.signed && !r.withdrawn), can = !!visit?.mine, signed = !!visit && !visit.open;
  useEffect(() => { if (show && d && can) { setSeen(true); if (!f && !here && !last) begin(); setTimeout(() => box.current?.scrollIntoView({ block: "center" })); } }, [show, !!d]);   // eslint-disable-line react-hooks/exhaustive-deps
  const fits = !!about && aboutLenses(about);
  useEffect(() => { if (fits) setSeen(true); }, [fits]);      // once it is there, it does not go away under somebody's finger
  useEffect(() => { writing?.(!!f || !!act); }, [!!f, !!act]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (f) first.current?.focus({ preventScroll: true }); }, [!!f]);
  useEffect(() => askBeforeLeaving(() => (f && (some(f.od) || some(f.os)) ? "The contact lenses you are writing are not saved. Leave and lose them?" : "")), [f]);
  if (!d) return <TryAgain what="The contact lenses could not be loaded." err={lost} again={() => load()} />;
  if (!visit ? !d.rows.length : !f && !here && (signed || !last) && !(can && visit.open && seen)) return null;
  // the row this form was begun on is not the newest one any more: another window wrote, and its numbers must not be written over with the older ones in these boxes
  const moved = (!!f || !!act) && was.current !== (here?.rx_id ?? null);
  const shut = () => { setF(null); setAct(null); setWhy(""); setLook(null); setErr(""); };
  const send = async (body: object) => {
    if (busy || moved) return;
    setBusy(true); setErr(""); n.current++;
    try { const x = await api<Answer>(`/encounters/${visit!.id}/contact-lenses`, { body: { was: f || act ? was.current : here?.rx_id ?? null, ...body } }); setD(x); shut(); }
    catch (x: any) { const c = x?.detail?.code; if (c === "look") { at.current = performance.now(); setLook(x.detail.lines); } else { setLook(null); setErr(errText(x)); if (c === "changed") await load(); } }
    setBusy(false);
  };
  const eye = (e: LensEye) => (some(e) ? e : null);
  const save = () => { if (look && performance.now() - at.current < 700) return;      // the second half of a double click has read nothing
    void send({ act: "write", od: eye(f!.od), os: eye(f!.os), final: f!.final, replacement: f!.replacement || null, notes: f!.notes.trim() || null, reason: signed ? f!.reason.trim() : null, seen: look ?? [] }); };
  const set = (x: Partial<Form>) => { setF({ ...f!, ...x }); setLook(null); setErr(""); };
  const type = (s: Side, k: Key, v: string) => {
    const e = { ...f![s], [k]: v }, x: Partial<Form> = { [s]: e };
    if (k === "bc" || k === "dia") hand.current.add(s + k);
    if (k === "brand") {      // another lens: the sizes and the schedule of the one before go, only what was typed in this form stays; a lens that is made in one size brings it along
      const lens = listed(v);
      for (const z of ["bc", "dia"] as const) if (!hand.current.has(s + z)) e[z] = lens?.[z].length === 1 ? lens[z][0] : "";
      const all = [v, f![s === "od" ? "os" : "od"].brand].filter((y) => y.trim()).map((y) => listed(y)?.replacement ?? "");
      if (!hand.current.has("replacement")) x.replacement = all.length && all.every((y) => y === all[0]) ? all[0] : "";
    }
    set(x);
  };
  const listed = (name: string) => Object.entries(d.lenses).find(([x]) => x.toLowerCase() === name.trim().toLowerCase())?.[1];
  const made = (s: Side, z: "bc" | "dia") => listed(f![s].brand)?.[z] ?? [];
  const says = (s: Side) => `${SIDE[s]} ${some(f![s]) ? [f![s].brand, f![s].sph, f![s].cyl && `${f![s].cyl} x ${f![s].axis}`, f![s].add && `add ${f![s].add}`].map((x) => x.trim()).filter(Boolean).join(" ") : "no lens"}`;
  const ok = !!f && !moved && (some(f.od) || some(f.os)) && f.final !== null && (!signed || f.reason.trim().length > 2);
  const step = (text: string, press: () => void, id: string) => <button type="button" className="word" disabled={busy} data-testid={id} onKeyDown={noRepeat} onClick={(e) => { if (e.detail < 2) press(); }}>{text}</button>;
  const field = (s: Side, k: Key) => <label key={k} className={"cl-" + k}><span>{BOX[k]}</span><input ref={s === "od" && k === "brand" ? first : undefined} value={f![s][k]} aria-label={`${BOX[k]}, ${SIDE[s]}`} autoComplete="off" spellCheck={false} maxLength={k === "brand" ? 60 : 20} list={k === "brand" ? "cl-lenses" : k === "bc" || k === "dia" ? `cl-${s}-${k}` : undefined} onChange={(e) => type(s, k, e.target.value)} /></label>;
  const r = here ?? last ?? d.rows[0], newest = visit ? r : d.rows.find((x) => x.final && [null, "held", "again"].includes(x.standing.state)) ?? d.rows[0], others = visit ? [] : d.rows.filter((x) => x !== newest);
  const print = (x: LensRow) => x.standing.state === null && x.final && <a className="word" href={link(`/contacts?id=${x.encounter_id}`)} data-testid="lenses-print">Print</a>;
  const recent = (x: LensRow) => Date.now() - Date.parse(x.on) < 180 * 864e5;
  return <section ref={box} className={"clens" + (visit ? " on-visit" : boxed ? " box" : "")} aria-label="Contact lenses" data-testid="contact-lenses">
    <div className="cl-head"><h3>Contact lenses</h3>
      {newest && <span className="muted">{newest !== here && visit ? `${newest.final === false ? "Tried" : "Prescribed"} on ${dateWords(newest.on)}, ` : !visit ? `${dateWords(newest.on)}, ` : ""}<span className={["held", "again"].includes(newest.standing.state ?? "") ? "warn" : ""} data-testid="lenses-worth">{lensWorth(newest)}</span></span>}
      {!f && !act && <span className="choices cl-steps">
        {newest && (!visit || here) && !d.mixed && print(newest)}
        {can && visit!.open && !here && (last && !d.mixed ? <>{step(last.final === false ? "Prescribe these" : "Renew", () => begin(last, true), "lenses-renew")}{step("Write new ones", () => begin(), "lenses-write")}</> : step("Prescribe", () => begin(), "lenses-write"))}
        {can && here && !here.withdrawn && here.final !== null && <>
          {signed && ["held", "again"].includes(here.standing.state ?? "") && step("Still right", () => void send({ act: "still right" }), "lenses-right")}
          {signed && here.final === false && here.standing.state === "trial" && recent(here) && step("Prescribe these", () => begin(here, true, "The trial lenses are right."), "lenses-final")}
          {!["newer", "expired"].includes(here.standing.state ?? "") && step(signed ? "Correct" : "Change", () => begin(here, here.final), "lenses-change")}
          {step(signed ? "Withdraw" : "Take back", () => (signed ? (setErr(""), (was.current = here.rx_id), setAct("withdraw")) : void send({ act: "withdraw" })), "lenses-withdraw")}</>}
        {can && here?.withdrawn && (visit!.open || recent(here)) && step("Write new ones", () => begin(), "lenses-write")}
      </span>}</div>
    {newest && !newest.withdrawn && <><Eyes r={newest} />{more(newest) && <div className="muted small">{more(newest)}</div>}</>}
    {d.mixed && <p className="warn small">Two people may share this chart: check whose lenses these are.</p>}
    {act && <div className="cl-why"><label>Why does this prescription not count any more?<input autoFocus maxLength={300} value={why} onChange={(e) => setWhy(e.target.value)} /></label>
      <button type="button" disabled={busy || moved || why.trim().length < 3} data-testid="lenses-withdraw-yes" onClick={() => void send({ act: "withdraw", reason: why.trim() })}>Withdraw the prescription</button>{step("Keep it", shut, "lenses-keep")}</div>}
    {f && <form data-testid="lenses-form" onSubmit={(e) => { e.preventDefault(); if (ok && !look) save(); }}>
      {f.from && <p className="cl-from" data-testid="lenses-from"><b>Filled in from {dateWords(f.from)}. Check every number.</b> {step("Empty the boxes", () => set({ od: NO_EYE, os: NO_EYE, replacement: "", notes: "", from: "" }), "lenses-empty")}</p>}
      {(["od", "os"] as Side[]).map((s) => <fieldset key={s} className={"cl-row " + s} data-testid={"lenses-" + s}><legend><EyeB eye={s.toUpperCase()} /> <span className="sr">{SIDE[s]}</span></legend>{KEYS.map((k) => field(s, k))}
        {(["bc", "dia"] as const).map((z) => <datalist key={z} id={`cl-${s}-${z}`}>{made(s, z).map((x) => <option key={x} value={x} />)}</datalist>)}</fieldset>)}
      <datalist id="cl-lenses">{Object.keys(d.lenses).map((x) => <option key={x} value={x} />)}</datalist>
      <p className="muted small cl-hint">{f.od.brand.trim() && !some(f.os) ? step("Same lens for the left eye, without its power", () => { hand.current.delete("osbc"); hand.current.delete("osdia"); set({ os: { ...NO_EYE, brand: f.od.brand, bc: f.od.bc, dia: f.od.dia } }); }, "lenses-same") : "An eye without a lens stays empty."}
        {(glasses?.od || glasses?.os) && <> Glasses today: right eye {glasses.od || "none"}, left eye {glasses.os || "none"}.</>}</p>
      <div className="cl-rest"><div className="tray" role="group" aria-label="What is this?">{[[false, "Lenses to try"], [true, "Prescription"]].map(([v, t]) => <button key={String(v)} type="button" aria-pressed={f.final === v} data-testid={v ? "lenses-rx" : "lenses-trial"} onClick={() => set({ final: v as boolean })}>{t as string}</button>)}</div>
        <label>New lenses<select value={f.replacement} onChange={(e) => { hand.current.add("replacement"); set({ replacement: e.target.value }); }}><option value="">not said</option>{Object.entries(REPLACED).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></label>
        <label className="wide">Remark<input maxLength={300} value={f.notes} onChange={(e) => set({ notes: e.target.value })} /></label>
        {signed && <label className="wide">Why does it change?<input maxLength={300} value={f.reason} data-testid="lenses-reason" onChange={(e) => set({ reason: e.target.value })} /></label>}</div>
      {look && <div className="callout" role="alert" data-testid="lenses-look"><b>Please read this again:</b>{look.map((x) => <div key={x}>{x}</div>)}</div>}
      <div className="cl-acts">{look ? <button type="button" key="yes" className="primary" disabled={busy || moved} data-testid="lenses-yes" onClick={save}>It is right: {f.final ? "prescribe" : "try"} {says("od")}, {says("os")}</button>
        : <button key="save" className="primary" disabled={busy || !ok} data-testid="lenses-save">{some(f.od) || some(f.os) ? <>{f.final ? "Prescribe" : f.final === false ? "Save to try" : "Save"}: {says("od")}, {says("os")}</> : "Save"}</button>}{step("Cancel", shut, "lenses-cancel")}</div></form>}
    {others.length > 0 && <details><summary>Also on file ({others.length})</summary>{others.map((x) => <div key={x.rx_id} className="cl-old"><a href={link(`/visit?id=${x.encounter_id}`)}>{dateWords(x.on)}</a> <span className="muted">{lensWorth(x)}</span>{x.withdrawn ? x.reason && <span className="muted">: {x.reason}</span> : <Eyes r={x} />}</div>)}</details>}
    {moved && <p className="bad" role="alert" data-testid="lenses-moved">These contact lenses were changed in another window meanwhile. What stands above is on file now: press Cancel and begin again from there.</p>}
    {err && <p className="bad" role="alert" data-testid="lenses-err">{err}</p>}<TryAgain what="The contact lenses may be out of date." err={lost} again={() => load()} />
  </section>;
}
/** Who may see them at all (the route refuses the others). */
export const seesLenses = () => ["provider", "technician", "frontdesk", "admin"].includes(role() ?? "");
