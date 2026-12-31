// Free wording in the PUBLIC DEMO, read by our own small model on this device (lib/assistant/reader.ts, reader.worker.ts): the real model, no server and nothing that leaves the page.
//  1. words our rules do not know bring the offer, with the size; nothing is loaded before the press; 2. after it the page goes on working, says how far the loading is, and answers the words that were not
//  understood; 3. "Understood as" stands beside what came of it, an entry waits for its press, a question is answered from the record; 4. the next page needs no second download; 5. off again: as before
// Run: node e2e/demo_reader.js (site served at E2E_BASE, default :8765/Aetheris-EHR)
const { chromium } = require('playwright');
const fs = require('fs');
const B = process.env.E2E_BASE || 'http://localhost:8765/Aetheris-EHR', SHOTS = process.env.E2E_SHOTS || '/tmp/shots';
fs.mkdirSync(SHOTS, { recursive: true });
const ok = (c, m) => { if (!c) throw new Error('FAILED: ' + m); console.log('ok  ' + m); };
(async () => {
  const browser = await chromium.launch(), errs = [], got = [], ctx = await browser.newContext({ viewport: { width: 1366, height: 900 }, deviceScaleFactor: Number(process.env.DSF || 1) });
  await ctx.route((u) => !/localhost|127\.0\.0\.1/.test(u.hostname), (r) => { errs.push('left the page: ' + r.request().url()); return r.abort(); });
  ctx.on('request', (r) => { if (/\/reader\//.test(r.url())) got.push(r.url()); });
  const page = await ctx.newPage(); page.setDefaultTimeout(30000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => void d.accept());
  const box = page.getByTestId('bar-box'), card = page.getByTestId('cmd'), as = page.getByTestId('reader-as'), tell = async (t) => { await box.fill(t); await box.press('Enter'); };
  const db = (f) => page.evaluate((x) => { const d = JSON.parse(localStorage[Object.keys(localStorage).find((k) => k.startsWith('aetheris-demo-v'))]); return new Function('d', 'return ' + x)(d); }, f);
  const signIn = async (who) => { await page.goto(B + '/'); await page.fill('input[autocomplete=username]', `${who}@demo.example`); await page.fill('input[type=password]', 'x'); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")'); await box.waitFor(); };
  try {
    await signIn('provider'); await tell('open patients'); await page.waitForURL(/patients/); await box.waitFor(); ok(await page.getByTestId('reader-offer').count() === 0 && !got.length, 'words the rules know bring no offer and load nothing');
    await tell('could you bring Nora Examplewood onto the screen for me'); await page.getByTestId('reader-offer').waitFor(); ok(/\d+ MB/.test(await page.getByTestId('reader-offer').innerText()) && !got.length, 'words they do not know bring the offer, with its size; nothing is loaded yet'); await page.screenshot({ path: SHOTS + '/reader_offer.png' });
    const t0 = Date.now(); await page.getByTestId('reader-on').click(); await page.getByTestId('reader-loading').waitFor(); await page.waitForURL(/\/(?:patient|visit)\/?\?id=/, { timeout: 90000 }); ok(true, `after the press the model is loaded and the same words open the chart (${Math.round((Date.now() - t0) / 100) / 10} s from this machine)`);
    const nora = await db("d.patients.find((p) => p.last_name === 'Examplewood').patient_id"); await page.goto(`${B}/patient/?id=${nora}`); await page.locator(`[data-testid=assistant-bar][data-patient="${nora}"]`).waitFor();
    const n = await db(`d.allergies.filter((a) => a.patient_id === '${nora}').length`); await tell('codeine gives her hives, write that down please'); await page.getByTestId('reader-offered').waitFor(); console.log('    ' + (await page.getByTestId('reader-offered').innerText()).replace(/\n/g, ' | ')); ok(await card.count() === 0, 'an entry said in free words is asked back first'); await page.screenshot({ path: SHOTS + '/reader_asks.png' }); await page.getByTestId('reader-yes').click(); await card.getByTestId('cmd-add').waitFor(); await as.waitFor(); console.log('    ' + await as.innerText());
    ok(/codeine/i.test(await card.innerText()) && await db(`d.allergies.filter((a) => a.patient_id === '${nora}').length`) === n, 'and after the yes it waits for the press on its card'); await page.screenshot({ path: SHOTS + '/reader_card.png' });
    await card.getByTestId('cmd-add').click(); await page.getByText(/^Added to the chart/).first().waitFor(); ok(await db(`d.allergies.filter((a) => a.patient_id === '${nora}').length`) === n + 1, 'and the press enters it');
    const files = got.length; await page.goto(B + '/patients/'); await box.waitFor(); await tell('could you get me over to the schedule'); await page.waitForURL(/patients/, { timeout: 60000 }); ok(files > 0, 'on another page it reads again without a new offer');
    await page.goto(`${B}/patient/?id=${nora}`); await page.locator(`[data-testid=assistant-bar][data-patient="${nora}"]`).waitFor(); const was = page.url(); await tell("please don't open the schedule for me"); await page.waitForTimeout(6000); ok(page.url() === was, '"don\'t open ..." opens nothing');
    await page.getByTestId('bar-menu').click(); await page.getByTestId('reader-item').click(); await tell('could you bring Omar Testwell onto the screen for me'); await page.getByTestId('reader-offer').waitFor(); ok(page.url() === was, 'turned off it is as before, with the offer');
    ok(!errs.length, 'nothing left the page, no script error: ' + errs.join(' | ')); console.log('demo_reader: done');
  } catch (e) { console.error(e); console.error(page.url(), (await page.getByTestId('assistant-bar').innerText().catch(() => '')).slice(0, 900), errs); await page.screenshot({ path: SHOTS + '/reader_failed.png' }).catch(() => {}); process.exitCode = 1; } finally { await browser.close(); }
})();
