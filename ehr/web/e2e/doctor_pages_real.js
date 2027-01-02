// The doctor's pages stay calm (components/encounter/DESIGN.md, components/list/DESIGN.md): how many things look like a button on each of them, and what the list of questions before signing promises:
// one is open, the others are lines that say what they are about, an answer brings up the next one by itself, a warning is never cut short. REAL stack:
//   NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 E2E_REBUILD=1 E2E_SCRIPTS=doctor_pages_real.js bash e2e/real_stack.sh       (E2E_SHOTS=<folder> keeps pictures)
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { windowReady } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000';
const OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const PASSWORD = 'demo-password-1234';
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const sql = (q) => JSON.parse(execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', `SELECT coalesce(json_agg(t), '[]') FROM (${q}) t`], { encoding: 'utf8' }));
const secrets = {}, users = {};
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as treatments_real.js)
  if (!users[seeded]) {
    const email = `dp-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
async function api(p, { method, body, token, raw } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body || raw ? 'POST' : 'GET'), headers: { 'content-type': raw ? 'image/png' : 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: raw ?? (body ? JSON.stringify(body) : undefined) });
  const text = await r.text();
  if (!r.ok) throw Object.assign(new Error(`${p} -> ${r.status} ${text}`), { detail: text && JSON.parse(text).detail });
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}
async function signIn(browser, seeded) {
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage(); page.setDefaultTimeout(15000);
  page.on('pageerror', (e) => { throw e; });
  const email = own(seeded);
  await page.goto(WEB + '/');
  await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD);
  await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email]));
  await page.click('button:has-text("Sign in")');
  await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
  return page;
}
const picture = (seed) => execFileSync('python3', ['-c', `import sys; sys.path.insert(0,'.'); from tests.test_imaging import png; sys.stdout.buffer.write(png(${seed}, 320))`], { cwd: require('path').join(__dirname, '..', '..', 'backend') });

// What looks like a button: an edge or a face of its own. Steps in words, lines that unfold, a question's answers (one tray; the words offered for a scan), the top bar and what stands behind an open window are not counted.
const boxed = (page, inside) => page.evaluate((within) => {
  const clear = (c) => c === 'transparent' || /^rgba\(.*, 0\)$/.test(c), root = within ? document.querySelector(within) : document;
  return [...root.querySelectorAll('button, a.btn, a.primary')].filter((e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && e.getBoundingClientRect().width > 0 && !e.closest('.side, .palette, .acts, .tray, .answers, .offer')).filter((e) => { const s = getComputedStyle(e);
    return !clear(s.backgroundColor) || s.backgroundImage !== 'none' || parseFloat(s.borderTopWidth) > 0 && !clear(s.borderTopColor); }).map((e) => (e.innerText || e.getAttribute('aria-label') || '?').trim().replace(/\s+/g, ' ').slice(0, 50)); }, inside ?? null);
const atMost = (list, n, where) => check(list.length <= n, `${where}: ${list.length} boxed (at most ${n})${list.length ? ': ' + list.join(' | ') : ''}`);

(async () => {
  const browser = await chromium.launch(), prov = await apiLogin('provider@demo.example'), tech = await apiLogin('technician@demo.example');
  const shot = async (p, name) => { if (process.env.E2E_SHOTS) { require('fs').mkdirSync(process.env.E2E_SHOTS, { recursive: true }); await p.screenshot({ path: `${process.env.E2E_SHOTS}/doctor_${name}.png` }); } };
  const P = (await api('/patients?confirm_new=true', { token: prov, body: { first_name: 'Ola', last_name: 'Calm' + crypto.randomBytes(3).toString('hex'), dob: '1944-02-02' } })).patient_id;
  await api(`/patients/${P}/allergies`, { token: prov, body: { substance: 'sulfa', reaction: 'rash' } });
  await api(`/patients/${P}/medications`, { token: prov, body: { name: 'latanoprost 0.005%', sig: '1 drop at bedtime', eye: 'OU' } });
  let seed = 40;
  const scan = async (kind, eye, encounter_id, at) => { const s = await api(`/patients/${P}/imaging`, { token: tech, body: { kind, eye, encounter_id, study_at: at ?? new Date().toISOString() } });
    await api(`/imaging/${s.study_id}/instances?eye=${eye}`, { token: tech, raw: picture(seed += 7) }); return s.study_id; };
  const old = await scan('oct_macula', 'OD', undefined, '2026-06-01T10:00:00Z'); await scan('fundus_photo', 'OS', undefined, '2026-06-01T10:10:00Z');
  const E = (await api('/encounters', { token: prov, body: { patient_id: P } })).encounter_id; await scan('oct_macula', 'OD', E);

  const page = await signIn(browser, 'provider@demo.example'); page.on('dialog', (d) => d.accept());
  const open = () => page.locator('.rv.now'), name = () => page.locator('.rv.now').evaluate((e) => (e.querySelector('.msg, h3, b')?.innerText ?? '').trim()), still = () => page.waitForSelector('[data-testid=save-state][data-s=saved]');
  await page.goto(`${WEB}/visit?id=${E}`); await page.waitForSelector('#tx'); await page.waitForTimeout(600);
  atMost(await boxed(page), 3, 'a visit before anything is said'); await shot(page, '1_start');

  // ---- one question at a time
  await page.fill('#tx', 'Cornea clear both eyes. Macular edema right eye. Assessment: glaucoma both eyes, mild stage. Plan: Start moxifloxacin every hour right eye. Start acetazolamide 250 mg twice a day. Refer to cornea. CT orbits. OCT of the nerve. Return in 2 weeks.');
  await page.click('[data-testid=structure]'); await page.waitForSelector('[data-testid=review-item][data-open=true]'); await still(); await page.waitForTimeout(600);
  const waiting = await page.locator('.review .rv.now, .review .rv.shut').count();
  check(waiting >= 5 && await open().count() === 1, `${waiting} things wait, one of them is open`);
  atMost(await boxed(page), 3, 'a visit with open questions'); await shot(page, '2_questions');
  const lines = await page.locator('.rv.shut .rvline').evaluateAll((l) => l.map((e) => ({ h: e.getBoundingClientRect().height, label: e.getAttribute('aria-label'), x: e.getAttribute('aria-expanded') })));
  check(lines.every((l) => l.h >= 30 && /^Open: \S/.test(l.label)), 'every closed one is a line that can be pressed and says what it is about');
  check(await page.locator('.rv.shut').evaluateAll((l) => l.every((e) => e.innerText.trim().split(/\s+/).length >= 2)), 'and its first words can be read without opening it');
  // ---- a double press never answers the question that comes up under it (found by a reviewer: the second half prescribed, or chose an eye)
  const twice = async (at) => { const b = await at.boundingBox(); await page.mouse.click(b.x + Math.min(b.width / 2, 120), b.y + b.height / 2); await page.waitForTimeout(110); await page.mouse.click(b.x + Math.min(b.width / 2, 120), b.y + b.height / 2); await page.waitForTimeout(600); };
  const left = () => page.locator('[data-testid=review-item][data-open=true]').count(), eyes = () => page.locator('.review .eyes [aria-pressed=true]').count();
  { const n = await left(); for (let i = await page.locator('.rv.shut .rvline').count() - 1; i >= 0; i--) await twice(page.locator('.rv.shut .rvline').nth(Math.min(i, await page.locator('.rv.shut .rvline').count() - 1))); check(await left() === n && await eyes() === 0, 'a double press on a closed line opens it and answers nothing'); }
  // ---- a drug the patient is allergic to: the warning comes up by itself, and whether it is closed, open or answered its reason can be read whole
  await page.locator('[data-testid=review-item]').filter({ hasText: /acetazolamide/i }).first().locator('.acts button').filter({ hasText: /^Prescribe/ }).first().click();
  const risk = page.locator('[data-testid=review-item]:is([data-kind=alert], [data-kind=allergy])').first(); await risk.waitFor({ state: 'attached' }); await page.waitForTimeout(900);
  check(await risk.evaluate((e) => e.classList.contains('now')), 'a warning caused by this press is the next thing that is open');
  const whole = () => risk.evaluate((e) => /sulfa/i.test(e.innerText) && [...e.querySelectorAll('.msg, .body')].filter((x) => x.checkVisibility()).every((m) => m.scrollHeight <= m.clientHeight + 2 || getComputedStyle(m).display === 'inline'));
  check(await whole(), 'its reason stands there'); await page.locator('.rv.shut .rvline').first().click(); await page.waitForTimeout(600); check(await risk.evaluate((e) => e.classList.contains('shut')) && await whole(), 'and also while another question is open');
  await risk.locator('[data-testid=confirm-item]').click(); await page.waitForTimeout(900); check(await risk.evaluate((e) => e.classList.contains('done')) && await whole(), 'and after "Seen, keep it"');
  const first = await name();
  await page.locator('.rv.shut .rvline').nth(1).click(); await page.waitForTimeout(500);
  check(await open().count() === 1 && await name() !== first, 'a press on another line opens that one and closes the first'); const second = await name();
  await page.keyboard.press('Escape');
  // ---- an answer brings up the next one by itself: no press more than when all stood open
  let presses = 0; const seen = [];
  for (; presses < 40 && await open().count() && await page.locator('.rv.now [data-testid=review-item], .rv.now.req, .rv.now[data-open=true]').count(); presses++) {
    for (const g of await page.locator('.rv.now .eyes:visible').all()) if (!await g.locator('[aria-pressed=true]').count()) await g.locator('button').first().click();      // an eye nobody said: chosen here
    const was = await name(), all = page.locator('.rv.now .acts button:not([disabled]):visible, .rv.now .dxrow:visible'), b = seen.at(-1) === was ? all.last() : all.first(); if (!await b.count()) break;      // pressed before and still asked ("Edit below" only goes to the field): then its last answer
    seen.push(was); await b.click(); await page.waitForTimeout(700);
    check(await open().count() <= 1, `"${was.slice(0, 50)}" answered: at most one is open, and it came up by itself`);
    if (await page.getByTestId('ready').count() || presses > 25) break;
  }
  check(new Set(seen).size >= 3 && seen.includes(second), `${new Set(seen).size} questions came up one after the other, ${presses + 1} presses`);
  await shot(page, '3_answered');

  // ---- a plain visit: ready without a question, one button
  const E2 = (await api('/encounters', { token: prov, body: { patient_id: P } })).encounter_id;
  await page.goto(`${WEB}/visit?id=${E2}`); await page.waitForSelector('#tx'); await page.waitForTimeout(500);
  await page.fill('#tx', 'Cornea clear both eyes. Lens clear both eyes. Assessment: dry eye both eyes. Plan: warm compresses. Return in 6 months.'); await page.click('[data-testid=structure]');
  await page.waitForSelector('[data-testid=ready]'); check(/H04\.123/.test(await page.getByTestId('note').innerText()), 'the dictated dry eye has its code: no question at all'); await still(); await page.waitForTimeout(700);
  atMost((await boxed(page)).filter((x) => !/^✓/.test(x)), 2, 'a note that can be signed'); await shot(page, '4_ready');
  await page.getByTestId('review-sign').click(); await windowReady(page);
  atMost(await boxed(page, '[data-testid=sign-dialog]'), 1, 'the signing window'); await shot(page, '5_signing'); await page.click('[data-testid=confirm-sign]'); await page.waitForSelector('[data-testid=action-signed]');
  await page.waitForTimeout(600); atMost(await boxed(page), 1, 'a signed visit'); await shot(page, '6_signed');

  // ---- the chart and the pictures
  await page.goto(`${WEB}/patient?id=${P}`); await page.waitForSelector('[data-testid=doctor-chart]'); await page.waitForTimeout(600);
  atMost(await boxed(page), 1, "the patient's chart"); await shot(page, '7_chart');
  await page.getByRole('button', { name: 'Edit allergies, medications and problems' }).click(); await page.waitForTimeout(300); atMost(await boxed(page), 1, 'the chart while its lists are edited'); await shot(page, '8_chart_edit');
  await page.getByRole('button', { name: 'Done editing allergies, medications and problems' }).click();
  await page.locator('[data-testid=fold-images] > summary').click(); const row = page.locator('.imaging .study').filter({ has: page.locator(`a[href*="${old}"]`) }); await row.waitFor();
  atMost(await boxed(page, '[data-testid=fold-images]'), 0, 'the list of images');
  await row.locator('.shead').click({ position: { x: 300, y: 8 } }); await row.locator('.tile img').waitFor(); check(await row.getByTestId('row-more').getAttribute('aria-expanded') === 'true', 'a press on the row shows its pictures');
  await page.waitForTimeout(500); await row.scrollIntoViewIfNeeded(); await shot(page, '9_images');
  await row.getByTestId('row-more').press('Enter'); check(!await row.locator('.tile').count(), 'its arrow closes it from the keyboard');
  await page.goto(`${WEB}/imaging?id=${old}`); await page.waitForSelector('.tile img'); await page.waitForTimeout(500); atMost(await boxed(page), 1, 'one scan in its viewer'); await shot(page, '10_viewer');
  await page.goto(`${WEB}/imaging?visit=${E}`); await page.waitForSelector('[data-testid=scan] img'); await page.waitForTimeout(500); atMost(await boxed(page), 1, "a visit's unread scans"); await shot(page, '11_reads');
  await browser.close(); console.log(`all ${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
