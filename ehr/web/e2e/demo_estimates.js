// Cost estimates and payment plans in the public demo: the estimate of a booking is worked out by the server's own code in the browser, printed and remembered; a balance that is paid in parts stands on the
// Balances page, and a payment that comes moves its next day on. Run like demo.js (the built demo served at E2E_BASE). The demo has no statements, so its account has no word for them.
const { chromium } = require('playwright');
const B = process.env.E2E_BASE || 'http://localhost:8765/Aetheris-EHR', SHOTS = process.env.E2E_SHOTS || '/tmp/shots';
require('fs').mkdirSync(SHOTS, { recursive: true });
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
(async () => {
  const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()); }); page.setDefaultTimeout(45000);      // the first answer starts the server's code in the page
  await page.addInitScript(() => { window.printed = 0; window.print = () => { window.printed++; }; });
  const money = async (l) => Number((await l.innerText()).replace(/[^\d.]/g, ''));
  try {
    await page.goto(B + '/'); await page.fill('input[autocomplete=username]', 'frontdesk@demo.example'); await page.fill('input[type=password]', 'x'); await page.click('text=Continue');
    await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => /patients/.test(u.pathname));
    await page.goto(B + '/balances/'); await page.getByTestId('plan-words').first().waitFor(); check(/\$55\.00 a month, next/.test(await page.getByTestId('plan-words').first().innerText()), 'a patient of the demo pays in parts');
    await page.screenshot({ path: `${SHOTS}/estimates_balances.png` });
    await page.locator('tr', { has: page.getByTestId('plan-words') }).locator('a').first().click(); const acc = page.getByTestId('account'); await acc.getByTestId('plan').waitFor();
    const next = async () => (await acc.getByTestId('plan-words').innerText()).match(/next (.+?)($|,)/)?.[1], was = await next();
    await acc.scrollIntoViewIfNeeded(); await page.screenshot({ path: `${SHOTS}/estimates_account.png` });
    await acc.getByRole('button', { name: 'Record payment' }).click(); const pay = page.getByTestId('payment-form'); await pay.getByLabel(/Amount/).fill('55'); await pay.getByLabel('How').selectOption('check'); await pay.getByRole('button', { name: 'Save' }).click();
    await acc.getByText('owes $55.00').waitFor(); check(was && await next() !== was, `a payment moves the plan on by itself: ${was}, then ${await next()}`);
    await acc.getByRole('button', { name: 'Change the plan' }).click(); const form = page.getByTestId('plan-form'); await form.getByRole('button', { name: /^2 ×/ }).click(); await form.getByTestId('plan-says').getByText(/2 payments/).waitFor();
    await page.screenshot({ path: `${SHOTS}/estimates_plan.png` });
    await form.getByRole('button', { name: 'Agree and print' }).click(); await page.waitForFunction(() => window.printed === 1); check(await acc.getByTestId('plan').count() === 1, 'the new plan takes the place of the old one');
    await acc.getByRole('link', { name: 'Cost estimate' }).click(); const sheet = page.locator('.preview [data-testid=estimate-paper]'); await sheet.waitFor();
    await page.getByLabel('Kind of visit').selectOption('injection'); await page.waitForSelector('.est[aria-busy=false]'); await page.getByLabel('Kind of visit').selectOption('follow-up'); await page.waitForSelector('.est[aria-busy=false]');
    const sum = sheet.locator('.sum th').last(), first = await money(sum); await page.getByLabel('Add a service').selectOption('92134'); await sheet.getByText('(92134)').waitFor(); check(await money(sum) > first, 'a scan added costs more');
    const ask = page.getByRole('button', { name: 'Ask the insurer' }); if (await ask.count()) { await ask.click(); await ask.waitFor({ state: 'detached' }); }
    await page.screenshot({ path: `${SHOTS}/estimates_page.png`, fullPage: true });
    await page.getByRole('button', { name: 'Print the estimate' }).click(); await page.waitForFunction(() => window.printed === 1); await page.getByText(/Last one:/).waitFor(); check(true, 'printed, and remembered');
    for (const [w, h] of [[820, 1180], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `nothing is wider than ${w} px`); await page.screenshot({ path: `${SHOTS}/estimates_w${w}.png`, fullPage: true }); }
    check(!errs.length, 'no script errors ' + errs.join());
  } catch (x) { await page.screenshot({ path: `${SHOTS}/estimates_FAILED.png`, fullPage: true }); throw x; }
  await browser.close();
})().catch((x) => { console.error(x); process.exit(1); });
