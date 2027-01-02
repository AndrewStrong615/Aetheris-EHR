// What this doctor usually writes: which of their own phrases fit what is being written (lib/encounter/usual.ts), no browser, no server:
//   node --experimental-transform-types e2e/usual_unit.mjs
import { bare, directionsFor, linesFor, returnsFor } from '../lib/encounter/usual.ts';

let n = 0;
const check = (ok, msg) => { if (!ok) { console.error('FAILED: ' + msg); process.exit(1); } n++; console.log('ok  ' + msg); };
const d = (name, sig, patients = 3, eye = true) => ({ name, sig, patients, eye }), l = (text, patients = 3) => ({ text, patients });
const U = { directions: [d('prednisolone acetate 1%', 'four times a day', 9), d('prednisolone acetate 1%', 'every two hours', 4), d('timolol 0.5%', 'twice a day'), d('timolol 0.25%', 'every morning'), d('erythromycin ointment', 'at bedtime'), d('prednisolone', '40 mg daily', 5, false)],
  returns: [{ text: 'Return in 1 week', days: 7, patients: 5 }, { text: 'Return in 4 weeks', days: 28, patients: 9 }, { text: 'Return in 6 months', days: 182, patients: 4 }],
  lines: [l('Warm compresses twice a day.', 9), l('Lid scrubs at bedtime.', 8), l('Wear sunglasses outdoors.', 5), l('Avoid rubbing the eyes.', 4)] };
const sigs = (name, eye = true) => directionsFor(U, name, eye).map((x) => `${x.say}${x.name ? ' / ' + x.name : ''}`).join(' | ');

check(sigs('Prednisolone acetate 1%') === 'four times a day | every two hours', 'the very same name: its directions, the most frequent first, no name beside them');
check(sigs('prednisolone') === 'four times a day / prednisolone acetate 1% | every two hours / prednisolone acetate 1%', 'the name alone: the name they were signed with stands beside them');
check(sigs('prednisolone', false) === '40 mg daily' && !sigs('prednisolone').includes('mg') && sigs('timolol 0.5%', false) === '', 'a tablet\'s directions never stand beside a drop, nor a drop\'s beside a tablet');
check(sigs('timolol 0.5%') === 'twice a day' && sigs('timolol 0.25%') === 'every morning', 'one strength never gets the directions of the other');
check(sigs('timolol') === 'twice a day / timolol 0.5% | every morning / timolol 0.25%', 'no strength said: both stand there, each with its own');
for (const x of ['timolol gel', 'timolol 1%', 'dorzolamide-timolol', 'dorzolamide timolol', 'erythromycin', 'prednisolone phosphate', 'pred', 'latanoprost', '', '0.5%', 'drops']) check(sigs(x) === '', `"${x}" is another medicine, or none: nothing`);
check(directionsFor(null, 'timolol 0.5%', true).length === 0 && returnsFor(null, '').length === 0 && linesFor(null, 'war', 3).offers.length === 0, 'without an answer of the server nothing is offered');

const back = (t) => returnsFor(U, t).map((x) => x.say).join(' | ');
check(back('').split(' | ').length === 3 && back('').startsWith('Return in 1 week'), 'an empty follow-up: all of them, the soonest first');
check(back('4') === 'Return in 4 weeks' && back('6 mo') === 'Return in 6 months' && back('ret') === back(''), 'what is typed narrows it');
check(back('Return in 4 weeks.') === '' && back('8 weeks') === '' && back('return in 14') === '', 'one that stands there, or that is not among them: no list');

const plan = (t, at = t.length) => { const g = linesFor(U, t, at); return { ...g, says: g.offers.map((x) => x.say).join(' | '), now: t.slice(g.at, at) }; };
check(plan('war').says === 'Warm compresses twice a day.' && plan('Warm com').now === 'Warm com', 'a sentence that is begun goes on as this doctor usually writes it');
check(plan('Start timolol. lid sc').now === 'lid sc' && plan('1. lid').says === 'Lid scrubs at bedtime.' && plan('- lid').now === 'lid' && plan('Plan: lid').says !== '', 'behind another sentence, in a list and behind "Plan:"');
for (const x of ['', 'wa', 'no lid scr', 'scrubs lid', 'Avoid: warm', 'Do not:\nwarm', 'Hold:\n- warm', 'Do not:\nRub the eyes.\nwarm', 'Avoid: contact lenses. warm', 'Left eye:\n1. Shield.\n2. warm', 'compresses', 'rubbing', 'the eyes', 'lid scrubs at bedtime.', 'Warm compresses twice a day. warm com', 'timolol']) check(plan(x).says === '', `${JSON.stringify(x)}: nothing`);
check(plan('war and more', 3).says === '' && plan('warm\nReturn in 4 weeks.', 4).says !== '', 'only at the end of a line, never in the middle of one');
check(plan('warm', 99).at === 0, 'a caret from before the text became shorter: still the sentence that stands there');

// Random plans: a press replaces the words that were begun and nothing else, and no offer ever stands for words that are not its own.
let seed = Number(process.env.SEED ?? 1); const r = () => { seed = (seed * 48271) % 2147483647; return seed / 2147483647; }, one = (xs) => xs[Math.floor(r() * xs.length)];
for (let k = 0; k < 20000; k++) {
  const before = Array.from({ length: Math.floor(r() * 3) }, () => one(['Start timolol twice a day.', 'Stop the steroid.', 'Order an OCT.\n', 'Do not:\n', 'Call us.'])).join(' '), whole = one(U.lines).text, begun = whole.slice(0, Math.floor(r() * whole.length)), rest = one(['', '\nReturn in 4 weeks.', ' more']);
  const lead = before && !/\n$/.test(before) ? before + ' ' : before, text = lead + begun + rest, g = linesFor(U, text, lead.length + begun.length);
  for (const o of g.offers) { const next = text.slice(0, g.at) + o.say + text.slice(lead.length + begun.length); if (next !== lead + o.say + rest || rest === ' more' || lead.trimEnd().endsWith(':') || !bare(begun).split(' ').every((w) => bare(o.say).split(' ').some((x) => x.startsWith(w)))) { console.error(JSON.stringify({ text, o, next })); process.exit(1); } }
}
check(true, '20,000 random plans: a press writes one whole sentence and touches no other word');
console.log(`usual: ${n} checks passed`);
