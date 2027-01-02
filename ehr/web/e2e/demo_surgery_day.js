// The day of surgery in the public demo (app/surgery/day, backend/app/surgery_day.py): Selma has just come in; anesthesia, a wrong eye and the right one at the time-out, a medicine she is allergic to, Hugo's note, home.
// Run: node e2e/demo_surgery_day.js (the built workspace demo served at E2E_BASE)
const { chromium } = require('playwright');
const fs = require('fs');
const B = process.env.E2E_BASE || 'http://localhost:8766/Aetheris-EHR', SHOTS = process.env.E2E_SHOTS || '/tmp/shots_surgery_day';
fs.mkdirSync(SHOTS, { recursive: true });
let fails = 0; const errs = [];
const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) fails++; };
(async () => {
  const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: Number(process.env.WIDTH || 1366), height: 900 }, deviceScaleFactor: Number(process.env.DSF || 1) })).newPage(); page.setDefaultTimeout(20000);
  page.on('pageerror', (e) => errs.push('pageerror ' + e.message)); page.on('dialog', (d) => d.accept());
  await page.goto(B + '/'); await page.fill('input[autocomplete=username]', 'provider@demo.example'); await page.fill('input[type=password]', 'x'); await page.click('text=Continue');
  await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !/\/Aetheris-EHR\/?$/.test(u.pathname));
  const shot = (n) => page.screenshot({ path: `${SHOTS}/${n}.png`, fullPage: true });
  const at = (id) => page.getByTestId(id), pick = (form, tray, name) => at(form).getByRole('group', { name: tray, exact: true }).getByRole('button', { name, exact: true }).click();

  // ---- the patient list leads there ----
  await page.goto(B + '/patients/'); const row = page.getByTestId('surgery-day-row').filter({ hasText: 'Selma' }).or(page.locator('.li', { hasText: 'Fableworth' })).first(); await row.waitFor(); await shot('list');
  const ids = await page.evaluate(() => { const d = JSON.parse(Object.entries(localStorage).find(([, v]) => v.startsWith('{') && v.includes('"patients"'))[1]); return Object.fromEntries(['Selma', 'Hugo'].map((f) => { const p = d.patients.find((x) => x.first_name === f && x.patient_id.startsWith('p')).patient_id; return [f, { p, op: d.surgeries.find((s) => s.patient_id === p).surgery_id }]; })); });
  const go = async (who, path = 'surgery/day') => { await page.goto(`${B}/${path}/?id=${ids[who].p}&op=${ids[who].op}`); };

  // ---- Selma: anesthesia, then the time-out ----
  await go('Selma'); await at('anesthesia-form').waitFor(); await at('watch').waitFor(); await shot('selma-anesthesia');
  ok(/penicillin/.test(await at('known').innerText()), 'the allergies stand on top'); ok(await page.locator('button.primary:visible').count() === 1, 'one real button');
  await pick('anesthesia-form', 'Kind of anesthesia', 'Sedation'); await pick('anesthesia-form', 'ASA class', '2'); await at('anesthesia-form').getByRole('button', { name: 'Save the anesthesia' }).click();
  await at('day-look').waitFor(); await shot('selma-food'); await at('anesthesia-form').getByRole('button', { name: 'Read, save it' }).click();
  await at('timeout-form').waitFor(); ok(!/born|left eye/i.test(await at('whose').innerText()), 'the birthday and the eye are not shown while they are typed'); await shot('selma-timeout');
  const timeout = async (eye) => { await at('timeout-form').getByLabel('Birthday on the wristband').fill('1951-08-09'); await pick('timeout-form', 'The marked eye', eye); await at('timeout-form').getByLabel('Who is in the room').fill('surgeon, nurse'); await at('timeout-form').getByRole('button', { name: /Compare with the plan|Read, save it/ }).click(); };
  await timeout('Right eye'); await at('day-stop').waitFor(); ok(/STOP/.test(await at('day-stop').innerText()), 'the other eye: stop, nothing is written'); await shot('selma-stop');
  await timeout('Left eye'); await at('day-look').waitFor(); await shot('selma-look'); ok(/mark|lens/i.test(await at('day-look').innerText()), 'what is still open is read out loud');
  const why = at('day-look').getByLabel('Why does it go on all the same?'); if (await why.count()) await why.fill('marked and compared just now'); await at('timeout-form').getByRole('button', { name: 'Read, save it' }).click();
  await at('moment-in_room').waitFor(); await shot('selma-room');
  // ---- a medicine she is allergic to ----
  await page.getByRole('button', { name: 'Give a medicine' }).click(); const drug = at('drug-form'); await drug.getByLabel('Medicine').fill('amoxicillin'); await drug.getByLabel('Dose').fill('500 mg'); await pick('drug-form', 'How it is given', 'By mouth'); await drug.getByRole('button', { name: 'Compare and save' }).click();
  await at('day-look').waitFor(); ok(/penicillin/.test(await at('day-look').innerText()), 'a medicine against an allergy is read before it is written'); await shot('selma-drug');

  // ---- Hugo: operated on, his note is next ----
  await go('Hugo'); await at('surgery-day-page').waitFor(); await shot('hugo');
  ok(await at('step-timeout').getAttribute('data-state') === 'done' && await at('step-home').getAttribute('data-state') !== 'done', 'Hugo is out of the room and still here');
  await go('Hugo', 'surgery'); await at('center-line').waitFor(); await page.getByRole('button', { name: 'Write the operative note' }).click(); await at('note-form').waitFor(); await shot('hugo-note');
  ok(!errs.length, 'no errors on the page ' + errs.join(' | '));
  await browser.close(); process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
