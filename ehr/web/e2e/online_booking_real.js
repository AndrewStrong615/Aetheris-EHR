// A patient books, moves and cancels a visit at home, on the REAL stack (backend/app/online_booking.py, migration 086; app/portal/Booking.tsx). The patient's telephone is a browser of its own.
//  B1 Settings: not before the opening hours are entered; then one press
//  B2 before any time is shown the page asks about the eyes; "No", a day, a time, a few words: booked. Somebody quicker: the page says so, shows the times anew, and nobody is booked twice
//  B3 the front desk sees "booked online" on the day and in its one line, with nothing to press
//  B4 moved, then cancelled: nothing without the last press; what the page does not offer, the server refuses
//  B5 "Yes, something is worse": nothing is booked, the doctors have it at once, and the page says to call
//  B6 switched off: no booking on the page any more
const { chromium } = require('playwright');
const crypto = require('crypto'), fs = require('fs'), path = require('path');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim();
const secrets = {}, letters = (n) => Array.from(crypto.randomBytes(n), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join('');
const OUTBOX = path.join(__dirname, '../../backend/outbox/portal.jsonl'), sent = (n) => fs.readFileSync(OUTBOX, 'utf8').split('\n').filter(Boolean).map((x) => JSON.parse(x)).filter((m) => m.to === n).map((m) => m.text);
function person(role) {
  const email = `ob-${letters(6)}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit(role === 'provider' ? 'Dr. Olive Online' : 'Online ' + role)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
const call = async (p, { method, body, token } = {}) => { const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) }); return [r.status, await r.json().catch(() => null)]; };
const api = async (p, o) => { const [s, x] = await call(p, o); if (s > 299) throw new Error(`${p} -> ${s} ${JSON.stringify(x)}`); return x; };

(async () => {
  const mail = Object.fromEntries(['provider', 'frontdesk', 'admin'].map((r) => [r, person(r)])), T = {};
  for (const r of ['provider', 'frontdesk', 'admin']) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  const doc = sql(`SELECT user_id FROM users WHERE email = ${lit(mail.provider)}`);
  const add = async (first) => { const last = 'Online' + letters(5), phone = '214555' + String(1000 + crypto.randomInt(9000)), pid = (await api('/patients?confirm_new=true', { token: T.frontdesk, body: { first_name: first, last_name: last, dob: '1961-04-09', sex: 'F', phone } })).patient_id; return { first, last, phone, pid }; };
  const [olga, iris] = [await add('Olga'), await add('Iris')];
  // Olga has been here before, with this doctor
  sql(`INSERT INTO encounters (clinic_id, patient_id, provider_id, date_of_service, status, signed_at) SELECT clinic_id, patient_id, ${lit(doc)}, current_date - 300, 'signed', now() - interval '300 days' FROM patients WHERE patient_id IN (${lit(olga.pid)}, ${lit(iris.pid)})`);
  await api('/clinic/portal', { method: 'PUT', token: T.admin, body: { on: true } });
  for (const x of [olga, iris]) await api(`/patients/${x.pid}/portal`, { token: T.frontdesk, body: { to: 'phone', contact: x.phone } });

  const browser = await chromium.launch(), errs = [];
  const open = async (who, o = {}) => { const p = await (await browser.newContext({ viewport: { width: 1366, height: 900 }, timezoneId: 'UTC', deviceScaleFactor: SHOTS ? 2 : 1, ...o })).newPage(); p.setDefaultTimeout(20000); p.on('pageerror', (e) => errs.push(`${who}: ${e.message}`)); return p; };
  const staff = async (role) => { const p = await open(role); await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")'); await p.waitForSelector('input[autocomplete=one-time-code]');
    await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.click('button:has-text("Sign in")'); await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); return p; };
  const shot = async (p, n) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/online_${n}.png`, fullPage: true }); }, button = (p, name) => p.getByRole('button', { name, exact: true }), view = (p, v) => p.getByTestId(v).waitFor();
  const home = async (x) => { const p = await open(x.first, { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }); await p.goto(WEB + '/portal'); await view(p, 'portal-who'); await p.getByLabel('Your phone number or e-mail address').fill(x.phone); await p.fill('#p-m', '04'); await p.fill('#p-d', '09'); await p.fill('#p-y', '1961');
    await button(p, 'Send me a code').click(); await view(p, 'portal-code'); await p.getByLabel('The 6 digits').fill(sent(x.phone).at(-1).match(/code is (\d{6})/)[1]); await button(p, 'Sign in').click(); await view(p, 'portal-home'); return p; };
  const mine = (x, what = 'count(*)') => sql(`SELECT ${what} FROM appointments WHERE patient_id = ${lit(x.pid)} AND status = 'scheduled'`);
  try {
    // ---- B1
    const a = await staff('admin'); sql(`UPDATE clinics SET hours = NULL, online_booking = false`);
    await a.goto(WEB + '/settings#portal'); const part = a.getByTestId('online-booking'), on = part.getByRole('button', { name: 'On' }); await part.getByText('Enter the opening hours first').waitFor(); check(await on.isDisabled(), 'not before the opening hours are entered');
    const week = ['08:00', '17:00'];
    await api('/clinic/hours', { method: 'PUT', token: T.admin, body: { hours: { days: [null, week, week, week, week, week, null], lunch: ['12:00', '13:00'], minutes: {} }, was: null } });
    await a.reload(); await on.click(); await a.waitForFunction(() => document.querySelector('[data-testid=online-booking] button')?.getAttribute('aria-pressed') === 'true'); check(sql(`SELECT online_booking FROM clinics c JOIN users u USING (clinic_id) WHERE u.email = ${lit(mail.admin)}`) === 't', 'then one press switches it on'); await shot(a, 'settings');

    // ---- B2
    const p = await home(olga); await shot(p, '1_home'); await button(p, 'Book a visit').click(); await view(p, 'b-worse'); check(!/AM|PM/.test(await p.locator('main').innerText()), 'the question about the eyes comes before any time'); await shot(p, '2_question');
    await button(p, 'No').click(); await view(p, 'b-what'); await p.getByRole('button', { name: /An eye exam/ }).click(); await view(p, 'b-times'); await shot(p, '3_times');
    const days = p.locator('details[name=day]'); check(await days.count() === 5 && await p.locator('details[name=day][open]').count() === 1, 'five days, one of them open'); const chip = days.first().locator('.slots button').first(), at = await chip.innerText();
    await chip.click(); await view(p, 'b-sure'); check(mine(olga) === '0', 'choosing a time books nothing yet'); await p.getByLabel(/What is it about/).fill('I need a new glasses prescription'); await shot(p, '4_sure');
    // somebody is quicker
    const first = (await p.evaluate(async () => (await (await fetch('/api/portal/times?what=checkup')).json()).days[0].times[0])); await api('/appointments', { token: T.frontdesk, body: { patient_id: iris.pid, provider_id: first.provider, starts_at: first.at + ':00Z', reason: 'pressure check' } });
    await button(p, 'Book it').click(); await p.getByText('That time was just taken').waitFor(); await view(p, 'b-times'); check(mine(olga) === '0' && !(await days.first().locator('.slots').innerText()).split('\n').includes(at), 'somebody was quicker: said, and that time is gone from the page'); await shot(p, '5_taken');
    await days.first().locator('.slots button').nth(1).click(); await view(p, 'b-sure'); check(await p.getByLabel(/What is it about/).inputValue() === 'I need a new glasses prescription', 'the typed words are kept'); await button(p, 'Book it').click(); await view(p, 'portal-home'); await p.getByText(/^Your visit is booked:/).waitFor(); await shot(p, '6_booked');
    check(mine(olga, `by_patient || ' ' || reason`) === 'booked Eye exam, booked online: “I need a new glasses prescription”', 'one booking, with the words'); check(/booked for/.test(sent(olga.phone).at(-1)) && !/Olga|glasses/.test(sent(olga.phone).at(-1)), 'the message names nobody and no reason (test sender)');

    // ---- B3
    const day = mine(olga, 'starts_at::date'), f = await staff('frontdesk'); await f.goto(WEB + '/patients'); await f.fill('input[aria-label=Day]', day); const row = f.locator('.li', { hasText: olga.last }).first(); await row.waitFor(); check(/booked online/.test(await row.innerText()), 'the front desk sees "booked online" on the day');
    await f.getByTestId('desk-done').getByRole('button').first().click(); await f.getByTestId('online-done').getByText(olga.last).waitFor(); check(await f.getByTestId('online-done').getByRole('button').count() === 0, 'and in its one line, with nothing to press'); await shot(f, 'front_desk');

    // ---- B4
    const change = p.getByRole('button', { name: /^Change or cancel the visit/ }); await change.click(); await view(p, 'b-change'); await shot(p, '7_change'); await button(p, 'Choose another time').click(); await button(p, 'No').click(); await view(p, 'b-times'); await days.nth(1).locator('summary').click(); await days.nth(1).locator('.slots button').first().click(); await view(p, 'b-sure'); check((await p.locator('main').innerText()).includes('Instead of'), 'the old time stands beside the new one'); await shot(p, '8_move');
    const before = mine(olga, 'starts_at'); await button(p, 'Move my visit').click(); await p.getByText(/^Your visit is now on/).waitFor(); check(mine(olga) === '1' && mine(olga, 'starts_at') !== before && mine(olga, 'by_patient') === 'moved', 'moved, not booked twice');
    const id = mine(olga, 'appointment_id'), other = sql(`SELECT appointment_id FROM appointments WHERE patient_id = ${lit(iris.pid)}`), tell = (path2, body) => p.evaluate(async ([x, b]) => (await fetch('/api/portal' + x, { method: 'POST', headers: { 'content-type': 'application/json', 'X-Requested-With': 'aetheris' }, body: JSON.stringify(b) })).status, [path2, body]);
    check(await tell(`/visits/${other}/cancel`, { was: first.at }) === 404 && mine(iris) === '1', "somebody else's visit is not there for her"); check(await tell('/book', { what: 'glasses', at: day + 'T03:00', provider: doc, words: '', worse: false }) === 409, 'a time the page never showed is refused'); check(mine(olga, 'appointment_id') === id, 'and hers stands as it was');
    await change.click(); await button(p, 'Cancel this visit').click(); await view(p, 'b-cancel'); await shot(p, '9_cancel'); await button(p, 'Keep my visit').click(); await view(p, 'portal-home'); check(mine(olga) === '1', 'kept'); await change.click(); await button(p, 'Cancel this visit').click(); await button(p, 'Yes, cancel it').click(); await p.getByText('Your visit is cancelled.').waitFor(); check(mine(olga) === '0' && sql(`SELECT status FROM recalls WHERE patient_id = ${lit(olga.pid)}`) === 'due', 'cancelled, and the front desk has it on the list to book');

    // ---- B5
    const q = await home(iris); await q.getByRole('button', { name: /^Book/ }).click(); await button(q, 'Yes').click(); await view(q, 'b-call'); await q.getByText(/Please call us now/).waitFor(); await shot(q, '10_call'); check(mine(iris) === '1' && sql(`SELECT count(*) FROM patient_calls WHERE patient_id = ${lit(iris.pid)} AND urgent`) === '1', 'nothing is booked, and the doctors have it on their call list');
    await button(q, 'Back').click(); await view(q, 'portal-home'); check(await q.getByRole('button', { name: /^Book|^Change or cancel/ }).count() === 0, 'until somebody has seen her, she books nothing by herself');

    // ---- B6
    await api('/clinic/online-booking', { method: 'PUT', token: T.admin, body: { on: false } }); await p.reload(); await view(p, 'portal-home'); check(await p.getByRole('button', { name: /^Book/ }).count() === 0 && await tell('/book', { what: 'checkup', at: first.at, provider: doc, words: '', worse: false }) === 409, 'switched off: nothing to book any more');
    check(!errs.length, 'no script errors ' + errs.join());
  } catch (x) { if (SHOTS) for (const [i, c] of browser.contexts().entries()) for (const pg of c.pages()) await pg.screenshot({ path: `${SHOTS}/online_FAILED${i}.png` }).catch(() => {}); throw x; }
  await browser.close();
})().catch((x) => { console.error(x); process.exit(1); });
