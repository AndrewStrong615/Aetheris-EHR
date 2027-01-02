// Contact lenses in the public demo (the server's own rules in the browser, demo_engine/bridge.py): Eve's are renewed, read once more, signed, printed; the chart; another patient sees nothing of them.
// Run: node e2e/demo_contact_lenses.js (the built workspace demo served at E2E_BASE)
const { chromium } = require('playwright');
const { pressSign, inMenu, visitScreen } = require('./visit');
const B = process.env.E2E_BASE || 'http://localhost:8766/Aetheris-EHR';
let fails = 0; const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) fails++; }, flat = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();
(async () => {
  const browser = await chromium.launch(), errs = [], p = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage(); p.setDefaultTimeout(30000); p.on('pageerror', (e) => errs.push(e.message)); p.on('dialog', (d) => d.accept());
  await p.goto(B + '/'); await p.fill('input[autocomplete=username]', 'provider@demo.example'); await p.fill('input[type=password]', 'x'); await p.click('text=Continue'); await p.fill('input[autocomplete=one-time-code]', '123456'); await p.click('button:has-text("Sign in")'); await p.waitForURL((u) => !/\/Aetheris-EHR\/?$/.test(u.pathname));
  const visitOf = (first) => p.evaluate((n) => { const d = JSON.parse(Object.entries(localStorage).find(([, v]) => v.startsWith('{') && v.includes('"encounters"'))[1]), who = d.patients.find((x) => x.first_name === n); return { pid: who.patient_id, eid: d.encounters.find((e) => e.patient_id === who.patient_id && !e.signed_at).encounter_id }; }, first);
  const t = (id) => p.getByTestId(id), box = (k, eye) => p.getByLabel(`${k}, ${eye} eye`, { exact: true });
  const ada = await visitOf('Ada'); await p.goto(`${B}/visit/?id=${ada.eid}`); await visitScreen(p); await p.waitForTimeout(3000); ok(await t('contact-lenses').count() === 0, 'nothing of it on a glaucoma visit');
  await inMenu(p, 'visit-menu', 'lenses-open'); await t('lenses-form').waitFor(); await t('lenses-cancel').click(); ok(await t('lenses-form').count() === 0, 'the menu opens the form, Cancel closes it');
  const eve = await visitOf('Eve'); await p.goto(`${B}/visit/?id=${eve.eid}`); await visitScreen(p); await t('lenses-renew').waitFor(); ok(/Acuvue Oasys 2-Week -2\.25/.test(flat(await t('contact-lenses').innerText())), 'what Eve wears stands in one line');
  await t('lenses-renew').click(); await box('Power', 'left').fill('+2.75'); await t('lenses-save').click(); await t('lenses-look').waitFor(); ok(/plus and the other minus/.test(await t('lenses-look').innerText()), 'the wrong sign is read once more'); await box('Power', 'left').fill('-3.00'); await t('lenses-save').click(); await t('lenses-change').waitFor();
  await p.locator('#tx').fill('Cornea clear both eyes. Assessment: dry eye syndrome, both eyes. Plan: continue preservative-free tears four times a day both eyes. Return in 6 months.'); await t('structure').click(); await t('note').waitFor({ timeout: 60000 });
  ok(await t('contact-lenses').isVisible(), 'the line stays when the note is there');
  for (let n = 0; n < 8 && !(await p.evaluate(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; })); n++) { const o = t('dx-offer').first(), c = t('confirm-item').first(); if (await o.isVisible().catch(() => false)) await o.click(); else if (await c.isVisible().catch(() => false)) await c.click(); await p.waitForTimeout(1500); }
  await t('review-sign').click(); await t('sum-lenses').waitFor(); ok(/-2\.25.*-3\.00/.test(flat(await t('sum-lenses').innerText())), 'the signing window names them'); await pressSign(p); await t('signed-note').waitFor();
  await t('lenses-print').click(); await p.waitForURL(/contacts/); await t('contacts-sheet').waitFor(); ok(/Left eye Acuvue Oasys 2-Week 8\.4 14\.0 -3\.00/.test(flat(await t('contacts-sheet').innerText())), 'the paper');
  await p.goto(`${B}/patient/?id=${eve.pid}`); await t('contact-lenses').waitFor(); { const x = flat(await t('contact-lenses').innerText()); ok(/-3\.00/.test(x) && /Also on file \(1\)/.test(x), 'the chart: the newest, the old ones folded: ' + x); }
  ok(!errs.length, 'no script errors ' + errs.join('; ')); await browser.close(); process.exit(fails ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
