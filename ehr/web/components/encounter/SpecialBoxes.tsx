"use client";
// The technician's boxes for a special exam, on the slip only when the visit is about it (the reason, the problem list, a small child) or something stands there already.
// What is typed is kept as plain sentences (findings.special_tests), written and read by lib/encounter/special.ts alone; the boxes are only a way to write them.
import { useEffect, useRef, useState } from "react";
import { boxesOf, calledFor, cell, DIRECTIONS, fits, PLACES, read, ROWS, write, type Boxes, type Call, type Eye, type Place, type Worn } from "@/lib/encounter/special";
import { dateWords } from "@/lib/time";
import { EyeB } from "./Header";
import { SpecialExam, type Before } from "./SpecialExam";
import "./special.css";

const TITLE: Record<Call, string> = { align: "Eye alignment", lids: "Eyelid measurements", cornea: "Cornea measurements", laser: "Before laser vision correction" }, EYES: Eye[] = ["od", "os"];
const KEYS: Record<Call, string[]> = { align: ["fix", "ioo", "soo", "stereo"], lids: ["mrd1", "mrd2", "fissure", "levator", "crease", "lag", "hertel"], cornea: ["k", "kmax", "cct", "cells", "schirmer", "tbut", "osm", "oxford"], laser: ["k", "kmax", "cct", "pupil"] };
const LIKE: Record<string, string> = { fix: "CSM", ioo: "2+", soo: "2+", stereo: "400", lag: "none or 2", k: "44.5 / 46.2" };
const PLAN = ["flap", "ablation", "bed", "zone"];      // the surgeon's numbers: boxes only if they stand there already

/** What is on file opens with its own numbers, not with an empty "with glasses" page. */
const wornOf = (b: Boxes): Worn => (b.grids[""] ? "" : b.grids.cc ? "cc" : b.grids.sc ? "sc" : "");

export function SpecialBoxes({ text, onText, reason, problems, age, before, locked, open, flip }: { text: string; onText: (t: string) => void; reason?: string; problems: any[]; age: number | null; before?: Before[]; locked: boolean; open: string[]; flip: (k: string) => void }) {
  const [b, setB] = useState<Boxes>(() => boxesOf(text)), mine = useRef(text), [worn, setWorn] = useState<Worn>(() => wornOf(boxesOf(text)));
  useEffect(() => { if (text !== mine.current) { mine.current = text; const n = boxesOf(text); setB(n); setWorn((w) => (n.grids[w] ? w : wornOf(n))); } }, [text]);      // loaded, or changed by somebody else: never while typing here
  const put = (n: Boxes) => { setB(n); mine.current = write(n); onText(mine.current); };
  const r = read(text), has = (c: Call) => (c === "align" ? r.grids.length > 0 : false) || [...KEYS[c], ...(c === "laser" ? PLAN : [])].some((k) => r.rows[k]);
  const called = calledFor(reason, problems, age), calls = (["align", "lids", "laser", "cornea"] as Call[]).filter((c, i, all) => called.includes(c) || has(c) && !(c === "cornea" && (called.includes("laser") || PLAN.some((k) => r.rows[k]))) && !(c === "laser" && !PLAN.some((k) => r.rows[k]) && !r.rows.pupil));
  if (!calls.length && !text.trim()) return null;
  const last = (k: string) => { for (const p of before ?? []) { const x = read([p.special_tests, p.test_results].filter(Boolean).join("\n")).rows[k]; if (x) return `Last ${[x.od !== undefined && `right ${x.od}`, x.os !== undefined && `left ${x.os}`].filter(Boolean).join(", ")} · ${dateWords(String(p.date_of_service).slice(0, 10))}${p.amendments?.length ? ", note corrected later" : ""}`; } return ""; };
  const grid = b.grids[worn] ?? {}, place = (p: Place) => <label key={p} className="fld">{PLACES[p]}<input value={grid[p] ?? ""} disabled={locked} placeholder={p === "D" ? "ET 25" : ""} aria-invalid={!fits("cell", grid[p], p) || undefined}
    onChange={(ev) => put({ ...b, grids: { ...b.grids, [worn]: { ...grid, [p]: ev.target.value } } })} onBlur={() => { const v = grid[p]; if (v?.trim() && cell(v, grid, p) !== v) put({ ...b, grids: { ...b.grids, [worn]: { ...grid, [p]: cell(v, grid, p) } } }); }} /></label>;
  const wrong = (c: Call) => c === "align" && Object.values(b.grids).some((g) => (Object.entries(g ?? {}) as [Place, string][]).some(([p, v]) => !fits("cell", v, p))) || KEYS[c].some((k) => EYES.some((e) => !fits(k, b.rows[k]?.[e] ?? "")));
  return <>{calls.map((c) => { const key = "special-" + c, wide = open.includes(key), some = has(c);
    return <div key={c} className="part" data-testid={key}><div className="line"><div className="what"><h3>{TITLE[c]}</h3>{!wide && !some && <span className="muted">Not measured today</span>}</div>
      <div className="steps">{!locked && <button type="button" className="word" aria-expanded={wide} aria-label={`${wide ? "Close" : some ? "Change" : "Write"}: ${TITLE[c].toLowerCase()}`} onClick={() => flip(key)}>{wide ? "Close" : some ? "Change" : "Write"}</button>}</div></div>
      {wide && <div className="spboxes">
        {c === "align" && <><div className="tray" role="group" aria-label="Measured">{([["cc", "With glasses"], ["sc", "Without glasses"], ...(b.grids[""] && (b.grids.cc || b.grids.sc) ? [["", "Not said"]] : [])] as [Worn, string][]).map(([w, name]) => <button key={w} type="button" aria-pressed={worn === w} onClick={() => { const from = b.grids[""]; if (worn === "" && from && !b.grids[w]) { const { "": _, ...rest } = b.grids; put({ ...b, grids: { ...rest, [w]: from } }); } setWorn(w); }}>{name}</button>)}</div>
          <div><p className="src" style={{ margin: "0 0 6px" }}>Prism diopters, as you face the patient. “ET 25” once, then only the number.</p><div className="nine">{DIRECTIONS.map(place)}</div><div className="nine">{(["N", "tiltright", "tiltleft"] as Place[]).map(place)}</div></div></>}
        <div className="sptable">{[...KEYS[c].filter((k) => !(c === "cornea" && calls.includes("laser") && KEYS.laser.includes(k))), ...(c === "laser" ? PLAN.filter((k) => r.rows[k]) : [])].map((k) => { const { name, unit } = ROWS[k], one = k === "stereo", was = last(k);
          const box = (e: Eye) => <input key={e} value={b.rows[k]?.[e] ?? ""} disabled={locked} placeholder={LIKE[k] ?? ""} aria-label={`${name}${one ? "" : e === "od" ? " right eye" : " left eye"}`} aria-invalid={!fits(k, b.rows[k]?.[e] ?? "") || undefined}
            onChange={(ev) => put({ ...b, rows: { ...b.rows, [k]: one ? { od: ev.target.value, os: ev.target.value } : { ...b.rows[k], [e]: ev.target.value } } })} />;
          return <div key={k} style={{ display: "contents" }}><span>{name}{unit && <span className="muted"> {unit}</span>}</span>{one ? <>{box("od")}<span /></> : EYES.map((e) => <label key={e} style={{ display: "flex", alignItems: "center", gap: 7 }}><EyeB eye={e.toUpperCase()} />{box(e)}</label>)}{was && <small className="was">{was}</small>}</div>; })}</div>
        {wrong(c) && <p className="warn" role="status">A marked box is kept just as you wrote it, in words. For the table write {c === "align" ? "“ET 25”, “XT 10”, “RHT 6” or “ortho”" : "only the number"}.</p>}</div>}
    </div>; })}
    {(b.other || r.left.length > 0 && !open.some((k) => k.startsWith("special-"))) && <div className="part"><label className="fld">Other measurements, in words<textarea rows={Math.max(1, b.other.split("\n").length)} value={b.other} disabled={locked} onChange={(ev) => put({ ...b, other: ev.target.value })} /></label></div>}
    {!open.some((k) => k.startsWith("special-")) && text.trim() && <div className="part ws"><SpecialExam always text={text} before={before} /></div>}</>;
}
