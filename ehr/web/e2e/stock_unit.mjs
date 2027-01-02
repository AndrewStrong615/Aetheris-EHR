// The barcode of a drug box (lib/stock.ts): what is read is right, and what cannot be sure is left empty.  node e2e/stock_unit.mjs
import { findLot, inNote, lotKey, readCode } from '../lib/stock.ts';
let bad = 0;
const eq = (got, want, what) => { if (JSON.stringify(got) !== JSON.stringify(want)) { bad++; console.log('FAIL', what, JSON.stringify(got), 'not', JSON.stringify(want)); } };
const G = '00361755005017', GS = '\x1d', r = (lot, expires, gtin = G) => ({ gtin, lot, expires });
const check = (g) => { const d = [...g].reduce((n, c, i) => n + Number(c) * (i % 2 ? 1 : 3), 0) % 10; return g + ((10 - d) % 10); };
const g1 = check(G.slice(0, 13));
eq(readCode(`01${g1}17271231` + `10AB123`), r('AB123', '2027-12-31', g1), 'number, last day, lot');
eq(readCode(`]d201${g1}21SER99${GS}17270200${GS}10AB-123`), r('AB-123', '2027-02-28', g1), 'with separators; day 00 is the end of the month');
eq(readCode(`(01)${g1}(17)280229(10)X1(21)55`), r('X1', '2028-02-29', g1), 'typed with brackets');
eq(readCode(`(01) ${g1} (17) 280229 (10) X1`), r('X1', '2028-02-29', g1), 'with blanks');
eq(readCode(`01${g1}1727123110AB12321SER9`), r(null, '2027-12-31', g1), 'separator swallowed: where the lot ends is not known');
eq(readCode(`01${g1}21SER${'10AB123'}17271231`), r(null, null, g1), 'the serial number first, separator swallowed: nothing is sure');
eq(readCode(`01${g1}17271331` + `10A1`), r('A1', null, g1), 'month 13'); eq(readCode(`01${g1}17270231` + `10A1`), r('A1', null, g1), 'February 31');
eq(readCode(`01${g1.slice(0, 13)}${(Number(g1[13]) + 1) % 10}10A1`), null, 'a digit misread');
// what a separate reviewer got past the first version
for (const [tail, why] of [['10AB123301', 'a count behind it'], ['10AB12324055', 'an extra number behind it'], [`10AB12321SER9${GS}`, 'a separator at the very end proves nothing'], ['10AB12391XY', 'the maker’s own number behind it']]) eq(readCode(`01${g1}17271231${tail}`), r(null, '2027-12-31', g1), why);
for (const sep of ['<GS>', '^]', '|']) eq(readCode(`01${g1}1727123110AB123${sep}21SER9`), r('AB123', '2027-12-31', g1), `separator typed as ${sep}`);
eq(readCode(`01${g1}1799123110A1`), r('A1', null, g1), 'the year 99 is 1999: read it on the box');
eq(readCode(`01${g1}1727123110A#1`), r(null, '2027-12-31', g1), 'a sign that stands in no lot number'); eq(lotKey('Ä12'), '', 'not lot 12');
for (const x of ['AB123', '', 'lot 10', '0112', '(99)x', 'https://x.example', `01${g1}99hello`]) eq(readCode(x), null, `no barcode of a box: ${x}`);
eq([lotKey('Lot # ab-123'), lotKey('LOTUS1'), lotKey('lot no 5')], ['AB123', 'LOTUS1', '5'], 'one lot, several spellings');

const L = (lot_id, product, lot, gtin = null, source = 'bought') => ({ lot_id, product, lot, lot_key: lotKey(lot), gtin, source });
const shelf = [L(1, 'Eylea', 'AB1', g1), L(2, 'Vabysmo', 'AB1'), L(3, 'Eylea', 'C2', g1), L(4, 'Eylea', 'C2', g1, 'sample')];
eq(findLot(`01${g1}10AB1`, shelf)?.lot_id, 1, 'the product number decides between two drugs with one lot number');
eq(findLot('ab1', shelf), 'several', 'typed alone it may be either'); eq(findLot('c2', shelf), 'several', 'bought and a sample'); eq(findLot('zz', shelf), null, 'not here');
const other = check('0999999999999'); eq(findLot(`01${other}10AB1`, shelf)?.lot_id, 2, 'an unknown product number: never a lot whose own number is known and different');

const d = { eye: 'OD', drug: 'aflibercept (Eylea)' };
eq([[{ eye: 'OD', drug: 'aflibercept (Eylea)' }], [{ eye: 'OD', drug: 'Eylea' }], [{ eye: 'OD', drug: null }], [{ eye: 'OS', drug: 'aflibercept (Eylea)' }], [{ eye: 'OD', drug: 'faricimab (Vabysmo)' }], [{ eye: 'OD', drug: 'aflibercept 8 mg (Eylea HD)' }], []].map((x) => inNote(d, x)),
  [true, true, true, false, false, false, false], 'taken out and in the note');

// random codes put together from known parts: whatever is read is what was put in
let n = 0; const rnd = (k) => Math.floor(Math.random() * k), A = 'ABCDEFGHJKLMNPQRSTUVWXYZ0123456789-';
for (let i = 0; i < 20000; i++) {
  const g = check(String(rnd(1e9)).padStart(13, '0')), lot = Array.from({ length: 1 + rnd(10) }, () => A[rnd(A.length)]).join('').replace(/^-+/, 'A'), ser = Array.from({ length: 1 + rnd(8) }, () => A[rnd(A.length)]).join('');
  const m = 1 + rnd(12), day = rnd(29), until = `28${String(m).padStart(2, '0')}${String(day).padStart(2, '0')}`, sep = rnd(2) ? GS : '';
  const parts = [['17', until], ['10', lot], ['21', ser]].sort(() => Math.random() - 0.5), text = `01${g}` + parts.map(([a, v], k) => a + v + (a !== '17' && k < 2 ? sep : '')).join('');
  const got = readCode(text); if (!got) continue; n++;
  if (got.gtin !== g || got.lot !== null && got.lot !== lot || got.expires !== null && got.expires.replaceAll('-', '').slice(2, 6) !== until.slice(0, 4)) { bad++; if (bad < 9) console.log('FAIL random', JSON.stringify(text), got, lot, until); }
}
console.log(bad ? `${bad} failed` : `ok, ${n} random codes`); process.exit(bad ? 1 : 0);
