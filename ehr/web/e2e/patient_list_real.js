// The one patient list on the REAL stack (andrew, 2026-12-31: "one simple organized list"): NOBODY IS LOST IN IT. The lists of the four pages it replaced are asked of the server again,
// as each role (that is the second account), and every patient, task, call, scan and booking in them must stand on the page, on exactly one row per patient. Compared after every step of a small
// clinic day, on pages that stay open and refresh by themselves, together with whatever the scripts before this one have left in the database.
//  L1 what must not be forgotten: a visit unsigned since yesterday, an unread scan, a call, overdue work, a return visit, a booking nobody resolved, one on a closed day, two charts of one person, a task about nobody
//  L2 one patient with several things is one row; urgent ones stand on top; each step moves the patient, and never out of the list
//  L4 what a separate reviewer found: whose menu it is, urgent work about somebody who is here, news while somebody writes
//  L3 the old addresses still lead here, for every role; the menu's number is the number of people
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { entry } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim();
const secrets = {};
function person(role, name) {   // a fresh account of the demo clinic with a known second factor
  const email = `pl-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit(name)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token, raw } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body || raw ? 'POST' : 'GET'), headers: { 'content-type': raw ? 'image/png' : 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: raw ?? (body ? JSON.stringify(body) : undefined) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}
const picture = (seed) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0,'.'); from tests.test_imaging import png; sys.stdout.buffer.write(png(${seed}, 320))`], { cwd: require('path').join(__dirname, '..', '..', 'backend') });
const flat = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();

(async () => {
  const ROLES = ['provider', 'technician', 'frontdesk', 'biller', 'admin'], mail = Object.fromEntries(ROLES.map((r) => [r, person(r, `List ${r}`)])), T = {};
  for (const r of ROLES) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  const doc = sql(`SELECT user_id FROM users WHERE email = ${lit(mail.provider)}`), tag = Array.from(crypto.randomBytes(5), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join('');
  const day = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);
  const someone = async (first, x = {}) => (await api('/patients?confirm_new=true', { token: T.frontdesk, body: { first_name: first, last_name: first[0] + 'list' + tag, dob: '1950-01-02', phone: '214-555-0100', insurance_payer_id: 'DEMO1', insurance_member_id: 'M1', ...x } })).patient_id;
  const visit = async (pid, why) => (await api('/encounters', { token: T.provider, body: { patient_id: pid, chief_complaint: why } })).encounter_id;
  const book = async (pid, at, why) => (await api('/appointments?confirm_second=true', { token: T.frontdesk, body: { patient_id: pid, provider_id: doc, starts_at: at, reason: why } })).appointment_id;
  const sign = async (E, words) => { const n = await api(`/encounters/${E}/process`, { token: T.provider, body: { transcript: words } }); return api(`/encounters/${E}/sign`, { token: T.provider, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) }); };

  // ---- what the four old pages showed to each role, asked of the server: [whose row, words that must stand on it, what it is]
  const wants = async (role) => {
    const g = (p) => api(p, { token: T[role] }), out = [], add = (rows, what, words) => { for (const x of rows) out.push([x.patient_id ?? null, words(x).filter(Boolean).map(flat), what]); }, clinical = ['provider', 'technician'].includes(role), staff = ['technician', 'frontdesk'].includes(role);
    add(await g('/tasks'), 'a task', (x) => [x.title]);
    if (clinical || role === 'admin') add(await g('/encounters'), 'a visit of today', () => []);
    if (role === 'provider') { add(await g('/encounters/unsigned'), 'a visit not signed', (x) => [x.note_started ? 'note not signed' : x.left_unseen ? 'left before being seen' : 'no note yet']); add(await g('/imaging/unread'), 'an unread scan', () => []); add(await g('/tasks/overlooked'), 'work past its time', (x) => [x.title]); add(await g('/calls'), 'a call', (x) => [x.said]); }
    if (clinical) add(await g('/arrivals').then((all) => all.waiting.map((a) => ({ ...a, patient_id: a.likely?.length === 1 ? a.likely[0].patient_id : '+' + a.id }))), 'pictures that wait for somebody', (x) => ['picture', x.machine]);
    if (role === 'technician') add(await g('/missing-tests'), 'tests to ask about', (x) => ['Tests to ask the doctor about', ...x.tests.map((t) => t.text)]);
    if (['technician', 'admin'].includes(role)) { const o = await g('/stock/open'); add(o.unused, 'a dose taken out and not in the signed note', (x) => [x.drug, 'What became of it?']); add(o.boxes, 'an injection whose box nobody named', (x) => [x.drug, 'which box was used?']); }
    if (['frontdesk', 'technician', 'admin'].includes(role)) add((await g('/glasses-shop/open')).rows, 'glasses somebody has to do something about', (x) => [`Glasses, order ${x.number}:`, x.todo.says]);
    if (staff) add(await g('/calls?brief=true'), 'a call that waits for a doctor', () => ['called']);
    if (['frontdesk', 'biller', 'admin'].includes(role)) { add(await g('/approvals'), 'an insurer approval that runs out', (x) => ['Insurer approval for', x.for, x.text]); add(await g('/payment-plans/late'), 'a payment of a plan that did not come', () => ['A payment did not come']); }
    if (['frontdesk', 'admin', 'provider'].includes(role)) { const o = await g('/surgeries/open'), me = role === 'provider';
      add(o.rows.filter((x) => me ? x.surgeon === doc && x.planned_on && x.planned_on <= o.today : !x.planned_on), me ? 'an operation of today, or one whose note is missing' : 'an operation without a day', (x) => [me ? x.planned_on < o.today ? 'Operative note missing:' : 'Operation today:' : 'Operation to book:', x.called]); }
    if (clinical) add((await g('/surgeries/open')).days.filter((x) => !x.home), 'somebody who is operated on today in our own surgery center', (x) => [x.called]);
    if (['frontdesk', 'biller', 'admin'].includes(role)) add(await g('/messages'), 'what a patient wrote on the portal', (x) => x.waits.length ? x.waits.map((m) => m.words) : ['Has not read our answer', x.unread.at(-1).words]);
    if (['frontdesk', 'admin'].includes(role)) add((await g('/documents')).papers.map((d) => ({ ...d, patient_id: d.patient?.patient_id ?? '+' + d.document_id })), 'a paper that came in', () => ['1 page']);
    if (['frontdesk', 'admin'].includes(role)) add((await g('/texts')).open, 'an answer to a reminder that a person has to read', (x) => ['Wrote:', x.said]);
    if (['frontdesk', 'admin'].includes(role)) add(await g('/surveys'), 'what a patient answered after a visit', (x) => ['After the visit on', x.words]);
    if (['frontdesk', 'admin'].includes(role)) add(await g('/desk/insurance'), 'a plan that is not active before the visit', () => ['Insurance not active for the visit on']);
    if (role === 'frontdesk') {
      add(await g(`/appointments?day=${day(0)}`), 'a booking of today', () => []); add(await g('/appointments?unresolved=true'), 'a booking nobody resolved', () => []);
      add(await g('/appointments/to-move'), 'booked on a closed day', () => ['call and move']); add(await g('/recalls'), 'a return visit to book', (x) => [new Date(x.due_on + 'T12:00:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric', ...(x.due_on.slice(0, 4) !== String(new Date().getFullYear()) && { year: 'numeric' }) })]);
      for (const [a, b] of await g('/chart-doubles')) out.push([`${a.patient_id}+${b.patient_id}`, [a.last_name], 'two charts']);
    }
    return out;
  };
  const browser = await chromium.launch(), errs = [], pages = {};
  // ---- what the page shows: every row with its patient and all its words, folded ones too
  const shows = async (p) => { const over = p.locator('.one .fold1'); if (await over.count() && await over.getAttribute('aria-expanded') === 'false') await over.click();
    return p.locator('.one .li').evaluateAll((all) => all.map((e) => ({ pid: e.dataset.patient ?? null, words: e.textContent.replace(/\s+/g, ' '), group: e.closest('[data-group]')?.dataset.group }))); };
  const missing = async (role) => {
    const rows = await shows(pages[role]), all = await wants(role), bad = [], twice = rows.map((r) => r.pid).filter((x, i, a) => x && a.indexOf(x) !== i);
    for (const [pid, words, what] of all) {
      const mine = pid?.includes('+') ? rows.filter((r) => !r.pid) : rows.filter((r) => r.pid === pid);
      if (!mine.some((r) => words.every((w) => r.words.toLowerCase().includes(w.toLowerCase())))) bad.push(`${what} ${JSON.stringify(words)} of ${pid}: ${mine.map((r) => r.words.slice(0, 160)).slice(0, 3).join(' | ') || 'no row'}`);
    }
    return { bad: [...bad, ...twice.map((x) => `two rows for ${x}`)], n: all.length, rows };
  };
  const nobodyLost = async (when) => { const said = [];
    await Promise.all(ROLES.map(async (role) => { await pages[role].evaluate(() => dispatchEvent(new Event('focus'))); let got; const end = Date.now() + 25000;      // the page hears of it by itself
      do { got = await missing(role); if (!got.bad.length) break; await pages[role].waitForTimeout(400); } while (Date.now() < end);
      if (got.bad.length) throw new Error(`FAILED: ${when}, ${role}: ${got.bad.length} of ${got.n} are not on the list:\n      ${got.bad.slice(0, 6).join('\n      ')}`); said.push(`${role} ${got.n} on ${got.rows.length} rows`); }));
    check(true, `${when}: nobody is missing (${said.sort().join(', ')})`); };
  const open = async (role, at = '/patients') => { const p = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: 'UTC' })).newPage(); p.setDefaultTimeout(15000); p.on('pageerror', (e) => errs.push(`${role}: ${e.message}`)); p.on('dialog', (d) => d.accept());
    await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")'); await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.click('button:has-text("Sign in")');
    await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); await p.goto(WEB + at); await p.getByTestId('patient-list').waitFor(); return p; };
  const group = async (role, pid) => (await shows(pages[role])).find((r) => r.pid === pid)?.group;
  let shut;
  try {
    // ---- L1
    const [una, sam, cal, lea, rita, per, clo, mia, bo] = await Promise.all(['Una', 'Sam', 'Cal', 'Lea', 'Rita', 'Per', 'Clo', 'Mia', 'Bo'].map((n, i) => someone(n, { dob: `19${50 + i}-0${i + 1}-1${i}` })));
    const U = await visit(una, 'red eye'); await api(`/encounters/${U}/process`, { token: T.provider, body: { transcript: 'Lens OS 2+ NS. Assessment: cataract OS. Plan: observe.' } }); sql(`UPDATE encounters SET date_of_service = current_date - 1 WHERE encounter_id = ${lit(U)}`);
    const s = await api(`/patients/${sam}/imaging`, { token: T.technician, body: { kind: 'oct_macula', eye: 'OD', study_at: new Date().toISOString() } }); await api(`/imaging/${s.study_id}/instances?eye=OD`, { token: T.technician, raw: picture(7) });
    await api(`/patients/${cal}/calls`, { token: T.frontdesk, body: { call_id: crypto.randomUUID(), said: 'sudden loss of vision in the right eye', phone: null, can_wait: false } });
    const L = await visit(lea, 'pressure'); await sign(L, 'Cornea OU clear. Assessment: cataract OU. Plan: observe. Return in 4 weeks.');
    sql(`INSERT INTO tasks (clinic_id, patient_id, encounter_id, kind, title, eye, role) SELECT clinic_id, patient_id, encounter_id, 'referral', 'Refer to retina', 'OU', 'frontdesk' FROM encounters WHERE encounter_id = ${lit(L)}`);
    sql(`UPDATE tasks SET due_on = current_date - 40, created_at = now() - interval '45 days' WHERE patient_id = ${lit(lea)}; UPDATE recalls SET due_on = current_date - 3 WHERE patient_id = ${lit(lea)}`);
    sql(`INSERT INTO problems (clinic_id, patient_id, code, description, source, recorded_at) SELECT clinic_id, patient_id, 'H40.1132', 'Primary open-angle glaucoma', 'technician', now() - interval '900 days' FROM patients WHERE patient_id = ${lit(rita)}`);
    const past = await book(per, `${day(1)}T15:00:00Z`, 'glasses'); sql(`UPDATE appointments SET starts_at = now() - interval '2 days' WHERE appointment_id = ${lit(past)}`);
    await book(clo, `${day(9)}T15:00:00Z`, 'check'); shut = (await api('/clinic/closures', { token: T.admin, body: [{ from_day: day(9), to_day: day(9), label: 'Painting' }] })).closures.find((c) => c.from_day === day(9)).closure_id;
    for (const [pid, eye] of [[una, 'OD'], [mia, 'OS']]) await api(`/patients/${pid}/surgeries`, { token: T.provider, body: { kind: 'cataract', eye } });
    sql(`UPDATE surgeries SET planned_on = current_date - 1 WHERE patient_id = ${lit(una)}`);
    // our own surgery center: one is operated on today, one arrived yesterday and was never written down as gone home
    sql(`UPDATE clinics SET surgery_center = true WHERE clinic_id = (SELECT clinic_id FROM patients WHERE patient_id = ${lit(una)})`); await api(`/patients/${per}/surgeries`, { token: T.provider, body: { kind: 'cataract', eye: 'OD' } }); sql(`UPDATE surgeries SET planned_on = current_date WHERE patient_id = ${lit(per)}`);
    sql(`INSERT INTO surgery_entries (clinic_id, patient_id, surgery_id, day, part, content, recorded_by) SELECT clinic_id, patient_id, surgery_id, planned_on, 'arrival', '{"at": "08:00", "says": "OD", "marked": "OD"}', surgeon FROM surgeries WHERE patient_id = ${lit(una)}`);
    sql(`INSERT INTO patient_texts (clinic_id, patient_id, way, phone, body, state, read_as, result) SELECT clinic_id, patient_id, 'in', '2145550100', 'Can I come later that day?', 'open', 'other', 'desk' FROM patients WHERE patient_id = ${lit(sam)}`);
    sql(`INSERT INTO portal_messages (clinic_id, patient_id, message_id, about, words) SELECT clinic_id, patient_id, gen_random_uuid(), 'bill', 'Why do I owe this much?' FROM patients WHERE patient_id = ${lit(sam)}`);
    await someone('Mia', { dob: '1957-08-17', phone: '214-555-0177' });
    await api('/tasks', { token: T.provider, body: { title: `Order more plugs ${tag}`, role: 'frontdesk' } }).catch((e) => { if (!/404|405|422/.test(e.message)) throw e; sql(`INSERT INTO tasks (clinic_id, kind, title, role) SELECT clinic_id, 'admin', ${lit(`Order more plugs ${tag}`)}, 'frontdesk' FROM users WHERE email = ${lit(mail.admin)}`); });
    for (const r of ROLES) pages[r] = await open(r);
    await nobodyLost('L1 before the day begins');
    check(await group('provider', cal) === 'first' && await group('frontdesk', cal) === 'first', 'who has called about a sudden loss of vision stands on top, for the doctor and for the front desk');
    for (const [role, kind, who, words] of [['provider', 'unsigned-row', 'Una'], ['provider', 'unread-images', 'Sam'], ['provider', 'call-row', 'Cal'], ['provider', 'overlooked', 'Lea', 'Refer to retina'], ['frontdesk', 'follow-up', 'Lea'], ['frontdesk', 'unresolved', 'Per'], ['frontdesk', 'to-move', 'Clo'], ['frontdesk', 'doubles', 'Mia']]) await entry(pages[role], kind, `${who[0]}list${tag}`, words);
    check(await pages.frontdesk.locator('[data-group=none] .li', { hasText: `Order more plugs ${tag}` }).count() === 1, 'each of them can be opened, and the task about nobody stands at the end');
    if (SHOTS) for (const r of ROLES) await pages[r].screenshot({ path: `${SHOTS}/list_${r}.png`, fullPage: true });

    // ---- L2: a day, step by step; Lea (four things already) is booked for today, too
    const late = `${day(0)}T23:45:00Z`, A = await book(rita, late, 'pressure check'), B = await book(lea, late, 'follow-up'), C = await book(bo, late, 'dry eye'); const sheet = (words) => execFileSync('python', ['-c', 'import sys; sys.path.insert(0, "tests"); from paper_maker import pdf; sys.stdout.buffer.write(pdf(sys.argv[1]))', words], { cwd: require('path').join(__dirname, '../../backend') });      // two papers came in: one that is surely Rita's, one about nobody
    for (const words of [`LABORATORY REPORT\nPatient: Rita Rlist${tag}\nDate of birth: 05/14/1954`, `A word to everybody ${tag}`]) { const r = await fetch(WEB + '/api/documents', { method: 'POST', headers: { authorization: 'Bearer ' + T.frontdesk, 'content-type': 'application/pdf' }, body: sheet(words) }); if (r.status !== 201) throw new Error(await r.text()); }
    await nobodyLost('L2 three bookings, two papers from outside');
    check(await group('frontdesk', rita) === 'day', 'booked: among the bookings of today');
    const R = (await api(`/appointments/${A}/check-in`, { token: T.frontdesk, method: 'POST' })).encounter; await nobodyLost('one is checked in'); check(await group('provider', rita) === 'here' && await group('technician', rita) === 'here', 'here now, for the doctor and the technician'); check((await api('/missing-tests', { token: T.technician })).some((x) => x.patient_id === rita), 'with a test nobody has done for long, which the technician reads there');
    await api(`/encounters/${R.encounter_id}/findings`, { method: 'PUT', token: T.technician, body: { iop_od: 44, iop_os: 16 } }); await nobodyLost('a pressure of 44'); check(await group('provider', rita) === 'first', 'measured and urgent: on top');
    await api(`/encounters/${R.encounter_id}/intake-done`, { token: T.technician, method: 'POST' }).catch(() => sql(`UPDATE encounters SET intake_done_at = now() WHERE encounter_id = ${lit(R.encounter_id)}`)); await nobodyLost('sent to the doctor');
    await api(`/appointments/${C}/status`, { token: T.frontdesk, body: { status: 'no-show' } }); await nobodyLost('one did not come'); check(await group('frontdesk', bo) !== 'done', 'who did not come has a return visit to book: not folded away with what is over');
    const B1 = (await api(`/appointments/${B}/check-in`, { token: T.frontdesk, method: 'POST' })).encounter; await api(`/appointments/${B}/status`, { token: T.frontdesk, body: { status: 'left' } }); await nobodyLost('one left without being seen'); check((await group('provider', lea)) && B1.encounter_id, 'and still stands on the doctor’s list');
    await sign(R.encounter_id, 'Cornea OU clear. Assessment: cataract OU. Plan: observe. Return in 2 weeks.'); await nobodyLost('one visit is signed'); check(await group('frontdesk', rita) === 'day', 'signed: the front desk still has them, for the check-out');
    const C2 = await visit(bo, 'walk-in'); await nobodyLost('a walk-in');
    const box = await api('/stock/receive', { token: T.technician, body: { product: 'Eylea', lot: 'LIST1', expires_on: day(300), count: 2, source: 'bought' } }); await api(`/encounters/${C2}/draws`, { token: T.technician, body: { lot_id: box.lot_id, eye: 'OD' } });      // and a dose lies there for a visit that is then cancelled
    await api(`/encounters/${C2}/cancel`, { token: T.provider, body: { reason: 'Opened by mistake', seen: [] } }); await nobodyLost('opened by mistake, cancelled');
    sql(`UPDATE encounters SET date_of_service = current_date - 1 WHERE encounter_id = ${lit(B1.encounter_id)}; UPDATE appointments SET starts_at = starts_at - interval '1 day' WHERE patient_id IN (${lit(rita)}, ${lit(lea)}, ${lit(bo)})`); await nobodyLost('the next morning');

    // ---- L4: what the separate reviewer of the list found (2026-12-31); each of these went wrong once
    const [two, ulla, dora, wen] = await Promise.all(['Twi', 'Ulla', 'Dora', 'Wen'].map((n, i) => someone(n, { dob: `194${i}-1${i % 3}-0${i + 3}`, phone: `214-555-02${i}0`, ...(n === 'Wen' && { insurance_payer_id: undefined, insurance_member_id: undefined }) })));
    const row = (role, pid) => pages[role].locator(`.one .li[data-patient="${pid}"]`), fresh = async (role, f, what) => { const end = Date.now() + 25000; for (;;) { if (await f().catch(() => false)) return check(true, what); if (Date.now() > end) { check(false, what); } await pages[role].evaluate(() => dispatchEvent(new Event('focus'))); await pages[role].waitForTimeout(400); } };
    const [t1, t2] = [await book(two, `${day(0)}T23:35:00Z`, 'first'), await book(two, `${day(0)}T23:55:00Z`, 'second')], fd = pages.frontdesk;
    await fresh('frontdesk', async () => (await row('frontdesk', two).getByTestId('row-more').count()) > 0 && (await row('frontdesk', two).textContent()).includes('Also: booked 11:55'), 'a patient with two bookings today is one row');
    await row('frontdesk', two).getByTestId('row-more').click(); const mine = row('frontdesk', two).locator(':scope > .more.things > .choices'); await mine.getByRole('button', { name: /^Cancel/ }).waitFor();
    await api(`/appointments/${t1}/move`, { token: T.frontdesk, body: { starts_at: `${day(2)}T15:00:00Z`, provider_id: doc } });
    await fresh('frontdesk', async () => !(await row('frontdesk', two).textContent()).includes('Also: booked') , 'the first one is moved at another desk');
    const left = await mine.isVisible(), st = sql(`SELECT status FROM appointments WHERE appointment_id = ${lit(t2)}`); check(!left && st === "scheduled", 'the open row closes: its steps never become those of the other booking');
    // an urgent task about somebody who is here: the row says first that they are here, and what is to be done with them
    const D1 = (await api(`/appointments/${await book(dora, `${day(0)}T23:30:00Z`, 'flashes')}/check-in`, { token: T.frontdesk, method: 'POST' })).encounter.encounter_id;
    for (const [role, title] of [['technician', 'OCT macula today'], ['frontdesk', 'Refer to retina today']]) sql(`INSERT INTO tasks (clinic_id, patient_id, kind, title, role, urgent, due_on, created_at) SELECT clinic_id, patient_id, ${lit(role === 'technician' ? 'order' : 'referral')}, ${lit(title)}, ${lit(role)}, true, current_date - 1, now() - interval '3 days' FROM encounters WHERE encounter_id = ${lit(D1)}`);
    for (const [role, state] of [['technician', 'needs intake'], ['frontdesk', 'with technician'], ['provider', 'with technician']]) await fresh(role, async () => { const r = row(role, dora), w = flat(await r.textContent()); return await r.evaluate((e) => e.closest('[data-group]').dataset.group) === 'first' && w.includes(state) && w.includes('Also:') && await r.locator('.also b.bad').count() > 0; }, `${role}: here, and urgent work beside it: on top, “${state}”, the work in red behind it`);
    check(await row('technician', dora).locator('> .a').getByText('Start intake').count() === 1, 'and the technician still starts the intake with one press');
    // "/patients?at=task <id>": the row is unfolded, and it stays so when the lists are read again
    const one = sql(`SELECT task_id FROM tasks WHERE title = 'OCT macula today' AND patient_id = (SELECT patient_id FROM encounters WHERE encounter_id = ${lit(D1)})`), tp = pages.technician; await tp.goto(`${WEB}/patients?at=task%20${one}`);
    await tp.locator('.thing:visible').filter({ hasText: 'OCT macula today' }).waitFor(); await tp.waitForTimeout(1500); check(await tp.locator('.thing:visible').filter({ hasText: 'OCT macula today' }).count() === 1, 'come for one task: its row is unfolded, and stays unfolded'); await tp.goto(WEB + '/patients'); await tp.getByTestId('patient-list').waitFor();
    await api(`/encounters/${D1}/findings`, { method: 'PUT', token: T.technician, body: { iop_od: 15, iop_os: 16 } }); await api(`/encounters/${D1}/intake-done`, { token: T.technician, method: 'POST' });
    await fresh('provider', async () => (await row('provider', dora).locator('> .a').getByText('Open visit').count()) === 1 && (await pages.provider.locator('.one .li.next').count()) === 1, 'the doctor opens the visit from the row, and one patient is marked as the next');
    const kbd = await pages.provider.evaluate(() => document.querySelector('.wlfoot .kh')?.textContent ?? ''); check(/N/.test(kbd), 'N opens the next patient');
    // a patient of the list becomes urgent while the doctor is writing
    const U2 = await visit(ulla, 'check'); await fresh('provider', async () => await group('provider', ulla) === 'here', 'one more is here');
    const call = row('provider', cal); await call.getByRole('button', { name: /^Answer the call/ }).first().click(); const words = call.locator('textarea:visible, input[type=text]:visible, input:not([type]):visible').first(); await words.fill('Come at once');
    await api(`/encounters/${U2}/findings`, { method: 'PUT', token: T.technician, body: { iop_od: 46, iop_os: 16 } });
    await fresh('provider', async () => /First: Ulist/.test(await pages.provider.locator('.newsbars').textContent()), 'she becomes urgent while the doctor writes: the bar at the bottom says so');
    check(await group('provider', ulla) === 'here' && await words.inputValue() === 'Come at once', 'nothing has moved, no word is lost'); await words.fill(''); await call.getByRole('button', { name: /^Close the call/ }).first().click(); await fresh('provider', async () => await group('provider', ulla) === 'first', 'then she stands on top');
    sql(`UPDATE encounters SET date_of_service = current_date - 1 WHERE encounter_id = ${lit(U2)}`); await fresh('provider', async () => /not signed|no note/.test(await row('provider', ulla).textContent()), 'the next day'); check(await group('provider', ulla) === 'first', 'a visit left unsigned with an urgent pressure stays on top');
    // the task "No return interval": Book opens the form with the patient
    sql(`INSERT INTO tasks (clinic_id, patient_id, kind, title, role) SELECT clinic_id, patient_id, 'follow-up', 'No return interval in the signed plan', 'frontdesk' FROM patients WHERE patient_id = ${lit(wen)}`);
    await fresh('frontdesk', async () => (await row('frontdesk', wen).count()) === 1, 'a visit signed without a return interval'); await fd.getByRole('button', { name: `Book Wlist${tag}, Wen`, exact: false }).first().click(); await fd.locator('.card h2', { hasText: `Wlist${tag}, Wen` }).waitFor(); check(true, 'Book opens the form, filled in with the patient'); await fd.locator('.card').getByRole('button', { name: 'Back' }).click(); await fd.getByRole('button', { name: 'Close', exact: true }).first().click();
    // a warning about a row far down comes into sight
    await book(wen, `${day(0)}T23:58:00Z`, 'glasses'); await fd.setViewportSize({ width: 1440, height: 420 }); await fresh('frontdesk', async () => (await fd.getByRole('button', { name: `Check in Wen Wlist${tag}` }).count()) === 1, 'a patient without insurance is booked'); await fd.getByRole('button', { name: `Check in Wen Wlist${tag}` }).click();
    await fd.waitForFunction(() => { const m = [...document.querySelectorAll('.msg.warn')].map((e) => e.getBoundingClientRect())[0]; return m && m.top >= 0 && m.bottom <= innerHeight; }); check(true, 'the warning at the check-in is in sight, however far down the row stands'); await fd.setViewportSize({ width: 1440, height: 1000 });
    // the administrator's other days; the search
    const ad = pages.admin; await fresh('admin', async () => !!(await group('admin', dora)), 'the administrator sees who is here'); await ad.getByRole('button', { name: 'Next day' }).click(); await ad.waitForTimeout(1200); check(!!(await group('admin', dora)), 'and still sees them while another day is shown'); await ad.getByRole('button', { name: 'Today', exact: true }).click();
    const find = async (p, q) => { await p.keyboard.press('Control+k'); await p.getByRole('dialog', { name: 'Search' }).locator('input').fill(q); await p.waitForTimeout(900); await p.keyboard.press('Enter'); };
    await find(ad, 'Zzyx'); await ad.waitForTimeout(500); check(await ad.getByRole('dialog', { name: 'Search' }).count() === 1 && await ad.getByRole('button', { name: /Register a new patient/ }).count() + await ad.getByRole('option', { name: /Register a new patient/ }).count() > 0, 'a name nobody has: Enter alone does not register anybody'); await ad.keyboard.press('Escape');
    await find(ad, 'staff'); await ad.waitForURL(/\/staff/);   /* not "claims": claims_real.js has a patient of that name, and patients come before pages */ check(true, 'the name of a page and Enter open the page'); await ad.goto(WEB + '/patients'); await ad.getByTestId('patient-list').waitFor();
    // left open overnight
    const night = await browser.newContext({ viewport: { width: 1200, height: 900 }, timezoneId: 'UTC', storageState: await fd.context().storageState() }), np = await night.newPage(); await np.clock.install(); await np.goto(WEB + '/patients'); await np.getByTestId('patient-list').waitFor();
    await np.clock.setSystemTime(Date.now() + 864e5); await np.clock.runFor(41000); await np.waitForFunction((d) => document.querySelector('input[type=date][aria-label=Day]')?.value === d, day(1)); check(true, 'a page left open overnight goes on to the new day'); await night.close();
    await nobodyLost('L4 after all this');

    // ---- L3
    for (const role of ROLES) for (const [from, to] of [['/worklist', /\/patients\/?$/], ['/tasks', /\/patients\/?$/], ['/schedule', /\/patients\/?\?show=day$/]]) { await pages[role].goto(WEB + from); await pages[role].waitForURL(to); await pages[role].getByTestId('patient-list').waitFor(); }
    check(true, 'the old addresses of Today, Tasks and Schedule lead to the list, for every role');
    for (const role of ROLES) { const links = await pages[role].locator('nav a').allInnerTexts(); if (links.filter((x) => /^(Today|Schedule|Tasks)\b/.test(x)).length || !links.some((x) => /^Patients/.test(x))) throw new Error(`FAILED: ${role}: the menu reads ${links.join(', ')}`); }
    check(true, 'and the menu has one entry for patients'); check(!errs.length, 'no page error ' + errs.join('; ')); console.log('ALL PASSED');
  } catch (e) { for (const r of ROLES) if (SHOTS && pages[r]) await pages[r].screenshot({ path: `${SHOTS}/list_failed_${r}.png`, fullPage: true }).catch(() => {}); throw e; } finally { if (shut) await api(`/clinic/closures/${shut}/remove`, { token: T.admin, method: 'POST' }).catch(() => {}); await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
