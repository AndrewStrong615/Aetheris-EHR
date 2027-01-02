// What a pair of glasses costs: the page and the public demo (lib/glassesMoney.ts) against the cases the server is held to (backend/tests/glasses_money_cases.json), and random bills counted a second way. No browser: node --experimental-transform-types e2e/glasses_money_unit.mjs
import { readFileSync } from 'node:fs';
import { cents, parts, price } from '../lib/glassesMoney.ts';
const cases = JSON.parse(readFileSync(new URL('../../backend/tests/glasses_money_cases.json', import.meta.url)));
let bad = 0, n = 0; const is = (what, got, want) => { n++; if (JSON.stringify(got) !== JSON.stringify(want)) { bad++; console.error(`FAILED: ${what} -> ${JSON.stringify(got)}, wanted ${JSON.stringify(want)}`); } };
for (const c of cases) {
  const got = price(parts(...c.of), c.listed, c.was ?? null, c.ask);
  if (c.gives) is(c.name, got, c.gives);
  for (const k of ['missing', 'error', 'pays', 'tax']) if (c[k] !== undefined) is(`${c.name}: ${k}`, got[k], c[k]);
  if (c.by_hand) is(`${c.name}: by hand`, got.lines.filter((l) => l[3]).map((l) => l[0]), c.by_hand);
  if (c.keys) is(`${c.name}: lines`, got.lines.map((l) => l[0]), c.keys);
}
let seed = Number(process.env.SEED || 7); const r = (k) => { seed = (seed * 1103515245 + 12345) % 2147483648; return Math.floor(seed / 65536) % k; };
for (let i = 0; i < 5000; i++) {      // whole numbers only, tax in thousandths of a percent
  const a = [r(30000), r(30000), r(9000)], rate = r(12000), less = r(a[0] + 1), got = price(parts('distance', 'trivex', [], 'X'), { frame: a[0] / 100, distance: a[1] / 100, trivex: a[2] / 100, tax: rate / 1000 }, null, { discount: less / 100, why: 'test' });
  const net = BigInt(a[0] + a[1] + a[2] - less), tax = (net * BigInt(rate) * 2n + 100000n) / 200000n; is(`random ${i}`, [cents(got.tax), cents(got.pays)], [Number(tax), Number(net + tax)]);
}
console.log(`${n - bad} of ${n} prices right`); process.exit(bad ? 1 : 0);
