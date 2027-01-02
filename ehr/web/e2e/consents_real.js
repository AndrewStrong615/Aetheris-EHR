// A patient reads and signs consent forms on the clinic's tablet, on the REAL stack (backend/app/consents.py, migration 074; components/consent). The tablet is a browser of its own: nobody is signed in there.
//  C1 an administrator switches it on and sees which wordings are only our examples
//  C2 check-in: the general form waits by itself; the technician has the injection's form signed with one press; the technician's page shows the code
//  C3 the tablet: questions first, then each form: nothing is chosen in advance, the eye is said, "I want to ask something first"
//  C4 after the talk: a code that opens the form alone; a daughter signs; a lost connection keeps the signature on the screen
//  C5 the signed form on paper, the doctor's chart, the signing window's quiet line; withdrawn
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { entry } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim();
const secrets = {}, flat = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();
function person(role) {
  const email = `cf-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit('Forms ' + role)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}

(async () => {
  const mail = Object.fromEntries(['provider', 'frontdesk', 'technician', 'admin'].map((r) => [r, person(r)])), T = {};
  for (const r of ['provider', 'frontdesk', 'technician']) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  const doc = sql(`SELECT user_id FROM users WHERE email = ${lit(mail.provider)}`), name = 'Forms' + Array.from(crypto.randomBytes(5), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join('');
  const pid = (await api('/patients?confirm_new=true', { token: T.frontdesk, body: { first_name: 'Tilda', last_name: name, dob: '1951-04-09', sex: 'F', phone: '214-555-0101', insurance_payer_id: 'DEMO1', insurance_member_id: 'M5' } })).patient_id;
  const booking = (await api('/appointments?confirm_second=true', { token: T.frontdesk, body: { patient_id: pid, provider_id: doc, starts_at: new Date().toISOString(), reason: 'Eylea injection left eye' } })).appointment_id;
  const was = sql(`SELECT tablet_checkin || ' ' || consent_forms FROM clinics c JOIN users u USING (clinic_id) WHERE u.email = ${lit(mail.admin)}`);

  const browser = await chromium.launch(), errs = [];
  const ctx = (o = {}) => browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: 'UTC', deviceScaleFactor: SHOTS ? 2 : 1, ...o });
  const open = async (role) => { const p = await (await ctx()).newPage(); p.setDefaultTimeout(15000); p.on('pageerror', (e) => errs.push(`${role}: ${e.message}`)); await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")');
    await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.click('button:has-text("Sign in")'); await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); return p; };
  const shot = async (p, n) => { if (!SHOTS) return; await new Promise((r) => setTimeout(r, 350)); await p.screenshot({ path: `${SHOTS}/${n}.png`, fullPage: true }); };
  const line = (p, text) => p.getByTestId('consents').getByTestId('consent-line').filter({ hasText: text });

  // ---- C1
  const a = await open('admin'); await a.goto(WEB + '/settings#tablet'); await a.getByTestId('set-tablet').getByRole('button', { name: 'On', exact: true }).click(); await a.goto(WEB + '/settings#consents'); const set = a.getByTestId('set-consents');
  await set.getByRole('button', { name: 'On', exact: true }).click(); await set.getByText('On: patients read and sign them').waitFor(); check(/9 of 9 are our example wording/.test(flat(await set.innerText())), 'switched on, and Settings says that every wording is only our example');
  await set.locator('summary', { hasText: 'Laser to lower' }).click(); await set.getByLabel('Information for the patient').waitFor(); check(await set.getByRole('button', { name: 'Save this wording' }).isDisabled(), 'a wording is saved only with the name of whoever approved it'); await shot(a, 'consent_settings');

  // ---- C2
  const f = await open('frontdesk'); await f.goto(WEB + '/patients'); const row = () => entry(f, 'booking', name);
  await (await row()).getByRole('button', { name: /^Check in/ }).click(); await (await row()).getByTestId('tablet').waitFor(); const code = flat(await (await row()).getByTestId('tablet').innerText()).replace(/\D/g, '');
  const visit = sql(`SELECT encounter_id FROM appointments WHERE appointment_id = ${lit(booking)}`);
  const w = await open('technician'); await w.goto(`${WEB}/intake?id=${visit}`); await line(w, 'Treatment, privacy').getByText('To sign on the tablet').waitFor();
  check((await line(w, 'Injection').innerText()).includes('left eye') && /not signed/.test(await line(w, 'Injection').innerText()), 'the booking speaks of an injection in the left eye: its form is missing, and nobody had to look'); await shot(w, 'consent_technician_missing');
  await line(w, 'Injection').getByRole('button', { name: /^Have it signed/ }).click(); await line(w, 'Injection').getByText('To sign on the tablet').waitFor();
  check(flat(await line(w, 'Injection').innerText()).replace(/\D/g, '') === code, 'one press, and the patient keeps the code they have'); await shot(w, 'consent_technician_waiting');

  // ---- C3
  const t = await (await ctx({ viewport: { width: 820, height: 1100 }, hasTouch: true })).newPage(); t.setDefaultTimeout(15000); t.on('pageerror', (e) => errs.push(`tablet: ${e.message}`)); await t.goto(WEB + '/tablet');
  const start = async (c) => { await t.getByLabel('The 8 digits').fill(c); await t.getByRole('button', { name: 'Next', exact: true }).click(); await t.locator('#b-m').fill('04'); await t.locator('#b-d').fill('09'); await t.locator('#b-y').fill('1951'); await t.getByRole('button', { name: 'Next', exact: true }).click(); await t.getByText('Hello, Tilda').waitFor(); };
  const press = async (label) => { await t.waitForTimeout(600); await t.getByRole('button', { name: label, exact: true }).click(); }, form = t.getByTestId('consent');
  const draw = async () => { await t.getByTestId('pad').evaluate((x) => x.scrollIntoView({ block: 'center', behavior: 'instant' })); await t.waitForTimeout(300); const b = await t.getByTestId('pad').boundingBox();      // the page moves it when the fields of whoever signs appear
    await t.mouse.move(b.x + b.width * 0.15, b.y + b.height * 0.6); await t.mouse.down(); for (const [x, y] of [[0.25, 0.2], [0.3, 0.7], [0.45, 0.4], [0.6, 0.65], [0.85, 0.5]]) await t.mouse.move(b.x + b.width * x, b.y + b.height * y, { steps: 6 }); await t.mouse.up(); };
  await start(code); await t.getByLabel('What brings you in today?').fill('My shot'); for (let i = 0; i < 9 && !(await t.getByRole('button', { name: 'Finish' }).count()); i++) { await t.waitForTimeout(600); await t.locator('footer .primary').click(); }
  await press('Finish'); await form.getByRole('heading', { name: 'Treatment, privacy and payment' }).waitFor(); check(/Page 1 of 2/.test(await form.innerText()) && await t.getByTestId('example').count() === 1, 'behind the questions the forms, and they say that the wording is an example'); await shot(t, 'consent_1_read');
  await press('I have read it'); const sign = t.getByRole('button', { name: 'Sign', exact: true }); await sign.waitFor(); check(await sign.isDisabled() && await t.locator('.tray [aria-pressed=true]').count() === 0, 'nothing is chosen in advance');
  await draw(); check(await sign.isDisabled(), 'a signature alone does not do: who signs?'); await t.getByRole('button', { name: 'I am the patient' }).click(); await shot(t, 'consent_2_sign');
  await t.getByRole('button', { name: 'Clear it' }).click(); check(await sign.isDisabled(), 'nor does an empty field'); await draw(); await press('Sign');
  await form.getByText('LEFT').waitFor(); check(await form.getAttribute('data-page') === 'read' && /For your LEFT eye/.test(await form.innerText()), 'the next one says for which eye it is'); await shot(t, 'consent_3_injection');
  await press('I want to ask something first'); await t.getByText('Thank you', { exact: true }).waitFor(); await line(w, 'Injection').getByText('wants to ask something').waitFor({ timeout: 20000 }); check(true, 'nobody has to sign: the technician sees the question by itself'); await shot(w, 'consent_technician_question');
  const kept = () => sql(`SELECT string_agg(form || ' ' || eye || ' ' || (signed_at IS NOT NULL) || ' ' || coalesce(signer_is, '-'), ', ' ORDER BY form) FROM consents WHERE patient_id = ${lit(pid)}`);
  check(kept() === 'general NA true patient, injection OS false -', kept());

  // ---- C4
  await line(w, 'Injection').getByRole('button', { name: /^Talked about it/ }).click(); await line(w, 'Injection').getByText('To sign on the tablet').waitFor(); const second = flat(await line(w, 'Injection').innerText()).replace(/\D/g, ''); check(second.length === 8 && second !== code, 'after the talk a code of its own');
  await t.goto(WEB + '/tablet'); await start(second); await form.waitFor(); check(await t.getByLabel('What brings you in today?').count() === 0, 'it opens the form alone, no questions'); await press('I have read it'); await t.getByRole('button', { name: 'I sign for the patient' }).click(); await t.getByLabel('Your own name').waitFor(); await draw();
  check(await sign.isDisabled(), 'whoever signs for her says who they are'); await t.getByLabel('Your own name').fill('Ann Sample'); await t.getByLabel(/^Who are you to the patient/).fill('daughter'); await shot(t, 'consent_4_daughter');
  await t.route('**/tablet/sign', (r) => r.abort()); await press('Sign'); await t.getByText('We do not know yet whether your signature was saved').waitFor(); await t.unroute('**/tablet/sign'); check(await t.getByTestId('pad').locator('path').getAttribute('d') !== '', 'a lost connection is said, and the signature stays on the screen');
  await press('Sign'); await t.getByText('Thank you', { exact: true }).waitFor(); check(kept() === 'general NA true patient, injection OS true representative', kept());
  check(!/Tilda|Ann|1951/.test(await t.evaluate(() => JSON.stringify({ ...sessionStorage, ...localStorage }) + document.cookie)), 'nothing about the patient is kept on the tablet');

  // ---- C5
  await line(w, 'Injection').getByText('signed').waitFor({ timeout: 20000 }); await shot(w, 'consent_technician_signed'); await line(w, 'Injection').getByRole('link').click(); const paper = w.getByTestId('consent-paper'); await paper.waitFor(); const text = flat(await paper.innerText());
  check(/LEFT EYE/.test(text) && /Ann Sample \(daughter\), for Tilda/.test(text) && (await paper.locator('svg path').getAttribute('d')).length > 40, 'the signed form with its words, eye, signature and who signed'); await shot(w, 'consent_paper');
  const d = await open('provider'); await d.goto(`${WEB}/patient?id=${pid}`); const mine = d.getByTestId('consents'); await mine.getByText('Signed forms (2)').click(); await shot(d, 'consent_chart');
  await mine.getByRole('button', { name: /^Counts no more: Injection/ }).click(); await mine.getByRole('button', { name: 'Patient withdrew it' }).click(); await mine.getByLabel('Reason').fill('wants to wait'); await mine.getByRole('button', { name: 'Save', exact: true }).click(); await mine.getByText('withdrawn: wants to wait').waitFor();
  check(/Injection.*not signed/.test(flat(await mine.innerText())), 'withdrawn: it is missing again, and the old one stays on file with the reason');
  await d.goto(`${WEB}/visit?id=${visit}`); await line(d, 'Injection').getByText('not signed').waitFor(); await shot(d, 'consent_visit'); check(await d.getByTestId('consents').getByTestId('consent-line').count() === 1, 'the visit says so in one line, too');
  for (const p of [w, d]) { await p.setViewportSize({ width: 390, height: 800 }); check(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'a phone is not pushed sideways'); }
  check(!errs.length, `no error on any page ${errs.join('; ')}`);
  sql(`UPDATE clinics SET tablet_checkin = ${was.split(' ')[0]}, consent_forms = ${was.split(' ')[1]} WHERE clinic_id = (SELECT clinic_id FROM users WHERE email = ${lit(mail.admin)})`);
  await browser.close(); console.log('consents_real: all passed');
})().catch((e) => { console.error(e); process.exit(1); });
