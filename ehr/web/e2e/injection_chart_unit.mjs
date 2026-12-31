// The line in the signing window about an injected eye whose vision nobody filled in (lib/encounter/injection.ts), without a browser: when it stands there, what stands beside it.
//   node --experimental-transform-types e2e/injection_chart_unit.mjs
import { visionMissing } from '../lib/encounter/injection.ts';

let n = 0;
const eq = (a, b, msg) => { if (JSON.stringify(a) !== JSON.stringify(b)) { console.error(`FAILED: ${msg}: ${JSON.stringify(a)} instead of ${JSON.stringify(b)}`); process.exit(1); } n++; };
const check = (ok, msg) => eq(!!ok, true, msg);
const note = (procedures, findings = {}) => ({ billing: { procedures: procedures.map(([code, ...modifiers]) => ({ code, description: '', modifiers })), diagnostics: [], icd10_codes: [] }, treatments: [], findings });
const visit = (more = {}, findings = {}) => ({ encounter_id: 'now', date_of_service: '2026-12-31', findings, context: { trend: [], treatments: [], mixed_up: null, ...more } });
const row = (id, day, f = {}, amended = false) => ({ encounter_id: id, date_of_service: day, amended, ...f });
const shot = (id, day, eye, drug, more = {}) => ({ treatment_id: id + eye, encounter_id: id, code: '67028', name: 'Intravitreal injection', eye, drug, lot: null, done_on: day, note: null, source: 'signed visit', ...more });
const said = (nn, v) => visionMissing(nn, v, (d) => d), OD = ['67028', 'RT'], text = (nn, v) => said(nn, v).map((x) => `${x.eye} ${x.text}`).join(' | ');

// ---- when
eq(text(note([OD]), visit()), 'OD Not filled in for today.', 'an injected eye without a vision');
eq(said(note([OD]), visit({}, { va_cc_od: 'HM' })), [], 'the technician measured it: hand motion is a vision');
eq(said(note([OD], { va_sc_od: '20/40' }), visit()), [], 'the note holds it');
eq(text(note([OD], { va_sc_os: '20/40', iop_od: 14 }), visit({}, { va_cc_os: '20/20', va_cc_od: '', va_sc_od: null })), 'OD Not filled in for today.', 'the other eye\'s vision, or a pressure, is not this eye\'s vision');
eq(said(note([['67028', '50']]), visit({}, { va_cc_os: '20/20' })).map((x) => x.eye), ['OD'], 'both eyes injected, one measured');
eq(said(note([['67028', '50'], ['67028', 'LT']]), visit()).map((x) => x.eye), ['OD', 'OS'], 'one line for each eye, never two');
for (const code of ['66984', '66821', '67210', '68200', '67515', '67500', '92134']) eq(said(note([[code, 'RT']]), visit()), [], `${code} is no injection into the eye`);
for (const code of ['67516', '67027', '0465T']) eq(said(note([[code, 'LT']]), visit()).map((x) => x.eye), ['OS'], `${code} goes into the eye`);
eq(said(note([]), visit()), [], 'an ordinary visit');
eq(said(note([OD]), { encounter_id: 'now', date_of_service: '2026-12-31' }).length, 1, 'a chart that did not arrive breaks nothing');

// ---- what stands beside it
const a = row('a', '2026-12-01', { va_cc_od: '20/50', va_sc_od: '20/80', va_cc_os: '20/20' }), b = row('b', '2026-10-06', { va_cc_od: '20/70' }, true), c = row('c', '2026-12-15', { iop_od: 14 });
eq(text(note([OD]), visit({ trend: [a, b], treatments: [shot('a', '2026-12-01', 'OD', 'aflibercept (Eylea)')] })),
  'OD Not filled in for today. Last 20/50 cc, 20/80 sc on 2026-12-01, at the last injection: aflibercept (Eylea), 4 weeks 2 days ago.', 'measured at the last injection: said once, both kinds named');
eq(text(note([OD]), visit({ trend: [c, a, b], treatments: [shot('b', '2026-10-06', 'OD', null), shot('a', '2026-12-01', 'OS', 'Vabysmo')] })),
  'OD Not filled in for today. Last 20/50 cc, 20/80 sc on 2026-12-01. Last injection 2026-10-06: Intravitreal injection, drug not recorded, 12 weeks 2 days ago; vision then 20/70 cc (note corrected later).', 'an older injection has the vision of its own day; the other eye\'s injection is not this eye\'s');
eq(text(note([OD]), visit({ trend: [c], treatments: [shot('c', '2026-12-15', 'OD', 'Eylea')] })), 'OD Not filled in for today. Not at the last signed visit either. Last injection 2026-12-15: Eylea, 2 weeks 2 days ago.', 'nor at the last visit');
eq(text(note([OD]), visit({ trend: [b], treatments: [shot(null, '2026-10-06', 'OD', 'Avastin', { source: 'typed' })] })), 'OD Not filled in for today. Last 20/70 cc on 2026-10-06 (note corrected later), at the last injection: Avastin, 12 weeks 2 days ago.', 'typed in by hand: the visit of its day');
check(text(note([OD]), visit({ trend: [b], treatments: [shot('x', '2026-12-10', 'NA', 'Avastin'), shot('b', '2026-10-06', 'OD', 'Eylea')] })).endsWith(' ago. An injection on 2026-12-10 is on file without its eye.'), 'a newer injection without an eye may have been this eye: it is said');
eq(text(note([OD]), visit({ mixed_up: 'Two people', trend: [a], treatments: [shot('a', '2026-12-01', 'OD', 'Eylea')] })), 'OD Not filled in for today.', 'a chart two people shared: no history');
eq(text(note([OD]), visit({ treatments: [shot('a', '2026-12-01', 'OD', 'Eylea', { removed_at: '2026-12-02' }), shot('z', '2026-12-05', 'OD', 'drops', { name: 'Sub-Tenon injection', code: '67515' }), shot('now', '2026-12-31', 'OD', 'Eylea')] })), 'OD Not filled in for today.', 'taken off as a mistake, beside the eye, or this very visit: not the last injection');

// ---- random charts against a second account: no line where any vision stands; every number and drug in a line belongs to that eye and is the newest one
const pick = (l) => l[Math.floor(rnd() * l.length)], N = Number(process.env.CHARTS || 3000); let seed = Number(process.env.SEED || 7), lines = 0;
const rnd = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
for (let i = 0; i < N; i++) {
  let v = 20; const value = () => (rnd() < 0.4 ? `20/${++v}` : null);      // every number once, so that it is known whose it is
  const trend = Array.from({ length: Math.floor(rnd() * 5) }, (_, j) => row('v' + j, `2026-${String(11 - 2 * j).padStart(2, '0')}-10`, { va_cc_od: value(), va_sc_od: value(), va_cc_os: value(), va_sc_os: value() }));
  const treatments = trend.flatMap((t, j) => (rnd() < 0.6 ? [shot(t.encounter_id, t.date_of_service, pick(['OD', 'OS', 'NA']), 'drug' + j)] : []));
  const today = { va_cc_od: rnd() < 0.3 ? '20/11' : null, va_sc_os: rnd() < 0.3 ? 'CF 3 FT' : '' }, own = { va_sc_od: rnd() < 0.2 ? 'NLP' : undefined }, mods = pick([['RT'], ['LT'], ['50']]);
  const out = said(note([['67028', ...mods]], own), visit({ trend, treatments }, today));
  const want = (mods[0] === 'RT' ? ['OD'] : mods[0] === 'LT' ? ['OS'] : ['OD', 'OS']).filter((eye) => (eye === 'OD' ? !today.va_cc_od && !own.va_sc_od : !today.va_sc_os));
  eq(out.map((x) => x.eye), want, 'which eyes');
  for (const { eye, text: t } of out) {
    lines++; const e = eye.toLowerCase(), mine = trend.map((r) => ['cc', 'sc'].map((k) => [r[`va_${k}_${e}`], k]).filter(([x]) => x)), newest = mine.find((m) => m.length), shots = treatments.filter((s) => s.eye === eye), at = shots[0] && mine[Number(shots[0].encounter_id.slice(1))];
    eq([...new Set([...t.matchAll(/(20\/\d+) (cc|sc)/g)].map((m) => m[0]))].sort(), [...new Set([...(newest ?? []), ...(at ?? [])].map((m) => m.join(' ')))].sort(), `the numbers of ${eye} in "${t}"`);
    eq([...t.matchAll(/drug\d/g)].map((m) => m[0]), shots[0] ? [shots[0].drug] : [], `the last drug of ${eye} in "${t}"`);
    check(!/\b(should|must|due|forgot|missing|undefined|null|NaN)\b/.test(t), `no judgment: ${t}`);
  }
}
check(lines > N / 2, 'the random charts did bring lines');
console.log(`ALL OK (${n} checks, ${lines} lines on ${N} charts)`);
