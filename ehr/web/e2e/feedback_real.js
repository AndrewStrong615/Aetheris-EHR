// "How was your visit?" and notices on the REAL stack (backend/app/feedback.py, migration 089; app/feedback, components/list/useSurveys.tsx, app/notices). The pass is the worker's own function, the sender a
// test sender: nothing leaves the computer. Switched on by an administrator; three patients answer on their telephone: praise, a poor visit, worse eyes; who hears of it; the report; a notice that is stopped.
// Made-up patients only. Run: E2E_REBUILD=1 E2E_SCRIPTS=feedback_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim(), flat = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();
const secrets = {};
function person(role) {   // a fresh account of the demo clinic with a known second factor
  const email = `fb-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit('Feedback ' + role)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}
const clinic = sql("SELECT clinic_id FROM users WHERE email = 'frontdesk@demo.example'"), DB = new URL(OWNER); DB.username = 'ehr_app'; DB.password = 'ehr_app_dev';
// the worker's pass, at any hour of the day (texts go out between 9 and 7 only: test_reminders.py)
const pass = () => Number(execFileSync('python', ['-c', `from app import main, db, reminders as r, feedback as f; r.FROM, r.UNTIL = 0, 24; print(f.run(${JSON.stringify(clinic)})); db.close_all()`],
  { cwd: require('path').join(__dirname, '..', '..', 'backend'), env: { ...process.env, APP_MODE: 'test', DATABASE_URL: DB.toString(), JWT_SECRET: process.env.E2E_JWT_SECRET || 'x'.repeat(40) } }).toString().trim().split('\n').pop());

(async () => {
  const mail = Object.fromEntries(['provider', 'frontdesk', 'admin'].map((r) => [r, person(r)])), T = {};
  for (const r of Object.keys(mail)) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  sql("UPDATE appointments SET status = 'cancelled' WHERE status = 'scheduled'"); sql(`UPDATE clinics SET phone = '(214) 555-0100' WHERE clinic_id = ${lit(clinic)}`);
  const doc = sql(`SELECT user_id FROM users WHERE email = ${lit(mail.provider)}`), tag = Array.from(crypto.randomBytes(5), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join('');
  let tel = 1000 + crypto.randomInt(6000);
  const someone = async (first) => { const last = first + 'asked' + tag, id = (await api('/patients?confirm_new=true', { token: T.frontdesk, body: { first_name: first, last_name: last, dob: `19${40 + (tel % 50)}-03-1${tel % 9}`, phone: `214-555-${tel++}`, sex: 'F' } })).patient_id;
    sql(`SET session_replication_role = replica; INSERT INTO encounters (encounter_id, clinic_id, patient_id, provider_id, date_of_service, status, signed_at) VALUES (gen_random_uuid(), ${lit(clinic)}, ${lit(id)}, ${lit(doc)}, current_date - 1, 'signed', now() - interval '1 day')`); return { id, last }; };
  sql("SET session_replication_role = replica; UPDATE encounters SET date_of_service = date_of_service - 400 WHERE date_of_service > current_date - 60 AND status IN ('signed', 'billed')");      // nobody else is asked
  const glad = await someone('Gala'), poor = await someone('Pola'), worse = await someone('Wera');
  const browser = await chromium.launch(), errs = [];
  const open = async (role, at) => { const p = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: 'UTC', deviceScaleFactor: SHOTS ? 2 : 1 })).newPage(); p.setDefaultTimeout(15000); p.on('pageerror', (e) => errs.push(`${role}: ${e.message}`)); p.on('dialog', (d) => d.accept());
    await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")'); await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.click('button:has-text("Sign in")');
    await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); await p.goto(WEB + at); return p; };
  const shot = (p, n) => SHOTS && p.screenshot({ path: `${SHOTS}/feedback-${n}.png`, fullPage: true });

  // ---- off until an administrator switches it on
  check(pass() === 0, 'nobody is asked while it is off');
  const a = await open('admin', '/settings'), set = a.locator('#surveys'); await set.locator('summary').click(); await set.getByRole('button', { name: 'On', exact: true }).first().click(); await set.locator('summary').getByText(/^On, test only/).waitFor(); await set.getByRole('group', { name: 'Invitation to write a public review' }).getByRole('button', { name: 'On', exact: true }).click(); await set.locator('summary').getByText(/with the invitation/).waitFor(); await shot(a, 'settings');
  check(pass() === 3, 'the three who were here yesterday are asked'); check(pass() === 0, 'and only once');

  // ---- the patients answer: the link stands on the patient's page (test sender)
  const f = await open('frontdesk', `/patient?id=${glad.id}`);
  const answer = async (p, { rating, eyes, words }, want) => { await f.goto(`${WEB}/patient?id=${p.id}`); await f.getByTestId('patient-texts').locator('summary').click(); const at = await f.getByRole('link', { name: /Answer as the patient/ }).getAttribute('href');
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }), q = await ctx.newPage(); q.setDefaultTimeout(15000); q.on('pageerror', (e) => errs.push('patient: ' + e.message)); await q.goto(new URL(at, WEB).href); await q.getByTestId('feedback-ask').waitFor();
    check(!(await q.locator('body').innerText()).includes(p.last), 'the page does not say who it is about'); await q.getByRole('button', { name: rating, exact: true }).click(); if (eyes) await q.getByRole('button', { name: eyes, exact: true }).click(); if (words) await q.fill('textarea', words);
    await q.getByRole('button', { name: 'Send', exact: true }).click(); await q.getByTestId('feedback-done').waitFor(); await q.getByText(want).first().waitFor(); const r = flat(await q.getByTestId('review').innerText()); await shot(q, 'phone-' + rating.toLowerCase().replace(' ', '-')); await ctx.close(); return r; };
  const one = await answer(glad, { rating: 'Very good', eyes: 'No', words: 'Great visit, thank you!' }, /Something wrong with your eye\?/), two = await answer(poor, { rating: 'Very poor', eyes: 'No', words: 'I waited two hours and nobody told me why.' }, /Your answer is with us/),
    three = await answer(worse, { rating: 'Good', eyes: 'Yes', words: 'The right one is all blurry since the drops.' }, /Please call us now/);
  check(one === two && two === three, 'the invitation to a public review is word for word the same for everybody');

  // ---- who hears of it
  await f.goto(WEB + '/patients'); const row = (q, p) => q.locator(`.li[data-patient="${p.id}"]`); await row(f, poor).waitFor(); await row(f, worse).waitFor(); await shot(f, 'list');
  check(/I waited two hours/.test(flat(await row(f, poor).innerText())), 'the poor visit stands on the front desk\'s list in the patient\'s own words'); check(await row(f, glad).count() === 0, 'plain praise does not');
  const d = await open('provider', '/patients'); await row(d, worse).waitFor(); check(/all blurry since the drops/.test(flat(await row(d, worse).innerText())), 'the doctor sees the worse eye at once'); check(!/waited two hours/.test(flat(await d.locator('body').innerText())), 'and not the complaint about waiting'); await d.close();
  const gone = () => f.waitForFunction((id) => !document.querySelector(`.li[data-patient="${id}"]`), poor.id, { timeout: 4000 }); await f.waitForTimeout(800);
  for (let n = 0; n < 3; n++) { await row(f, poor).getByRole('button', { name: /is dealt with$/ }).click().catch(() => {}); if (await gone().then(() => true, () => false)) break; }      // a press right after the list has moved is refused
  await gone(); check(sql(`SELECT waits FROM patient_surveys WHERE patient_id = ${lit(poor.id)}`) === 'f', '"Dealt with" takes it off, the answer stays');

  // ---- an offer needs a signature, a notice goes out and can be stopped
  await f.goto(`${WEB}/patient?id=${glad.id}`); const box = f.getByTestId('patient-texts'); await box.locator('summary').click(); await box.getByRole('button', { name: /signed/i }).click(); await box.getByText(/signed/i).first().waitFor(); await f.waitForTimeout(300); check(sql(`SELECT count(*) FROM offer_consents WHERE patient_id = ${lit(glad.id)} AND ended_at IS NULL`) === '1', 'the signed yes to offers is on file');
  await a.goto(WEB + '/reports/feedback'); await a.getByText('I waited two hours and nobody told me why.').first().waitFor(); await a.getByTestId('spread').waitFor(); await shot(a, 'report'); check(/3/.test(flat(await a.locator('main').innerText())), 'the report holds the answers');
  await a.goto(WEB + '/notices'); await a.getByRole('button', { name: 'An offer' }).click(); await a.getByRole('button', { name: 'Everybody', exact: true }).click(); await a.getByTestId('reach').getByText('1 patient gets it').waitFor(); check(true, 'an offer goes only to the one who signed');
  const send = a.locator('.endbar button.primary'); await a.getByRole('button', { name: 'News of the clinic' }).click(); await a.getByTestId('reach').getByText(/patients get it/).waitFor(); await a.locator('textarea').fill('20% off all glasses this month'); await a.getByLabel('No company pays the clinic for this message').check(); await send.click();
  await a.getByText(/This is an offer\./).waitFor(); check(sql('SELECT count(*) FROM notices') === '0', 'an offer is not sent as news');
  await a.locator('textarea').fill('We are closed on Monday, January 18.'); await a.waitForFunction(() => !document.querySelector('.endbar button.primary').disabled); await shot(a, 'notice'); await send.click(); await a.getByTestId('notice-row').waitFor(); check(/On its way: 0 of/.test(flat(await a.getByTestId('notice-row').innerText())), 'the notice is on its way');
  await a.getByRole('button', { name: /^Stop the notice/ }).click(); await a.getByText('Stopped. Nobody else gets it.').waitFor(); pass(); check(sql("SELECT count(*) FROM patient_texts WHERE sentence = 'notice'") === '0', 'a stopped notice reaches nobody else');
  check(!errs.length, 'no script errors ' + errs.join('; ')); await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
