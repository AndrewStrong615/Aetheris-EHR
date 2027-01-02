"use client";
// The visits of the day, for whoever sees or measures patients (GET /encounters is the clinic's whole day, so nothing here says "my"), and for a physician their own visits of earlier
// days that were never signed, with those of a physician who no longer can (GET /encounters/unsigned).
// The technician also sees which tests a patient who waits for them has had none of for long (GET /missing-tests), so that one can still be done before the doctor comes in.
// Urgent patients (a measurement, or the words they came with) stand first for the physician, also while the technician still has them; for the technician those with urgent words (lib/urgent.ts).
import { useCallback, useEffect, useRef, useState } from "react";
import { api, claim, errText, go, type Role } from "@/lib/api";
import type { Missing } from "@/components/MissingTests";
import { saidNone } from "@/components/ChartLists";
import { TryAgain } from "@/components/TryAgain";
import { Reason } from "@/components/UrgentLine";
import { ASSISTANT_ENABLED } from "@/lib/encounter/flag";
import type { Where } from "@/lib/offices";
import { clock, minsSince, span, dateWords } from "@/lib/time";
import { signed as done, stage } from "@/lib/unfinished";
import { nextUrgent, say, waitsFirst, whenFree } from "@/lib/urgent";
import { Say, type Act, type Item, type Source } from "./Rows";

const LONG_WAIT = 30;   // minutes: from here a wait is shown in amber

/** "Remind me ..." of the doctor whose list this is, kept with the visit until "Done": a patient whose drops are working is not forgotten. */
const Told = ({ e }: { e: any }) => (ASSISTANT_ENABLED && e.reminders > 0 ? <span className="told" data-testid="wl-reminders"> · {e.reminders === 1 ? "1 reminder" : `${e.reminders} reminders`}</span> : null);
/** The urgent measurement or words in front of the visit's reason; once a physician has noted it, it stays readable but no longer shouts. */
function Why({ e, other }: { e: any; other?: string | null }) {
  return !e.urgent ? null : <><span className={e.urgent.first ? "urgt" : "warn"} data-testid="urgent-why">{say(e.urgent)}</span>{e.urgent.noted_by && ` · noted by ${e.urgent.noted_by}`}{other && ` · ${other}`} · </>;
}

/** What the technician reads behind the reason. The chart of one patient that could not be read says so; the others are there all the same. */
const Tests = ({ x }: { x?: { tests: Missing[]; failed: boolean } }) => (!x ? null : <span className="calm" data-testid="wl-tests"> · {x.failed ? "Tests on file could not be read" : <><b>Tests to ask the doctor about:</b> {x.tests.map((t) => t.text).join("; ")}</>}</span>);
const TESTS_AGAIN = 60000;      // ms: read again when somebody has come or gone, and once a minute: a scan was filed, a list was changed

export function useVisits(on: boolean, me: Role, place: Where): Source & { rows: any[] | null } {
  const [rows, setRows] = useState<any[] | null>(null), [late, setLate] = useState<any[] | null>(null);   // late: earlier days' visits still to sign; null = not known yet
  const [lateErr, setLateErr] = useState(false), [lost, setLost] = useState("");   // lost: why today could not be loaded
  const [, tick] = useState(0), [loads, setLoads] = useState(0);   // loads: bumped by every refresh; the next patient's details are fetched anew with it
  const [tests, setTests] = useState<Record<string, { tests: Missing[]; failed: boolean }>>({}), [noTests, setNoTests] = useState(""), readTests = useRef<() => unknown>(() => {});
  const now = useRef<() => unknown>(() => {});   // reads the day again
  const tech = me === "technician", doctor = me === "provider", uid = claim("sub");
  useEffect(() => {
    if (!on) return;
    // Latest request wins (PR 83 review round 4): the timer, focus and the first load can overlap, and an OLDER answer that arrives last (data or error) would put back a
    // stale day, e.g. a signed patient as "next" for N to open. Each request is numbered; an answer is used only if no newer request has been sent since.
    // The timer waits while a request is under way: on a silent connection each poll would overtake the one before, and nobody would be told.
    let sent = 0, running = 0;
    const load = (background = false) => {
      const n = ++sent; setLoads((k) => k + 1);
      running++;
      const old = doctor && api<any[]>("/encounters/unsigned", { background })
        .then((r) => whenFree(() => { if (n === sent) { setLate(r); setLateErr(false); } }))
        .catch(() => { if (n === sent) setLateErr(true); });
      const day = api<any[]>("/encounters", { background })
        .then((r) => whenFree(() => { if (n === sent) { setRows(r); setLost(""); } }))
        .catch((x) => { if (n === sent) setLost(errText(x)); });
      return Promise.all([day, old]).finally(() => running--);
    };
    now.current = load; load();
    const t = setInterval(() => running || load(true), 10000);   // picks up check-ins and finished intakes without a reload
    const m = setInterval(() => tick((n) => n + 1), 30000);   // waits keep counting between loads
    // back on this tab or window (another tab may have changed the day): refresh at once instead of waiting for the timer
    const back = () => { if (document.visibilityState === "visible") load(true); };
    window.addEventListener("focus", back); document.addEventListener("visibilitychange", back);
    return () => { sent++; clearInterval(t); clearInterval(m); window.removeEventListener("focus", back); document.removeEventListener("visibilitychange", back); };
  }, []);

  const waiting = tech ? (rows ?? []).filter((e) => stage(e) === "intake").map((e) => e.encounter_id).sort().join(" ") : "";
  useEffect(() => {
    if (!on || !waiting) return;
    let sent = 0, running = 0;      // only the newest request counts: neither an older one that answers late, nor one from before somebody came
    const load = () => {
      const n = ++sent; running++;
      return api<any[]>("/missing-tests", { background: true })
        .then((r) => whenFree(() => { if (n === sent) { setNoTests(""); setTests(Object.fromEntries(r.map((x) => [x.encounter_id, x]))); } }))
        .catch((x) => whenFree(() => { if (n === sent) setNoTests(errText(x)); })).finally(() => running--);
    };
    readTests.current = load; void load();
    const t = setInterval(() => running || void load(), TESTS_AGAIN);
    return () => { sent++; clearInterval(t); };
  }, [on, waiting]);

  const mine = tech ? "intake" : "ready", since = (e: any) => (done(e) ? e.signed_at : e.intake_done_at && !tech ? e.intake_done_at : e.created_at) ?? "";
  const top = (e: any) => waitsFirst(e, tech) && !(tech && e.left_unseen);
  const sorted = [...(rows ?? [])].sort((a, b) => Number(top(b)) - Number(top(a)) || String(since(a)).localeCompare(String(since(b))));   // who has waited longest first
  const here = sorted.filter((e) => !place.mine || !e.office_id || e.office_id === place.mine || doctor && e.provider_id === uid);      // the next one is somebody who sits in this office
  const ready = here.filter((e) => stage(e) === mine);
  const next = tech ? nextUrgent(ready, uid, tech) ?? ready[0] : doctor ? nextUrgent(here, uid) ?? ready.find((e) => !waitsFirst(e)) ?? ready[0] : undefined;
  const office = (e: any) => { const w = place.where(e.office_id); return w && <span className="sub2" data-testid="at-office">{w}</span>; };
  // the visit was opened at the wrong office: the drug stock, and whoever looks for the patient, go by it
  const [busy, setBusy] = useState(false), [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const moves = (e: any): Act[] => (!place.several || done(e) ? [] : place.all.filter((o) => o.office_id !== e.office_id).map((o) => ({ label: `Is at ${o.name}`, aria: `${e.first_name} ${e.last_name} is at ${o.name}`, off: busy, run: async () => {
    setBusy(true); setMsg(null);
    try { await api(`/encounters/${e.encounter_id}/office`, { body: { office_id: o.office_id, was: e.office_id } }); setMsg({ text: `${e.first_name} ${e.last_name} is now at ${o.name}.`, cls: "ok" }); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    await now.current(); setBusy(false); } })));
  const open = (e: any) => go((tech && !done(e) ? "/intake?id=" : "/visit?id=") + e.encounter_id);

  const today = sorted.map((e): Item => {
    const st = stage(e), wait = done(e) || e.left_unseen ? null : minsSince(tech || !e.intake_done_at ? e.created_at : e.intake_done_at);
    // the technician is finished with whoever the doctor has; a doctor still has to finish or cancel the visit of somebody who left
    const group = top(e) ? "first" : done(e) || tech && st !== "intake" ? "done" : st === "left" ? "away" : "here";
    return {
      key: `visit ${e.encounter_id}`, pid: e.patient_id, p: e, group, office: doctor && e.provider_id === uid ? null : e.office_id, menu: moves(e), here: !done(e) && !e.left_unseen && !(tech && st !== "intake"), rank: group === "here" ? (e === next ? 0 : st === mine ? 1 : 2) : 0, at: since(e), next: e === next, testid: "wl-row", visit: () => open(e),
      what: done(e) ? "seen today" : st === "left" ? "left before being seen" : "here now", time: done(e) ? clock(e.signed_at) : st === "left" ? clock(e.created_at) : wait != null ? span(wait) : "", long: wait != null && wait >= LONG_WAIT,
      line: <><Why e={e} other={!tech && top(e) && uid && e.provider_id !== uid ? e.provider : null} /><Reason e={e} none="no reason given" />{st === "intake" && <Tests x={tests[e.encounter_id]} />}{!done(e) && !e.left_unseen && e.dilation_time && <span className="sub2" data-testid="dilating">Dilating drops {clock(e.dilation_time)}, {span(minsSince(e.dilation_time) ?? 0)} ago</span>}{office(e)}<Told e={e} /></>, facts: tech ? undefined : () => <Facts key={e.encounter_id} id={e.encounter_id} refresh={loads} />,
      pill: st === "ready" ? ["ready" + (tech ? " for doctor" : ""), tech ? "" : "ok"] : st === "intake" ? [tech ? "needs intake" : "with technician", "info"] : st === "left" ? ["left before being seen", "warn"] : [st],
      grown: (st === "intake" && tests[e.encounter_id] ? JSON.stringify(tests[e.encounter_id]) : "") + (e.dilation_time ?? ""),      // these words come after the row and make it higher: a press right then was meant for what stood there
      act: { label: tech && st === "intake" ? "Start intake" : done(e) || tech ? "Open" : st === "left" ? "Finish or cancel" : "Open visit", run: () => open(e) },
    };
  });
  const old = (late ?? []).map((e): Item => ({
    key: `visit ${e.encounter_id}`, pid: e.patient_id, p: e, group: waitsFirst(e) ? "first" : "away", rank: 0, at: String(e.date_of_service).slice(0, 10), testid: "unsigned-row", visit: () => open(e), what: "note to sign",
    line: <>{e.physician_gone && <span className="warn" data-testid="physician-gone">{e.physician_gone} can no longer sign: you can only cancel it · </span>}<Why e={e} /><Reason e={e} none="no reason given" />{office(e)}<Told e={e} /></>,
    pill: [e.note_started ? "note not signed" : e.left_unseen ? "left before being seen" : "no note yet", "warn"], act: { label: e.physician_gone ? "Open visit" : "Finish note", run: () => open(e) },
  }));
  return { items: [...today, ...old], rows, busy: false, ready: !on || (rows !== null || !!lost) && (!doctor || late !== null || lateErr), lost: !!lost || !!lateErr, head: on && <><Say m={msg} />
    <TryAgain what={rows ? "Today's list may be out of date." : "Today's visits could not be loaded."} err={lost} again={() => now.current()} />
    <TryAgain what="Could not check for unsigned visits from earlier days." err={lateErr ? "Trying again." : ""} again={() => now.current()} />
    {waiting && <TryAgain what="Could not check for missing tests." err={noTests} again={() => readTests.current()} />}</> };
}

// Vision, pressure and allergies of the next patient, from the encounter itself (GET /encounters/{id}), the same answer the visit screen opens with.
// Safety rules (PR 83 review round 3):
//  - they are BOUND to the encounter id: stored with the id they were fetched for, and drawn only when that id is the visit of the row (this part is also keyed by the id, so
//    a new patient starts empty). No render can show one patient's numbers under another patient's name, even for a frame.
//  - they are fetched again with every refresh of the list (10 s, and at once when the tab comes back); each request is numbered and only the newest one's answer is used.
//  - a failed refresh is said: before any details, "Could not load"; after, the last details stay with "Not updated since <time>", in amber, with Retry.
function Facts({ id, refresh }: { id: string; refresh: number }) {
  const [got, setGot] = useState<{ id: string; data: any; at: number } | null>(null);
  const [fail, setFail] = useState<{ id: string; at: number } | null>(null);
  const seq = useRef(0);
  const fetchNow = useCallback(() => {
    const n = ++seq.current;
    api<any>("/encounters/" + id, { background: true }).then((r) => {
      if (n !== seq.current || (r?.encounter_id && r.encounter_id !== id)) return;   // superseded, or not this visit
      setGot({ id, data: r, at: Date.now() }); setFail(null);
    }).catch(() => { if (n === seq.current) setFail({ id, at: Date.now() }); });
  }, [id]);
  useEffect(() => { fetchNow(); }, [fetchNow, refresh]);
  useEffect(() => () => { seq.current++; }, []);   // unmounted: any answer still on its way is ignored
  const d = got && got.id === id ? got.data : null, failed = fail && fail.id === id ? fail : null, stale = d && failed && failed.at >= (got?.at ?? 0);
  const f = d?.findings ?? {}, ctx = d?.context ?? {}, allergies = ctx.allergies ?? [], prev = (ctx.previous ?? [])[0], none = saidNone(ctx, "allergies");
  const pair = (od: any, os: any) => (od == null && os == null ? null : <><b>{od ?? "—"}</b><i className="od">OD</i><b>{os ?? "—"}</b><i className="os">OS</i></>);
  const va = pair(f.va_sc_od ?? f.va_cc_od, f.va_sc_os ?? f.va_cc_os), iop = pair(f.iop_od, f.iop_os);
  const stops = (ctx.alerts ?? []).filter((x: any) => x.severity === "stop" || x.severity === "warn");
  return <span className="nc-facts" aria-live="polite" data-encounter={d ? id : undefined}>
    {!d ? (failed ? <span className="fact miss" data-testid="nc-error">Could not load intake details. <button className="mini" onClick={fetchNow}>Retry</button></span> : <span className="m">Loading intake…</span>) : <>
      {va ? <span className="fact"><span className="k">Vision</span>{va}</span> : <span className="fact miss">Vision not measured</span>}
      {iop ? <span className="fact"><span className="k">Pressure</span>{iop}</span> : <span className="fact miss">Pressure not measured</span>}
      {allergies.length > 0 ? <span className="fact al">Allergy: {allergies.map((x: any) => x.substance).join(", ")}</span> : <span className="fact m">{none ? `No known allergies · asked ${none.asked_on}` : "No allergies recorded"}</span>}
      {stops.length > 0 && <span className="fact al" title={stops.map((x: any) => x.message).join("\n")}>{stops.length} alert{stops.length > 1 ? "s" : ""}</span>}
      {prev && <span className="fact m">Last visit {dateWords(String(prev.date_of_service))}{prev.assessment_text ? `: ${prev.assessment_text}` : ""}</span>}
      {stale && <span className="fact miss" data-testid="nc-stale">Not updated since {clock(new Date(got!.at).toISOString())}. <button className="mini" onClick={fetchNow}>Retry</button></span>}
    </>}
  </span>;
}
