// The special exams as they are written in every eye clinic: how the eyes stand in each direction of gaze, the eyelids in millimeters, the shape of the cornea, the
// numbers before laser vision correction. Two texts are read: what the physician dictated (test_results) and what was typed into boxes (special_tests).
//
// A WRONG EYE OR A WRONG DIRECTION IS THE FAULT THAT HARMS, a missing number costs a glance. So the grammar is closed: a sentence gives numbers only when EVERY word of it
// is known and each number has exactly one place. Else the whole sentence stays words and is named (`left`). To understand more add a word or a name, never skip an unknown one.
// "Right gaze" and "head tilt right" are where the patient looks, never an eye. Nothing is judged here.
// Pure: no React, no clock. e2e/special_unit.mjs (random exams whose numbers are known).

export type Eye = "od" | "os";
export type Worn = "cc" | "sc" | "";                    // with glasses, without, not said
export const PLACES = { upright: "Up and right", up: "Up", upleft: "Up and left", right: "Right gaze", D: "Distance", left: "Left gaze", downright: "Down and right", down: "Down", downleft: "Down and left", N: "Near", tiltright: "Head tilted right", tiltleft: "Head tilted left" } as const;
export type Place = keyof typeof PLACES;
export type Grid = { worn: Worn; at: Partial<Record<Place, string>>; /** "straight ahead" was said, not "distance" */ primary?: boolean };
export type Group = "child" | "lids" | "cornea" | "laser";
/** name, group, unit, what a value looks like. `both`: one number may stand for both eyes together. */
type Row = { name: string; group: Group; unit?: string; rx: string; value?: string; both?: boolean };
const NUM = "\\d+(?:\\.\\d+)?|\\.\\d+";
export const ROWS: Record<string, Row> = {
  fix: { name: "Looks at a target", group: "child", rx: "vision|fixation", value: "CSNM|CSUM|CSM|CUSUM|F&F" },
  stereo: { name: "Depth vision (stereo)", group: "child", unit: "seconds", rx: "stereo(?:psis|acuity)?(?: test(?:ing)?)?|titmus|randot", value: `${NUM}|none|nil|absent`, both: true },
  ioo: { name: "Inferior oblique", group: "child", rx: "inferior obliques? (?:overaction|overacts|overacting)|IO overaction|IOOA", value: "[+]?[1-4](?: ?(?:\\+|plus))?|trace" },
  soo: { name: "Superior oblique", group: "child", rx: "superior obliques? (?:overaction|overacts|overacting)|SO overaction|SOOA", value: "[+]?[1-4](?: ?(?:\\+|plus))?|trace" },
  mrd1: { name: "MRD1", group: "lids", unit: "mm", rx: "mrd[- ]?1|(?:upper )?margin(?:al)?(?: to)? reflex distance 1", value: `[-−+]?(?:${NUM})|(?:minus|negative) (?:${NUM})` },
  mrd2: { name: "MRD2", group: "lids", unit: "mm", rx: "mrd[- ]?2", value: NUM },
  fissure: { name: "Lid opening", group: "lids", unit: "mm", rx: "(?:vertical )?palpebral fissures?(?: height)?", value: NUM },
  levator: { name: "Levator function", group: "lids", unit: "mm", rx: "levator(?: function| excursion)?|lf", value: NUM },
  crease: { name: "Lid crease", group: "lids", unit: "mm", rx: "(?:(?:upper )?(?:eye)?lid )creases?(?: height)?", value: NUM },
  lag: { name: "Gap when closed", group: "lids", unit: "mm", rx: "lagophthalmos", value: `${NUM}|none|absent` },
  hertel: { name: "Hertel", group: "lids", unit: "mm", rx: "hertel(?: exophthalmometry)?|exophthalmometry", value: NUM },
  k: { name: "Curvature (K)", group: "cornea", unit: "D", rx: "(?:auto)?keratometry|k readings?|(?:sim(?:ulated)? )?ks|sim(?:ulated)? k", value: `(?:${NUM}) ?(?:/|by) ?(?:${NUM})(?: ?(?:@|at|x|axis) ?\\d{1,3})?` },
  kmax: { name: "Steepest point (K max)", group: "cornea", unit: "D", rx: "k[- ]?max", value: NUM },
  cct: { name: "Thickness", group: "cornea", unit: "µm", rx: "pachymetry|pachs?|(?:central )?corneal thickness|cct", value: "\\d{3}" },
  cells: { name: "Inner cells", group: "cornea", unit: "per mm²", rx: "endothelial (?:cell )?(?:counts?|density)|(?:endothelial )?cell (?:count|density)|ecd", value: "\\d{3,4}" },
  schirmer: { name: "Schirmer", group: "cornea", unit: "mm", rx: "schirmer'?s?(?: test(?:ing)?)?", value: NUM },
  tbut: { name: "Tear break-up", group: "cornea", unit: "seconds", rx: "tbut|tear (?:film )?break[- ]?up(?: time)?", value: NUM },
  osm: { name: "Tear osmolarity", group: "cornea", rx: "(?:tear )?osmolarity", value: "\\d{3}" },
  oxford: { name: "Staining (Oxford)", group: "cornea", rx: "oxford(?: staining)?(?: grad(?:e|ing)| score| scale)?", value: "[0-5]" },
  flap: { name: "Flap", group: "laser", unit: "µm", rx: "(?:lasik |corneal )?(?:flap|cap)(?: thickness)?", value: "\\d{2,3}", both: true },
  ablation: { name: "Ablation", group: "laser", unit: "µm", rx: "ablation(?: depth)?|lenticule(?: thickness)?", value: "\\d{1,3}" },
  bed: { name: "Remaining bed, as said", group: "laser", unit: "µm", rx: "residual (?:stromal )?bed|rsb", value: "\\d{3}" },
  zone: { name: "Optical zone", group: "laser", unit: "mm", rx: "(?:treatment )?optical zone|oz", value: NUM, both: true },
  pupil: { name: "Pupil in the dark", group: "laser", unit: "mm", rx: "(?:dark|scotopic|mesopic) pupils?(?: size)?", value: NUM, both: true },
};
export type Key = keyof typeof ROWS;
export type Pair = { od?: string; os?: string };
export type Read = { grids: Grid[]; rows: Record<string, Pair>; /** one line each: the dominant eye, contact lenses out, a V pattern */ notes: string[]; /** sentences that speak of these exams and were not understood */ left: string[]; /** sentences that name none of these exams */ other: string[] };

// ---- words
const SAID: [RegExp, string][] = [      // one way of writing, before a sentence is cut at its commas
  [/’/g, "'"], [/[−–]/g, "-"],
  [/\bcentral,? steady,?(?: and| but)? (?:not maintained|unmaintained)\b/gi, "CSNM"], [/\bcentral,? steady,?(?: and)? maintained\b/gi, "CSM"],
  [/\bfix(?:es|ates|ing)? (?:and|&) follow(?:s|ing)?(?: well)?\b|\bF ?& ?F\b/gi, "F&F"],
];
const DEV: [RegExp, string][] = [      // the long names, then the short ones (capitals only). First one that fits.
  [/^intermittent (?:(right|left|alternating) )?esotropia\b/i, "E(T)"], [/^intermittent (?:(right|left|alternating) )?exotropia\b/i, "X(T)"],
  [/^(?:(right|left|alternating) )?esotropia\b/i, "ET"], [/^(?:(right|left|alternating) )?exotropia\b/i, "XT"],
  [/^esophoria\b/i, "E"], [/^exophoria\b/i, "X"],
  [/^(right|left) hypertropia\b/i, "HT"], [/^(right|left) hypotropia\b/i, "HypoT"], [/^(right|left) hyperphoria\b/i, "H"],
  [/^([RLA])?\(?E\(T\)\)?'?(?![\w(])/, "E(T)"], [/^([RLA])?\(?X\(T\)\)?'?(?![\w(])/, "X(T)"], [/^([RLA])?ET'?(?![\w(])/, "ET"], [/^([RLA])?XT'?(?![\w(])/, "XT"], [/^EP(?!\w)/, "E"], [/^XP(?!\w)/, "X"], [/^eso(?:deviation)?\b/i, "Eso"], [/^exo(?:deviation)?\b/i, "Exo"], [/^E'?(?= ?\d)/, "E"], [/^X'?(?= ?\d)/, "X"],
  [/^([RL])HT(?![\w(])/, "HT"], [/^([RL])H(?:YPO|ypo)T(?![\w(])/, "HypoT"], [/^([RL])HoT(?![\w(])/, "HypoT"],
];
const ORTHO = /^(?:ortho(?:tropi[ac]|phori[ac])?|straight)\b/i;
const PLACE: [RegExp, Place][] = [
  [/^up(?: and|-and-)? ?(?:to the )?right(?: gaze)?\b(?! hyp)/i, "upright"], [/^up(?: and|-and-)? ?(?:to the )?left(?: gaze)?\b(?! hyp)/i, "upleft"], [/^down(?: and|-and-)? ?(?:to the )?right(?: gaze)?\b(?! hyp)/i, "downright"], [/^down(?: and|-and-)? ?(?:to the )?left(?: gaze)?\b(?! hyp)/i, "downleft"],
  [/^(?:head )?tilt(?:ed)?(?: to)?(?: the)? right\b|^right (?:head )?tilt\b/i, "tiltright"], [/^(?:head )?tilt(?:ed)?(?: to)?(?: the)? left\b|^left (?:head )?tilt\b/i, "tiltleft"],
  [/^right (?:lateral )?gaze\b|^gaze (?:to the )?right\b/i, "right"], [/^left (?:lateral )?gaze\b|^gaze (?:to the )?left\b/i, "left"], [/^up ?gaze\b/i, "up"], [/^down ?gaze\b/i, "down"],
  [/^(?:primary(?: (?:gaze|position))?|straight ahead)\b/i, "D"], [/^distance\b|^D(?![\w'])/, "D"], [/^distance\b/i, "D"], [/^near\b|^N(?![\w])'?/, "N"], [/^near\b/i, "N"],
];
const WORN: [RegExp, Worn][] = [[/^with(?: (?:his|her|the|full))? (?:correction|glasses)\b|^cc(?!\w)/i, "cc"], [/^without(?: (?:his|her|the|any))? (?:correction|glasses)\b|^sc(?!\w)/i, "sc"]];
/** "Without glasses.", "She took them off.", "Now without.": a sentence that only says whether the glasses were on, for the numbers behind it. */
const wears = (s: string): Worn | null | undefined => {
  const t = s.replace(/[.:\s]+$/, ""), n = t.split(/\s+/).length; if (n > 7 || /\d/.test(t) || !/\b(?:glasses|specs|spectacles|correction|contacts|bifocals?|them (?:on|off)|without|cc|sc)\b/i.test(t)) return undefined;
  return /^(?:now |then |still )?(?:with(?: (?:his|her|the|full))? (?:correction|glasses|specs)(?: on)?|(?:glasses|specs) on|cc)$/i.test(t) ? "cc" : /^(?:now |then )?(?:without(?: (?:his|her|the|any))?(?: (?:correction|glasses|specs))?|(?:glasses|specs) off|sc|(?:he|she|they)?,? ?took (?:them|(?:the|his|her) glasses) off)$/i.test(t) ? "sc" : null;
};
/** "Before surgery.", "Last time.", "Planned.": what stands behind it is not what was measured today. */
const NOT_NOW = /\b(?:before|pre-?op\w*|prior|previous\w*|last|ago|old|earlier|outside|history|plan(?:ned)?|target|goal|expected|was|were|mother|father|sister|brother|sibling|twin|yesterday)\b/i;
const SMALL = /^(?:at|in|on|by|is|are|the|measures?|measured|measuring|shows?|of|testing|today|eye alignment|alignment|strabismus exam|sensorimotor exam|(?:alternate |prism |simultaneous )*(?:cover(?:[- ]uncover)?|and) tests?|prism (?:diopters?|and)|prisms?|diopters?|pd|for)\b|^[∆Δ:]/i;
const UNIT = /^(?:mm(?: of (?:mercury|wetting))?|millimeters?|microns?|µm|um|seconds?|sec|diopters?|d|cells?|per square millimeter|arc ?seconds?|seconds of arc|of arc|is|are|at|of|the|in|on|measures?|measured|today|only|grade|thickness|planned|for|:)(?![\w])|^[:"]/i;
const EYE: [RegExp, Eye | "ou"][] = [[/^(?:(?:the )?right(?: eye| lid| upper lid| side)?|od)(?! ?(?:gaze|tilt|head))\b/i, "od"], [/^(?:(?:the )?left(?: eye| lid| upper lid| side)?|os)(?! ?(?:gaze|tilt|head))\b/i, "os"], [/^(?:both(?: eyes)?|each eye|ou|bilateral(?:ly)?)\b/i, "ou"]];
const ALIGNED = new RegExp("\\b(?:eso|exo)\\b(?= \\d)|\\b(?:right|left) (?:hyper|hypo|ht|hypot)\\b|(?:eso|exo|hyper|hypo)(?:tropi|phori)|\\bortho|\\b(?:right|left|up|down|lateral) ?gaze|\\b(?:head[- ]?)?tilt(?:ed)? (?:to )?(?:the )?(?:right|left)|\\bhead[- ]?tilt|\\bcover tests?|\\balignment\\b", "i"), SHORT = /(?<![\w(])[RLA]?\(?[EX]\(?T\)?'?(?![\w)])|(?<!\w)[RL]H(?:ypo|YPO|o)?T(?!\w)|(?<!\w)DVD(?!\w)|(?<![\w/(])[EX]'?(?= ?\d{1,2}(?!\d))/;
const NAME = Object.entries(ROWS).map(([k, r]) => [k, new RegExp(`^(?:${r.rx})(?![\\w])`, "i"), new RegExp(`^(?:${r.value ?? NUM})(?![\\w.]*\\d)(?!\\w)`, "i")] as const);
const ABOUT = new RegExp(`(?<!\\w)(?:${Object.values(ROWS).filter((r) => r !== ROWS.fix).map((r) => r.rx).join("|")}|CSN?M|CSUM|CUSUM|F&F|mrd)(?!\\w)`, "i");

type Cell = { place: Place; v: string; primary: boolean; worn: Worn };
/** One sentence about how the eyes stand, or null when one word of it is not known or a number has no sure place. */
function aligned(s: string, before: { dev: string | null; worn: Worn }): { cells: Cell[]; dev: string | null; worn: Worn } | null {
  const cells: Cell[] = []; let dev = before.dev, worn: Worn | null = null, said = 0, last: Worn | null = null; const wornAt: boolean[] = [];
  for (const chunk of s.replace(/[.\s]+$/, "").split(/\s*[,;]\s*/).filter(Boolean)) {
    type Part = { vs: string[]; ps: Place[]; primary: boolean; order: string; named: boolean };
    const fresh = (): Part => ({ vs: [], ps: [], primary: false, order: "", named: false }), parts: Part[] = [fresh()];
    let t = chunk, own: string | null = null, first = true, prime = false;      // prime: "ET' 30" is at near
    while ((t = t.trim())) {
      const p = parts[parts.length - 1]; let m: RegExpMatchArray | null, hit = false;
      for (const [rx, w] of WORN) if (!hit && (m = t.match(rx))) { wornAt.push(first); said++; last = w; if (first) worn = w; t = t.slice(m[0].length); hit = true; }
      if (hit) { first = false; continue; }
      // a place comes before a deviation: "right gaze" begins like "right hypertropia"
      for (const [rx, w] of PLACE) if (!hit && (m = t.match(rx))) { p.ps.push(w); p.order += "P"; if (/^(?:primary|straight)/i.test(m[0])) p.primary = true; t = t.slice(m[0].length); hit = true; }
      if (hit) { first = false; continue; }
      if ((m = t.match(ORTHO))) { p.vs.push("ortho"); p.named = true; p.order += "V"; own = null; t = t.slice(m[0].length); first = false; continue; }
      for (const [rx, w] of DEV) if (!hit && (m = t.match(rx))) {
        if (own) return null;                          // "ET XT 20"
        const side = m[1]?.[0].toUpperCase() ?? ""; own = side + w; if (m[0].endsWith("'")) prime = true; t = t.slice(m[0].length); hit = true;
      }
      if (hit) { first = false; continue; }
      if ((m = t.match(/^\d{1,3}(?:\.\d)?(?![\w.]*\d)(?: ?(?:pd|[∆Δ]|prisms?(?: diopters?)?)(?!\w))?/i))) {
        const d: string | null = own ?? dev; if (!d || d === "ortho") return null;
        if (own) { dev = own; p.named = true; } own = null;
        p.vs.push(`${d} ${parseFloat(m[0])}`); p.order += "V"; t = t.slice(m[0].length); first = false; continue;
      }
      if ((m = t.match(/^(?:and|&|\/)(?!\w)/i))) { parts.push(fresh()); t = t.slice(m[0].length); first = false; continue; }
      if ((m = t.match(SMALL))) { t = t.slice(m[0].length); continue; }
      return null;
    }
    if (own) return null;                              // a name without a number
    if (/\b(?:up|down)gaze and (?:to the )?(?:right|left)\b(?! gaze)/i.test(chunk)) return null;      // the corner, or two directions?
    if (prime) { if (parts.length > 1 || parts[0].ps.some((x) => x !== "N")) return null; if (!parts[0].ps.length) { parts[0].ps.push("N"); parts[0].order += "P"; } }
    // "25 at distance and near", "ET 20 and LHT 4 in right gaze"
    const whole: Part[] = [];
    for (const p of parts) {
      const was = whole[whole.length - 1];
      if (!p.vs.length && !p.ps.length) { if (parts.length > 1) return null; continue; }
      if (!p.vs.length && was?.vs.length && was.order.endsWith("P")) { was.ps.push(...p.ps); continue; }
      if (was && was.vs.length && !was.ps.length) { if (!was.named || !p.named || !p.ps.length) return null; was.vs.push(...p.vs); was.ps.push(...p.ps); was.primary = p.primary; continue; }
      whole.push(p);
    }
    for (const p of whole) {
      if (!p.vs.length || !/^(?:P+V+|V+P+|V+)$/.test(p.order) || p.vs.length > 1 && !p.named) return null;
      if (!p.ps.length) return null;                   // "ET 25": in which direction, at which distance?
      for (const place of p.ps) cells.push({ place, v: [...new Set(p.vs)].join(", "), primary: p.primary, worn: worn ?? "" });
    }
  }
  if (!cells.length) return null;
  if (said > 1 && wornAt.some((f) => !f)) return null; // "20 with glasses, 40 without": only when each stands in front of its numbers
  if (said === 1) for (const c of cells) c.worn = last!;      // "ET 25 at distance, 30 at near with correction" speaks of all of them
  if (!said) for (const c of cells) c.worn = before.worn;     // goes on from the sentence before
  return { cells, dev, worn: said ? last! : before.worn };
}

/** One sentence of names, numbers and eyes: "MRD1 1 right, 4 left, levator function 13 right and 15 left", or null. */
function measured(s: string): [string, Pair][] | null {
  // one eye, said once and last ("MRD1 1, levator function 12, right eye"), is the eye of all of it
  const tail = s.match(/^(.*\d.*?|.*\b(?:none|CSN?M|CSUM|CUSUM|F&F|trace)),\s*((?:the )?(?:right|left) eye|both eyes|od|os|ou)[.\s]*$/i);
  if (tail && !EYE.some(([rx]) => new RegExp(rx.source.slice(1), "i").test(tail[1]) && /\b(?:right|left|both|each|od|os|ou|bilateral(?:ly)?)\b/i.test(tail[1]))) {
    const e = EYE.find(([rx]) => rx.test(tail[2]))![1], all: [string, Pair][] = [];
    for (const x of tail[1].split(/\s*[,;]\s*/)) { const one = measured(`${x} both eyes`); if (!one || one.length !== 1 || all.some(([k]) => k === one[0][0])) return null; const v = one[0][1].od; all.push([one[0][0], e === "ou" ? { od: v, os: v } : { [e]: v }]); }
    return all;
  }
  const out: Record<string, Pair> = {}; let key: string | null = null, head: Eye | "ou" | null = null, none = false;
  const eyesAhead = /^(?:the )?(?:right|left|both|od|os|ou)(?: eyes?)?[,:]? (?!and\b)(?=[a-z])/i.test(s) && !/^(?:right|left) (?:eye )?(?:is )?domina/i.test(s);      // "Right eye MRD1 1, levator 13, left eye MRD1 4"
  const put = (k: string, e: Eye | "ou", v: string) => { for (const x of e === "ou" ? ["od", "os"] as const : [e]) { if (out[k]?.[x] !== undefined && out[k][x] !== v) return false; (out[k] ??= {})[x] = v; } return true; };
  const loose: [string, string][] = [];
  for (const chunk of s.replace(/[.\s]+$/, "").split(/\s*[,;]\s*/).filter(Boolean)) {
    const seq: ({ e: Eye | "ou" } | { v: string })[] = []; let t = chunk, named = false;
    while ((t = t.trim())) {
      let m: RegExpMatchArray | null, hit = false;
      for (const [k, rx] of NAME) if (!hit && (m = t.match(rx))) { if (named || seq.some((x) => "v" in x)) return null; if (seq.length) { if (!eyesAhead || seq.length > 1) return null; head = (seq.pop() as { e: Eye }).e; } key = k; named = true; t = t.slice(m[0].length); hit = true; }
      if (hit) continue;
      for (const [rx, e] of EYE) if (!hit && (m = t.match(rx))) { seq.push({ e }); t = t.slice(m[0].length); hit = true; }
      if (hit) continue;
      if (/^no (?=lagophthalmos)/i.test(t)) { none = true; t = t.slice(3); continue; }
      const own = NAME.find(([k]) => k === (key ?? (/^(?:CSN?M|CSUM|CUSUM|F&F)/.test(t) ? "fix" : "")));
      if (own && (m = t.match(own[2]))) { key = own[0]; seq.push({ v: tidy(own[0], m[0]) }); t = t.slice(m[0].length); continue; }
      if ((m = t.match(/^(?:and|&)(?!\w)/i) ?? t.match(UNIT))) { t = t.slice(m[0].length); continue; }
      return null;
    }
    if (none && key === "lag") { seq.splice(0, 0, { v: "none" }); none = false; }
    const form = seq.map((x) => ("v" in x ? "V" : "E")).join("");
    if (!key) { if (form === "E" && eyesAhead) { head = (seq[0] as { e: Eye }).e; continue; } return null; }
    if (form === "V" && head) { if (!put(key, head, (seq[0] as { v: string }).v)) return null; continue; }
    if (head && form) return null;
    if (form === "V" && ROWS[key].both) { loose.push([key, (seq[0] as { v: string }).v]); continue; }
    if (form === "VE" || form === "VEVE") { for (let i = 0; i < seq.length; i += 2) if (!put(key, (seq[i + 1] as { e: Eye }).e, (seq[i] as { v: string }).v)) return null; continue; }
    if (form === "EV" || form === "EVEV") { for (let i = 0; i < seq.length; i += 2) if (!put(key, (seq[i] as { e: Eye }).e, (seq[i + 1] as { v: string }).v)) return null; continue; }
    return null;
  }
  for (const [k, v] of loose) if (!put(k, "ou", v)) return null;
  return Object.keys(out).length ? Object.entries(out) : null;
}
const tidy = (k: string, v: string) => (k === "k" ? v.replace(/\s*(?:by|\/)\s*/i, " / ").replace(/\s*(?:@|at|x|axis)\s*(\d+)$/i, " at $1") : k === "ioo" || k === "soo" ? (/trace/i.test(v) ? "trace" : `${v.match(/\d/)![0]}+`) : /^(?:nil|absent|none)$/i.test(v) ? "none" : v.replace(/^(?:minus|negative) /i, "-").replace(/^[+]/, "").replace(/^(-?)\./, "$10.")).replace(/^([a-z]+)$/i, (w) => (k === "fix" ? w.toUpperCase() : w.toLowerCase()));

const NOTES: [RegExp, (m: RegExpMatchArray) => string][] = [
  [/^(?:the )?(right|left) eye (?:is )?(?:the )?dominant(?: eye)?$|^(?:ocular |eye )?dominan(?:ce|t eye)(?: is)?:?(?: the)? (right|left)(?: eye)?$/i, (m) => `Dominant eye: ${(m[1] ?? m[2]).toLowerCase()}`],
  [/^(?:(?:soft|hard|rigid|toric|rgp) )?(?:contacts|contact lens(?:es)?) (?:have been |has been |were |are |left )?(?:out|stopped) (?:for|x|since) (?:about |over |at least )?((?:\d+|an?|one|two|three|four|five|six|seven|eight) (?:days?|weeks?|months?))$/i, (m) => `Contact lenses out for ${m[1]}`],
  [/^([AVXY])[- ]pattern$/i, (m) => `${m[1].toUpperCase()} pattern`],
];
const cut = (text: string) => text.split(/\n+|(?<=[.!?])\s+(?=\S)/).map((x) => x.trim()).filter(Boolean);

/** Everything of these exams that one text holds. What one line says of the glasses or the deviation does not go on into the next line: that may be somebody else's. */
export function read(text: string | null | undefined): Read {
  const out: Read = { grids: [], rows: {}, notes: [], left: [], other: [] }, none = { dev: null as string | null, worn: "" as Worn };
  for (const line of String(text ?? "").split(/\n+/)) {
    let before = none, notNow = false, heading: string | null = null;
    for (const whole of cut(line)) {
      let s = whole; for (const [rx, w] of SAID) s = s.replace(rx, w);
      const bare = s.replace(/[.\s]+$/, ""), about = ALIGNED.test(s) || SHORT.test(s), note = NOTES.find(([rx]) => rx.test(bare)), after: boolean = notNow && !/\b(?:now|today|currently|post-?op\w*)\b/i.test(s); notNow = after;
      if (note) { const say = note[1](bare.match(note[0])!); if (!out.notes.includes(say)) out.notes.push(say); continue; }
      const on = about || ABOUT.test(s) ? undefined : wears(s);
      if (on !== undefined) { if (heading) out.left.push(heading); heading = whole; before = { dev: before.dev, worn: on ?? "" }; if (on === null) before = none; continue; }
      if (about) {
        const a = after ? null : aligned(s.replace(/^(?:eye alignment|alignment)(?=[ :,])/i, "").replace(/(?<=(?:glasses|correction)):/i, " "), before);
        if (a && a.cells.every((c) => { const g = out.grids.find((x) => x.worn === c.worn), twice = a.cells.filter((x) => x.worn === c.worn && x.place === c.place); return (!g?.at[c.place] || g.at[c.place] === c.v) && twice.every((x) => x.v === c.v); })) {
          for (const c of a.cells) { let g = out.grids.find((x) => x.worn === c.worn); if (!g) out.grids.push(g = { worn: c.worn, at: {} }); g.at[c.place] = c.v; if (c.place === "D" && c.primary) g.primary = true; }
          before = { dev: a.dev, worn: a.worn };
        } else { out.left.push(whole); before = none; }
        heading = null;      // its numbers stand there, with the glasses it named
        continue;
      }
      before = none; if (heading) { out.left.push(heading); heading = null; }
      if (!ABOUT.test(s)) { const heads = NOT_NOW.test(s) && s.split(/\s+/).length < 5 && !/\d|\b(?:since|stable|unchanged|than|compared)\b/i.test(s); notNow ||= heads; (heads ? out.left : out.other).push(whole); continue; }
      const m = after ? null : measured(s);
      if (m && m.every(([k, p]) => (["od", "os"] as const).every((e) => p[e] === undefined || out.rows[k]?.[e] === undefined || out.rows[k][e] === p[e]))) for (const [k, p] of m) out.rows[k] = { ...out.rows[k], ...p };
      else out.left.push(whole);
    }
    if (heading) out.left.push(heading);      // "ET 25 at distance. With glasses on.": whose numbers were these?
  }
  return out;
}
/** Is something said about the cornea or the plan that was not understood? Then no sum is worked out beside it. */
export const unsure = (r: Read) => r.left.some((s) => /\b(?:flap|cap|ablation|lenticule|pach\w*|ccts?|thickness|bed|rsb|microns?)\b/i.test(s));
/** Two readings as one (typed and dictated); `null` when they say different things about one place, which is never settled here. */
export function joined(a: Read, b: Read): Record<string, Pair> {
  const out: Record<string, Pair> = {};
  for (const k of new Set([...Object.keys(a.rows), ...Object.keys(b.rows)])) for (const e of ["od", "os"] as const) { const x = a.rows[k]?.[e], y = b.rows[k]?.[e]; if (x !== undefined && y !== undefined && x !== y) continue; const v = x ?? y; if (v !== undefined) (out[k] ??= {})[e] = v; }
  return out;
}

// ---- what is shown
const has = (r: Read["rows"], ...ks: string[]) => ks.some((k) => r[k]);
/** Which groups are worth a block. One number of an ordinary visit (the corneal thickness of a glaucoma patient, a Schirmer test, a Hertel) changes nothing on the page. */
export function worth(x: Read): { align: boolean } & Record<Group, boolean> {
  const n = (g: Group) => Object.keys(x.rows).filter((k) => ROWS[k].group === g).length, laser = has(x.rows, "flap", "ablation", "bed");
  return { align: x.grids.length > 0, child: n("child") > 0 && (x.grids.length > 0 || has(x.rows, "fix", "ioo", "soo")), lids: has(x.rows, "mrd1", "levator", "crease") || n("lids") > 1, cornea: has(x.rows, "k", "kmax", "cells") || n("cornea") > 1, laser };
}
export const any = (x: Read) => Object.values(worth(x)).some(Boolean);

/** Thickness - flap - ablation, for one eye: plain arithmetic, in the words of the numbers it came from. Only when all three were given; surface laser without a flap is not worked out.
 *  The two limits are published ones (250 µm of bed, 40% of the cornea changed) and say nothing about whether somebody may be operated on: an eye doctor must confirm them. */
export const BED = 250, CHANGED = 40;
export function bed(r: Record<string, Pair>, e: Eye) {
  const [t, f, a, said] = ["cct", "flap", "ablation", "bed"].map((k) => (r[k]?.[e] === undefined ? null : Number(r[k][e])));
  if (t == null || f == null || a == null || !(t > 0) || f + a >= t) return null;
  const left = t - f - a, share = Math.round(((f + a) / t) * 1000) / 10;
  return { t, f, a, left, share, said: said != null && Math.abs(said - left) > 1 ? said : null, low: left < BED, much: share >= CHANGED };
}

// ---- boxes, for what is typed: each box is one place, and the sentences written from them are read by the same `read`
export const DIRECTIONS: Place[] = ["upright", "up", "upleft", "right", "D", "left", "downright", "down", "downleft"];
const IN: Record<Place, string> = { upright: "up and right", up: "upgaze", upleft: "up and left", right: "right gaze", D: "distance", left: "left gaze", downright: "down and right", down: "downgaze", downleft: "down and left", N: "near", tiltright: "head tilt right", tiltleft: "head tilt left" };
const WRITES: Record<string, string> = { fix: "Fixation", stereo: "Stereo", ioo: "Inferior oblique overaction", soo: "Superior oblique overaction", mrd1: "MRD1", mrd2: "MRD2", fissure: "Palpebral fissure", levator: "Levator function", crease: "Lid crease", lag: "Lagophthalmos", hertel: "Hertel",
  k: "Keratometry", kmax: "K max", cct: "Pachymetry", cells: "Endothelial cell count", schirmer: "Schirmer", tbut: "Tear break-up time", osm: "Tear osmolarity", oxford: "Oxford grade", flap: "Flap", ablation: "Ablation depth", bed: "Residual bed", zone: "Optical zone", pupil: "Dark pupils" };
export type Boxes = { grids: Partial<Record<Worn, Partial<Record<Place, string>>>>; rows: Record<string, Pair>; /** whatever no box holds, in its own words */ other: string };
export function boxesOf(text: string | null | undefined): Boxes {      // IN and WRITES: the same words both ways
  const r = read(text), grids: Boxes["grids"] = {}, known = new Set<string>();
  for (const g of r.grids) grids[g.worn] = { ...g.at };
  // a sentence that the boxes would write again is held by them; every other one stays as it is
  for (const s of cut(String(text ?? ""))) { const one = read(s); if ((one.grids.length || Object.keys(one.rows).length) && !one.left.length && !r.left.includes(s)) known.add(s); }
  return { grids, rows: Object.fromEntries(Object.entries(r.rows).map(([k, p]) => [k, { ...p }])), other: cut(String(text ?? "")).filter((s) => !known.has(s)).join("\n") };
}
/** "25" in a box takes the deviation that stands in the middle of its own grid; "et 25" is "ET 25"; "ET' 30" in the box for near is "ET 30". */
export function cell(v: string, at: Partial<Record<Place, string>>, place?: Place): string {
  const t = v.trim().replace(/\s+/g, " "), m = t.match(/^([a-z()']+) ?(\d+(?:\.\d)?)?$/i);
  if (/^\d+(?:\.\d)?$/.test(t)) { const d = (at.D ?? at.N ?? Object.values(at).find((x) => x && /[A-Z]/.test(x)))?.match(/^([A-Za-z()]+) /)?.[1]; return d ? `${d} ${t}` : t; }
  if (/^ortho/i.test(t)) return "ortho";
  return m ? `${m[1].toUpperCase().replace("HYPOT", "HypoT").replace(/'$/, place === "N" ? "" : "'")}${m[2] ? ` ${m[2]}` : ""}` : t;
}
const clean = (v: string | undefined) => (v ?? "").replace(/[.,;!?]+(?=\s|$)/g, "").trim();      // "4." on the way to "4.5" must not end the sentence
const like = (a: string, b: string) => a.replace(/[\s,']/g, "").toLowerCase() === b.replace(/[\s,']/g, "").toLowerCase();
/** Would this box be read back as exactly what stands in it, in its own place? Else it is kept as a sentence of its own, in words, and the page says how to write it. */
export function fits(k: Key | "cell", v: string | undefined, place: Place = "D"): boolean {
  const t = clean(v); if (!t) return true;
  if (k === "cell") { const r = read(`Eye alignment: ${IN[place]} ${t}.`), g = r.grids[0]; return !r.left.length && r.grids.length === 1 && g.worn === "" && Object.keys(g.at).length === 1 && g.at[place] !== undefined && like(g.at[place]!, t); }
  const r = read(k === "stereo" ? `Stereo ${t}.` : `${WRITES[k]} ${t} right.`);
  return !r.left.length && Object.keys(r.rows).length === 1 && r.rows[k]?.od !== undefined && (k === "stereo" || r.rows[k].os === undefined);
}
/** Each line is one grid or one measurement. A box that would not be read back stands in a line of its own, so that it takes nothing else with it and gets no other box's deviation. */
export function write(b: Boxes): string {
  const out: string[] = [];
  for (const w of ["", "cc", "sc"] as const) {
    const at = b.grids[w] ?? {}, name = `Eye alignment${w === "cc" ? " with glasses" : w === "sc" ? " without glasses" : ""}:`, said = (Object.keys(IN) as Place[]).filter((p) => clean(at[p])), good = said.filter((p) => fits("cell", at[p], p));
    if (good.length) out.push(`${name} ${good.map((p) => `${IN[p]} ${clean(at[p])}`).join(", ")}.`);
    for (const p of said) if (!good.includes(p)) out.push(`${name} ${IN[p]} ${clean(at[p])}.`);
  }
  for (const k of Object.keys(ROWS)) {
    const p = b.rows[k], od = clean(p?.od), os = clean(p?.os); if (!od && !os) continue;
    if (k === "stereo") out.push(`${WRITES[k]} ${od || os}.`);
    else if (od === os) out.push(`${WRITES[k]} ${od} both eyes.`);
    else if (fits(k, od) && fits(k, os)) out.push(`${WRITES[k]} ${[od && `${od} right`, os && `${os} left`].filter(Boolean).join(", ")}.`);
    else out.push(...[od && `${WRITES[k]} ${od} right.`, os && `${WRITES[k]} ${os} left.`].filter((x): x is string => !!x));
  }
  return [...out, ...b.other.split(/\n+/).map((x) => x.trim()).filter(Boolean)].join("\n");
}

// ---- when the boxes are offered: the reason of the visit, the problem list, the age. Else nothing stands on the page.
export type Call = "align" | "lids" | "cornea" | "laser";
const CALLS: [Call, RegExp, RegExp][] = [
  ["align", /\b(?:strabismus|esotropi\w*|exotropi\w*|hypertropi\w*|amblyopi\w*|lazy eyes?|cross(?:ed|ing)[- ]?eyes?|eyes? (?:is |are |that )?(?:cross(?:es|ing)?|wander\w*|drift\w*|turn(?:s|ing)?(?: (?:in|out))?)|(?:wandering|drifting) eyes?|double vision|diplopia|patching|(?:ortho)?ptic exam|motility (?:exam|measurements?)|misalign\w*)\b/i, /^(?:H49|H50|H51\.[018]|H53\.0|H53\.2)/i],
  ["lids", /\b(?:ptosis|droop(?:y|ing)|blepharoplasty|dermatochalasis|(?:eye)?lids? (?:surgery|lift|evaluation|eval|heavy|sagging)|heavy (?:eye)?lids?|entropion|ectropion|thyroid eye|graves|lid retraction)\b/i, /^(?:H02\.(?:0|1|2|4|53|83)|E05\.0|Q10\.[0-3])/i],
  ["laser", /\b(?:lasik|lasek|prk|smile (?:eval\w*|surgery|consult\w*|screening)|refractive (?:surgery|eval\w*|consult\w*)|laser vision(?: correction)?)\b/i, /^$/],
  ["cornea", /\b(?:keratoconus|ectasia|cross[- ]?linking|cxl|fuchs\w*|corneal transplant|d[sm]a?ek|pkp|corneal (?:dystrophy|topography))\b/i, /^(?:H18\.(?:5|6|71)|Z94\.7|T86\.84)/i],
];
const WAS = /\b(?:s\/p|status post|after|since|post|had|history of|hx(?: of)?|previous|prior|old|years? ago|no|not|denies)\b[^,;.]*$/i;      // "cataract evaluation, s/p LASIK 2009" plans no laser
export function calledFor(reason: string | null | undefined, problems: { code?: string | null; description?: string | null }[], age: number | null): Call[] {
  const r = String(reason ?? ""), out = new Set<Call>();
  for (const [kind, words, codes] of CALLS) {
    const m = r.match(words), past = m && (WAS.test(r.slice(0, m.index)) || /^[^,;.]*\b(?:\d{4}|years? ago|done|in the past)\b/i.test(r.slice(m.index! + m[0].length)));
    if (m && !past || problems.some((p) => (p.code && codes.source !== "^$" ? codes.test(p.code) : kind !== "laser" && !p.code && words.test(String(p.description ?? "")) && !WAS.test(String(p.description ?? "").slice(0, String(p.description ?? "").search(words)))))) out.add(kind);
  }
  if (age != null && age < 8) out.add("align");
  return [...out];
}
