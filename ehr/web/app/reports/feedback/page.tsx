"use client";
// What patients said after their visits (administrators; reached from Reports). backend/app/feedback.py counts it. Every answer stands here, good or bad; none is compared or judged, and no doctor gets a score.
import { useEffect, useState } from "react";
import { api, DEMO, errText, link } from "@/lib/api";
import { RATING } from "@/lib/feedback";
import { dateWords } from "@/lib/time";
import { Loading, Shell } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";
import "../reports.css";
import "./feedback.css";

type Row = { survey_id: string; patient_id: string | null; first_name: string; last_name: string; date_of_service: string; rating: number | null; worse: boolean | null; words: string | null; answered_at: string };
type Report = { on: boolean; asked: number; answered: number; rated: number; average: number | null; waits: number; spread: { rating: number; n: number }[]; rows: Row[] };
const num = (n: number) => n.toLocaleString("en-US");

export default function FeedbackReport() {
  const [r, setR] = useState<Report | null>(null), [lost, setLost] = useState("");
  const load = () => api<Report>("/reports/feedback").then((x) => { setR(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const top = Math.max(1, ...(r?.spread.map((x) => x.n) ?? [])), told = r?.rows.filter((x) => x.words || x.worse || (x.rating ?? 5) <= 2) ?? [];
  return <Shell crumb={<><a href={link("/reports")}>Reports</a> / <b>What patients say</b></>}>
    <div className="ph"><div><h1>What patients say</h1><div className="sub">{r ? r.asked ? `The last 12 months: ${num(r.answered)} of ${num(r.asked)} who were asked have answered` : "Nobody has been asked yet" : !lost && "Loading..."}</div></div></div>
    <TryAgain what="The answers could not be loaded." err={lost} again={load} />
    {!r ? !lost && <Loading /> : <>
      {!r.on && <p className="muted">The question after a visit is switched off. It is switched on in <a href={link("/settings#surveys")}>Settings</a>.</p>}
      {r.waits > 0 && <p data-testid="waits"><a href={link("/patients")}>{num(r.waits)} {r.waits === 1 ? "answer waits" : "answers wait"} for somebody at the front desk</a></p>}
      {r.rated > 0 && <section className="box spread" data-testid="spread"><p><b className="big">{r.average!.toFixed(1)}</b> of 5 on average, from {num(r.rated)} {r.rated === 1 ? "rating" : "ratings"}</p>
        <ul>{r.spread.map((x) => <li key={x.rating}><span>{RATING[x.rating]}</span><span className="bar" aria-hidden="true"><i style={{ width: `${(100 * x.n) / top}%` }} /></span><b>{num(x.n)}</b></li>)}</ul></section>}
      {told.length > 0 && <div className="qlist one"><section><h2 className="grp">In their own words</h2><div className="rows">{told.map((x) => <div key={x.survey_id} className="li saidrow" data-testid="answer">
        <span className="n">{x.patient_id ? <a className="nmlink" href={link(`/patient?id=${x.patient_id}`)}>{x.last_name}, {x.first_name}</a> : <b>{x.last_name}, {x.first_name}</b>}<small>Visit {dateWords(x.date_of_service)}</small></span>
        <span className="w">{x.words ? `“${x.words}”` : "No words"}<small>{[x.rating && RATING[x.rating], x.worse && "said that the eyes got worse"].filter(Boolean).join(", ")}</small></span></div>)}</div></section></div>}
      <p className="muted qnotes">Everybody who can get a text is asked after a visit, at most once in 90 days, whatever the visit was like. Please never answer a public review with anything about the person, not even that they are a patient.</p>
      {DEMO && <p className="muted">Demo: most of these answers were made up for this page alone. Patients whose name is a link are in this demo.</p>}</>}
  </Shell>;
}
