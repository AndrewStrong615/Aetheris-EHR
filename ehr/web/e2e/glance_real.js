// Real-stack check: glaucoma and retina on one screen (components/encounter/Glance.tsx, backend/app/glance.py).
//  1. the doctor's chart of a glaucoma patient: both eyes, each number in its own eye, target, drops, treatments; the newest day is chosen;
//  2. a press, a drag and the arrow keys choose another day, and everything on file for it stands below, in the right eye, with the way to that visit;
//  3. an injection brings the second story, and the chosen day stays; a corrected note is marked;
//  4. on the visit it waits in the menu beside the name, with today's numbers named as not signed; Escape closes it;
//  5. an answer that is lost is said, and "Try again" brings it; 6. no such box for an ordinary patient, nor for a technician. Desktop, iPad, phone.
// Synthetic patients only. Run: E2E_REBUILD=1 E2E_SCRIPTS=glance_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { inMenu } = require('./visit');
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
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example'), ago = (days) => new Date(Date.now() - days * 864e5).toISOString().slice(0, 10);
  const words = (d) => new Date(d + 'T12:00:00Z').toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' });
  const patient = async () => (await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Otto', last_name: 'Yearsby' + crypto.randomBytes(3).toString('hex'), dob: '1951-04-02', insurance_payer_id: 'DEMO1', insurance_member_id: 'M7' } })).patient_id;
  const visit = async (pid, days) => (await api('/encounters', { token: prov, body: { patient_id: pid, ...(days ? { date_of_service: ago(days) } : {}) } })).encounter_id;
  const signed = async (pid, days, change, glaucoma = true) => {
    const id = await visit(pid, days), { iop_od, iop_os, va_cc_od, va_cc_os, ...exam } = change;      // the technician's numbers, then the exam
    await api(`/encounters/${id}/findings`, { method: 'PUT', token: tech, body: { iop_od, iop_os, va_cc_od, va_cc_os } }); const n = await api(`/encounters/${id}/process`, { token: prov, body: { transcript: glaucoma ? 'Assessment: primary open angle glaucoma both eyes, moderate stage. Plan: return in 4 months.' : 'Assessment: dry eye both eyes. Plan: return in 4 months.' } });
    await api(`/encounters/${id}/sign`, { token: prov, body: { ...Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])), findings: { ...n.findings, ...exam }, billing: { ...n.billing, icd10_codes: [glaucoma ? { code: 'H40.1132', description: 'Primary open-angle glaucoma, bilateral, moderate stage', eye: 'OU' } : { code: 'H04.123', description: 'Dry eye syndrome of bilateral lacrimal glands', eye: 'OU' }] } } });
    return id;
  };
  const P = await patient(), plain = await patient();
  await signed(P, 330, { iop_od: 31, iop_os: 22, va_cc_od: '20/25', va_cc_os: '20/40', optic_nerve_od: '0.7 cup, inferior notch, average RNFL 74', optic_nerve_os: '0.4 cup', visual_fields_od: '24-2 MD -5.1 dB, superior arcuate defect' });
  const MID = await signed(P, 210, { iop_od: 19, iop_os: 17, va_cc_od: '20/25', va_cc_os: '20/70', optic_nerve_od: '0.8 cup, inferior notch, average RNFL 66', visual_fields_od: '24-2 MD -7.4 dB, possibly tired', macula_os: 'subretinal fluid, central subfield 410', test_results: 'Gonioscopy open to CBB both eyes.' });
  await signed(P, 90, { iop_od: 17, iop_os: 16, va_cc_od: '20/25', va_cc_os: '20/50', macula_os: 'dry, central subfield 280' });
  for (const days of [200, 20]) await signed(plain, days, { iop_od: 15, iop_os: 15, va_cc_od: '20/20', va_cc_os: '20/20' }, false);
  await api(`/patients/${P}/iop-target`, { token: prov, body: { targets: { OD: 18 }, was: { OD: null } } });
  await api(`/patients/${P}/treatments`, { token: prov, body: { name: 'Selective laser trabeculoplasty (SLT)', eye: 'OD', done_on: ago(270) } });
  const browser = await chromium.launch(); let page;
  try {
    for (const [name, viewport] of [['desktop', { width: 1366, height: 900 }], ['ipad', { width: 820, height: 1180 }], ['phone', { width: 390, height: 844 }]]) {
      console.log('--- ' + name); const first = name === 'desktop', touch = !first;
      const ctx = await browser.newContext({ viewport, hasTouch: touch, deviceScaleFactor: 2, locale: 'en-US' }), t = (id) => page.getByTestId(id);
      const open = async (who) => { page = await ctx.newPage(); page.errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => page.errs.push(e.message)); const mail = own(who);
        await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', mail); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
        await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/)); };
      const fits = async () => check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'nothing runs off the page'), g = () => t('glance');
      const says = (row, eye) => g().getByTestId(row).locator('[role=img]').nth(eye === 'OD' ? 0 : 1).getAttribute('aria-label'), cell = async (row, eye) => (await g().getByTestId('day-' + row).locator('.dcell').nth(eye === 'OD' ? 0 : 1).innerText()).replace(/\s+/g, ' ');
      const chosen = (day) => g().locator('[data-testid=glance-day] h3', { hasText: day }).waitFor(), box = () => g().getByTestId('glance-days');
      await open('provider@demo.example');
      // ---- 1. the chart
      await page.goto(`${WEB}/patient?id=${P}`); await g().waitFor();
      check(/right eye: 31 .*19\*? .*17 /.test(await says('glance-iop', 'OD')) && /left eye: 22 .*17\*? .*16 /.test(await says('glance-iop', 'OS')), 'each pressure stands in its own eye');
      check(/right eye: 74 .*66/.test(await says('glance-rnfl', 'OD')) && /not on file/.test(await says('glance-rnfl', 'OS')), 'so does the nerve fiber layer, and an empty eye says so');
      check(/−5\.1/.test(await says('glance-md', 'OD')) && !/7\.4/.test(await says('glance-md', 'OD')), 'a field with a word nobody knows is not drawn');
      await chosen(words(ago(90))); check(await cell('iop', 'OD') === 'Right eye: 17; target 18' || /17/.test(await cell('iop', 'OD')), 'the newest day is chosen: ' + await cell('iop', 'OD')); await fits();
      await g().scrollIntoViewIfNeeded(); await g().screenshot({ path: `${SHOTS}/glance_chart_${name}.png` });
      // ---- 2. another day
      const at = async (eye, x) => { const r = await g().getByTestId('glance-iop').locator('[data-time]').nth(eye === 'OD' ? 0 : 1).boundingBox(); return [r.x + r.width * x, r.y + 30]; };
      await g().getByTestId('glance-iop').scrollIntoViewIfNeeded(); const p = await at('OS', 120 / 330); if (touch) await page.touchscreen.tap(...p); else await page.mouse.click(...p); await chosen(words(ago(210)));
      check(/possibly tired/.test(await cell('field', 'OD')) && /−|-7\.4/.test(await cell('field', 'OD')) && /0\.8 cup, inferior notch/.test(await cell('nerve', 'OD')) && !/cup/.test(await cell('nerve', 'OS')) && /17/.test(await cell('iop', 'OS')), 'a press on the left eye chooses the day: every word of it stands below, also what was not drawn, each in its eye');
      check(/Gonioscopy open/.test(await g().getByTestId('day-tests').innerText()) && /Also described that day: macula/.test(await g().getByTestId('glance-day').innerText()), 'the tests of that day, and what else its note holds'); check(/In words only:.*field loss, right eye/.test(await g().innerText()), 'the field that is not drawn is named');
      check((await g().getByTestId('glance-day').getByRole('link', { name: 'open this visit' }).getAttribute('href')).includes(MID), 'and the way to that visit');
      if (name === 'phone') {      // a finger that scrolls past the drawing leaves the day alone
        const cdp = await ctx.newCDPSession(page), [x, y] = await at('OS', 0.1), touchTo = (type, dy) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y: y + dy }] });
        await touchTo('touchStart', 0); for (const dy of [-10, -40, -90, -140]) await touchTo('touchMove', dy); await touchTo('touchEnd', 0); await page.waitForTimeout(300); await chosen(words(ago(210))); check(true, 'scrolling past the drawing does not change the day'); }
      const height = async () => g().evaluate((e) => e.querySelector('[data-testid=glance-day]').getBoundingClientRect().y - e.getBoundingClientRect().y), was = await height();
      await box().focus(); await page.keyboard.press('ArrowLeft'); await chosen(words(ago(270))); check(/SLT/.test(await cell('done', 'OD')) && !/SLT/.test(await cell('done', 'OS')), 'the arrow key goes to the laser, right eye'); await page.keyboard.press('Home'); await chosen(words(ago(330))); await page.keyboard.press('End'); check(Math.abs(await height() - was) < 1, 'the drawing keeps its place');
      if (first) { const a = await at('OD', 1), b = await at('OD', 0.02); await page.mouse.move(...a); await page.mouse.down(); await page.mouse.move(...b, { steps: 6 }); await page.mouse.up(); await chosen(words(ago(330))); check(true, 'dragging, too'); }
      // ---- 3. the second story
      if (first) { check(await g().locator('.tray').count() === 0, 'glaucoma alone: nothing to choose'); await api(`/patients/${P}/treatments`, { token: prov, body: { name: 'Intravitreal injection', drug: 'aflibercept (Eylea)', eye: 'OS', done_on: ago(210) } }); await api(`/encounters/${MID}/amend`, { token: prov, body: { text: 'The fluid was in the left macula.' } }); await page.reload(); await g().waitFor(); }
      await g().getByRole('button', { name: 'Retina', exact: true }).click(); check(/left eye: 410.*280/.test(await says('glance-cst', 'OS')) && /20\/70\*/.test(await says('glance-va', 'OS')), 'the retina: macular thickness and vision of the left eye, the corrected note is marked');
      check(/corrected later/i.test(await g().innerText()), 'and what the star means'); check(/The fluid was in the left macula/.test(await (async () => { await box().focus(); await page.keyboard.press('ArrowLeft'); await page.keyboard.press('ArrowLeft'); for (let i = 0; i < 9 && !await g().getByTestId('day-fix').count(); i++) await page.keyboard.press('ArrowRight'); return g().getByTestId('day-fix').first().innerText(); })()), 'the correction stands under its day'); await fits(); await g().screenshot({ path: `${SHOTS}/glance_retina_${name}.png` });
      // ---- 4. the visit
      const E = first ? (page.enc = await visit(P)) : psql(`SELECT encounter_id FROM encounters WHERE patient_id = '${P}' AND status <> 'signed' LIMIT 1`);
      if (first) await api(`/encounters/${E}/findings`, { method: 'PUT', token: tech, body: { iop_od: '23', iop_os: '15' } });
      await page.goto(`${WEB}/visit?id=${E}`); await t('visit-menu').waitFor(); check(await g().count() === 0, 'on the visit it waits in the menu'); await inMenu(page, 'visit-menu', 'glance-open'); await g().waitFor();
      check(/Today/.test(await g().getByTestId('glance-day').locator('h3').innerText()) && /23 not signed yet/.test(await cell('iop', 'OD')), "today's pressure is named as not signed"); await fits(); await page.screenshot({ path: `${SHOTS}/glance_visit_${name}.png` });
      await page.keyboard.press('Escape'); await t('glance-dialog').waitFor({ state: 'detached' });
      // ---- 5. a lost answer
      await page.route('**/over-time*', (r) => r.abort()); await page.goto(`${WEB}/patient?id=${P}`); await page.getByText('The overview could not be loaded.').waitFor({ timeout: 40000 }); check(await g().count() === 0, 'a lost answer is said, nothing half is drawn');
      await page.unroute('**/over-time*'); await page.getByText('The overview could not be loaded.').getByRole('button', { name: /try again/i }).click(); await g().waitFor();
      // ---- 6. where it is not
      await page.goto(`${WEB}/patient?id=${plain}`); await page.locator('h1').first().waitFor(); await page.waitForTimeout(1500); check(await g().count() === 0, 'an ordinary patient has no such box'); check(!page.errs.length, 'no page errors ' + page.errs.join(' | ')); await page.close(); await ctx.close();
    }
    const ctx = await browser.newContext({ locale: 'en-US' }); page = await ctx.newPage(); const mail = own('technician@demo.example');
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', mail); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")'); await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    await page.goto(`${WEB}/patient?id=${P}`); await page.getByText('Glaucoma').or(page.getByText('glaucoma')).first().waitFor(); await page.waitForTimeout(1500); check(await page.getByTestId('glance').count() === 0, "a technician's chart is as it was");
    console.log('PASS glance_real');
  } catch (e) { await page?.screenshot({ path: `${SHOTS}/glance_failure.png`, fullPage: true }).catch(() => {}); throw e; }
  finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
