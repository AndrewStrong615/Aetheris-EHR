// The special exams without a browser: which sentences give numbers, and random exams whose every number is known (SEED=, N=).
import assert from 'node:assert';
import { any, bed, boxesOf, calledFor, cell, read, worth, write, DIRECTIONS, ROWS } from '../lib/encounter/special.ts';

let n = 0; const same = (a, b, say) => { n++; assert.deepStrictEqual(JSON.parse(JSON.stringify(a)), b, say); };
const grid = (s) => read(s).grids.map((g) => [g.worn, g.at]), rows = (s) => read(s).rows;
const WORDS = [      // sentence -> its grids
  ['Esotropia 25 prism diopters at distance, 30 at near.', [['', { D: 'ET 25', N: 'ET 30' }]]],
  ['With glasses, ET 20 distance, 25 near, without glasses ET 40 at distance and 50 at near.', [['cc', { D: 'ET 20', N: 'ET 25' }], ['sc', { D: 'ET 40', N: 'ET 50' }]]],
  ['ET 25 at distance, 30 at near with correction.', [['cc', { D: 'ET 25', N: 'ET 30' }]]],
  ['Right hypertropia 6 in primary, 10 in left gaze, 2 in right gaze.', [['', { D: 'RHT 6', left: 'RHT 10', right: 'RHT 2' }]]],
  ['RHT 6 in primary. Head tilt right 14, head tilt left 2.', [['', { D: 'RHT 6', tiltright: 'RHT 14', tiltleft: 'RHT 2' }]]],
  ['ET 8 at distance and near.', [['', { D: 'ET 8', N: 'ET 8' }]]],
  ['ET 20 and LHT 4 in right gaze.', [['', { right: 'ET 20, LHT 4' }]]],
  ['Orthotropic at distance and near.', [['', { D: 'ortho', N: 'ortho' }]]],
  ['Alternate cover test: exotropia 30 distance, 20 near.', [['', { D: 'XT 30', N: 'XT 20' }]]],
  ['Intermittent exotropia 20 at distance, 10 near.', [['', { D: 'X(T) 20', N: 'X(T) 10' }]]],
  ['Right gaze ET 8, left gaze ET 8, upgaze ET 4, downgaze ET 14.', [['', { right: 'ET 8', left: 'ET 8', up: 'ET 4', down: 'ET 14' }]]],
];
for (const [s, want] of WORDS) { same(grid(s), want, s); same(read(s).left, [], s); }
// one word that is not known, a number without a place, two values for one place: the sentence stays words
for (const s of ['ET 25.', 'ET 25 at distance, LHT 4.', 'Head tilt right 14, head tilt left 2.', 'ET 25 distance, 30 near with correction, 40 without correction.', 'ET about the same at distance 20.', 'ET 25 at distance, measured poorly, 30 at near.', 'ET 20 at distance, ET 25 at distance.',
  'ET was 40 at distance before surgery.', 'Right gaze 20.', 'Hypertropia 6 right at distance.', 'ET 20 not at near.', 'No esotropia 20 at distance.', 'ET 10 to 15 at distance.']) { same(grid(s), [], s); same(read(s).left, [s], s); }
const PAIRS = [
  ['MRD1 1 right, 4 left.', { mrd1: { od: '1', os: '4' } }], ['MRD1 right 1, left 4.', { mrd1: { od: '1', os: '4' } }], ['MRD1 minus 1 left, 3.5 right.', { mrd1: { od: '3.5', os: '-1' } }],
  ['Levator function 13 right and 15 left.', { levator: { od: '13', os: '15' } }], ['MRD1 1 right, 4 left, lid crease 9 right, 8 left.', { mrd1: { od: '1', os: '4' }, crease: { od: '9', os: '8' } }],
  ['Right eye MRD1 1, levator function 13, left eye MRD1 4, levator function 15.', { mrd1: { od: '1', os: '4' }, levator: { od: '13', os: '15' } }],
  ['Keratometry 44.5 by 46.2 right, 44.0/47.8 left.', { k: { od: '44.5 / 46.2', os: '44.0 / 47.8' } }], ['K max 47.1 right, 50.6 left.', { kmax: { od: '47.1', os: '50.6' } }],
  ['Pachymetry 522 microns right, 488 microns left.', { cct: { od: '522', os: '488' } }], ['Flap 110 microns, ablation depth 75 right and 80 left.', { flap: { od: '110', os: '110' }, ablation: { od: '75', os: '80' } }],
  ['Right eye CSM, left eye CSNM.', { fix: { od: 'CSM', os: 'CSNM' } }], ['Central, steady, and maintained right eye, central, steady, not maintained left eye.', { fix: { od: 'CSM', os: 'CSNM' } }], ['Vision fixes and follows both eyes.', { fix: { od: 'F&F', os: 'F&F' } }],
  ['Inferior oblique overaction 2 plus both eyes.', { ioo: { od: '2+', os: '2+' } }], ['Stereo 400 seconds of arc.', { stereo: { od: '400', os: '400' } }], ['No lagophthalmos both eyes.', { lag: { od: 'none', os: 'none' } }], ['Lagophthalmos 2 mm left.', { lag: { os: '2' } }],
  ['Dark pupils 6.5 both eyes, optical zone 6.5.', { pupil: { od: '6.5', os: '6.5' }, zone: { od: '6.5', os: '6.5' } }],
];
for (const [s, want] of PAIRS) { same(rows(s), want, s); same(read(s).left, [], s); }
for (const s of ['MRD1 1.', 'MRD1 1 right, 4.', 'MRD1 was 1 right before surgery.', 'MRD1 1 right, 2 right.', 'Levator function good right.', 'Pachymetry 522 right, left eye 488 or 490.', 'Schirmer, 4, right, 9, left.', 'MRD1 1 MRD2 5 right.', 'No lagophthalmos.', 'K max 47.1 right, right gaze full.', 'MRD1 not 1 right.'])
  { same(rows(s), {}, s); same(read(s).left, [s], s); }
same(read('Right eye dominant. Contact lenses out for 2 weeks. V pattern.').notes, ['Dominant eye: right', 'Contact lenses out for 2 weeks', 'V pattern'], 'one line each');
// ordinary visits change nothing
for (const s of ['Gonioscopy open to scleral spur both eyes.', 'Pachymetry 522 right, 530 left.', 'Schirmer 4 right, 9 left.', 'Hertel 19 right, 21 left.', 'Stereo 40 seconds.', '', null]) { n++; assert.ok(!any(read(s)), String(s)); }
same(bed(rows('Pachymetry 522 right, 488 left. Flap 110, ablation depth 75 right and 130 left.'), 'od'), { t: 522, f: 110, a: 75, left: 337, share: 35.4, said: null, low: false, much: false }, 'bed right');
{ const b = bed(rows('Pachymetry 522 right, 488 left. Flap 110, ablation depth 75 right and 130 left. Residual bed 260 left.'), 'os'); same([b.left, b.low, b.much, b.said], [248, true, true, 260], 'bed left'); }
same(bed(rows('Pachymetry 522 right. Ablation depth 75 right.'), 'od'), null, 'no flap: surface laser is not worked out');
same([cell('25', { D: 'ET 20' }), cell('et 25', {}), cell('x(t) 12', {}), cell('ortho', {}), cell('lhypot 4', {}), cell('25', {})], ['ET 25', 'ET 25', 'X(T) 12', 'ortho', 'LHypoT 4', '25'], 'what is typed');
const C = (r, p = [], a = 40) => calledFor(r, p, a);
for (const r of ['Annual eye exam', 'Dry eyes', 'Cataract evaluation, s/p LASIK 2009', 'Had LASIK, now blurry', 'Glaucoma follow-up', 'Blurred vision', 'Flashes and floaters', 'History of ptosis', 'Cannot smile, droopy face'.replace('droopy', 'weak'), 'Red eye', null]) same(C(r), [], String(r));
same([C('Lazy eye check'), C('Droopy eyelids'), C('LASIK evaluation'), C('Keratoconus follow-up'), C('Well child', [], 5), C('Check', [{ code: 'H50.00' }]), C('Check', [{ code: 'H02.401' }])], [['align'], ['lids'], ['laser'], ['cornea'], ['align'], ['align'], ['lids']], 'called for');

// Random exams with known numbers: written from boxes, and spoken in other orders, each read back whole.
let seed = Number(process.env.SEED ?? 7); const N = Number(process.env.N ?? 20000), rnd = (k) => { seed = (seed * 1103515245 + 12345) % 2147483648; return Math.floor((seed / 2147483648) * k); }, pick = (xs) => xs[rnd(xs.length)];
const PLACES_ = [...DIRECTIONS, 'N', 'tiltright', 'tiltleft'], SAY = { upright: ['up and right'], up: ['upgaze'], upleft: ['up and left'], right: ['right gaze', 'gaze right'], D: ['distance', 'at distance', 'in primary'], left: ['left gaze', 'in left gaze'], downright: ['down and right'], down: ['downgaze', 'in downgaze'], downleft: ['down and left'], N: ['near', 'at near'], tiltright: ['head tilt right', 'right head tilt'], tiltleft: ['head tilt left', 'with'.slice(4) + 'left head tilt'] };
const LONG = { ET: ['ET', 'esotropia'], XT: ['XT', 'exotropia'], 'E(T)': ['E(T)', 'intermittent esotropia'], RHT: ['RHT', 'right hypertropia'], LHT: ['LHT', 'left hypertropia'], LHypoT: ['left hypotropia', 'LHypoT'] };
const value = { mrd1: () => pick(['-1', '0', '1', '2.5', '4']), k: () => `${40 + rnd(9)}.${rnd(10)} / ${44 + rnd(9)}.${rnd(10)}`, fix: () => pick(['CSM', 'CSNM', 'F&F']), stereo: () => pick(['40', '400', 'none']), ioo: () => `${1 + rnd(4)}+`, soo: () => `${1 + rnd(4)}+`, lag: () => pick(['none', '1', '2']), cct: () => String(430 + rnd(200)), cells: () => String(700 + rnd(2200)), osm: () => String(280 + rnd(60)), oxford: () => String(rnd(6)), flap: () => String(90 + rnd(60)), ablation: () => String(10 + rnd(120)), bed: () => String(230 + rnd(200)) };
for (let i = 0; i < N; i++) {
  const b = { grids: {}, rows: {}, other: '' };
  for (const w of ['cc', 'sc', '']) if (!rnd(3)) { const at = {}; for (const p of PLACES_) if (!rnd(2)) at[p] = rnd(8) ? `${pick(Object.keys(LONG))} ${1 + rnd(60)}` : 'ortho'; if (Object.keys(at).length) b.grids[w] = at; }
  for (const k of Object.keys(ROWS)) if (!rnd(4)) { const v = value[k] ?? (() => String(1 + rnd(20))), od = v(), os = ROWS[k].both && k === 'stereo' ? od : v(), e = rnd(3); b.rows[k] = k === 'stereo' || !e ? { od, os } : e === 1 ? { od } : { os }; }
  const text = write(b), back = boxesOf(text); n++;
  assert.deepStrictEqual([back.grids, back.rows, back.other], [b.grids, b.rows, ''], text);
  // the same numbers as somebody says them: another order, long names, "and" or a comma, the deviation said once
  const w = pick(['', 'cc', 'sc']), one = pick(Object.keys(LONG)), at = {}, parts = []; let first = true;
  for (const p of PLACES_.filter(() => !rnd(3)).sort(() => rnd(3) - 1)) { const v = 1 + rnd(50), d = first || !rnd(3) ? `${pick(LONG[one])} ` : ''; at[p] = `${one} ${v}`; parts.push(rnd(2) || p.startsWith('tilt') ? `${pick(SAY[p])} ${d}${v}` : `${d}${v}${pick(['', ' prism diopters', ' PD'])} ${pick(SAY[p])}`); first = false; }
  if (!parts.length) continue;
  const said = `${w === 'cc' ? 'With glasses, ' : w === 'sc' ? 'Without correction, ' : ''}${parts.join(', ')}.`, r = read(said.charAt(0).toUpperCase() + said.slice(1)); n++;
  assert.deepStrictEqual(r.grids.map((g) => [g.worn, g.at]), [[w, Object.fromEntries(Object.entries(at))]].map(([x, y]) => [x, y]), said);
}
console.log(`special exams: ${n} checks passed`);
