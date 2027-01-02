// Medicare's quality scores in the public demo (app/reports/quality, lib/demo_quality.ts): reached from Reports; every percentage is its "x of y", every group opens as many rows as its button says;
// both years; nothing wider than the page. Run like demo.js (the built demo served at E2E_BASE).
const { chromium } = require('playwright');
const B = process.env.E2E_BASE || 'http://localhost:8765/Aetheris-EHR', SHOTS = process.env.E2E_SHOTS || '/tmp/shots';
require('fs').mkdirSync(SHOTS, { recursive: true });
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const IDS = ['012', '141', '117', '019', '191', '389', '130', '374'], num = (s) => Number(s.replace(/,/g, ''));
(async () => {
  const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()); });
  try {
    await page.goto(B + '/'); await page.fill('input[autocomplete=username]', 'admin@demo.example'); await page.fill('input[type=password]', 'x'); await page.click('text=Continue');
    await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => /patients/.test(u.pathname));
    await page.goto(B + '/reports/'); await page.click('[data-testid=owner-quality] a'); await page.waitForSelector('[data-testid=measure-374]');
    check(await page.locator('[data-testid^=measure-]').count() === 8 && /Nothing is sent to Medicare/.test(await page.innerText('.ph')) && /made up for this page alone/.test(await page.innerText('.qnotes')), 'eight measures, and the page says that nothing is sent and that the patients are made up');
    await page.screenshot({ path: `${SHOTS}/quality.png`, fullPage: true });
    for (const id of IDS) {
      const row = page.locator(`[data-testid=measure-${id}]`), m = (await row.locator('.w').innerText()).match(/^([\d,]+) of ([\d,]+) /);
      check(m && await row.locator('.big').innerText() === `${Math.floor((100 * num(m[1])) / num(m[2]))}%`, `${id}: ${m?.[0]}is the percentage`);
      await row.locator('.big').click(); const tray = row.locator('.tray button'); await tray.first().waitFor();
      const said = {};
      for (let k = 0; k < await tray.count(); k++) {
        await tray.nth(k).click(); await row.locator('.whos[aria-busy=false] li').first().waitFor();
        const t = (await tray.nth(k).innerText()).match(/^(.*?)\s*([\d,]+)$/s); said[t[1].trim()] = num(t[2]);
        check(await row.locator('.whos li').count() === Math.min(200, num(t[2])) && await tray.nth(k).getAttribute('aria-pressed') === 'true', `${id}: ${t[1].trim()} opens ${t[2]}`);
      }
      check(said.Done === num(m[1]) && (said.Done + (said['Not done'] ?? 0) + (said['Please look'] ?? 0)) === num(m[2]), `${id}: done, not done and "please look" make up the whole`);
      await tray.first().click(); if (id === '191') await page.screenshot({ path: `${SHOTS}/quality_open.png` });
      await row.locator('button.arrow').click();
    }
    await page.locator('.ph .tray button').nth(1).click(); await page.waitForSelector('.ph .sub:has-text("so far")'); check(await page.locator('[data-testid^=measure-]').count() === 8, 'the running year, so far');
    await page.screenshot({ path: `${SHOTS}/quality_running.png`, fullPage: true });
    await page.locator('.ph .tray button').nth(0).click(); await page.waitForSelector('.ph .sub:not(:has-text("so far"))'); await page.click('[data-testid="measure-191"] .big'); await page.waitForSelector('.whos[aria-busy=false] li');
    for (const [w, h] of [[820, 1180], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `nothing is wider than ${w} px`); await page.screenshot({ path: `${SHOTS}/quality_${w}.png` }); }
    check(!errs.length, 'no errors on the page ' + errs.join(' | '));
  } catch (e) { await page.screenshot({ path: `${SHOTS}/quality_fail.png`, fullPage: true }); throw e; }
  await browser.close();
})().catch((e) => { console.error(e.message); process.exit(1); });
