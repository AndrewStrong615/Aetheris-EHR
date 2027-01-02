"use client";
// A picture of an eye over the whole screen: press any picture on the chart, the visit or the viewer. Zoom (wheel, two fingers, double tap), move, an earlier picture beside it that moves along,
// and lines that say how long they are, only when the file of the picture states its size (lib/encounter/measure.ts). Whose picture, which eye and which day stand on it all the time.
// Nothing is interpreted, and nothing is stored: lines are gone when it is closed; what the physician wants to keep goes into their own read with one press, as words of theirs.
import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, errText } from "@/lib/api";
import { bar, comparable, dotOf, drawn, follow, hold, length, type Line, onPicture, placeAt, type Pt, scaleOf, sentence, type Size, told, type View, WHOLE, zoomAt } from "@/lib/encounter/measure";
import { EyeTag, KINDS, studyDate, studyKey, useLinks, usePicture, Warnings } from "@/components/Imaging";
import { TryAgain } from "@/components/TryAgain";
import "./picture.css";

type Show = (iid: string, beside?: string) => void;
/** Measured words into a read box; old = what this view wrote there before. false = they do not fit, and nothing was written. */
export type Write = (words: string, old: string) => boolean;
/** show: opens the picture. boxes: the read boxes on the page, by study: where measured words may go. */
const Here = createContext<{ show: Show; boxes: React.RefObject<Map<string, Write>> } | null>(null);
/** null: on this screen a picture cannot be opened large (the signing window, the page for the patient). */
export const usePictures = () => useContext(Here);

/** Around everything whose pictures may be opened. studies: every study of the patient, when the page has them; else they are fetched when a picture is opened. encounterId: only on the page of a visit, where "this visit" and "prior" mean something. */
export function Pictures({ patient, studies, encounterId, children }: { patient: any; studies?: any[]; encounterId?: string; children: React.ReactNode }) {
  const [at, setAt] = useState<{ iid: string; beside?: string } | null>(null);
  const [got, setGot] = useState<any[] | null>(null), [lost, setLost] = useState("");
  const boxes = useRef(new Map<string, Write>()), pid = patient?.patient_id;
  const load = () => api(`/patients/${pid}/imaging`).then((x) => { if (x.patient?.patient_id === pid) { setGot(x.studies); setLost(""); } }).catch((x) => setLost(errText(x)));
  const show: Show = (iid, beside) => { setAt({ iid, beside }); if (!studies) void load(); };
  return <Here.Provider value={{ show, boxes }}>{children}{at && patient && <PictureView key={at.iid} {...at} patient={patient} studies={studies ?? got} lost={studies ? "" : lost} again={load} encounterId={encounterId} boxes={boxes.current} onClose={() => setAt(null)} />}</Here.Provider>;
}

type Shot = { i: any; s: any };
const dated = (s: any) => !!(s.study_at || s.study_local);
const day = (s: any) => s.study_at ? new Date(s.study_at).toLocaleDateString([], { year: "numeric", month: "short", day: "numeric" }) : s.study_local ? String(s.study_local).slice(0, 10) : "day not recorded";
/** The day as 2026-10-28, "" when nobody knows it. */
const onDay = (s: any) => s.study_at ? new Date(s.study_at).toLocaleDateString("en-CA") : String(s.study_local ?? s.date_of_service ?? "").slice(0, 10);
/** Oldest first. One without a day stands in front: it must never look like the newer one. */
const older = (a: Shot, b: Shot) => +dated(a.s) - +dated(b.s) || +new Date(studyKey(a.s)) - +new Date(studyKey(b.s));
const Eye: Record<string, string> = { OD: "right eye", OS: "left eye", OU: "both eyes" };

function PictureView({ iid, beside, patient, studies, lost, again, encounterId, boxes, onClose }: { iid: string; beside?: string; patient: any; studies: any[] | null; lost: string; again: () => unknown; encounterId?: string; boxes: Map<string, Write>; onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [other, setOther] = useState(beside ?? ""), [measuring, setMeasuring] = useState(false), [apart, setApart] = useState(false);
  const [lines, setLines] = useState<Record<string, Line[]>>({}), [order, setOrder] = useState<string[]>([]), [last, setLast] = useState("");      // order = the picture of each line, as they were drawn
  const [drawnFor, setDrawnFor] = useState<Record<string, number>>({});                          // the set of pictures of the scan when a line was last drawn on one of them
  const [wrote, setWrote] = useState<Record<string, string>>({}), [full, setFull] = useState(false);      // what stands in the read already, by picture
  const [sizes, setSizes] = useState<Record<string, Size>>({});
  const [views, setViews] = useState<Record<string, View>>({});
  const links = useLinks();
  const all: Shot[] = (studies ?? []).flatMap((s) => s.instances.filter((i: any) => ["stored", "replaced"].includes(i.status) && i.format !== "pdf").map((i: any) => ({ i, s })));
  const find = (id: string) => all.find((x) => x.i.instance_id === id), main = find(iid), second = other ? find(other) : undefined;
  const close = useRef(onClose); close.current = onClose;
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null, root = document.documentElement, was = root.style.overflow;
    root.style.overflow = "hidden"; ref.current?.focus();
    // a button that goes away with its own press leaves the focus on the page behind: the keys still belong to the picture
    const on = (e: KeyboardEvent) => { if (e.key === "Escape" && !ref.current?.contains(e.target as Node)) { e.preventDefault(); e.stopPropagation(); close.current(); } };
    document.addEventListener("keydown", on, true);
    return () => { root.style.overflow = was; document.removeEventListener("keydown", on, true); prev?.focus?.(); };
  }, []);

  // the older one on the left, as everywhere
  const shots = [main, second].filter((x): x is Shot => !!x).sort(older);
  const view = (id: string) => views[id] ?? WHOLE;
  const move = (id: string, now: View) => setViews((v) => {
    const was = v[id] ?? WHOLE, next = { ...v, [id]: now };
    if (!apart) for (const x of shots) if (x.i.instance_id !== id) next[x.i.instance_id] = follow(was, now, v[x.i.instance_id] ?? WHOLE);
    return next;
  });
  /** A picture that is laid beside it comes as large as the one that stands there, at the same place; each keeps its own if they were moved apart. */
  const lay = (id: string) => { setOther(id); if (id && !apart) setViews((v) => ({ ...v, [id]: v[iid] ?? WHOLE })); };
  const draw = (id: string, l: Line[]) => {
    const more = l.length - (lines[id]?.length ?? 0);
    setLines((x) => ({ ...x, [id]: l })); setLast(id); setFull(false); setDrawnFor((x) => ({ ...x, [id]: find(id)?.s.image_revision }));
    if (more > 0) setOrder((o) => [...o, id]); else if (more < 0) setOrder((o) => { const at = o.lastIndexOf(id); return o.filter((_, n) => n !== at); });
  };
  const drawnOn = shots.filter((x) => lines[x.i.instance_id]?.length);
  // Measured words go into the read of the scan they were measured on: the picture drawn on last, if its scan waits for a read on this page, the picture still counts, and the scan has the pictures it had then.
  const mayWrite = (x?: Shot) => !!x && drawnOn.includes(x) && boxes.has(x.s.study_id) && !!sizes[x.i.instance_id] && x.i.status === "stored" && drawnFor[x.i.instance_id] === x.s.image_revision;
  const on = [last, ...[...order].reverse()].map((id) => shots.find((x) => x.i.instance_id === id)).find(mayWrite), onId = on?.i.instance_id ?? "";
  const words = on ? sentence(lines[onId], on.i, on.s.kind, sizes[onId]) : "", there = wrote[onId] ?? "";
  const write = () => { const ok = boxes.get(on!.s.study_id)!(words, there); setFull(!ok); if (ok) setWrote((w) => ({ ...w, [onId]: words })); ref.current?.focus(); };      // the button goes away: the keys still belong to the picture
  const why = shots.filter((x) => sizes[x.i.instance_id]).map((x) => [x, note(x, sizes[x.i.instance_id])] as const);
  const undo = () => { const id = [...order].reverse().find((x) => shots.some((s) => s.i.instance_id === x)); if (id) draw(id, lines[id].slice(0, -1)); ref.current?.focus(); };

  // which pictures may be laid beside it: the same kind and eye first, newest first
  const rest = all.filter((x) => x !== main && x.i.status === "stored").sort((a, b) => older(b, a));
  const like = (x: Shot) => x.s.kind === main?.s.kind, eye = (x: Shot) => x.i.laterality === main?.i.laterality;
  const groups: [string, Shot[]][] = main ? [["Same kind, same eye", rest.filter((x) => like(x) && eye(x))], ["Same kind, other eye", rest.filter((x) => like(x) && !eye(x))], ["Other pictures, same eye", rest.filter((x) => !like(x) && eye(x))], ["Other pictures, other eye", rest.filter((x) => !like(x) && !eye(x))]] : [];

  // "prior" is said only of a picture from before the visit that is open; away from a visit there is neither
  const visitDay = encounterId && (studies ?? []).find((s) => s.encounter_id === encounterId)?.date_of_service;
  const chip = ({ s }: Shot) => !encounterId ? "" : s.encounter_id === encounterId ? "this visit" : visitDay && onDay(s) && onDay(s) < visitDay ? "prior" : "";

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); return; }
    if (e.key === "Tab" && ref.current) {      // the dialog keeps the focus
      const f = [...ref.current.querySelectorAll<HTMLElement>("button:not([disabled]),select")], n = f.indexOf(document.activeElement as HTMLElement);
      if (e.shiftKey ? n <= 0 : n === f.length - 1) { e.preventDefault(); f[e.shiftKey ? f.length - 1 : 0]?.focus(); }
      return;
    }
    if (!main || (e.target as HTMLElement).tagName === "SELECT" || e.ctrlKey || e.metaKey || e.altKey) return;
    const id = main.i.instance_id, v = view(id), step = 0.12 / v.k;
    const to: View | null = e.key === "+" || e.key === "=" ? { ...v, k: v.k * 1.4 } : e.key === "-" ? { ...v, k: v.k / 1.4 } : e.key === "0" ? WHOLE : e.key === "ArrowLeft" ? { ...v, x: v.x - step } : e.key === "ArrowRight" ? { ...v, x: v.x + step } : e.key === "ArrowUp" ? { ...v, y: v.y - step } : e.key === "ArrowDown" ? { ...v, y: v.y + step } : null;
    const box = ref.current?.querySelector(`[data-pane="${id}"]`)?.getBoundingClientRect(), size = sizes[id];
    if (to && box && size) { e.preventDefault(); move(id, hold(to, size, { w: box.width, h: box.height })); }
  };

  return createPortal(
    <div ref={ref} className="picview calm" role="dialog" aria-modal="true" aria-label={`Picture of ${patient.first_name} ${patient.last_name}`} data-testid="pictures" tabIndex={-1} onKeyDown={onKey}>
      <header>
        <div className="whose"><b>{patient.last_name}, {patient.first_name}</b> <span>DOB {patient.dob}</span></div><span className="mic">Microphone on: what you say is written down</span>
        {main && <div className="tray" role="group" aria-label="What a finger or the mouse does">
          <button aria-pressed={!measuring} onClick={() => setMeasuring(false)}>Move</button><button aria-pressed={measuring} onClick={() => setMeasuring(true)}>Measure</button></div>}
        {main && rest.length > 0 && <select aria-label="Beside it" value={other} onChange={(e) => lay(e.target.value)}>
          <option value="">{other ? "Only this picture" : "Compare with…"}</option>
          {groups.map(([name, xs]) => xs.length > 0 && <optgroup key={name} label={name}>{xs.map(({ i, s }) => <option key={i.instance_id} value={i.instance_id}>{day(s)} · {KINDS[s.kind] ?? s.kind} · {i.laterality}</option>)}</optgroup>)}
        </select>}
        {second && <button className="word" onClick={() => setApart(!apart)} title={apart ? "Both pictures move with one of them" : "Each picture moves by itself, to lay the same place beside the same place"}>{apart ? "Move both together" : "Move each alone"}</button>}
        <button className="shut" onClick={onClose}>Close</button>
      </header>
      {lost && <TryAgain what="The pictures could not be loaded." err={lost} again={again} />}
      {!main && !lost && <p className="wait">{studies ? "This picture is not on the chart any more." : "Loading…"}</p>}
      <div className={"panes" + (shots.length > 1 ? " two" : "")}>
        {shots.map((x) => <Pane key={x.i.instance_id} {...x} chip={chip(x)} links={links} measuring={measuring} view={view(x.i.instance_id)} onView={(v) => move(x.i.instance_id, v)}
          lines={lines[x.i.instance_id] ?? []} onLines={(l) => draw(x.i.instance_id, l)} onSize={(z) => setSizes((s) => ({ ...s, [x.i.instance_id]: z }))} />)}
      </div>
      <footer className={measuring ? "two" : ""}>
        {shots.length > 1 && shots[0].i.laterality !== shots[1].i.laterality && <p className="warn"><b>Two different eyes.</b></p>}
        {shots.length > 1 && shots.some((x) => !dated(x.s)) && <p className="warn">The day of {shots.every((x) => !dated(x.s)) ? "these pictures" : "the left picture"} is not recorded, so which one is older is not known.</p>}
        {other && !second && studies && <p className="warn">The picture beside it is not on the chart any more.</p>}
        {measuring ? <p className="how">{/* the same words before, during and after a line: below the picture nothing may grow while a finger draws on it */}Draw a line, drag an end to correct it. Lines are not stored. {why.map(([x, t]) => (why.length > 1 && why[0][1] !== why[1][1] ? `${day(x.s)}: ${t}` : x === why[0][0] ? t : "")).filter(Boolean).join(" ")}</p>
          : <p className="how">Wheel or two fingers to zoom, double tap for closer and back.{shots.length > 1 ? " Side by side only: nothing is compared or read for you." : ""}</p>}
        <div className="acts">
          {drawnOn.length > 0 && <button className="word" onClick={undo}>Remove last line</button>}
          {full && <span className="warn" role="alert">No room in your read for these words (2000 characters). Nothing was written.</span>}
          {there && <span role="status" title={there}>In your read, not saved yet: “{there}”</span>}
          {words && words !== there && <button className="word" data-testid="write-measure" title={words} onClick={write}>{there ? "Correct it in my read" : "Write it in my read"}{shots.length > 1 && ` (${Eye[on!.i.laterality] ?? "eye not recorded"}, ${day(on!.s)})`}</button>}
        </div>
      </footer>
    </div>, document.body);
}

/** Why the numbers at the lines are what they are. */
function note({ i, s }: Shot, size: Size): string {
  const scale = scaleOf(i, s.kind, size);
  if (scale) return (scale.about ? "Sizes on a photo are for an average eye." : "On an OCT the depth is measured, lengths across are for an average eye.");
  return (comparable(i, s.kind) ? "No size is on file for this photo, so nothing is in millimetres: the first line counts as 1, the next ones are parts of it." : "No size is on file for this picture, so a line has no length here.");
}

function Pane({ i, s, chip, links, measuring, view, onView, lines, onLines, onSize }: Shot & { chip: string; links: ReturnType<typeof useLinks>; measuring: boolean; view: View; onView: (v: View) => void; lines: Line[]; onLines: (l: Line[]) => void; onSize: (s: Size) => void }) {
  const box = useRef<HTMLDivElement>(null), [win, setWin] = useState<Size>({ w: 1, h: 1 }), [size, setSize] = useState<Size | null>(null);
  const p = usePicture(i, links.urls, links.get);
  useLayoutEffect(() => {
    const el = box.current!, look = () => setWin({ w: Math.max(1, el.clientWidth), h: Math.max(1, el.clientHeight) }), o = new ResizeObserver(look);
    look(); o.observe(el); return () => o.disconnect();
  }, []);
  const v = size ? hold(view, size, win) : view;
  // what the events below need, as it is now
  const now = useRef({ v, size, win, lines, measuring, onView, onLines }); now.current = { v, size, win, lines, measuring,
    // two fingers move in the same moment: the second event must go on from the first one's answer, not from what was last drawn
    onView: (x) => { now.current.v = x; onView(x); }, onLines: (x) => { now.current.lines = x; onLines(x); } };
  const fingers = useRef(new Map<number, { x: number; y: number }>()), grip = useRef<{ line: number; end: "a" | "b"; was: Line[]; off: { x: number; y: number } } | null>(null);      // was = the lines before this finger came down; off = how far beside the end it was put
  const at = (e: { clientX: number; clientY: number }) => { const r = box.current!.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
  useEffect(() => {      // the wheel must not move the page behind: React listens passively
    const el = box.current!, on = (e: WheelEvent) => {
      e.preventDefault(); const c = now.current, d = at(e); if (!c.size) return;
      c.onView(zoomAt(c.v, c.size, c.win, c.v.k * Math.exp(-Math.max(-120, Math.min(120, e.deltaY * (e.deltaMode ? 30 : 1))) * (e.ctrlKey ? 0.01 : 0.0025)), d.x, d.y));
    };
    el.addEventListener("wheel", on, { passive: false }); return () => el.removeEventListener("wheel", on);
  }, []);

  const down = (e: React.PointerEvent) => {
    const c = now.current; if (!c.size || e.button > 0) return;
    try { box.current!.setPointerCapture(e.pointerId); } catch { /* the finger is gone already */ }
    const d = at(e); fingers.current.set(e.pointerId, d);
    if (fingers.current.size > 1) { if (grip.current && c.lines !== grip.current.was) c.onLines(grip.current.was); grip.current = null; return; }      // the second finger of a zoom: the first one drew or moved nothing
    if (!c.measuring) return;
    const reach = e.pointerType === "mouse" ? 12 : 26;
    let best = reach, hit: typeof grip.current = null;
    c.lines.forEach((l, n) => (["a", "b"] as const).forEach((end) => { const o = dotOf(c.v, c.size!, c.win, l[end]), far = Math.hypot(o.x - d.x, o.y - d.y); if (far < best) { best = far; hit = { line: n, end, was: c.lines, off: { x: d.x - o.x, y: d.y - o.y } }; } }));
    if (!hit) {
      if (c.lines.length >= 9) return;
      const pt = placeAt(c.v, c.size, c.win, d.x, d.y);
      if (pt.x < 0 || pt.x > 1 || pt.y < 0 || pt.y > 1) return;      // beside the picture
      hit = { line: c.lines.length, end: "b", was: c.lines, off: { x: 0, y: 0 } }; c.onLines([...c.lines, { a: pt, b: pt }]);
    }
    grip.current = hit;
  };
  const moved = (e: React.PointerEvent) => {
    const c = now.current, was = fingers.current.get(e.pointerId); if (!was || !c.size) return;
    const d = at(e), g = grip.current;
    if (fingers.current.size === 2) {
      const o = [...fingers.current].find(([id]) => id !== e.pointerId)![1], before = Math.hypot(was.x - o.x, was.y - o.y), after = Math.hypot(d.x - o.x, d.y - o.y);
      fingers.current.set(e.pointerId, d);
      const mid = { x: (d.x + o.x) / 2, y: (d.y + o.y) / 2 }, all = drawn(c.size, c.win, c.v.k);
      const slid = { ...c.v, x: c.v.x - (d.x - was.x) / 2 / all.w, y: c.v.y - (d.y - was.y) / 2 / all.h };
      c.onView(zoomAt(slid, c.size, c.win, before > 0 ? c.v.k * after / before : c.v.k, mid.x, mid.y)); return;
    }
    fingers.current.set(e.pointerId, d);
    if (g) { const pt = onPicture(placeAt(c.v, c.size, c.win, d.x - g.off.x, d.y - g.off.y)); c.onLines(c.lines.map((l, n) => (n === g.line ? { ...l, [g.end]: pt } : l))); return; }
    if (c.measuring) return;
    const all = drawn(c.size, c.win, c.v.k); c.onView(hold({ ...c.v, x: c.v.x - (d.x - was.x) / all.w, y: c.v.y - (d.y - was.y) / all.h }, c.size, c.win));
  };
  const up = (e: React.PointerEvent) => {
    fingers.current.delete(e.pointerId); const g = grip.current, c = now.current; if (!g) return; grip.current = null;
    const l = c.lines[g.line]; if (!l || !c.size) return;
    const a = dotOf(c.v, c.size, c.win, l.a), b = dotOf(c.v, c.size, c.win, l.b);
    if (Math.hypot(a.x - b.x, a.y - b.y) < 5) c.onLines(c.lines.filter((_, n) => n !== g.line));      // a tap is no line
  };
  const twice = (e: React.MouseEvent) => { const c = now.current, d = at(e); if (c.size && !c.measuring) c.onView(c.v.k > 1.2 ? WHOLE : zoomAt(c.v, c.size, c.win, 3, d.x, d.y)); };

  const scale = size && scaleOf(i, s.kind, size), all = size && drawn(size, win, v.k), said = size ? told(lines, i, s.kind, size) : [];
  const across = scale && all ? bar(all.w / scale.across) : null, downBar = scale && !scale.about && all ? bar(all.h / scale.down) : null;
  return (
    <figure className="pane">
      <figcaption><EyeTag eye={i.laterality} big /> <b>{KINDS[s.kind] ?? s.kind}</b> <span className="when">{studyDate(s)}</span> {chip && <span className={"pill" + (chip === "prior" ? "" : " ok")}>{chip}</span>}<Warnings i={i} />{i.preview_note && p.src && <span className="chip warn">{i.preview_note}</span>}</figcaption>
      <div ref={box} className={"glass" + (measuring ? " cross" : v.k > 1 ? " grab" : "")} data-pane={i.instance_id} onPointerDown={down} onPointerMove={moved} onPointerUp={up} onPointerCancel={up} onDoubleClick={twice}>
        {p.failed ? <p className="wait">{p.why} <button className="link" onPointerDown={(e) => e.stopPropagation()} onClick={p.retry}>Try again</button></p>
          : p.src ? <img key={p.tries} src={p.src} alt={`${KINDS[s.kind] ?? s.kind}, ${i.laterality}`} draggable={false} style={all ? { width: all.w, height: all.h, left: win.w / 2 - v.x * all.w, top: win.h / 2 - v.y * all.h } : { opacity: 0 }}
              onLoad={(e) => { const z = { w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight }; if (z.w && z.h) { setSize(z); onSize(z); } }} onError={p.again} />
            : <p className="wait">{p.none ? `This file has no picture to show${i.preview_note ? `: ${i.preview_note}` : ""}.` : "Loading…"}</p>}
        {size && p.src && !p.failed && <svg width={win.w} height={win.h} aria-hidden="true">
          {lines.map((l, n) => { const a = dotOf(v, size, win, l.a), b = dotOf(v, size, win, l.b); return <g key={n}><Stroke a={a} b={b} />{[a, b].map((o, k) => <g key={k}><circle cx={o.x} cy={o.y} r={6} className="dark" /><circle cx={o.x} cy={o.y} r={5} className="end" /></g>)}</g>; })}
          {across && <g className="bar" transform={`translate(16 ${win.h - 18})`}><Stroke a={{ x: 0, y: 0 }} b={{ x: across.px, y: 0 }} /><text x={8} y={-8}>{"about " + length(across.mm, false).replace(".00", "")}</text>
            {downBar && <><Stroke a={{ x: 0, y: 0 }} b={{ x: 0, y: -downBar.px }} /><text x={8} y={-downBar.px + 4}>{length(downBar.mm, false).replace(".00", "")}</text></>}</g>}
        </svg>}
        {size && lines.map((l, n) => { const a = dotOf(v, size, win, l.a), b = dotOf(v, size, win, l.b), low = a.y > b.y ? a : b; return <span key={n} className="len" data-testid="length" style={{ left: Math.min(Math.max(low.x, 50), win.w - 50), top: Math.min(Math.max(low.y + 12, 4), win.h - 30) }}>{lines.length > 1 && <b>{n + 1}</b>} {said[n] || (lines.length > 1 ? "" : "no size")}</span>; })}
      </div>
      {s.read_status === "current" && s.interpretation && <p className="interp"><span className="lbl-inline">{s.read_after_signing ? "Read after signing" : "Read"}</span> {s.interpretation}</p>}
    </figure>);
}

const Stroke = ({ a, b }: { a: Pt; b: Pt }) => <><line x1={a.x} y1={a.y} x2={b.x} y2={b.y} className="dark" /><line x1={a.x} y1={a.y} x2={b.x} y2={b.y} className="light" /></>;
