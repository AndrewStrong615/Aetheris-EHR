// Operations on the REAL stack (backend/app/surgery.py, app/surgery/, components/Surgery.tsx, components/list/useSurgery.tsx). Synthetic patients only.
//  S1 the order of a signed visit is on the front desk's list; a day and a place there, in one form; the visits afterwards come onto the list
//  S2 the doctor's row on the day of the operation; what the chart holds stands before it; the note: nothing chosen in advance, what does not fit is read again, leaving asks
//  S3 signed: chart and visit say it in one line, the sheet of paper, the biller's task; a correction keeps the first note; taken back = planned again
//  S4 planned by hand from the visit's menu, for both eyes; called off by the front desk; the list of all operations
// Run: E2E_SCRIPTS=surgery_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { entry } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim();
const secrets = {};
function person(role) {   // a fresh account of the demo clinic with a known second factor
  const email = `su-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit('Surg ' + role)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}

(async () => {
  const ROLES = ['provider', 'technician', 'frontdesk'], mail = Object.fromEntries(ROLES.map((r) => [r, person(r)])), T = {};
  for (const r of ROLES) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  const tag = Array.from(crypto.randomBytes(5), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join(''), day = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);
  const browser = await chromium.launch(), errs = [], P = {};
  const signIn = async (role) => {
    const p = await (await browser.newContext({ viewport: { width: 1280, height: 860 }, timezoneId: 'UTC', deviceScaleFactor: process.env.E2E_SHOTS ? 2 : 1 })).newPage(); p.setDefaultTimeout(15000); p.on('pageerror', (e) => errs.push(`${role}: ${e.message}`));
    await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")');
    await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.click('button:has-text("Sign in")'); await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); return p;
  };
  for (const r of ROLES) P[r] = await signIn(r);
  const doc = P.provider, desk = P.frontdesk, tech = P.technician, shot = async (p, name) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/surgery_${name}.png`, fullPage: true }); }, me = sql(`SELECT user_id FROM users WHERE email = ${lit(mail.provider)}`);
  const someone = async (first) => (await api('/patients?confirm_new=true', { token: T.frontdesk, body: { first_name: first, last_name: first[0] + 'surg' + tag, dob: '1950-01-02', phone: '555-010-2030' } })).patient_id;
  const visit = async (pid, words) => { const E = (await api('/encounters', { token: T.provider, body: { patient_id: pid, chief_complaint: 'blurry' } })).encounter_id; if (!words) return E;
    const n = await api(`/encounters/${E}/process`, { token: T.provider, body: { transcript: words } }); await api(`/encounters/${E}/sign`, { token: T.provider, body: { ...Object.fromEntries(['draft_version', 'findings', 'billing', 'medications', 'follow_up'].map((k) => [k, n[k]])), orders: [{ kind: 'procedure', title: 'Cataract surgery right eye', eye: 'OD' }] } }); return E; };
  const row = (p, name) => entry(p, 'surgery-row', name + 'surg' + tag), op = (p, eye = 'OD') => p.locator(`[data-testid=operation][data-eye=${eye}]`), form = doc.getByTestId('note-form');

  // ---- S1
  const ada = await someone('Ada'); await api(`/patients/${ada}/allergies`, { token: T.technician, body: { substance: 'sulfa', reaction: 'rash' } }); await api(`/patients/${ada}/medications`, { token: T.technician, body: { name: 'tamsulosin', sig: 'daily' } });
  await visit(ada, 'Lens OD 3+ NS. Assessment: cataract OD. Plan: cataract surgery right eye.');
  await api(`/patients/${ada}/lens-plan`, { token: T.provider, body: { was: null, charts: '', seen: ['SN60WF was never planned in this clinic before: compare its letters with the box or the catalogue.'], eye: 'OD', model: 'SN60WF', power: 21.5, target: -0.25 } });
  await desk.goto(WEB + '/patients'); let r = await row(desk, 'A'); await r.getByText('Operation to book: cataract surgery, right eye').waitFor();
  check(!/Cataract surgery right eye/.test(await desk.locator(`.li[data-patient="${ada}"]`).textContent()), 'S1 the order of the visit is one row for the front desk, not an order as well');
  await r.getByRole('button', { name: /^Give the operation of/ }).click(); const f = desk.getByTestId('surgery-day-form'); await f.getByLabel('Day of the operation').fill(day(0)); await f.getByLabel('Where').fill('North Surgery Center'); await shot(desk, 'desk_day'); await f.getByRole('button', { name: 'Save the day' }).click();
  await desk.getByText(/cataract surgery, right eye on /).waitFor(); await desk.locator(`.li[data-patient="${ada}"]`).filter({ hasText: /Day 1 after cataract surgery/ }).waitFor(); check(true, 'S1 with the day the visits afterwards stand on the front desk’s list'); await shot(desk, 'desk_visits');

  // ---- S2
  await doc.goto(WEB + '/patients'); r = await row(doc, 'A'); await r.getByText('Operation today: cataract surgery, right eye').waitFor(); await r.getByText('lens SN60WF +21.5 D', { exact: false }).waitFor(); await shot(doc, 'doctor_list');
  await r.getByRole('button', { name: /^Write the operative note/ }).click(); const before = doc.getByTestId('before'); await before.getByText('SN60WF +21.5 D, target -0.25').waitFor();
  check(/sulfa \(rash\)/.test(await before.innerText()) && /tamsulosin/.test(await before.innerText()), 'S2 allergies, lens and the medicine behind a floppy iris stand before the operation'); await shot(doc, 'before');
  check(await doc.locator('button.primary:visible').count() === 1, 'S2 one real button on the page');
  await doc.getByRole('button', { name: 'Write the operative note' }).click(); await form.waitFor();
  check(!await form.locator('.tray [aria-pressed=true]').count() && await form.getByLabel('Day').inputValue() === day(0) && await form.getByLabel('Where').inputValue() === 'North Surgery Center' && await form.getByLabel('What was done').inputValue() === '', 'S2 day and place are filled in; lens, complications and the text are not');
  const sign = form.getByRole('button', { name: 'Sign the operative note' }); check(await sign.isDisabled() && /Still missing: .*the lens, what was done, complications/.test(await form.innerText()), 'S2 what is missing is said');
  await form.getByLabel('Diagnosis before the operation').fill('Nuclear cataract, right eye'); await form.getByLabel('Anesthesia').fill('Topical'); await form.getByRole('button', { name: 'As planned: SN60WF +21.5 D' }).click(); await form.getByLabel('Serial number').fill('SN-100');
  await form.getByLabel('What was done').fill('Clear corneal incision, capsulorhexis, phacoemulsification. The lens, 20.0 D, was placed in the bag of the left eye.'); await form.getByRole('button', { name: /^No complications, no specimen/ }).click(); await shot(doc, 'note_form');
  let asked = ''; doc.once('dialog', (d) => { asked = d.message(); void d.dismiss(); }); await doc.getByRole('link', { name: 'Patients' }).first().click(); await doc.waitForTimeout(400); check(/not signed yet/.test(asked) && /\/surgery/.test(doc.url()), 'S2 leaving with a begun note asks');
  await sign.click(); const look = form.getByTestId('look-again'); await look.waitFor(); check(/left eye/.test(await look.innerText()) && /\+20\.0 D/.test(await look.innerText()), 'S2 the other eye and another lens power in the text are read again before signing'); await shot(doc, 'look_again');
  await form.getByLabel('What was done').fill('Clear corneal incision, capsulorhexis, phacoemulsification, irrigation and aspiration. The lens was placed in the capsular bag. Wound watertight.'); check(!await look.count(), 'S2 correcting the text starts anew');
  await form.getByLabel(/^Plan: drops/).fill('Prednisolone acetate four times a day, shield at night.'); await sign.click(); const note = doc.getByTestId('op-note'); await note.getByText('SN60WF +21.5 D, serial number SN-100').waitFor(); await shot(doc, 'signed');
  check(/Complications\s+none/.test(await note.innerText()) && /Blood loss\s+minimal/.test(await note.innerText()), 'S2 the press wrote exactly its three things');

  // ---- S3
  await doc.evaluate(() => { window.print = () => {}; }); await doc.getByRole('button', { name: 'Print', exact: true }).click(); const sheet = doc.getByTestId('op-paper'); await sheet.waitFor({ state: 'attached' }); check(/Ada/.test(await sheet.textContent()) && /01\/02\/1950/.test(await sheet.textContent()), 'S3 the sheet names the patient'); if (SHOTS) { await doc.emulateMedia({ media: 'print' }); await shot(doc, 'paper'); await doc.emulateMedia({ media: null }); }
  await doc.goto(`${WEB}/patient?id=${ada}`); const line = doc.getByTestId('surgery-line'); await line.getByText('Today', { exact: false }).first().waitFor(); check(/SN60WF/.test(await line.innerText()) && /Cataract surgery/.test(await doc.getByTestId('ctx-treatments').innerText()), 'S3 the chart says it, and the treatment stands there by itself'); await shot(doc, 'chart');
  const next = await visit(ada); await tech.goto(`${WEB}/patient?id=${ada}`); await tech.getByTestId('surgery-line').waitFor(); await doc.goto(`${WEB}/visit?id=${next}`); await doc.getByTestId('surgery-line').getByText('cataract surgery', { exact: false }).first().waitFor(); check(true, 'S3 so does the next visit'); await shot(doc, 'visit');
  check(sql(`SELECT count(*) FROM tasks WHERE patient_id = ${lit(ada)} AND role = 'biller' AND status = 'open' AND title LIKE 'Bill the operation%'`) === '1', 'S3 the biller is told, once');
  await doc.goto(`${WEB}/surgery?id=${ada}`); await doc.getByRole('button', { name: 'Correct the note' }).click(); await form.getByLabel('Serial number').fill('SN-101'); await form.getByLabel('What is corrected?').fill('serial number'); await form.getByRole('button', { name: 'Sign the correction' }).click(); await note.getByText('SN-101', { exact: false }).waitFor();
  await doc.getByText('Earlier versions of the note (1)').click(); check(/SN-100/.test(await op(doc).innerText()), 'S3 a correction keeps the note as it was signed');
  await doc.getByRole('button', { name: 'Take it back' }).click(); await doc.getByLabel(/^Why is the note taken back/).fill('wrong eye'); await doc.getByRole('button', { name: 'Take the note back' }).click(); await doc.locator('[data-testid=operation][data-status=planned]').waitFor();
  check(sql(`SELECT count(*) FROM treatments WHERE patient_id = ${lit(ada)} AND removed_at IS NULL`) === '0', 'S3 taken back: planned again, and no treatment on the chart');

  // ---- S4
  const ben = await someone('Ben'), B = await visit(ben); await doc.goto(`${WEB}/visit?id=${B}`); await doc.getByTestId('visit-menu').click(); await doc.locator('[data-menu]').getByText('Plan an operation').click(); const plan = doc.getByTestId('plan-form'); await plan.waitFor();
  await plan.getByLabel('Operation', { exact: true }).selectOption('strabismus'); check(await plan.getByRole('button', { name: 'Plan it' }).isDisabled(), 'S4 no eye, no plan'); await plan.getByRole('button', { name: /^Both/ }).click(); await shot(doc, 'plan'); await plan.getByRole('button', { name: 'Plan it' }).click();
  await op(doc, 'OS').waitFor(); check(await doc.getByTestId('operation').count() === 2, 'S4 both eyes are two operations');
  await desk.goto(`${WEB}/surgery?id=${ben}`); await op(desk, 'OD').getByRole('button', { name: /strabismus/ }).first().waitFor(); if (!await desk.getByRole('button', { name: 'Call it off' }).count()) await op(desk, 'OD').getByRole('button', { name: /strabismus/ }).first().click();
  check(!await desk.getByTestId('before').count() && !await desk.getByRole('button', { name: /note/ }).count(), 'S4 the front desk sees day and place, nothing medical'); await desk.getByRole('button', { name: 'Call it off' }).click(); await desk.getByLabel('Why is it called off?').fill('wants to wait'); await desk.locator('button:has-text("Call it off")').click();
  await desk.locator('[data-testid=operation][data-status=off]').waitFor(); await shot(desk, 'desk_off'); await doc.goto(WEB + '/surgery'); await doc.getByTestId('surgery-day').first().waitFor(); check(new RegExp('Bsurg' + tag).test(await doc.locator('.surg').innerText()), 'S4 the list of all operations'); await shot(doc, 'all');
  check(!errs.length, 'no error on any page ' + errs.join(' | '));
  await browser.close();
})().catch((e) => { console.error(e.stack ?? e); process.exit(1); });
