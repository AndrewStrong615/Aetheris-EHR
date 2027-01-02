// The glasses shop on the REAL stack (next start + FastAPI + PostgreSQL; run by e2e/real_stack.sh; app/glasses_shop.py, app/glasses_shop_routes.py).
// Switched on in Settings; frames come in; a pair is ordered from the signed prescription and its sheet printed; exchanged lenses are noticed; the patient is told and picks them up;
// a prescription that the doctor corrects meanwhile stops the pair. Doctors see nothing of it. Made-up patients only.
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const crypto = require('crypto'), fs = require('fs');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS;
let count = 0; const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, secrets = {}, users = {};
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret
  if (!users[seeded]) {
    const email = `gs-${crypto.randomBytes(3).toString('hex')}-${seeded}`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded), r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}
async function signIn(browser, seeded, viewport) {
  const page = await (await browser.newContext({ viewport, deviceScaleFactor: SHOTS ? 2 : 1 })).newPage(); page.setDefaultTimeout(15000);
  page.on('pageerror', (e) => { throw e; }); page.on('dialog', (d) => { page.asked = d.message(); return d.dismiss().catch(() => {}); });   // "leave?" -> stay
  await page.addInitScript(() => { window.printed = 0; window.print = () => { window.printed++; }; });
  await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', own(seeded)); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
  await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[own(seeded)])); await page.click('button:has-text("Sign in")');
  await page.waitForURL((u) => !u.pathname.match(/^\/?$/)); return page;
}
const shot = async (p, name, fullPage) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await p.screenshot({ path: `${SHOTS}/${name}.png`, fullPage }); } };

(async () => {
  const browser = await chromium.launch(), doc = await apiLogin('provider@demo.example'), desk = await apiLogin('frontdesk@demo.example');
  const last = 'Lenses' + crypto.randomBytes(3).toString('hex');
  const patient = async (first_name) => { const patient_id = (await api('/patients?confirm_new=true', { token: desk, body: { first_name, last_name: last, dob: '1961-04-05', phone: '555-0177' } })).patient_id;
    return { patient_id, E: (await api('/encounters', { token: doc, body: { patient_id } })).encounter_id }; };
  const A = await patient('Ines'), B = await patient('Otto');
  // written straight into the database as signed: signing itself is tested in refraction_real.js
  const rx = ({ E }) => execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `BEGIN; SET LOCAL session_replication_role = replica;
    UPDATE encounters SET status = 'signed', signed_at = now() WHERE encounter_id = ${lit(E)};
    INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, expires_on, written_by, note_version) SELECT clinic_id, encounter_id, 'glasses', '{"sph": -2.25, "cyl": -0.5, "axis": 90, "add": 2.0}', '{"sph": -3.0, "add": 2.0}', current_date + 365, provider_id, 2 FROM encounters WHERE encounter_id = ${lit(E)}; COMMIT;`]);
  rx(A); rx(B);

  // ---- 1. off: nobody sees a word of it
  const page = await signIn(browser, 'frontdesk@demo.example', { width: 1280, height: 860 });
  await page.goto(`${WEB}/patient?id=${A.patient_id}`); await page.getByText('Ines').first().waitFor(); await page.waitForLoadState('networkidle');
  check(await page.getByTestId('glasses-line').count() === 0, 'a clinic without a shop sees nothing of it');
  const boss = await signIn(browser, 'admin@demo.example', { width: 1280, height: 860 }); await boss.goto(`${WEB}/settings#glasses`);
  await boss.getByRole('group', { name: 'Glasses shop' }).getByRole('button', { name: 'On' }).click(); await boss.getByText('On: 0 pairs on the way').waitFor(); await shot(boss, 'glasses_settings'); await boss.close();

  // ---- 2. frames come in
  await page.goto(`${WEB}/glasses?show=frames`); await page.getByRole('button', { name: 'Receive frames' }).click();
  const get = page.getByTestId('receive-frames'), scan = async (t) => { await get.getByTestId('scan').fill(t); await get.getByTestId('scan').press('Enter'); };
  await scan('70012345'); await get.getByText('A new frame').waitFor(); await get.getByLabel('Brand').fill('Madeup'); await get.getByLabel('Model').fill('Harbor'); await get.getByLabel('Color').fill('tortoise'); await get.getByLabel('Price').fill('149'); await scan('70012345');
  check(await get.getByLabel('How many').inputValue() === '2', 'two scans of one frame are two frames'); await shot(page, 'glasses_receive');
  await get.getByRole('button', { name: 'Put 2 frames on the shelf' }).click(); await page.getByText('on the shelf, 2 left now').waitFor();
  await scan('70012345'); check(await get.getByLabel('Model').inputValue() === 'Harbor', 'the next scan knows it'); page.once('dialog', () => {});
  await get.getByLabel('Barcode', { exact: true }).fill(''); for (const l of ['Brand', 'Model', 'Color', 'Price']) await get.getByLabel(l).fill(''); await get.getByLabel('How many').fill('1'); await get.getByRole('button', { name: 'Close' }).click();

  // ---- 3. the order, from the patient's page
  await page.goto(`${WEB}/patient?id=${A.patient_id}`); await page.getByRole('link', { name: 'Order glasses' }).click(); const form = page.getByTestId('glasses-form'); await form.waitFor();
  check((await form.getByTestId('rx-numbers').innerText()).replace(/\s+/g, ' ') === 'Right -2.25 -0.50 x 090 add +2.00 Left -3.00 sphere add +2.00', 'the numbers are the prescription\'s, nobody types them');
  check(await form.getByRole('group', { name: 'What for' }).locator('[aria-pressed=true]').count() === 0, 'what they are for is not chosen in advance');
  for (const b of ['Progressive', 'Plastic', 'Anti-reflective']) await form.getByRole('button', { name: b, exact: true }).click();
  await form.getByLabel('Pupil distance right').fill('31'); await form.getByLabel('Pupil distance left').fill('36'); await form.getByLabel('Height right').fill('18'); await form.getByLabel('Height left').fill('18');
  await form.getByTestId('find-frame').fill('harb'); await form.getByRole('button', { name: /Madeup Harbor tortoise, 2 left/ }).click(); await shot(page, 'glasses_order', true);
  await form.getByRole('button', { name: 'Order and print for the lab' }).click(); await form.getByTestId('glasses-look').getByText('differ by 5 mm').waitFor(); check(true, 'an odd pupil distance is read once more');
  await form.getByLabel('Pupil distance left').fill('30.5'); check(await form.getByTestId('glasses-look').count() === 0, 'a corrected number ends that question');
  await form.getByRole('button', { name: 'Order and print for the lab' }).click(); await page.waitForFunction(() => window.printed === 1);
  await page.emulateMedia({ media: 'print' }); const sheet = page.getByTestId('lab-sheet'); await sheet.waitFor(); const on = (await sheet.innerText()).replace(/\s+/g, ' ');
  check(/-2\.25 -0\.50 090 none \+2\.00 31\.0 mm 18\.0 mm/.test(on) && /-3\.00 none none none \+2\.00 30\.5 mm/.test(on) && /Madeup Harbor tortoise \(enclosed\)/.test(on) && /Progressive/.test(on), 'the sheet for the lab holds every number: ' + on.slice(0, 400)); await shot(page, 'glasses_sheet'); await page.emulateMedia({ media: null });
  const pair = page.getByTestId('pair').filter({ hasText: 'Ines' }); await pair.waitFor();
  const state = (is) => page.locator(`[data-testid=pair][data-state=${is}]`).filter({ hasText: 'Ines' }).waitFor();      // the list is read anew after the words of the press
  const left = async () => (await api('/frames', { token: desk }))[0].left; check(await left() === 1, 'the frame is off the shelf');

  // ---- 4. the lenses come: exchanged, then right
  await pair.getByRole('button', { name: /^They came/ }).click(); await pair.getByLabel(/^Right lens reads/).fill('-3.00 add 2.00'); await pair.getByLabel(/^Left lens reads/).fill('-2.25 -0.50 x 90 add 2.00');
  await pair.getByRole('button', { name: 'Compare and save' }).click(); await pair.getByTestId('lenses-differ').getByText('exchanged').waitFor(); await shot(page, 'glasses_exchanged');
  check((await pair.getAttribute('data-state')) === 'lab' && await pair.getByRole('button', { name: 'Keep them all the same' }).count() === 0, 'exchanged lenses are not filed as here, and nobody can keep them');
  await pair.getByLabel(/What is done about it/).fill('the lab swaps them'); await pair.getByRole('button', { name: 'Send them back' }).click(); await page.getByText('goes back to the lab').waitFor(); await page.waitForTimeout(750);
  await pair.getByRole('button', { name: /^They came/ }).click(); await pair.getByLabel(/^Right lens reads/).fill('-2.28 -0.50 x 92 add 2.00'); await pair.getByLabel(/^Left lens reads/).fill('-3.02 add 2.00'); await pair.getByRole('button', { name: 'Compare and save' }).click();
  await page.getByText('can be told').waitFor(); await state('came'); check(true, 'lenses within the tolerance are here');

  // ---- 5. the patient list says so, one press each
  await page.goto(`${WEB}/patients`); const row = page.locator('[data-testid=glasses-row]').filter({ hasText: 'Ines' }); await row.waitFor(); await shot(page, 'glasses_list');
  check(/They are here\. Tell the patient\./.test(await row.innerText()) && /555-0177/.test(await row.innerText()), 'the patient list names them, with the phone number');
  await page.waitForTimeout(750); await row.getByRole('button', { name: /^Told them/ }).click(); await row.waitFor({ state: 'detached' }); check(/1 pair on the way or ready/.test(await page.getByTestId('glasses-foot').innerText()), 'told: off the list, one line leads to the shop');
  await page.goto(`${WEB}/glasses`); await pair.getByRole('button', { name: /^Picked up/ }).click(); await page.getByText('picked up by').waitFor(); await page.getByText('Finished: 1').click(); await state('picked'); check(true, 'picked up: finished');

  // ---- 6. the doctor corrects a prescription while the glasses are made
  await page.goto(`${WEB}/glasses?for=${B.patient_id}`); await form.waitFor(); for (const b of ['Distance', 'Polycarbonate']) await form.getByRole('button', { name: b, exact: true }).click();
  await form.getByLabel('Pupil distance right').fill('31'); await form.getByLabel('Pupil distance left').fill('31'); await form.getByTestId('find-frame').fill('70012345'); await form.getByTestId('find-frame').press('Enter'); await form.getByRole('button', { name: 'Order and print for the lab' }).click(); await page.waitForFunction(() => window.printed > 0);
  execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `BEGIN; SET LOCAL session_replication_role = replica; INSERT INTO prescriptions (clinic_id, encounter_id, kind, od, os, expires_on, written_by, note_version, reason) SELECT clinic_id, encounter_id, 'glasses', '{"sph": -2.75, "add": 2.0}', os, expires_on, written_by, note_version, 'axis misread' FROM prescriptions WHERE encounter_id = ${lit(B.E)}; COMMIT;`]);
  const old = page.getByTestId('pair').filter({ hasText: 'Otto' }); await page.waitForTimeout(750); await old.getByRole('button', { name: /^(Show|Open|More).*order|order 1002/ }).first().click(); await old.getByRole('button', { name: 'Print for the lab' }).click();
  await page.getByText('Order 1002 is not printed. The doctor corrected').waitFor(); check(true, 'a page from before the correction prints nothing more');
  await page.goto(`${WEB}/patients`); const stop = page.locator('[data-testid=glasses-row]').filter({ hasText: 'Otto' }); await stop.getByText('stop. The doctor corrected').waitFor(); await shot(page, 'glasses_stop_list');
  await page.waitForTimeout(750); await stop.getByRole('button', { name: /^Open the (glasses )?order/ }).click(); const two = page.getByTestId('pair').filter({ hasText: 'Otto' }); await two.getByText('must not be used').waitFor(); await shot(page, 'glasses_stop');
  check(await two.getByRole('button', { name: 'Print for the lab' }).count() === 0 && await two.getByRole('button', { name: /^(Told|Picked)/ }).count() === 0, 'a pair from a corrected prescription cannot be printed, told or given out');
  await two.getByRole('button', { name: /^Order anew/ }).click(); await form.waitFor(); check(/-2\.75 sphere add \+2\.00/.test(await form.getByTestId('rx-numbers').innerText()) && await form.getByLabel('Pupil distance right').inputValue() === '31', 'ordered anew: the corrected numbers, everything else as it was');
  await form.getByRole('button', { name: 'Order and print for the lab' }).click(); await page.getByText('is saved. Nothing was sent').waitFor(); check(await left() === 0, 'the same frame goes over: it is counted once');
  await page.waitForFunction(() => /replaces order 1002/.test(document.querySelector('[data-testid=lab-sheet]')?.textContent ?? '')); check(true, 'the new sheet names the order that must not be made');

  // ---- 7. small screens; and the doctor sees nothing of it
  for (const [w, h] of [[834, 1194], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); await page.goto(`${WEB}/glasses`); await page.getByTestId('pair').first().waitFor(); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `nothing is wider than ${w} px`); await shot(page, `glasses_${w}`); }
  const dr = await signIn(browser, 'provider@demo.example', { width: 1280, height: 860 }); await dr.goto(`${WEB}/patient?id=${B.patient_id}`); await dr.getByText('Otto').first().waitFor(); await dr.waitForLoadState('networkidle');
  check(await dr.getByTestId('glasses-line').count() === 0, 'the doctor\'s chart is unchanged'); await dr.goto(`${WEB}/patients`); await dr.waitForLoadState('networkidle'); check(await dr.getByTestId('glasses-row').count() + await dr.getByTestId('glasses-foot').count() === 0, 'and so is the doctor\'s patient list');
  await browser.close(); console.log(`${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
