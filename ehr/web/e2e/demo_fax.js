// Papers from outside in the public demo (lib/demo_papers.ts): a referral of somebody new becomes a chart and a visit to book, a report closes the doctor's referral and is read by the doctor,
// a paper with another birthday is filed by nobody in a hurry, an advertisement is put aside and comes back.
// Run: node e2e/demo_fax.js (the built workspace demo served at E2E_BASE)
const { chromium } = require('playwright');
const { entry } = require('./visit');
const B = process.env.E2E_BASE || 'http://localhost:8766/Aetheris-EHR', SHOTS = process.env.E2E_SHOTS;
let fails = 0; const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) fails++; }, flat = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();
(async () => {
  const browser = await chromium.launch(), errs = [], ctx = await browser.newContext({ viewport: { width: 1366, height: 1000 }, deviceScaleFactor: SHOTS ? 2 : 1 });
  const open = async (role) => { const p = await ctx.newPage(); p.setDefaultTimeout(30000); p.on('pageerror', (e) => errs.push(e.message));
    await p.goto(B + '/'); await p.fill('input[autocomplete=username]', `${role}@demo.example`); await p.fill('input[type=password]', 'x'); await p.click('text=Continue'); await p.fill('input[autocomplete=one-time-code]', '123456'); await p.keyboard.press('Enter');
    await p.getByTestId('patient-list').waitFor(); return p; };
  const shot = async (p, n) => { if (SHOTS) { await p.waitForTimeout(500); await p.screenshot({ path: `${SHOTS}/demo_fax_${n}.png` }); } };
  const f = await open('frontdesk'), card = f.getByTestId('paper'), look = async (who) => { const at = await entry(f, 'paper-row', who); await at.getByText('Look', { exact: true }).click(); await card.waitFor(); await card.locator('img').first().waitFor(); await f.waitForFunction(() => !/Loading/.test(document.querySelector('[data-testid=paper]')?.innerText ?? ''));  return at; };

  await look('Ruth Fakenham'); ok(await card.locator('img').count() === 2 && await card.getByTestId('paper-kind').inputValue() === 'referral', 'the referral: both pages to read, its kind is filled in');
  ok(/cataract evaluation, glare when driving at night from Dr\. Ellen Sampleworth/.test(flat(await card.innerText())) && /Nobody here has this name and birthday/.test(await card.innerText()), 'what for, from whom, and that she is new'); await shot(f, 'referral');
  await card.getByTestId('register').click(); await card.waitFor({ state: 'detached' }); await f.getByText(/Fakenham/).first().waitFor();
  const booking = f.getByTestId('book-time').or(f.locator('input[type=date]')).first(); await booking.waitFor(); ok(true, 'one press: her chart is made, the paper is on it, and the booking form of the referral is open'); await shot(f, 'book');
  ok(await f.evaluate(() => { const d = JSON.parse(Object.entries(localStorage).find(([, v]) => v.startsWith('{') && v.includes('"papers"'))[1]), p = d.patients.filter((x) => x.last_name === 'Fakenham'); return p.length === 1 && p[0].referring_name === 'Dr. Ellen Sampleworth' && d.scans.some((s) => s.patient_id === p[0].patient_id && s.sheets.length === 2) && d.recalls.some((r) => r.patient_id === p[0].patient_id && /cataract/.test(r.reason)); }), 'chart, paper, referring doctor and the visit to book');
  await f.reload(); await f.getByTestId('patient-list').waitFor();

  await look('Nora Examplewood'); ok(await card.getByTestId('paper-file').count() === 0, 'another birthday: nobody is chosen');
  await card.getByRole('button', { name: /Examplewood, Nora/ }).click(); await card.getByTestId('paper-differs').waitFor(); ok(/02\/10\/1985/.test(await card.getByTestId('paper-differs').innerText()) && await card.getByTestId('paper-file').isDisabled(), 'chosen by hand: what does not fit is said, and the button waits for a tick'); await shot(f, 'doubt');
  await f.reload(); await f.getByTestId('patient-list').waitFor();

  await look('No patient’s name'); await card.getByTestId('paper-aside').click(); await card.waitFor({ state: 'detached' }); await f.getByTestId('papers-aside').waitFor(); ok(/Papers put aside: 1/.test(await f.getByTestId('papers-aside').innerText()), 'an advertisement is put aside and kept');
  await f.getByRole('button', { name: 'Undo', exact: true }).click(); await f.getByTestId('papers-aside').waitFor({ state: 'detached' }); await (await entry(f, 'paper-row', 'No patient’s name')).waitFor(); ok(true, 'and comes back');

  await look('Testova'); await card.getByTestId('paper-answers').waitFor(); ok(await card.getByTestId('paper-file').isDisabled(), 'the report: is it the answer to the referral? Nobody answers that in advance');
  await card.getByTestId('paper-answers').getByText(/Refer to rheumatology/).click(); await shot(f, 'report'); await card.getByTestId('paper-file').click(); await card.waitFor({ state: 'detached' }); await f.getByText(/which is closed now/).waitFor(); ok(true, 'the referral is closed by its report');

  const d = await open('provider'), row = d.locator('.qlist.one .li').filter({ hasText: 'Testova' }).first(); await row.waitFor();
  const study = await d.evaluate(() => { const x = JSON.parse(Object.entries(localStorage).find(([, v]) => v.startsWith('{') && v.includes('"papers"'))[1]); return x.scans.find((s) => s.sheets && s.patient_id === 'p4').study_id; });
  ok(/read/i.test(await row.innerText()), 'the doctor has it to read, on her row: ' + flat(await row.innerText()).slice(0, 160)); await shot(d, 'doctor');
  await d.goto(`${B}/imaging/?id=${study}`); const pic = d.locator('img[src^="data:image/svg"]').first(); await pic.waitFor(); ok(await pic.evaluate((e) => e.complete && e.naturalWidth > 0), 'and reads the page itself'); await shot(d, 'read');
  ok(!errs.length, 'no script errors ' + errs.join('; ')); await browser.close(); process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
