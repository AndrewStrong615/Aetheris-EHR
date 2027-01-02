// Glaucoma and retina on one screen (components/encounter/Glance.tsx; the rows come from backend/app/glance.py). Pure (e2e/glance_unit.mjs).
// Everything lies on ONE time line, the same for both eyes: the numbers, the drops, lasers, injections and scans. It arranges what is on file and judges nothing: no "better", no "worse",
// no "worked". What is drawn is a part; the day that is chosen says everything that is on file for it, in words.
import { arrange, dropName, number, todays, type Drop, type EyeData, type Given, type Point, type Visit } from "./overTime.ts";

export type Box = "optic_nerve" | "visual_fields" | "macula" | "vessels" | "periphery" | "vitreous";
/** `from` = the day a finding was really described, where "exam unchanged" took it over. */
export type Exam = { on: string; visit: string; words: Partial<Record<Box, string>>; from: Partial<Record<Box, string>>; corrected: boolean };
/** `unread` = named that day with a number that could not be taken for certain: it stands in words only. */
type Kind = "cup" | "rnfl" | "md" | "cst";
export type Num = { on: string; value: number; raw: string; test: string | null; source: "note" | "read" | "file"; corrected: boolean };
export type Scan = { on: string; study: string; kind: string; eye: string | null; read: string | null; outdated: boolean; dated: boolean };
export type Eye = EyeData & { exams: Exam[]; scans: Scan[]; cup: Num[]; rnfl: Num[]; md: Num[]; cst: Num[]; unread: { on: string; kind: Kind }[] };
/** `tests` = the words under "Tests", one text for both eyes, never drawn. `fixes` = what was written after a visit was signed. */
export type Glance = { OD: Eye; OS: Eye; today: string; tests: { on: string; visit: string; text: string; corrected: boolean }[]; fixes: { on: string; visit: string; text: string }[] };
export type View = "glaucoma" | "retina";
export const EYES = ["OD", "OS"] as const;
export type Side = (typeof EYES)[number];

const day = (d: string) => Date.UTC(+d.slice(0, 4), +d.slice(5, 7) - 1, +d.slice(8, 10)) / 864e5;
const both = <T,>(f: (e: Side) => T): Record<Side, T> => ({ OD: f("OD"), OS: f("OS") });
const INTO = /intravitreal/i;

/** Which of the two stories this chart has. It only chooses what is shown: a code, the words of a problem without one, a target pressure, or an injection into the eye. */
export function views(chart: { problems?: any[]; treatments?: any[]; pressure?: any }): View[] {
  const on = (chart.problems ?? []).filter((p) => !p.status || p.status === "active"), has = (code: RegExp, words: RegExp) => on.some((p) => (p.code ? code.test(p.code) : words.test(p.description ?? "")));
  const given = (chart.treatments ?? []).some((t) => !t.removed_at && INTO.test(t.name));
  const g = has(/^(H40|H42|Q15\.0)/i, /glaucoma|ocular hypertension/i) || EYES.some((e) => chart.pressure?.[e]?.target);
  const r = given || has(/^(H3[3-6]|E(0[89]|1[013])\.3[1-7])/i, /macula|retin|drusen|\bamd\b|\bdme\b/i);
  return [...(g ? ["glaucoma" as const] : []), ...(r ? ["retina" as const] : [])];
}

// ---------- what can be drawn ----------

export type Dot = Point & { test?: string | null };
export type Plot = { key: string; name: string; unit: string; tall: number; grid: { y: number; t: string }[]; eye: Record<Side, { dots: Dot[]; lines: string[]; steps: { x: number; to: number; y: number; mmhg: number; on: string }[]; note: string; empty: string }> };
export type Mark = { x: number; on: string; say: string };
export type Lane = { key: string; name: string; kind: "bar" | "once" | "scan" | "word"; eye: Record<Side, { bars: { x: number; to: number; open: boolean; kind: string; say: string }[]; marks: Mark[]; gaps: { x: number; weeks: number; room: number }[]; words: { x: number; t: string; on: string }[] }> };
export type Row = { key: string; name: string; eye: Record<Side, Part[]> };
export type Part = { text: string; href?: string; small?: string };
export type Screen = { plots: Plot[]; lanes: Lane[]; days: { on: string; x: number }[]; years: { y: number; x: number }[]; out: string[]; corrected: boolean };

const star = (c: boolean) => (c ? "*" : "");
const nums = (e: Eye, k: "cup" | "rnfl" | "md" | "cst") => e[k];
/** Days on which something of this story happened in either eye. The days of today's visit are among them (`now`). */
function dates(e: Eye, view: View, now: Visit | null): string[] {
  const boxes: Box[] = view === "glaucoma" ? ["optic_nerve", "visual_fields"] : ["macula", "vessels", "periphery", "vitreous"];
  return [...e.visits.map((v) => v.on), ...(now ? [now.on] : []), ...e.exams.filter((x) => boxes.some((b) => x.words[b])).map((x) => x.on), ...e.given.map((g) => g.on), ...e.scans.map((s) => s.on), ...(view === "glaucoma" ? [...e.cup, ...e.rnfl, ...e.md] : e.cst).map((n) => n.on), ...e.unread.filter((u) => (u.kind === "cst") === (view === "retina")).map((u) => u.on),
    ...(view === "glaucoma" ? [...e.drops.flatMap((d) => d.lines.flatMap((l) => [l.since, ...(l.until ? [l.until] : [])])), ...e.targets.map((t) => t.on)] : [])];
}

/** One small curve, the same scale for both eyes. Field tests of different patterns (24-2, 10-2) are different measurements: never joined by a line. */
function curve(data: Glance, k: "rnfl" | "md" | "cst", X: (d: string) => number, tall: number, name: string, unit: string, low0: number, high0: number, step: number, wide: number): Plot | null {
  const all = EYES.flatMap((e) => nums(data[e], k)); if (!all.length) return null;
  const low = Math.min(low0, Math.floor((Math.min(...all.map((n) => n.value)) - step * 0.1) / step) * step), high = Math.max(high0, Math.ceil((Math.max(...all.map((n) => n.value)) + step * 0.1) / step) * step), Y = (v: number) => (high - v) / (high - low);
  const every = (high - low) / step > 4 ? 2 : 1, grid = Array.from({ length: Math.round((high - low) / step) + 1 }, (_, i) => low + i * step).filter((_, i) => i % every === 0).map((g) => ({ y: Y(g), t: String(g).replace("-", "−") }));
  return { key: k, name, unit, tall, grid, eye: both((e) => {
    const dots: Dot[] = nums(data[e], k).map((n) => ({ x: X(n.on), y: Y(n.value), v: n.raw.replace("-", "−") + star(n.corrected), on: n.on, corrected: n.corrected, now: false, label: null, test: n.test }));
    label(dots, tall, wide);
    return { dots, lines: [...new Set(dots.map((d) => d.test))].map((t) => path(dots.filter((d) => d.test === t))).filter(Boolean), steps: [], note: "", empty: data[e].unread.some((u) => u.kind === k) ? "in words only" : "not on file" };
  }) };
}
const path = (p: { x: number; y: number }[]) => (p.length > 1 ? p.map((d) => `${d.x * 100},${d.y * 100}`).join(" ") : "");
/** Only the numbers that matter are written on a curve: the newest, the highest, the lowest and the first. Every other one is a press away. */
function label(dots: Point[], tall: number, wide: number) {
  if (!dots.length) return;
  const at = (sign: number) => dots.reduce((b, d, i) => (sign * (dots[b].y - d.y) >= 0 && sign * (dots[b].y - d.y) > 1e-9 ? i : b), dots.length - 1);
  number(dots, { wide, high: tall, head: true, only: [dots.length - 1, at(1), at(-1), 0] });      // `head`: the page keeps room above the drawing
}

/** A lane is named shortly, "Vabysmo" or "SLT"; the chosen day below says the whole name. Two lanes never get the same short name (`screen`). */
const short = (g: { drug: string | null; name: string }) => g.drug ?? g.name, brand = (name: string) => name.match(/^.+ \(([A-Z][A-Za-z]+(?: HD)?)\)$/)?.[1] ?? name;
/** `wide` = how many pixels one eye's drawing has: it decides which numbers find a place, never what is drawn. */
export function screen(data: Glance, view: View, now: Record<Side, Visit | null>, wide = 300): Screen {
  const also = [...EYES.flatMap((e) => dates(data[e], view, now[e])), ...data.tests.map((t) => t.on)], m = view === "glaucoma" ? ("iop" as const) : ("va" as const), side = (e: Side) => (e === "OD" ? "OS" : "OD");
  const a = both((e) => arrange(data[e], m, now[e], data.today, { data: data[side(e)], now: now[side(e)] }, undefined, also)), X = a.OD.X, MAIN = view === "glaucoma" ? 124 : 116;
  const main: Plot = { key: m, name: m === "iop" ? "Pressure" : "Vision", unit: m === "iop" ? "mmHg" : "", tall: MAIN, grid: a.OD.grid, eye: both((e) => {
    const dots = a[e].points.map((p) => ({ ...p, label: null as Point["label"] })); label(dots, MAIN, wide);
    return { dots, lines: [path(dots)].filter(Boolean), steps: a[e].steps.map((t) => ({ x: t.x, to: t.to, y: t.y!, mmhg: t.mmhg!, on: t.on })), note: m === "va" ? (a[e].kind === "va_cc" ? "with correction" : "without correction") : "", empty: a[e].out.length ? "in words only" : "not on file" };
  }) };
  const plots = [main, ...(view === "glaucoma" ? [curve(data, "md", X, 66, "Field loss, MD", "dB", -6, 0, 3, wide), curve(data, "rnfl", X, 56, "Nerve fiber layer", "µm", 60, 100, 20, wide)] : [curve(data, "cst", X, 92, "Macular thickness", "µm", 200, 400, 100, wide)])].filter((p): p is Plot => !!p);

  const lanes: Lane[] = [], empty = () => ({ bars: [], marks: [], gaps: [], words: [] }), lane = (key: string, name: string, kind: Lane["kind"]) => { const got = lanes.find((l) => l.key === key); if (got) return got; const l: Lane = { key, name, kind, eye: { OD: empty(), OS: empty() } }; lanes.push(l); return l; };
  if (view === "glaucoma") {
    for (const e of EYES) { let was = ""; nums(data[e], "cup").forEach((n, i, l) => { if (n.raw === was && i < l.length - 1) return; was = n.raw; lane("cup", "Cup", "word").eye[e].words.push({ x: X(n.on), t: n.raw + star(n.corrected), on: n.on }); }); }
    const drops = EYES.flatMap((e) => data[e].drops.map((d) => ({ e, d }))).sort((p, q) => p.d.since.localeCompare(q.d.since) || p.d.name.localeCompare(q.d.name));
    for (const { e, d } of drops) lane(`drop:${dropName(d).toLowerCase()}`, dropName(d), "bar").eye[e].bars.push({ x: Math.max(0, X(d.since)), to: d.until ? X(d.until) : 1, open: !d.known, kind: d.kind, say: `${dropName(d)}, ${d.known ? "on the list since" : "brought from the old system on"} ${d.since}${d.until ? ` until ${d.until}` : ""}` });
  }
  const given = EYES.flatMap((e) => data[e].given.map((g) => ({ e, g })))
    .sort((p, q) => (INTO.test(p.g.name) ? 1 : 0) - (INTO.test(q.g.name) ? 1 : 0) || p.g.on.localeCompare(q.g.on)), names = new Map(given.map(({ g }) => [short(g), brand(short(g))])), lone = (n: string) => [...names.values()].filter((v) => v === names.get(n)).length === 1;
  for (const { e, g } of given) {
    const l = lane(`given:${short(g).toLowerCase()}:${g.no_eye}`, (lone(short(g)) ? names.get(short(g))! : short(g)) + (g.no_eye ? ", eye not recorded" : ""), "once").eye[e], x = X(g.on);
    l.marks.push({ x, on: g.on, say: what(g) });
    if (g.days) { const from = X(back(g.on, g.days)); l.gaps.push({ x: (from + x) / 2, weeks: Math.round(g.days / 7), room: x - from }); }
  }
  for (const e of EYES) for (const s of data[e].scans) lane("scans", "Scans", "scan").eye[e].marks.push({ x: X(s.on), on: s.on, say: scanName(s) });

  const days = [...new Set(also)].sort().map((on) => ({ on, x: X(on) })), corrected = EYES.some((e) => data[e].visits.some((v) => v.corrected) || data[e].exams.some((x) => x.corrected));
  return { plots, lanes, days, years: a.OD.years.filter((y, i, l) => (l.length - 1 - i) % Math.ceil(36 / Math.max(1, l.length > 1 ? (l[1].x - l[0].x) * wide : 36)) === 0), out: EYES.flatMap((e) => [...a[e].out.map((o) => ({ on: o.on, t: o.v })), ...data[e].unread.filter((u) => (u.kind === "cst") === (view === "retina")).map((u) => ({ on: u.on, t: NAME[u.kind] }))].map((o) => ({ on: o.on, t: `${o.t}, ${e === "OD" ? "right" : "left"} eye, ${o.on}` }))).sort((p, q) => p.on.localeCompare(q.on)).map((o) => o.t), corrected };
}
const back = (on: string, n: number) => new Date((day(on) - n) * 864e5).toISOString().slice(0, 10);
const what = (g: Given) => `${g.name}${g.drug ? `: ${g.drug}` : ""}${g.no_eye ? ", eye not recorded" : ""}`;
const NAME: Record<Kind, string> = { cup: "cup", rnfl: "nerve fiber layer", md: "field loss", cst: "macular thickness" };
const KIND: Record<string, string> = { oct_macula: "OCT macula", oct_nerve: "OCT optic nerve", fundus_photo: "Fundus photo", visual_field: "Visual field", outside_report: "Outside report" };
const scanName = (s: Scan) => `${KIND[s.kind] ?? s.kind.replace(/_/g, " ")}${s.eye ? "" : ", eye not recorded"}`;

// ---------- the chosen day, in words ----------

/** Everything on file for one day, row by row, for each eye. A row stands there on every day once one day has it, so nothing jumps while somebody goes through the days. */
export function dayRows(data: Glance, view: View, on: string, now: Record<Side, Visit | null>, dates: (d: string) => string): Row[] {
  const g = view === "glaucoma", of = (e: Side) => data[e].visits.filter((v) => v.on === on), many = (x: (string | false | null | undefined)[]): Part[] => [...new Set(x.filter((t): t is string => !!t))].map((text) => ({ text }));
  const vals = (e: Side, k: "iop" | "va"): Part[] => {
    const say = (v: Visit) => (k === "iop" ? [v.iop && v.iop + star(v.corrected)] : [v.va_cc && `${v.va_cc}${star(v.corrected)} with correction`, v.va_sc && `${v.va_sc}${star(v.corrected)} without correction`]).filter((t): t is string => !!t);
    const n = now[e], today = n?.on === on ? say(n).map((text) => ({ text, small: `not signed yet${n.intake && (k === "iop" ? n.intake.iop : n.intake.va_cc || n.intake.va_sc) ? ", the technician wrote another number" : ""}` })) : [];
    return [...many(of(e).flatMap(say)), ...today];
  };
  const target = (e: Side): Part[] => { const t = data[e].targets.filter((x) => x.on <= on).at(-1); return t?.mmhg ? [{ text: `target ${t.mmhg}`, small: t.on === on ? "set that day" : undefined }] : t && t.on === on ? [{ text: "target taken away" }] : []; };
  const box = (e: Side, b: Box): Part[] => data[e].exams.filter((x) => x.on === on && x.words[b]).map((x) => ({ text: x.words[b]! + star(x.corrected), small: x.from[b] ? `unchanged, described on ${dates(x.from[b]!)}` : undefined }));
  // a number that stands in the machine's own file or in the read of a scan: the exam's words do not hold it
  const other = (e: Side, k: "md" | "cst" | "rnfl", name: string, unit: string): Part[] => nums(data[e], k).filter((n) => n.on === on && n.source !== "note").map((n) => ({ text: `${n.test ? `${n.test} ` : ""}${name} ${n.raw.replace("-", "−")} ${unit}`, small: n.source === "file" ? "from the machine's file" : "from the read of the scan" }));
  // every line of the list that began, changed or was taken off that day is said, also inside one unbroken bar
  const list = (e: Side): Part[] => data[e].drops.filter((d) => d.since <= on && (!d.until || on <= d.until)).map((d: Drop) => {
    const put = d.lines.filter((l) => l.since === on), off = d.lines.filter((l) => l.until === on), sigs = new Set(d.lines.filter((l) => l.since < on && (!l.until || l.until >= on)).map((l) => (l.sig ?? "").toLowerCase())), why = [...new Set(off.map((l) => l.why).filter(Boolean))].join("; ");
    const began = put.length ? [!put[0].known ? "brought from the old system that day" : d.since === on ? "put on the list that day" : put.some((l) => !sigs.has((l.sig ?? "").toLowerCase())) ? "directions changed that day" : "entered again that day", ...new Set(put.map((l) => l.sig).filter(Boolean))].join(", ") : "";
    const ended = d.until === on ? `taken off that day${d.why || why ? `: ${d.why || why}` : ""}` : off.length && !put.length ? `one of its lines was taken off that day${why ? `: ${why}` : ""}` : off.length && why ? `the line before: ${why}` : "";
    return { text: dropName(d), small: [began, ended].filter(Boolean).join("; ") || undefined }; });
  const done = (e: Side): Part[] => data[e].given.filter((t) => t.on === on).map((t) => ({ text: what(t), small: t.days ? `${t.days} days after the one before` : undefined }));
  const scans = (e: Side): Part[] => data[e].scans.filter((s) => s.on === on).map((s) => ({ text: scanName(s), href: s.study ? `/imaging?id=${s.study}` : undefined, small: [!s.dated && "no date of its own", s.outdated ? "read out of date" : s.read ?? "not read"].filter(Boolean).join(", ") }));
  const rows: [string, string, (e: Side) => Part[]][] = g
    ? [["iop", "Pressure", (e) => { const p = vals(e, "iop"); return p.length || data[e].targets.some((t) => t.on === on) ? [...p, ...target(e)] : []; }], ["nerve", "Optic nerve", (e) => [...box(e, "optic_nerve"), ...other(e, "rnfl", "average RNFL", "µm")]], ["field", "Visual field", (e) => [...box(e, "visual_fields"), ...other(e, "md", "MD", "dB")]],
      ["drops", "Pressure drops, steroids", list], ["done", "Done that day", done], ["scans", "Scans", scans], ["va", "Vision", (e) => vals(e, "va")]]
    : [["va", "Vision", (e) => vals(e, "va")], ["macula", "Macula", (e) => [...box(e, "macula"), ...other(e, "cst", "thickness", "µm")]], ["vessels", "Vessels", (e) => box(e, "vessels")], ["periphery", "Periphery", (e) => box(e, "periphery")], ["vitreous", "Vitreous", (e) => box(e, "vitreous")],
      ["done", "Done that day", done], ["scans", "Scans", scans], ["iop", "Pressure", (e) => vals(e, "iop")]];
  const ever: Record<string, (e: Eye) => boolean> = { iop: (e) => e.visits.some((v) => v.iop), va: (e) => e.visits.some((v) => v.va_cc || v.va_sc), nerve: (e) => e.exams.some((x) => x.words.optic_nerve) || e.rnfl.length > 0, field: (e) => e.exams.some((x) => x.words.visual_fields) || e.md.length > 0,
    drops: (e) => e.drops.length > 0, done: (e) => e.given.length > 0, scans: (e) => e.scans.length > 0, macula: (e) => e.exams.some((x) => x.words.macula) || e.cst.length > 0, vessels: (e) => e.exams.some((x) => x.words.vessels), periphery: (e) => e.exams.some((x) => x.words.periphery), vitreous: (e) => e.exams.some((x) => x.words.vitreous) };
  return rows.map(([key, name, f]) => ({ key, name, eye: both(f) })).filter((r) => EYES.some((e) => r.eye[e].length || ever[r.key](data[e])));
}
const OTHER: Record<View, [Box, string][]> = { glaucoma: [["macula", "macula"], ["vessels", "vessels"], ["periphery", "periphery"], ["vitreous", "vitreous"]], retina: [["optic_nerve", "optic nerve"], ["visual_fields", "visual field"]] };
/** What belongs to both eyes of that day, and what its note holds beside the story on the screen: named, so that nobody takes the rows for everything. */
export function dayMore(data: Glance, view: View, on: string) {
  const beside = OTHER[view].filter(([b]) => EYES.some((e) => data[e].exams.some((x) => x.on === on && x.words[b]))).map(([, n]) => n);
  return { tests: data.tests.filter((t) => t.on === on).map((t) => t.text + star(t.corrected)), fixes: data.fixes.filter((f) => f.on === on).map((f) => f.text), beside };
}
/** The signed visit of a day, to open it: none when the day had two. */
export const visitOf = (data: Glance, on: string): string | null => { const ids = new Set(EYES.flatMap((e) => [...data[e].visits, ...data[e].exams, ...data.tests].filter((v) => v.on === on).map((v) => v.visit))); return ids.size === 1 ? [...ids][0] : null; };
/** Worth a place on the chart: one measurement is on the page already. */
export const worthIt = (s: Screen) => s.days.length > 1 && (s.plots.some((p) => EYES.some((e) => p.eye[e].dots.length > 1)) || s.lanes.length > 0);
export const nearest = (days: { x: number }[], x: number) => days.reduce((b, d, i) => (Math.abs(d.x - x) <= Math.abs(days[b].x - x) ? i : b), 0);
export const nowOf = (enc: any, noted: Record<string, unknown> | null): Record<Side, Visit | null> => both((e) => (enc && ["queued", "in-progress"].includes(enc.status) ? todays(enc.findings, noted, e, String(enc.date_of_service).slice(0, 10), enc.encounter_id) : null));
