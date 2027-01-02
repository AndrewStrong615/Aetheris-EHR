"use client";
// Payments of a plan that did not come (GET /payment-plans/late): five days after the day somebody of the front desk or the billing speaks to the patient. Worked out from the account at every look: a payment ends the row by itself.
import { useEffect, useState } from "react";
import { api, errText, go } from "@/lib/api";
import { dateWords } from "@/lib/time";
import { usd } from "@/components/Paper";
import { PlanWords, type Plan } from "@/components/PayInParts";
import { TryAgain } from "@/components/TryAgain";
import { nameOf, type Item, type Source, Say } from "./Rows";

export function usePlans(on: boolean): Source {
  const [rows, setRows] = useState<(Plan & { patient_id: string; first_name: string; last_name: string; dob: string; phone: string | null })[] | null>(null), [lost, setLost] = useState(""), [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const load = () => api("/payment-plans/late").then((x) => { setRows(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => { if (on) void load(); }, []);
  const spoke = async (id: string) => { setSaving(true); setMsg(null); try { const r = await api(`/payment-plans/${id}/spoke`, { method: "POST" }); setMsg({ text: `Back on this list on ${dateWords(r.look_again_on)}, unless the payment has come by then.`, cls: "ok" }); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); } await load(); setSaving(false); };
  return { items: (rows ?? []).map((x): Item => ({ key: `plan ${x.plan_id}`, pid: x.patient_id, p: x, testid: "plan-row", group: "away", rank: 2, at: x.late_since!, what: "payment did not come",
    line: <><span className="what">A payment did not come: <PlanWords x={x} /></span><span className="sub2">{usd(x.left)} left{x.phone ? ` · ${x.phone}` : " · no phone number on file"}</span></>,
    act: { label: "Open the account", aria: `Open the account of ${nameOf(x)}`, run: () => go(`/patient?id=${x.patient_id}#account`) },
    menu: [{ label: "Spoke to them, look again in a week", off: saving, run: () => spoke(x.plan_id) }] })),
    busy: false, ready: !on || rows !== null || !!lost, lost: !!lost, head: on && <><Say m={msg} /><TryAgain what="Could not check for payments of a plan that did not come." err={lost} again={load} /></> };
}
