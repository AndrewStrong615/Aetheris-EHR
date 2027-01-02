// The one patient list, without a browser: nobody is ever lost, and nothing moves while somebody types (lib/patientList.ts).
// node --experimental-transform-types e2e/patient_list_unit.mjs   (SEED=, N= for more)
import assert from "node:assert/strict";
import { arrange, compare, elsewhere, GROUPS, hold, people, shape } from "../lib/patientList.ts";

let seed = Number(process.env.SEED ?? 20261231);
const rnd = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; }, int = (n) => Math.floor(rnd() * n), one = (a) => a[int(a.length)];
const days = ["", "2026-11-26", "2026-12-18", "2026-12-31", "2026-12-31T09:05:00Z", "2026-12-31T08:55:00-06:00", "2027-01-02"];
const some = (n) => Array.from({ length: n }, (_, k) => { const g = one(GROUPS); return { key: `k${rnd() < 0.08 ? int(k + 1) : k}`, pid: g === "none" || rnd() < 0.1 ? null : `p${int(9)}`, group: g, rank: int(3), at: one(days), here: g !== "done" && rnd() < 0.2 }; });
const keys = (rows) => rows.flatMap((r) => r.items.map((e) => e.key));

// several offices: while one is chosen, only somebody whose every entry is a visit or booking at another one is not shown
for (let n = 0; n < Number(process.env.N ?? 4000); n++) {
  const all = some(int(24)).map((e) => (rnd() < 0.6 ? { ...e, office: one(["plano", "frisco"]) } : e)), off = elsewhere(all, "plano");
  assert.equal(elsewhere(all, "").size, 0, "no office chosen: everybody");
  for (const e of all) {
    const id = e.pid ?? e.key, theirs = all.filter((x) => (x.pid ?? x.key) === id);
    if (e.group === "first" || !e.office || e.office === "plano") assert.ok(!off.has(id), "urgent, a call, a task, or something in this office: always shown");
    if (theirs.every((x) => x.office === "frisco" && x.group !== "first")) assert.ok(off.has(id), "only booked elsewhere: counted below the list");
  }
}
for (let n = 0; n < Number(process.env.N ?? 4000); n++) {
  const all = some(int(24)), rows = arrange(all), want = new Set(all.map((e) => e.key));
  assert.deepEqual([...keys(rows)].sort(), [...want].sort(), "every entry stands on exactly one row");
  assert.equal(new Set(rows.map((r) => r.id)).size, rows.length, "one row per patient");
  for (const r of rows) {
    for (const e of r.items) { assert.equal(e.pid ?? e.key, r.id, "on their own row"); assert.ok(GROUPS.indexOf(r.group) <= GROUPS.indexOf(e.group), "the strongest group wins"); }
    assert.equal(r.group, GROUPS[Math.min(...r.items.map((e) => GROUPS.indexOf(e.group)))]);
    if (r.items.some((e) => e.here)) assert.ok(r.items[0].here, "whoever is here: the row says that first");
  }
  const top = (r) => [...r.items].sort(compare)[0];
  for (let k = 1; k < rows.length; k++) assert.ok(compare(top(rows[k - 1]), top(rows[k])) <= 0, "in order");
  if (all.length) assert.notEqual(shape(arrange(all.map((e, i) => (i ? e : { ...e, grown: "Visual field: none" })))), shape(arrange(all)), "words that arrive later move the rows below: noticed like any other move");
  if (want.size === all.length) assert.equal(shape(arrange([...all].reverse())), shape(rows), "whatever answers first, the list is the same");
  // somebody types: some entries end, some change, some are new
  const later = [...all.filter(() => rnd() < 0.7).map((e) => ({ ...e, group: one(GROUPS), changed: true })), ...some(int(6)).map((e) => ({ ...e, key: "n" + e.key }))];
  const h = hold(rows, later);
  assert.equal(shape(h.rows).replace(/^\S+/gm, ""), shape(rows).replace(/^\S+/gm, ""), "nothing moves");
  const seen = new Set([...keys(h.rows), ...h.fresh.map((e) => e.key)]);
  for (const e of later) assert.ok(seen.has(e.key), "what is new is announced");
  const before = new Map(rows.flatMap((r) => r.items).map((e) => [e.key, e.group])), again = hold(h.rows, later);
  for (const x of [h, again]) assert.deepEqual(x.fresh.filter((e) => before.has(e.key)).map((e) => e.key).sort(), [...new Map(later.map((e) => [e.key, e])).values()].filter((e) => e.group === "first" && before.has(e.key) && before.get(e.key) !== "first").map((e) => e.key).sort(), "whoever becomes urgent is announced, for as long as the list stands still");
  for (const e of h.rows.flatMap((r) => r.items)) { const lives = later.some((x) => x.key === e.key); assert.equal(!!e.changed, lives, "as it is now"); assert.equal(!!e.gone, !lives, "what ended says so"); }
  assert.deepEqual([...keys(arrange(later))].sort(), [...new Set(later.map((e) => e.key))].sort());
}
assert.equal(people([{ patient_id: "a" }, { patient_id: "b" }], [{ patient_id: "a" }, { task_id: "t", patient_id: null }]), 3);
// oldest first, a day before a moment of the same day, unknown last
assert.deepEqual(arrange([{ key: "c", pid: "3", group: "away", rank: 0, at: "" }, { key: "b", pid: "2", group: "away", rank: 0, at: "2026-12-30" }, { key: "a", pid: "1", group: "away", rank: 0, at: "2026-11-26" }]).map((r) => r.id), ["1", "2", "3"]);
console.log("ok: the patient list loses nobody");
