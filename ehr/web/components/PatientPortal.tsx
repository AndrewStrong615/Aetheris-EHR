"use client";
// The patient's own page, seen from the clinic (backend/app/portal.py): one quiet line on the patient's page. The front desk invites or ends it there; the physician picks the scans the patient may see,
// with a few words if they like, and releases them with ONE button. Nothing is chosen in advance, and nothing is ever shown to a patient without that press. Absent while the clinic has it switched off.
import { useEffect, useRef, useState } from "react";
import "./consent/consent.css";
import { api, DEMO, errText, link, role } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { dateWords } from "@/lib/time";
import { useReturn } from "@/lib/useReturn";
import { KINDS } from "./Imaging";
import { Conversation } from "./Messages";
import { TryAgain } from "./TryAgain";

type Study = { study_id: string; kind: string; eye: string; image_revision: number; release_id: string | null; interpretation: string; taken_on: string; words: string | null; released_on: string | null; released_by: string | null; released: boolean };
type Of = { on: boolean; refused: string | null; to: { phone?: string; email?: string }; account: { contact: string; by: string; last_in: string | null; alive: boolean; ended: boolean; often: boolean } | null; form: { saved_on: string; sent_on: string | null } | null; results: Study[] | null };
const shown = (c: string) => c.replace(/^(\d{3})(\d{3})(\d{4})$/, "($1) $2-$3"), many = (n: number) => `${n} result${n === 1 ? "" : "s"}`;
const scan = (s: Study) => `${KINDS[s.kind] ?? s.kind}${["OD", "OS", "OU"].includes(s.eye) ? ` ${s.eye}` : ""}, ${dateWords(s.taken_on)}`;

/** `line`: on the page that is printed when a visit ends: only the offer to invite somebody who has no page yet. `calm`: the doctor's chart. */
export function PatientPortal({ pid, line, calm }: { pid: string; line?: boolean; calm?: boolean }) {
  const [of, setOf] = useState<Of | null>(null), [lost, setLost] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [did, setDid] = useState("");
  const [pick, setPick] = useState<Record<string, number> | null>(null), [words, setWords] = useState("");      // study -> the images as they stood when it was ticked
  const n = useRef(0), open = useRef(false); open.current = !!words.trim();
  const load = (background = false) => { const k = ++n.current; return api<Of>(`/patients/${pid}/portal`, { background }).then((x) => { if (k === n.current) { setOf(x); setLost(""); } }).catch((x) => { if (k === n.current && !background) setLost(errText(x)); }); };
  useEffect(() => void (pid && load()), [pid]);
  useReturn(() => void load(true));
  useEffect(() => askBeforeLeaving(() => (open.current ? "Your words for the patient are not released yet. Leave without them?" : "")) as () => void, []);
  if (!of) return line ? null : <TryAgain what="The patient portal could not be loaded." err={lost} again={() => load()} />;
  if (!of.on) return null;
  const a = of.account && !of.account.ended ? of.account : null, live = a?.alive, doctor = role() === "provider", may = of.results?.filter((s) => !s.released) ?? [], out = of.results?.filter((s) => s.released) ?? [];
  if (calm && doctor && !of.account && !of.form && !may.length && !out.length) return null;      // inviting is the front desk's: without a page or a scan to release there is nothing here for the doctor
  const press = async (path: string, body: unknown, done: string) => { if (busy) return; setBusy(true); setErr(""); setDid(""); n.current++; try { setOf(await api(`/patients/${pid}/portal${path}`, { body })); setDid(done); setPick(null); setWords(""); } catch (x) { setErr(errText(x)); setPick((p) => p && {}); await load(); } setBusy(false); };
  const step = calm || line ? "word" : "link", word = (text: string, f: () => unknown, label?: string) => <button key={text} type="button" className={step} disabled={busy} aria-label={label} onClick={() => void f()}>{text}</button>;
  const invite = of.refused ? [] : (["phone", "email"] as const).filter((k) => of.to[k] && !(live && a?.contact === of.to[k])).map((k) => word(live ? `Use ${shown(of.to[k]!)} instead` : `Invite ${shown(of.to[k]!)}`, () => press("", { to: k, contact: of.to[k] }, `Invitation ${DEMO ? "made" : "on its way"} to ${shown(of.to[k]!)}.`)));
  if (line) return live || !invite.length ? (did ? <p className="muted" role="status">{did}</p> : null) : <div className="words" data-testid="portal-invite"><span className="muted">Patient portal: this page, results and next visits at home.</span>{invite}{err && <span className="bad" role="alert">{err}</span>}</div>;
  const chosen = Object.keys(pick ?? {});
  return <section className="cons chart pportal" aria-label="Patient portal" data-testid="portal-box">
    <div className="line"><div className="what"><h3>Patient portal</h3>
      <div>{live ? <>{shown(a!.contact)}<span className="muted">{a!.last_in ? `, last signed in ${dateWords(a!.last_in.slice(0, 10))}` : ", not signed in yet"}</span></> : <span className="muted">{a ? `The access for ${shown(a.contact)} is over: the number, the address or the chart has changed since.` : "No access yet"}</span>}</div>
      {live && a!.often && <div className="ask">Sign-in codes were asked for very often today. If it was not the patient, somebody else may be trying: call them, or end the access.</div>}
      {!live && of.refused && <div className="ask">{of.refused}</div>}
      {of.form && <div className="muted">Check-in questions {of.form.sent_on ? `answered at home ${dateWords(of.form.sent_on)}` : "begun at home, not sent yet"}</div>}
      {did && <div className="muted" role="status">{did}</div>}{err && <div className="bad" role="alert">{err}</div>}</div>
      <div className="acts">{!live && invite}{live && !doctor && invite.length > 0 && <details className="crare"><summary>More</summary><div className="crare-in">{invite}{word("End access", () => confirm("Nobody can sign in for this patient any more. End the access?") && press("/end", {}, "The access is over."))}</div></details>}
        {live && !doctor && !invite.length && word("End access", () => confirm("Nobody can sign in for this patient any more. End the access?") && press("/end", {}, "The access is over."))}
        {DEMO && live && <a className={step} href={link(`/portal?as=${pid}`)}>Open as the patient</a>}</div></div>
    {of.account && <Conversation pid={pid} name="Patient" calm={calm} />}
    {doctor && <div className="line"><div className="what"><h3>Results for the patient</h3>
      {out.length === 0 && <div className="muted">{may.length ? "None released yet" : "No scan with your reading yet"}</div>}
      {out.map((s) => <div key={s.study_id} className="item" data-testid="released">{scan(s)}<span className="muted">, released {dateWords(s.released_on!)}</span> {word("Hide again", () => press("/hide", { study_id: s.study_id, release_id: s.release_id }, `${scan(s)}: hidden from the patient.`), `Hide ${scan(s)} again`)}</div>)}</div>
      <div className="acts">{may.length > 0 && !pick && word("Release results", () => { setDid(""); setPick({}); })}</div></div>}
    {doctor && pick && <div className="relform" data-testid="release-form"><p className="muted">The patient sees the pictures and your reading as it stands here{live ? "." : ", once they have access."}</p>
      {may.map((s) => <label key={s.study_id} className="check"><input type="checkbox" checked={s.study_id in pick} onChange={() => setPick(s.study_id in pick ? Object.fromEntries(Object.entries(pick).filter(([k]) => k !== s.study_id)) : { ...pick, [s.study_id]: s.image_revision })} /><span><b>{scan(s)}</b><br />{s.interpretation}</span></label>)}
      <label>A few words for the patient (optional)<textarea rows={2} maxLength={1000} value={words} onChange={(e) => setWords(e.target.value)} /></label>
      <div className="words"><button type="button" className="primary" disabled={busy || !chosen.length} onClick={() => void press("/release", { studies: chosen.map((k) => ({ study_id: k, image_revision: pick[k], release_id: of.results!.find((s) => s.study_id === k)?.release_id ?? null })), words: words.trim() || null }, `${many(chosen.length)} released.`)}>{chosen.length ? `Release ${many(chosen.length)}` : "Release"}</button>{word("Cancel", () => { setPick(null); setWords(""); })}</div></div>}
  </section>;
}
