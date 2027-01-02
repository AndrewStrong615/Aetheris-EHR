"use client";
// One paper from outside (backend/app/documents.py): its pages to read on the left, and on the right a slip that is filled in from what the paper says. ONE button files it and says what it does. A paper on the wrong
// chart is the fault that harms: a patient is filled in only when the server is certain; whatever does not fit the chosen chart stands there in words and needs its own tick; nobody files a page that is not on the screen.
import { useEffect, useRef, useState } from "react";
import { api, errText } from "@/lib/api";
import { aboutOf, came, KINDS, listed, pagesOf, THEN, type Aside, type Chart, type Kind, type Paper } from "@/lib/faxes";
import { born } from "@/lib/people";
import { dateWords } from "@/lib/time";
import { PatientPicker } from "@/components/PatientPicker";
import { TryAgain } from "@/components/TryAgain";

type Open = { task_id: string; kind: string; title: string; eye: string | null; on: string };
type Fit = { of: string; differs: string[]; open: Open[] };
const full = (p: Chart) => `${p.first_name} ${p.last_name}`;

export function PaperCard({ d, done }: { d: Paper; done: (words: string, x?: { recall?: string | null; undo?: () => Promise<unknown>; refused?: boolean }) => unknown }) {
  const every = Array.from({ length: d.pages }, (_, i) => i), [out, setOut] = useState<Record<number, boolean>>(() => Object.fromEntries(d.leave.map((i) => [i, true])));
  const [src, setSrc] = useState<Record<number, string>>({}), [seen, setSeen] = useState<Record<number, boolean>>({}), [lost, setLost] = useState(""), [big, setBig] = useState<number | null>(null);
  const [kind, setKind] = useState<Kind | "">(d.kind && d.kind !== "ad" ? d.kind : ""), [about, setAbout] = useState(aboutOf(d, d.kind === "ad" ? "" : d.kind ?? "")), [doctor, setDoctor] = useState(d.doctor ?? "");
  const typed = useRef(false), [words, setWords] = useState((d.kind === "referral" || d.kind === "refill") && !d.reason && !d.drug);      // the boxes stand open only when something is needed and nothing was read
  const fresh = !d.near.length && !!d.who?.dob, [who, setWho] = useState<Chart | null>(d.patient), [how, setHow] = useState<"near" | "find" | "new">(d.near.length ? "near" : fresh ? "new" : "find");
  const [fit, setFit] = useState<Fit | null>(null), [noFit, setNoFit] = useState(""), [sure, setSure] = useState(false), [answers, setAnswers] = useState<string | null>(null);      // null: nobody has said yet whether it answers something
  const [aside, setAside] = useState(d.kind === "ad"), [reason, setReason] = useState(d.kind === "ad" ? "advertisement" : ""), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const some = every.filter((i) => !out[i]), of = `${who?.patient_id} ${some}`, now = useRef(of); now.current = of;

  const look = async () => { setLost(""); for (const i of every) if (!src[i]) try { const x = await api<{ src: string }>(`/documents/${d.document_id}/pages/${i + 1}`); setSrc((s) => ({ ...s, [i]: x.src })); } catch (x) { return setLost(errText(x)); } };
  useEffect(() => { void look(); }, []);      // eslint-disable-line react-hooks/exhaustive-deps
  const compare = () => { if (!who || !some.length) return; setNoFit(""); const mine = of; api<Omit<Fit, "of">>(`/documents/${d.document_id}/fit?patient_id=${who.patient_id}&pages=${some.join()}`).then((x) => { if (now.current === mine) setFit({ ...x, of: mine }); }).catch((x) => { if (now.current === mine) setNoFit(errText(x)); }); };
  useEffect(() => { setSure(false); setErr(""); setAnswers(null); compare(); }, [of]);      // eslint-disable-line react-hooks/exhaustive-deps      // a yes counts for exactly this chart and these pages

  const same = fit?.of === of ? fit : null, asks = kind === "report" && !!same?.open.length, unseen = some.filter((i) => !seen[i]);
  const press = async (f: () => Promise<unknown>) => { if (busy) return; setBusy(true); setErr("");
    try { await f(); } catch (x: any) { if (x.detail?.code === "differs") { setFit({ of, differs: x.detail.differs, open: same?.open ?? [] }); setSure(false); setErr("Nothing was filed yet: look at what does not fit."); }
      else { setErr(errText(x)); if (x.status === 404 || x.status === 409) await done(errText(x), { refused: true }); } }
    setBusy(false); };
  const store = async (p: Chart, looked: string[]) => {
    const r = await api<{ said: string; recall_id: string | null }>(`/documents/${d.document_id}/file`, { body: { patient_id: p.patient_id, kind, pages: some, looked, about: about.trim(), doctor: kind === "referral" || kind === "report" ? doctor.trim() || null : null, answers: answers || null } });
    await done(`${some.length === 1 ? "The page is" : `${pagesOf(some.length)} are`} on ${full(p)}’s chart. ${r.said}`, { recall: r.recall_id });
  };
  const file = () => press(() => store(who!, same!.differs));
  const made = (p: any) => { setWho(p); return press(() => store(p, [])); };      // somebody new: registered and filed with the one press
  const back = () => api(`/documents/${d.document_id}/aside`, { body: {} });
  const put = () => press(async () => { await api(`/documents/${d.document_id}/aside`, { body: { reason: reason.trim() } }); await done("Put aside. It is kept for a month.", { undo: back }); });
  const Word = ({ on, children, test }: { on: () => void; children: React.ReactNode; test?: string }) => <button type="button" className="word" disabled={busy} onClick={on} data-testid={test}>{children}</button>;
  const ready = !!kind && some.length > 0 && !unseen.length && !busy, filed = kind === "referral" || kind === "refill" ? about.trim() : "x";
  const label = (p: string) => `Put ${d.pages === 1 ? "it" : some.length === d.pages ? "all pages" : `page${some.length === 1 ? "" : "s"} ${listed(some)}`} on ${p} chart`;

  return <div className="paperin" data-testid="paper">
    <div className="sheets" aria-label="The pages">{every.map((i) => <figure key={i} className={(out[i] ? "out" : "") + (big === i ? " big" : "")}>
      {src[i] ? <button type="button" className="sheet" aria-label={big === i ? `Page ${i + 1}: smaller` : `Page ${i + 1}: larger`} onClick={() => setBig(big === i ? null : i)}><img src={src[i]} alt={`Page ${i + 1} of ${d.pages}`} onLoad={() => setSeen((s) => ({ ...s, [i]: true }))} /></button> : <p className="muted">{lost ? "Not loaded." : "Loading…"}</p>}
      {d.pages > 1 && d.kind === "outside" ? <figcaption>Page {i + 1}</figcaption> : d.pages > 1 && <figcaption><label><input type="checkbox" checked={!out[i]} disabled={busy} onChange={() => setOut({ ...out, [i]: !out[i] })} /> Page {i + 1}</label>{d.leave.includes(i) && <span className="warn">may be somebody else’s</span>}{d.unread_pages.includes(i) && <span className="muted">a picture: read it yourself</span>}</figcaption>}
    </figure>)}<TryAgain what="A page could not be loaded." err={lost} again={look} /></div>
    <div className="slip2">
      {d.note && <p className="warn">{d.note}</p>}{d.again && <p className="warn">The same words were filed on {dateWords(d.again)}.</p>}
      {aside ? <><label>Why is it not for a patient here?<input autoFocus value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} placeholder="e.g. advertisement, meant for another practice" /></label>
        <div className="end"><button className="primary" disabled={busy || reason.trim().length < 3} onClick={put} data-testid="paper-aside">Put it aside</button><Word on={() => setAside(false)}>It is a patient’s</Word></div>{err && <p className="bad" role="alert">{err}</p>}</> : <>
      {d.kind === "outside" ? <p className="part" data-testid="paper-kind">{KINDS.outside}{d.from && <span className="sub2">{d.from}</span>}</p> : <label className="part">What is it?<select value={kind} disabled={busy} data-testid="paper-kind" onChange={(e) => { const k = e.target.value as Kind; setKind(k); setAnswers(null); if (!typed.current) setAbout(aboutOf(d, k)); setWords((k === "referral" || k === "refill") && !(typed.current ? about.trim() : aboutOf(d, k))); }}>
        {!kind && <option value="">Choose…</option>}{Object.entries(KINDS).filter(([k]) => k !== "outside").map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>}
      {kind && kind !== "records" && kind !== "other" && kind !== "outside" && <div className="part" data-testid="paper-about">{!words ? <div className="line"><span>{about ? <b>{about}</b> : <span className="muted">Nothing written about it</span>}{(kind === "referral" || kind === "report") && <span className="sub2">{doctor ? `from ${doctor}` : "no doctor’s name read"}{d.urgent && <b className="bad"> · marked urgent</b>}{d.words.length > 0 && <b className="bad"> · on the paper: {d.words.join(", ")}</b>}</span>}</span><Word on={() => setWords(true)}>Change<i className="tri" aria-hidden="true" /></Word></div>
        : <><label>{kind === "refill" ? "Which medicine?" : kind === "referral" ? "What for?" : "About (may stay empty)"}<input value={about} maxLength={300} disabled={busy} onChange={(e) => { typed.current = true; setAbout(e.target.value); }} /></label>
          {(kind === "referral" || kind === "report") && <label>Who sent it?<input value={doctor} maxLength={100} disabled={busy} onChange={(e) => setDoctor(e.target.value)} placeholder="Dr. …" /></label>}</>}</div>}
      <div className="part" data-testid="paper-who">{who ? <div className="line"><span><b>{who.last_name}, {who.first_name}</b> <span className="m">· born {born(who.dob)}</span>{d.patient?.patient_id === who.patient_id && <span className="sub2">Name and birthday are the same as on the paper.</span>}</span><Word on={() => { setWho(null); setHow(d.near.length ? "near" : "find"); }} test="paper-other">Somebody else</Word></div>
        : <>{d.why && how !== "new" && <p className="why">{d.why}{d.who && ` On the paper: ${d.who.first_name} ${d.who.last_name}${d.who.dob ? `, born ${born(d.who.dob)}` : ""}.`}</p>}
          {how === "near" ? <div className="likely" role="group" aria-label="Whose is it?">{d.near.map((p) => <button key={p.patient_id} type="button" className="li" disabled={busy} onClick={() => setWho(p)}><span><b>{p.last_name}, {p.first_name}</b> <span className="m">· born {born(p.dob)}</span>{p.why && <span className="sub2">{p.why}</span>}</span><span className="go">This one</span></button>)}</div>
            : how === "find" ? <PatientPicker find action="Choose" onPick={(p) => setWho(p as Chart)} />
            : <PatientPicker action={`Register and file`} ready={ready && !!filed} onPick={(p: any) => (p.fresh ? made(p) : setWho(p))} start={{ first_name: d.who?.first_name ?? "", last_name: d.who?.last_name ?? "", dob: d.who?.dob ?? "", phone: d.phone ?? "", sex: d.sex ?? "U" }} />}
          <div className="choices">{how !== "find" && <Word on={() => setHow("find")}>Search</Word>}{how !== "near" && d.near.length > 0 && <Word on={() => setHow("near")}>Back</Word>}{how !== "new" && <Word on={() => setHow("new")} test="paper-new">New patient</Word>}</div></>}</div>
      <TryAgain what="Could not compare the paper with this chart." err={noFit} again={compare} />
      {who && !!same?.differs.length && <div className="alert warn" role="alert" data-testid="paper-differs">{same.differs.map((x) => <p key={x}>{x}</p>)}<label><input type="checkbox" checked={sure} disabled={busy} onChange={(e) => setSure(e.target.checked)} /> I have looked: it is {full(who)}’s all the same</label></div>}
      {who && asks && <fieldset className="part likely" data-testid="paper-answers"><legend>Is it the answer to something the doctor asked for?</legend>{[...same!.open.map((t) => [t.task_id, `${t.title}${t.eye && t.eye !== "NA" ? ` (${t.eye})` : ""}, ${dateWords(t.on)}`]), ["", "No, it is something else"]].map(([id, text]) =>
        <label key={id}><input type="radio" name={`answers ${d.document_id}`} checked={answers === id} disabled={busy} onChange={() => setAnswers(id)} /> {text}</label>)}</fieldset>}
      <div className="end">{who && <button className="primary" disabled={!ready || !filed || !same || !!same.differs.length && !sure || asks && answers === null} onClick={file} data-testid="paper-file">{label(`${full(who)}’s`)}</button>}
        <Word on={() => setAside(true)} test="paper-nobody">Not for a patient here</Word></div>
      {err && <p className="bad" role="alert">{err}</p>}
      <p className="muted small">{!kind ? "Choose what it is first." : !some.length ? "No page is ticked." : unseen.length && !lost ? "The pages are still loading." : !filed ? kind === "refill" ? "Write which medicine first." : "Write what for first." : answers ? "That order is closed, and the doctors get the report to read." : THEN[kind]} {came(d)}{d.insurance || d.member ? `. Insurance on it: ${[d.insurance, d.member].filter(Boolean).join(", ")}` : ""}.</p></>}
    </div>
  </div>;
}

/** What was put aside in the last month: a mistake is taken back with one press. */
export function AsidePapers({ done }: { done: (words: string) => unknown }) {
  const [rows, setRows] = useState<Aside[] | null>(null), [err, setErr] = useState("");
  const load = () => api<Aside[]>("/documents/aside").then((x) => { setRows(x); setErr(""); }).catch((x) => setErr(errText(x)));
  useEffect(() => { void load(); }, []);
  return <><TryAgain what="Could not read what was put aside." err={err} again={load} />{rows?.map((x) => <div key={x.document_id} className="row between"><span>{came(x)} · “{x.reason}” <span className="muted">{x.by ?? ""}, {dateWords(x.decided_at.slice(0, 10))}</span></span>
    <button type="button" className="word" onClick={() => void api(`/documents/${x.document_id}/aside`, { body: {} }).then(() => { void load(); return done("It waits on the list again."); }).catch((e) => setErr(errText(e)))}>Take back</button></div>)}</>;
}
