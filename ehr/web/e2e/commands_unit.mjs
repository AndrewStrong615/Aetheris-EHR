// What the assistant understands as something to do ("Book Nora tomorrow at 3"; lib/assistant/commands.ts), without a browser:
//   node --experimental-transform-types e2e/commands_unit.mjs
// Three parts: whole wordings and what is read in them; commands put together from parts whose truth is known; and every dictation the reviewers ever wrote for the
// backend, in which hardly anything may be a command. SEED=, N= for more random ones.
import { readdirSync, readFileSync } from 'node:fs';
import { command, namesIn, without } from '../lib/assistant/commands.ts';
const today = '2026-12-30';      // a Wednesday
let n = 0, bad = 0; const eq = (a, b, what) => { n++; if (JSON.stringify(a) !== JSON.stringify(b)) { bad++; if (bad < 40) console.log(`FAILED ${what}: ${JSON.stringify(a)} instead of ${JSON.stringify(b)}`); } };
const sorted = (x) => Array.isArray(x) ? x.map(sorted) : x && typeof x === 'object' ? Object.fromEntries(Object.keys(x).sort().map((k) => [k, sorted(x[k])])) : x;
const is = (words, want, visit = false) => eq(sorted(command(words, { today, visit })), sorted(want && (Array.isArray(want) ? want : [want])), `${visit ? 'in a visit: ' : ''}${words}`);
const open = (who, what = '', then) => ({ do: 'open', who, what, ...(then && { then }) }), page = (path, go = true) => ({ do: 'page', path, go });

// ---- open
for (const w of ['Open Nora Examplewood', 'open nora examplewood', 'Please open Nora Examplewood.', 'Can you pull up Nora Examplewood?', 'find Nora Examplewood', 'Go to Nora Examplewood', 'look up Mrs. Nora Examplewood', 'bring up the patient Nora Examplewood', 'Okay, open Nora Examplewood please']) eq(command(w, { today })?.map((c) => [c.do, c.who.toLowerCase(), c.what]), [['open', 'nora examplewood', '']], w);
is("Open Nora's chart", open('Nora', 'chart')); is('open noras chart', open('noras', 'chart'));      // (the search tries it without the s)
 is('Show me her chart', open('', 'chart')); is("Open Nora's visit", open('Nora', 'visit')); is('Open the bill of Nora', open('Nora', 'statement')); is('Open St. James', open('St. James')); is("Open Mary Ann O'Brien", open("Mary Ann O'Brien")); is('open garcia 3/14/1950', open('garcia 3/14/1950'));
is('Open Nora and show me her last pressure', open('Nora', '', 'show me her last pressure')); is('Open Nora, then what is her target pressure?', open('Nora', '', 'what is her target pressure?'));
for (const [w, p] of [['open the schedule', '/patients?show=day'], ['go to tasks', '/patients'], ['open patients', '/patients'], ['open balances', '/balances']]) is(w, page(p));
for (const w of ['Show Nora', 'open the last OCT', 'open her last visual field', 'show me the pressure history', 'pull up everybody with DME', 'find everyone on Flomax', 'What was her last pressure?', 'Is there a next visit?', 'open it', 'Nora', '', '   ', 'open']) is(w, null);
is('show the last visit', null); is('open the last visit', open('', 'last')); is("show Nora's last visit", open('Nora', 'last'));      // the first is a question about the open record
is('Switch to latanoprost at bedtime.', null); is('switch to Cosopt', null); is('switch to Nora', open('Nora'));      // a plan, and nobody of that name
// ---- what a separate reviewer walked past (2026-12-30): an allergy is a closed rule, "OD" behind a tablet is once a day, "for 3 days" is no time
for (const w of ['Nora tolerates penicillin', 'add allergy penicillin ruled out for Nora', 'add sulfa allergy for her mother', 'allergies of nora', 'add allergy sulfa no sorry penicillin for Nora']) is(w, null);
is('add an allergy', { do: 'allergy', who: '', substance: '', reaction: '' }); is('Nora is allergic to flubbox', { do: 'allergy', who: 'Nora', substance: 'Flubbox', reaction: '' });
for (const w of ['Nora takes aspirin 81 mg OD', 'Add aspirin 81 mg OD for Nora', 'add metformin 500 mg OD to her medications', 'Nora takes aspirin OD']) { n++; const r = command(w, { today }); if (r?.some((x) => x.do === 'medicine' && x.eye !== 'NA')) { bad++; console.log('FAILED an eye for a tablet: ' + w); } }
is('Nora takes latanoprost OD at bedtime', { do: 'medicine', who: 'Nora', name: 'Latanoprost', eye: 'OD', sig: 'at bedtime' });
is('Book Nora a week from Friday at 9.30', { do: 'book', who: 'Nora', day: '2027-01-08', time: '09:30' }); is('book Nora in 4 weeks', { do: 'book', who: 'Nora', day: '2027-01-27' }); is('Move Nora from Friday to Monday', { do: 'move', who: 'Nora', day: '2027-01-04' });
{ n++; const r = command('Book Nora tomorrow for 3 days', { today }); if (r?.[0]?.day !== '2026-12-31' || r[0].time) { bad++; console.log('FAILED for 3 days'); } }
is("What is Mrs. Long's phone number?", { do: 'phone', who: 'Long' }); is('Cancel Nora on Friday', { do: 'cancel', who: 'Nora', day: '2027-01-01' });
// ---- the schedule
is('Book Nora tomorrow at 3 for a pressure check', { do: 'book', who: 'Nora', day: '2026-12-31', time: '15:00', reason: 'Pressure check' }); is('Book Nora next Tuesday at 10:30 with Dr. Kim for pressure check', { do: 'book', who: 'Nora', day: '2027-01-05', time: '10:30', doctor: 'Kim', reason: 'Pressure check' });
is('Schedule an appointment for Nora on January 12 at 9 am', { do: 'book', who: 'Nora', day: '2027-01-12', time: '09:00' }); is('book her at noon', { do: 'book', who: '', time: '12:00' }); is('Book Nora', { do: 'book', who: 'Nora' });
is("Move Nora's appointment to Friday at 2", { do: 'move', who: 'Nora', day: '2027-01-01', time: '14:00' }); is('move nora appointment to Friday', { do: 'move', who: 'nora', day: '2027-01-01' }); is("Cancel Nora's appointment", { do: 'cancel', who: 'Nora' });
is('Check in Nora', { do: 'checkin', who: 'Nora' }); is('Check Nora in', { do: 'checkin', who: 'Nora' }); is('Nora is here', { do: 'checkin', who: 'Nora' }); is('start a visit for Nora', { do: 'walkin', who: 'Nora' });
is('Book Nora on 01/07/2027 at 10:30', { do: 'book', who: 'Nora', day: '2027-01-07', time: '10:30' }); is('Book Nora January 7th, 2027 at 3', { do: 'book', who: 'Nora', day: '2027-01-07', time: '15:00' }); is('Book Nora on 2027-01-07', { do: 'book', who: 'Nora', day: '2027-01-07' }); is('Book Nora on the 7th', { do: 'book', who: 'Nora', day: '2027-01-07' });
is('Book Maria Garcia 3/14/1950 tomorrow at 9', { do: 'book', who: 'Maria Garcia 3/14/1950', day: '2026-12-31', time: '09:00' }); is('Move Nora to Friday at 2 pm', { do: 'move', who: 'Nora', day: '2027-01-01', time: '14:00' });      // a day that is over is a birthday
for (const w of ['Book Nora on 2/30/2027', 'Book Nora on the 32nd', 'Move the laser to next week', 'Move Nora to the exam room', 'Change timolol to twice a day']) is(w, null);
for (const w of ["Mrs. Garcia's son is here.", 'Is Nora here?', 'Did you book Nora?', 'When is Nora booked?']) is(w, null);
// ---- a new patient
is('Register Maria Garcia 3/14/1950', { do: 'register', text: 'Maria Garcia 3/14/1950' }); is('add a new patient', { do: 'register', text: '' }); is('new patient Maria Garcia', { do: 'register', text: 'Maria Garcia' });
for (const w of ['New patient, 45 year old woman with keratoconus.', 'Register with the Commission for the Blind.', 'new patient exam today', 'New patient. He is 74. He takes Flomax.']) is(w, null);
// ---- the lists of a chart
const allergy = (who, ...x) => x.map(([substance, reaction = '']) => ({ do: 'allergy', who, substance, reaction })), med = (who, name, eye = 'NA', sig = '') => ({ do: 'medicine', who, name, eye, sig });
is('Add an allergy to sulfa (hives) for Nora', allergy('Nora', ['Sulfa', 'hives'])); is('add sulfa and latex to her allergies', allergy('', ['Sulfa'], ['Latex'])); is("Put penicillin on Nora's allergy list", allergy('Nora', ['Penicillin'])); is('Nora is allergic to penicillin, she gets a rash', allergy('Nora', ['Penicillin', 'rash']));
is('Allergies: penicillin, sulfa (rash)', allergy('', ['Penicillin'], ['Sulfa', 'rash'])); is('Allergies: codeine, nausea; latex', allergy('', ['Codeine', 'nausea'], ['Latex']));
is('add timolol twice a day both eyes to her medications', med('', 'Timolol', 'OU', 'twice a day')); is('Nora takes latanoprost at bedtime, both eyes', med('Nora', 'Latanoprost', 'OU', 'at bedtime')); is('He uses latanoprost in the right eye and timolol in the left eye.', [med('', 'Latanoprost', 'OD'), med('', 'Timolol', 'OS')]); is('She takes lisinopril and metformin.', [med('', 'Lisinopril'), med('', 'Metformin')]);
is('Add asthma to her problem list', { do: 'problem', who: '', description: 'Asthma', eye: 'NA' }); is("add glaucoma left eye to Nora's problems", { do: 'problem', who: 'Nora', description: 'Glaucoma', eye: 'OS' });
// a doubt, a relative, a correction, a second sentence, something that is no medicine: no form is filled in with it
for (const w of ['Allergies: none', 'Add no allergies', 'Is she allergic to sulfa?', 'She is not allergic to sulfa', 'She may be allergic to sulfa if', 'He is allergic to sulfa, sorry, penicillin.', 'He is allergic to sulfa, order an OCT of the macula both eyes', 'He is allergic to sulfa or penicillin', "Add his mother's penicillin allergy.", 'Add sulfa to her allergies. Sorry, penicillin.', 'Allergies: sulfa; meds: timolol.',
  'He takes care of his wife.', 'He uses Zoom for work every day.', 'She uses a walker.', 'He uses timolol in the right eye, latanoprost in both.', 'He takes everything but timolol.', 'He takes tamsulosin, sorry, terazosin.', 'He takes either warfarin or Eliquis.', 'I think he takes tamsulosin.', 'Does she take timolol?', 'He takes aspirin 81 mg od.', 'She stopped timolol', "Mrs. Garcia's mother takes warfarin.", 'Put this in Problem List.']) is(w, null);
// ---- the staff, the phone
is('Tell the front desk to call Nora about her glasses', { do: 'task', who: '', role: 'frontdesk', title: 'Call Nora about her glasses', names: ['Nora'] }); eq(command('ask the technician to repeat the field', { today })?.[0].role, 'technician', 'the technician'); is('Nora called, red eye since yesterday', { do: 'call', who: 'Nora', said: 'Red eye since yesterday' });
for (const w of ['has anybody called her', 'Nobody has called about the MRI, chase it.', 'optometrist called, IOP 48 OS', "dr patel's office called: disc edema both eyes", 'Pharmacy called about refill of timolol.']) is(w, null);
// ---- in an open visit: only what names somebody, or a list of the chart. An allergy of this patient goes through facts.ts, where it counts at once
is('Open Omar Testwell', open('Omar Testwell'), true); is("What was Omar's last pressure?", null, true); is('Add Flomax 0.4 mg daily to her meds', med('', 'Flomax 0.4 mg', 'NA', 'daily'), true); is('open the schedule', null, true); is('Tell the front desk to book a field', null, true);
for (const w of ['Add latex to her allergies', 'She is allergic to sulfa', 'Allergies: sulfa', 'He takes tamsulosin.', 'Book her in 7 weeks', 'Return in 7 weeks', 'new patient', 'Order an OCT of the nerve, both eyes', 'Open Omar. Pressure 18.', 'Cancel the OCT.', 'Start timolol right eye']) is(w, null, true);
// ---- names in other words
eq(namesIn("What was Omar Testwell's last pressure?", true), ['Omar Testwell'], 'a name in a question'); eq(namesIn('What was her last pressure?', true), [], 'no name');
eq(namesIn('Tell the front desk to call her daughter Maria', true), [], 'a relative is no patient'); eq(namesIn('his wife Ann Garcia wants the bill of Omar Testwell', true), ['Omar Testwell'], 'only the patient'); eq(without("What was Omar's last pressure?", 'Omar'), 'What was her last pressure?', 'asked on their own page');

// ---- put together from parts whose truth is known
{ let seed = +(process.env.SEED ?? 7); const r = () => ((seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff), pick = (a) => a[Math.floor(r() * a.length)];
  const NAMES = ['Nora', 'nora examplewood', 'Maria Garcia', "Mary Ann O'Brien", 'José Núñez', 'Anna-Lena Vogt', 'Otto Beispiel', 'de la Cruz', 'Kim', 'Rosa Testova'], DAYS = [['on 01/20/2027', '2027-01-20'], ['on the 20th', '2027-01-20'], ['tomorrow', '2026-12-31'], ['today', today], ['on Friday', '2027-01-01'], ['next Tuesday', '2027-01-05'], ['on January 12', '2027-01-12'], ['1/20', '2027-01-20'], ['in 2 weeks', '2027-01-13'], ['', undefined]],
    TIMES = [['at 3', '15:00'], ['at 9', '09:00'], ['at 10:30', '10:30'], ['at 2:15 pm', '14:15'], ['at 8 am', '08:00'], ['at noon', '12:00'], ['at 11:45', '11:45'], ['', undefined]], WHY = [['for eye pain', 'Eye pain'], ['for a dilated exam', 'Dilated exam'], ['for an injection in the left eye', 'Injection in the left eye'], ['because of new floaters', 'New floaters'], ['', undefined]],
    SUBST = [['sulfa', 'Sulfa'], ['penicillin', 'Penicillin'], ['adhesive tape', 'Adhesive tape'], ['Vigamox', 'Vigamox']], HOW = [['', ''], [' (hives)', 'hives'], [' (swelling, trouble breathing)', 'swelling, trouble breathing']], DRUG = ['timolol', 'latanoprost 0.005%', 'Combigan', 'prednisone 5 mg', 'Eliquis'], EYE = [['', 'NA'], [' both eyes', 'OU'], [' right eye', 'OD'], [' in the left eye', 'OS']], SIG = ['', ' twice a day', ' at bedtime', ' every 4 hours'];
  const cap = (s) => s[0].toUpperCase() + s.slice(1);
  for (let i = 0; i < +(process.env.N ?? 6000); i++) {
    const who = pick(NAMES), [d, day] = pick(DAYS), [t, time] = pick(TIMES), [w, reason] = pick(WHY), when = r() < 0.5 ? [d, t] : [t, d], kind = pick(['book', 'move', 'allergy', 'medicine', 'takes']);
    if (kind === 'book') is([pick(['Book', 'Schedule', 'please book', 'Book an appointment for', 'Can you schedule']), who, ...(r() < 0.5 ? [...when, w] : w && r() < 0.5 ? [...when, w] : when.concat(w))].filter(Boolean).join(' '), { do: 'book', who, ...(day && { day }), ...(time && { time }), ...(reason && { reason }) });
    if (kind === 'move') is([pick(['Move', 'Reschedule', 'Change']), `${who}'s appointment`, (d || t) && 'to', ...when.map((x) => x.replace(/^(?:on|at) (?=.*)/, (y) => (y === 'at ' ? y : '')))].filter(Boolean).join(' '), { do: 'move', who, ...(day && { day }), ...(time && { time }) });
    const [s, S] = pick(SUBST), [h, H] = pick(HOW), drug = pick(DRUG), [e, E] = pick(EYE), sig = pick(SIG);
    if (kind === 'allergy') is(pick([`Add an allergy to ${s}${h} for ${who}`, `Add ${s}${h} to ${who}'s allergies`, `${who} is allergic to ${s}${h}`]), { do: 'allergy', who, substance: S, reaction: H });
    if (kind === 'medicine') is(`Add ${drug}${sig}${e} to ${who}'s ${pick(['medications', 'med list', 'medication list', 'meds'])}`, { do: 'medicine', who, name: cap(drug), eye: E, sig: sig.trim() });
    if (kind === 'takes') is(`${who} takes ${drug}${sig}${e}`, { do: 'medicine', who, name: cap(drug), eye: E, sig: sig.trim() });
  } }

// ---- the reviewers' dictations: in a visit hardly one of 40,000 is a command, and none stores anything but what was told to go onto a list
{ const dir = new URL('../../backend/tests/', import.meta.url), strs = new Set(), walk = (x) => { if (typeof x === 'string') strs.add(x); else if (x && typeof x === 'object') Object.values(x).forEach(walk); };
  for (const f of readdirSync(dir)) if (f.endsWith('.json')) walk(JSON.parse(readFileSync(new URL(f, dir))));
  const hits = [...strs].map((s) => [s, command(s, { today, visit: true })]).filter(([, c]) => c), stored = hits.filter(([s, c]) => ['allergy', 'medicine', 'problem', 'task', 'register'].includes(c[0].do) && !/^(?:add|put|enter|record|write|list)\b/i.test(s));
  eq([strs.size > 30000, stored.map(([s]) => s)], [true, []], 'nothing dictated is a form'); eq(hits.length <= 16, true, `hardly a command: ${hits.map(([s]) => s).join(' | ').slice(0, 900)}`); }
console.log(bad ? `${bad} of ${n} FAILED` : `ok: ${n} checks of what is a command and what it holds`); process.exit(bad ? 1 : 0);
