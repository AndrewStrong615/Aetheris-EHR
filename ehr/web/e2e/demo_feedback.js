// "How was your visit?" and notices in the public demo: the patient's page behind the link, a poor visit on the front desk's list, "worse" that says "call us now", the report, Settings, a notice. Nothing is sent anywhere.
// Run: node e2e/demo_feedback.js (the built workspace demo served at E2E_BASE)
const { chromium } = require('playwright');
const B = process.env.E2E_BASE || 'http://localhost:8766/Aetheris-EHR', SHOTS = process.env.E2E_SHOTS;
let fails = 0; const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) fails++; }, flat = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();
(async () => {
  const browser = await chromium.launch(), errs = [], ctx = await browser.newContext({ viewport: { width: 1366, height: 900 }, deviceScaleFactor: SHOTS ? 2 : 1 });
  const shot = (p, n) => SHOTS && p.screenshot({ path: `${SHOTS}/demo-${n}.png`, fullPage: true });
  const enter = async (role) => { const p = await ctx.newPage(); p.setDefaultTimeout(12000); p.on('pageerror', (e) => errs.push(e.message)); p.on('dialog', (d) => d.accept());
    await p.goto(B + '/'); await p.fill('input[autocomplete=username]', `${role}@demo.example`); await p.fill('input[type=password]', 'x'); await p.click('text=Continue'); await p.fill('input[autocomplete=one-time-code]', '123456'); await p.click('button:has-text("Sign in")'); await p.waitForURL(/patients/); return p; };
  let p = await enter('frontdesk'); const t = (id) => p.getByTestId(id);
  const db = () => p.evaluate(() => JSON.parse(Object.entries(localStorage).find(([, v]) => v.startsWith('{') && v.includes('"encounters"'))[1]));

  // ---- the front desk reads what is not plain praise
  const opal = p.locator('.li[data-patient]').filter({ hasText: 'Fauxley' }); await opal.first().waitFor(); ok(/I waited almost an hour/.test(flat(await opal.first().innerText())), 'a poor visit stands on the front desk\'s list in the patient\'s own words');
  ok(!await p.locator('.li[data-patient]').filter({ hasText: 'Pretendsson' }).count(), 'plain praise is not on the list');
  await opal.first().scrollIntoViewIfNeeded(); await shot(p, 'list'); await p.waitForTimeout(800); await opal.first().getByRole('button', { name: /is dealt with/ }).click(); await opal.first().waitFor({ state: 'detached' }); ok(true, '"Dealt with" takes it off');

  // ---- the patient's page, on a telephone
  const sela = (await db()).patients.find((x) => x.last_name === 'Mockwell').patient_id; await p.goto(`${B}/patient/?id=${sela}`); await t('patient-texts').locator('summary').click(); const at = await p.getByRole('link', { name: /Answer as the patient/ }).getAttribute('href');
  const phone = await ctx.newPage(); phone.on('pageerror', (e) => errs.push(e.message)); await phone.setViewportSize({ width: 390, height: 844 }); await phone.goto(new URL(at, p.url()).href); await phone.getByTestId('feedback-ask').waitFor(); const page = flat(await phone.locator('main').innerText());
  ok(!/Sela|Mockwell|Demo Provider/.test(page) && /How was your visit\?/.test(page) && /call/i.test(page), 'the page names nobody, and says whom to call');
  ok(await phone.locator('[aria-pressed=true]').count() === 0 && await phone.getByRole('button', { name: 'Send', exact: true }).isDisabled(), 'nothing is chosen in advance'); await shot(phone, 'phone');
  ok(await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'nothing hangs over the edge of a telephone');
  await phone.getByRole('button', { name: 'Good', exact: true }).click(); await phone.getByRole('button', { name: 'Send', exact: true }).click(); await phone.getByTestId('feedback-done').waitFor(); const good = flat(await phone.getByTestId('review').innerText());
  await shot(phone, 'phone-done'); ok(/No review site is connected yet/.test(good) && await phone.locator('.now').count() === 0, 'a good answer: thanks, and the way to a public review');
  await phone.reload(); await phone.getByTestId('feedback-done').waitFor(); ok(true, 'opened again, it has been answered'); await phone.getByRole('button', { name: 'Add something' }).click(); await phone.getByRole('button', { name: 'Yes', exact: true }).click();
  ok(/Please call us now/.test(flat(await phone.locator('main').innerText())), '"worse" says "call us now" even before it is sent'); await phone.fill('textarea', 'the left one is blurry since yesterday'); await phone.getByRole('button', { name: 'Send', exact: true }).click(); await phone.getByTestId('feedback-done').waitFor();
  await phone.locator('.now').waitFor(); ok(flat(await phone.getByTestId('review').innerText()) === good, 'and the invitation to a review is word for word the same'); await shot(phone, 'phone-urgent'); await phone.close();
  ok((await db()).tasks.some((x) => x.patient_id === sela && x.urgent && x.status === 'open' && /left one is blurry/.test(x.detail)), 'the front desk has an urgent task with the words');
  const gone = await ctx.newPage(); await gone.goto(`${B}/feedback/#nobodys-key`); await gone.getByTestId('feedback-lost').waitFor(); ok(/call the clinic/.test(flat(await gone.locator('main').innerText())), 'a link nobody was sent opens nothing'); await gone.close(); await p.close();

  // ---- an administrator: the report, Settings, a notice
  p = await enter('admin'); await p.goto(B + '/reports/'); await p.getByRole('link', { name: 'Open What patients say' }).click(); await t('spread').waitFor(); const rep = flat(await p.locator('main').innerText()); ok(/of 5 on average/.test(rep) && /I waited almost an hour/.test(rep) && /billed twice/.test(rep), 'the report holds the bad answers, too'); await shot(p, 'report');
  await p.goto(B + '/settings/#surveys'); const set = p.locator('#surveys'); await set.getByRole('button', { name: 'Off', exact: true }).first().waitFor(); await shot(p, 'settings');
  await p.goto(B + '/notices/'); await p.getByRole('button', { name: 'News of the clinic' }).click(); await p.getByRole('button', { name: 'Everybody', exact: true }).click(); await t('reach').getByText(/patients get it/).waitFor(); await p.locator('textarea').fill('New frames are here, come and see them on Monday');
  await p.getByLabel('No company pays the clinic for this message').check(); await shot(p, 'notice'); await p.locator('button.primary', { hasText: /^Send to \d+ patients$/ }).click(); await t('look').waitFor(); ok(/reads like an offer/.test(flat(await t('look').innerText())), 'an offer among the news is read once more before it goes'); await shot(p, 'notice-look');
  await p.locator('textarea').fill('We are closed on Monday, January 18'); await p.locator('button.primary', { hasText: /^Send to \d+ patients$/ }).click(); await t('notice-row').waitFor(); ok(/Sent to \d+ patients/.test(flat(await t('notice-row').innerText())), 'the notice goes out: ' + flat(await t('notice-row').innerText())); await shot(p, 'notices');
  await p.getByRole('button', { name: 'An offer' }).click(); await p.getByRole('button', { name: 'Everybody', exact: true }).click(); await t('reach').getByText('Nobody of this group can get it').waitFor(); ok(/has not signed for offers/.test(flat(await t('reach').innerText())), 'an offer goes to nobody who has not signed for offers');
  await p.goto(`${B}/patient/?id=${sela}`); await t('patient-texts').locator('summary').click(); ok(/We are closed on Monday, January 18\. Questions/.test(flat(await t('patient-texts').innerText())), 'it stands among the patient\'s texts');
  await p.getByLabel('Answer as the patient (test only)').fill('No'); await t('patient-texts').getByRole('button', { name: 'Send', exact: true }).click(); await p.getByText('This is on the patient list for a person to read.').waitFor(); ok(true, 'a "No" to a notice is for a person'); await p.getByRole('button', { name: 'They have signed for offers' }).click(); await t('offers').getByText(/signed for on/).waitFor(); await shot(p, 'patient');
  await p.goto(B + '/patients/'); await p.locator('.li[data-patient]').filter({ hasText: 'Mockwell' }).first().waitFor(); ok(/wrote: “No”/i.test(flat(await p.locator('.li[data-patient]').filter({ hasText: 'Mockwell' }).first().innerText())), 'and stands on the list');
  ok(!errs.length, 'no script errors ' + errs.join('; ')); await browser.close(); process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
