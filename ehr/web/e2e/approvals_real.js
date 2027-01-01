// Insurer approvals that run out, on the REAL stack (app/approvals.py, components/Approvals.tsx). Synthetic patients only.
//  A1 the front desk types in the insurer's letter on the patient's page; what cannot be right is refused by name and the words stay; leaving asks
//  A2 the number stands on the claim of the right drug, and not on another drug's
//  A3 one that ends soon stands on the front desk's and the biller's patient list, not on the doctor's; "Asked the insurer" puts it off for a week; "Enter the new one" ends it
//  A4 the technician and the physician read it before the needle, only while the approval does not hold today
//  A5 "Entered by mistake" with a reason, "Not needed any more", two insurers
// Asked for electronically (app/ask_insurer.py), with the real worker code and the pretend insurer: nothing leaves this computer
//  B1 an ordered drug without an approval is one line in the signing window; signed, it goes by itself, nobody gets a task, and the approval stands on the patient's page
//  B2 refused: the physician reads the insurer's words, the technician hears it before the needle; what was sent can be read
//  B3 "Ask the insurer" on the patient list, and "Add an approval" on the patient's page; an insurer that does not know the patient is the front desk's, and "Ask again" ends that
// Run: E2E_SCRIPTS=approvals_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process'), path = require('path');
const { freshCode } = require('./totp');
const { visitScreen } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim();
const OUTBOX = require('fs').mkdtempSync('/tmp/approvals-outbox-');
const work = () => execFileSync('python', ['-c', 'from app import db, worker; print(worker.run_once()); db.close_all()'], { cwd: path.join(__dirname, '../../backend'),   // one pass of the real worker, as its own database role
  env: { ...process.env, APP_MODE: 'test', OUTBOX_DIR: OUTBOX, DATABASE_URL: OWNER.replace(/\/\/[^@]+@/, '//ehr_app:ehr_app_dev@'), WORKER_DATABASE_URL: OWNER.replace(/\/\/[^@]+@/, '//ehr_worker:ehr_worker_dev@') } }).toString().trim();
const secrets = {};
function person(role) {   // a fresh account of the demo clinic with a known second factor
  const email = `ap-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit('Appr ' + role)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}

(async () => {
  const ROLES = ['provider', 'technician', 'frontdesk', 'biller'], mail = Object.fromEntries(ROLES.map((r) => [r, person(r)])), T = {};
  for (const r of ROLES) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  const tag = Array.from(crypto.randomBytes(5), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join(''), day = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);
  const words = (iso) => new Date(iso + 'T12:00:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
  const someone = async (first, x = {}) => (await api('/patients?confirm_new=true', { token: T.frontdesk, body: { first_name: first, last_name: first[0] + 'appr' + tag, dob: '1950-01-02', insurance_payer_id: 'DEMO1', insurance_member_id: 'M' + first, ...x } })).patient_id;
  const letter = (pid, x) => api(`/patients/${pid}/approvals`, { token: T.biller, body: { drug: 'Eylea', eye: 'OS', auth_number: 'PA-1', valid_from: day(-100), valid_until: day(100), ...x } });
  const inject = async (pid, drug) => {
    const E = (await api('/encounters', { token: T.provider, body: { patient_id: pid } })).encounter_id;
    const n = await api(`/encounters/${E}/process`, { token: T.provider, body: { transcript: 'Macula OS subretinal fluid. Intravitreal injection OS done today without complication. Assessment: wet AMD OS. Plan: return 4 weeks.' } });
    await api(`/encounters/${E}/sign`, { token: T.provider, body: { ...Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])),
      treatments: [{ code: '67028', eye: 'OS', drug }] } });
    return E;
  };
  const browser = await chromium.launch(), errs = [], P = {};
  const signIn = async (role) => {
    const p = await (await browser.newContext({ viewport: { width: 1280, height: 860 }, timezoneId: 'UTC' })).newPage(); p.setDefaultTimeout(15000); p.on('pageerror', (e) => errs.push(`${role}: ${e.message}`));
    await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")');
    await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.click('button:has-text("Sign in")'); await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); return p;
  };
  for (const r of ROLES) P[r] = await signIn(r);
  const desk = P.frontdesk, box = desk.getByTestId('approvals'), form = desk.getByTestId('approval-form'), shot = async (p, name) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/approvals_${name}.png` }); };
  const letter_ = async () => { await box.getByRole('button', { name: 'Add an approval' }).click(); await form.getByRole('button', { name: 'I have its answer' }).click({ timeout: 1500 }).catch(() => {}); await form.getByLabel('Approval number').waitFor(); };   // no insurer asked electronically yet: the form is the letter's at once
  const unfold = (x) => x.locator('summary').click();
  const buttons = () => box.evaluate((e) => [...e.querySelectorAll('button')].filter((b) => b.checkVisibility() && !b.closest('details:not([open]) > :not(summary)')).map((b) => b.textContent));
  const type = async (f) => { for (const [label, v] of Object.entries(f)) { const at = form.getByLabel(label); if (label === 'Eye' || label === 'Which insurer') await at.selectOption(v); else await at.fill(v); } };
  const rows = (p, first) => p.locator('.one [data-testid=approval-row]').filter({ hasText: `${first[0]}appr${tag}, ${first}` });

  // ---- A1
  const ada = await someone('Ada');
  await desk.goto(`${WEB}/patient?id=${ada}`); await box.getByText('None on file.').waitFor(); await letter_();
  check(await form.innerText().then((t) => t.includes('DEMO1')), 'A1 the form names the insurer on the chart');
  await type({ 'What was approved': 'Eylea', Eye: 'OS', 'Approval number': 'PA-4471', 'First day': day(-10), 'Last day': day(-20), 'How many treatments': '3' });
  await form.getByRole('button', { name: 'Save approval' }).click(); await form.getByRole('alert').filter({ hasText: 'before the first day' }).waitFor();
  check(await form.getByLabel('Approval number').inputValue() === 'PA-4471', 'A1 a last day before the first is refused by name, and what was typed stays');
  let asked = ''; desk.once('dialog', (d) => { asked = d.message(); void d.dismiss(); }); await desk.getByRole('link', { name: 'Balances' }).first().click(); await desk.waitForTimeout(400);
  check(asked.includes('approval you are typing') && desk.url().includes('/patient?'), 'A1 leaving with a letter half typed in asks first');
  await type({ 'Last day': day(200) }); await shot(desk, 'form'); await form.getByRole('button', { name: 'Save approval' }).click();
  await box.getByTestId('approval').filter({ hasText: 'PA-4471' }).waitFor();
  check(JSON.stringify(await buttons()) === '["Add"]', 'A1 at rest the box has one button'); await unfold(box.getByTestId('approval')); await shot(desk, 'one');
  check(/Number PA-4471/.test(await box.innerText()) && /0 of 3 treatments/.test(await box.innerText()) && !await form.count(), 'A1 it stands on the page with its days and how many are counted');

  // ---- A2
  const claimOf = async (E) => (await api('/claims', { token: T.biller })).find((c) => c.encounter_id === E);
  let E = await inject(ada, 'aflibercept 2 mg (Eylea)');
  check((await claimOf(E)).prior_auth_number === 'PA-4471', 'A2 the claim of an Eylea injection carries the number');
  const bo = await someone('Bo'); await letter(bo, { auth_number: 'PA-BO' }); E = await inject(bo, 'faricimab (Vabysmo)');
  check(!(await claimOf(E)).prior_auth_number, 'A2 the claim of another drug does not');
  await desk.reload(); await box.getByRole('img', { name: '1 of 3 treatments' }).waitFor(); check(true, 'A2 the treatment is counted');

  // ---- A3
  const cy = await someone('Cy'); await letter(cy, { auth_number: 'PA-CY', valid_until: day(12) });
  await api('/appointments?confirm_second=true', { token: T.frontdesk, body: { patient_id: cy, starts_at: day(20) + 'T15:00:00Z', provider_id: sql(`SELECT user_id FROM users WHERE email = ${lit(mail.provider)}`), reason: 'Eylea' } });
  for (const r of ROLES) await P[r].goto(WEB + '/patients');
  await rows(desk, 'Cy').waitFor(); await rows(P.biller, 'Cy').waitFor(); await shot(desk, 'list');
  const said = await rows(desk, 'Cy').innerText();
  check(said.includes(`ends on ${words(day(12))}, in 12 days. Ask for a new one`) && said.includes('Next visit booked') && said.includes('PA-CY'), `A3 the front desk's row says what, until when and the next visit`);
  check(!await P.provider.getByText('Insurer approval for').count() && !await P.technician.getByText('Insurer approval for').count(), "A3 it is not on the doctor's or the technician's list");
  await rows(desk, 'Cy').getByTestId('row-menu').click(); await desk.getByRole('menuitem', { name: /Asked the insurer/ }).click(); await desk.getByText(/Back on this list on/).waitFor(); await rows(desk, 'Cy').waitFor({ state: 'detached' });
  check(true, 'A3 "Asked the insurer" takes it off the list for a week and says so');
  await P.biller.evaluate(() => dispatchEvent(new Event('focus'))); await rows(P.biller, 'Cy').waitFor({ state: 'detached', timeout: 40000 }); check(true, "A3 the biller's open page hears of it by itself");
  sql(`UPDATE prior_auths SET look_again_on = current_date WHERE auth_number = 'PA-CY'`); await desk.reload(); await rows(desk, 'Cy').getByText('insurer asked on').waitFor();
  await rows(desk, 'Cy').getByRole('button', { name: /Enter the new approval of/ }).click(); await form.waitFor();
  check(await form.getByLabel('What was approved').inputValue() === 'Eylea' && await form.getByLabel('Eye').inputValue() === 'OS' && await form.getByLabel('Approval number').evaluate((e) => e === document.activeElement), 'A3 "Enter the new one" opens the form with drug and eye, the cursor in the number');
  await type({ 'Approval number': 'PA-CY2', 'First day': day(13), 'Last day': day(190) }); await form.getByRole('button', { name: 'Save approval' }).click(); await box.getByTestId('approval').filter({ hasText: 'PA-CY2' }).waitFor();
  check(!(await api('/approvals', { token: T.biller })).some((x) => x.patient_id === cy), 'A3 with the new one on file nobody is reminded any more');

  check(!desk.url().includes('renew'), 'A3 a reload does not ask for the same letter again');

  // ---- A4
  const di = await someone('Di'); await letter(di, { auth_number: 'PA-DI', valid_from: day(-200), valid_until: day(-3) });
  E = (await api('/encounters', { token: T.provider, body: { patient_id: di } })).encounter_id;
  await P.technician.goto(`${WEB}/intake?id=${E}`); const line = (p) => p.getByTestId('not-approved'); await line(P.technician).waitFor(); await shot(P.technician, 'intake');
  check((await line(P.technician).innerText()).includes(`Eylea, left eye: the approval on file ended ${words(day(-3))}`), 'A4 the technician reads it before the patient is prepared');
  await P.provider.goto(`${WEB}/visit?id=${E}`); await visitScreen(P.provider); await line(P.provider).waitFor(); await shot(P.provider, 'visit'); check(true, 'A4 so does the physician');
  await letter(di, { auth_number: 'PA-DI2', valid_from: day(-1), valid_until: day(150) }); await P.provider.reload(); await visitScreen(P.provider); await P.provider.waitForTimeout(500);
  check(!await line(P.provider).count(), 'A4 with a new approval on file the line is gone');

  const fay = await someone('Fay'); await letter(fay, { auth_number: 'PA-FAY', valid_from: day(-200), valid_until: day(-3) }); await inject(fay, 'aflibercept 2 mg (Eylea)');
  await P.biller.goto(`${WEB}/claims`); const held = P.biller.locator('tr').filter({ hasText: `Fappr${tag}, Fay` }).first(); await held.waitFor();
  check((await held.innerText()).includes(`the one for Eylea, left eye ended ${words(day(-3))}`), 'A4 a claim whose approval had ended waits for the biller and says why'); await shot(P.biller, 'claim');

  // ---- A5
  const eve = await someone('Eve', { second_payer_id: 'DEMO2', second_member_id: 'S2' }); await desk.goto(`${WEB}/patient?id=${eve}`); await letter_();
  await type({ 'What was approved': 'Vabysmo', Eye: 'none', 'Approval number': 'PA-EVE', 'First day': day(-3), 'Last day': day(9), 'Which insurer': '2' }); await form.getByRole('button', { name: 'Save approval' }).click();
  const mine = box.getByTestId('approval').filter({ hasText: 'PA-EVE' }); await mine.waitFor(); await unfold(mine); check((await mine.innerText()).includes('DEMO2') && (await mine.innerText()).includes('either eye'), 'A5 with two insurers the one that gave it is chosen');
  await mine.getByRole('button', { name: 'Entered by mistake' }).click(); await mine.getByLabel('What was wrong').fill('wrong patient'); await mine.getByRole('button', { name: 'Take it off' }).click(); await mine.waitFor({ state: 'detached' });
  await letter(eve, { auth_number: 'PA-EVE2', valid_until: day(9), plan: 1 }); await desk.reload(); const two = box.getByTestId('approval').filter({ hasText: 'PA-EVE2' });
  await unfold(two); desk.once('dialog', (d) => void d.accept()); await two.getByRole('button', { name: 'Not needed any more' }).click(); await box.getByText('Earlier ones (1)').click(); await two.getByText('no new one needed').waitFor();
  check(true, 'A5 one entered by mistake is off the page, one that is not needed any more is folded away');

  // ---- B1
  sql(`UPDATE users SET npi = '1234567893' WHERE email = ${lit(mail.provider)}`); await desk.setViewportSize({ width: 1280, height: 860 });
  const seen = async (first, transcript, member, x = {}) => {   // a patient with a note that is ready to sign
    const pid = await someone(first, { insurance_member_id: member, ...x }), V = (await api('/encounters', { token: T.provider, body: { patient_id: pid } })).encounter_id;
    return { pid, V, n: await api(`/encounters/${V}/process`, { token: T.provider, body: { transcript } }) };
  };
  const sign = (v) => api(`/encounters/${v.V}/sign`, { token: T.provider, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, v.n[k]])) });
  const AMD = 'Macula OS subretinal fluid. Assessment: wet AMD OS. Plan: ', doc = P.provider, requests = box.getByTestId('approval-request');
  const gus = await seen('Gus', AMD + 'do a prior auth for Eylea, left eye. Return in 4 weeks.', 'M77');
  await doc.goto(`${WEB}/visit?id=${gus.V}`); await visitScreen(doc); await doc.locator('[data-testid=review-sign]').waitFor({ state: 'attached' });
  for (let i = 0; i < 10 && !await doc.locator('[data-testid=review-sign]:not([disabled])').waitFor({ timeout: 1500 }).then(() => true, () => false); i++) await doc.locator('[data-testid^=confirm-item]').first().click({ timeout: 1000 }).catch(() => {});
  await doc.click('[data-testid=review-sign]'); const paperLine = doc.getByTestId('sum-papers'); await paperLine.waitFor(); await shot(doc, 'ask_sign');
  check((await paperLine.innerText()).includes('goes to the insurer by itself') && !await paperLine.locator('.paperpick').count(), 'B1 the signing window says that it goes by itself, and asks nothing');
  await doc.click('[data-testid=confirm-sign]'); await doc.waitForSelector('[data-testid=action-signed]');
  check((await doc.getByTestId('signed-paper').innerText()).includes('on its way to the insurer'), 'B1 the signed note says so');
  const deskTasks = async (pid) => (await api('/tasks', { token: T.frontdesk })).filter((t) => t.patient_id === pid && /nsurer/.test(t.title));
  check(!(await deskTasks(gus.pid)).length, 'B1 and the front desk has nothing to do');
  work(); await desk.goto(`${WEB}/patient?id=${gus.pid}`); await box.getByTestId('approval').filter({ hasText: 'PA-TEST-' }).waitFor(); await shot(desk, 'ask_approved');
  await unfold(box.getByTestId('approval')); check((await box.innerText()).includes('0 of 12 treatments') && !await requests.count() && !(await deskTasks(gus.pid)).length, "B1 the insurer's approval stands on the patient's page, without a task for anybody");

  // ---- B2
  const hal = await seen('Hal', AMD + 'do a prior auth for Vabysmo, left eye. Return in 4 weeks.', 'M78'); await sign(hal); work();
  await doc.goto(WEB + '/patients'); const refused = doc.locator('.one').filter({ hasText: `Happr${tag}, Hal` }); await refused.getByText('The insurer refused Vabysmo, left eye').first().waitFor(); await refused.locator('button', { hasText: 'Show both' }).click(); await refused.getByText('Step therapy').waitFor(); await shot(doc, 'ask_refused_doctor');
  check((await refused.innerText()).includes('Step therapy'), "B2 the physician's list has the insurer's words");
  await desk.goto(`${WEB}/patient?id=${hal.pid}`); await requests.getByText('the insurer refused it on').waitFor(); await shot(desk, 'ask_refused_desk');
  const V2 = (await api('/encounters', { token: T.provider, body: { patient_id: hal.pid } })).encounter_id;
  await P.technician.goto(`${WEB}/intake?id=${V2}`); await line(P.technician).waitFor(); check((await line(P.technician).innerText()).includes('Vabysmo, left eye: the insurer refused it'), 'B2 the technician reads it before the needle');
  check((await buttons()).join() === 'Add,Ask again', 'B2 one next step beside it'); await unfold(requests); await requests.getByRole('link', { name: 'What was sent' }).click(); await desk.getByTestId('paper-state').getByText('Sent to the insurer electronically').waitFor(); await desk.getByTestId('paper').waitFor(); await shot(desk, 'ask_sent');
  check(true, 'B2 the sheet stays on file as it went');

  // ---- B3
  const ivy = await seen('Ivy', AMD + 'return in 4 weeks.', 'M79'); await sign(ivy); await letter(ivy.pid, { auth_number: 'PA-IVY', valid_until: day(12) });
  await api('/appointments?confirm_second=true', { token: T.frontdesk, body: { patient_id: ivy.pid, starts_at: day(20) + 'T16:00:00Z', provider_id: sql(`SELECT user_id FROM users WHERE email = ${lit(mail.provider)}`), reason: 'Eylea' } });
  const ivys = desk.locator(`[data-patient="${ivy.pid}"]`).getByTestId('approval-row');   // folded with their other open things
  await desk.goto(WEB + '/patients'); await desk.getByRole('button', { name: `Show Iappr${tag}, Ivy` }).click(); await ivys.waitFor(); await shot(desk, 'ask_list'); await ivys.getByRole('button', { name: /Ask the insurer for a new approval/ }).click();
  await desk.getByText('The insurer is being asked.').waitFor(); await ivys.waitFor({ state: 'detached' }); check(true, 'B3 one press asks the insurer, and the row is gone');
  work(); check((await api(`/patients/${ivy.pid}/approvals`, { token: T.biller })).approvals.some((a) => a.auth_number.startsWith('PA-TEST-')), 'B3 the new approval is on file');
  const jo = await seen('Jo', AMD + 'return in 4 weeks.', 'X80'); await sign(jo); await desk.goto(`${WEB}/patient?id=${jo.pid}`); await box.getByRole('button', { name: 'Add an approval' }).click();
  await form.getByLabel('For which drug or treatment').fill('Eylea'); await form.getByLabel('Eye').selectOption('OS'); check(!await form.getByLabel('Approval number').count(), 'B3 to ask, only the drug and the eye are needed'); check((await form.innerText()).includes('Test insurer'), 'B3 and the form says that this is no real insurer'); await shot(desk, 'ask_form');
  await form.getByRole('button', { name: 'Ask the insurer' }).click(); await requests.getByText('is being sent to the insurer').waitFor(); work(); await desk.reload(); await requests.getByText('did not take the request').waitFor();
  check((await deskTasks(jo.pid)).length === 1 && (await deskTasks(jo.pid))[0].detail.includes('Member number not found'), 'B3 an insurer that does not know the patient is one task for the front desk, with its words'); await shot(desk, 'ask_unknown');
  await api(`/patients/${jo.pid}`, { method: 'PATCH', token: T.frontdesk, body: { insurance_member_id: 'M80' } }); await desk.reload(); await requests.getByRole('button', { name: 'Ask again' }).click(); await requests.getByText('is being sent to the insurer').waitFor();
  check(!(await deskTasks(jo.pid)).length, 'B3 "Ask again" ends that task'); work(); await desk.reload(); await box.getByTestId('approval').filter({ hasText: 'PA-TEST-' }).waitFor(); check(true, 'B3 with the right number it is approved');
  await desk.goto(`${WEB}/patient?id=${eve}`);

  await desk.setViewportSize({ width: 390, height: 800 }); await letter_(); await box.scrollIntoViewIfNeeded(); await shot(desk, 'phone');
  check(await box.evaluate((e) => e.scrollWidth <= e.clientWidth + 1), 'A5 the form fits a narrow screen');
  check(!errs.length, 'no page errors ' + errs.join(' | '));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
