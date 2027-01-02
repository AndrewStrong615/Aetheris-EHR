// The day of an operation in the clinic's own surgery center, on the REAL stack (backend/app/surgery_day.py, app/surgery/day, components/SurgeryDay.tsx). Synthetic patients only.
//  D1 switched off: nobody sees anything of it; an administrator switches it on in Settings
//  D2 arrival on a tablet: birthday and eye are typed blind, another birthday stops, the other eye is read out; nothing is chosen in advance
//  D3 anesthesia is the physician's; time-out: the wrong marked eye stops, what is open is read out loud
//  D4 in the room: a medicine against an allergy; two people at once; a correction keeps the first words
//  D5 the operative note, going home, off every list; the sheet of paper
// Run: E2E_SCRIPTS=surgery_day_real.js bash e2e/real_stack.sh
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
  const email = `sd-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit('Day ' + role)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}

(async () => {
  const ROLES = ['provider', 'technician', 'admin'], mail = Object.fromEntries(ROLES.map((r) => [r, person(r)])), T = {};
  for (const r of ROLES) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  const tag = Array.from(crypto.randomBytes(5), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join(''), browser = await chromium.launch(), errs = [], P = {};
  const signIn = async (role, size = { width: 1280, height: 860 }) => {
    const p = await (await browser.newContext({ viewport: size, timezoneId: 'UTC', deviceScaleFactor: SHOTS ? 2 : 1 })).newPage(); p.setDefaultTimeout(15000); p.on('pageerror', (e) => errs.push(`${role}: ${e.message}`)); p.on('dialog', (x) => x.accept());
    await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")');
    await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.click('button:has-text("Sign in")'); await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); return p;
  };
  P.provider = await signIn('provider'); P.technician = await signIn('technician', { width: 820, height: 1180 }); P.admin = await signIn('admin');
  const doc = P.provider, nurse = P.technician, shot = async (p, name) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/surgery_day_${name}.png`, fullPage: true }); };
  const pid = (await api('/patients?confirm_new=true', { token: T.provider, body: { first_name: 'Ida', last_name: 'Day' + tag, dob: '1949-03-04', phone: '555-010-2031' } })).patient_id, who = 'Day' + tag;
  await api(`/patients/${pid}/allergies`, { token: T.technician, body: { substance: 'penicillin', reaction: 'hives' } });
  const open = await api('/surgeries/open', { token: T.provider }), op = (await api(`/patients/${pid}/surgeries`, { token: T.provider, body: { kind: 'cataract', eye: 'OD' } })).operations[0].surgery_id, DAY = `${WEB}/surgery/day?id=${pid}&op=${op}`;
  await api(`/surgeries/${op}/change`, { token: T.provider, body: { rev: 1, planned_on: open.today, place: 'North Surgery Center', anesthesia: 'sedation' } });
  const pick = (p, form, tray, name) => p.getByTestId(form).getByRole('group', { name: tray, exact: true }).getByRole('button', { name, exact: true }).click(), step = (p, k) => p.getByTestId(`step-${k}`);

  // ---- D1
  await doc.goto(`${WEB}/surgery?id=${pid}&op=${op}`); await doc.getByText('North Surgery Center').first().waitFor();
  check(!await doc.getByTestId('center-line').count() && !await doc.getByText('Who gives the anesthesia').count(), 'D1 switched off: the page of the operation shows nothing of it');
  await nurse.goto(WEB + '/patients'); await nurse.locator('h1').waitFor(); await nurse.waitForLoadState('networkidle'); check(!await nurse.getByTestId('surgery-day-row').count(), 'D1 and the nurse’s list neither');
  await P.admin.goto(WEB + '/settings#surgery-center'); await P.admin.getByRole('group', { name: 'Own surgery center' }).getByRole('button', { name: 'On', exact: true }).click(); await P.admin.getByText('On: nurse and anesthesia write the day of each operation.').waitFor(); check(true, 'D1 an administrator switches it on');

  // ---- D2
  await nurse.goto(WEB + '/patients'); let row = await entry(nurse, 'surgery-day-row', who); check(/Cataract surgery, right eye/i.test(await row.innerText()), 'D2 the operation stands on the nurse’s list');
  await nurse.goto(DAY); const arrival = nurse.getByTestId('arrival-form'); await arrival.waitFor(); await shot(nurse, 'arrival');
  check(!/1949|right eye/i.test(await nurse.getByTestId('surgery-day-page').locator('.ph').innerText()) && !await nurse.getByTestId('watch').count() && !await arrival.locator('.tray [aria-pressed=true]').count(), 'D2 birthday and eye are not shown, nothing is chosen');
  check(/penicillin/.test(await nurse.getByTestId('known').innerText()), 'D2 the allergies stand on top');
  const come = async (birthday, says) => { await arrival.getByLabel('Birthday on the wristband').fill(birthday); await pick(nurse, 'arrival-form', 'The patient says', says); await pick(nurse, 'arrival-form', 'Marked with the pen', 'Right eye'); await arrival.getByRole('button', { name: 'Save the arrival' }).click(); };
  await arrival.getByLabel('Last ate at').fill('00:00'); await arrival.getByLabel('Who takes them home').fill('her son');
  await come('1949-04-03', 'Right eye'); await nurse.getByTestId('day-stop').waitFor(); check(/may be another patient/.test(await nurse.getByTestId('day-stop').innerText()) && sql(`SELECT count(*) FROM surgery_entries WHERE surgery_id = '${op}'`) === '0', 'D2 another birthday: stop, nothing is written'); await shot(nurse, 'stop');
  await come('1949-03-04', 'Left eye'); await nurse.getByTestId('day-look').waitFor(); check(/left eye/i.test(await nurse.getByTestId('day-look').innerText()), 'D2 the patient names the other eye: read out first');
  await come('1949-03-04', 'Right eye'); await arrival.or(step(nurse, 'arrival').getByTestId('entry-arrival')).first().waitFor();
  const read = arrival.getByRole('button', { name: 'Read, save it' }); await read.or(nurse.getByTestId('day-said')).first().waitFor(); if (await read.count()) await read.click();
  await nurse.getByTestId('day-said').waitFor(); check(await step(nurse, 'arrival').getAttribute('data-state') === 'done' && /writes this/.test(await step(nurse, 'anesthesia').innerText()), 'D2 arrived; the anesthesia waits for a physician');

  // ---- D3
  await doc.goto(WEB + '/patients'); row = await entry(doc, 'surgery-day-row', who); await row.getByRole('button', { name: /^Write the anesthesia/ }).click(); const an = doc.getByTestId('anesthesia-form'); await an.waitFor(); await shot(doc, 'anesthesia');
  check(await doc.locator('button.primary:visible').count() === 1 && !await an.locator('.tray [aria-pressed=true]').count(), 'D3 one real button; the kind of anesthesia is not chosen in advance, the planned one is named');
  await pick(doc, 'anesthesia-form', 'Kind of anesthesia', 'Sedation'); await pick(doc, 'anesthesia-form', 'ASA class', '2'); await an.getByText('Plan and risks explained').click(); await an.getByRole('button', { name: 'Save the anesthesia' }).click();
  await an.getByRole('button', { name: 'Read, save it' }).or(doc.getByTestId('day-said')).first().waitFor(); if (await an.count()) await an.getByRole('button', { name: 'Read, save it' }).click(); await doc.getByTestId('timeout-form').waitFor();
  await nurse.goto(DAY); const out = nurse.getByTestId('timeout-form'); await out.waitFor(); check(await nurse.getByTestId('surgery-day-page').getAttribute('data-blind') === 'true', 'D3 at the time-out birthday and eye are typed blind once more');
  const compare = async (eye) => { await out.getByLabel('Birthday on the wristband').fill('1949-03-04'); await pick(nurse, 'timeout-form', 'The marked eye', eye); await out.getByLabel('Who is in the room').fill('surgeon, nurse'); await out.getByRole('button', { name: 'Compare with the plan' }).click(); };
  await compare('Left eye'); await nurse.getByTestId('day-stop').waitFor(); check(/not the eye this operation is planned for/.test(await nurse.getByTestId('day-stop').innerText()) && !/right eye/i.test(await nurse.getByTestId('day-stop').innerText()), 'D3 the other eye is marked: stop');
  await compare('Right eye'); const look = nurse.getByTestId('day-look'); await look.waitFor(); await shot(nurse, 'timeout'); check(/out loud/.test(await look.innerText()) && /penicillin/.test(await look.innerText()), 'D3 what is open is read out loud, the allergies among it');
  const why = look.getByLabel('Why does it go on all the same?'); if (await why.count()) { check(await out.getByRole('button', { name: 'Read, save it' }).isDisabled(), 'D3 beside a stop a reason is needed'); await why.fill('asked the surgeon'); }
  await out.getByRole('button', { name: 'Read, save it' }).click(); await nurse.getByTestId('moment-in_room').waitFor(); check(await step(nurse, 'timeout').getAttribute('data-state') === 'done', 'D3 the time-out is written down');

  // ---- D4
  await nurse.getByRole('button', { name: 'Give a medicine' }).click(); const drug = nurse.getByTestId('drug-form'); await drug.getByLabel('Medicine').fill('cefuroxime'); await drug.getByLabel('Dose').fill('1 mg'); await pick(nurse, 'drug-form', 'How it is given', 'Into the eye'); await drug.getByRole('button', { name: 'Compare and save' }).click();
  await nurse.getByTestId('day-look').waitFor(); check(/cefuroxime.*penicillin/s.test(await nurse.getByTestId('day-look').innerText()), 'D4 a medicine near an allergy is read first'); await drug.getByRole('button', { name: 'Read, save it' }).click(); await nurse.getByTestId('entry-drug').waitFor();
  await doc.goto(DAY); await doc.getByTestId('moment-in_room').waitFor();
  for (const [k, label] of [['in_room', 'In the room'], ['anesthesia_start', 'Anesthesia begun'], ['surgery_start', 'Operation begun']]) { await nurse.getByTestId(`moment-${k}`).getByRole('button', { name: label, exact: true }).click(); await nurse.getByTestId(`moment-${k}`).waitFor({ state: 'detached' }); }
  await doc.getByTestId('moment-in_room').getByRole('button', { name: 'In the room', exact: true }).click(); await doc.getByText(/Somebody has written or corrected this meanwhile/).waitFor(); await doc.getByTestId('moment-surgery_end').waitFor(); check(await doc.getByText(/Somebody has written or corrected this meanwhile/).count() === 1, 'D4 the page still says so after it was read again'); check(sql(`SELECT count(*) FROM surgery_entries WHERE surgery_id = '${op}' AND content->>'what' = 'in_room'`) === '1', 'D4 two people write the same thing: it stands once, and the second page shows it');
  for (const [k, label] of [['surgery_end', 'Operation ended'], ['out_of_room', 'Out of the room']]) { await nurse.getByTestId(`moment-${k}`).getByRole('button', { name: label, exact: true }).click(); await nurse.getByTestId(`moment-${k}`).waitFor({ state: 'detached' }); }
  await step(nurse, 'arrival').locator('.line').click(); await nurse.getByTestId('entry-arrival').getByRole('button', { name: /^Change/ }).click(); await nurse.getByRole('button', { name: 'Correct it' }).click(); await arrival.getByLabel('Who takes them home').fill('her daughter'); await arrival.getByLabel('What is corrected?').fill('the daughter came'); await arrival.getByRole('button', { name: 'Save the correction' }).click();
  await read.or(nurse.getByTestId('day-said')).first().waitFor(); if (await read.count()) await read.click(); await nurse.getByText(/^Corrected, taken back or of another day \(1\)$/).waitFor(); check(sql(`SELECT count(*) FROM surgery_entries WHERE surgery_id = '${op}' AND part = 'arrival'`) === '2', 'D4 a correction keeps the first words');

  // ---- D5
  await doc.goto(`${WEB}/surgery?id=${pid}&op=${op}`); await doc.getByTestId('center-line').waitFor(); await doc.getByRole('button', { name: 'Write the operative note' }).click(); const note = doc.getByTestId('note-form'); await note.waitFor(); check(/sedation/i.test(await note.getByLabel('Anesthesia').inputValue()), 'D5 the note knows the anesthesia that was given');
  await doc.goto(DAY); await doc.getByTestId('release-form').waitFor(); await doc.getByTestId('release-form').locator('button.primary').click(); await doc.getByTestId('release-form').getByRole('button', { name: 'Read, save it' }).or(doc.getByTestId('day-said')).first().waitFor(); if (await doc.getByTestId('release-form').getByRole('button', { name: 'Read, save it' }).count()) await doc.getByTestId('release-form').getByRole('button', { name: 'Read, save it' }).click();
  await nurse.goto(DAY); const home = nurse.getByTestId('home-form'); await home.waitFor(); await home.getByLabel(/^Goes home with/).fill('her daughter'); await shot(nurse, 'home'); await home.locator('button.primary').click(); await home.getByRole('button', { name: 'Read, save it' }).or(nurse.getByTestId('day-said')).first().waitFor(); if (await home.count()) await home.getByRole('button', { name: 'Read, save it' }).click();
  await step(nurse, 'home').filter({ hasText: 'her daughter' }).waitFor(); check(await step(nurse, 'home').getAttribute('data-state') === 'done', 'D5 gone home'); await shot(nurse, 'done');
  await nurse.goto(WEB + '/patients'); await nurse.locator('h1').waitFor(); await nurse.waitForLoadState('networkidle'); check(!await nurse.locator(`.li[data-patient="${pid}"]`).filter({ hasText: 'for surgery' }).count(), 'D5 and off the nurse’s list');
  await nurse.goto(DAY); await nurse.evaluate(() => { window.print = () => { window.printed = document.querySelector('[data-testid=day-paper]')?.innerText ?? ''; }; }); await nurse.getByRole('button', { name: 'Print the record' }).click(); await nurse.waitForFunction(() => window.printed); const paper = await nurse.evaluate(() => window.printed);
  check(/Ida Day/.test(paper) && /cefuroxime/.test(paper) && /penicillin/.test(paper) && /the daughter came/.test(paper), 'D5 the sheet of paper holds all of it, with who corrected what');
  check(!errs.length, 'no errors on the pages ' + errs.join(' | '));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
