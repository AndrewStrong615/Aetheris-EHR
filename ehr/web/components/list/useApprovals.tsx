"use client";
// Insurer approvals that run out (GET /approvals): ended, ending within 30 days, used up, or from an insurer the patient does not have any more. For the front desk and the biller, who ask the insurer for
// a new one. Worked out anew by the server at every look: a row is gone as soon as the new approval is on file,
// or the insurer was asked electronically ("Ask the insurer"; for a drug that is being given the server does that by itself).
import { useEffect, useState } from "react";
import { api, DEMO, errText, go } from "@/lib/api";
import { useLists } from "@/lib/useLists";
import { dateWords } from "@/lib/time";
import { askedInsurer, askInsurer, notNeeded, type Need } from "@/components/Approvals";
import { TryAgain } from "@/components/TryAgain";
import { nameOf, type Item, type Source, Say } from "./Rows";

export function useApprovals(wanted: boolean): Source {
  const on = wanted && !DEMO;
  const [rows, setRows] = useState<(Need & { first_name: string; last_name: string; dob: string; phone: string | null })[] | null>(null), [lost, setLost] = useState(""), [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const load = () => api("/approvals").then((x) => { setRows(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => { if (on) void load(); }, []);
  useLists("approvals", (x) => { setRows(x); setLost(""); });
  const press = async (what: () => Promise<any> | null, said: (r: any) => string) => {
    setSaving(true); setMsg(null);
    try { const r = await what(); if (r) setMsg({ text: said(r), cls: "ok" }); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    await load(); setSaving(false);
  };
  return {
    items: (rows ?? []).map((a): Item => ({ key: `approval ${a.auth_id}`, pid: a.patient_id, p: a, testid: "approval-row", group: "away", rank: a.too_late ? 0 : 1, at: a.until, what: "insurer approval",
      line: <><span className="what">Insurer approval for {a.for}: {a.text}. Ask for a new one</span>
        <span className="sub2">{a.next_visit ? <span className={a.too_late ? "warn" : ""}>Next visit booked {dateWords(a.next_visit)}</span> : "No visit booked"} · number {a.number}{a.asked_on && ` · insurer asked on ${dateWords(a.asked_on)}`}</span></>,
      act: a.can_ask ? { label: "Ask the insurer", aria: `Ask the insurer for a new approval for ${nameOf(a)}`, off: saving, run: () => press(() => askInsurer(a.patient_id, a.drug, a.eye), () => "The insurer is being asked. The answer goes on the chart by itself; you hear of it only if something is missing.") }
        : { label: "Enter the new one", aria: `Enter the new approval of ${nameOf(a)}`, off: saving, run: () => go(`/patient?id=${a.patient_id}&renew=${a.auth_id}`) },
      menu: [...(a.can_ask ? [{ label: "Enter the new one", off: saving, run: () => go(`/patient?id=${a.patient_id}&renew=${a.auth_id}`) }] : []), { label: "Asked the insurer, look again in a week", off: saving, run: () => press(() => askedInsurer(a.auth_id), (r) => `Back on this list on ${dateWords(r.look_again_on)}, unless the new approval is on file by then.`) },
        ...(a.kind === "begins" ? [] : [{ label: "Not needed any more", off: saving, run: () => press(() => notNeeded(a), () => "Nobody is reminded of it any more.") }])] })),
    busy: false, ready: !on || rows !== null || !!lost, lost: !!lost, head: on && <><Say m={msg} /><TryAgain what="Could not check for insurer approvals that run out." err={lost} again={load} /></> };
}
