// The overview of glaucoma and retina (lib/encounter/glance.ts), without a browser. Made-up numbers only.
//   node --experimental-transform-types e2e/glance_unit.mjs       SEED=7 N=2000 for other or more random charts
import { dayMore, dayRows, nearest, nowOf, screen, views, visitOf, worthIt } from "../lib/encounter/glance.ts";

const check = (ok, msg) => { if (!ok) { console.error("FAILED: " + msg); process.exit(1); } };
const none = { OD: null, OS: null }, dates = (d) => d;
const eye = (x = {}) => ({ visits: [], drops: [], given: [], targets: [], exams: [], scans: [], cup: [], rnfl: [], md: [], cst: [], unread: [], ...x });
const visit = (on, iop, va_cc = null, more = {}) => ({ on, visit: "v" + on, iop, va_cc, va_sc: null, corrected: false, ...more }), num = (on, value, more = {}) => ({ on, value, raw: String(value), test: null, source: "note", corrected: false, ...more });
const drop = (name, since, until, more = {}) => ({ name, kind: "pressure", since, until, why: until ? "burning" : null, lines: [{ since, until, sig: "at bedtime", why: until ? "burning" : null, known: true }], known: true, no_eye: false, tablet: false, before: null, then: [], ...more });

// which of the two stories a chart has
const v = (...p) => views({ problems: p.map(([code, description]) => ({ code, description, status: "active" })) }).join();
check(v(["H40.1131", ""]) === "glaucoma" && v(["H35.3221", ""]) === "retina" && v(["E11.3291", ""]) === "retina" && v(["H40.1131", ""], ["H35.3112", ""]) === "glaucoma,retina", "codes say what is shown");
check(v(["E11.9", "Type 2 diabetes"]) === "" && v(["H25.13", "cataract"]) === "" && v([null, "glaucoma suspect"]) === "glaucoma" && v([null, "macular hole"]) === "retina", "ordinary charts show nothing, a problem without a code counts by its words");
check(views({ problems: [{ code: "H40.11", status: "resolved" }], treatments: [{ name: "Intravitreal injection", removed_at: "x" }] }).length === 0 && views({ treatments: [{ name: "Intravitreal injection" }] }).join() === "retina" && views({ pressure: { OD: { target: 16 } } }).join() === "glaucoma", "what is over or was taken off does not count");

// one day in words
const data = { today: "2026-12-25", tests: [{ on: "2026-04-10", visit: "v2026-04-10", text: "Gonioscopy open to CBB both eyes", corrected: true }], fixes: [{ on: "2026-04-10", visit: "v2026-04-10", text: "The notch is in the left eye." }],
  OD: eye({ visits: [visit("2026-01-10", "24"), visit("2026-04-10", "17", "20/30", { corrected: true })], targets: [{ on: "2026-02-01", mmhg: 18 }], drops: [drop("latanoprost", "2026-01-10", null), drop("timolol", "2026-01-10", "2026-04-10")],
    exams: [{ on: "2026-04-10", visit: "v2026-04-10", words: { optic_nerve: "0.7 cup, notch", macula: "drusen" }, from: { optic_nerve: "2026-01-10" }, corrected: true }], md: [num("2026-04-10", -4.2, { test: "24-2", source: "file" }), num("2026-06-01", -9, { test: "10-2" }), num("2026-07-01", -5, { test: "24-2" })],
    given: [{ on: "2026-05-05", name: "SLT", drug: null, no_eye: false, days: null }], scans: [{ on: "2026-04-10", study: "s1", kind: "oct_nerve", eye: "OD", read: null, outdated: false, dated: true }] }), OS: eye({ visits: [visit("2026-01-10", "soft")], unread: [{ on: "2026-06-01", kind: "md" }, { on: "2026-08-01", kind: "cst" }] }) };
const rows = (on, view = "glaucoma", now = none) => Object.fromEntries(dayRows(data, view, on, now, dates).map((r) => [r.key, r.eye.OD.map((p) => p.text + (p.small ? ` [${p.small}]` : "")).join("; ")]));
let r = rows("2026-04-10");
check(r.iop === "17*; target 18" && r.nerve === "0.7 cup, notch* [unchanged, described on 2026-01-10]" && r.field === "24-2 MD −4.2 dB [from the machine's file]", JSON.stringify(r));
check(r.drops === "latanoprost; timolol [taken off that day: burning]" && r.scans === "OCT optic nerve [not read]" && r.done === "" && r.va === "20/30* with correction", JSON.stringify(r));
check(rows("2026-01-10").drops === "latanoprost [put on the list that day, at bedtime]; timolol [put on the list that day, at bedtime]" && rows("2026-05-05").done === "SLT" && rows("2026-05-05").drops === "latanoprost" && rows("2026-04-10", "retina").macula === "drusen*", "each day has its own words");
check(Object.keys(rows("2026-01-10")).join() === Object.keys(r).join(), "the same rows on every day: nothing jumps");
const s = screen(data, "glaucoma", none);
check(s.plots.find((p) => p.key === "md").eye.OD.lines.length === 1 && s.plots.find((p) => p.key === "md").eye.OD.dots.length === 3, "fields of different patterns are not joined");
check(s.out.join("; ") === "soft, left eye, 2026-01-10; field loss, left eye, 2026-06-01" && s.plots.find((p) => p.key === "md").eye.OS.empty === "in words only" && !s.days.some((d) => d.on === "2026-08-01") && s.corrected, "what cannot be drawn is named");
check(visitOf(data, "2026-04-10") === "v2026-04-10" && visitOf(data, "2026-05-05") === null, "a day's visit");
const m = dayMore(data, "glaucoma", "2026-04-10");
check(m.tests.join() === "Gonioscopy open to CBB both eyes*" && m.fixes.join() === "The notch is in the left eye." && m.beside.join() === "macula" && dayMore(data, "retina", "2026-04-10").beside.join() === "optic nerve", "tests, corrections, and what else the note holds: " + JSON.stringify(m));
// two lines of one drug in one bar: the one that was stopped that day is said, and the same directions are no change
const two = { ...data, OD: eye({ drops: [drop("timolol", "2026-01-10", null, { lines: [{ since: "2026-01-10", until: "2026-06-01", sig: "BID", why: "asthma attack", known: true }, { since: "2026-02-01", until: null, sig: "bid", why: null, known: true }, { since: "2026-03-01", until: null, sig: "QHS", why: null, known: true }] })] }) };
const said = (on) => dayRows(two, "glaucoma", on, none, dates).find((q) => q.key === "drops").eye.OD[0].small;
check(said("2026-06-01") === "one of its lines was taken off that day: asthma attack" && said("2026-02-01") === "entered again that day, bid" && said("2026-03-01") === "directions changed that day, QHS", [said("2026-06-01"), said("2026-02-01"), said("2026-03-01")].join(" | "));
check(nowOf({ status: "cancelled", findings: { iop_od: 19 }, date_of_service: "2026-12-25" }, null).OD === null, "a cancelled visit is no visit of today");
const now = nowOf({ status: "in-progress", date_of_service: "2026-12-25", encounter_id: "e", findings: { iop_od: 19 } }, { iop_od: "21" });
check(rows("2026-12-25", "glaucoma", now).iop === "21 [not signed yet, the technician wrote another number]; target 18" && nowOf({ status: "signed", findings: { iop_od: 19 }, date_of_service: "2026-12-25" }, null).OD === null, "today's numbers are named as not signed; a signed visit is not counted twice");
check(!worthIt(screen({ today: "2026-12-25", tests: [], fixes: [], OD: eye({ visits: [visit("2026-12-01", "15")] }), OS: eye() }, "glaucoma", none)), "one day alone is not worth a place");

// random charts: every dot lies at its own day and value, inside the drawing, both eyes on one scale; every word of a day is in its rows
let seed = Number(process.env.SEED ?? 1); const rnd = () => ((seed = (seed * 48271) % 2147483647) / 2147483647), some = (n) => Math.floor(rnd() * n), day0 = Date.UTC(2020, 0, 1) / 864e5, iso = (n) => new Date((day0 + n) * 864e5).toISOString().slice(0, 10);
const list = (n, f) => [...new Set(Array.from({ length: some(n) }, () => some(2500)))].sort((a, b) => a - b).map((d) => f(iso(d)));
for (let i = 0; i < Number(process.env.N ?? 500); i++) {
  const one = () => eye({ visits: list(9, (on) => visit(on, rnd() < 0.9 ? String(5 + some(40)) : "soft", rnd() < 0.8 ? ["20/20", "20/60", "20/400", "CF 3 FT", "HM"][some(5)] : null, { corrected: rnd() < 0.1 })), md: list(7, (on) => num(on, -some(300) / 10, { test: [null, "24-2", "10-2"][some(3)] })), rnfl: list(6, (on) => num(on, 35 + some(100))),
    cst: list(9, (on) => num(on, 150 + some(800))), cup: list(6, (on) => num(on, (1 + some(9)) / 10)), drops: list(5, (on) => drop(["timolol", "latanoprost"][some(2)], on, rnd() < 0.5 ? iso(2500 + some(50)) : null)), given: list(12, (on) => ({ on, name: "Intravitreal injection", drug: ["Eylea", "Vabysmo"][some(2)], no_eye: rnd() < 0.1, days: null })),
    scans: list(6, (on) => ({ on, study: "s" + on, kind: "oct_macula", eye: "OD", read: null, outdated: false, dated: true })), exams: list(8, (on) => ({ on, visit: "v" + on, words: { optic_nerve: "nerve " + on, macula: "macula " + on }, from: {}, corrected: false })) });
  const d = { today: iso(2600), tests: [], fixes: [], OD: one(), OS: one() };
  for (const view of ["glaucoma", "retina"]) {
    const a = screen(d, view, none, 120 + some(500)), first = Math.min(...a.days.map((x) => Date.parse(x.on))), span = Math.max(864e5, Date.parse(d.today) - first), X = (on) => (Date.parse(on) - first) / span;
    if (!a.days.length) continue;
    check(a.days.every((x, k) => Math.abs(x.x - X(x.on)) < 1e-9 && x.x >= 0 && x.x <= 1 && (!k || a.days[k - 1].on < x.on)), `seed ${i}: the days lie true to scale`);
    for (const p of a.plots) for (const e of ["OD", "OS"]) {
      const src = p.key === "iop" ? d[e].visits.filter((q) => q.iop !== "soft").map((q) => q.on) : p.key === "va" ? d[e].visits.filter((q) => q.va_cc).map((q) => q.on) : d[e][p.key].map((q) => q.on);
      check(p.eye[e].dots.map((q) => q.on).join() === src.join(), `seed ${i}: ${p.key} ${e}: no value lost`);
      check(p.eye[e].dots.every((q) => Math.abs(q.x - X(q.on)) < 1e-9 && q.y >= -1e-9 && q.y <= 1 + 1e-9), `seed ${i}: ${p.key} ${e}: every dot inside, at its day`);
      if (!["iop", "va"].includes(p.key)) {      // the height is the value, by a second account from two lines of the grid, the same for both eyes
        const val = (t) => Number(t.replace("−", "-")), [g, h] = [p.grid[0], p.grid.at(-1)], back = (y) => val(g.t) + ((y - g.y) / (h.y - g.y)) * (val(h.t) - val(g.t));
        check(p.eye[e].dots.every((q, k) => Math.abs(back(q.y) - d[e][p.key][k].value) < 1e-6), `seed ${i}: ${p.key} ${e}: the height is the value`);
      }
    }
    const marks = (e) => a.lanes.filter((l) => l.key.startsWith("given:")).reduce((n, l) => n + l.eye[e].marks.length, 0);
    check(["OD", "OS"].every((e) => marks(e) === d[e].given.length && a.lanes.filter((l) => l.key === "scans").reduce((n, l) => n + l.eye[e].marks.length, 0) === d[e].scans.length), `seed ${i}: no treatment and no scan lost`);
    for (const x of a.days) { const w = dayRows(d, view, x.on, none, dates); for (const e of ["OD", "OS"]) { const text = w.flatMap((q) => q.eye[e].map((z) => z.text)).join("|");
      for (const q of d[e].exams.filter((z) => z.on === x.on)) check(text.includes(view === "glaucoma" ? q.words.optic_nerve : q.words.macula), `seed ${i}: the words of ${x.on}`);
      for (const q of d[e].given.filter((z) => z.on === x.on)) check(text.includes(q.drug), `seed ${i}: what was given on ${x.on}`);
      for (const q of d[e].visits.filter((z) => z.on === x.on && z.iop)) check(text.includes(q.iop), `seed ${i}: the pressure of ${x.on}`); } }
    const x = rnd(), got = nearest(a.days, x); check(a.days.every((q) => Math.abs(q.x - x) >= Math.abs(a.days[got].x - x) - 1e-9), `seed ${i}: a press chooses the nearest day`);
  }
}
console.log("ok  the overview of glaucoma and retina");
