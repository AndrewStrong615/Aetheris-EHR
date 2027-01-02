"use client";
// Glaucoma and retina on one screen: on the doctor's chart, and behind "Over the years" on the visit (lib/encounter/glance.ts arranges it, backend/app/glance.py reads it).
// Right eye left, left eye right, one time line for everything. There is nothing to set up and no button for a choice: pressing or dragging on the drawing chooses a day, a line
// goes through all of it, and below it stands everything that is on file for that day, in words. It concludes nothing.
import { useEffect, useMemo, useRef, useState } from "react";
import { link } from "@/lib/api";
import * as adapter from "@/lib/encounter/adapter";
import { dayMore, dayRows, EYES, nearest, nowOf, screen, views, visitOf, worthIt, type Glance as Data, type Lane, type Plot, type Side, type View } from "@/lib/encounter/glance";
import { dateWords } from "@/lib/time";
import { whenFree } from "@/lib/urgent";
import { TryAgain } from "../TryAgain";
import { EyeB } from "./EyeB";
import { Modal } from "./Modal";
import "./glance.css";

const P = (n: number) => `${Math.min(100, Math.max(0, n * 100))}%`, SIDE = { OD: "Right eye", OS: "Left eye" } as const, TITLE: Record<View, string> = { glaucoma: "Glaucoma", retina: "Retina" };

/** One eye's part of one row: everything in it is placed by `left` on the same time line. */
const Cell = ({ eye, tall, cur, children, label }: { eye: Side; tall?: number; cur: number; children: React.ReactNode; label?: string }) =>
  <div className={`gcell e-${eye.toLowerCase()}`} style={tall ? { height: tall + 38 } : undefined} role={label ? "img" : undefined} aria-label={label}><div className="gx" data-time><i className="cur" style={{ left: P(cur) }} />{children}</div></div>;

function Curve({ p, eye, cur, on, wide }: { p: Plot; eye: Side; cur: number; on: string; wide: number }) {
  const e = p.eye[eye], tests = new Set(e.dots.map((d) => d.test).filter(Boolean));
  return <Cell eye={eye} tall={p.tall} cur={cur} label={`${p.name}, ${SIDE[eye].toLowerCase()}: ${e.dots.length ? e.dots.map((d) => `${d.v}${d.test && tests.size > 1 ? ` (${d.test})` : ""} ${dateWords(d.on)}`).join(", ") : e.empty}`}>
    {p.grid.map((g) => <span key={g.t} className="gl" style={{ top: P(g.y) }}><i>{g.t}</i></span>)}
    {e.steps.map((t, i) => <span key={i} className="tg" style={{ left: P(t.x), width: P(t.to - t.x), top: P(t.y) }} />)}
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">{e.lines.map((l, i) => <polyline key={i} points={l} />)}</svg>
    {e.dots.map((d, i) => <span key={i} className={`pt${d.now ? " now" : ""}${d.on === on ? " at" : ""}${d.test === "10-2" ? " sq" : ""}`} style={{ left: P(d.x), top: P(d.y) }}>{d.label && <b className={`${d.label === "below" ? "low" : ""}${d.x < 0.04 ? " first" : (1 - d.x) * wide < d.v.length * 3.3 - 6 || d.x > 0.96 ? " last" : ""}`}>{d.v}</b>}</span>)}
    {e.dots.length === 0 && <span className="none">{e.empty}</span>}
  </Cell>;
}

function Strip({ l, eye, cur, on, wide }: { l: Lane; eye: Side; cur: number; on: string; wide: number }) {
  const e = l.eye[eye], say = [...e.bars.map((b) => b.say), ...e.marks.map((m) => `${m.say} ${dateWords(m.on)}`), ...e.words.map((w) => `${w.t} ${dateWords(w.on)}`)];
  let free = Infinity;      // a cup size is written only where it does not lie over the one before; the newest always
  const words = [...e.words].reverse().filter((w) => { const at = w.x * wide, long = w.t.length * 7.5 + 5, [from, to] = w.x < 0.05 ? [at, at + long] : w.x > 0.95 ? [at - long + 6, at + 6] : [at - long / 2, at + long / 2]; if (to > free) return false; free = from - 3; return true; });
  return <Cell eye={eye} cur={cur} label={`${l.name}, ${SIDE[eye].toLowerCase()}: ${say.join("; ") || "none"}`}>
    {(e.bars.length > 0 || e.marks.length > 0) && <span className="rail" />}
    {e.bars.map((b, i) => <span key={i} className={`gbar ${b.kind}${b.open ? " open" : ""}`} style={{ left: P(b.x), width: `max(5px, ${P(b.to - b.x)})` }} />)}
    {e.gaps.filter((g) => g.room * wide >= String(g.weeks).length * 6.5 + 7).map((g, i) => <span key={i} className="wk" style={{ left: P(g.x) }}>{g.weeks}</span>)}
    {e.marks.map((m, i) => <span key={i} className={`${l.kind === "scan" ? "gscan" : "once"}${m.on === on ? " at" : ""}`} style={{ left: P(m.x) }} />)}
    {words.map((w, i) => <span key={i} className={`gword${w.x < 0.05 ? " first" : w.x > 0.95 ? " last" : ""}${w.on === on ? " at" : ""}`} style={{ left: P(w.x) }}>{w.t}</span>)}
  </Cell>;
}

export function GlanceView({ data, which, enc = null, noted = null, head }: { data: Data; which: View[]; enc?: any; noted?: Record<string, unknown> | null; head?: React.ReactNode }) {
  const [view, setView] = useState<View>(which[0]), [chosen, setChosen] = useState<string | null>(null), [wide, setWide] = useState(300), box = useRef<HTMLDivElement>(null), held = useRef<{ x: number; y: number; on: boolean; cell: Element | null } | null>(null);
  const now = nowOf(enc, noted), nowKey = JSON.stringify(now), s = useMemo(() => screen(data, view, now, wide), [data, view, nowKey, wide]);      // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const el = box.current; if (!el) return; const look = () => setWide(el.querySelector("[data-time]")?.clientWidth || 300), o = new ResizeObserver(look); look(); o.observe(el); return () => o.disconnect(); }, []);
  // the day somebody chose stays when the other story is opened: the nearest one on file there
  const came = [...EYES.flatMap((e) => [...data[e].visits.map((v) => v.on), now[e]?.on ?? ""])].reduce((a, b) => (b > a ? b : a), "");      // it opens at the newest day the patient was here, not at a list somebody changed since
  const find = (on: string) => s.days.findIndex((d) => d.on === on), at = chosen === null ? (find(came) < 0 ? s.days.length - 1 : find(came)) : Math.max(0, find(chosen) < 0 ? s.days.findLastIndex((d) => d.on <= chosen) : find(chosen)), day = s.days[at], on = day?.on ?? data.today;
  const rows = dayRows(data, view, on, now, dateWords), visit = visitOf(data, on), today = EYES.some((e) => now[e]?.on === on);
  // A mouse chooses where it presses and while it is dragged. A finger that scrolls the page must not change the day on its way: it chooses when it taps, or once it clearly goes sideways.
  const pick = (e: React.PointerEvent) => { const over = document.elementFromPoint(e.clientX, e.clientY)?.closest(".gcell") ?? held.current?.cell, t = over?.querySelector("[data-time]"); if (!t || !box.current?.contains(t)) return; if (held.current) held.current.cell = over!; const r = t.getBoundingClientRect(); setChosen(s.days[nearest(s.days, (e.clientX - r.left) / r.width)].on); };
  const down = (e: React.PointerEvent) => { if (e.button) return; const mouse = e.pointerType === "mouse"; held.current = { x: e.clientX, y: e.clientY, on: mouse, cell: null }; if (mouse) { box.current!.setPointerCapture(e.pointerId); pick(e); } };
  const move = (e: React.PointerEvent) => { const h = held.current; if (!h) return; const dx = Math.abs(e.clientX - h.x), dy = Math.abs(e.clientY - h.y); if (h.on ||= dx > 8 && dx > dy * 1.5) pick(e); };
  const up = (e: React.PointerEvent) => { const h = held.current; if (h && (h.on || Math.hypot(e.clientX - h.x, e.clientY - h.y) < 8)) pick(e); held.current = null; };
  const key = (e: React.KeyboardEvent) => { const to = { ArrowLeft: at - 1, ArrowDown: at - 1, ArrowRight: at + 1, ArrowUp: at + 1, Home: 0, End: s.days.length - 1 }[e.key]; if (to === undefined || e.altKey || e.ctrlKey || e.metaKey) return; e.preventDefault(); setChosen(s.days[Math.min(s.days.length - 1, Math.max(0, to))].on); };
  const more = dayMore(data, view, on);
  if (!day) return null;
  const tests = new Set(s.plots.find((p) => p.key === "md") ? EYES.flatMap((e) => data[e].md.map((n) => n.test)) : []);
  return <div className="glance" data-testid="glance" data-view={view}>
    <div className="ghead">{head}{which.length > 1 && <span className="tray" role="group" aria-label="What is shown">{which.map((v) => <button key={v} type="button" aria-pressed={v === view} onClick={() => setView(v)}>{TITLE[v]}</button>)}</span>}</div>
    <div className="ggrid pick" ref={box} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => { held.current = null; }}>
      {/* the keyboard's way through the days; an element of its own, so that a screen reader still reads the drawings */}
      <div className="gkeys" role="slider" tabIndex={0} aria-label="Day on the time line" aria-valuemin={1} aria-valuemax={s.days.length} aria-valuenow={at + 1} aria-valuetext={dateWords(on)} data-testid="glance-days" onKeyDown={key} />
      <span className="glabel" />{EYES.map((e) => <h3 key={e}><EyeB eye={e} /> {SIDE[e]}</h3>)}
      {s.plots.map((p) => <div key={p.key} className="grow" data-testid={`glance-${p.key}`}><span className="glabel"><b>{p.name}</b>{p.unit && <small>{p.unit}</small>}{p.eye.OD.note && <small>{p.eye.OD.note === p.eye.OS.note ? p.eye.OD.note : `right ${p.eye.OD.note}, left ${p.eye.OS.note}`}</small>}{EYES.some((e) => p.eye[e].steps.length) && <small><i className="key" /> target</small>}</span>
        {EYES.map((e) => <Curve key={e} p={p} eye={e} cur={day.x} on={on} wide={wide} />)}</div>)}
      {s.lanes.map((l) => <div key={l.key} className="grow lane" data-testid="glance-lane"><span className="glabel"><b>{l.name}</b>{EYES.some((e) => l.eye[e].gaps.length) && <small>weeks between</small>}</span>{EYES.map((e) => <Strip key={e} l={l} eye={e} cur={day.x} on={on} wide={wide} />)}</div>)}
      <div className="grow years" aria-hidden="true"><span className="glabel" />{EYES.map((e) => <Cell key={e} eye={e} cur={-1}>{s.years.map((y) => <span key={y.y} className="yr" style={{ left: P(y.x) }}>{y.y}</span>)}</Cell>)}</div>
    </div>
    <section className="gday" aria-label="The chosen day" data-testid="glance-day">
      <h3>{today && on === data.today ? "Today" : dateWords(on)}{today ? <span className="muted"> this visit, not signed yet; its exam stands in the note</span> : visit && visit !== enc?.encounter_id && <> <a href={link(`/visit?id=${visit}`)}>open this visit</a></>}</h3>
      {rows.map((r) => <div key={r.key} className="ggrid drow" data-testid={`day-${r.key}`}><span className="glabel"><b>{r.name}</b></span>{EYES.map((e) => <div key={e} className="dcell"><span className="sr">{SIDE[e]}: </span>
        {r.eye[e].length ? r.eye[e].map((x, i) => <div key={i}>{x.href ? <a href={link(x.href)}>{x.text}</a> : x.text}{x.small && <small> {x.small}</small>}</div>) : <span className="muted">–</span>}</div>)}</div>)}
      {more.tests.map((t, i) => <div key={i} className="ggrid drow" data-testid="day-tests"><span className="glabel"><b>Tests</b></span><div className="dcell wide">{t}</div></div>)}
      {more.fixes.map((t, i) => <div key={i} className="ggrid drow" data-testid="day-fix"><span className="glabel"><b>Corrected later</b></span><div className="dcell wide">{t}</div></div>)}
      {more.beside.length > 0 && <p className="muted beside">Also described that day: {more.beside.join(", ")}.</p>}
    </section>
    <p className="muted small">Press or drag on the drawing for another day. From the signed visits and the lists of this chart. A drop on the list may not have been used, and one whose name is not known here is not shown.{tests.size > 1 && " Field tests of different patterns are not joined; a square is a 10-2."}{s.corrected && " * Corrected later: the words and numbers are the ones that were signed."}{s.out.length > 0 && ` In words only: ${s.out.slice(-4).map((o) => o.replace(/\d{4}-\d\d-\d\d$/, (d) => dateWords(d))).join("; ")}${s.out.length > 4 ? `, and ${s.out.length - 4} more` : ""}.`}</p>
  </div>;
}

/** Reads the chart once and shows the overview. Nothing is shown for a chart without glaucoma or a disease of the retina, or with one day only: that day stands on the page already. */
export function Glance({ pid, chart, enc = null, noted = null, fresh, quiet = true }: { pid: string; chart: { problems?: any[]; treatments?: any[]; pressure?: any; mixed_up?: any }; enc?: any; noted?: Record<string, unknown> | null; fresh?: unknown; quiet?: boolean }) {
  const which = views(chart), [data, setData] = useState<Data | null>(null), [err, setErr] = useState(""), wanted = which.length > 0;
  const turn = useRef(0), load = async () => { const n = ++turn.current; try { const d = await adapter.glance(pid); whenFree(() => { if (n === turn.current) { setData(d); setErr(""); } }); } catch (e: any) { if (n === turn.current) setErr(e.message); } };      // a slow older answer never lies over a newer one
  useEffect(() => { if (wanted) void load(); }, [pid, wanted, fresh]);      // eslint-disable-line react-hooks/exhaustive-deps
  if (!wanted) return null;
  const shown = data && (!quiet || which.some((v) => worthIt(screen(data, v, nowOf(enc, noted)))));
  return <>{err && <TryAgain what="The overview could not be loaded." err={err} again={load} />}
    {!data ? !err && <div className="glance wait" aria-busy="true"><p className="muted">Drawing the years…</p></div> : shown && <>{chart.mixed_up && <p className="warn">This chart may hold two people: not all of this may belong to this patient.</p>}<GlanceView key={which.join()} data={data} which={which} enc={enc} noted={noted} head={<h2>{which.map((v, i) => (i ? TITLE[v].toLowerCase() : TITLE[v])).join(" and ")} over the years</h2>} /></>}</>;
}

/** On the visit it stays in the menu beside the patient's name, so that the page is as calm as it was. Its name there, or null when there is nothing to show. */
export const yearsOf = (enc: any): string | null => { const which = views(enc.context ?? {}); return which.length && (enc.context.trend ?? []).length ? which.map((v, i) => (i ? TITLE[v].toLowerCase() : TITLE[v])).join(" and ") + " over the years" : null; };
export const GlanceDialog = ({ enc, onClose }: { enc: any; onClose: () => void }) => <Modal label={yearsOf(enc) ?? "Over the years"} onClose={onClose} testId="glance-dialog" className="gdlg"><button type="button" className="word gclose" onClick={onClose}>Close</button><Glance pid={enc.patient_id} chart={enc.context} enc={enc} quiet={false} /></Modal>;
