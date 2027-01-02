"use client";
// How the clinic is doing, for whoever runs it (administrators). A few numbers, each one a row that opens: what it is made of, and the patients behind it. backend/app/owner.py counts, lib/owner.ts
// puts it in words. The bars are the months: pressing one (or the arrow keys) shows that month everywhere above "Right now". Nothing here is a forecast, a goal or a judgement.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, DEMO, errText, link } from "@/lib/api";
import { dateWords } from "@/lib/time";
import { CUT, CUTS, DAY, firstMonth, line, money, monthWords, MONTHLY, of, parts, rowWords, some, sum, type Cut, type Kind, type Owner } from "@/lib/owner";
import { Arrow, onRow } from "@/components/list/Rows";
import { Loading, Shell } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";
import "./reports.css";

const LIMIT = 200;      // as in backend/app/owner.py
const pct = (n: number, all: number) => (all ? `${Math.round((100 * n) / all)}%` : "–");

/** What a number is made of, and the patients behind it. */
function Behind({ o, kind, month }: { o: Owner; kind: Kind; month: string }) {
  const gs = of(o, kind, month), cuts = CUTS[kind], [by, setBy] = useState<Cut>(cuts[0]), [pick, setPick] = useState(""), all = sum(gs), cut = parts(o, gs, by), chosen = cut.find((x) => x.key === pick), plain = ["visits", "missed", "unbilled"].includes(kind);      // plain: counted in patients; what an unsigned visit is worth nobody knows
 
  const ask = new URLSearchParams({ kind, ...(MONTHLY.includes(kind) ? { month } : {}), ...(chosen?.ask ?? {}) }).toString(), now = useRef(ask);
  const [got, setGot] = useState<{ ask: string; rows: any[] } | null>(null), [err, setErr] = useState("");
  const load = () => { now.current = ask; setErr(""); return api(`/reports/owner/rows?${ask}`).then((rows) => { if (now.current === ask) setGot({ ask, rows }); }, (x) => { if (now.current === ask) setErr(errText(x)); }); };      // an answer that comes late never stands under another choice
  useEffect(() => void load(), [ask]);      // eslint-disable-line react-hooks/exhaustive-deps
  const size = (x: { n: number; amount: number }) => (plain ? x.n : x.amount), most = Math.max(1, ...cut.map(size)), rows = got?.ask === ask ? got.rows : null, n = chosen?.n ?? all.n;
  const one = (key: string, label: string, x: { n: number; amount: number }, bar?: number) => (
    <label key={key || "all"} className="part"><input type="radio" className="sr" name={`${kind}-${by}`} checked={(chosen?.key ?? "") === key} onChange={() => setPick(key)} />
      <span className="lb">{label}</span><span className="bar" aria-hidden="true">{bar != null && <i style={{ width: `${Math.max(0, Math.min(100, 100 * bar))}%` }} />}</span><span className="num">{plain ? x.n.toLocaleString("en-US") : money(x.amount)}{!plain && kind !== "money" && <small>{x.n.toLocaleString("en-US")}</small>}</span></label>);
  return <div className="behind" data-testid={`behind-${kind}`}>
    {cuts.length > 1 && <span className="tray small" role="group" aria-label="How it is taken apart">{cuts.map((c) => <button key={c} type="button" aria-pressed={by === c} onClick={() => { setBy(c); setPick(""); }}>{kind !== "money" && c === "payer" ? "By insurer" : kind === "visits" && c === "why" ? "New or known" : CUT[c]}</button>)}</span>}
    <fieldset className="parts"><legend className="sr">Show the patients of</legend>{one("", "Everything", all)}{cut.map((x) => one(x.key, x.label, x, size(x) / most))}</fieldset>
    {kind === "waiting" && <p className="muted">At the clinic&apos;s own prices. Insurers usually pay less.</p>}
    <div className="whos" aria-busy={!rows && !err}>
      <p className="muted">{some(n, kind === "owed" ? "patient" : kind === "money" ? "payment" : "entry", kind === "owed" ? "patients" : kind === "money" ? "payments" : "entries")}{n > LIMIT && `, the first ${LIMIT} are shown`}, with the {DAY[kind]}.</p>
      <TryAgain what="The patients could not be loaded." err={err} again={load} />
      {!rows ? !err && <Loading /> : <ul>{rows.map((r, k) => <li key={k}><span className="d">{dateWords(r.day)}</span>
        {r.patient_id ? <a className="nmlink" href={link(`/patient?id=${r.patient_id}`)}>{r.last_name}, {r.first_name}</a> : <span>{r.last_name}, {r.first_name}</span>}<span className="wd">{rowWords(kind, r)}</span><span className="num">{r.amount == null ? "" : money(r.amount)}</span></li>)}</ul>}
      {kind === "owed" ? <a className="word" href={link("/balances")}>Open Balances</a> : (kind === "refused" || kind === "waiting" || kind === "unbilled") && <a className="word" href={link("/claims")}>Open Claims</a>}
    </div></div>;
}

export default function Reports() {
  const [o, setO] = useState<Owner | null>(null), [err, setErr] = useState(""), [at, setAt] = useState(""), [open, setOpen] = useState("");
  const load = () => api("/reports/owner").then((x) => { setErr(""); setO(x); }).catch((x) => setErr(errText(x)));
  useEffect(() => void load(), []);
  if (!o) return <Shell title="Reports">{!err && <Loading />}<TryAgain what="The reports could not be loaded." err={err} again={load} /></Shell>;
  const month = at || firstMonth(o), k = o.months.indexOf(month), running = k === o.months.length - 1, before = o.months[k - 1], came = o.months.map((m) => sum(of(o, "money", m)).amount), top = Math.max(1, ...came);
  const gs = of(o, "money", month), patients = sum(gs.filter((g) => g.payer === "Patients")).amount, glasses = sum(gs.filter((g) => g.payer === "Glasses")).amount, insurers = sum(gs.filter((g) => !["Patients", "Glasses"].includes(g.payer ?? ""))).amount, t = o.time[month], flip = (x: string) => setOpen(open === x ? "" : x);
  const row = (key: string, title: string, big: string, sub: ReactNode, body: ReactNode) => <div key={key} className={"li" + (body ? " goes" : "")} data-testid={`owner-${key}`} onClick={body ? onRow(() => flip(key)) : undefined}>
    <span className="n"><b>{title}</b></span><span className="big">{big}</span><div className="w">{sub}</div><span className="a">{body && <Arrow open={open === key} of={title} flip={() => flip(key)} />}</span>
    {body && open === key && <div className="more">{body}</div>}</div>;
  const number = (kind: Exclude<Kind, "money">) => { const x = line(o, kind, month); return row(kind, x.title, x.big, x.sub, x.none ? null : <Behind key={MONTHLY.includes(kind) ? month : kind} o={o} kind={kind} month={month} />); };
  const fact = (label: string, value: string, words: string) => <li key={label}><span>{label}</span><b>{value}</b><small>{words}</small></li>;
  return (
    <Shell crumb={<b>Reports</b>}>
      <div className="ph"><div><h1>How the clinic is doing</h1><div className="sub">Counted from what is on file, nothing is estimated</div></div></div>
      <section className="box moneyin" data-testid="owner-money">
        <div className="say"><h2>Money in, {monthWords(month)}{running && ", so far"}</h2><b className="hero">{money(insurers + patients + glasses)}</b>
          <p>Insurers {money(insurers)} · Patients {money(patients)}{glasses !== 0 && ` · Glasses ${money(glasses)}`}{before && <span className="muted">{monthWords(before)}{running ? ", the whole month" : ""}: {money(came[k - 1])}</span>}</p></div>
        <fieldset className="months"><legend className="sr">Which month</legend>{o.months.map((m, j) => <label key={m} data-tip={`${monthWords(m)}${j === o.months.length - 1 ? ", so far" : ""}: ${money(came[j])}`}>
          <input type="radio" className="sr" name="month" checked={m === month} onChange={() => setAt(m)} aria-label={`${monthWords(m)}: ${money(came[j])}`} /><span className="col"><i style={{ height: `${Math.max(0, (100 * came[j]) / top)}%` }} /></span><span className="mo">{monthWords(m, true)}{(j === 0 || m.endsWith("-01")) && <small>{m.slice(0, 4)}</small>}</span></label>)}</fieldset>
        {gs.length > 0 && <div className="from"><Arrow open={open === "money"} of="money in" text="Where it came from" flip={() => flip("money")} />{open === "money" && <Behind key={month} o={o} kind="money" month={month} />}</div>}
      </section>
      <div className="qlist one owner">
        <section><h2 className="grp">{monthWords(month)}{running && <em>so far</em>}</h2><div className="rows">{number("refused")}{number("visits")}{number("missed")}
          {row("time", "A doctor's time per visit", t?.median_seconds == null ? "–" : `${Math.round(t.median_seconds)} s`, t?.timed ? `${t.timed > 1 ? "Half took less. " : ""}Measured at ${t.timed.toLocaleString("en-US")} of ${some(t.signed, "signed visit")}` : "Not measured in this month",
            t ? <ul className="facts">{fact("Under one minute", pct(t.under_60s, t.timed), "of the visits that were measured: touching and typing, not speaking")}{fact("Notes with a question to answer", pct(t.with_questions, t.signed), "something dictated was not clear or did not fit")}{fact("Claims nobody had to touch", pct(t.untouched, t.claims), "no check held them, and nobody had to approve them")}</ul> : null)}</div></section>
        <section><h2 className="grp">Right now</h2><div className="rows">{number("unbilled")}{number("waiting")}{number("owed")}</div></section>
        <section><h2 className="grp">The year</h2><div className="rows"><div className="li" data-testid="owner-feedback"><span className="n"><b>What patients say</b></span><span className="big" />
          <div className="w">Their answers after a visit, every one of them</div><span className="a"><a className="word" href={link("/reports/feedback")} aria-label="Open What patients say">Open</a></span></div>
          <div className="li" data-testid="owner-quality"><span className="n"><b>Medicare quality scores</b></span><span className="big" />
          <div className="w">Eight eye care measures, worked out from the signed charts</div><span className="a"><a className="word" href={link("/reports/quality")} aria-label="Open Medicare quality scores">Open</a></span></div></div></section>
      </div>
      {DEMO && <p className="muted">Demo: most of these visits, claims and payments were made up for this page alone, so that there is a year to look at, and stand on no other page. Patients whose name is a link are in this demo.</p>}
    </Shell>
  );
}
