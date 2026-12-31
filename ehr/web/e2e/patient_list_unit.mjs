// The one patient list, without a browser: nobody is ever lost, and nothing moves while somebody types (lib/patientList.ts).
// node --experimental-transform-types e2e/patient_list_unit.mjs   (SEED=, N= for more)
import assert from "node:assert/strict";
import { arrange, compare, GROUPS, hold, people, shape } from "../lib/patientList.ts";

let seed = Number(process.env.SEED ?? 20261231);
const rnd = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; }, int = (n) => Math.floor(rnd() * n), one = (a) => a[int(a.length)];
const days = ["", "2026-11-26", "2026-12-18", "2026-12-31", "2026-12-31T09:05:00Z", "2026-12-31T08:55:00-06:00", "2027-01-02"];
const some = (n) => Array.from({ length: n }, (_, k) => { const g = one(GROUPS); return { key: `k${rnd() < 0.08 ? int(k + 1) : k}`, pid: g === "none" || rnd() < 0.1 ? null : `p${int(9)}`, group: g, rank: int(3), at: one(days) }; });
const keys = (rows) => rows.flatMap((r) => r.items.map((e) => e.key));

for (let n = 0; n < Number(process.env.N ?? 4000); n++) {
  const all = some(int(24)), rows = arrange(all), want = new Set(all.map((e) => e.key));
  assert.deepEqual([...keys(rows)].sort(), [...want].sort(), "every entry stands on exactly one row");
  assert.equal(new Set(rows.map((r) => r.id)).size, rows.length, "one row per patient");
  for (const r of rows) {
    for (const e of r.items) { assert.equal(e.pid ?? e.key, r.id, "on their own row"); assert.ok(GROUPS.indexOf(r.group) <= GROUPS.indexOf(e.group), "the strongest group wins"); }
    assert.equal(r.group, r.items[0].group);
  }
  for (let k = 1; k < rows.length; k++) assert.ok(compare(rows[k - 1].items[0], rows[k].items[0]) <= 0, "in order");
  if (want.size === all.length) assert.equal(shape(arrange([...all].reverse())), shape(rows), "whatever answers first, the list is the same");
  // somebody types: some entries end, some change, some are new
  const later = [...all.filter(() => rnd() < 0.7).map((e) => ({ ...e, group: one(GROUPS), changed: true })), ...some(int(6)).map((e) => ({ ...e, key: "n" + e.key }))];
  const h = hold(rows, later);
  assert.equal(shape(h.rows).replace(/^\S+/gm, ""), shape(rows).replace(/^\S+/gm, ""), "nothing moves");
  const seen = new Set([...keys(h.rows), ...h.fresh.map((e) => e.key)]);
  for (const e of later) assert.ok(seen.has(e.key), "what is new is announced");
  for (const e of h.rows.flatMap((r) => r.items)) { const lives = later.some((x) => x.key === e.key); assert.equal(!!e.changed, lives, "as it is now"); assert.equal(!!e.gone, !lives, "what ended says so"); }
  assert.deepEqual([...keys(arrange(later))].sort(), [...new Set(later.map((e) => e.key))].sort());
}
assert.equal(people([{ patient_id: "a" }, { patient_id: "b" }], [{ patient_id: "a" }, { task_id: "t", patient_id: null }]), 3);
// oldest first, a day before a moment of the same day, unknown last
assert.deepEqual(arrange([{ key: "c", pid: "3", group: "away", rank: 0, at: "" }, { key: "b", pid: "2", group: "away", rank: 0, at: "2026-12-30" }, { key: "a", pid: "1", group: "away", rank: 0, at: "2026-11-26" }]).map((r) => r.id), ["1", "2", "3"]);
console.log("ok: the patient list loses nobody");
