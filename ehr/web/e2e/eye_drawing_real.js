// Real-stack check: the exam as a picture (components/encounter/EyeDrawing.tsx, lib/encounter/eyeDrawing.ts).
//  1. the last exam, on the doctor's chart and on the visit, has its drawing, right eye and left eye apart;
//  2. the open note draws itself; correcting the words corrects the drawing at once, doubtful words are not drawn, and leaving the box moves nothing;
//  3. the signed note shows the same drawing, its numbers stand behind the words; 4. once the note is corrected nothing is drawn any more;
//  5. an ordinary normal exam has no drawing. Desktop, then an upright iPad.
// Synthetic patients only. Run: E2E_REBUILD=1 E2E_SCRIPTS=eye_drawing_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen, pressSign } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as encounter_readiness_real.js)
  if (!users[seeded]) {
    const email = `nc-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const psql = (q) => execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
async function api(path, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + path, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${path} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), PROV = own('provider@demo.example');
  const ago = (days) => new Date(Date.now() - days * 864e5).toISOString().slice(0, 10);
  const patient = async () => (await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Dora', last_name: 'Pictura' + crypto.randomBytes(3).toString('hex'), dob: '1958-04-02', insurance_payer_id: 'DEMO1', insurance_member_id: 'M7' } })).patient_id;
  const visit = async (pid, days) => (await api('/encounters', { token: prov, body: { patient_id: pid, ...(days ? { date_of_service: ago(days) } : {}) } })).encounter_id;
  const signedThen = async (pid, days, change) => {
    const id = await visit(pid, days), n = await api(`/encounters/${id}/process`, { token: prov, body: { transcript: 'Cornea clear both eyes. Assessment: primary open angle glaucoma both eyes, moderate stage. Plan: return in 4 months.' } });
    await api(`/encounters/${id}/sign`, { token: prov, body: { ...Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])), findings: { ...n.findings, ...change }, billing: { ...n.billing, icd10_codes: [{ code: 'H40.1132', description: 'Primary open-angle glaucoma, bilateral, moderate stage', eye: 'OU' }] } } });
    return id;
  };
  const THEN = { lens_od: '2+ nuclear sclerosis', lens_os: 'PCIOL', periphery_od: 'attached', periphery_os: 'superotemporal lattice, cobblestone degeneration inferiorly', macula_od: 'flat', macula_os: 'drusen', optic_nerve_od: '0.5', optic_nerve_os: '0.7 with inferior notch', vitreous_os: 'PVD' };
  const browser = await chromium.launch(); let page;
  try {
    for (const [name, viewport] of [['desktop', { width: 1366, height: 900 }], ['ipad', { width: 820, height: 1180 }]]) {
      console.log('--- ' + name);
      const pid = await patient(); await signedThen(pid, 120, THEN); const E = await visit(pid);
      const ctx = await browser.newContext({ viewport, hasTouch: name === 'ipad', deviceScaleFactor: 2, locale: 'en-US' });
      page = await ctx.newPage(); const errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
      await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
      await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
      const t = (id) => page.getByTestId(id), field = (k) => page.locator('#f-' + k), says = (at, eye, view) => at.getByTestId(`drawing-${eye}-${view}`).getAttribute('aria-label'), has = (at, eye, view) => at.getByTestId(`drawing-${eye}-${view}`).count();
      const fits = async () => check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'nothing runs off the page');
      const shot = async (n, at) => at ? (await at.scrollIntoViewIfNeeded(), at.screenshot({ path: `${SHOTS}/eye_${n}_${name}.png` })) : page.screenshot({ path: `${SHOTS}/eye_${n}_${name}.png`, fullPage: true });
      // ---- 1. where the last exam is read
      for (const [where, url] of [['chart', `/patient?id=${pid}`], ['visit', `/visit?id=${E}`]]) {
        await page.goto(WEB + url); const last = t('last-exam'); await last.locator('summary').click(); await last.getByTestId('eye-drawing').waitFor();
        check(/superotemporal lattice; \d, cobblestone degeneration inferiorly/.test(await says(last, 'os', 'back')) && /0\.7; \d, inferior notch/.test(await says(last, 'os', 'back')) && !/lattice|notch|drusen/.test(await says(last, 'od', 'front')), `${where}: the left eye's findings are drawn in the left eye`);
        check(await has(last, 'od', 'back') === 0 && /nuclear sclerosis/.test(await says(last, 'od', 'front')), `${where}: a normal retina with a cup size gets no picture`);
        check(/vitreous/.test(await last.getByTestId('words-only-os').innerText()), `${where}: what is only in words is named`); await fits(); await shot('last_' + where, last);
      }
      check(await visitScreen(page) === 'workspace', 'the new visit screen');
      // ---- 2. the note draws itself, and the words correct it
      await page.fill('#tx', "Cornea clear both eyes. Lens 2 plus nuclear sclerosis right eye. Lens left eye PCIOL. Macula flat both eyes. Periphery right eye horseshoe tear at 10 o'clock. Periphery left eye attached. Assessment: retinal tear, right eye. Plan: return in 2 weeks.");
      await t('structure').click(); const note = t('note'); await note.waitFor(); await field('periphery_od').waitFor();
      const open = (k) => page.locator(`#f-${k}.hot`).count(); console.log('    the note: ' + await field('periphery_od').inputValue() + (await open('periphery_od') ? ' (asked about)' : ''));
      await field('periphery_od').fill("horseshoe tear at 10 o'clock"); await page.waitForTimeout(2500);
      const ex = t('exam'); await ex.getByTestId('eye-drawing').waitFor(); const spot = () => ex.getByTestId('drawing-od-back').locator('g[transform*="translate"]').first().getAttribute('transform');
      for (let i = 0; i < 8 && await open('periphery_od'); i++) { await page.locator('[data-testid=review-item][data-open=true]').first().getByTestId('confirm-item').click(); await page.waitForTimeout(1800); }
      check(/tear at 10 o'clock/.test(await says(ex, 'od', 'back')) && /rotate\(300\)/.test(await spot()), 'the tear stands at 10 o\u2019clock in the right eye'); check(await has(ex, 'os', 'back') === 0, 'and in no other eye'); await shot('note'); await shot('note_exam', ex);
      await field('periphery_od').click(); await field('periphery_od').fill("horseshoe tear at 2 o'clock");
      check(/rotate\(60\)/.test(await spot()), 'the corrected word moves it at once, nothing to press');
      await field('periphery_od').fill("possible tear at 2 o'clock"); check(await has(ex, 'od', 'back') === 0 && /periphery/.test(await ex.getByTestId('words-only-od').innerText()), 'a doubtful word: not drawn, named as in words only');
      await field('periphery_od').fill("horseshoe tear at 11 o'clock"); const y = () => page.evaluate(() => document.querySelector('#fu').getBoundingClientRect().y - document.querySelector('#f-periphery_od').getBoundingClientRect().y), was = await y();
      await field('periphery_od').blur(); check(Math.abs(await y() - was) < 1, 'leaving the box moves nothing below it');
      // the box itself gets a border of its own when it is asked about, hence 3 pixels
      await page.locator('#f-periphery_od.hot').waitFor(); check(/still asked about/.test(await says(ex, 'od', 'back')) && await ex.getByTestId('drawing-od-back').locator('text.num', { hasText: '?' }).count() === 1 && Math.abs(await y() - was) < 3, 'another hour than the dictated one is asked about: the finding is pale with a question mark, and the note below it stays'); await shot('asked', ex); await fits();
      // ---- 3. signed
      await t('dx-offer').first().click();
      for (let i = 0; i < 10; i++) { await page.waitForTimeout(2200); if (await t('review-sign').count() && await t('review-sign').isEnabled()) break; const ask = page.locator('[data-testid=review-item][data-open=true]'); if (!await ask.count()) continue; console.log('    asked: ' + (await ask.first().innerText()).replace(/\s+/g, ' ').slice(0, 140)); await ask.first().getByTestId('confirm-item').click(); }
      await page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; }); await t('review-sign').click(); await pressSign(page); const signed = t('signed-note'); await signed.waitFor(); await signed.getByTestId('eye-drawing').waitFor();
      check(/tear at 11 o'clock/.test(await says(signed, 'od', 'back')), 'the signed note shows the drawing of the signed words'); const nr = /(\d+), horseshoe/.exec(await says(signed, 'od', 'back'))[1];
      check(new RegExp(`tear at 11 o'clock[\\s\\S]{0,12}${nr}`).test(await signed.locator('table').innerText()), 'its number stands behind the words in the table'); await fits(); await shot('signed', signed);
      await page.emulateMedia({ media: 'print' }); await shot('print'); await page.emulateMedia({ media: null });
      // ---- 4. corrected after signing
      await signed.getByLabel('Amendment').fill('Correction: the tear was in the left eye.'); await signed.getByRole('button', { name: 'Add amendment' }).click(); await signed.getByTestId('not-drawn').waitFor();
      check(await signed.getByTestId('eye-drawing').count() === 0 && await signed.locator('.drawn-n').count() === 0, 'after a correction nothing is drawn from the old words, and it says so');
      const N = await visit(pid); await page.goto(`${WEB}/visit?id=${N}`); await t('last-exam').locator('summary').click(); check(await t('last-exam').getByTestId('not-drawn').count() === 1 && await t('eye-drawing').count() === 0, 'nor at the next visit');
      // ---- 5. nothing to draw
      await page.fill('#tx', 'Cornea clear both eyes. Macula flat both eyes. Optic nerve 0.3 both eyes. Assessment: dry eye. Plan: return in one year.'); await t('structure').click(); await note.waitFor(); await field('macula_od').waitFor(); await page.waitForTimeout(1500);
      check(await ex.getByTestId('eye-drawing').count() === 0, 'an ordinary normal exam has no drawing'); check(!errs.length, 'no page errors ' + errs.join(' | ')); await ctx.close();
    }
    console.log('PASS eye_drawing_real');
  } catch (e) { await page?.screenshot({ path: `${SHOTS}/eye_failure.png`, fullPage: true }).catch(() => {}); throw e; }
  finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
