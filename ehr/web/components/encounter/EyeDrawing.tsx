"use client";
// The exam as a picture, right where it is read: nobody presses or draws anything. lib/encounter/eyeDrawing.ts decides what may be drawn and where; this file only paints it.
// The numbers stand in the table right behind the words they belong to (`Said`), so the words are on the page once. Correcting the words corrects the picture.
// The colours show what a thing looks like (blood, drusen, a scar); blue, violet and teal (the eyes) and the colours of urgency are not used.
import { useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { EyeB } from "./Header";
import { EXAM } from "@/lib/encounter/model";
import { centre, draw, numbers, point, spanOf, worth, type At, type Drawing, type Eye, type Mark, type View } from "@/lib/encounter/eyeDrawing";

const EYES: [Eye, string][] = [["od", "Right eye"], ["os", "Left eye"]], VIEWS: [View, string][] = [["front", "front"], ["back", "retina"]];
const BLOOD = "#a3262a", INK = "#2b2f36", n1 = (v: number) => Math.round(v * 10) / 10;

export type Drawings = Record<Eye, Drawing> | null;
/** Both eyes, or null when there is nothing worth a picture. */
export function drawings(findings: Record<string, unknown> | null | undefined): Drawings {
  const both = { od: draw(findings, "od"), os: draw(findings, "os") };
  return EYES.some(([e]) => VIEWS.some(([v]) => worth(both[e], v))) ? both : null;
}
const shown = (d: Drawing) => d.marks.filter((m) => worth(d, m.view));
const Num = ({ n }: { n: number }) => <span className="drawn-n" title="Its number in the drawing"><span className="sr">, number </span>{n}</span>;
/** The numbers of a field that is open for writing: they stand beside it. */
export const Numbers = ({ d, field, eye }: { d: Drawings; field: string; eye: string }) => <>{[...new Set(d ? shown(d[eye as Eye]).filter((m) => m.field === field).map((m) => m.n) : [])].map((n) => <Num key={n} n={n} />)}</>;
/** The words of a field, each drawn part with its number right behind it. */
export function Said({ text, d, field, eye }: { text: string; d: Drawings; field: string; eye: string }) {
  const out: ReactNode[] = []; let from = 0;
  const ends = new Map((d ? shown(d[eye as Eye]) : []).filter((m) => m.field === field).map((m) => [m.n, m.to]));
  for (const [n, to] of [...ends].sort((a, b) => a[1] - b[1] || a[0] - b[0])) { out.push(text.slice(from, to), <Num key={`n${n}`} n={n} />); from = Math.max(from, to); }
  return <>{out}{text.slice(from)}</>;
}

// ---- paint
/** A ring, or a piece of one. */
function region(m: Mark, eye: Eye, at: At) {
  if (at.kind !== "part" && at.kind !== "whole") return "";
  const c = point(m.field, eye, 0, 0), ring = (r: number, back?: boolean) => `M${n1(c.x)},${n1(c.y - r)}a${r},${r} 0 1 ${back ? 0 : 1} 0,${2 * r}a${r},${r} 0 1 ${back ? 0 : 1} 0,${-2 * r}Z`;
  if (at.kind === "whole") return ring(at.r1) + (at.r0 ? ring(at.r0, true) : "");
  const P = (a: number, r: number) => { const p = point(m.field, eye, a, r); return `${n1(p.x)},${n1(p.y)}`; }, big = spanOf(at) > 180 ? 1 : 0;
  return at.r0 ? `M${P(at.from, at.r0)}L${P(at.from, at.r1)}A${at.r1},${at.r1} 0 ${big} 1 ${P(at.to, at.r1)}L${P(at.to, at.r0)}A${at.r0},${at.r0} 0 ${big} 0 ${P(at.from, at.r0)}Z` : `M${P(0, 0)}L${P(at.from, at.r1)}A${at.r1},${at.r1} 0 ${big} 1 ${P(at.to, at.r1)}Z`;
}
/** Points spread evenly over a region: a texture, not a count. */
function spread(m: Mark, eye: Eye, step: number) {
  const at = m.at as { from?: number; to?: number; r0: number; r1: number }, from = at.from ?? 0, span = m.at.kind === "part" ? spanOf(m.at) : 360, out: { x: number; y: number; i: number }[] = [];
  for (let r = at.r0 + step * .55, row = 0; r < at.r1 - step * .2; r += step * .85, row++) { const k = Math.max(1, Math.floor((r * span * Math.PI / 180) / step)); for (let i = 0; i < k; i++) out.push({ ...point(m.field, eye, from + span * (i + (row % 2 ? .28 : .6)) / k, r), i: out.length }); }
  return out;
}
const DOTS: Partial<Record<Mark["shape"], [number, number, string, string?]>> = {      // step, size, fill, edge
  dots: [8, 1.3, "#4b6b4f"], spots: [11, 2.5, BLOOD], drusen: [9, 2, "#f7e38c", "#a98b2c"], cotton: [17, 4.5, "#fffdf6", "#b5ab98"], laser: [10, 2.6, "#d9cfc0", "#5a5148"], stones: [13, 4.2, "#fbf1dc", "#a08d70"] };
const TINT: Partial<Record<Mark["shape"], string>> = { red: "#cf4a45", flush: "#b04a72", haze: "#8d9aa6", fluid: "#6f8699", detached: "#71808d", schisis: "#9aa7b1", sheen: "#ffffff", halo: "#ecdcb9", pale: "#fffdf2", scar: "#f4ead0", arcus: "#8a949d", blood: BLOOD, lattice: "#5d4a3a", bump: "#e6cf7a" };
const LINES = new Set(["lattice", "membrane", "fluid", "detached"]);      // drawn with lines as well, so that they differ without colour

function Shape({ m, eye, id }: { m: Mark; eye: Eye; id: string }) {
  const at = m.at, deep = Math.min(1, .45 + m.level * .15);
  if (m.outline) return <path d={region(m, eye, at)} className="edge" />;      // one thing somewhere in this part: where, nobody said
  if (at.kind === "part" || at.kind === "whole") {
    const d = region(m, eye, at), dot = DOTS[m.shape], fill = TINT[m.shape];
    return <g>{fill && <path d={d} fillRule="evenodd" fill={fill} opacity={["red", "flush"].includes(m.shape) ? deep * .6 : m.shape === "lattice" ? .25 : ["sheen", "arcus"].includes(m.shape) ? .7 : .6} />}
      {LINES.has(m.shape) && <path d={d} fillRule="evenodd" fill={`url(#${id}-${m.shape})`} />}
      {dot && spread(m, eye, dot[0]).map((p) => <circle key={p.i} cx={n1(p.x)} cy={n1(p.y)} r={dot[1] * (p.i % 3 ? 1 : .75)} fill={dot[2]} stroke={dot[3]} strokeWidth={dot[3] ? .8 : 0} />)}
      {m.shape === "vessels" && spread(m, eye, 15).map((p) => <path key={p.i} d={`M${n1(p.x - 5)},${n1(p.y + 4)}q3,-6 5,-3t5,-4m-5,4q3,3 5,1`} fill="none" stroke={BLOOD} strokeWidth={1.3} />)}
      {m.shape === "tags" && spread({ ...m, at: { ...at, r0: 22, r1: 31 } } as Mark, eye, 9).map((p) => <circle key={p.i} cx={n1(p.x)} cy={n1(p.y)} r={3.4} fill="#4a3424" />)}
      {m.shape === "notch" && <path d={region(m, eye, { ...at, r0: 8, r1: 15 } as At)} fill="#8a5a2c" opacity={.75} />}
      {m.shape === "spokes" && spread({ ...m, at: { ...at, r0: 9, r1: 22 } } as Mark, eye, 11).filter((p) => p.i % 1 === 0).map((p) => { const a = Math.atan2(p.x, -p.y), q = (r: number, t = 0) => `${n1(r * Math.sin(a + t))},${n1(-r * Math.cos(a + t))}`; return <path key={p.i} d={`M${q(23, -.1)}L${q(8)}L${q(23, .1)}Z`} fill="#f1f0ea" stroke="#8d8a80" strokeWidth={.6} />; })}
      {at.kind === "part" && <path d={d} className="edge" />}</g>;
  }
  const p = at.kind === "spot" ? point(m.field, eye, at.a, at.r) : point(m.field, eye, 0, 0), turn = at.kind === "spot" ? at.a : 0;
  const body = () => { switch (m.shape) {      // upright = at 12 o'clock, the outside of the eye on top
    case "tear": return <path d="M-8,-8 C-9,4 -5,9 0,9 C5,9 9,4 8,-8 L3.5,-8 C4,1 3,4 0,4 C-3,4 -4,1 -3.5,-8 Z" fill="#c8402f" stroke="#5f1410" strokeWidth={1} />;
    case "pit": return <circle r={m.field === "macula" ? 7 : 5} fill="#c8402f" stroke="#5f1410" strokeWidth={1.4} />;
    case "hole": return <path d="M-4.5,3 L0,-5 L4.5,3 Z" fill="#14161a" stroke="#f3efe6" strokeWidth={1} />;
    case "wedge": return <path d="M-13,-17 Q0,-21 13,-17 Q6,0 0,17 Q-6,0 -13,-17 Z" fill="#dd8f88" stroke="#9d4a45" strokeWidth={1} />;
    case "bump": return <ellipse rx={7} ry={4.5} fill="#ead98f" stroke="#a78f3a" strokeWidth={1} />;
    case "scar": return <path d="M-7,-1 Q-5,-7 1,-6 Q8,-5 7,1 Q6,7 -1,6 Q-8,5 -7,-1 Z" fill="#eef0ef" stroke="#59636b" strokeWidth={1.2} />;
    case "defect": return <ellipse rx={8} ry={6} fill="#dff0c9" stroke="#55702f" strokeWidth={1.4} strokeDasharray="1.5 1.5" />;
    case "speck": return <circle r={3} fill="#40291a" stroke="#f0e6da" strokeWidth={1} />;
    case "branch": return <path d="M-8,5 L-2,0 L8,-6 M-2,0 L-5,-7 M2,-3 L5,4" fill="none" stroke="#3d5a2c" strokeWidth={2} strokeLinecap="round" />;
    case "mole": return <ellipse rx={6} ry={4.5} fill="#5b4534" />;
    case "vessels": return <path d="M-7,5 q4,-9 7,-5 t7,-6 m-7,6 q4,5 7,2 m-10,1 q2,6 5,5" fill="none" stroke="#b3202a" strokeWidth={1.6} />;
    case "blood": return <path d="M0,-8 Q4,-1 2.5,6 Q0,8 -2.5,6 Q-4,-1 0,-8 Z" fill={BLOOD} />;
    case "nucleus": return <circle r={15} fill="#c98a2b" opacity={deep} stroke="#8a5a14" strokeWidth={1} />;
    case "plaque": return <path d="M-7,-2 Q-4,-8 2,-6 Q9,-5 7,2 Q5,8 -1,7 Q-8,6 -7,-2 Z" fill="#f4f2ea" stroke="#8d8a80" strokeWidth={1} />;
    case "haze": return <circle r={18} fill="#d4d9dc" opacity={deep * .8} stroke="#7d868d" strokeWidth={1} strokeDasharray="2 2" />;
    case "iol": return <g fill="none" stroke="#dfe7ee" strokeWidth={1.6}><circle r={16} /><path d="M-11,-11.5 Q-4,-24 12,-20 M11,11.5 Q4,24 -12,20" /></g>;
    case "spindle": return <ellipse cy={6} rx={3} ry={17} fill="#6b4a33" opacity={.8} />;
    case "level": case "bloodlevel": return <path d="M-30,32 A44,44 0 0 0 30,32 Z" fill={m.shape === "level" ? "#f3ecc8" : BLOOD} stroke={m.shape === "level" ? "#8f8450" : "#5f1410"} strokeWidth={1} />;
    case "cup": return <ellipse rx={n1(14 * m.cup!)} ry={n1(15 * m.cup!)} fill="#fff8e4" stroke="#b7863e" strokeWidth={1.2} />;
    default: return <circle r={5} fill="none" stroke={INK} strokeWidth={1.4} />; } };
  return <g transform={`translate(${n1(p.x)} ${n1(p.y)}) rotate(${n1(turn)})`}>{body()}</g>;
}
function Front({ id }: { id: string }) {
  return <><circle r={84} fill="#fbfaf7" stroke="#b9b4aa" strokeWidth={1.4} /><circle r={45} fill={`url(#${id}-iris)`} stroke="#6b5b4b" strokeWidth={1.4} /><circle r={24} fill="#1b1d22" /></>;
}
function Back({ eye }: { eye: Eye }) {
  const s = eye === "od" ? 1 : -1;
  return <><circle r={92} fill="#f3b995" stroke="#b47b58" strokeWidth={1.4} /><circle r={24} fill="#e9a67f" /><circle r={3} fill="#c67a55" />
    <g transform={`scale(${s} 1)`} fill="none" stroke="#b9554a" strokeLinecap="round" opacity={.75}><path strokeWidth={2.2} d="M42,-6 C36,-44 -10,-52 -58,-34 M42,6 C36,44 -10,52 -58,34" /><path strokeWidth={1.6} d="M44,-8 C50,-36 60,-48 72,-52 M44,8 C50,36 60,48 72,52 M14,-45 C4,-62 -12,-70 -26,-74 M14,45 C4,62 -12,70 -26,74" /></g>
    <ellipse cx={42 * s} rx={14} ry={15} fill="#f8d9a4" stroke="#b7863e" strokeWidth={1.2} /></>;
}
// flat things first, single spots on top of them
const ORDER = (m: Mark) => (m.shape === "swollen" ? 0 : m.at.kind === "whole" ? 1 : m.at.kind === "part" ? 2 : m.shape === "iol" ? 3 : 4);
function Picture({ d, view, eye, asked }: { d: Drawing; view: View; eye: Eye; asked?: (key: string) => boolean }) {
  const open = (m: Mark) => !!asked?.(`${m.field}_${eye}`);      // a finding with an open question stays where it is, pale and with a question mark: taking it away would move the page under a finger
  const id = "e" + useId().replace(/\W/g, ""), marks = d.marks.filter((m) => m.view === view), nums = numbers(marks, eye, view === "front" ? 97 : 105), side = EYES.find(([e]) => e === eye)![1];
  return <svg viewBox="-118 -118 236 236" role="img" aria-label={`${side}, ${view === "front" ? "seen from the front" : "retina"}. Drawn: ${[...new Map(marks.map((m) => [m.n, m])).values()].map((m) => `${m.n}, ${m.say}${open(m) ? " (still asked about)" : ""}`).join("; ")}.`} data-testid={`drawing-${eye}-${view}`}>
    <defs><radialGradient id={`${id}-iris`}><stop offset=".5" stopColor="#8d7a63" /><stop offset="1" stopColor="#c2b39c" /></radialGradient>
      <pattern id={`${id}-lattice`} width={6} height={6} patternUnits="userSpaceOnUse" patternTransform="rotate(30)"><path d="M0,0H6M0,0V6" stroke="#4a3424" strokeWidth={1} /></pattern>
      <pattern id={`${id}-membrane`} width={7} height={7} patternUnits="userSpaceOnUse" patternTransform="rotate(20)"><path d="M0,3.5q1.75,-2.5 3.5,0t3.5,0" fill="none" stroke="#f6f7f8" strokeWidth={1.5} /></pattern>
      <pattern id={`${id}-fluid`} width={5} height={5} patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><path d="M0,0V5" stroke="#3d5263" strokeWidth={1.1} /></pattern>
      <pattern id={`${id}-detached`} width={14} height={9} patternUnits="userSpaceOnUse"><path d="M0,4.5q3.5,-4.5 7,0t7,0" fill="none" stroke="#dfe6ec" strokeWidth={1.3} /></pattern></defs>
    {view === "front" ? <Front id={id} /> : <Back eye={eye} />}
    {marks.map((m, i) => ({ m, i })).sort((a, b) => ORDER(a.m) - ORDER(b.m)).map(({ m, i }) => <g key={i} opacity={open(m) ? .4 : 1}>{m.shape === "swollen" ? <circle cx={centre(m.field, eye).x} r={21} fill="#f3c48d" stroke="#a8622c" strokeWidth={1.5} strokeDasharray="1 3" strokeLinecap="round" /> : <Shape m={m} eye={eye} id={id} />}</g>)}
    {nums.map((b, i) => <g key={i}>{["lead under", "lead"].map((c) => <path key={c} className={c} d={`M${n1(b.at.x)},${n1(b.at.y)}L${n1(b.p.x)},${n1(b.p.y)}`} />)}<circle className="badge" cx={n1(b.at.x)} cy={n1(b.at.y)} r={11} /><text className="num" x={n1(b.at.x)} y={n1(b.at.y)} dy=".35em">{b.n}{b.m && open(b.m) && "?"}</text></g>)}
    <text className="side" x={-108} y={113}>{eye === "od" ? "T" : "N"}</text><text className="side" x={108} y={113}>{eye === "od" ? "N" : "T"}</text>
  </svg>;
}
/** What the picture leaves out: fields that say more than is drawn, and a cup size without a picture of that side. */
const left = (d: Drawing) => [...new Set([...d.words, ...d.marks.filter((m) => !worth(d, m.view)).map((m) => m.field)])];
const named = (k: string) => (EXAM.find(([x]) => x === k)?.[1] ?? k.replace(/_/g, " ")).toLowerCase();

/** In the open note: half a word empties the picture until it is typed to its end. The room it once took stays, so that nothing below jumps up and down meanwhile. */
export function SteadyDrawing({ d, asked }: { d: Drawings; asked: (key: string) => boolean }) {
  const ref = useRef<HTMLDivElement>(null), [room, setRoom] = useState({ w: 0, h: 0 });
  useLayoutEffect(() => { const b = ref.current?.getBoundingClientRect(); if (b && (Math.abs(b.width - room.w) > 1 ? d : b.height > room.h + 1)) setRoom({ w: b.width, h: d ? b.height : 0 }); });
  return <div ref={ref} style={room.h ? { minHeight: room.h } : undefined}>{d ? <EyeDrawing d={d} asked={asked} /> : room.h > 0 && <p className="muted small" data-testid="nothing-drawn">Nothing in these words can be drawn.</p>}</div>;
}
/** Right eye on the left, as in the table above it. `corrected`: the visit was corrected after signing, so its words may not be true any more and nothing is drawn. */
export function EyeDrawing({ d, corrected, asked }: { d: Drawings; corrected?: boolean; asked?: (key: string) => boolean }) {
  if (!d) return null;
  if (corrected) return <p className="muted small" data-testid="not-drawn">No drawing: words were added to this visit after signing. Read them with the exam.</p>;
  const part = EYES.some(([e]) => d[e].marks.some((m) => m.at.kind === "part" && worth(d[e], m.view)));
  const dots = EYES.some(([e]) => shown(d[e]).some((m) => DOTS[m.shape] && m.at.kind !== "spot"));
  return <figure className="eyedraw" data-testid="eye-drawing">
    <div className="two">{EYES.map(([e, side]) => { const views = VIEWS.filter(([v]) => worth(d[e], v)); return <div key={e}>
      <div className="cap"><EyeB eye={e.toUpperCase()} /> {side}{!views.length && <span className="muted">: nothing drawn, read the words</span>}</div>
      {views.length > 0 && <div className="pics">{views.map(([v]) => <Picture key={v} d={d[e]} view={v} eye={e} asked={asked} />)}</div>}
      {views.length > 0 && left(d[e]).length > 0 && <p className="muted small" data-testid={`words-only-${e}`}>In words only: {left(d[e]).map(named).join(", ")}</p>}</div>; })}</div>
    <figcaption className="muted small">Drawn from the exam&apos;s words. An empty place does not mean normal.{part && " Dashed: the part that was named, not the exact spot."}{dots && " Dots show where, not how many."} N nasal, T temporal.</figcaption>
  </figure>;
}
