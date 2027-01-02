// Booking a visit at home in the public demo: Omar books an eye exam, moves it and cancels it; Eve says that something is worse and gets "call us now" instead of a time; the front desk sees what happened.
// Run like demo.js (the built demo served at E2E_BASE).
const { chromium } = require('playwright');
const B = process.env.E2E_BASE || 'http://localhost:8765/Aetheris-EHR', SHOTS = process.env.E2E_SHOTS || '/tmp/shots';
require('fs').mkdirSync(SHOTS, { recursive: true });
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
(async () => {
  const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 })).newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.setDefaultTimeout(45000);      // the first answer starts the server's code in the page
  const shot = (n) => page.screenshot({ path: `${SHOTS}/demo_online_${n}.png`, fullPage: true }), button = (name) => page.getByRole('button', { name, exact: true }), view = (v) => page.getByTestId(v).waitFor(), visits = page.getByTestId('p-visits');
  const narrow = async (w) => check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'nothing is wider than the telephone: ' + w);
  try {
    await page.goto(B + '/portal/?as=p9'); await view('portal-home'); await page.getByText('Hello, Omar').waitFor(); await button('Book a visit').click(); await view('b-worse'); await button('No').click(); await view('b-what'); await shot('1_what'); await narrow('what for');
    await page.getByRole('button', { name: /An eye exam/ }).click(); await view('b-times'); await shot('2_times'); await narrow('the times'); await page.locator('.slots button:visible').first().click(); await view('b-sure'); await shot('3_sure'); await button('Book it').click(); await page.getByText(/^Your visit is booked:/).waitFor(); await shot('4_booked'); await narrow('booked');
    const was = await visits.innerText(); await page.getByRole('button', { name: /^Change or cancel/ }).click(); await button('Choose another time').click(); await button('No').click(); await view('b-times'); await page.locator('details[name=day] summary').nth(1).click(); await page.locator('.slots button:visible').first().click(); await button('Move my visit').click(); await page.getByText(/^Your visit is now on/).waitFor(); check(await visits.innerText() !== was, 'moved to another day');
    await page.getByRole('button', { name: /^Change or cancel/ }).click(); await button('Cancel this visit').click(); await button('Yes, cancel it').click(); await page.getByText('Your visit is cancelled.').waitFor(); check(/No visit is booked/.test(await visits.innerText()), 'cancelled');
    await page.goto(B + '/portal/?as=p4'); await page.getByText('Hello, Eve').waitFor(); await page.getByRole('button', { name: /^Change or cancel/ }).click(); await button('Choose another time').click(); await button('Yes').click(); await view('b-call'); await page.getByText(/Please call us now/).waitFor(); await shot('5_call'); await button('Back').click(); await view('portal-home'); check(await page.getByRole('button', { name: /^Book|^Change or cancel/ }).count() === 0, 'something is worse: no booking, she is told to call');
    await page.setViewportSize({ width: 1366, height: 900 }); await page.goto(B + '/'); await page.fill('input[autocomplete=username]', 'frontdesk@demo.example'); await page.fill('input[type=password]', 'x'); await page.click('text=Continue'); await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !/Aetheris-EHR\/?$/.test(u.pathname));
    await page.goto(B + '/patients/'); await page.getByText(/Call the patient now: written in a message/).first().waitFor(); const line = page.getByTestId('desk-done'); await line.getByRole('button').first().click(); await page.getByTestId('online-done').waitFor(); await page.getByTestId('online-done').scrollIntoViewIfNeeded(); await shot('6_front_desk'); check(/cancelled/.test(await page.getByTestId('online-done').innerText()), 'the front desk sees what Omar did, and that Eve must be called');
    check(!errs.length, 'no script errors ' + errs.join());
  } catch (x) { await shot('FAILED').catch(() => {}); throw x; }
  await browser.close();
})().catch((x) => { console.error(x); process.exit(1); });
