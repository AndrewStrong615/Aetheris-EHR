// What an answer to a reminder means (lib/texts.ts, the public demo) against the same answers as the server (backend/app/reminders.py). No browser: node --experimental-transform-types e2e/texts_unit.mjs
import { readFileSync } from 'node:fs';
import { read, text, when } from '../lib/texts.ts';
const here = (p) => JSON.parse(readFileSync(new URL(p, import.meta.url))), words = here('../../backend/tests/text_wordings.json'), lists = here('../lib/text_replies.json');
let bad = 0, n = 0; const is = (what, got, want) => { n++; if (got !== want) { bad++; console.error(`FAILED: ${what} -> ${got}, wanted ${want}`); } };
for (const [said, kind] of words) is(said, read(said), kind);
for (const k of ['yes', 'no', 'stop', 'start', 'wrong', 'thanks']) for (const w of lists[k]) { is(w, read(w), k); is(w + ' and my eye hurts', read(w + ' and my eye hurts'), 'other'); }
const t = text('reminder', { name: 'Clinic', phone: '(214) 555-0100' }, { first: 'Nora', when: when(new Date(2027, 0, 5, 10).toISOString(), 'Dr. A', new Date(2027, 0, 4, 12)) });
is('the text', t.startsWith('Clinic: Nora, your visit is tomorrow, Tuesday, Jan 5 at 10:00 AM with Dr. A'), true); is('a thumb of another phone', read(`Liked “${t}”`, t), 'yes'); is('about something else', read('Liked “See you tomorrow then”', t), 'other');
console.log(`${n - bad} of ${n} answers read as on the server`); process.exit(bad ? 1 : 0);
