// The arithmetic behind zooming and measuring on a picture (lib/encounter/measure.ts), without a browser: node --experimental-transform-types e2e/measure_unit.mjs
// The rule that matters: no length in millimetres unless the file of the picture states its size. Random pictures are measured against a second count.
import assert from "node:assert/strict";
import { bar, comparable, drawn, dotOf, follow, hold, into, length, mmOf, MOST, placeAt, scaleOf, sentence, told, WHOLE, zoomAt } from "../lib/encounter/measure.ts";

let seed = Number(process.env.SEED ?? Date.now() % 1e6), n = 0; const first = seed;
const rnd = (a = 0, b = 1) => { seed = (seed * 1103515245 + 12345) % 2147483648; return a + (b - a) * seed / 2147483648; };
const near = (a, b, e = 1e-6) => assert.ok(Math.abs(a - b) <= e * Math.max(1, Math.abs(a)), `${a} is not ${b} (SEED=${first})`);
const oct = { format: "dicom", metadata: { Modality: "OPT", Rows: 496, Columns: 1024, PixelSpacingMm: [0.0039, 0.0058651] } }, seen = { w: 1024, h: 496 };
const photo = { format: "dicom", metadata: { Modality: "OP", Rows: 1000, Columns: 1000, PixelSpacingMm: [0.0116, 0.0116], PixelSpacingNominal: true } }, sq = { w: 1000, h: 1000 }, bare = { format: "jpeg", metadata: {} };

// ---- what may be measured at all ----
assert.equal(scaleOf(oct, "oct_macula", seen).about, false); assert.equal(scaleOf(photo, "fundus_photo", sq).about, true);
for (const [what, i, kind, size] of [["no size in the file", { ...oct, metadata: { ...oct.metadata, PixelSpacingMm: undefined } }, "oct_macula", seen], ["a photo file", { ...oct, format: "jpeg" }, "oct_macula", seen], ["a preview of another shape", oct, "oct_macula", { w: 1024, h: 1024 }],
  ["zero", { ...oct, metadata: { ...oct.metadata, PixelSpacingMm: [0, 1] } }, "oct_macula", seen], ["words", { ...oct, metadata: { ...oct.metadata, PixelSpacingMm: ["0.0039", "0.0058"] } }, "oct_macula", seen], ["not a number", { ...oct, metadata: { ...oct.metadata, PixelSpacingMm: [NaN, 0.01] } }, "oct_macula", seen],
  ["rows unknown", { ...oct, metadata: { ...oct.metadata, Rows: undefined } }, "oct_macula", seen], ["the average eye on the front of the eye", photo, "front_photo", sq], ["the average eye on a map", photo, "topography", sq], ["an ultrasound", { ...oct, metadata: { ...oct.metadata, Modality: "US" } }, "ultrasound", seen],
  ["a visual field", { format: "dicom", metadata: { Modality: "OPV", Rows: 860, Columns: 1500 } }, "visual_field", { w: 1500, h: 860 }], ["nothing", undefined, "oct_macula", seen], ["not loaded", oct, "oct_macula", { w: 0, h: 0 }]])
  { assert.equal(scaleOf(i, kind, size), null, what); assert.ok(told([{ a: { x: 0, y: 0 }, b: { x: 1, y: 1 } }], i, kind, size).every((t) => !/[mµ]m/.test(t)), what); n++; }

// ---- lengths: a thickness is counted with the pixels down, a width with the pixels across ----
const line = (x1, y1, x2, y2) => ({ a: { x: x1, y: y1 }, b: { x: x2, y: y2 } });
assert.deepEqual(told([line(0.5, 0.2, 0.5, 0.2 + 100 / 496)], oct, "oct_macula", seen), ["390 µm"]); assert.deepEqual(told([line(0.1, 0.5, 0.1 + 300 / 1024, 0.5)], oct, "oct_macula", seen), ["about 1.8 mm"]);      // across: an average eye
assert.deepEqual(told([line(0.5, 0.2, 0.51, 0.4)], oct, "oct_macula", seen), ["392 µm"]); assert.match(told([line(0.5, 0.2, 0.55, 0.4)], oct, "oct_macula", seen)[0], /^about 0\.5 mm$/);      // nearly straight down is a depth, a slanting line is not
assert.equal(comparable({ format: "dicom", metadata: { Modality: "OP", PixelsNotSquare: true } }, "fundus_photo"), false);      // a pixel longer than high: nothing is compared
assert.deepEqual(told([line(0.4, 0.3, 0.4, 0.45), line(0.4, 0.3, 0.4, 0.39)], photo, "fundus_photo", sq), ["about 1.7 mm", "about 1.0 mm (0.60 of line 1)"]);
assert.deepEqual(told([line(0.4, 0.3, 0.4, 0.45)], bare, "fundus_photo", sq), [""]); assert.deepEqual(told([line(0.4, 0.3, 0.4, 0.45), line(0.4, 0.3, 0.4, 0.39)], bare, "fundus_photo", sq), ["counts as 1", "0.60 of line 1"]);
for (const kind of ["oct_macula", "oct_nerve", "visual_field", "topography", "ultrasound", "outside_report"]) assert.deepEqual(told([line(0, 0, 1, 0), line(0, 0, 0, 1)], bare, kind, sq), ["", ""]);      // its pixels may be longer than high: no comparison either
assert.equal(sentence([line(0.5, 0.2, 0.5, 0.2 + 100 / 496)], oct, "oct_macula", seen), "Measured by hand on the picture: 390 µm."); assert.equal(sentence([line(0, 0, 1, 1)], bare, "fundus_photo", sq), ""); assert.equal(sentence([], oct, "oct_macula", seen), "");
assert.equal(sentence([line(0.4, 0.3, 0.4, 0.45), line(0.4, 0.3, 0.4, 0.39)], bare, "fundus_photo", sq), "Measured by hand on the picture, no size on file: line 2 is 0.60 of line 1."); assert.equal(length(0.9996, false), "1.00 mm"); assert.ok(comparable(bare, "front_photo") && !comparable(oct, "fundus_photo"));
assert.deepEqual(told([line(0.5, 0.5, 0.5, 0.5), line(0, 0, 1, 0)], bare, "fundus_photo", sq), ["", ""]);      // a first line without a length is no measure

// the eye stands in the words; written again they take the place of what this view wrote, and half a number is never written
assert.equal(sentence([line(0.5, 0.2, 0.5, 0.2 + 100 / 496)], { ...oct, laterality: "OS" }, "oct_macula", seen), "Measured by hand on the picture, left eye: 390 µm.");
assert.equal(into("CMT stable.", "M 1."), "CMT stable. M 1."); assert.equal(into("", "M 1."), "M 1."); assert.equal(into("A. M 1. B.", "M $& 2.", "M 1."), "A. M $& 2. B."); assert.equal(into("A. M 1, typed on.", "M 2.", "M 1."), "A. M 1, typed on. M 2.");
assert.equal(into("x".repeat(1990), "Measured: 390 µm."), null); assert.equal(into("x".repeat(1993), "12345"), "x".repeat(1993) + ". 12345");

// ---- random pictures, windows, zooms and previews: the same place, the same length ----
for (let t = 0; t < 4000; t++) {
  const cols = Math.round(rnd(200, 4000)), rows = Math.round(rnd(200, 4000)), down = rnd(0.002, 0.02), across = rnd(0.002, 0.02), small = Math.min(1, 2048 / Math.max(cols, rows)), size = { w: Math.max(200, Math.round(cols * small)), h: Math.max(200, Math.round(rows * small)) };
  const i = { format: "dicom", metadata: { Modality: "OPT", Rows: rows, Columns: cols, PixelSpacingMm: [down, across] } }, s = scaleOf(i, "oct_macula", size), box = { w: rnd(200, 2000), h: rnd(200, 1200) };
  if (Math.abs(size.w / size.h / (cols / rows) - 1) > 0.01) { assert.equal(s, null); continue; }
  const a = { c: rnd(0, cols), r: rnd(0, rows) }, b = { c: rnd(0, cols), r: rnd(0, rows) }, truth = Math.hypot((a.c - b.c) * across, (a.r - b.r) * down);
  let v = WHOLE; for (let k = 0; k < 5; k++) v = zoomAt(v, size, box, v.k * rnd(0.5, 2.5), rnd(0, box.w), rnd(0, box.h));
  assert.ok(v.k >= 1 && v.k <= MOST);
  // pressed on the screen at this zoom, read back
  const at = (p) => { const d = dotOf(v, size, box, { x: p.c / cols, y: p.r / rows }); return placeAt(v, size, box, d.x, d.y); };
  near(mmOf({ a: at(a), b: at(b) }, s), truth, 1e-6); n++;
  // what lies under the finger stays there, unless the edge of the picture stops it
  const x = rnd(0, box.w), y = rnd(0, box.h), z = zoomAt(v, size, box, v.k * 1.1, x, y), free = { k: Math.min(MOST, v.k * 1.1), x: 0, y: 0 }, p = placeAt(v, size, box, x, y), d = drawn(size, box, free.k); free.x = p.x - (x - box.w / 2) / d.w; free.y = p.y - (y - box.h / 2) / d.h;
  const held = hold(free, size, box); near(z.x, held.x); near(z.y, held.y);
  const q = drawn(size, box, v.k), left = box.w / 2 - v.x * q.w; if (q.w >= box.w) assert.ok(left <= 1e-6 && left + q.w >= box.w - 1e-6); else near(left, (box.w - q.w) / 2);      // never past the edge
  const o = follow(v, z, { k: 2, x: 0.3, y: 0.4 }); near(o.k, 2 * z.k / v.k); near(o.x - 0.3, z.x - v.x);
  const rule = bar(q.w / s.across); if (rule) { assert.ok(rule.px >= 50 && rule.px <= 400); near(rule.px / q.w * s.across, rule.mm); }
}
console.log(`measuring: ${n} checks passed`);
