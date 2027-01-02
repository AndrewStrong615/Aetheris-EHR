// Unit checks of the physician's "Overdue with the staff" rows (lib/late.ts), no browser, no server:
//   node e2e/late_unit.mjs        (Node 22.18+ strips the TypeScript types by itself)
import { byPatient, sameWords } from '../lib/late.ts';
import { birthWords, canComplete } from '../lib/time.ts';

const check = (ok, msg) => { if (!ok) { console.error('FAILED: ' + msg); process.exit(1); } console.log('ok  ' + msg); };
const recall = (patient_id, due_on, title = 'Return visit not booked: wet AMD') => ({ recall_id: patient_id + due_on, patient_id, kind: 'recall', title, eye: null, role: 'frontdesk', urgent: false, due_on, detail: '214' });
const rows = [recall('a', '2026-07-08'), recall('b', '2026-08-01'), recall('a', '2026-08-19'), { ...recall('a', null, 'Visual field at next visit'), kind: 'order' }];
const people = byPatient(rows);
check(people.length === 2 && people[0].length === 3, 'one row per patient, in the order the list came');
const said = sameWords(people[0]);
check(said.length === 2 && said[0].map((t) => t.due_on).join() === '2026-07-08,2026-08-19', 'the same words once, with every date');
check(sameWords([rows[0], { ...rows[0], urgent: true }]).length === 2, 'an urgent one is never folded into one that is not');
check(people.flatMap(sameWords).flat().length === rows.length, 'nothing is dropped');

const year = new Date().getFullYear();
check(birthWords(`${year}-01-01`).includes(String(year)) && birthWords(null) === '', 'a birthday always has its year');

// which follow-ups a visit may complete: on day 1 after an operation the visits of week 1 and month 1 are not offered
const after = (id, due_on, more = {}) => ({ recall_id: id, due_on, surgery_id: 's1', booked_for_this_visit: false, ...more }), day = '2027-01-02', ids = (...a) => canComplete(...a).map((r) => r.recall_id).join();
const three = [after('d1', day, { booked_for_this_visit: true }), after('w1', '2027-01-08'), after('m1', '2027-01-31')];
check(ids(three, new Set(['d1']), day) === 'd1' && ids(three, new Set(), day) === 'd1', 'day 1: only day 1 is offered, ticked or not');
check(ids(three, new Set(['d1', 'w1']), day) === 'd1,w1', 'what is ticked always stands there');
check(ids([after('d1', '2027-01-01'), after('w1', day, { booked_for_this_visit: true }), after('m1', '2027-01-31')], null, day) === 'd1,w1', 'week 1: a day 1 that was missed still stands there');
check(ids([after('d1', '2026-12-28', { booked_for_this_visit: true }), after('w1', '2027-01-04'), after('m1', '2027-01-31')], null, day) === 'd1,w1', 'day 1 came six days late: week 1, due in two days, is offered too');
check(ids([after('w1', '2027-01-08'), after('m1', '2027-01-31')], null, day) === 'w1,m1', 'none of them booked for today: all are offered');
check(ids(three.slice(1), null, day, true) === '', 'signed: the ones that are still to come are not asked about');
check(ids([...three, after('o', '2027-01-20', { surgery_id: 's2' }), after('g', '2027-04-02', { surgery_id: null })], new Set(['d1']), day) === 'd1,o,g', 'another operation and an ordinary return visit are offered as before');
