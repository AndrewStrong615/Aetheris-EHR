"use client";
// Billing. "Needs you" holds the claims a person has to do something about, oldest first: one sentence and one button each (lib/claimList.ts). "All claims" is the place to look one up.
// Most claims go out, and their answers come in, by themselves (backend app/worker.py, app/bill_agent.py); a claim is corrected by a new one that replaces it, in the same row.
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText, link, role } from "@/lib/api";
import { billing } from "@/components/ClaimDetail";
import { BillingDone } from "@/components/BillingDone";
import { ClaimRow, SecondRow, type Open, type Said } from "@/components/ClaimRows";
import { Msg, Shell } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";
import { claimLook, secondLook, settled, type Look } from "@/lib/claimList";

type One = { key: string; r: any; look: Look; second: boolean };
const plain = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
const is = (x: One, ...of: string[]) => of.includes(x.second ? x.r.status : x.r.clearinghouse_status), ended = (x: One) => (x.second ? settled(x.r) && !is(x, "paid") : !!x.r.closed_at && !is(x, "paid"));
const KINDS: [string, (x: One) => boolean][] = [["Every status", () => true], ["Not sent yet", (x) => !ended(x) && is(x, "review", "pending", "queued", "submitting")], ["With the insurer", (x) => !ended(x) && is(x, "submitted", "accepted", "forwarded")],
  ["Paid", (x) => is(x, "paid")], ["Denied or not accepted", (x) => !ended(x) && is(x, "denied", "rejected", "error")], ["Closed or replaced", ended]];
const CAREFUL = ["remit", "resubmit", "separate"];   // somebody has to be asked first: never the black button
const STILL = 700;   // ms: after the list has moved by itself, a press was meant for the row that stood there before

export default function Claims() {
  const [rows, setRows] = useState<any[]>([]), [seconds, setSeconds] = useState<any[]>([]), [done, setDone] = useState<any>(null);
  const [msg, setMsg] = useState<Said | null>(null), [lost, setLost] = useState(""), [lostSeconds, setLostSeconds] = useState(""), [known, setKnown] = useState(false);   // known: the list has come at least once
  const [all, setAll] = useState(false), [find, setFind] = useState(""), [kind, setKind] = useState(0), [open, setOpen] = useState<Open | null>(null), [asking, setAsking] = useState<string | null>(null);
  const me = role() ?? "", turn = useRef(0), moved = useRef(0), order = useRef(""), own = useRef(false);
  // The answer to an older question never replaces a newer one.
  const load = async (background = false) => {
    const n = ++turn.current, mine = () => n === turn.current; if (!background) own.current = true;
    await Promise.all([api("/claims", { background }).then((x) => { if (mine()) { setRows(x); setLost(""); setKnown(true); } }).catch((x) => { if (mine()) setLost(errText(x)); }),
      ...(DEMO || !billing() ? [] : [api("/second-claims", { background }).then((x) => { if (mine()) { setSeconds(x); setLostSeconds(""); } }).catch((x) => { if (mine()) setLostSeconds(errText(x)); }),
        api("/billing/done", { background }).then((x) => { if (mine()) setDone(x); }).catch(() => {})])]);
  };
  // Every 5 s while a claim is just going out, else once a minute: the list holds every unpaid claim, and each read is audited.
  const moving = rows.some((r) => ["pending", "queued", "submitting"].includes(r.clearinghouse_status) && Date.now() - Date.parse(r.next_attempt_at ?? r.created_at) < 120000);
  useEffect(() => void load(), []);
  useEffect(() => { const t = setInterval(() => load(true), moving ? 5000 : 60000); return () => clearInterval(t); }, [moving]);

  const list: One[] = [...rows.map((r) => ({ key: r.claim_id, r, look: claimLook(r, me), second: false })), ...seconds.map((r) => ({ key: r.second_id, r, look: secondLook(r), second: true }))];
  const oldest = (a: One, b: One) => a.r.date_of_service.localeCompare(b.r.date_of_service) || a.key.localeCompare(b.key);      // insurers stop accepting late claims
  const kept = (x: One) => x.key === open?.id || x.key === asking;      // a form is open in it
  const yours = list.filter((x) => x.look.who === "you" || (kept(x) && x.look.who !== "other")).sort(oldest), others = list.filter((x) => x.look.who === "other").sort(oldest), n = list.filter((x) => x.look.who === "you").length;
  const words = plain(find).split(/[\s,]+/).filter(Boolean), shown = list.filter((x) => kept(x) || (KINDS[kind][1](x) && words.every((w) => plain(`${x.r.last_name} ${x.r.first_name}`).split(/[\s-]+/).some((p) => p.startsWith(w))))).sort((a, b) => -oldest(a, b));
  const out = list.filter((x) => !ended(x) && is(x, "submitted", "accepted", "forwarded", "pending", "queued", "submitting")).length;
  const now = (all ? shown : [...yours, ...others]).map((x) => x.key).join();
  useEffect(() => { if (order.current && order.current !== now && !own.current) moved.current = Date.now(); order.current = now; own.current = false; }, [now]);
  const held = () => { if (Date.now() - moved.current > STILL) return false; setMsg({ text: "The list has just changed. Please look again and press once more.", cls: "warn" }); return true; };

  const solid = !open && !asking ? yours[0] : undefined, main = solid && !CAREFUL.includes(solid.look.act ?? "") ? solid.key : "";      // the oldest one is next: the one real button of the page; an open form has its own
  const row = (x: One) => x.second ? <SecondRow key={x.key} solid={!all && x.key === main} s={x.r} look={x.look} pills={all} held={held} tell={setMsg} again={() => load()} busyWith={setAsking} />
    : <ClaimRow key={x.key} solid={!all && x.key === main} r={x.r} look={x.look} pills={all} open={open} setOpen={setOpen} held={held} tell={setMsg} again={() => load()} />;
  return (
    <Shell crumb={<b>Claims</b>} right={<span className="chipl">Test clearinghouse · nothing sent to payers</span>}>
      <div className="ph"><div><h1>Claims</h1><div className="sub">{known ? `${n} need${n === 1 ? "s" : ""} you · ${out} with the insurers` : !lost && "Loading..."}</div></div>{billing() && <a className="r btn" href={link("/claims/prices")}>Prices</a>}</div>
      <Msg m={msg} />
      <TryAgain what={known ? "The claims below may be out of date." : "The claims could not be loaded."} err={lost} again={() => load()} />
      <TryAgain what="The claims to second insurers could not be loaded." err={lostSeconds} again={() => load()} />
      <div className="row claimbar"><div className="tabs" role="tablist"><button role="tab" aria-selected={!all} className={all ? "" : "on"} onClick={() => setAll(false)}>Needs you{known && <b>{n}</b>}</button><button role="tab" aria-selected={all} className={all ? "on" : ""} onClick={() => setAll(true)}>All claims</button></div>
        {all && <><input type="search" aria-label="Patient" placeholder="Patient's name" value={find} onChange={(e) => setFind(e.target.value)} /><select aria-label="Status" value={kind} onChange={(e) => setKind(Number(e.target.value))}>{KINDS.map(([l], k) => <option key={l} value={k}>{l}</option>)}</select></>}</div>
      <div className="qlist one claims">
        {all ? <div className="rows">{shown.map(row)}</div> : <>
          {yours.length > 0 && <div className="rows" data-testid="needs-you">{yours.map(row)}</div>}
          {others.length > 0 && <section data-testid="needs-others"><h2 className="grp">Waits for somebody else <em>{others.length}</em></h2><div className="rows">{others.map(row)}</div></section>}</>}
      </div>
      {known && !lost && (all ? shown.length === 0 && <p className="muted" style={{ padding: "12px 10px" }}>{rows.length ? "No claim like this." : "No claims yet."}</p> : n === 0 && !yours.length && !lostSeconds && <p className="muted" style={{ padding: "12px 10px" }}>Nothing needs you now.</p>)}
      {billing() && <BillingDone done={done} again={() => load()} />}
    </Shell>
  );
}
