// The patient's own page in the public demo: somebody who knows a number signs in with the code that stands on the screen, sees a released scan and the page of the last visit, and answers the check-in questions at home;
// the front desk checks them in and the technician has the answers; the doctor releases a scan for somebody else. Run like demo.js (the built demo served at E2E_BASE).
const { chromium } = require('playwright');
const B = process.env.E2E_BASE || 'http://localhost:8765/Aetheris-EHR', SHOTS = process.env.E2E_SHOTS || '/tmp/shots';
require('fs').mkdirSync(SHOTS, { recursive: true });
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
(async () => {
  const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 })).newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()); }); page.setDefaultTimeout(45000);      // the first answer starts the server's code in the page
  const shot = (n, fullPage = true) => page.screenshot({ path: `${SHOTS}/portal_${n}.png`, fullPage }), button = (name) => page.getByRole('button', { name, exact: true }), view = (v) => page.getByTestId('portal-' + v).waitFor();
  const narrow = async (w) => check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'nothing is wider than the telephone: ' + w);
  const staff = async (role) => { await page.goto(B + '/'); await page.evaluate(() => sessionStorage.clear()); await page.goto(B + '/'); await page.fill('input[autocomplete=username]', role + '@demo.example'); await page.fill('input[type=password]', 'x'); await page.click('text=Continue'); await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => /patients/.test(u.pathname)); };
  try {
    await page.goto(B + '/portal/'); await view('who'); await shot('1_sign_in', false); await narrow('sign in');
    await page.getByLabel('Your phone number or e-mail address').fill('(214) 555-0101'); await page.fill('#p-m', '11'); await page.keyboard.type('021949'); await button('Send me a code').click(); await view('code'); await shot('2_code', false);
    await page.getByLabel('The 6 digits').fill('000000'); await button('Sign in').click(); await page.getByText('That code is not right').waitFor(); check(true, 'a wrong code opens nothing');
    await page.getByLabel('The 6 digits').fill('123456'); await button('Sign in').click(); await view('home'); await page.getByText('Hello, Ben').waitFor(); await shot('3_home'); await narrow('home');
    const res = page.getByTestId('p-results').locator('details').first(); await res.locator('summary').click(); const img = res.locator('img'); await img.scrollIntoViewIfNeeded(); await page.waitForFunction((i) => i.complete && i.naturalWidth > 0, await img.elementHandle()); await shot('4_result');
    await page.getByTestId('p-pages').getByRole('button').first().click(); await view('page'); await page.getByTestId('summary').waitFor(); await shot('5_page'); await narrow('the page of a visit'); await button('Back').click(); await view('home');
    await button('Answer the questions').click(); await view('ask'); /* a double tap never skips a page */ const next = async () => { await page.waitForTimeout(600); await page.locator('.tablet footer button.primary').click(); }, step = (s) => page.locator(`[data-step=${s}]`).waitFor();
    await step('contact'); await shot('6_questions', false); await narrow('the questions'); await next(); await step('medicines'); await shot('7_medicines');
    for (let i = 0; i < 12 && !(await page.locator('[data-step=end]').count()); i++) { const was = await page.locator('[data-step]').getAttribute('data-step'); if (was === 'allergies') { const none = page.getByRole('button', { name: /no allerg/i }); if (await none.count()) await none.first().click(); } await next(); await page.waitForFunction((w) => document.querySelector('[data-step]')?.getAttribute('data-step') !== w, was); }
    await shot('8_end', false); await next(); await view('home'); await page.getByText('Thank you, your answers are with us').waitFor(); check(true, 'the answers are sent'); await shot('9_thanks', false);
    await button('Sign out').click(); await view('who'); await page.reload(); await view('who'); check(true, 'signed out, a reload brings nothing back');

    await page.setViewportSize({ width: 1366, height: 900 });
    await staff('frontdesk'); await page.goto(B + '/patient/?id=p1'); const box = page.getByTestId('portal-box'); await box.getByText(/answered at home/).waitFor(); await box.scrollIntoViewIfNeeded(); await shot('10_front_desk', false);
    check(await box.getByRole('button', { name: /Release/ }).count() === 0, 'the front desk cannot release a scan');
    await staff('provider'); await page.goto(B + '/patient/?id=p9'); await box.getByRole('button', { name: 'Release results' }).click(); const form = page.getByTestId('release-form'); check(await form.getByRole('checkbox', { checked: true }).count() === 0 && await form.locator('.primary').isDisabled(), 'nothing is chosen in advance');
    await form.getByRole('checkbox').first().check(); await form.getByLabel(/few words/).fill('Less fluid than before. We go on with the injections.'); await form.scrollIntoViewIfNeeded(); await shot('11_release', false);
    await form.getByRole('button', { name: 'Release 1 result' }).click(); await page.getByTestId('released').waitFor(); await box.scrollIntoViewIfNeeded(); await shot('12_released', false);
    await box.getByRole('link', { name: 'Open as the patient' }).click(); await view('home'); await page.getByText('Hello, Omar').waitFor(); check(await page.getByTestId('p-results').locator('details').count() === 1 && !(await page.textContent('main')).includes('Ben'), 'Omar sees the one scan that was released, and nothing of Ben');
    check(!errs.length, 'no script errors ' + errs.join());
  } catch (x) { await shot('FAILED').catch(() => {}); throw x; }
  await browser.close();
})().catch((x) => { console.error(x); process.exit(1); });
