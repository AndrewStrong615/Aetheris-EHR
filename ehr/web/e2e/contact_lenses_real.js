// Contact lenses on the REAL stack (backend/app/contact_lens_routes.py, migration 076; components/encounter/ContactLenses.tsx, app/contacts): laptop, tablet and phone.
//  L1 a visit that has nothing to do with contact lenses shows nothing of them; the menu beside the name opens the form, and an open form holds the signature
//  L2 trial lenses: a lens of one size brings it along, the same lens for the left eye comes without its power, the wrong sign is read once more
//  L3 signed: they are no prescription and nothing prints; made the prescription with one press and one look; the paper; the medication of the visit page is untouched
//  L4 corrected after signing (a reason), withdrawn; the front desk reads and prints, and has no button that writes
//  L5 the next visit: one line with "Renew", filled in from the old ones with their day, the signing window names them
// Run: E2E_REBUILD=1 E2E_SCRIPTS=contact_lenses_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { pressSign, inMenu, visitScreen } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim(), flat = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();
const secrets = {};
function person(role) {
  const email = `cl-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit('Lens ' + role)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: body ? 'POST' : 'GET', headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}

(async () => {
  const mail = { provider: person('provider'), frontdesk: person('frontdesk') }, T = {};
  for (const r in mail) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  const browser = await chromium.launch(), errs = [];
  const open = async (role, viewport) => { const p = await (await browser.newContext({ viewport, hasTouch: viewport.width < 900, timezoneId: 'UTC', deviceScaleFactor: SHOTS ? 2 : 1 })).newPage(); p.setDefaultTimeout(15000); p.on('pageerror', (e) => errs.push(`${role}: ${e.message}`)); p.on('dialog', (d) => d.accept());
    await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")');
    await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.click('button:has-text("Sign in")'); await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); return p; };
  const desk = await open('frontdesk', { width: 1366, height: 900 });
  for (const [size, viewport] of [['laptop', { width: 1366, height: 900 }], ['tablet', { width: 820, height: 1180 }], ['phone', { width: 390, height: 844 }]]) {
    console.log('--- ' + size);
    const last = 'Lenses' + Array.from(crypto.randomBytes(5), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join('');
    const pid = (await api('/patients?confirm_new=true', { token: T.frontdesk, body: { first_name: 'Cora', last_name: last, dob: '1994-05-06', insurance_payer_id: 'DEMO1', insurance_member_id: 'M7' } })).patient_id;
    const visit = async (say) => { const e = (await api('/encounters', { token: T.provider, body: { patient_id: pid } })).encounter_id; await api(`/encounters/${e}/process`, { token: T.provider, body: { transcript: say } }); return e; };
    const p = await open('provider', viewport), t = (id) => p.getByTestId(id), box = (k, eye) => p.getByLabel(`${k}, ${eye} eye`, { exact: true });
    const shot = async (n) => { if (SHOTS) { await p.waitForTimeout(300); await p.screenshot({ path: `${SHOTS}/lenses_${n}_${size}.png`, fullPage: true }); } };
    const go = async (e) => { await p.goto(`${WEB}/visit?id=${e}`); check(await visitScreen(p) === 'workspace', 'the new visit screen'); };
    const sign = async (look) => { await p.waitForFunction(() => document.querySelector('[data-testid=dx-offer]') || document.querySelector('[data-testid=review-sign]:not(:disabled)')); if (await t('dx-offer').count()) await t('dx-offer').first().click(); await p.waitForFunction(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; }); await t('review-sign').click(); await t('sum-lenses').waitFor(); await look(flat(await t('sum-lenses').innerText())); await pressSign(p); await t('signed-note').waitFor(); };
    const wide = async (what) => { const o = await t('contact-lenses').evaluate((x) => x.scrollWidth - x.clientWidth); check(o <= 1, `${what}: nothing sticks out (${o})`); };
    const rows = () => sql(`SELECT string_agg(coalesce(to_char((od->>'sph')::numeric, 'FM90.00'), '-') || ' ' || coalesce(to_char((os->>'sph')::numeric, 'FM90.00'), '-') || ' ' || final || ' ' || withdrawn, ', ' ORDER BY r.created_at) FROM prescriptions r JOIN encounters e USING (encounter_id) WHERE e.patient_id = '${pid}'`);

    // ---- L1
    let E = await visit('Cornea clear both eyes. Assessment: myopia, both eyes. Plan: return in 1 year.'); await go(E); await t('note').waitFor(); await p.waitForLoadState('networkidle');
    check(await t('contact-lenses').count() === 0, 'nothing about contact lenses on an ordinary visit');
    await inMenu(p, 'visit-menu', 'lenses-open'); await t('lenses-form').waitFor(); check(await t('lenses-save').isDisabled(), 'the menu opens the empty form'); if (await t('dx-offer').count()) await t('dx-offer').first().click();
    await t('lenses-trial').click(); check(await t('lenses-trial').getAttribute('aria-pressed') === 'true' && await t('lenses-rx').getAttribute('aria-pressed') === 'false', 'trial or prescription is chosen, never filled in');
    check(!(await t('review-sign').isVisible()) || await t('review-sign').isDisabled(), 'an open form holds the signature');

    // ---- L2
    await box('Lens', 'right').fill('Biofinity'); check(await box('Base curve', 'right').inputValue() === '8.6' && await box('Diameter', 'right').inputValue() === '14.0', 'a lens of one size brings its size'); await box('Power', 'right').fill('-3.25');
    await t('lenses-same').click(); check(await box('Lens', 'left').inputValue() === 'Biofinity' && await box('Power', 'left').inputValue() === '', 'the same lens for the left eye, without a power');
    await box('Power', 'left').fill('3.00'); await t('lenses-save').click(); await t('lenses-err').waitFor(); check(/say plus or minus/.test(await t('lenses-err').innerText()), 'a power without its sign is not saved: ' + flat(await t('lenses-err').innerText()));
    await box('Power', 'left').fill('+3.00'); await t('lenses-save').click(); await t('lenses-look').waitFor(); check(/plus and the other minus/.test(await t('lenses-look').innerText()) && !rows(), 'plus in one eye and minus in the other is read once more, and nothing is stored'); await wide('the form'); await shot('form');
    await box('Power', 'left').fill('-3.00'); await t('lenses-save').click(); await t('lenses-change').waitFor(); check(rows() === '-3.25 -3.00 false false' && /no prescription/.test(await t('lenses-worth').innerText()), 'trial lenses are on file, and are no prescription');
    await p.reload(); await t('lenses-change').waitFor(); await p.waitForFunction(() => document.querySelector('[data-testid=dx-offer]') || document.querySelector('[data-testid=review-sign]'));      // kept on the server

    // ---- L3
    await sign(async (x) => check(/OD.*-3\.25.*OS.*-3\.00/.test(x) && await p.getByText('Contact lenses to try', { exact: true }).count() === 1, 'the signing window names them: ' + x));
    await t('lenses-final').waitFor(); check(await t('lenses-print').count() === 0, 'trial lenses do not print'); await shot('tried');
    await t('lenses-final').click(); check(await box('Power', 'right').inputValue() === '-3.25' && await t('lenses-rx').getAttribute('aria-pressed') === 'true', 'one press makes them the prescription, every number in sight'); await t('lenses-save').click(); await t('lenses-print').waitFor();
    check(rows() === '-3.25 -3.00 false false, -3.25 -3.00 true false' && /good until/.test(await t('lenses-worth').innerText()), 'the prescription stands beside the trial, one year good'); await shot('prescribed');
    await t('lenses-print').click(); await p.waitForURL(/\/contacts/); await t('contacts-sheet').waitFor(); const paper = flat(await t('contacts-sheet').innerText()); check(/Cora Lenses/.test(paper) && /Right eye Biofinity 8\.6 14\.0 -3\.25/.test(paper) && /Left eye Biofinity 8\.6 14\.0 -3\.00/.test(paper) && /Good until/.test(paper) && /I was given a copy/.test(paper), 'the paper holds both eyes, the day it ends and the slip'); await shot('paper');

    // ---- L4
    await go(E); await t('lenses-change').click(); await box('Power', 'left').fill('-3.25'); check(await t('lenses-save').isDisabled(), 'a correction needs its reason'); await t('lenses-reason').fill('typing mistake'); await t('lenses-save').click(); await p.waitForFunction(() => !document.querySelector('[data-testid=lenses-form]')); check(rows().endsWith('-3.25 -3.25 true false'), 'the corrected one counts, the old ones stay on file');
    {      // another window corrects them while the form is open here: its numbers are not written over with the older ones in the boxes
      await t('lenses-change').click(); await box('Power', 'right').waitFor(); await p.waitForTimeout(5200);      // (coming back to the window looks again after 5 s)
      const was = (await api(`/patients/${pid}/contact-lenses?visit=${E}`, { token: T.provider })).rows[0].rx_id, b = { brand: 'Biofinity', bc: '8.6', dia: '14.0' };
      await api(`/encounters/${E}/contact-lenses`, { token: T.provider, body: { was, act: 'write', final: true, reason: 'other window', od: { ...b, sph: '-3.75' }, os: { ...b, sph: '-3.25' }, replacement: 'month' } });
      await p.evaluate(() => window.dispatchEvent(new Event('focus'))); await t('lenses-moved').waitFor(); await box('Power', 'left').fill('-4.00'); await t('lenses-reason').fill('mine');
      check(await t('lenses-save').isDisabled(), 'changed in another window meanwhile: nothing can be saved over it'); await t('lenses-cancel').click(); await t('lenses-change').click(); check(await box('Power', 'right').inputValue() === '-3.75', 'begun again, it starts from the other window\'s numbers');
      await box('Lens', 'right').fill('MyDay'); check(await box('Diameter', 'right').inputValue() === '14.2' && await box('Base curve', 'right').inputValue() === '8.4', 'another lens does not keep the sizes of the old one'); await t('lenses-cancel').click();
    }
    await desk.goto(`${WEB}/patient?id=${pid}`); const d = desk.getByTestId('contact-lenses'); await d.waitFor(); check(/Biofinity -3\.75/.test(flat(await d.innerText())) && await d.getByTestId('lenses-print').count() === 1 && await d.locator('[data-testid=lenses-change], [data-testid=lenses-withdraw], [data-testid=lenses-write]').count() === 0, 'the front desk reads and prints them, and can change nothing'); if (SHOTS) await desk.screenshot({ path: `${SHOTS}/lenses_desk_${size}.png`, fullPage: true });

    // ---- L5
    E = await visit('Cornea clear both eyes. Assessment: myopia, both eyes. Plan: return in 1 year.'); await go(E); await t('lenses-renew').waitFor(); check(await t('lenses-form').count() === 0 && /Prescribed on/.test(flat(await t('contact-lenses').innerText())), 'at the next visit one line says what they wear'); await wide('the line'); await shot('renew');
    await t('lenses-renew').click(); check(/Check every number/.test(await t('lenses-from').innerText()) && await box('Power', 'left').inputValue() === '-3.25', 'filled in from the old ones, and it says so'); await box('Power', 'right').fill('-3.50'); await t('lenses-save').click(); await t('lenses-change').waitFor();
    check(/counts once the visit is signed/.test(await t('lenses-worth').innerText()), 'it counts from the signature on'); await sign(async (x) => { check(/OD.*-3\.50.*-3\.25/.test(x), 'the signing window names the prescription: ' + x); await shot('signing'); });
    await t('lenses-withdraw').click(); await p.getByLabel('Why does this prescription not count any more?').fill('red eyes'); await t('lenses-withdraw-yes').click(); await p.waitForFunction(() => document.querySelector('[data-testid=lenses-worth]')?.textContent === 'withdrawn'); check(await t('lenses-print').count() === 0, 'withdrawn: nothing prints any more');
    await p.goto(`${WEB}/contacts?id=${E}`); await p.getByText(/withdrawn/).first().waitFor(); check(await p.getByRole('button', { name: 'Print' }).count() === 0, 'its page says so and prints nothing');
    await p.goto(`${WEB}/patient?id=${pid}`); await t('contact-lenses').waitFor(); await shot('chart'); await p.context().close();
  }
  check(!errs.length, 'no script errors ' + errs.join('; ')); await browser.close(); console.log('all good');
})().catch((e) => { console.error(e); process.exit(1); });
