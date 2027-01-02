"use client";
// Pictures an eye machine has sent and nobody can be sure about (backend/app/machine_pictures.py). What surely belongs to a patient is on their chart already and never stands here. One card, the
// same on the patient list and beside a patient's scans: the pictures themselves, what the file says, why they wait, and ONE button that names the patient. Everything rare is in the menu.
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText, role } from "@/lib/api";
import { imagesOf } from "@/lib/pictures";
import { whenFree } from "@/lib/urgent";
import { dateWords } from "@/lib/time";
import { born } from "@/lib/people";
import { EyeTag, fileAt, KINDS, useLinks } from "@/components/Imaging";
import { TryAgain } from "@/components/TryAgain";
import { Menu, MenuItem } from "@/components/encounter/Menu";
import { PatientPicker } from "@/components/PatientPicker";

type Pic = { arrival_id: string; eye: string; kind: string | null; kinds: string[]; modality: string; taken_local: string | null; preview_note: string | null; what: string | null; has_preview: boolean };
type Who = { patient_id: string; first_name: string; last_name: string; dob: string };
export type Held = { id: string; machine: string; family: string | null; given: string | null; dob: string | null; why: string[]; /** the machine may still have been set to the patient before */ doubt: boolean; since: string; pictures: Pic[]; /** null: ask when it is opened */ likely: Likely[] | null };
type Likely = Who & { why: string; here: boolean };
export type Waiting = { waiting: Held[]; older: number; aside: number };

export const count = (n: number) => `${n} picture${n === 1 ? "" : "s"}`;
export const inFile = (g: Held) => [g.family, g.given].filter(Boolean).join(", ") || "no name";
const full = (p: Who) => `${p.first_name} ${p.last_name}`;

export function ArrivalCard({ g: now, to, done }: { g: Held; /** the patient whose page this is */ to?: Who; /** what became of them; `refused`: nothing, and why */ done: (words: string, undo?: () => Promise<unknown>, refused?: boolean) => unknown }) {
  const [g, setG] = useState(now);      // what was there when it was opened: a picture that arrives meanwhile was not looked at, and waits for its own turn
  // Whose they may be. One certain name is filled in; where the machine may still have been set to the patient before, nobody is: the one it names is the likely mistake, and has to be chosen.
  const maybe: Likely[] = to ? [{ ...to, why: "this page", here: false }] : g.likely ?? [], first = (x: Likely[]) => (x.length === 1 && !g.doubt ? x[0] : null);
  const [who, setWho] = useState<Who | null>(first(maybe)), [find, setFind] = useState(!to && g.likely?.length === 0);
  const [shown, setShown] = useState<Record<string, boolean>>({});      // the picture itself is on the screen: nobody files what they have not seen
  const [out, setOut] = useState<Record<string, boolean>>({}), [eye, setEye] = useState<Record<string, string>>({}), [kind, setKind] = useState<Record<string, string>>({});
  const [sure, setSure] = useState<{ message: string; confirmation: string } | null>(null), [reason, setReason] = useState(""), [aside, setAside] = useState(false), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const { urls, get } = useLinks();
  const look = () => g.pictures.forEach((p) => { if (p.has_preview && !shown[p.arrival_id]) void get(p.arrival_id); });
  const ask = () => api<Likely[]>(`/arrivals/likely?arrival_id=${g.id}`).then((x) => { setG({ ...g, likely: x }); setWho(first(x)); setFind(x.length === 0); setErr(""); }).catch((x) => setErr(errText(x)));
  useEffect(() => { look(); if (!to && !g.likely) void ask(); }, []);      // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setSure(null); setReason(""); setErr(""); }, [who?.patient_id, aside, JSON.stringify([out, eye, kind])]);      // a yes counts for exactly what was asked

  const some = g.pictures.filter((p) => !out[p.arrival_id]), ids = some.map((p) => p.arrival_id);
  const open = some.filter((p) => p.eye === "unknown" && !eye[p.arrival_id] || !p.kind && !kind[p.arrival_id]).length, unseen = some.filter((p) => p.has_preview && !shown[p.arrival_id]), failed = unseen.filter((p) => shown[p.arrival_id] === false || urls[p.arrival_id]?.error).length;
  async function press(f: () => Promise<[string, (() => Promise<unknown>)?]>) {
    if (busy) return;
    setBusy(true); setErr("");
    try { await done(...await f()); }
    catch (x: any) { if (x.detail?.code === "identity_mismatch") setSure(x.detail); else { setErr(errText(x)); if (x.status === 404 || x.status === 409) await done(errText(x), undefined, true); } }
    setBusy(false);
  }
  const file = () => press(async () => {
    const r = await api("/arrivals/file", { body: { patient_id: who!.patient_id, pictures: some.map((p) => ({ arrival_id: p.arrival_id, kind: p.kind ?? kind[p.arrival_id], ...(p.eye === "unknown" && { eye: eye[p.arrival_id] }) })), ...(sure && { confirmation: sure.confirmation, reason: reason.trim() }) } });
    const alone = "on the chart with no visit: there is no single open visit on that day";
    return [`${count(r.filed)} ${r.filed === 1 ? "is" : "are"} ${full(who!)}’s now, ${!r.chart ? "on the visit" : !r.visit ? alone : `${r.visit} on the visit, ${r.chart} ${alone}`}.`];
  });
  const put = () => press(async () => {
    await api("/arrivals/put-aside", { body: { arrival_ids: ids, reason: reason.trim() } });
    return [`${count(ids.length)} put aside. The file is kept.`, () => api("/arrivals/put-aside", { body: { arrival_ids: ids, reason: null } })];
  });
  const short = reason.trim().length < (aside ? 3 : 5), none = some.length === 0;
  return <div className="arrival" data-testid="arrival">
    <div className="tiles">{g.pictures.map((p) => { const l = urls[p.arrival_id], name = p.kind ? KINDS[p.kind] : p.what ?? p.modality; return (
      <figure key={p.arrival_id} className={"tile" + (out[p.arrival_id] ? " out" : "")} data-testid="arrival-picture">
        {l?.view_url && shown[p.arrival_id] !== false ? <img src={fileAt(l.view_url)} alt={`${name}, ${p.eye === "unknown" ? "eye not known" : p.eye}`} onLoad={() => setShown((s) => ({ ...s, [p.arrival_id]: true }))} onError={() => setShown((s) => ({ ...s, [p.arrival_id]: false }))} />
          : <p className="muted">{!p.has_preview ? `No preview${p.preview_note ? `: ${p.preview_note}` : ""}` : l ? "The picture could not be loaded." : "Loading…"}</p>}
        <figcaption>{p.eye !== "unknown" && <EyeTag eye={p.eye} />} {name}<div className="src">{p.taken_local ? `taken ${dateWords(p.taken_local.slice(0, 10))}, ${p.taken_local.slice(11, 16)}` : "the file does not say when"}</div>
          {p.eye === "unknown" && <select aria-label={`Which eye: ${name}`} value={eye[p.arrival_id] ?? ""} onChange={(e) => setEye({ ...eye, [p.arrival_id]: e.target.value })}><option value="">Which eye?</option><option value="OD">Right eye</option><option value="OS">Left eye</option><option value="OU">Both eyes</option></select>}
          {!p.kind && <select aria-label={`What is it: ${name}`} value={kind[p.arrival_id] ?? ""} onChange={(e) => setKind({ ...kind, [p.arrival_id]: e.target.value })}><option value="">What is it?</option>{p.kinds.map((k) => <option key={k} value={k}>{KINDS[k]}</option>)}</select>}
          {g.pictures.length > 1 && <label className="row"><input type="checkbox" checked={!out[p.arrival_id]} onChange={() => setOut({ ...out, [p.arrival_id]: !out[p.arrival_id] })} /> take this one</label>}</figcaption>
      </figure>); })}</div>
    <div className="says"><span><span className="muted">In the file</span> <b>{inFile(g)}</b> · {g.dob ? `born ${born(g.dob)}` : "no birthday"}</span>
      {who && !aside && <span><span className="muted">Chart</span> <b>{who.last_name}, {who.first_name}</b> · born {born(who.dob)}</span>}</div>
    <p className="why">{g.why.join(" ")}</p>
    {!aside && !find && (maybe.length > 1 || g.doubt && maybe.length > 0) && <fieldset className="likely"><legend>Whose {some.length === 1 ? "is it" : "are they"}?</legend>{maybe.map((p) => <label key={p.patient_id}><input type="radio" name={`likely ${g.id}`} checked={who?.patient_id === p.patient_id} onChange={() => setWho(p)} /> <span><b>{p.last_name}, {p.first_name}</b> · born {born(p.dob)}{p.here && " · here that day"} <span className="muted">· {p.why}</span></span></label>)}</fieldset>}
    {!aside && find && <PatientPicker find action="Choose" onPick={(p) => { setWho(p as Who); setFind(false); }} />}
    {sure && !aside && <div className="alert warn" role="alert">{sure.message}</div>}
    {(sure || aside) && <label>{aside ? "Why are they nobody’s here?" : "Why are you sure?"}<input autoFocus value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder={aside ? "e.g. a test of the machine" : "e.g. I took the pictures, the name was typed differently"} /></label>}
    {err && <p className="bad" role="alert">{err}</p>}
    <div className="row">
      {aside ? <button className="primary" disabled={busy || short || none} onClick={put}>Put {count(some.length)} aside</button>
        : who && <button className="primary" disabled={busy || none || open > 0 || unseen.length > 0 || !!sure && short} onClick={file} data-testid="arrival-file">{sure ? `Yes, ${some.length === 1 ? "it is" : "they are"} ${full(who)}’s` : `Put ${count(some.length)} on ${full(who)}’s chart`}</button>}
      {open > 0 && !aside && who && <span className="muted">Choose what {open === 1 && some.length === 1 ? "it" : "each one"} shows first.</span>}
      {failed > 0 && !aside && <span className="muted">{failed === 1 ? "A picture" : `${failed} pictures`} could not be loaded. <button className="link" onClick={() => { setShown({}); look(); }}>Try again</button></span>}
      <Menu label="More about these pictures" testId="arrival-menu" left>
        {(aside || find && maybe.length > 0) && <MenuItem onClick={() => { setAside(false); setFind(maybe.length === 0); setWho(first(maybe)); }}>Back</MenuItem>}
        {!find && !aside && <MenuItem onClick={() => { setFind(true); setWho(null); }}>Another patient</MenuItem>}
        {!aside && <MenuItem onClick={() => setAside(true)}>Nobody’s here: put aside</MenuItem>}
      </Menu>
    </div>
  </div>;
}

type Aside = Held & { reason: string; by: string; on: string };
/** What was put aside in the last 30 days: a mistake is taken back with one press. */
export function AsideList({ done }: { done: (words: string) => unknown }) {
  const [rows, setRows] = useState<Aside[] | null>(null), [err, setErr] = useState("");
  const load = () => api<Aside[]>("/arrivals/aside").then((x) => { setRows(x); setErr(""); }).catch((x) => setErr(errText(x)));
  useEffect(() => { void load(); }, []);
  return <div data-testid="aside-list"><TryAgain what="Could not read what was put aside." err={err} again={load} />
    {rows?.map((g) => <div key={g.id} className="row between"><span><b>{inFile(g)}</b> · {count(g.pictures.length)} from {g.machine} · “{g.reason}” <span className="muted">{g.by}, {dateWords(g.on.slice(0, 10))}</span></span>
      <button className="mini" onClick={() => void api("/arrivals/put-aside", { body: { arrival_ids: g.pictures.map((p) => p.arrival_id), reason: null } }).then(() => { void load(); return done(`${count(g.pictures.length)} ${g.pictures.length === 1 ? "waits" : "wait"} on the list again.`); }).catch((x) => setErr(errText(x)))}>Take back</button></div>)}
  </div>;
}

const EVERY = 20_000;
/** An open page of a patient hears of new pictures by itself: `fresh` is called when the server has others than `studies`. And one line beside a patient's scans, only when pictures wait that may be theirs; it opens the card. */
export function HeldPictures({ to, studies, fresh, quiet }: { to: Who; /** left out: the page does not show them itself; `fresh` is called when something has changed since it was opened */ studies?: any[]; fresh: () => unknown; /** the line stands elsewhere on this page */ quiet?: boolean }) {
  const [held, setHeld] = useState<Held[]>([]), [open, setOpen] = useState(""), [msg, setMsg] = useState<{ text: string; cls: string } | null>(null), [undo, setUndo] = useState<(() => Promise<unknown>) | null>(null), had = useRef(0);
  const mine = !quiet && ["technician", "provider"].includes(role() ?? ""), now = useRef({ open, fresh, n: undefined as number | undefined }); now.current = { open, fresh, n: studies ? imagesOf(studies) : now.current.n };
  const look = () => api<Waiting>(`/arrivals?patient_id=${to.patient_id}`, { background: true }).then((x) => whenFree(() => setHeld(x.waiting))).catch(() => { had.current = -1; });      // asked again with the next round
  useEffect(() => {
    if (DEMO) return;
    let running = false; had.current = 0;
    const ask = () => {
      if (running || document.visibilityState !== "visible") return;
      running = true;
      api<{ images: number; held: number }>(`/arrivals/news?patient_id=${to.patient_id}`, { background: true }).then((x) => {
        if (now.current.n !== undefined && x.images !== now.current.n) whenFree(() => void now.current.fresh());
        if (!studies) now.current.n = x.images;
        if (mine && x.held !== had.current && !now.current.open) { had.current = x.held; void look(); }
      }).catch(() => {}).finally(() => { running = false; });
    };
    ask(); const t = setInterval(ask, EVERY); return () => clearInterval(t);
  }, [to.patient_id]);      // eslint-disable-line react-hooks/exhaustive-deps
  const done = async (words: string, back?: () => Promise<unknown>, refused?: boolean) => { await Promise.all([look(), now.current.fresh()]); if (!refused) setOpen(""); setMsg({ text: words, cls: refused ? "warn" : "ok" }); setUndo(() => back ?? null); };
  return <div className="heldpics" data-testid="held-pictures">
    {msg && <p className={msg.cls} role="status">{msg.text} {undo && <button className="link" onClick={() => void undo().then(() => { setMsg(null); setUndo(null); return look(); }).catch((x) => setMsg({ text: errText(x), cls: "bad" }))}>Undo</button>}</p>}
    {held.map((g) => <div key={g.id} className="callout"><div className="row between"><span><b>{count(g.pictures.length)} from {g.machine}</b> may be this patient’s. {open !== g.id && <span className="muted">{g.why[0]}</span>}</span>
      <button className="mini" aria-expanded={open === g.id} onClick={() => setOpen(open === g.id ? "" : g.id)}>{open === g.id ? "Close" : "Look"}</button></div>
      {open === g.id && <ArrivalCard g={g} to={to} done={done} />}</div>)}
  </div>;
}
