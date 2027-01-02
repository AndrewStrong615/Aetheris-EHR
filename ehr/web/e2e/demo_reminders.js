// Texts before a visit in the public demo: what the made-up patients answered, the reply a person has to read, a YES and a NO typed in the patient's place, switching it off. Nothing is sent anywhere.
// Run: node e2e/demo_reminders.js (the built workspace demo served at E2E_BASE)
const { chromium } = require('playwright');
const B = process.env.E2E_BASE || 'http://localhost:8766/Aetheris-EHR', SHOTS = process.env.E2E_SHOTS;
let fails = 0; const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) fails++; }, flat = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();
(async () => {
  const browser = await chromium.launch(), errs = [], ctx = await browser.newContext({ viewport: { width: 1366, height: 900 }, deviceScaleFactor: SHOTS ? 2 : 1 });
  const shot = (p, n) => SHOTS && p.screenshot({ path: `${SHOTS}/demo-${n}.png`, fullPage: true });
  const enter = async (role) => { const p = await ctx.newPage(); p.setDefaultTimeout(20000); p.on('pageerror', (e) => errs.push(e.message)); p.on('dialog', (d) => d.accept());
    await p.goto(B + '/'); await p.fill('input[autocomplete=username]', `${role}@demo.example`); await p.fill('input[type=password]', 'x'); await p.click('text=Continue'); await p.fill('input[autocomplete=one-time-code]', '123456'); await p.click('button:has-text("Sign in")'); await p.waitForURL((u) => !/\/Aetheris-EHR\/?$/.test(u.pathname)); return p; };
  let p = await enter('frontdesk'); await p.goto(B + '/patients/'); const t = (id) => p.getByTestId(id);
  const db = () => p.evaluate(() => JSON.parse(Object.entries(localStorage).find(([, v]) => v.startsWith('{') && v.includes('"encounters"'))[1]));
  const booked = async (last) => { const d = await db(), who = d.patients.find((x) => x.last_name === last); return { pid: who.patient_id, ...d.appointments.filter((a) => a.patient_id === who.patient_id).pop() }; };
  const until = async (f, m) => { for (let i = 0; i < 50; i++) { if (await f()) return ok(true, m); await p.waitForTimeout(200); } ok(false, m); };

  const petra = p.locator('.li[data-patient]').filter({ hasText: 'Imaginova' }); await petra.first().waitFor(); ok(/Can I come at 4 instead\?/.test(flat(await petra.first().innerText())), 'the reply nobody can answer by itself stands on the list in her own words');
  await shot(p, 'list'); ok(await petra.first().getByRole('button', { name: /Move the visit of Petra/ }).count() === 1, 'its next step is Move');
  const line = t('desk-done').locator('.fold1'); ok(/things were done for you today/.test(await line.innerText()), 'one line says what was done: ' + flat(await line.innerText())); await line.click(); await t('texts-done').waitFor();
  const said = flat(await t('texts-done').innerText()); ok(/Cancelled by text Madeupski, Kira/.test(said) && /Confirmed by text .*Notional/.test(said) && /no real message leaves/.test(said), 'who confirmed, who cancelled, and that nothing really goes out'); await shot(p, 'done');
  ok((await booked('Madeupski')).status === 'cancelled' && !!(await booked('Notional')).confirmed_at, 'the bookings say the same');
  await petra.first().getByRole('button', { name: /Move the visit of Petra/ }).click(); await p.locator('label.when input').first().waitFor(); await shot(p, 'move');
  const was = (await booked('Imaginova')).starts_at; await p.locator('label.when input').first().fill(await p.evaluate((s) => { const d = new Date(s); d.setHours(16, 0); return `${d.toLocaleDateString('en-CA')}T16:00`; }, was)); await p.locator('button.primary', { hasText: /^Move$/ }).click();
  await until(async () => (await booked('Imaginova')).starts_at !== was, 'the visit has moved'); await until(async () => (await db()).texts.every((x) => x.state !== 'open'), 'and the text is off the list');

  const D = await db(), some = D.appointments.filter((a) => a.status === 'scheduled' && !a.confirmed_at && D.texts.some((x) => x.step && x.appointment_id === a.appointment_id && x.told_at === a.starts_at)).map((a) => a.patient_id); ok(some.length >= 2, `${some.length} have not answered yet`);
  const answer = async (pid, words, want) => { await p.goto(`${B}/patient/?id=${pid}`); await t('patient-texts').waitFor(); await t('patient-texts').locator('summary').click(); await p.getByLabel('Answer as the patient (test only)').fill(words); await t('patient-texts').getByRole('button', { name: 'Send', exact: true }).click(); await t('patient-texts').getByText(want).waitFor(); };
  await answer(some[0], 'yes', 'The booking is confirmed.'); await shot(p, 'patient'); ok((await db()).appointments.some((a) => a.patient_id === some[0] && a.confirmed_at), 'YES confirms');
  await answer(some[1], 'No', /The booking is cancelled/); ok((await db()).appointments.some((a) => a.patient_id === some[1] && a.status === 'cancelled'), 'NO cancels');
  const ivy = (await booked('Notional')).pid; await answer(ivy, 'my eye feels odd, what now?', /for a person to read/); await answer(ivy, 'No', /for a person to read/); ok((await booked('Notional')).status === 'scheduled', 'a "No" behind our question about the eye cancels nothing');
  await p.goto(B + '/patients/'); await p.getByRole('button', { name: 'Week', exact: true }).click(); await t('week').waitFor(); const at = (await booked('Notional')).starts_at; await p.getByLabel('Day', { exact: true }).fill(new Date(at).toLocaleDateString('en-CA')); await p.locator('.wkb .yes').first().waitFor(); ok(true, 'the week marks who has confirmed'); await shot(p, 'week');
  await p.close(); p = await enter('admin'); await p.goto(B + '/settings/#reminders'); const set = p.locator('#reminders'); await set.waitFor(); if (!await set.getByRole('button', { name: 'Off', exact: true }).isVisible()) await set.locator('summary').click(); await shot(p, 'settings');
  await set.getByRole('button', { name: 'Off', exact: true }).click(); await until(async () => (await db()).texts_off === true, 'an administrator switches it off');
  ok(!errs.length, 'no script errors ' + errs.join('; ')); await browser.close(); process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
