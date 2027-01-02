// The special exams in the public demo (components/encounter/SpecialExam.tsx): a child with crossed eyes dictated, a drooping lid typed by the technician, the numbers before laser vision correction;
// one press files the dictated lines, the picture follows the words, an ordinary visit shows nothing of it. Run: node e2e/demo_special.js (the built workspace demo served at E2E_BASE)
const { chromium } = require('playwright');
const fs = require('fs');
const { visitScreen } = require('./visit');
const B = process.env.E2E_BASE || 'http://localhost:8766/Aetheris-EHR', SHOTS = process.env.E2E_SHOTS || '/tmp/shots_special';
fs.mkdirSync(SHOTS, { recursive: true });
let fails = 0; const errs = [];
const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) fails++; };
(async () => {
  const browser = await chromium.launch();
  async function open(role, size = { width: 1366, height: 900 }) {
    const page = await (await browser.newContext({ viewport: size, deviceScaleFactor: Number(process.env.DSF || 1) })).newPage(); page.setDefaultTimeout(15000);
    page.on('pageerror', (e) => errs.push('pageerror ' + e.message)); page.on('dialog', (d) => d.accept());
    await page.goto(B + '/'); await page.fill('input[autocomplete=username]', role + '@demo.example'); await page.fill('input[type=password]', 'x'); await page.click('text=Continue');
    await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !/\/Aetheris-EHR\/?$/.test(u.pathname)); await page.waitForLoadState('networkidle', { timeout: 30000 });
    return page;
  }
  const visitOf = (page, first) => page.evaluate((f) => { const d = JSON.parse(Object.entries(localStorage).find(([, v]) => v.startsWith('{') && v.includes('"patients"'))[1]), p = d.patients.find((x) => x.first_name === f); return { pid: p.patient_id, eid: d.encounters.find((e) => e.patient_id === p.patient_id && ['queued', 'in-progress'].includes(e.status))?.encounter_id }; }, first);
  const shot = (page, n, full = true) => page.screenshot({ path: `${SHOTS}/${n}.png`, fullPage: full });
  const special = (page) => page.getByTestId('special-exam');
  const cells = (at) => at.locator('[data-place]').evaluateAll((x) => Object.fromEntries(x.filter((e) => e.querySelector('b')).map((e) => [e.dataset.place, e.querySelector('b').textContent])));
  const row = (at, k) => at.locator(`[data-row=${k}] td`).evaluateAll((x) => x.map((e) => e.querySelector('b').textContent));
  const page = await open('provider');
  const go = async (first) => { const { eid } = await visitOf(page, first); await page.goto(`${B}/visit/?id=${eid}`);  await visitScreen(page); await page.getByTestId('strip').waitFor(); };
  const note = async (name) => { await page.getByTestId('ready-dictations').click(); await page.getByRole('menuitem', { name }).click(); await page.click('button:has-text("Make the note")'); await page.getByTestId('file-lines').first().waitFor({ state: 'attached', timeout: 40000 }); };
  const add = () => page.getByTestId('file-lines').filter({ hasText: 'in the note' }).click();

  // ---- an ordinary visit: nothing ----
  await go('Omar'); ok(!await special(page).count() && !await page.getByTestId('last-special').count(), 'an ordinary visit shows nothing of it');

  // ---- a child, dictated ----
  await go('Milo');
  ok(/Special measurements of/.test(await page.getByTestId('last-special').innerText()), 'the last measurements stand ready, closed'); await page.getByTestId('last-special').locator('summary').click();
  ok((await cells(special(page))).D === 'ET 14', 'the newest earlier visit'); await shot(page, 'child-before'); await page.getByTestId('last-special').locator('summary').click();
  await note('Crossed eyes of a child'); await shot(page, 'child-question');
  await add();
  const now = page.locator('[data-testid=special-exam]').last(); await now.locator('[data-place=right] b').waitFor();
  const c = await cells(now);
  ok(JSON.stringify(c) === JSON.stringify({ up: 'ET 4', right: 'ET 8', D: 'ET 8', left: 'ET 8', down: 'ET 14', N: 'ET 10' }), 'every direction at its place: ' + JSON.stringify(c));
  ok(/last ET 14/.test(await now.locator('[data-place=D]').innerText()), 'the last number with its day beside it'); await now.scrollIntoViewIfNeeded(); await shot(page, 'child');

  // ---- a lid, typed by the technician ----
  await go('Greta'); const lid = special(page).first();
  ok((await row(lid, 'mrd1')).join() === '1,4' && await lid.locator('svg').count() === 2, 'the typed lid numbers and both lids drawn'); await shot(page, 'lid');

  // ---- before laser vision correction ----
  await go('Theo'); ok((await row(special(page).first(), 'kmax')).join() === '47.1,50.6', 'the cornea from the technician');
  await note('Before laser vision correction'); await add(); await page.locator('.bedrow').first().waitFor();
  const beds = await page.locator('.bedrow p').allInnerTexts();
  ok(/522 − 110 − 75 = 337 µm/.test(beds[0]) && /482 − 110 − 85 = 287 µm/.test(beds[1]) && /40% or more/.test(beds[1]) && !/or more|Below/.test(beds[0]), 'the sum per eye: ' + beds.join(' | ')); await page.locator('.bedrow').first().scrollIntoViewIfNeeded(); await shot(page, 'laser');

  // ---- the technician's slip ----
  const tech = await open('technician'); const go2 = async (first) => { const { eid } = await visitOf(tech, first); await tech.goto(`${B}/intake/?id=${eid}`); await tech.getByTestId('glasses').waitFor(); };
  await go2('Ben').catch(() => {}); ok(!await tech.locator('[data-testid^=special-]').count(), 'no box for it on an ordinary slip');
  await go2('Milo'); await tech.getByRole('button', { name: 'Write: eye alignment' }).click(); const part = tech.getByTestId('special-align');
  await part.getByRole('button', { name: 'With glasses' }).click(); await part.getByLabel('Distance').fill('et 9'); await part.getByLabel('Near').fill('12'); await part.getByLabel('Right gaze').fill('9'); await part.getByLabel('Depth vision (stereo)').fill('400'); await shot(tech, 'slip');
  ok(await part.getByLabel('Distance').inputValue() === 'ET 9' && await part.getByLabel('Near').inputValue() === 'ET 12', 'the deviation is written once');
  await tech.getByRole('button', { name: /^Save/ }).first().click(); await tech.getByText(/Saved/).first().waitFor(); await tech.reload(); await tech.getByTestId('special-exam').waitFor();
  const t = await cells(special(tech).first()); ok(t.D === 'ET 9' && t.N === 'ET 12' && t.right === 'ET 9', 'saved and read back: ' + JSON.stringify(t)); await shot(tech, 'slip-saved');
  const phone = await open('provider', { width: 390, height: 844 }); const m = await visitOf(phone, 'Greta'); await phone.goto(`${B}/patient/?id=${m.pid}`); await special(phone).first().waitFor(); await shot(phone, 'chart-phone');
  ok(await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'the chart fits a phone');
  ok(!errs.length, 'no errors: ' + errs.slice(0, 3).join(' | ')); await browser.close(); console.log(fails ? `${fails} failed` : 'all passed'); process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(String(e).slice(0, 900), errs.slice(0, 4)); process.exit(1); });
