// A patient checks in on the clinic's tablet, on the REAL stack (backend/app/tablet.py, migration 071; app/tablet, components/checkin). The tablet is a browser of its own: nobody is signed in there.
//  T1 an administrator switches it on; checking somebody in makes a code, which stands in the patient's row and nowhere on the tablet
//  T2 a tablet signed in as staff does not go to a patient; wrong codes and birthdays open nothing
//  T3 the patient answers, a lost connection is said and made up for, three quiet minutes hide everything, and the birthday brings the answers back
//  T4 finished: nothing of it is left on the tablet, and its key opens nothing else
//  T6 another code: what was answered stands there, can be finished as it is, and "Stop" saves first
//  T5 front desk: the new phone number, one press; technician: the lines beside the chart, one unticked; the doctor: one History line and the drug checks
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { entry, more } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim();
const secrets = {}, flat = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();
function person(role) {
  const email = `tb-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit('Tablet ' + role)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}

(async () => {
  const mail = Object.fromEntries(['provider', 'frontdesk', 'technician', 'admin'].map((r) => [r, person(r)])), T = {};
  for (const r of ['provider', 'frontdesk', 'technician']) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  const doc = sql(`SELECT user_id FROM users WHERE email = ${lit(mail.provider)}`), tag = Array.from(crypto.randomBytes(5), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join('');
  const pid = (await api('/patients?confirm_new=true', { token: T.frontdesk, body: { first_name: 'Tilda', last_name: 'Tablet' + tag, dob: '1951-04-09', sex: 'F', phone: '214-555-0101', insurance_payer_id: 'DEMO1', insurance_member_id: 'M5' } })).patient_id, name = 'Tablet' + tag;
  await api(`/patients/${pid}/medications`, { token: T.technician, body: { name: 'Latanoprost 0.005%', eye: 'OU', sig: 'at bedtime' } }); await api(`/patients/${pid}/allergies`, { token: T.technician, body: { substance: 'codeine' } });
  const booking = (await api('/appointments?confirm_second=true', { token: T.frontdesk, body: { patient_id: pid, provider_id: doc, starts_at: new Date().toISOString(), reason: 'dry eye' } })).appointment_id;

  const browser = await chromium.launch(), errs = [];
  const ctx = (o = {}) => browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: 'UTC', deviceScaleFactor: SHOTS ? 2 : 1, ...o });
  const signIn = async (p, role) => { await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")'); await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.click('button:has-text("Sign in")');
    await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); return p; };
  const open = async (role) => { const p = await (await ctx()).newPage(); p.setDefaultTimeout(15000); p.on('pageerror', (e) => errs.push(`${role}: ${e.message}`)); return signIn(p, role); };
  const shot = async (p, n) => { if (SHOTS) await new Promise((r) => setTimeout(r, 350)); if (SHOTS) await p.screenshot({ path: `${SHOTS}/${n}.png`, fullPage: true }); };

  // ---- T1
  const a = await open('admin'); await a.goto(WEB + '/settings#tablet'); const set = a.getByTestId('set-tablet'); await set.getByRole('button', { name: 'On', exact: true }).click(); await set.getByText('On: checking somebody in').waitFor(); await shot(a, 'tablet_settings');
  check(sql(`SELECT tablet_checkin FROM clinics c JOIN users u USING (clinic_id) WHERE u.email = ${lit(mail.admin)}`) === 't', 'switched on by an administrator');
  const f = await open('frontdesk'); await f.goto(WEB + '/patients'); const row = () => entry(f, 'booking', name);
  await (await row()).getByRole('button', { name: /^Check in/ }).click(); await (await row()).getByTestId('tablet').waitFor(); const code = flat(await (await row()).getByTestId('tablet').innerText()).replace(/\D/g, '');
  check(code.length === 8, `the code stands in the row: "${flat(await (await row()).getByTestId('tablet').innerText())}"`); await shot(f, 'tablet_row');
  const visit = sql(`SELECT encounter_id FROM appointments WHERE appointment_id = ${lit(booking)}`);

  // ---- T2
  const own = await ctx({ viewport: { width: 820, height: 1100 }, hasTouch: true }), t = await own.newPage(); t.setDefaultTimeout(15000); t.on('pageerror', (e) => errs.push(`tablet: ${e.message}`));
  await signIn(t, 'frontdesk'); await t.goto(WEB + '/tablet'); await t.getByText('This device is signed in as staff').waitFor(); check(await t.locator('input').count() === 0, 'a tablet signed in as staff asks a patient for nothing');
  await t.getByRole('button', { name: 'Sign out' }).click(); await t.waitForURL((u) => u.pathname === '/' || u.pathname === ''); await t.goto(WEB + '/tablet');
  const box = t.getByLabel('The 8 digits'), next = t.getByRole('button', { name: 'Next', exact: true }); await box.waitFor(); await shot(t, 'tablet_1_code');
  check(!flat(await t.locator('body').innerText()).includes(code.slice(0, 4)) && await t.locator('nav, a').count() === 0, 'no menu, no link and no code on the tablet');
  const wrong = code.replace(/^\d/, (d) => String((Number(d) % 9) + 1)); await box.fill(wrong); await next.click(); await t.getByText('That code is not in use').waitFor();
  await box.fill(code); await next.click();
  const born = async (m, d, y) => { await t.locator('#b-m').fill(m); await t.locator('#b-d').fill(d); await t.locator('#b-y').fill(y); await next.click(); };
  await t.locator('#b-m').waitFor(); await shot(t, 'tablet_2_birthday'); check(!/Tilda/.test(await t.locator('body').innerText()), 'the code alone names nobody');
  await born('04', '10', '1951'); await t.getByText('That is not the birthday we have').waitFor(); check(!/Tilda/.test(await t.locator('body').innerText()), 'nor does a wrong birthday');
  await t.clock.install(); await born('04', '09', '1951'); await t.getByText('Hello, Tilda').waitFor();

  // ---- T3
  const go = async (label) => { await t.clock.runFor(600); await t.getByRole('button', { name: label, exact: true }).click(); }, pick = (label) => t.getByRole('button', { name: label, exact: true }).click(), on = (group, label) => t.getByRole('group', { name: group }).getByRole('button', { name: label, exact: true }).click();
  const stored = () => JSON.parse(sql(`SELECT coalesce(answers, '{}') FROM tablet_checkins WHERE encounter_id = ${lit(visit)} ORDER BY made_at DESC LIMIT 1`));
  check(!/dry eye/i.test(await t.locator('main').innerText()), 'what the front desk wrote is not shown to the patient');
  await t.getByLabel('What brings you in today?').fill('Sudden loss of vision in the left eye'); await t.clock.runFor(800); await t.getByText('Please tell somebody at the front desk now').waitFor(); await shot(t, 'tablet_3_reason'); check(true, 'a sign of an emergency is said at once, on the tablet');
  await t.getByLabel('What brings you in today?').fill('My eyes burn in the evening'); await t.clock.runFor(800); await t.getByText('Please tell somebody at the front desk now').waitFor({ state: 'detached' });
  await go('Next'); await t.getByLabel('Phone', { exact: true }).fill('214-555-0177'); await on('Is your health insurance still the same?', 'The same'); await shot(t, 'tablet_4_contact');
  await t.route('**/tablet/answers', (r) => r.abort()); await t.getByLabel('City').fill('Plano'); await t.clock.runFor(800); await t.getByText('Your answers are not saved yet').waitFor(); await t.unroute('**/tablet/answers'); await t.clock.runFor(5000); await t.getByText('Your answers are not saved yet').waitFor({ state: 'detached' });
  check(stored().contact.city === 'Plano', 'a lost connection is said, and made up for by itself');
  await go('This is right'); await pick('+ Another medicine'); await t.getByLabel('Name').fill('Warfarin 5 mg'); await t.getByLabel('How much and how often').fill('once a day'); await on('For which eye?', 'Not for the eye'); await pick('That is everything I take'); await shot(t, 'tablet_5_medicines');
  await go('Next'); await pick('+ Another allergy'); await t.getByLabel('Allergic to').fill('sulfa'); await t.getByLabel('What happened?').fill('hives'); await pick('I have no other allergies'); await shot(t, 'tablet_6_allergies');
  await go('Next'); await pick('High blood pressure'); await pick('Asthma or COPD'); await shot(t, 'tablet_7_health'); await t.clock.runFor(800); await t.waitForFunction(() => true);
  await t.clock.runFor(200000); await t.getByText('Are you still there?').waitFor(); await shot(t, 'tablet_8_idle'); check(!/Tilda|sulfa|Warfarin|blood pressure/.test(await t.locator('body').innerText()), 'after three quiet minutes nothing of it stands on the screen');
  await born('04', '09', '1951'); await t.getByText('Hello, Tilda').waitFor(); check(await t.getByLabel('What brings you in today?').inputValue() === 'My eyes burn in the evening', 'the birthday brings the answers back');
  for (const x of ['Next', 'Next', 'Next', 'Next']) await go(x);
  check(await t.getByRole('button', { name: 'Asthma or COPD' }).getAttribute('aria-pressed') === 'true', 'what was pressed is still pressed'); await go('Next');
  await t.getByRole('button', { name: 'None of these' }).first().click(); await pick('Cataract surgery'); await on('Cataract surgery: which eye?', 'Left eye'); await shot(t, 'tablet_9_eyes'); await go('Next');
  await pick('Glaucoma'); await on('Glaucoma: who in the family?', 'Mother'); await shot(t, 'tablet_10_family'); await go('Next'); await on('Do you smoke?', 'Never'); await on('Do you drive?', 'Only in daylight'); await shot(t, 'tablet_11_habits'); await go('Skip this');
  await t.getByText('You left these out').waitFor(); check(/Smoking/.test(await t.locator('.lefts').innerText()), 'what was left out is named, and may stay so'); await shot(t, 'tablet_12_end');
  // while the patient writes, the technician sees it come and cannot take it over yet
  const w = await open('technician'); await w.goto(`${WEB}/intake?id=${visit}`); const typed = w.getByTestId('from-patient'); await typed.getByText('The patient is answering on the tablet').waitFor(); check(await typed.getByTestId('take-over').count() === 0, 'nothing is taken over while the patient still writes');
  check(await typed.getByRole('button', { name: 'Do not wait for the tablet' }).count() === 1 && flat(await w.getByTestId('tablet-code').innerText()).replace(/\D/g, '') === code, 'unless somebody says so; and the code is still there, should the tablet ask for it again'); await shot(w, 'tablet_technician_filling');
  const key = await t.evaluate(() => JSON.stringify({ ...sessionStorage, ...localStorage }));
  const sent = []; t.on('request', (r) => { if (/tablet\/done/.test(r.url())) sent.push(r.headers().authorization); });
  await go('Finish'); await t.getByText('Thank you', { exact: true }).waitFor(); await shot(t, 'tablet_13_done');

  // ---- T4
  check(!/Tilda|sulfa|1951/.test(key) && !/Tilda|sulfa/.test(await t.evaluate(() => JSON.stringify({ ...sessionStorage, ...localStorage }) + document.cookie)), 'nothing about the patient is kept on the tablet');
  const tries = await Promise.all([[`/patients/${pid}`], ['/appointments'], [`/encounters/${visit}`], [`/patients/${pid}/history`], ['/tablet/answers', 'PUT'], ['/auth/me']].map(async ([p, method]) => (await fetch(WEB + '/api' + p, { method: method ?? 'GET', headers: { authorization: sent[0], 'content-type': 'application/json' }, body: method && '{}' })).status));
  check(tries.every((s) => s === 401), `the tablet's key opens nothing else, and nothing any more: ${tries.join(' ')}`);
  await t.clock.runFor(21000); await box.waitFor(); await t.goBack().catch(() => {}); await t.goto(WEB + '/tablet'); await box.waitFor(); await box.fill(code); await next.click(); await t.getByText('That code is not in use').waitFor(); check(true, 'a code that was used is over');

  // ---- T5
  await f.reload(); const told = (await row()).getByTestId('tablet-new'); await told.waitFor(); check(/New phone: 214-555-0177 \(was 214-555-0101\)/.test(flat(await told.innerText())) && /New city: Plano/.test(flat(await told.innerText())) && !/sulfa|burn|Warfarin/.test(await (await row()).innerText()), `front desk: "${flat(await told.innerText())}"`); await shot(f, 'tablet_contact');
  await more(f, await row(), 'Take over the new details'); await f.getByText('the new details are on file').waitFor(); check(sql(`SELECT phone || ' ' || city FROM patients WHERE patient_id = ${lit(pid)}`) === '214-555-0177 Plano', 'one press and they are on file');
  await w.reload(); await typed.getByTestId('take-over').waitFor(); const lines = (await typed.locator('li').allInnerTexts()).map(flat); console.log('    ' + lines.join('\n    '));
  check(['sulfa', 'Warfarin', 'blood pressure', 'burn', 'mother'].every((x) => lines.some((l) => l.toLowerCase().includes(x.toLowerCase()))), 'the technician sees what is new, line by line'); await shot(w, 'tablet_technician');
  check(sql(`SELECT count(*) FROM allergies WHERE patient_id = ${lit(pid)}`) === '1', 'nothing of it is on the chart yet');
  const d = await open('provider'); await d.goto(`${WEB}/visit?id=${visit}`); await d.getByTestId('from-patient').waitFor(); await shot(d, 'tablet_doctor_before');
  const warns = (await api(`/encounters/${visit}/check-meds`, { token: T.provider, body: { medications: [{ name: 'Timolol 0.5%', sig: 'twice a day', eye: 'OU' }] } })); check(/asthma/i.test(JSON.stringify(warns)), 'the drug check counts the asthma although nobody has looked yet');
  await typed.locator('label', { hasText: 'Warfarin' }).locator('input').uncheck(); await typed.getByTestId('take-over').click(); await typed.waitFor({ state: 'detached' }); await shot(w, 'tablet_technician_after');
  check(sql(`SELECT string_agg(substance, ',' ORDER BY substance) FROM allergies WHERE patient_id = ${lit(pid)} AND removed_at IS NULL`) === 'codeine,sulfa' && sql(`SELECT count(*) FROM medications WHERE patient_id = ${lit(pid)}`) === '1', 'one press: the ticked lines are on the chart, the unticked one is not');
  check(/burn/.test(sql(`SELECT chief_complaint FROM encounters WHERE encounter_id = ${lit(visit)}`)), 'the reason in the patient’s own words');
  await d.reload(); const hx = d.getByTestId('history'); await hx.getByText('glaucoma (mother)').waitFor(); check(await d.getByTestId('from-patient').count() === 0 && /cataract surgery, left eye/i.test(flat(await hx.innerText())), `the doctor: "${flat(await hx.innerText())}"`); await shot(d, 'tablet_doctor');
  await d.goto(`${WEB}/patient?id=${pid}`); await d.getByTestId('history').getByText('glaucoma (mother)').waitFor(); await shot(d, 'tablet_chart');
  // ---- T6 the next check-in: nobody types anything twice, and what is put down in the middle is kept
  const again = (await api(`/encounters/${visit}/tablet`, { token: T.frontdesk, method: 'POST' })).code;
  // the technician is done: the code no longer stands in the row by itself, one press in the opened row shows it
  const doneAt = sql(`SELECT coalesce(intake_done_at::text, '') FROM encounters WHERE encounter_id = ${lit(visit)}`); sql(`UPDATE encounters SET intake_done_at = now() WHERE encounter_id = ${lit(visit)}`); await f.reload(); await (await row()).getByText('ready for doctor').waitFor();
  check(await (await row()).getByTestId('tablet').count() === 0, 'with the doctor: no code in the row'); await more(f, await row(), 'Tablet code'); check(flat(await (await row()).getByTestId('tablet').innerText()).replace(/\D/g, '') === again, 'one press shows it, and it is the same code');
  sql(`UPDATE encounters SET intake_done_at = ${doneAt ? lit(doneAt) : 'NULL'} WHERE encounter_id = ${lit(visit)}`);
  await box.fill(again); await next.click(); await born('04', '09', '1951'); await t.getByText('Hello, Tilda').waitFor();
  await go('Skip this'); await t.getByLabel('City').fill('Frisco'); await t.getByRole('button', { name: 'Stop', exact: true }).click(); await box.waitFor(); check(stored().contact?.city === 'Frisco', '"Stop" saves the last word first');
  await box.fill(again); await next.click(); await born('04', '09', '1951'); await t.getByText('Hello, Tilda').waitFor(); await t.route('**/tablet/answers', (r) => r.abort()); await go('Skip this'); await t.getByLabel('City').fill('Dallas'); await t.getByRole('button', { name: 'Stop', exact: true }).click();
  await t.getByText('Your last answers may be missing').waitFor(); await t.unroute('**/tablet/answers'); check(stored().contact.city === 'Frisco', 'and when it cannot, it says so');
  const third = (await api(`/encounters/${visit}/tablet`, { token: T.frontdesk, method: 'POST' })).code; await box.fill(third); await next.click(); await born('04', '09', '1951'); await t.getByText('Hello, Tilda').waitFor();
  for (let i = 0; i < 9 && !(await t.getByRole('button', { name: 'Finish' }).count()); i++) { await t.clock.runFor(600); await t.locator('footer .primary').click(); }
  await go('Finish'); await t.getByText('Thank you', { exact: true }).waitFor(); check(stored().contact.city === 'Frisco', 'answers given before and left as they are can be finished without typing');
  for (const p of [w, d]) { await p.setViewportSize({ width: 390, height: 800 }); check(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'a phone is not pushed sideways'); }
  await t.setViewportSize({ width: 390, height: 800 }); check(await t.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'the patient may use a phone, too');
  check(!errs.length, `no error on any page ${errs.join('; ')}`);
  await browser.close(); console.log('tablet_real: all passed');
})().catch((e) => { console.error(e); process.exit(1); });
