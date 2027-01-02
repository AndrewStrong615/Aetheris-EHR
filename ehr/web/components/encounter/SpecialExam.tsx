"use client";
// The special exams to look at: how the eyes stand in each direction of gaze, the eyelids in millimeters, the cornea, the numbers before laser vision correction.
// It paints only what lib/encounter/special.ts read out of the words or boxes, so correcting the words corrects the picture. On an ordinary visit it is nothing at all.
// Blue and violet say which eye, amber only that a number has passed a published limit. Nothing is called better, worse or allowed.
import { type ReactNode } from "react";
import { any, bed, BED, calledFor, CHANGED, DIRECTIONS, joined, PLACES, read, ROWS, unsure, worth, type Eye, type Grid, type Group, type Pair, type Place, type Read } from "@/lib/encounter/special";
import { dateWords } from "@/lib/time";
import { EyeB } from "./Header";
import "./special.css";

const EYES: Eye[] = ["od", "os"], WORN = { cc: "with glasses", sc: "without glasses", "": "" } as const;
/** An earlier visit: the newest one that holds a value is the one a value is compared with. */
export type Before = { date_of_service: string; test_results?: string | null; special_tests?: string | null; amendments?: unknown[] };
type Seen = { on: string; corrected: boolean; r: Read };
const earlier = (rows: Before[] | undefined): Seen[] => (rows ?? []).map((p) => ({ on: String(p.date_of_service).slice(0, 10), corrected: !!p.amendments?.length, r: read([p.test_results, p.special_tests].filter(Boolean).join("\n")) }))      // the signed words of the doctor first: what the technician typed differently never stands in their place
  .filter((p) => p.r.grids.length || Object.keys(p.r.rows).length);
function Last({ now, of, before }: { now?: string; of: (r: Read) => string | undefined; before: Seen[] }) {
  const p = before.find((x) => of(x.r) !== undefined); if (!p) return null; const v = of(p.r);
  return <small className="was">{v === now ? "same" : `last ${v}`} · {dateWords(p.on)}{p.corrected && ", note corrected later"}</small>;
}

/** Patient's right gaze on the left, as the examiner sees it; each field says its direction in words. */
function Gaze({ g, before }: { g: Grid; before: Seen[] }) {
  const around = DIRECTIONS.some((p) => p !== "D" && g.at[p]), tilts = (["tiltright", "tiltleft"] as Place[]).filter((p) => g.at[p]), now = (p: Place) => g.at[p];
  const name = (p: Place) => (p === "D" && g.primary ? "Straight ahead" : PLACES[p]), old = (p: Place) => (r: Read) => r.grids.find((x) => x.worn === g.worn)?.at[p];
  const box = (p: Place) => <div key={p} className={"g" + (now(p) ? "" : " none") + (p === "D" ? " mid" : "")} data-place={p}><small>{name(p)}</small>{now(p) ? <b>{now(p)}</b> : <span aria-label="not measured">–</span>}{now(p) && <Last now={now(p)} of={old(p)} before={before} />}</div>;
  return <figure className="gaze" data-worn={g.worn}><figcaption><b>Eye alignment</b>{g.worn && ` ${WORN[g.worn]}`}<span className="muted"> · prism diopters{around && ", as you face the patient"}</span></figcaption>
    {around ? <div className="nine">{DIRECTIONS.map(box)}</div> : g.at.D && <div className="nine few">{box("D")}{g.at.N && box("N")}</div>}
    {(around || !g.at.D) && (g.at.N || tilts.length > 0) ? <div className="nine few">{g.at.N && box("N")}{tilts.map(box)}</div> : !around && tilts.length > 0 && <div className="nine few">{tilts.map(box)}</div>}</figure>;
}

/** The lids drawn to their measured height over an average eye (iris 11.5 mm). */
function Lids({ e, r }: { e: Eye; r: Record<string, Pair> }) {
  const num = (k: string) => (r[k]?.[e] === undefined ? null : Number(r[k][e])), up = num("mrd1"), open = num("fissure"), low = num("mrd2") ?? (open != null && up != null ? open - up : null);
  if (up == null || !(up >= -6 && up <= 9)) return null;
  const S = 7, x = 80, y = 46, top = y - up * S, bottom = y + Math.max(0, Math.min(9, low ?? 5.5)) * S, lid = (c: number) => `M14 ${y + 8} Q${x} ${2 * c - y - 8} 146 ${y + 8}`, id = `lid-${e}`, shut = top >= bottom;
  return <svg viewBox="0 0 160 100" role="img" aria-label={`${e === "od" ? "Right" : "Left"} upper lid ${Math.abs(up)} mm ${up < 0 ? "below" : "above"} the middle of the pupil`}>
    <clipPath id={id}><path d={shut ? "M0 0" : `${lid(top)} Q${x} ${2 * bottom - y - 8} 14 ${y + 8} Z`} /></clipPath>
    <circle cx={x} cy={y} r={40.25} className="behind" /><circle cx={x} cy={y} r={12} className="behind" />
    <g clipPath={`url(#${id})`}><rect width="160" height="100" fill="#fff" /><circle cx={x} cy={y} r={40.25} fill="#8a93a3" /><circle cx={x} cy={y} r={12} fill="#1d2026" /><circle cx={x - 4} cy={y - 4} r={2.5} fill="#fff" /></g>
    <path d={lid(top)} className="lidline" />{!shut && <path d={lid(bottom)} className={"lidline" + (low == null ? " guess" : "")} />}</svg>;
}

/** What is left of the cornea: the same numbers as a bar, and the sum in words below it. */
function Bed({ e, r }: { e: Eye; r: Record<string, Pair> }) {
  const b = bed(r, e); if (!b) return null;
  const part = (n: number, name: string) => <span style={{ flexGrow: n }} className={name}><small>{name}</small>{n}</span>;
  return <div className="bedrow" data-eye={e}><div className="bedbar" aria-hidden="true">{part(b.f, "flap")}{part(b.a, "ablation")}{part(b.left, "bed")}</div>
    <p><EyeB eye={e.toUpperCase()} /> {b.t} − {b.f} − {b.a} = <b>{b.left} µm</b> of bed remaining, {b.share}% of the cornea changed{b.said != null && <b className="warn">. {b.said} µm was said, these numbers give {b.left}</b>}
      {(b.low || b.much) && <b className="warn" data-testid="bed-limit">. {[b.low && `Below ${BED} µm`, b.much && `${CHANGED}% or more`].filter(Boolean).join(", ")}</b>}</p></div>;
}

/** Before anything was measured today: the newest earlier measurements, one closed line, and only on a visit that is about them. */
export function LastSpecial({ before, reason, problems, age }: { before?: Before[]; reason?: string; problems?: any[]; age: number | null }) {
  const text = (p: Before) => [p.special_tests, p.test_results].filter(Boolean).join("\n"), i = (before ?? []).findIndex((p) => any(read(text(p))));
  if (i < 0 || !calledFor(reason, problems ?? [], age).length) return null;
  const p = before![i];
  return <details className="why" data-testid="last-special"><summary>Special measurements of {dateWords(String(p.date_of_service).slice(0, 10))}{p.amendments?.length ? ", note corrected later" : ""}</summary><SpecialExam text={text(p)} before={before!.slice(i + 1)} /></details>;
}

const TITLE: Record<Group, string> = { child: "Eye movements and depth vision", lids: "Eyelids", cornea: "Cornea", laser: "Before laser vision correction" };
/** text: where the numbers come from. beside: the other source of the same visit (typed by the technician, dictated by the physician); what the two say differently is named, never settled. */
/** always: the technician's own text. Whatever was typed there is shown, also one number, and words that name nothing we know. */
export function SpecialExam({ text, beside, before, title, always }: { text?: string | null; beside?: string | null; before?: Before[]; title?: ReactNode; always?: boolean }) {
  const r = read(text); if (!any(r) && !(always && text?.trim())) return null;
  const old = earlier(before), other = read(beside), w = worth(r), all = joined(r, other), words = [...r.left, ...(always ? r.other : [])], calc = w.laser && !unsure(r) && !unsure(other) && EYES.some((e) => bed(all, e));
  const keys = (g: Group) => Object.keys(ROWS).filter((k) => r.rows[k] && (ROWS[k].group === g || g === "laser" && ROWS[k].group === "cornea" && !w.cornea)), unlike = Object.keys(r.rows).flatMap((k) => EYES.filter((e) => r.rows[k][e] !== undefined && other.rows[k]?.[e] !== undefined && other.rows[k][e] !== r.rows[k][e]).map((e) => [k, e] as const));
  // the same direction, both times with or both times without glasses, and two different numbers
  const turned = r.grids.flatMap((g) => { const o = other.grids.find((x) => x.worn === g.worn); return (Object.keys(g.at) as Place[]).filter((p) => o?.at[p] !== undefined && o.at[p] !== g.at[p]).map((p) => `${PLACES[p]}${g.worn && ` ${WORN[g.worn]}`}: ${g.at[p]} here, ${o!.at[p]} measured before`); });
  const differs = [...turned, ...unlike.map(([k, e]) => `${ROWS[k].name}, ${e === "od" ? "right" : "left"} eye: ${r.rows[k][e]} here, ${other.rows[k][e]} measured before`)];
  // whatever was read and has no block of its own still stands in a table: nothing read is left out
  const shown = (["child", "lids", "cornea", "laser"] as Group[]).filter((g) => w[g]).flatMap(keys), rest = Object.keys(r.rows).filter((k) => !shown.includes(k));
  const table = (ks: string[]) => <table className="sprows"><thead><tr><th scope="col"><span className="sr">Measurement</span></th>{EYES.map((e) => <th key={e} scope="col"><EyeB eye={e.toUpperCase()} /></th>)}</tr></thead><tbody>{ks.map((k) => { const { name, unit } = ROWS[k], p = r.rows[k], one = ROWS[k].both && p.od === p.os && k === "stereo";
    const cell = (e: Eye) => <><b>{p[e] ?? "–"}</b>{p[e] !== undefined && p[e] !== "none" && unit && <span className="u"> {unit}</span>}{p[e] !== undefined && <Last now={p[e]} of={(x) => x.rows[k]?.[e]} before={old} />}</>;
    return <tr key={k} data-row={k}><th scope="row">{name}</th>{one ? <td colSpan={2}>{cell("od")}</td> : EYES.map((e) => <td key={e} data-eye={e}>{cell(e)}</td>)}</tr>; })}</tbody></table>;
  return <section className="special" aria-label="Special exam" data-testid="special-exam">
    {title && <p className="muted small">{title}</p>}
    {r.grids.map((g) => <Gaze key={g.worn} g={g} before={old} />)}
    {(["child", "lids", "cornea", "laser"] as Group[]).map((g) => w[g] && keys(g).length > 0 && <div key={g} className="spgroup" data-group={g}><h3>{TITLE[g]}</h3>
      {g === "lids" && r.rows.mrd1 && <div className="lidpics">{EYES.map((e) => <div key={e}>{r.rows.mrd1[e] !== undefined && <EyeB eye={e.toUpperCase()} />}<Lids e={e} r={r.rows} /></div>)}</div>}
      {table(keys(g))}{g === "laser" && calc && <div className="beds">{EYES.map((e) => <Bed key={e} e={e} r={all} />)}</div>}</div>)}
    {rest.length > 0 && <div className="spgroup" data-group="rest">{shown.length > 0 && <h3>Also measured</h3>}{table(rest)}</div>}
    {r.notes.length > 0 && <p className="spnotes">{r.notes.join(" · ")}</p>}
    {differs.length > 0 && <p className="warn" data-testid="special-unlike">{differs.join(" · ")}</p>}
    {words.length > 0 && <p className="muted small" data-testid="special-left">In words only: {words.join(" ")}</p>}
  </section>;
}
