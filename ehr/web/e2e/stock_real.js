// The injection drug stock on the REAL stack (next start + FastAPI + PostgreSQL; run by e2e/real_stack.sh; app/stock.py, app/stock_routes.py).
// Boxes are scanned in, one is taken out at the chair, the physician's one press on the drug carries its lot into the note, the count follows, and what nobody settled is asked. Made-up patients only.
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const crypto = require('crypto'), fs = require('fs');
const { freshCode } = require('./totp'), { entry, more, windowReady, pressSign } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234';
let count = 0; const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, secrets = {}, users = {};
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret
  if (!users[seeded]) {
    const email = `st-${crypto.randomBytes(3).toString('hex')}-${seeded}`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
async function api(p, { method, body, token, raw, type } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body || raw ? 'POST' : 'GET'), headers: { 'content-type': raw ? type ?? 'application/octet-stream' : 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: raw ?? (body ? JSON.stringify(body) : undefined) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded), r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}
async function signIn(browser, seeded, viewport) {
  const page = await (await browser.newContext({ viewport, deviceScaleFactor: process.env.E2E_SHOTS ? 2 : 1 })).newPage(); page.setDefaultTimeout(15000);
  page.on('pageerror', (e) => { throw e; }); page.on('dialog', (d) => { page.asked = d.message(); return d.dismiss().catch(() => {}); });   // "leave?" -> stay
  await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', own(seeded)); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[own(seeded)])); await page.click('button:has-text("Sign in")');
  await page.waitForURL((u) => !u.pathname.match(/^\/?$/)); return page;
}
const shot = async (p, name) => { if (process.env.E2E_SHOTS) { fs.mkdirSync(process.env.E2E_SHOTS, { recursive: true }); await p.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png` }); } };
const day = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10), yy = (d) => d.slice(2).replace(/-/g, '');
const gtin = (() => { const g = '0036175500502'; return g + (10 - [...g].reduce((n, c, i) => n + Number(c) * (i % 2 ? 1 : 3), 0) % 10) % 10; })();
const code = (lot, until) => `(01)${gtin}(17)${yy(until)}(10)${lot}`;

(async () => {
  const browser = await chromium.launch(), tech = await apiLogin('technician@demo.example'), doc = await apiLogin('provider@demo.example');
  const last = 'Stock' + crypto.randomBytes(3).toString('hex'), BOX = 'A' + crypto.randomBytes(2).toString('hex').toUpperCase(), SOON = 'B' + crypto.randomBytes(2).toString('hex').toUpperCase();
  const patient = async (first_name, allergy) => { const p = (await api('/patients?confirm_new=true', { token: doc, body: { first_name, last_name: last, dob: '1949-05-06' } })).patient_id;
    if (allergy) await api(`/patients/${p}/allergies`, { token: tech, body: { substance: allergy } });
    await api(`/patients/${p}/treatments`, { token: tech, body: { name: 'Intravitreal injection', eye: 'OD', drug: 'aflibercept 2 mg (Eylea)', done_on: day(-40) } }); return p; };
  const visit = async (patient_id) => (await api('/encounters', { token: doc, body: { patient_id } })).encounter_id;
  const A = await patient('Ines'), B = await patient('Otto', 'aflibercept'), C = await patient('Vera'), EA = await visit(A), EB = await visit(B), EC = await visit(C);
  const left = async (lot) => (await api('/stock', { token: tech })).products.flatMap((p) => p.lots).find((l) => l.lot === lot)?.left;

  // ---- 1. nothing in the stock: nobody sees a word about it at the chair
  const page = await signIn(browser, 'technician@demo.example', { width: 1180, height: 820 });
  await page.goto(`${WEB}/intake?id=${EA}`); await page.getByTestId('intake-save').waitFor(); await page.waitForTimeout(800);
  check(await page.getByTestId('drug-out').count() === 0, 'a clinic that keeps no stock sees nothing of it at the chair');

  // ---- 2. boxes are scanned in
  await page.getByRole('link', { name: 'Drug stock' }).first().click(); await page.getByRole('button', { name: 'Receive boxes' }).click();
  const form = page.getByTestId('receive'), scan = async (root, t) => { await root.getByTestId('scan').fill(t); await root.getByTestId('scan').press('Enter'); };
  await scan(form, code(BOX, day(200)));
  check(await form.getByLabel('Lot', { exact: true }).inputValue() === BOX && await form.getByLabel('Last day on the box').inputValue() === day(200), 'a scan fills in the lot and the last day');
  check(/Please type which drug it is/.test(await form.innerText()), 'the drug of a code nobody has seen yet is asked, never guessed');
  await form.getByLabel('Drug', { exact: true }).fill('Eylea'); await scan(form, code(BOX, day(200))); await scan(form, code(BOX, day(200)));
  check(await form.getByLabel('How many').inputValue() === '3', 'three boxes of one lot are three scans');
  await scan(form, code(SOON, day(12))); check(/another lot/.test(await form.innerText()) && await form.getByLabel('Lot', { exact: true }).inputValue() === BOX, 'a box of another lot never changes the one that is not saved yet');
  await form.getByRole('button', { name: 'Put 3 doses on the shelf' }).click(); await form.getByText('Choose who paid').waitFor();
  check(await left(BOX) === undefined, 'who paid is never answered in advance: nothing is stored before somebody says it');
  await shot(page, 'stock_receive');
  await form.getByRole('button', { name: 'Bought' }).click(); await form.getByRole('button', { name: 'Put 3 doses on the shelf' }).click(); await page.getByText('on the shelf, 3 left now').waitFor();
  await scan(form, code(SOON, day(12))); check(/aflibercept/.test(await form.getByLabel('Drug', { exact: true }).inputValue()), 'the next scan of this drug knows its name');
  await form.getByRole('button', { name: 'Bought' }).click(); await form.getByRole('button', { name: 'Put it on the shelf' }).click(); await page.getByText('on the shelf, 1 left now').waitFor();
  await form.getByRole('button', { name: 'Close' }).click();
  const row = page.getByTestId('stock-row').filter({ hasText: 'Eylea' });
  check(/4\s*left/.test(await row.innerText()) && new RegExp(`1 of lot ${SOON} ends on`).test(await row.innerText()), 'one row per drug, and it names the lot that ends soon');
  await row.getByTestId('row-more').click(); await row.getByTestId('lot').first().waitFor(); await shot(page, 'stock_page');
  check((await row.getByTestId('lot').first().innerText()).includes(SOON), 'the lot that ends first stands first');

  // ---- 3. at the chair: one box for one eye
  await page.goto(`${WEB}/intake?id=${EA}`); const out = page.getByTestId('drug-out'); await out.getByRole('button', { name: 'Take out' }).click();
  check(await out.getByTestId('scan').count() === 0 && await out.locator('[aria-pressed=true]').count() === 0, 'no eye is assumed: the box comes after it');
  await out.getByRole('button', { name: 'Right eye' }).click(); await out.getByTestId('scan').waitFor(); await shot(page, 'stock_take_out');
  await scan(out, code(BOX, day(200))); await out.getByTestId('drawn').waitFor();
  check(new RegExp(`Eylea.*lot ${BOX}`, 's').test(await out.innerText()) && await left(BOX) === 2, 'scanned at the chair: out for the right eye, and two are left');
  await page.waitForTimeout(800); await out.getByRole('button', { name: /^Put back/ }).click(); await out.getByText('Back on the shelf.').waitFor(); check(await left(BOX) === 3, 'put back: three again'); await page.waitForTimeout(800);
  await out.getByRole('button', { name: 'Take out' }).click(); await out.getByRole('button', { name: 'Right eye' }).click(); await out.getByRole('button', { name: new RegExp(`lot ${BOX}`) }).click(); await out.getByTestId('drawn').waitFor(); await shot(page, 'stock_taken');
  await page.goto(`${WEB}/intake?id=${EB}`); await out.getByRole('button', { name: 'Take out' }).click(); await out.getByRole('button', { name: 'Left eye' }).click(); await out.getByRole('button', { name: new RegExp(`lot ${BOX}`) }).click();
  await out.getByTestId('drawn').waitFor(); check(/Ask the doctor before it is given.*aflibercept/is.test(await out.innerText()), 'the patient is allergic to it: the technician hears it while the box is in the hand'); await shot(page, 'stock_allergy');

  // ---- 4. the doctor: what lies there is the first button, one press, and its lot goes along
  const sign = async (E, press) => {
    await api(`/encounters/${E}/process`, { token: doc, body: { transcript: 'Macula subretinal fluid OD. Assessment: wet AMD OD. Intravitreal injection given OD today, tolerated well. Plan: return in 6 weeks.' } });
    await d.goto(`${WEB}/visit?id=${E}`); await d.waitForSelector('[data-testid=done-today]');
    for (let i = 0; i < 60; i++) { const o = d.locator('[data-testid=review-item][data-open=true] [data-testid=confirm-item]'); if (!await o.count()) break; await o.first().click({ timeout: 1000 }).catch(() => {}); await d.waitForTimeout(150); }
    await d.locator('[data-testid=review-sign]:not([disabled])').click(); await windowReady(d); await press();
    await pressSign(d); await d.waitForSelector('[data-testid=action-signed]');
  };
  const d = await signIn(browser, 'provider@demo.example', { width: 1440, height: 900 });
  await sign(EA, async () => {
    const ask = d.getByTestId('ask-drug-OD'), first = ask.getByRole('button').first(); await ask.waitFor();
    check(new RegExp(`lot ${BOX}`).test(await ask.innerText()) && /Eylea/.test(await first.innerText()) && await ask.locator('[aria-pressed=true]').count() === 0, 'the box that was taken out is the first button, and nothing is chosen'); await shot(d, 'stock_signing');
    check(await ask.getByRole('button', { name: /Eylea/ }).count() === 1, 'one drug is one button, whatever it was called last time'); await first.click(); await ask.locator('[aria-pressed=true]').waitFor();
  });
  check(new RegExp(`Eylea[\\s\\S]*${BOX}`).test(await d.getByTestId('signed-treatment').innerText()) && await left(BOX) === 1, 'signed: the note holds drug and lot, and the count stays right without anybody typing');
  const got = await api(`/stock/given?lot_id=${(await api('/stock', { token: tech })).products[0].lots.find((l) => l.lot === BOX).lot_id}`, { token: tech });
  check(got.length === 1 && got[0].patient_id === A && got[0].eye === 'OD', 'who got this lot can be looked up');

  // ---- 5. nobody took a box out, and one that is not in the note: asked once, on the patient's own row
  await sign(EC, async () => { await d.getByTestId('ask-drug-OD').getByRole('button', { name: /Eylea/ }).first().click(); });
  await api(`/encounters/${EB}/cancel`, { token: doc, body: { reason: 'left without an injection', seen: [] } }).catch(async () => api(`/encounters/${EB}/cancel`, { token: doc, body: { reason: 'left without an injection' } }));
  await page.goto(`${WEB}/patients`);
  const box = await entry(page, 'box-row', `${last}, Vera`); check(/which box was used/.test(await box.innerText()), 'an injection whose box nobody named is asked about'); await more(page, box, `Lot ${SOON}`); await page.getByText(`lot ${SOON}.`).waitFor();
  const dose = await entry(page, 'dose-row', `${last}, Otto`); check(/What became of it/.test(await dose.innerText()), 'so is a dose whose visit was cancelled'); await shot(page, 'stock_asked'); await more(page, dose, 'Back on the shelf'); await page.getByText('back on the shelf.').waitFor();
  check(await left(SOON) === 0 && await left(BOX) === 2 && await page.getByTestId('box-row').count() + await page.getByTestId('dose-row').count() === 0, 'answered: the counts are right and nothing is left to ask');

  // ---- 6. a count that is not what the list says, and a lot corrected
  await page.goto(`${WEB}/stock`); await row.getByTestId('row-more').click(); const lot = row.getByTestId('lot').filter({ hasText: BOX });
  await lot.getByRole('button', { name: 'Count' }).click(); await lot.getByLabel('How many are there?').fill('1'); await lot.getByLabel(/Why is it another number/).fill('one broke'); await lot.getByRole('button', { name: 'Save' }).click(); await page.getByText(`Lot ${BOX}: 1 left.`).waitFor();
  check(await left(BOX) === 1, 'counted by hand, with the reason');
  await lot.getByRole('button', { name: 'Who got it' }).click(); await lot.getByText(`${last}, Ines`).waitFor(); await shot(page, 'stock_who');
  check(/on the claim|biller is asked|on no claim/.test(await lot.innerText()), 'and what became of it on the claim');
  await browser.close(); console.log(`\n${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
