// Real-stack check of cost estimates and payment plans (app/estimates.py, app/payment_plans.py, migration 079): the front desk is told that a booked patient has no insurance, looks at the estimate that is
// ready, adds a test and prints it; another patient agrees to pay a balance in parts, the statement asks for the part that is due and not for everything, and a payment that did not come stands in the
// patient list until somebody has spoken to them or it has come. What the printer gets is read in the browser's print view. Run with e2e/real_stack.sh. Synthetic patients only.
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const path = require('path');
const { freshCode } = require('./totp');
const { entry, more: choose } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const OUTBOX = fs.mkdtempSync('/tmp/estimates-outbox-'), PASSWORD = 'demo-password-1234';   // seed.DEMO_PASSWORD (synthetic accounts)
fs.mkdirSync(SHOTS, { recursive: true });
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const psql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
const work = () => execFileSync('python', ['-c', 'from app import db, worker; print(worker.run_once()); db.close_all()'], { cwd: path.join(__dirname, '../../backend'),   // one pass of the real billing worker
  env: { ...process.env, APP_MODE: 'test', OUTBOX_DIR: OUTBOX, WORKER_DATABASE_URL: OWNER.replace(/\/\/[^@]+@/, '//ehr_worker:ehr_worker_dev@') } });
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return JSON.parse(text);
}
const secrets = {}, WHO = ['provider', 'biller', 'frontdesk', 'admin'].map((x) => x + '@demo.example');
psql(`UPDATE users SET mfa_secret = NULL, mfa_enabled = false WHERE email IN (${WHO.map((x) => `'${x}'`)})`);
async function apiLogin(email) {
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  secrets[email] = (await api('/auth/mfa/enroll', { method: 'POST', token: r.pending_token })).secret;
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const [prov, bill, desk, admin] = [await apiLogin(WHO[0]), await apiLogin(WHO[1]), await apiLogin(WHO[2]), await apiLogin(WHO[3])];
  await api('/clinic/details', { method: 'PATCH', token: admin, body: { name: 'Lakeside Eye Clinic', address_line: '12 Harbor Road', city: 'Springfield', state: 'IL', zip: '62701', phone: '(217) 555-0140' } });
  const doc = (await api('/auth/me', { token: prov })).user_id, mark = Date.now().toString(36);
  const person = (first, more = {}) => api('/patients?confirm_new=true', { token: desk, body: { first_name: first, last_name: 'Synthcost' + mark, dob: '1950-01-02', phone: '555-0102', address_line: '4 Elm Street', city: 'Springfield', state: 'IL', zip: '62702', ...more } });
  const cash = await person('Cash'), soon = new Date(Date.now() + 120000).toISOString();
  const booked = await api('/appointments', { token: desk, body: { patient_id: cash.patient_id, provider_id: doc, starts_at: soon, reason: 'new patient exam', visit_type: 'new' } });
  // a patient whose insurer paid and left $40 to them
  const ada = await person('Ada', { insurance_payer_id: 'DEMO1', insurance_member_id: 'M9' });
  const a = await api('/appointments?confirm_second=true', { token: desk, body: { patient_id: ada.patient_id, provider_id: doc, starts_at: new Date().toISOString(), reason: 'cataract check' } });
  const e = (await api(`/appointments/${a.appointment_id}/check-in`, { method: 'POST', token: desk })).encounter.encounter_id, n = await api(`/encounters/${e}/process`, { token: prov, body: { transcript: 'Lens OS 2+ NS. Assessment: cataract OS. Plan: return 1 year.' } });
  const claim = (await api(`/encounters/${e}/sign`, { token: prov, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) })).claim;
  if (claim.clearinghouse_status === 'review') await api(`/claims/${claim.claim_id}/approve`, { method: 'POST', token: bill });
  work(); await api(`/claims/${claim.claim_id}/remit`, { method: 'POST', token: bill });
  const count = (t, p) => Number(psql(`SELECT count(*) FROM ${t} WHERE patient_id = '${p.patient_id}'`));

  const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: 1366, height: 1000 }, timezoneId: 'UTC' })).newPage(), errs = [];
  page.on('pageerror', (x) => errs.push(x.message)); page.setDefaultTimeout(20000);
  await page.addInitScript(() => { window.printed = 0; window.print = () => { window.printed++; }; });
  const pressed = (k) => page.waitForFunction((m) => window.printed === m, k);
  const paper = async (name) => {      // what the printer gets
    const pdf = await page.pdf({ path: `${SHOTS}/estimates_${name}.pdf`, format: 'Letter', preferCSSPageSize: true }), sheets = pdf.toString('latin1').match(/\/Type \/Page\b(?!s)/g).length;
    await page.emulateMedia({ media: 'print' }); const text = (await page.locator('body').innerText()).replace(/\s+/g, ' ').trim(); await page.emulateMedia({ media: null });
    check(sheets === 1, `${name}: one sheet of paper`); return text;
  };
  try {
    await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', WHO[2]); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[WHO[2]])); await page.click('button:has-text("Sign in")'); await page.waitForURL('**/patients');

    // 1. somebody without insurance is booked: one quiet line, and the estimate is ready behind it
    const row = (p) => page.locator(`.one [data-patient="${p.patient_id}"]`).first(), due = row(cash).getByTestId('estimate-due');
    await due.waitFor(); await page.screenshot({ path: `${SHOTS}/estimates_1_list.png` });
    check(await row(ada).getByTestId('estimate-due').count() === 0, 'nothing is said about a patient with insurance');
    await due.getByRole('link').click(); await page.getByTestId('estimate-paper').waitFor();
    const sheet = page.locator('.preview [data-testid=estimate-paper]'), money = async () => Number((await sheet.locator('.sum th').last().innerText()).replace(/[$,]/g, '')), first = await money();
    check(first > 0 && Number((await sheet.getByTestId('your-part').locator('b').innerText()).replace(/[$,]/g, '')) === first, `without insurance the whole sum is theirs: $${first}`);
    await page.getByLabel('Add a service').selectOption('92134'); await sheet.getByText('(92134)').waitFor();
    const more = await money(); check(more > first, `a scan added: $${more}`);
    await page.screenshot({ path: `${SHOTS}/estimates_2_page.png`, fullPage: true });
    let once = true; await page.route('**/api/patients/*/estimates', async (r) => { if (!once) return r.fallback(); once = false; await r.fetch(); await r.abort(); });      // the first answer gets lost: the page heals it
    await page.getByRole('button', { name: 'Print the estimate' }).click(); await pressed(1);
    const said = await paper('3_paper');
    check(['Lakeside Eye Clinic', 'What your visit will probably cost', `$${more.toFixed(2)}`, 'not a bill', 'www.cms.gov/nosurprises', '1-800-985-3059'].every((x) => said.includes(x)), 'the sheet says clinic, sum and the right to dispute');
    check(!/Take off|Add a service|Print the|Ask the insurer/.test(said), 'nothing of the screen is on the paper');
    check(count('cost_estimates', cash) === 1 && Number(psql(`SELECT total FROM cost_estimates WHERE patient_id = '${cash.patient_id}'`)) === more, 'one estimate on file, with the same sum');
    await page.goto(WEB + '/patients'); await row(cash).waitFor(); await page.waitForTimeout(800); check(await due.count() === 0, 'the line is gone from the list once it is printed');

    // 2. a balance in parts: nothing chosen in advance, one press, the agreement is printed
    await page.goto(WEB + `/patient?id=${ada.patient_id}`); const acc = page.getByTestId('account'), form = page.getByTestId('plan-form');
    await acc.getByText('owes $40.00').waitFor(); check(await acc.locator('button.primary, button:not(.word):not(.mini):not(.link)').count() <= 1, 'the account has one button, the rest are words');
    await acc.getByRole('button', { name: 'Pay in parts' }).click(); check(await form.getByRole('button', { name: 'Agree and print' }).isDisabled() && await form.locator('[aria-pressed=true]').count() === 0, 'how many parts is for the patient to say');
    await form.getByRole('button', { name: /^4 ×/ }).click(); await form.getByTestId('plan-says').getByText(/4 payments, one a month: \$10\.00 each/).waitFor(); await page.screenshot({ path: `${SHOTS}/estimates_4_plan.png`, fullPage: true });
    await form.getByRole('button', { name: 'Agree and print' }).click(); await pressed(1);
    const plan = await paper('5_plan'); check(['Your payment plan', 'You pay $40.00 in 4 payments', 'No interest and no fee', 'Nothing is taken from your card'].every((x) => plan.includes(x)) && (plan.match(/\$10\.00/g) ?? []).length === 4, 'the agreement names every payment');
    await acc.getByTestId('plan').getByText(/\$10\.00 a month, next/).waitFor(); await page.screenshot({ path: `${SHOTS}/estimates_6_account.png`, fullPage: true });
    await page.goto(WEB + '/balances'); await page.getByText(/\$10\.00 a month, next/).waitFor(); await page.screenshot({ path: `${SHOTS}/estimates_7_balances.png`, fullPage: true });

    // 3. the day is over and nothing came: one row, a word with the patient, and it is off the list for a week
    psql(`UPDATE payment_plans SET first_on = current_date - 6 WHERE patient_id = '${ada.patient_id}'`);
    await page.goto(WEB + `/statement?id=${ada.patient_id}`); const st = page.getByTestId('statement-paper'); await st.locator('.ask', { hasText: '$20.00' }).waitFor(); check(/You agreed to pay \$10\.00 a month/.test(await st.innerText()), 'the statement asks for the payment that did not come and the next one, not for everything');
    await page.screenshot({ path: `${SHOTS}/estimates_8_statement.png`, fullPage: true });
    await page.goto(WEB + '/patients'); const late = page.locator('.one .li', { hasText: 'A payment did not come' }); await late.waitFor(); await page.screenshot({ path: `${SHOTS}/estimates_9_late.png` });
    check((await api('/payment-plans/late', { token: bill })).length === 1, 'the billing sees it, too');
    await choose(page, await entry(page, 'plan-row', ada.last_name), 'Spoke to them, look again in a week'); await page.getByText(/Back on this list on/).waitFor(); await late.waitFor({ state: 'detached' });
    check((await api('/payment-plans/late', { token: desk })).length === 0, 'spoken to: off the list for a week');

    // 4. the payment comes as any other payment; the plan goes on by itself, and can be ended with a reason
    await page.goto(WEB + `/patient?id=${ada.patient_id}`); await acc.getByTestId('plan').getByText(/due since/).waitFor();
    await api(`/patients/${ada.patient_id}/payments`, { token: desk, body: { payment_id: crypto.randomUUID(), kind: 'payment', amount: '10.00', method: 'cash' } });
    await page.reload(); await acc.getByText('owes $30.00').waitFor(); check(!/due since/.test(await acc.getByTestId('plan').innerText()), 'paid: nothing is late any more');
    await acc.getByTestId('plan').getByRole('button', { name: 'End it' }).click(); await acc.getByLabel(/Why does it end/).fill('Wants to pay everything now'); await acc.getByRole('button', { name: 'End the plan' }).click();
    await acc.getByTestId('plan').waitFor({ state: 'detached' }); check(psql(`SELECT end_reason FROM payment_plans WHERE patient_id = '${ada.patient_id}'`) === 'Wants to pay everything now', 'ended with its reason, and it stays on file');
    for (const [w, h] of [[820, 1180], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); await page.goto(WEB + `/estimate?id=${cash.patient_id}&appt=${booked.appointment_id}`); await page.getByTestId('estimate-paper').first().waitFor();
      check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `nothing is wider than ${w} px`); await page.screenshot({ path: `${SHOTS}/estimates_w${w}.png`, fullPage: true }); }
    check(!errs.length, 'no script errors' + errs.join());
  } catch (x) { await page.screenshot({ path: `${SHOTS}/estimates_FAILED.png`, fullPage: true }); throw x; }
  await browser.close();
})().catch((x) => { console.error(x); process.exit(1); });
