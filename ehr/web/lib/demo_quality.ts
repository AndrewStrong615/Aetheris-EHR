// The demo's Medicare quality scores (backend/app/quality.py, app/reports/quality): two years of cases that are made up for this page alone. Only their OUTCOMES are made up, in the words the server uses; no
// rule of a measure is written here a second time. The patients have no chart (patient_id null), so their names are no links, and the page says so.
import type { Case, Group } from "@/lib/quality";
const FIRST = "Alma Basil Cora Dario Edda Felix Greta Hugo Inez Jonas Kaya Linus Mina Nils Odile Paul Quinn Rosa Silas Tessa Ulla Viktor Wanda Yara Zeno Bruno Clio Emil Flora Ivo".split(" ");
const LAST = "Examplewood Fictionby Madeupson Sampleby Inventley Placeholt Notreal Mockford Demoworth Testerley Pretendo Dummond Imagina Fablestone Storybrook Nonsuch Faketon Makebelieve Modelli Trialman".split(" ");
const DOCTORS = ["Dr. Demo Provider", "Dr. Mara Sampleton"], EYES = ["right eye", "left eye"];
const ymd = (d: Date) => d.toLocaleDateString("en-CA"), add = (day: string, n: number) => { const d = new Date(`${day}T12:00:00`); d.setDate(d.getDate() + n); return ymd(d); };
const say = (day: string) => new Date(`${day}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
const dice = (seed: number) => () => { seed = (seed + 0x6d2b79f5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };      // the same year always tells the same story

type Roll = { eye: string; day: string; of: <T>(xs: T[]) => T };
const H = "from health records", R = "through registries";
/** id, nationwide by way of reporting, cases a year, [share, group, words] */
const STORY: [string, [number, string][], number, [number, Group, (x: Roll) => string][]][] = [
  ["012", [[76.2, H]], 168, [[.83, "met", (x) => `Cup and disc of the ${x.of([...EYES, "both eyes", "both eyes"])} described`], [.95, "not", (x) => `Optic nerve, ${x.eye}: ${x.of(["nothing is written", "only the size of the cup, nothing about the disc itself", "no size of the cup"])}`], [1, "look", (x) => `Optic nerve, ${x.eye}: “no view, dense cataract”`]]],
  ["141", [[93.6, "on claims"], [98.2, R]], 168, [[.9, "met", (x) => `Plan at the last visit, ${x.of(["“Return in 4 months for a pressure check”", "“IOP check in 6 weeks”", "ordered: Visual field 24-2", "ordered: OCT optic nerve"])}`], [.98, "look", (x) => `The plan of the last visit names no pressure check, test or referral with its time. ${x.eye[0].toUpperCase()}${x.eye.slice(1)} ${x.of([14, 15, 17])} last, ${x.of([22, 24, 27])} the highest on file`], [1, "not", (x) => `No pressure measured this year, ${x.eye}`]]],
  ["117", [[62.1, H], [91.8, R]], 231, [[.79, "met", (x) => x.of(["Retina examined", "Retina examined", "Photo of the retina read", "Retina examined the year before, no retinopathy"])], [.95, "not", () => "No exam or photo of the retina"], [1, "look", () => "Dilating drops were given, and nothing is written about the retina"]]],
  ["019", [[86.7, H]], 64, [[.7, "met", (x) => `Letter to primary care, ${x.of(["faxed", "faxed", "mailed"])}`], [.9, "not", (x) => x.of(["No letter about the exam to the doctor who treats the diabetes", "The letter is written and has not gone out"])], [1, "look", () => "Letter to Dr. Ivo Nonsuch: is this the doctor who treats the diabetes?"]]],
  ["191", [[95.5, H], [97.8, R]], 142, [[.9, "met", (x) => `${x.of(["20/20", "20/25", "20/25 -2", "20/30"])} in the ${x.eye} on ${say(add(x.day, x.of([7, 30, 31, 34])))}`], [.93, "not", (x) => `Best within 90 days: 20/50 in the ${x.eye} on ${say(add(x.day, 30))}`], [.96, "look", (x) => `Macular degeneration: another disease of the eye may take the operation out of this measure. Best within 90 days: 20/60 in the ${x.eye} on ${say(add(x.day, 31))}`], [1, "out", (x) => `Diabetic retinopathy: another disease of the eye may take the operation out of this measure. 20/30 in the ${x.eye} on ${say(add(x.day, 30))}`]]],
  ["389", [], 142, [[.82, "met", (x) => `Planned ${x.of(["-0.25", "+0.00", "-0.50"])}, measured ${x.of(["-0.25", "-0.50", "+0.25"])} in the ${x.eye} on ${say(add(x.day, 32))}`], [.87, "not", (x) => `Planned -0.25, measured -1.50 in the ${x.eye} on ${say(add(x.day, 31))}`], [.94, "not", (x) => `No glasses measurement of the ${x.eye} within 90 days`], [1, "look", (x) => `No planned glasses number for the ${x.eye} in the lens plan before the operation`]]],
  ["130", [[87.1, H], [92.3, R]], 3120, [[.88, "met", () => "The medication list was gone through with the patient"], [.96, "not", () => "No record that the medication list was gone through that day"], [.97, "look", () => "No ordinary visit code on the bill, so it may not count. No record that the medication list was gone through that day"], [1, "out", () => "No ordinary visit code on the bill, so it may not count. The medication list was gone through with the patient"]]],
  ["374", [[46.4, H], [89.5, R]], 57, [[.63, "met", (x) => `Refer to ${x.of(["cornea", "retina", "neuro-ophthalmology", "oculoplastics"])}: the report is back`], [.93, "not", (x) => `Refer to ${x.of(["cornea", "retina", "neuro-ophthalmology"])}: no report yet`], [1, "look", () => "Refer to cornea: closed without a report. The patient went elsewhere"]]],
];

function cases(id: string, year: number, today: string): (Case & { group: Group })[] {
  const [, , n, outcomes] = STORY.find((s) => s[0] === id)!, r = dice(year * 1000 + Number(id)), of = <T,>(xs: T[]) => xs[Math.floor(r() * xs.length)], surgery = id === "191" || id === "389", days = surgery ? 272 : id === "374" ? 303 : 364, rows: (Case & { group: Group })[] = [];
  for (let k = 0; k < n; k++) {
    let day = add(`${year}-01-02`, Math.floor(r() * days)); const week = new Date(`${day}T12:00:00`).getDay(); if (week === 0 || week === 6) day = add(day, -2);      // Thursday or Friday, never the year before: January 2 is the first
    const x = { eye: of(EYES), day, of }, roll = r(), who = { patient_id: null, first_name: of(FIRST), last_name: of(LAST), doctor: of(DOCTORS) };
    let [, group, words] = outcomes.find((o) => roll < o[0])!, text = words(x);
    if (day < `${year}-01-01` || day >= today) continue;
    if (surgery && add(day, 35) > today) { group = "time"; text = id === "191" ? `No vision in the ${x.eye} so far, until ${say(add(day, 90))}` : `No glasses measurement of the ${x.eye} yet, until ${say(add(day, 90))}`; }
    rows.push({ ...who, on: day, words: text, group });
  }
  return rows.sort((a, b) => b.on!.localeCompare(a.on!) || a.last_name.localeCompare(b.last_name) || a.first_name.localeCompare(b.first_name));
}

/** GET /reports/quality and /reports/quality/rows. */
export function qualityScores(today: string, q: URLSearchParams, rows: boolean) {
  const running = Number(today.slice(0, 4)), year = Number(q.get("year")) || (Number(today.slice(5, 7)) <= 3 ? running - 1 : running);
  if (rows) return cases(q.get("measure")!, year, today).filter((c) => c.group === q.get("group")).slice(0, 200).map(({ group: _, ...c }) => c);
  return { today, year, years: [running - 1, running], defined: 2026, measures: STORY.map(([id, averages]) => { const n = { met: 0, not: 0, look: 0, time: 0, out: 0 }; for (const c of cases(id, year, today)) n[c.group]++; return { id, averages, ...n, of: n.met + n.not + n.look }; }) };
}
