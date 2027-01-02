"use client";
// How the clinic is running, in an administrator's words. /reports/metrics holds more (the medians in milliseconds of each step are for whoever builds this, no longer on the page).
import { useEffect, useState } from "react";
import { api, errText } from "@/lib/api";
import { Loading, Shell } from "@/components/Shell";
import { STATUS } from "@/lib/claimList";
import { TryAgain } from "@/components/TryAgain";

const cap = (s: string) => s[0].toUpperCase() + s.slice(1);
const pct = (x: number | null | undefined) => (x == null ? "–" : `${Math.round(Number(x) * 100)}%`);
export default function Reports() {
  const [m, setM] = useState<any>(null);
  const [err, setErr] = useState("");
  const load = () => api("/reports/metrics").then(setM).catch((x) => setErr(errText(x)));
  useEffect(() => void load(), []);
  if (!m) return <Shell title="Reports">{!err && <Loading />}<TryAgain what="The reports could not be loaded." err={err} again={load} /></Shell>;
  const v = m.visits;
  const tiles: [string, string, string][] = [
    ["Signed visits", String(v.signed), `in the last ${m.days} days`],
    ["A doctor's time per visit", v.median_seconds == null ? "–" : `${Math.round(v.median_seconds)} s`, `half took less: touching and typing, not speaking. Measured at ${v.timed} of ${v.signed} visits`],
    ["Visits under one minute", pct(v.share_under_60s), `of the ${v.timed} that were measured`],
    ["Notes with a question to answer", pct(v.share_with_review_items), "something dictated was not clear or did not fit"],
    ["Claims nobody had to touch", pct(m.claims_without_manual_touch), "no check held them, and nobody had to approve them"],
  ];
  const where = new Map<string, number>();      // the server's finer steps that have the same words here are one line
  for (const c of m.claims_by_status) { const words = cap(STATUS[c.status]?.[0] ?? c.status); where.set(words, (where.get(words) ?? 0) + Number(c.n)); }
  const maxC = Math.max(1, ...where.values());
  const bar = (label: string, val: string, share: number) => (
    <div key={label} style={{ marginBottom: 10 }}><div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5, marginBottom: 4 }}><span>{label}</span><span className="mono">{val}</span></div>
      <div className="bar"><i style={{ width: `${Math.round(share * 100)}%` }} /></div></div>);
  return (
    <Shell crumb={<b>Reports</b>}>
      <div className="ph"><div><h1>How the clinic is running</h1><div className="sub">The last {m.days} days</div></div></div>
      <div className="stats">{tiles.map(([k, val, sub]) => <div key={k} className="stat"><span>{k}</span><b>{val}</b><small>{sub}</small></div>)}</div>
      <div className="box" style={{ maxWidth: 560 }}><h2>Where the claims are</h2>
        {where.size ? [...where].map(([words, n]) => bar(words, String(n), n / maxC)) : <p className="muted" style={{ margin: 0 }}>No claims yet.</p>}</div>
      <p className="muted" style={{ marginTop: 18 }}>Counted from real use, without any patient&apos;s name.</p>
    </Shell>
  );
}
