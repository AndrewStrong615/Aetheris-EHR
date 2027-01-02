// The glasses shop in the public demo: a pair is ordered from a made-up signed prescription, its sheet printed, exchanged lenses are noticed by the server's own code, the patient is told and picks them up.
// Run like demo.js (the built demo served at E2E_BASE).
const { chromium } = require('playwright');
const B = process.env.E2E_BASE || 'http://localhost:8765/Aetheris-EHR', SHOTS = process.env.E2E_SHOTS || '/tmp/shots';
require('fs').mkdirSync(SHOTS, { recursive: true });
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
(async () => {
  const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()); }); page.setDefaultTimeout(45000);      // the first answer starts the server's code in the page
  await page.addInitScript(() => { window.printed = 0; window.print = () => { window.printed++; }; });
  const still = () => page.waitForTimeout(750);      // a press right after the list has moved is refused on purpose
  try {
    await page.goto(B + '/'); await page.fill('input[autocomplete=username]', 'frontdesk@demo.example'); await page.fill('input[type=password]', 'x'); await page.click('text=Continue');
    await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => /patients/.test(u.pathname));
    const row = page.getByTestId('glasses-row'); await row.nth(1).waitFor({ state: 'attached' }); /* folded behind what else is open for that patient */ check(await row.count() === 2 && /Tell the patient/.test((await row.allTextContents()).join()) && /They were expected on/.test((await row.allTextContents()).join()), 'the patient list names one ready pair and one that is late');
    await page.screenshot({ path: `${SHOTS}/demo_glasses_list.png`, fullPage: true });
    await page.getByTestId('glasses-foot').getByRole('link', { name: 'Glasses shop' }).click(); await page.getByTestId('pair').first().waitFor(); await page.screenshot({ path: `${SHOTS}/demo_glasses_shop.png`, fullPage: true });
    await page.getByRole('button', { name: 'Frames', exact: true }).click(); await page.getByTestId('frame').first().waitFor(); check(await page.getByTestId('frame').count() === 5, 'the frames on the shelf'); await page.screenshot({ path: `${SHOTS}/demo_glasses_frames.png`, fullPage: true });

    await page.goto(B + '/patient/?id=p1'); await page.getByRole('link', { name: 'Order glasses' }).click(); const form = page.getByTestId('glasses-form'); await form.waitFor();
    for (const b of ['Progressive', 'Polycarbonate', 'Anti-reflective']) await form.getByRole('button', { name: b, exact: true }).click();
    for (const [k, v] of [['Pupil distance right', '32'], ['Pupil distance left', '31.5'], ['Height right', '18'], ['Height left', '18']]) await form.getByLabel(k).fill(v);
    await form.getByTestId('find-frame').fill('slate'); await form.getByRole('button', { name: /Slate/ }).click(); await page.screenshot({ path: `${SHOTS}/demo_glasses_order.png`, fullPage: true });
    await form.getByRole('button', { name: 'Order and print for the lab' }).click(); await page.waitForFunction(() => window.printed === 1); check(/\+1\.25/.test(await page.getByTestId('lab-sheet').textContent()), 'ordered, and the sheet for the lab printed');
    const pair = page.getByTestId('pair').filter({ hasText: 'Ben' }), reads = async (r, l) => { await pair.getByLabel(/^Right lens reads/).fill(r); await pair.getByLabel(/^Left lens reads/).fill(l); await pair.getByRole('button', { name: 'Compare and save' }).click(); };
    await pair.waitFor(); await still(); await pair.getByRole('button', { name: /^They came/ }).click(); await reads('+1.00 -0.75 x 85 add 2.50', '+1.25 -0.50 x 95 add 2.50'); await pair.getByTestId('lenses-differ').getByText('exchanged').waitFor(); check(true, 'exchanged lenses are noticed');
    await reads('+1.25 -0.50 x 95 add 2.50', '+1.00 -0.75 x 85 add 2.50').catch(() => {}); await page.getByText('can be told').waitFor(); check(true, 'the right ones are here');
    // on a slow machine the list moves later than the message that ends a wait, and the page then rightly refuses the press: like a person, press once more
    const press = async (name, said) => { for (let i = 0; ; i++) { await still(); await pair.getByRole('button', { name }).click({ timeout: 5000 }).catch(() => {}); try { return await page.getByText(said).waitFor({ timeout: i < 5 ? 3000 : 45000 }); } catch (x) { if (i >= 5) throw x; } } };
    await press(/^Told them/, 'knows that the glasses are ready'); await press(/^Picked up/, 'picked up by'); check(true, 'told, and picked up');
    for (const [w, h] of [[820, 1180], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `nothing is wider than ${w} px`); await page.screenshot({ path: `${SHOTS}/demo_glasses_w${w}.png`, fullPage: true }); }
    check(!errs.length, 'no script errors ' + errs.join());
  } catch (x) { await page.screenshot({ path: `${SHOTS}/demo_glasses_FAILED.png`, fullPage: true }); throw x; }
  await browser.close();
})().catch((x) => { console.error(x); process.exit(1); });
