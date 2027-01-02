// The owner's numbers in the public demo (app/reports, lib/demo_reports.ts): every number of the page against its parts, and every part against the patients behind it; months by mouse and by arrow
// keys; nothing wider than the page. Run like demo.js (the built demo served at E2E_BASE).
const { chromium } = require('playwright');
const B = process.env.E2E_BASE || 'http://localhost:8765/Aetheris-EHR', SHOTS = process.env.E2E_SHOTS || '/tmp/shots';
require('fs').mkdirSync(SHOTS, { recursive: true });
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const cents = (s) => Math.round(Number(s.replace('−', '-').replace(/[^\d.-]/g, '')) * 100);
(async () => {
  const browser = await chromium.launch(), page = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage(), errs = [];
  page.on('pageerror', (e) => errs.push(e.message)); page.on('console', (m) => { if (m.type() === 'error') errs.push(m.text()); });
  try {
    await page.goto(B + '/'); await page.fill('input[autocomplete=username]', 'admin@demo.example'); await page.fill('input[type=password]', 'x'); await page.click('text=Continue');
    await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => /patients/.test(u.pathname));
    await page.goto(B + '/reports/'); await page.waitForSelector('text=Right now');
    const hero = async () => cents(await page.innerText('.moneyin .hero')), months = page.locator('.months input');
    check(await months.count() === 13 && await hero() > 0, 'thirteen months, and money came in');
    const first = await page.locator('.months input:checked').getAttribute('aria-label');
    await page.locator('.months input:checked').press('ArrowLeft');
    check(await page.locator('.months input:checked').getAttribute('aria-label') !== first && await hero() === cents((await page.locator('.months input:checked').getAttribute('aria-label')).split(': ')[1]), 'an arrow key goes to the month before, and the headline is its bar');
    await page.locator('.months label').nth(5).click();
    check(await hero() === cents((await months.nth(5).getAttribute('aria-label')).split(': ')[1]), 'a press on a bar shows that month');
    const counted = ['visits', 'missed', 'unbilled'];      // these say how many; the others how much, and how many beside it
    for (const kind of ['money', 'refused', 'visits', 'missed', 'unbilled', 'waiting', 'owed']) {
      await (kind === 'money' ? page.click('button:has-text("Where it came from")') : page.click(`[data-testid=owner-${kind}] .big`));
      const box = page.locator(`[data-testid=behind-${kind}]`), ready = () => box.locator('.whos[aria-busy=false] li').first().waitFor();
      await ready();
      for (let c = 0; c < Math.max(1, await box.locator('.tray button').count()); c++) {
        if (await box.locator('.tray button').count()) await box.locator('.tray button').nth(c).click();
        await ready();
        const part = box.locator('.part'), say = async (k) => { const [a, b] = await part.nth(k).locator('.num').evaluate((e) => [e.firstChild.textContent, e.querySelector('small')?.textContent]); return { amount: counted.includes(kind) ? null : cents(a), n: counted.includes(kind) ? cents(a) / 100 : b == null ? null : cents(b) / 100 }; };
        const all = await say(0), xs = []; for (let k = 1; k < await part.count(); k++) xs.push(await say(k));
        check(await part.nth(0).locator('input').isChecked() && xs.every((x) => (x.amount ?? 0) + (x.n ?? 0) !== 0) && (all.amount == null || all.amount === xs.reduce((s, x) => s + x.amount, 0)) && (all.n == null || all.n === xs.reduce((s, x) => s + x.n, 0)), `${kind}, way ${c + 1}: ${xs.length} parts add up to the whole`);
        for (let k = 1; k < await part.count(); k++) {
          await part.nth(k).click(); await ready();
          check(await part.nth(k).locator('input').isChecked(), `${kind}: part ${k} is chosen`);
          const said = Number((await box.locator('.whos > p').first().innerText()).replace(/,(?=\d)/g, '').match(/^\d+/)[0]), rows = await box.locator('.whos li .num').allInnerTexts();
          check(rows.length === Math.min(200, said) && (xs[k - 1].n == null || xs[k - 1].n === said) && (said > 200 || xs[k - 1].amount == null || rows.reduce((s, x) => s + cents(x), 0) === xs[k - 1].amount), `${kind}: ${said} patients stand behind it`);
        }
      }
      await page.screenshot({ path: `${SHOTS}/owner_${kind}.png` });
    }
    await page.click('[data-testid=owner-visits] .big');
    await page.locator('.months label').nth(12).click(); await page.waitForSelector('text=, so far');
    await page.waitForSelector('.whos[aria-busy=false] a.nmlink'); check(true, 'patients of the demo are links to their charts');
    for (const [w, h] of [[820, 1180], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `nothing is wider than ${w} px`); await page.screenshot({ path: `${SHOTS}/owner_${w}.png` }); }
    check(!errs.length, 'no errors on the page ' + errs.join(' | '));
  } catch (e) { await page.screenshot({ path: `${SHOTS}/owner_fail.png`, fullPage: true }); throw e; }
  await browser.close();
})().catch((e) => { console.error(e.message); process.exit(1); });
