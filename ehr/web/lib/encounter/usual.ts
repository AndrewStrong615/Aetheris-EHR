// What this doctor usually writes (backend/app/usual.py): which of their own phrases fit what is being written. Pure; `e2e/usual_unit.mjs`.
// Nothing here looks at a diagnosis, a finding or the chart, and nothing is filled in: these are lines to press.
export type Usual = { directions: { name: string; /** for the eye; false = a tablet or the like */ eye: boolean; sig: string; patients: number }[]; returns: { text: string; days: number; patients: number }[]; lines: { text: string; patients: number }[] };
export type Offer = { say: string; patients: number };
const MOST = 5;

/** One phrase however it is written: the same as _same() in usual.py. */
export const bare = (s: string) => (s.toLowerCase().match(/[^\s,;:()]+/g) ?? []).join(" ").replace(/[ .]+$/, "");
const words = (s: string) => bare(s).split(" ").filter(Boolean);
/** The phrase begins with what is typed: "lid scr" fits "Lid scrubs at bedtime.". In the middle of one it does not count: "rubbing" must not bring "Avoid rubbing the eyes." */
const begins = (typed: string[], phrase: string[]) => typed.length > 0 && typed.every((t, k) => k === typed.length - 1 ? phrase[k]?.startsWith(t) : phrase[k] === t);
/** Return visits are bare intervals, so every typed word may begin any word of one, in this order: "4 w". */
const fits = (typed: string[], phrase: string[]) => { let k = 0; for (const w of phrase) if (k < typed.length && w.startsWith(typed[k])) k++; return k === typed.length; };

// "Prednisolone acetate" was signed as "Prednisolone acetate 1%": the same medicine, when nobody wrote another strength. A gel, an ointment or a second substance is another one.
const STRENGTH = /(\d*\.?\d+)\s*(%|percent\b|mg\/ml\b|mg\b|mcg\b|units?\b)/gi, FILLER = new Set("acetate maleate hydrochloride hcl ophthalmic solution suspension drops drop eye".split(" "));
function medicine(name: string) {
  const strength = [...name.matchAll(STRENGTH)].map((m) => parseFloat(m[1]) + m[2].toLowerCase().replace("percent", "%").replace(/^units$/, "unit")).join("+");
  return { strength, core: words(name.replace(STRENGTH, " ")).filter((w) => !FILLER.has(w)).join(" ") };
}
/** This doctor's directions for this medicine, the most frequent first. eye: is it written for an eye? A tablet's "40 mg daily" never stands beside a drop. Under the very name they were signed with, else the name stands beside them. */
export function directionsFor(u: Usual | null, name: string, eye: boolean): (Offer & { name?: string })[] {
  const me = medicine(name);
  if (!u || !me.core) return [];
  const all = u.directions.filter((d) => d.eye === eye), own = all.filter((d) => bare(d.name) === bare(name)), near = own.length ? [] : all.filter((d) => { const o = medicine(d.name); return o.core === me.core && (!o.strength || !me.strength || o.strength === me.strength); });
  return [...own.map((d) => ({ say: d.sig, patients: d.patients })), ...near.map((d) => ({ say: d.sig, patients: d.patients, name: d.name }))].slice(0, 3);
}
/** Return visits, the soonest first; all of them for an empty box. None once one of them stands there. */
export function returnsFor(u: Usual | null, typed: string): Offer[] {
  const all = u?.returns ?? [], t = words(typed);
  return all.some((r) => bare(r.text) === bare(typed)) ? [] : all.filter((r) => fits(t, words(r.text))).map((r) => ({ say: r.text, patients: r.patients }));
}
/** The sentence that is being written at the end of a line of the plan, and how this doctor usually goes on. `at`: where that sentence begins. */
export function linesFor(u: Usual | null, text: string, at: number): { at: number; offers: Offer[] } {
  const caret = Math.min(at, text.length), none = { at: caret, offers: [] as Offer[] }, before = text.slice(0, caret), after = text.slice(caret);
  if (!u?.lines.length || !/^[ \t]*(\n|$)/.test(after)) return none;
  const line = before.slice(before.lastIndexOf("\n") + 1), above = before.slice(0, before.length - line.length).trimEnd();
  const lead = line.match(/^\s*(?:(?:[-*•–]|\d{1,2}[.)])\s+|plan\s*:\s*)*/i)![0], cut = line.slice(lead.length).match(/^(?:.*[.!?;]\s+)?/)![0];
  const now = line.slice(lead.length + cut.length), t = words(now);
  // "Avoid: contact lenses. warm ...", or anywhere below "Do not:": the heading may turn the sentence round
  if (now.replace(/\s/g, "").length < 3 || line.slice(lead.length).includes(":") || above.split("\n").some((l) => /:\s*$/.test(l) && !/^\s*plan\s*:\s*$/i.test(l))) return none;
  const held = bare(text), fit = u.lines.filter((l) => begins(t, words(l.text)) && !held.includes(bare(l.text)));
  return { at: caret - now.length, offers: fit.slice(0, MOST).map((l) => ({ say: l.text, patients: l.patients })) };
}
