"use client";
// How the clinic stands on Medicare's quality measures (administrators; reached from Reports). backend/app/quality.py works it out from signed charts, lib/quality.ts puts it in words. Nothing is entered here
// and nothing is sent. One row per measure; it opens into the patients it is still waiting for, each one a link to the chart. Ink and grey only: this is a count, no verdict.
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText, link } from "@/lib/api";
import { dateWords } from "@/lib/time";
import { called, GROUPS, line, percent, SECTIONS, WHY, WORDS, type Case, type Group, type Measure, type Quality } from "@/lib/quality";
import { Arrow, onRow } from "@/components/list/Rows";
import { Loading, Shell } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";
import "../reports.css";
import "./quality.css";

const LIMIT = 200;      // as in backend/app/quality.py

function Cases({ m, q, running }: { m: Measure; q: Quality; running: boolean }) {
  const has = GROUPS.filter((g) => m[g]), [pick, setPick] = useState<Group>(has[0]), ask = `measure=${m.id}&group=${pick}&year=${q.year}`, now = useRef(ask), w = WORDS[m.id];
  const [got, setGot] = useState<{ ask: string; rows: Case[] } | null>(null), [err, setErr] = useState("");
  const load = () => { now.current = ask; setErr(""); return api(`/reports/quality/rows?${ask}`).then((rows) => { if (now.current === ask) setGot({ ask, rows }); }, (x) => { if (now.current === ask) setErr(errText(x)); }); };      // a late answer never stands under another choice
  useEffect(() => void load(), [ask]);      // eslint-disable-line react-hooks/exhaustive-deps
  const rows = got?.ask === ask ? got.rows : null;
  return <div className="behind" data-testid={`cases-${m.id}`}>
    <p>{w.asks} <span className="muted">{w.sees}</span></p>
    <span className="tray small" role="group" aria-label="Which ones">{has.map((g) => <button key={g} type="button" aria-pressed={pick === g} onClick={() => setPick(g)}>{called(g, running)} <span className="num">{m[g].toLocaleString("en-US")}</span></button>)}</span>
    <div className="whos" aria-busy={!rows && !err}>
      {(WHY[pick] || m[pick] > LIMIT) && <p className="muted">{WHY[pick]}{m[pick] > LIMIT && ` The newest ${LIMIT} are shown.`}</p>}
      <TryAgain what="The patients could not be loaded." err={err} again={load} />
      {!rows ? !err && <Loading /> : <ul>{rows.map((r, k) => <li key={k}><span className="d">{r.on ? dateWords(r.on) : ""}</span>
        {r.patient_id ? <a className="nmlink" href={link(`/patient?id=${r.patient_id}`)}>{r.last_name}, {r.first_name}</a> : <span>{r.last_name}, {r.first_name}</span>}<span className="wd">{r.words}</span></li>)}</ul>}
    </div></div>;
}

export default function QualityPage() {
  const [q, setQ] = useState<Quality | null>(null), [year, setYear] = useState<number | null>(null), [err, setErr] = useState(""), [open, setOpen] = useState(""), now = useRef<number | null>(null);
  const load = () => { now.current = year; setErr(""); return api(`/reports/quality${year ? `?year=${year}` : ""}`).then((x) => { if (now.current === year) setQ(x); }, (x) => { if (now.current === year) setErr(errText(x)); }); };
  useEffect(() => void load(), [year]);      // eslint-disable-line react-hooks/exhaustive-deps
  const crumb = <><a href={link("/reports")}>Reports</a> / <b>Medicare quality scores</b></>;
  if (!q) return <Shell crumb={crumb}>{!err && <Loading />}<TryAgain what="The scores could not be loaded." err={err} again={load} /></Shell>;
  const shown = year ?? q.year, waiting = shown !== q.year, running = Number(q.today.slice(0, 4)) === q.year, by = new Map(q.measures.map((m) => [m.id, m])), flip = (id: string) => setOpen(open === id ? "" : id);
  const row = (m: Measure) => { const p = percent(m), any = GROUPS.some((g) => m[g]), w = WORDS[m.id];
    return <div key={m.id} className={"li" + (any ? " goes" : "")} data-testid={`measure-${m.id}`} onClick={any ? onRow(() => flip(m.id)) : undefined}>
      <span className="n"><b>{w.title}</b></span><span className="big">{p == null ? "–" : `${p}%`}</span>
      <div className="w">{line(m)}{p != null && <span className="scale" aria-hidden="true"><i style={{ width: `${(100 * m.met) / m.of}%` }} />{m.averages.map(([a]) => <em key={a} style={{ left: `${a}%` }} />)}</span>}
        {p != null && <small>{m.averages.length ? `Nationwide ${m.averages.map(([a, how]) => `${Math.floor(a)}% ${how}`).join(", ")}` : "No nationwide number published"}</small>}</div>
      <span className="a">{any && <Arrow open={open === m.id} of={w.title} flip={() => flip(m.id)} />}</span>
      {any && open === m.id && <div className="more"><Cases key={q.year} m={m} q={q} running={running} /></div>}</div>; };
  return (
    <Shell crumb={crumb}>
      <div className="ph"><div><h1>Medicare quality scores</h1><div className="sub">{q.year}{running && ", so far"}. Worked out from the signed charts. Nothing is sent to Medicare.</div></div>
        <span className="tray" role="group" aria-label="Year">{q.years.map((y) => <button key={y} type="button" aria-pressed={shown === y} onClick={() => setYear(y)}>{y}</button>)}</span></div>
      <TryAgain what={`The scores of ${shown} could not be loaded.`} err={err} again={load} />
      {waiting ? !err && <Loading /> : <div className="qlist one owner quality">{SECTIONS.map(([name, ids]) => <section key={name}><h2 className="grp">{name}</h2><div className="rows">{ids.map((id) => row(by.get(id)!))}</div></section>)}</div>}
      <div className="muted qnotes">
        <p>Medicare asks a practice to report six measures of its choice and scores those with at least 20 cases. Patients of every insurer count. To report them, a registry or certified software has to send them; this page does not.</p>
        <p>Counted by Medicare&apos;s definitions of {q.defined}{q.year > q.defined && `, because those of ${q.year} were not published as data yet when this was built`}. Nationwide are the averages Medicare published for {q.defined}, one for each way of reporting; they come from what was reported for 2024. Reasons Medicare accepts that nobody enters here, such as hospice care, are not taken into account. It is a count to work with, not a certified calculation.</p>
        {DEMO && <p>Demo: these patients were made up for this page alone and stand on no other page.</p>}
      </div>
    </Shell>
  );
}
