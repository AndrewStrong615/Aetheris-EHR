// From the words of an exam to a drawing of the eye (pure, no browser; tested by e2e/eye_drawing_unit.mjs).
//
// A WRONG PLACE OR A WRONG EYE COULD CAUSE WRONG CARE, so the grammar is closed, field by field:
//   - a field is drawn only if EVERY word of it is known here; one unknown word ("possible", "treated", "resolved", "OS", "?") and the whole field stays words;
//   - a shape stands only where the words put it: a clock hour, or the place the finding has by its nature (nucleus, fovea, the cup). A direction ("superotemporal") marks that PART of the eye, with a
//     dashed edge, and no shape inside it for what is a single spot; a finding without a place stays words;
//   - an eye's fields say nothing about the other eye, and nasal / temporal are turned for each eye.
// What is said and not drawn is named (`words`), so that the drawing never looks like the whole exam. To draw more, add a finding or a harmless word below; never let an unknown word pass.

export type Eye = "od" | "os";
export type View = "front" | "back";
/** Degrees clockwise from 12 o'clock as the examiner sees the eye: 3 o'clock = 90 = on the right of the picture, for both eyes. */
export type At = { kind: "spot"; a: number; r: number } | { kind: "part"; from: number; to: number; r0: number; r1: number } | { kind: "whole"; r0: number; r1: number } | { kind: "own" };
export type Mark = { n: number; view: View; field: string; id: string; shape: Shape; say: string; from: number; to: number; at: At; level: number; cup?: number; outline?: true };      // from, to: where its words stand in the field
export type Drawing = { marks: Mark[]; words: string[] };

export type Shape = "blood" | "red" | "flush" | "wedge" | "bump" | "scar" | "defect" | "speck" | "branch" | "dots" | "haze" | "vessels" | "arcus" | "spindle" | "level" | "bloodlevel" | "hole" | "tags" | "mole" | "nucleus" | "plaque" | "spokes" | "iol"
  | "drusen" | "fluid" | "membrane" | "pit" | "cup" | "notch" | "pale" | "swollen" | "halo" | "spots" | "cotton" | "tear" | "lattice" | "detached" | "schisis" | "laser" | "stones" | "sheen";
type Dir = "s" | "i" | "n" | "t" | "st" | "sn" | "it" | "in";
type Place = { clock?: number[]; range?: [number, number]; dir?: Dir; whole?: true; central?: true };
type Kind = "spot" | "area";      // spot: a single thing, drawn as a shape only at a clock hour; area: may fill the part that was named
type Finding = { id: string; re: string; shape?: Shape; kind?: Kind; own?: At; only?: (keyof Place)[]; dirs?: Dir[]; many?: true; not?: string };      // not: "normal" words that speak against it ("detachment, attached" = it was repaired)      // no shape: known words that are never drawn
type Field = { view: View; r: [number, number]; spot: number; normal: string; here: string; finds: Finding[] };

const own = (r0?: number, r1?: number): At => r1 === undefined ? { kind: "own" } : { kind: "whole", r0: r0!, r1 };
const ONLY = (re: string): Finding => ({ id: "words", re });
// Radii in units of the picture: front = the eye from outside (cornea 46, pupil 24), back = the retina (centre = fovea, edge = 92); the optic disc has a centre of its own (see `spot`).
// `normal` = nothing to draw; `here` = the place the field is anyway ("peripheral" in the periphery).
const FIELDS: Record<string, Field> = {
  lids: { view: "front", r: [0, 0], spot: 0, here: "lids?|eyelids?", normal: "normal|clean|clear|flat|quiet", finds: [] },
  conjunctiva: { view: "front", r: [49, 80], spot: 60, here: "conjunctiva|conjunctival|conj|bulbar|sclera", normal: "white and quiet|w and q|quiet and white|white|quiet|clear|normal", finds: [
    { id: "injection", re: "injection|injected|hypera?emia|hypera?emic", shape: "red", kind: "area", not: "white|quiet|clear|normal" },
    { id: "flush", re: "ciliary flush|(?:peri|circum)limbal (?:injection|flush)", shape: "flush", kind: "area", own: own(47, 57), not: "white|quiet|clear|normal" },
    { id: "subconj", re: "subconj(?:unctival)? (?:hemorrhage|haemorrhage|heme)|sch", shape: "blood", kind: "area", not: "white|quiet|clear|normal" },
    { id: "pterygium", re: "pterygium", shape: "wedge", kind: "spot", dirs: ["n", "t"] }, { id: "pinguecula", re: "pinguecula", shape: "bump", kind: "spot", dirs: ["n", "t"] },
    { id: "nevus", re: "nevus", shape: "mole", kind: "spot" }, { id: "fb", re: "foreign body", shape: "speck", kind: "spot" },
    ONLY("papillae|follicles|chemosis|discharge|scarring|bleb")] },
  cornea: { view: "front", r: [0, 44], spot: 30, here: "cornea|corneal", normal: "clear and compact|clear|compact|normal|smooth|intact", finds: [
    { id: "scar", re: "scar|opacity", shape: "scar", kind: "spot", not: "clear|compact|normal|smooth|intact" }, { id: "ulcer", re: "ulcer", shape: "scar", kind: "spot", not: "clear|compact|normal|smooth|intact" }, { id: "infiltrate", re: "infiltrate", shape: "scar", kind: "spot", not: "clear|compact|normal|smooth|intact" },
    { id: "defect", re: "(?:epithelial )?abrasion|epithelial defect|epi defect", shape: "defect", kind: "spot", not: "clear|compact|normal|smooth|intact" }, { id: "fb", re: "foreign body", shape: "speck", kind: "spot", not: "clear|compact|normal|smooth|intact" }, { id: "rust", re: "rust ring", shape: "speck", kind: "spot", not: "clear|compact|normal|smooth|intact" },
    { id: "dendrite", re: "dendrite|dendritic ulcer|dendritic lesion", shape: "branch", kind: "spot", not: "clear|compact|normal|smooth|intact" },
    { id: "staining", re: "(?:superficial )?punctate (?:staining|keratitis|keratopathy|epithelial erosions)|spk|pee|staining", shape: "dots", kind: "area", many: true, not: "clear|compact|normal|smooth|intact" },
    { id: "kp", re: "(?:keratic precipitates|kps?)", shape: "dots", kind: "area", many: true, not: "clear|compact|normal|smooth|intact" }, { id: "guttae", re: "guttata|guttae", shape: "dots", kind: "area", many: true, not: "clear|compact|normal|smooth|intact" },
    { id: "edema", re: "(?:stromal |epithelial |microcystic )?edema|oedema|haze", shape: "haze", kind: "area", not: "clear|compact|normal|smooth|intact" },
    { id: "pannus", re: "pannus|neovascularization", shape: "vessels", kind: "area", only: ["clock", "range", "dir", "whole"], not: "clear|compact|normal|smooth|intact" },
    { id: "arcus", re: "arcus(?: senilis)?", shape: "arcus", kind: "area", own: own(39, 44), only: ["range", "dir", "whole"] }, { id: "spindle", re: "krukenberg(?:'?s)? spindle", shape: "spindle", own: own(), only: [] },
    ONLY("wound sealed|sealed wound|dry|folds|descemet folds|striae")] },
  anterior_chamber: { view: "front", r: [0, 44], spot: 0, here: "anterior chamber|ac|chamber", normal: "deep and quiet|d and q|deep and clear|deep and formed|deep|quiet|formed|clear|normal|open", finds: [
    { id: "hypopyon", re: "hypopyon", shape: "level", own: own(), only: [], not: "quiet|clear|normal" }, { id: "hyphema", re: "layered (?:hyphema|hyphaema)", shape: "bloodlevel", own: own(), only: [], not: "quiet|clear|normal" },
    ONLY("cells?|flare|hyphema|hyphaema|fibrin|shallow|pigment")] },
  iris: { view: "front", r: [25, 44], spot: 36, here: "iris", normal: "normal|flat|round and reactive|round|intact", finds: [
    { id: "pi", re: "(?:laser )?peripheral (?:iridotomy|iridectomy)|(?:laser )?iridotomy|iridectomy|lpi|pi", shape: "hole", kind: "spot" },
    { id: "synechiae", re: "posterior synechiae?|synechiae", shape: "tags", kind: "area", not: "round|normal" }, { id: "nevus", re: "nevus", shape: "mole", kind: "spot" },
    ONLY("rubeosis|nvi|neovascularization|transillumination defects?|atrophy")] },
  lens: { view: "front", r: [5, 23], spot: 15, here: "lens", normal: "clear|normal|well centered|centered|in good position|good position|in place|in the bag|capsule clear|clear capsule|capsule open|open capsule|posterior capsule (?:clear|open)|clear posterior capsule|stable position", finds: [
    { id: "nuclear", re: "nuclear sclerosis|nuclear sclerotic (?:cataract|changes)|nuclear cataract|nsc?", shape: "nucleus", own: own(), only: [], not: "clear|normal" },
    { id: "psc", re: "posterior subcapsular (?:cataract|opacity|changes)|psc(?: cataract)?", shape: "plaque", own: own(), only: ["central"], not: "clear|normal" },
    { id: "cortical", re: "cortical (?:spokes|spoking|cataract|changes|opacities)|cortical", shape: "spokes", kind: "area", only: ["clock", "range", "dir", "whole"], not: "clear|normal" },
    { id: "iol", re: "(?:toric |multifocal )?(?:pc ?iol|posterior chamber (?:iol|intraocular lens(?: implant)?|lens implant))|pseudophaki[ac]", shape: "iol", own: own(), only: [] },
    { id: "pco", re: "(?:posterior capsular|posterior capsule|capsular) (?:opacity|opacification|haze)|pco", shape: "haze", own: own(), only: [], not: "clear|open" },
    ONLY("cataract|aphaki[ac]|ac ?iol|iol|intraocular lens|implant|artificial lens|phakic iol|icl|pseudoexfoliation|pxf")] },
  vitreous: { view: "back", r: [0, 0], spot: 0, here: "vitreous", normal: "clear|normal|quiet", finds: [] },
  macula: { view: "back", r: [0, 24], spot: 14, here: "macula|macular|foveal|fovea", normal: "flat and dry|dry and flat|flat|dry|normal|clear|healthy|good (?:foveal )?reflex|(?:foveal )?reflex present|normal (?:foveal )?contour|attached", finds: [
    { id: "drusen", re: "drusen", shape: "drusen", kind: "area", own: own(0, 24), many: true, not: "normal|clear|healthy" }, { id: "hole", re: "(?:full thickness )?(?:macular )?hole|ftmh", shape: "pit", own: own(), only: ["central"], not: "flat|dry|normal|clear|healthy|reflex|attached" },
    { id: "erm", re: "epiretinal membrane|erm|macular pucker|pucker", shape: "membrane", kind: "area", own: own(0, 24), not: "normal|clear|healthy" },
    { id: "edema", re: "(?:diabetic |cystoid )?(?:macular )?o?edema|cme|dme", shape: "fluid", kind: "area", own: own(0, 24), not: "flat|dry|normal|clear|healthy|reflex|attached" },
    { id: "fluid", re: "(?:subretinal|intraretinal) fluid|srf|irf|fluid", shape: "fluid", kind: "area", own: own(0, 24), not: "flat|dry|normal|clear|healthy|reflex|attached" },
    { id: "onebleed", re: "(?:subretinal |intraretinal |dot |blot |flame )?(?:hemorrhage|haemorrhage|heme)", shape: "blood", kind: "spot", only: ["clock", "dir", "central"], not: "normal|clear|healthy" },
    { id: "blood", re: "(?:subretinal |intraretinal |dot |blot |dot blot |dot and blot |flame )?(?:hemorrhages|haemorrhages)|microaneurysms|mas", shape: "spots", kind: "area", own: own(0, 24), many: true, not: "normal|clear|healthy" },
    { id: "exudate", re: "(?:hard |lipid )?exudates?", shape: "drusen", kind: "area", own: own(0, 24), many: true, not: "normal|clear|healthy" },
    { id: "atrophy", re: "geographic atrophy|ga|atrophy|scar|disciform scar", shape: "scar", kind: "area", own: own(0, 24), not: "normal|clear|healthy" },
    ONLY("rpe changes|pigment changes|pigmentary changes|rpe mottling|mottling|striae|wrinkling|mild wrinkling|ped|pigment epithelial detachment")] },
  optic_nerve: { view: "back", r: [7, 15], spot: 15, here: "optic nerve|optic disc|nerve|disc|disk", normal: "pink and sharp|sharp and pink|pink and healthy|healthy and pink|pink|sharp|healthy|flat|normal|(?:healthy|intact|pink|good|normal) rims?|rims? (?:intact|healthy|pink)|margins? sharp|sharp margins?|perfused|well perfused", finds: [
    { id: "notch", re: "(?:rim )?notch(?:ing)?|(?:rim )?thinning|thin rim", shape: "notch", kind: "area", only: ["clock", "range", "dir"], not: "rim|healthy|normal" },
    { id: "blood", re: "(?:disc |disk |drance |splinter |flame )?(?:hemorrhage|haemorrhage|heme)", shape: "blood", kind: "spot", only: ["clock", "dir"], not: "normal|healthy" },
    { id: "pallor", re: "pallor|pale", shape: "pale", kind: "area", own: own(0, 15), only: ["range", "dir", "whole"], not: "pink|healthy|perfused|normal" },
    { id: "swollen", re: "swollen|swelling|o?edema|papill?edema", shape: "swollen", own: own(15, 21), only: [], not: "flat|sharp|healthy|normal" },
    { id: "ppa", re: "ppa|peripapillary atrophy", shape: "halo", kind: "area", only: ["range", "dir", "whole"] },
    ONLY("neovascularization of disc|neovascularization|nvd|tilted|drusen")] },
  vessels: { view: "back", r: [30, 62], spot: 48, here: "vessels?|retinal", normal: "normal (?:course and )?cali(?:ber|bre)|normal course|normal|healthy", finds: [
    { id: "brvo", re: "brvo|branch (?:retinal )?vein occlusion", shape: "spots", kind: "area", only: ["dir"], not: "." }, { id: "nve", re: "nve|neovascularization elsewhere|neovascularization", shape: "vessels", kind: "spot", not: "." },
    { id: "blood", re: "(?:intraretinal |dot |blot |dot blot |dot and blot |flame )?(?:hemorrhages|haemorrhages)", shape: "spots", kind: "area", many: true, not: "." }, { id: "cws", re: "cotton wool spots?|cws", shape: "cotton", kind: "area", many: true, not: "." },
    { id: "exudate", re: "(?:hard )?exudates", shape: "drusen", kind: "area", many: true, not: "." },
    ONLY("attenuated|attenuation|tortuous|tortuosity|sheathing|a ?v nicking|arteriovenous nicking|silver wiring|copper wiring|venous beading|irma|crvo|crao|brao")] },
  periphery: { view: "back", r: [64, 91], spot: 78, here: "periphery|peripheral|peripherally|retinal|retina", normal: "(?:flat and attached|attached and flat|flat|attached)(?: (?:x |for )?360(?: degrees)?| throughout)?|normal|intact|on scleral depression|on depression|with scleral depression", finds: [
    { id: "tear", re: "(?:horseshoe|flap|horse shoe|u shaped) tears?|hst|tears?", shape: "tear", kind: "spot", not: "normal|intact" },
    { id: "hole", re: "(?:(?:round|operculated|atrophic) )*holes?", shape: "pit", kind: "spot", not: "normal|intact" },
    { id: "lattice", re: "lattice(?: degeneration)?", shape: "lattice", kind: "area", not: "normal|intact" },
    { id: "detachment", re: "(?:rhegmatogenous |tractional )?detachment|rrd|rd|trd", shape: "detached", kind: "area", only: ["range", "dir", "whole"], not: "flat|attached|normal|intact" },
    { id: "schisis", re: "(?:retino)?schisis", shape: "schisis", kind: "area", only: ["range", "dir"], not: "flat|attached|normal|intact" },
    { id: "prp", re: "(?:prp|panretinal photocoagulation)(?: (?:scars|laser scars|laser))?", shape: "laser", kind: "area", own: own(56, 90), only: ["whole"], not: "normal|intact" }, { id: "laser", re: "laser scars|laser scarring", shape: "laser", kind: "area", many: true, not: "normal|intact" },
    { id: "blood", re: "(?:intraretinal |dot |blot |dot blot |dot and blot )?(?:hemorrhages|haemorrhages)|microaneurysms", shape: "spots", kind: "area", many: true, not: "normal|intact" },
    { id: "stones", re: "(?:cobblestone|paving ?stone) degeneration|cobblestoning", shape: "stones", kind: "area", not: "normal|intact" }, { id: "drusen", re: "drusen", shape: "drusen", kind: "area", many: true, not: "normal|intact" },
    { id: "nevus", re: "(?:choroidal )?nevus|chrpe", shape: "mole", kind: "spot", not: "normal|intact" }, { id: "wwp", re: "white without pressure|wwop", shape: "sheen", kind: "area", not: "normal|intact" }] },
  // never drawn, only named when they say something
  pupils: { view: "front", r: [0, 0], spot: 0, here: "pupils?", normal: "(?:equal )?(?:equally )?round(?: and)? reactive(?: to light)?|equal|round|reactive|reactive to light|brisk|normal|perrla?", finds: [] },
  visual_fields: { view: "back", r: [0, 0], spot: 0, here: "visual fields?|fields?", normal: "full(?: to (?:confrontation|finger counting))?|normal|intact", finds: [] },
};
export const DRAWN = Object.keys(FIELDS);

// ---- words every field may use
const HARMLESS = "small|tiny|large|mild|mildly|moderate|moderately|severe|early|faint|fine|dense|focal|new|acute|patent|open|soft|hard|intermediate|confluent|calcified|metallic|sectoral|linear|superficial|stromal|round|flat";
const MANY = "scattered|some|few|a few|several|multiple|numerous|occasional|rare";
const DIRS: [Dir, string][] = [["st", "super(?:o|ior) ?temporal(?:ly)?|sup temp|supratemporal(?:ly)?"], ["sn", "super(?:o|ior) ?nasal(?:ly)?|sup nasal|supranasal(?:ly)?"], ["it", "infer(?:o|ior) ?temporal(?:ly)?|inf temp|infratemporal(?:ly)?"], ["in", "infer(?:o|ior) ?nasal(?:ly)?|inf nasal|infranasal(?:ly)?"],
  ["s", "superior(?:ly)?"], ["i", "inferior(?:ly)?"], ["n", "nasal(?:ly)?"], ["t", "temporal(?:ly)?"]];
// named only to be denied ("no tears or detachment"): any field
const DENIED = "holes?|tears?|breaks?|retinal breaks|(?:retinal )?detachments?|rd|hemorrhages?|haemorrhages?|heme|o?edema|(?:subretinal |intraretinal )?fluid|srf|irf|exudates?|microaneurysms|guttata|guttae|kps?|spk|staining|infiltrates?|ulcers?|scars?|neovascularization|new vessels|nvi|nvd|nve|synechiae|pigment|cells?|flare|hypopyon|hyphema|lattice|drusen|cystic changes?|cme|erm|pallor|notch(?:ing)?|cataract|opacit(?:y|ies)|injection|traction|r?apd|afferent pupillary defect";

type Rule = [RegExp, (m: RegExpExecArray) => Tok];
type Tok = { w?: string; t: "find" | "place" | "grade" | "size" | "soft" | "many" | "normal" | "same" | "here" | "join" | "and" | "or" | "cup" | "denied"; f?: Finding; p?: Place; level?: number; cup?: number; plural?: boolean };
const rules = new Map<string, Rule[]>();
const at = (re: string, f: (m: RegExpExecArray) => Tok): Rule => [new RegExp(`^(?:${re})$`), f];
function rulesOf(name: string) {
  let out = rules.get(name); if (out) return out;
  const F = FIELDS[name];
  const H = "(\\d{1,2})(?::(00|30))?", hour = (h: string, m?: string) => { const v = +h + (m === "30" ? .5 : 0); return v >= 1 && v < 13 ? v % 12 : NaN; };
  out = [
    ...F.finds.map((f) => at(f.re, (m) => ({ t: "find", f, plural: !f.many && f.kind === "spot" && /(?<!nevu)s$/.test(m[0]) }))),
    ...(name === "optic_nerve" ? [at("(?:(?:c ?/? ?d|cup to dis[ck]|cup dis[ck]|cup)(?: ratio)?(?: of)? |cdr )?((?:0?\\.\\d{1,2})|1\\.0)(?: (?:cup|c ?/? ?d|cup to dis[ck])(?: ratio)?)?", (m) => ({ t: "cup", cup: +m[1] }))] : []),
    at(F.normal, (m) => ({ t: "normal", w: m[0] })), at("stable|unchanged", () => ({ t: "same" })), at(`${F.here}|position`, () => ({ t: "here" })), at(HARMLESS, () => ({ t: "soft" })), at(MANY, () => ({ t: "many" })),
    at("([1-4])(?: ?(?:-|to) ?([1-4]))?\\+", (m) => ({ t: "grade", level: +(m[2] ?? m[1]) })), at("trace", () => ({ t: "grade", level: .5 })),
    at("\\d{1,2}(?:\\.\\d)?(?: ?x ?\\d{1,2}(?:\\.\\d)?)? ?mm", () => ({ t: "size" })),
    at(`(?:from )?${H}(?: ?oclock)? ?(?:to|-|through) ?${H} ?oclock`, (m) => ({ t: "place", p: { range: [hour(m[1], m[2]), hour(m[3], m[4])] } })),
    at(`${H}(?: ?oclock)?((?: and \\d{1,2}(?::(?:00|30))?(?: ?oclock)?)*)(?<=oclock)`, (m) => ({ t: "place", p: { clock: [hour(m[1], m[2]), ...[...m[3].matchAll(/(\d{1,2})(?::(00|30))?/g)].map((x) => hour(x[1], x[2]))] } })),
    ...DIRS.map(([dir, re]) => at(`(?:${re})(?: (?:quadrant|${F.here}))?`, () => ({ t: "place", p: { dir } }))),
    at("diffuse(?:ly)?|(?:x |for )?360(?: degrees)?|(?:in )?all (?:4 |four )?quadrants|throughout|circumferential(?:ly)?", () => ({ t: "place", p: { whole: true } })),
    at(`central(?:ly)?(?: (?:${F.here}))?|subfoveal`, () => ({ t: "place", p: { central: true } })),
    at("at|in|on|located", () => ({ t: "join" })), at("and", () => ({ t: "and" })), at("or|nor", () => ({ t: "or" })),
  ];
  rules.set(name, out); return out;
}
const MAYBE_NO = at(DENIED, (m) => ({ t: "denied", w: m[0] }));
/** The words of one part, each run of them with what it means, always the longest run that means something; null as soon as one word is unknown. */
function read(name: string, text: string, denied = false): Tok[] | null {
  const out: Tok[] = [], w = text.split(" ").filter((x) => x && !/^(?:a|an|the)$/.test(x)), all = denied ? [...rulesOf(name), MAYBE_NO] : rulesOf(name);
  next: for (let i = 0; i < w.length;) {
    for (let n = Math.min(9, w.length - i); n > 0; n--) { const run = w.slice(i, i + n).join(" "); for (const [re, f] of all) { const m = re.exec(run); if (m) { out.push(f(m)); i += n; continue next; } } }
    return null;
  }
  return out;
}

// ---- places
const ANGLE = (d: Dir, eye: Eye) => { const nose = eye === "od" ? 90 : 270, side = (v: number) => (nose === 90 ? v : 360 - v) % 360; return { s: 0, i: 180, n: nose, t: 360 - nose, sn: side(45), in: side(135), it: side(225), st: side(315) }[d]; };
const turn = (a: number, b: number) => { const d = Math.abs(a - b) % 360; return d > 180 ? 360 - d : d; };
/** Two places said in a row ("superotemporal at 10 o'clock") have to be the same one: in the other eye 10 o'clock is superonasal. */
function joinPlaces(a: Place, b: Place, eye: Eye): Place | null {
  const [d, x] = a.dir ? [a, b] : [b, a];
  if (!d.dir || !(x.clock || x.range) || d.clock || d.range) return null;
  const mid = x.range ? [x.range[0] * 30 + (((x.range[1] - x.range[0] + 12) % 12) * 30) / 2] : x.clock!.map((h) => h * 30);
  return mid.every((m) => turn(m, ANGLE(d.dir!, eye)) <= 45) ? x : null;
}
const badPlace = (p: Place) => !!p.clock?.some(Number.isNaN) || (!!p.range && (p.range.some(Number.isNaN) || ((p.range[1] - p.range[0] + 12) % 12) >= 6 || p.range[0] === p.range[1]));      // "12 to 6" may go round either side
function spotsOf(p: Place, f: Finding, F: Field, eye: Eye): At[] | null {
  const kind = (["clock", "range", "dir", "whole", "central"] as const).find((k) => p[k])!;
  if (badPlace(p) || (f.only && !f.only.includes(kind)) || !f.shape) return null;
  const [r0, r1] = f.id === "ppa" ? [15, 21] : f.own?.kind === "whole" ? [f.own.r0, f.own.r1] : F.r, part = (from: number, to: number): At => ({ kind: "part", from: (from + 360) % 360, to: (to + 360) % 360, r0, r1 });
  if (kind === "range") return [part(p.range![0] * 30, p.range![1] * 30)];
  if (kind === "clock") return p.clock!.map((h) => f.kind === "spot" ? { kind: "spot", a: h * 30, r: F.spot } : part(h * 30 - 14, h * 30 + 14));
  if (kind === "dir") { if (f.dirs) return f.dirs.includes(p.dir!) ? [{ kind: "spot", a: ANGLE(p.dir!, eye), r: F.spot }] : null; const a = ANGLE(p.dir!, eye); return [part(a - 42, a + 42)]; }
  if (kind === "whole") return f.kind === "area" ? [{ kind: "whole", r0, r1 }] : null;
  if (![FIELDS.cornea, FIELDS.lens, FIELDS.macula].includes(F)) return null;      // the middle of the periphery is no place
  return F === FIELDS.lens ? (f.own ? [f.own] : null) : f.own?.kind === "own" ? [f.own] : f.kind === "spot" ? [{ kind: "spot", a: 0, r: 0 }] : [{ kind: "whole", r0: 0, r1: F === FIELDS.cornea ? 16 : 11 }];
}

// ---- one part of a field: "2+ nuclear sclerosis and trace psc", "horseshoe tear at 10 oclock"
type Item = { f?: Finding; cup?: number; places: Place[]; level: number; plural: boolean; many: boolean };
/** Every way to read the part as findings with their places; the place may stand before or behind; on both sides only if it is the same one. */
function readings(toks: Tok[], eye: Eye): Item[][] {
  const out: Item[][] = []; if (toks.length > 20) return out;      // a list that long is read by nobody, and trying every way to cut it would freeze the page
  const places = (i: number): [Place[], number][] => {      // place (place)? (and place)*
    if (toks[i]?.t !== "place") return [];
    let p = toks[i].p!, j = i + 1; const k = toks[j]?.t === "join" ? j + 1 : j;
    if (toks[k]?.t === "place") { const both = joinPlaces(p, toks[k].p!, eye); if (!both) return []; p = both; j = k + 1; }
    const ends: [Place[], number][] = [[[p], j]];
    if (toks[j]?.t === "and") for (const [more, e] of places(toks[j + 1]?.t === "join" ? j + 2 : j + 1)) ends.push([[p, ...more], e]);
    return ends;
  };
  const soft = (i: number) => { let j = i; while (["grade", "size", "soft", "here", "many", "normal", "same"].includes(toks[j]?.t)) j++; return j; };
  const level = (a: number, b: number) => { const g = toks.slice(a, b).filter((x) => x.t === "grade"); return g.length > 1 ? NaN : g[0]?.level ?? 2; };
  const item = (i: number): [Item, number][] => {
    const found: [Item, number][] = [], a = soft(i);
    const from = (start: number, before: Place[]) => {
      const m = soft(start), x = toks[m]; if (x?.t !== "find" && x?.t !== "cup") return;
      const e = soft(m + 1), make = (end: number, pl: Place[]): [Item, number] => [{ f: x.f, cup: x.cup, places: pl, level: level(i, end), plural: !!x.plural, many: toks.slice(i, end).some((y) => y.t === "many") }, end];
      found.push(make(e, before));
      for (const [pl, end] of places(toks[e]?.t === "join" ? e + 1 : e)) {
        if (!before.length) found.push(make(soft(end), pl));
        else if (before.length === 1 && pl.length === 1) { const both = joinPlaces(before[0], pl[0], eye); if (both) found.push(make(soft(end), [both])); } }      // "superotemporal tear at 10 o'clock"
    };
    from(i, []); for (const [pl, end] of places(a)) from(end, pl);
    return found;
  };
  const go = (i: number, so: Item[]) => { if (out.length < 2) for (const [it, e] of item(i)) { if (e === toks.length) out.push([...so, it]); else if (toks[e]?.t === "and") go(e + 1, [...so, it]); } };
  go(0, []); return out;
}

const clean = (s: string) => s.toLowerCase().normalize("NFKC").replace(/[’‘`´]/g, "'").replace(/[–—−]/g, "-").replace(/o ?'? ?clock/g, "oclock").replace(/\bhaem/g, "hem").replace(/\bhemorrhagic\b/g, "\u0000")
  .replace(/\b(one|two|three|four) ?(?:plus\b|\+)/g, (_, w) => ({ one: "1", two: "2", three: "3", four: "4" } as any)[w] + "+").replace(/\b([1-4]) plus\b(?! ?\d)/g, "$1+").replace(/\b([1-4]) \+(?! ?\d)/g, "$1+").replace(/(?<=[1-4]\+)(?=[a-z])/g, " ").replace(/&/g, " and ").replace(/(?<=[a-z])-(?=[a-z])/g, " ")
  .replace(/\bthin ((?:super|infer)[a-z]*(?: temporal| nasal)?|nasal|temporal) rim\b/g, "$1 rim thinning").replace(/\bat (\d{1,2}:(?:00|30))(?! ?(?:oclock|to|-|and))/g, "at $1 oclock").replace(/\s+/g, " ").trim();

const pad = (to: string) => (m: string) => to.padEnd(m.length);      // what is replaced keeps its length, so that every part knows where it stands in the field
/** The parts of a field: cut at . ; , and a new line, and where "with", "no" or "without" begins something else. \u0001 = a comma inside a list of hours ("at 3, 6 and 9 o'clock"), \u0002 = a line that goes on below. */
function partsOf(text: string) {
  const s = text.replace(/(?<=\d\s*),(?=\s*(?:\d{1,2}\s*(?:,\s*and|,)\s*)*\d{1,2}\s*,?\s*and\s+\d{1,2}\s*o.?\s?clock)/gi, "\u0001").replace(/(?<=\d\s*),(?=\s*and\s+\d{1,2}\s*o.?\s?clock)/gi, "\u0001").replace(/(?<=\b(?:or|nor|and|no|with|without|at|in)[^\S\n]*)\n/gi, "\u0002")
    .replace(/\band\s+no\b/gi, pad(", no")).replace(/\bwith(?:out(?!\s+pressure)|\s+no)\b/gi, pad(", no")).replace(/,?\s*\bwith\s(?!\s*scleral)/gi, pad(",")).replace(/(?<=[^\s,.;])\s(?=no\b)/gi, ",");
  const out: { from: number; to: number; text: string; sep: string }[] = [];
  for (const m of s.matchAll(/(?:[^.;,\n]|\.(?=\d))+|[.;,\n]/g)) {
    if (/^[.;,\n]$/.test(m[0])) { const last = out[out.length - 1]; if (last && last.sep !== ",") last.sep = m[0]; continue; }
    if (!m[0].trim()) continue;
    const from = m.index! + m[0].length - m[0].trimStart().length; out.push({ from, to: m.index! + m[0].trimEnd().length, text: clean(m[0].replace(/\u0001( and)?/g, " and ").replace(/\u0002/g, " ")), sep: "" });
  }
  return out;
}
/** Only the names of findings, joined by "or": "no holes or tears". A grade, a place, "new", "large" or a second finding behind the denied one ("no cell 1+ flare") says more than a denial. */
const onlyDenied = (toks: Tok[]) => toks.filter((x) => x.t !== "here").every((x, i, all) => (i % 2 ? x.t === "or" && i < all.length - 1 : x.t === "denied" || x.t === "find")) && toks.some((x) => x.t === "denied" || x.t === "find");

/** One field of one eye: what of it can be drawn, and whether anything said in it cannot. */
function field(name: string, text: string, eye: Eye): { marks: Omit<Mark, "n">[]; left: boolean } {
  const F = FIELDS[name], none = { marks: [], left: true };
  if (text.length > 600) return none;
  const parts = partsOf(text); if (!parts.length) return { marks: [], left: false };
  const marks: Omit<Mark, "n">[] = [], not = new Set<string>(), normal: string[] = [], against = new Set<string>(); let left = false, cups = 0, bare: { it: Item; from: number; left: boolean } | null = null, denying = false, same = false, denied = false;
  for (let i = 0; i < parts.length; i++) {
    const { from, to, text: t } = parts[i], open = i > 0 && parts[i - 1].sep === ","; let start = from;
    if (!open) denying = false;
    if (/\b[1-4]\+ ?\d{1,2}(?::\d\d)? ?oclock/.test(t)) return none;      // "4+ 6 o'clock": a grade, or two hours?
    const no = /^(?:no evidence of|no|negative for) (.+?)(?: (?:seen|noted|present))?(?: on (?:scleral )?depression)?$/.exec(t);
    if (no) {
      // "no holes, tears, or detachment": the list ends with "or"; without one nobody knows where the "no" ends
      let end = i; for (let j = i; parts[j]?.sep === "," && parts[j + 1]; j++) if (/^(?:or|nor) /.test(parts[j + 1].text)) { end = j + 1; break; } else { const more = read(name, parts[j + 1].text, true); if (!more || !onlyDenied(more)) break; }
      for (let j = i; j <= end; j++) {
        const toks = read(name, (j === i ? no[1] : parts[j].text.replace(/^(?:or|nor) /, "")).replace(/\//g, " or "), true);
        if (!toks || !onlyDenied(toks)) return none;
        for (const x of toks) { if (x.f) not.add(x.f.id); if (x.w && /break/.test(x.w)) { not.add("tear"); not.add("hole"); } }
      }
      i = end; denying = denied = true; bare = null; continue;
    }
    const toks = read(name, t); if (!toks || toks.some((x) => x.t === "or")) return none;
    for (const x of toks) { if (x.t === "normal") normal.push(x.w!); if (x.t === "same") same = true; }
    if (toks.every((x) => ["normal", "same", "soft", "here"].includes(x.t))) { bare = null; if (!toks.some((x) => x.t === "normal" || x.t === "same")) return none; continue; }
    if (denying) return none;      // "no fluid, drusen": denied as well, or there?
    let all = readings(toks, eye);
    // the place behind a comma: "scar, central"
    if (!all.length && bare && open) {
      const body = toks[0].t === "join" ? toks.slice(1) : toks, both = readings([{ t: "find", f: bare.it.f }, ...body], eye).filter((r) => r.length === 1 && r[0].places.length);
      if (both.length === 1) { all = [[{ ...bare.it, places: both[0][0].places }]]; left = bare.left; start = bare.from; if (bare.it.f!.own) marks.pop(); }
    }
    if (all.length !== 1) return none;      // two ways to read it, or none
    bare = null;
    const free = (it: Item) => !!it.f?.shape && !it.places.length && !(it.f.only && !it.f.only.length);      // it could have a place, and none stands at it
    if (all[0].length > 1 && all[0].some((it) => it.places.length) && all[0].some(free)) return none;      // "temporal drusen and hemorrhage": both temporal?
    for (const it of all[0]) {
      const words = { from: start, to, say: text.slice(start, to) };
      if (Number.isNaN(it.level)) return none;
      if (it.cup !== undefined) { if (++cups > 1 || it.places.length || !(it.cup > 0 && it.cup <= 1)) return none; marks.push({ view: F.view, field: name, id: "cup", shape: "cup", ...words, at: own(), level: 2, cup: it.cup }); continue; }
      const f = it.f!, ats: At[] = [], before: boolean = left;
      if (!f.shape) { if (it.places.some(badPlace)) return none; left = true; continue; }
      if (!it.places.length) { if (f.own) ats.push(f.own); else { left = true; if (all[0].length === 1) bare = { it, from, left: before }; continue; } }
      for (const p of it.places) { const got = spotsOf(p, f, F, eye); if (!got) return none; ats.push(...got); }
      if (!it.places.length && f.own && all[0].length === 1) bare = { it, from, left: before };
      if (f.kind === "spot" && (it.many || (it.plural && ats.length < 2))) return none;      // "several tears superiorly": how many, and where, nobody can draw
      if (f.not) against.add(f.not);
      for (const at of ats) marks.push({ view: F.view, field: name, id: f.id, shape: f.shape, ...words, at, level: it.level, ...(f.kind === "spot" && at.kind === "part" ? { outline: true as const } : {}) });
    }
  }
  if (marks.some((m) => not.has(m.id)) || [...against].some((re) => normal.some((w) => new RegExp(re).test(w)))) return none;      // "horseshoe tear at 10, no tear"; "superior detachment, attached"
  if (same && !marks.length && !normal.length && !denied) left = true;      // "stable": as what?
  if (name === "lens" && !marks.some((m) => m.id === "iol") && normal.some((w) => /capsule|position|center|place|bag/.test(w))) left = true;      // an implant nobody named
  return { marks, left };
}

/** The drawing of one eye from that eye's own fields. `words`: fields that say something the drawing does not show. */
export function draw(findings: Record<string, unknown> | null | undefined, eye: Eye): Drawing {
  const marks: Mark[] = [], words: string[] = [];
  for (const name of DRAWN) {
    const text = findings?.[`${name}_${eye}`]; if (typeof text !== "string" || !text.trim()) continue;
    const got = field(name, text, eye);
    for (const m of got.marks) { const same = marks.find((x) => x.field === name && x.from === m.from && x.to === m.to); marks.push({ ...m, n: same?.n ?? Math.max(0, ...marks.map((x) => x.n)) + 1 }); }      // the same words, two places: one number
    if (got.left) words.push(name);
  }
  return { marks, words };
}

/** What stands where the exam is read: a cup size alone is not worth a picture (its number says it), it is drawn when there is a picture of that side of the eye anyway. */
export const worth = (d: Drawing, view: View) => d.marks.some((m) => m.view === view && m.id !== "cup");

// ---- where that is in the picture: units of the drawing, 0,0 = the middle of it
const DISC = 42;      // the optic disc lies on the side of the nose: on the right of a right eye, on the left of a left one
export const centre = (field: string, eye: Eye) => ({ x: field === "optic_nerve" ? (eye === "od" ? DISC : -DISC) : 0, y: 0 });
export const point = (field: string, eye: Eye, a: number, r: number) => { const c = centre(field, eye), t = (a * Math.PI) / 180; return { x: c.x + r * Math.sin(t), y: c.y - r * Math.cos(t) }; };
/** How far round a part goes, clockwise. */
export const spanOf = (at: { from: number; to: number }) => (at.to - at.from + 360) % 360;
/** The middle of a mark: what its number points to. */
export function middle(m: Mark, eye: Eye) {
  const own = centre(m.field, eye);
  if (m.at.kind === "spot") return point(m.field, eye, m.at.a, m.at.r);
  if (m.at.kind === "part") return point(m.field, eye, m.at.from + spanOf(m.at) / 2, (m.at.r0 + m.at.r1) / 2);
  return m.shape === "level" || m.shape === "bloodlevel" ? point(m.field, eye, 180, 38) : m.at.kind === "whole" && m.at.r0 > 0 ? point(m.field, eye, 135, (m.at.r0 + m.at.r1) / 2) : own;
}
/** Where the numbers stand, on a ring around the eye, each as near to its mark as the others allow. */
export function numbers(marks: Mark[], eye: Eye, ring: number) {
  const GAP = Math.min(17, 360 / (marks.length + 1)), all = marks.map((m) => { const p = middle(m, eye), far = Math.hypot(p.x, p.y); return { m, p, a: far < 4 ? 125 : (Math.atan2(p.x, -p.y) * 180 / Math.PI + 360) % 360 }; }).sort((x, y) => x.a - y.a || x.m.n - y.m.n);
  // the circle is opened at its widest gap, so that pushing two numbers apart can never send one past its neighbour
  let cut = 0, widest = -1; all.forEach((x, i) => { const gap = (x.a - all[(i || all.length) - 1].a + 360) % 360; if (gap > widest) { widest = gap; cut = i; } });
  for (const x of all.splice(0, cut)) all.push({ ...x, a: x.a + 360 });
  for (let again = 0, moved = true; moved && again < 400; again++) { moved = false; for (let i = 1; i < all.length; i++) { const d = all[i].a - all[i - 1].a; if (d < GAP - .01) { all[i].a += (GAP - d) / 2; all[i - 1].a -= (GAP - d) / 2; moved = true; } } }
  return all.map(({ m, p, a }) => ({ n: m.n, m, p, at: { x: ring * Math.sin(a * Math.PI / 180), y: -ring * Math.cos(a * Math.PI / 180) } }));
}
