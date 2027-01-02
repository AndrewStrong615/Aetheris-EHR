// Texts before a visit on the REAL stack (backend/app/reminders.py, migration 080; components/list/useTexts.tsx, components/PatientTexts.tsx). The pass is the worker's own function, the sender a test
// sender: nothing leaves the computer. An administrator switches it on; YES, NO and a question of three patients; the one line under the list; a wrong turn for the doctors; "No more texts".
// Made-up patients only. Run: E2E_REBUILD=1 E2E_SCRIPTS=reminders_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim(), flat = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();
const secrets = {};
function person(role) {   // a fresh account of the demo clinic with a known second factor
  const email = `tx-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit('Texts ' + role)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}
const clinic = sql("SELECT clinic_id FROM users WHERE email = 'frontdesk@demo.example'"), DB = new URL(OWNER); DB.username = 'ehr_app'; DB.password = 'ehr_app_dev';
// the worker's pass, at any hour of the day (texts go out between 9 and 7 only: test_reminders.py)
const pass = () => Number(execFileSync('python', ['-c', `from app import main, db, reminders as r; r.FROM, r.UNTIL = 0, 24; print(r.run(${JSON.stringify(clinic)})); db.close_all()`],
  { cwd: require('path').join(__dirname, '..', '..', 'backend'), env: { ...process.env, APP_MODE: 'test', DATABASE_URL: DB.toString(), JWT_SECRET: process.env.E2E_JWT_SECRET || 'x'.repeat(40) } }).toString().trim().split('\n').pop());

(async () => {
  const mail = Object.fromEntries(['provider', 'frontdesk', 'admin'].map((r) => [r, person(r)])), T = {};
  for (const r of Object.keys(mail)) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  sql("UPDATE appointments SET status = 'cancelled' WHERE status = 'scheduled'"); sql(`UPDATE clinics SET phone = '(214) 555-0100' WHERE clinic_id = ${lit(clinic)}`);
  const doc = sql(`SELECT user_id FROM users WHERE email = ${lit(mail.provider)}`), tag = Array.from(crypto.randomBytes(5), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join('');
  let tel = 1000 + crypto.randomInt(6000);
  const someone = async (first, hour, x = {}, days = 2) => { const last = first + 'text' + tag, id = (await api('/patients?confirm_new=true', { token: T.frontdesk, body: { first_name: first, last_name: last, dob: `19${40 + (tel % 50)}-03-1${tel % 9}`, phone: `214-733-${tel++}`, insurance_payer_id: 'DEMO1', insurance_member_id: 'M1', ...x } })).patient_id;
    const booking = (await api('/appointments?confirm_second=true', { token: T.frontdesk, body: { patient_id: id, provider_id: doc, starts_at: new Date(new Date().setUTCHours(hour, 0, 0, 0) + days * 864e5).toISOString(), reason: 'glaucoma follow-up' } })).appointment_id;
    sql(`UPDATE appointments SET created_at = created_at - interval '9 days' WHERE appointment_id = ${lit(booking)}`); return { id, last, booking }; };
  const yes = await someone('Yara', 9), no = await someone('Nils', 10), ask = await someone('Ada', 11), pain = await someone('Paul', 13), spanish = await someone('Sole', 14, { language: 'Spanish' });
  const status = (p) => sql(`SELECT status || CASE WHEN confirmed_at IS NULL THEN '' ELSE ' confirmed' END FROM appointments WHERE appointment_id = ${lit(p.booking)}`);

  const browser = await chromium.launch(), errs = [];
  const open = async (role, at) => { const p = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: 'UTC', deviceScaleFactor: SHOTS ? 2 : 1 })).newPage(); p.setDefaultTimeout(15000); p.on('pageerror', (e) => errs.push(`${role}: ${e.message}`)); p.on('dialog', (d) => d.accept());
    await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")'); await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.click('button:has-text("Sign in")');
    await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); await p.goto(WEB + at); return p; };
  const shot = (p, n) => SHOTS && p.screenshot({ path: `${SHOTS}/reminders-${n}.png`, fullPage: true });

  // ---- off until an administrator switches it on
  check(pass() === 0, 'nothing is written while it is off');
  const a = await open('admin', '/settings'), set = a.locator('#reminders'); await set.locator('summary').click(); await set.getByText(/reply YES if you are coming/).waitFor(); await shot(a, 'settings');
  await set.getByRole('button', { name: 'On', exact: true }).click(); await set.getByText('On, test only: no real message leaves this system.').waitFor();
  check(pass() === 4, 'four get a text, the one who speaks Spanish does not'); check(pass() === 0, 'and only once'); await a.close();

  // ---- the answers, typed in the patient's place on the patient's page
  const f = await open('frontdesk', `/patient?id=${yes.id}`), box = f.getByTestId('patient-texts');
  const answer = async (p, words, want) => { await f.goto(`${WEB}/patient?id=${p.id}`); await box.locator('summary').click(); await f.getByLabel('Answer as the patient (test only)').fill(words); await box.getByRole('button', { name: 'Send', exact: true }).click(); await box.getByText(want).first().waitFor(); };
  await answer(yes, 'Yes, thank you!', 'The booking is confirmed.'); check(status(yes) === 'scheduled confirmed', 'YES confirms the booking'); await shot(f, 'patient');
  await answer(no, 'no', /The booking is cancelled/); check(status(no) === 'cancelled', 'NO cancels it');
  await answer(ask, 'Can I come on Friday instead?', /for a person to read/); await answer(pain, 'no, my eye is very painful since last night', /for a person to read/); check(status(pain) === 'scheduled', 'a NO with pain in it cancels nothing');

  // ---- the patient list
  await f.goto(WEB + '/patients'); await f.getByTestId('patient-list').waitFor(); const row = (p) => f.locator(`.li[data-patient="${p.id}"]`);
  await row(ask).waitFor(); check(/Can I come on Friday instead\?/.test(flat(await row(ask).innerText())), 'a question stands on the list in the patient\'s own words');
  await row(no).waitFor(); check(/Book/.test(flat(await row(no).innerText())), 'who cancelled is there to be booked again'); await row(pain).waitFor();
  const line = f.getByTestId('desk-done').locator('.fold1'); check(/done for you today · 1 to call before their visit/.test(flat(await line.innerText())), `one line: "${flat(await line.innerText())}"`);
  await line.click(); await f.getByTestId('texts-done').waitFor(); await shot(f, 'list'); const done = flat(await f.getByTestId('texts-done').innerText());
  check(new RegExp(`they cannot get a text ${spanish.last}`, 'i').test(done) && /speaks Spanish/.test(done) && /Cancelled by text/.test(done) && /Confirmed by text/.test(done), 'who has to be called and why, who cancelled, who confirmed');
  await f.getByRole('button', { name: `${spanish.last}, Sole confirmed by phone` }).click(); await f.waitForFunction(() => !document.querySelector('[data-testid=texts-done]')?.textContent.includes('cannot get a text')); check(status(spanish) === 'scheduled confirmed', 'confirmed by phone with one press');
  await row(ask).getByRole('button', { name: /^Move the visit of/ }).click(); await f.getByText('Wrote: “Can I come on Friday instead?”').first().waitFor(); const when = f.locator('label.when input').first(); await when.waitFor(); const was = await when.inputValue(); await when.fill(`${was.slice(0, 11)}15:30`); await shot(f, 'move');
  await f.locator('button.primary', { hasText: /^Move$/ }).click(); await f.getByText(/^Moved /).waitFor(); await f.waitForFunction((id) => !document.querySelector(`.li[data-patient="${id}"] [data-testid=text-row], .li[data-patient="${id}"][data-testid=text-row]`), ask.id);
  check(sql(`SELECT state FROM patient_texts WHERE patient_id = ${lit(ask.id)} AND way = 'in'`) === 'done' && /15:30/.test(sql(`SELECT starts_at FROM appointments WHERE appointment_id = ${lit(ask.booking)}`)), 'moving the visit deals with the question, its words beside the form');

  // ---- the doctors hear of pain at once, and a patient who wants no more texts gets none
  const d = await open('provider', '/patients'); await d.locator(`.li[data-patient="${pain.id}"]`).waitFor(); check(/painful since last night/.test(flat(await d.locator(`.li[data-patient="${pain.id}"]`).innerText())), 'the doctor sees the words about the pain'); await shot(d, 'doctor');
  await f.goto(`${WEB}/patient?id=${yes.id}`); await box.locator('summary').click(); await box.getByRole('button', { name: 'No more texts' }).click(); await box.getByText('No texts: they do not want any').waitFor(); check(true, '"No more texts" is one press');
  check(!errs.length, 'no script errors ' + errs.join('; ')); await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
