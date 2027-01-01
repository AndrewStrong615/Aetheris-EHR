"use client";
// One row of the Claims page, for a claim to the first insurer and for one to the second: day, patient, one sentence, the next step in words, and the rest once the row is open
// (the same rows as the patient list: components/list/DESIGN.md). The words come from lib/claimList.ts.
import { useState, type ReactNode } from "react";
import { api, errText, go, link } from "@/lib/api";
import { usd } from "@/components/Account";
import { ClaimDetail, codeText, StillWaiting } from "@/components/ClaimDetail";
import { Arrow, Choices, onRow, Word } from "@/components/list/Rows";
import { pill, separate, type Act, type Look } from "@/lib/claimList";
import { dateWords } from "@/lib/time";

export type Said = { text: string; cls: string };
const nameOf = (r: any) => `${r.last_name}, ${r.first_name}`;

function Row({ r, look, solid, busy, off, pills, sub, testid, press, children }: { r: any; look: Look; /** the one real button of the page */ solid?: boolean; busy: boolean; off?: boolean; pills: boolean; sub: ReactNode; testid: string; press: (a: Act) => unknown; children?: ReactNode }) {
  const who = nameOf(r), [text, cls] = pill(r), [wide, setWide] = useState(false), flip = () => setWide(!wide), more = look.menu.length > 0;
  return <div className={"li" + (more ? " goes" : "")} data-testid={testid} data-patient={r.patient_id} onClick={more ? onRow(flip) : undefined}>
    <span className="t">{dateWords(r.date_of_service)}</span>
    <span className="n">{r.patient_id ? <a className="nmlink" href={link(`/patient?id=${r.patient_id}`)}>{who}</a> : <b>{who}</b>}<span className="codes">{sub}</span></span>
    <div className="w">{look.say}{look.also.map((x, k) => <span key={k} className="sub2" style={{ whiteSpace: "pre-line" }}>{x}</span>)}</div>
    <span className="s">{pills && <span className={"pill " + (cls ?? "")}>{text}</span>}</span>
    <span className="a">{look.act && <Word solid={solid} act={{ label: look.label!, aria: `${look.label}: ${who}`, off: busy || off, run: () => press(look.act!) }} />}{more && <Arrow open={wide} of={who} flip={flip} />}</span>
    {more && <div className="more things" hidden={!wide}><Choices of={who} acts={look.menu.map(([a, label]) => ({ label, aria: `${label}: ${who}`, off: busy, run: () => { setWide(false); return press(a); } }))} /></div>}
    {children && <div className="more">{children}</div>}
  </div>;
}

/** `open`: what is unfolded below the row. The page keeps it, so that a list that is read again never closes a half-filled form. */
export type Open = { id: string; edit?: boolean; wait?: boolean };
export function ClaimRow({ r, look, solid, open, setOpen, pills, held, tell, again }: { r: any; look: Look; solid?: boolean; open: Open | null; setOpen: (o: Open | null) => void; pills: boolean; /** the list has just moved: this press was meant for another row */ held: () => boolean; tell: (m: Said) => void; again: () => Promise<unknown> }) {
  const [busy, setBusy] = useState(false), mine = open?.id === r.claim_id ? open : null, who = nameOf(r);
  const send = async (what: string, text: string, body?: any) => {
    if (held()) return;
    setBusy(true);
    try { await api(`/claims/${r.claim_id}/${what}`, { method: "POST", body }); tell({ text: `${who}: ${text}`, cls: "ok" }); } catch (x) { tell({ text: `${who}: ${errText(x)}`, cls: "bad" }); }
    await again();      // also after a refusal: it may have changed meanwhile
    setBusy(false);
  };
  const press = (a: Act) => {
    const mod = (r.review_reasons ?? []).map((x: string) => separate(r, x)).find(Boolean);
    if (a === "approve") return send("approve", `approved, ${usd(r.total_charges)}. It goes out now.`, { state: r.state });
    if (a === "separate") return send("exam-separate", `modifier ${mod} added.`);
    if (a === "remit") return send("remit", "the insurer's answer is recorded.");
    if (a === "resubmit") return send("resubmit", "it is sent again.");
    if (a === "chart") return go(`/patient?id=${r.patient_id}`);
    if (a === "note") return go(`/visit?id=${r.encounter_id}`);
    if (a === "price" || a === "prices") return go(`/claims/prices?code=${r.to_do.find((x: any) => x.kind === "price").code}`);
    setOpen({ id: r.claim_id, edit: ["edit", "bill", "answer"].includes(a) || mine?.edit, wait: a === "wait" || mine?.wait });
  };
  const done = (text: string) => { setOpen(null); tell({ text: `${who}: ${text}`, cls: "ok" }); void again(); };
  return <Row r={r} look={look} testid="claim-row" solid={solid} busy={busy} off={!!mine && ["edit", "bill", "answer", "drug", "wait"].includes(look.act ?? "")} pills={pills} press={press}
    sub={<><span className="mono">{codeText(r)}</span> {usd(r.total_charges)}{r.to_do?.some((x: any) => x.kind === "price") && " + ?"}</>}>
    {mine && <>{mine.wait && <StillWaiting id={r.claim_id} onDone={done} />}<ClaimDetail key={r.claim_id} id={r.claim_id} edit={!!mine.edit} onChange={again} onClose={() => setOpen(null)} onDone={done} /></>}
  </Row>;
}

type Ask = { what: "send" | "close"; text: string; number: string; none: boolean; owes: string };
/** The second insurer's part of a paid claim: the patient owes nothing for the visit until it has answered (backend/app/second_claims.py). */
export function SecondRow({ s, look, solid, pills, held, tell, again, busyWith }: { s: any; look: Look; solid?: boolean; pills: boolean; held: () => boolean; tell: (m: Said) => void; again: () => Promise<unknown>; /** a form is open here: the row must stay in the list */ busyWith: (id: string | null) => void }) {
  const [busy, setBusy] = useState(false), [ask, put] = useState<Ask | null>(null), who = nameOf(s);
  const setAsk = (a: Ask | null) => { put(a); busyWith(a ? s.second_id : null); };
  const send = async (what: string, text: string, body: any = {}) => {
    setBusy(true);
    try { await api(`/second-claims/${s.second_id}/${what}`, { body }); setAsk(null); tell({ text: `${who}: ${text}`, cls: "ok" }); await again(); }
    catch (x: any) {
      if (what === "send" && x.detail?.message) setAsk({ what: "send", text: errText(x), number: x.detail.number ?? "", none: false, owes: "" });      // it had a claim for this visit before
      else { tell({ text: `${who}: ${errText(x)}`, cls: "bad" }); await again(); }
    }
    setBusy(false);
  };
  const press = (a: Act) => {
    if (a === "close") return setAsk({ what: "close", text: "", number: "", none: false, owes: s.attention && !s.paid_before ? Number(s.first_left).toFixed(2) : "" });
    if (!held()) return send(a, a === "send" ? `goes to ${s.payer_id}.` : "the insurer's answer is recorded.");
  };
  const sure = (e: React.FormEvent) => { e.preventDefault(); void (ask!.what === "send" ? send("send", `goes to ${s.payer_id}.`, ask!.none ? { not_on_file: true } : { replaces: ask!.number.trim() }) : send("close", `the patient owes ${usd(ask!.owes)}.`, { reason: ask!.text, patient_owes: ask!.owes })); };
  return <Row r={s} look={look} testid="second-row" solid={solid} busy={busy} off={!!ask} pills={pills} press={press} sub={<>Second insurer: {s.payer_id}</>}>
    {ask && <form style={{ display: "grid", gap: 10, maxWidth: 460 }} onSubmit={sure}>
      {ask.what === "send" ? <fieldset style={{ border: 0, padding: 0, margin: 0, display: "grid", gap: 8 }}><legend style={{ marginBottom: 8 }}>{ask.text}</legend>
        <label className="row" style={{ flexWrap: "nowrap" }}><input type="radio" name={`has-${s.second_id}`} checked={!ask.none} onChange={() => setAsk({ ...ask, none: false })} /><span>A claim, and this one replaces it. Its number there:</span></label>
        {!ask.none && <input aria-label="The insurer's claim number" required maxLength={50} value={ask.number} onChange={(e) => setAsk({ ...ask, number: e.target.value })} />}
        <label className="row" style={{ flexWrap: "nowrap" }}><input type="radio" name={`has-${s.second_id}`} checked={ask.none} onChange={() => setAsk({ ...ask, none: true })} /><span>Nothing for this visit: I asked</span></label></fieldset>
        : <>{s.paid_before && <div className="warn">A second insurer has paid for this visit before (see All claims). If that payment still counts, enter what it left.</div>}
          <label>The patient owes ($)<input type="number" autoFocus required min={0} max={Number(s.first_left)} step="0.01" value={ask.owes} onChange={(e) => setAsk({ ...ask, owes: e.target.value })} /></label>
          <label>Why?<input required minLength={3} maxLength={500} value={ask.text} placeholder="e.g. plan ended before the visit" onChange={(e) => setAsk({ ...ask, text: e.target.value })} /></label></>}
      <div className="row"><button className="primary mini" disabled={busy}>{ask.what === "send" ? "Send it" : "Save"}</button><button type="button" className="word" disabled={busy} onClick={() => setAsk(null)}>Cancel</button></div></form>}
  </Row>;
}
