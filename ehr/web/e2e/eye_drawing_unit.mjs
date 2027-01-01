// From the words of an exam to the drawing (lib/encounter/eyeDrawing.ts), without a browser:
//   node --experimental-transform-types e2e/eye_drawing_unit.mjs      SEED=7 N=20000 for other random exams
// The rule under test: a wrong eye or a wrong place is never drawn; what is not surely understood stays words and is named.
import { readFileSync } from "node:fs";
import { draw, DRAWN, middle, numbers, worth } from "../lib/encounter/eyeDrawing.ts";

let bad = 0, done = 0;
const ok = (yes, say) => { done++; if (!yes) { bad++; if (bad < 40) console.log("FAILED " + say); } };
const at = (m) => m.at.kind === "spot" ? `spot ${m.at.a / 30 || 12}` : m.at.kind === "part" ? `part ${Math.round(m.at.from)}-${Math.round(m.at.to)}` : m.at.kind;
const one = (field, text, eye = "od") => { const d = draw({ [`${field}_${eye}`]: text }, eye); return d.marks.map((m) => `${m.id} ${m.cup ?? at(m)}`).join(", ") + (d.words.length ? " +words" : ""); };
const is = (field, text, want, eye) => ok(one(field, text, eye) === want, `${field} ${eye ?? "od"} "${text}": ${one(field, text, eye) || "nothing"}, expected ${want || "nothing"}`);

// ---- what is drawn, and where
is("periphery", "horseshoe tear at 10 o'clock", "tear spot 10"); is("periphery", "horseshoe tear at 10 o’clock", "tear spot 10", "os");      // a clock hour is the same place in the picture of either eye
is("periphery", "Flat, a small horseshoe tear at 10:30.", "tear spot 10.5"); is("periphery", "tears at 10 and 2 o'clock", "tear spot 10, tear spot 2"); is("periphery", "lattice at 3, 6 and 9 o'clock", "lattice part 76-104, lattice part 166-194, lattice part 256-284");
is("periphery", "superotemporal tear at 10 o'clock", "tear spot 10"); is("periphery", "superotemporal tear at 2 o'clock", "tear spot 2", "os");
is("periphery", "superotemporal detachment", "detachment part 273-357"); is("periphery", "superotemporal detachment", "detachment part 3-87", "os");      // a direction is turned for each eye
is("periphery", "inferonasal lattice", "lattice part 93-177"); is("periphery", "inferonasal lattice", "lattice part 183-267", "os"); is("periphery", "detachment from 11 to 2 o'clock", "detachment part 330-60");
is("periphery", "superotemporal tear", "tear part 273-357");      // one tear somewhere in that part: the part is marked, no tear is painted at a spot
is("periphery", "flat, no holes, tears, or detachment", ""); is("periphery", "attached, no tear or hole on scleral depression", ""); is("periphery", "attached 360, lattice at 6 o'clock", "lattice part 166-194"); is("periphery", "white without pressure temporally", "wwp part 228-312");
is("macula", "flat and dry", ""); is("macula", "drusen", "drusen whole"); is("macula", "full thickness macular hole", "hole own"); is("macula", "drusen, no fluid", "drusen whole"); is("macula", "normal foveal contour", "");
is("optic_nerve", "cup to disc 0.7", "cup 0.7"); is("optic_nerve", "0.5 cup, healthy rim", "cup 0.5"); is("optic_nerve", "0.7 with inferior notch, disc hemorrhage at 7 o'clock", "cup 0.7, notch part 138-222, blood spot 7"); is("optic_nerve", "temporal pallor", "pallor part 228-312"); is("optic_nerve", "temporal pallor", "pallor part 48-132", "os");
is("lens", "2+ nuclear sclerosis, trace cortical", "nuclear own +words"); is("lens", "PCIOL with clear capsule", "iol own"); is("lens", "PCIOL, 2+ posterior capsular opacity", "iol own, pco own"); is("lens", "2+ NS and 1+ PSC", "nuclear own, psc own");
is("cornea", "scar, central", "scar spot 12"); is("cornea", "clear", ""); is("cornea", "arcus", "arcus whole"); is("cornea", "foreign body at 4 o'clock", "fb spot 4"); is("iris", "no PI at 11 o'clock", ""); is("iris", "patent PI at 11 o'clock", "pi spot 11"); is("iris", "posterior synechiae from 4 to 7 o'clock", "synechiae part 120-210");
is("conjunctiva", "nasal pterygium", "pterygium spot 3"); is("conjunctiva", "nasal pterygium", "pterygium spot 9", "os"); is("conjunctiva", "diffuse 2+ injection", "injection whole"); is("anterior_chamber", "1 mm hypopyon", "hypopyon own"); is("anterior_chamber", "deep and quiet", "");
// ---- what stays words: no place, a place that cannot be, the other eye, doubt, the past, a denial nobody can read to its end
for (const [f, t, eye] of [["periphery", "superotemporal tear at 10 o'clock", "os"], ["periphery", "superotemporal tear at 2 o'clock", "od"], ["periphery", "nasal hole at 9 o'clock", "od"], ["periphery", "horseshoe tear"], ["periphery", "horseshoe tear at 10 o'clock, treated"], ["periphery", "treated horseshoe tear at 10 o'clock"],
  ["periphery", "possible tear at 10 o'clock"], ["periphery", "tear vs hole at 10 o'clock"], ["periphery", "tear at 10 o'clock?"], ["periphery", "?tear at 10 o'clock"], ["periphery", "tear at 10 or 11 o'clock"], ["periphery", "tear at 13 o'clock"], ["periphery", "tear at 0 o'clock"], ["periphery", "old tear at 10 o'clock"],
  ["periphery", "no tear at 10 o'clock, lattice"], ["periphery", "lattice at 6 o'clock, no tears, holes"], ["periphery", "tear at 10 o'clock, no tears"], ["periphery", "no longer a tear at 10 o'clock"], ["periphery", "tear at 10 o'clock OS"], ["periphery", "left eye tear at 10 o'clock"], ["periphery", "tear at 10 o'clock in the fellow eye"],
  ["periphery", "detachment from 12 to 6 o'clock"], ["periphery", "several tears superiorly"], ["periphery", "tears superiorly"], ["periphery", "superior and temporal"], ["periphery", "tear at 10"], ["periphery", "not a tear at 10 o'clock"], ["periphery", "tear 10 o'clock resolved"], ["periphery", "tear at 10 o'clock last year"], ["periphery", "rule out tear at 10 o'clock"],
  ["periphery", "tear at 10 o'clock 2 o'clock"], ["periphery", "superior nasal temporal lattice"], ["periphery", "central tear"], ["macula", "drusen OS"], ["macula", "no drusen, fluid"], ["macula", "no fluid, drusen"], ["macula", "no fluid and drusen"], ["macula", "drusen gone"], ["macula", "dry, history of fluid"], ["macula", "unchanged"], ["macula", "history of macular hole"],
  ["optic_nerve", "0.7 inferiorly"], ["optic_nerve", "0.4, 0.7"], ["optic_nerve", "0.4 to 0.5"], ["optic_nerve", "7"], ["optic_nerve", "cup 1.4"], ["optic_nerve", "0.4 horizontal"], ["cornea", "small scar"], ["cornea", "scar OS"], ["lens", "s/p cataract surgery"], ["lens", "PCIOL planned"], ["lens", "2+ 3+ nuclear sclerosis"], ["lens", "PCIOL vs phakic"],
  ["conjunctiva", "superior pterygium"], ["conjunctiva", "injection"], ["anterior_chamber", "trace hypopyon at 9 o'clock"], ["periphery", "tear at 10 o'clock and"], ["periphery", "tear at 1o o'clock"], ["periphery", "tear at 10 o'clock \u00bfright?"]])
  { const d = draw({ [`${f}_${eye ?? "od"}`]: t }, eye ?? "od"); ok(d.marks.length === 0 && d.words.join() === f, `"${t}" ${eye ?? "od"} stays words, was: ${one(f, t, eye)}`); }

// ---- one eye's words never reach the other eye's picture, and nothing but the exam is read
{ const d = { periphery_od: "horseshoe tear at 10 o'clock", macula_os: "drusen", assessment_text: "tear at 2 o'clock left eye", eom: "full" }; ok(draw(d, "od").marks.map((m) => m.field).join() === "periphery" && draw(d, "os").marks.map((m) => m.field).join() === "macula", "each eye has its own findings"); ok(draw(null, "od").marks.length === 0 && draw({ macula_od: 5, lens_od: "" }, "od").marks.length === 0, "nothing in, nothing out"); }
ok(!worth(draw({ optic_nerve_od: "0.3" }, "od"), "back") && worth(draw({ optic_nerve_od: "0.3", macula_od: "drusen" }, "od"), "back"), "a cup size alone is no picture");

// ---- random exams whose truth is known. The expected place is worked out here anew, from the eye's own geometry
let seed = +(process.env.SEED ?? 1); const rnd = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; }, pick = (l) => l[Math.floor(rnd() * l.length)];
const HOURS = { od: { superior: [11, 12, 1], inferior: [5, 6, 7], nasal: [2, 3, 4], temporal: [8, 9, 10], superonasal: [1, 2], superotemporal: [10, 11], inferonasal: [4, 5], inferotemporal: [7, 8] }, os: { superior: [11, 12, 1], inferior: [5, 6, 7], nasal: [8, 9, 10], temporal: [2, 3, 4], superonasal: [10, 11], superotemporal: [1, 2], inferonasal: [7, 8], inferotemporal: [4, 5] } };
const SPOT = { periphery: [["horseshoe tear", "tear"], ["atrophic hole", "hole"], ["nevus", "nevus"]], cornea: [["scar", "scar"], ["foreign body", "fb"], ["ulcer", "ulcer"]], iris: [["PI", "pi"]] }, AREA = { periphery: [["lattice", "lattice"], ["detachment", "detachment"], ["cobblestone degeneration", "stones"]], cornea: [["edema", "edema"], ["pannus", "pannus"]], conjunctiva: [["injection", "injection"]], macula: [["drusen", "drusen"], ["edema", "edema"]] };
const where = (m, eye) => { const p = middle(m, eye), c = m.field === "optic_nerve" ? (eye === "od" ? 42 : -42) : 0; return ((Math.atan2(p.x - c, -p.y) * 6 / Math.PI) + 12) % 12; };
const near = (h, list) => list.some((x) => { const d = Math.abs(h - (x % 12)) % 12; return Math.min(d, 12 - d) <= .76; });
const SPOIL = ["possible", "treated", "resolved", "old", "OS", "left eye", "history of", "probable", "vs", "not", "?", "denies", "healed", "last visit"];
for (let i = 0; i < +(process.env.N ?? 6000); i++) {
  const eye = pick(["od", "os"]), spot = rnd() < .5, table = spot ? SPOT : AREA, field = pick(Object.keys(table)), [say, id] = pick(table[field]), h = 1 + Math.floor(rnd() * 12), dir = pick(Object.keys(HOURS.od));
  const how = spot ? pick(["hour", "both"]) : "dir"; let text, want;
  if (how === "hour") { text = pick([`${say} at ${h} o'clock`, `small ${say} at ${h} o’clock`, `${h} o'clock ${say}`, `${say}, at ${h} o'clock`]); want = [h]; }
  else if (how === "both") { text = `${dir} ${say} at ${h} o'clock`; want = near(h % 12, HOURS[eye][dir]) ? [h] : null; if (!want) { const wide = { superior: [11, 12, 1], inferior: [5, 6, 7] }[dir] ?? HOURS[eye][dir]; if (near(h % 12, wide.flatMap((x) => [x - .75, x, x + .75]))) want = undefined; } }      // undefined = an hour at the edge: either answer is right
  else { text = pick([`${dir} ${say}`, `${say} ${dir}ly`, `1+ ${say} ${dir}ly`]); want = HOURS[eye][dir]; }
  const spoiled = rnd() < .25; if (spoiled) text = rnd() < .5 ? `${pick(SPOIL)} ${text}` : `${text} ${pick(SPOIL)}`;
  const d = draw({ [`${field}_${eye}`]: text, [`${field}_${eye === "od" ? "os" : "od"}`]: "clear" }, eye);
  if (spoiled || want === null) ok(!d.marks.length && d.words.join() === field, `"${text}" ${eye} must stay words`);
  else if (want === undefined) ok(d.marks.every((m) => m.id === id && near(where(m, eye), [h])), `"${text}" ${eye} at the edge`);
  else ok(d.marks.length === 1 && d.marks[0].id === id && near(where(d.marks[0], eye), want) && !d.words.length, `"${text}" ${eye}: ${d.marks.map((m) => m.id + " " + where(m, eye)).join()} wanted ${want}`);
}
// ---- any pile of known and unknown parts: nothing breaks, every mark's words stand in the field as written, every field is either drawn, harmless or named, and no two numbers cover each other
const PARTS = ["horseshoe tear at 10 o'clock", "lattice at 3, 6 and 9 o'clock", "flat", "no tears or holes", "drusen", "scar, central", "with inferior notch", "0.6 cup", "PCIOL", "2+ PCO", "diffuse edema", "and", "superior", ";", "no", "or", "at 4", "xyz", "trace", "PI at 1 o'clock", "erm", "1+", "without pressure", "MA's", "“quoted”", "PRP scars"];
for (let i = 0; i < 4000; i++) {
  const f = Object.fromEntries(DRAWN.map((k) => [`${k}_os`, Array.from({ length: Math.floor(rnd() * 5) }, () => pick(PARTS)).join(pick([", ", " ", ". ", " with ", "\n", "; "]))])), d = draw(f, "os");
  ok(d.marks.every((m) => f[`${m.field}_os`].includes(m.say) && m.say), `words of a mark stand in the field: ${JSON.stringify(d.marks.filter((m) => !f[`${m.field}_os`].includes(m.say)).map((m) => [m.say, f[`${m.field}_os`]]))}`);
  ok(d.words.every((k) => DRAWN.includes(k)) && new Set(d.words).size === d.words.length, "fields are named once");
  for (const [v, ring] of [["front", 97], ["back", 105]]) { const n = numbers(d.marks.filter((m) => m.view === v), "os", ring); ok(n.length > 20 || n.every((a, x) => n.every((b, y) => x === y || Math.hypot(a.at.x - b.at.x, a.at.y - b.at.y) > 20)), `numbers apart (${n.length})`); ok(n.every((a) => Number.isFinite(a.at.x + a.at.y + a.p.x + a.p.y) && Math.hypot(a.p.x, a.p.y) <= 93), "inside the eye"); }
}
// ---- the exams of the 38 whole visits: read by a person; a change of these numbers has to be read again (SHOW=1 prints them)
const visits = JSON.parse(readFileSync(new URL("../../backend/tests/whole_visits.json", import.meta.url), "utf8")); let marks = 0, fields = 0, words = 0;
for (const v of visits) for (const eye of ["od", "os"]) {
  const f = {}; for (const [k, [text]] of Object.entries(v.exam)) { const e = /_(od|os)$/.exec(k)?.[1]; if (!e) f[`${k}_${eye}`] = text; else if (e === eye) f[k] = text; }
  const d = draw(f, eye); marks += d.marks.length; words += d.words.length; fields += DRAWN.filter((k) => f[`${k}_${eye}`]).length;
  if (process.env.SHOW) for (const k of DRAWN) if (f[`${k}_${eye}`]) console.log(`${d.words.includes(k) ? "WORDS" : "     "} ${k} ${eye} “${f[`${k}_${eye}`]}” ${d.marks.filter((m) => m.field === k).map((m) => `${m.id} ${m.cup ?? at(m)}`).join(", ")}`);
}
console.log(`38 visits: ${fields} exam fields, ${marks} marks, ${words} fields in words only`);
console.log(bad ? `${bad} of ${done} checks FAILED` : `all ${done} checks passed`); process.exit(bad ? 1 : 0);
