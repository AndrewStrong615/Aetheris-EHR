// Real-stack check of a practice with several offices (backend/app/offices.py, components/Offices.tsx): with one office nobody sees a word of it; the second one is added in Settings; booking knows the office from the
// doctor's day; a patient who stands at the wrong desk is asked about; whoever is not shown is counted; a drug comes only out of the refrigerator of this office. Made-up patients only.
// Run: E2E_REBUILD=1 E2E_SCRIPTS=offices_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { entry, more } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234';
const users = {}, secrets = {}, lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const psql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
function own(role, name) {   // a fresh copy of a seeded account with a known TOTP secret
  const email = `office-${crypto.randomBytes(3).toString('hex')}-${role}@demo.example`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  psql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
    SELECT clinic_id, ${lit(email)}, ${name ? lit(name) : 'full_name'}, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  secrets[email] = secret; return (users[role] ??= email) && email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
const signInApi = async (email) => { const r = await api('/auth/login', { body: { email, password: PASSWORD } }); return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token; };
const plus = (d, n) => { const x = new Date(`${d}T12:00:00Z`); x.setUTCDate(x.getUTCDate() + n); return x.toISOString().slice(0, 10); };
const shot = (page, name) => process.env.E2E_SHOTS && page.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png`, fullPage: true });

(async () => {
  const tag = Array.from(crypto.randomBytes(4), (b) => 'abcdefghijklmnop'[b % 16]).join(''), docName = 'Dr. Ortmann ' + tag;
  const docMail = own('provider', docName), admin = own('admin'), deskMail = own('frontdesk'), techMail = own('technician');
  const desk = await signInApi(deskMail), boss = await signInApi(admin), tech = await signInApi(techMail), A = (await api('/providers', { token: desk })).find((d) => d.full_name === docName).user_id;
  let mon = new Date(Date.now() + 33 * 864e5).toISOString().slice(0, 10); while (new Date(`${mon}T12:00Z`).getUTCDay() !== 1) mon = plus(mon, 1);
  const holidays = (await api('/clinic/hours', { token: desk })).holidays.map((x) => x.day); while (holidays.some((x) => x >= mon && x <= plus(mon, 14))) mon = plus(mon, 7);
  psql("UPDATE appointments SET status = 'cancelled' WHERE status = 'scheduled'");
  const person = (first) => api('/patients?confirm_new=true', { token: desk, body: { first_name: first, last_name: `Ort${tag}${first.toLowerCase()}`, dob: '1950-01-02', phone: '214-555-0177' } });
  const anna = await person('Anna'), berta = await person('Berta'), carl = await person('Carl'), dora = await person('Dora');
  const at = (p) => psql(`SELECT coalesce(o.name, '-') FROM appointments a LEFT JOIN offices o USING (office_id) WHERE patient_id = '${p.patient_id}' AND status <> 'cancelled' ORDER BY a.created_at DESC LIMIT 1`);
  const until = async (f, want, msg) => { let is; for (let i = 0; i < 60; i++) { is = await f(); if (is === want) return check(true, msg); await new Promise((r) => setTimeout(r, 200)); } check(false, `${msg}: is "${is}", wanted "${want}"`); };

  const browser = await chromium.launch();
  const open = async (email, where, viewport = { width: 1366, height: 900 }) => {
    const page = await (await browser.newContext({ viewport, timezoneId: 'UTC', deviceScaleFactor: process.env.E2E_SHOTS ? 2 : 1 })).newPage(); page.setDefaultTimeout(15000);
    page.on('pageerror', (x) => { throw x; }); await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => u.pathname !== '/');
    await page.goto(WEB + where); return page;
  };
  try {
    // ---- 1. one office: nothing new anywhere
    const fd = await open(deskMail, '/patients'), when = fd.locator('input[type=datetime-local]'), box = fd.locator('[aria-label="Search patients"]');
    const ready = () => fd.getByTestId('patient-list').waitFor(), pick = async (p, day) => { await fd.goto(WEB + '/patients'); await ready(); await fd.fill('input[aria-label=Day]', day); if (!(await box.count())) await fd.click('button:has-text("+ Book")'); await box.fill(p.last_name); await fd.locator('.picker .li', { hasText: p.last_name }).click(); await fd.getByLabel('Provider').selectOption(A); };
    const timeSet = (v) => fd.waitForFunction((x) => document.querySelector('input[type=datetime-local]')?.value.startsWith(x) && !document.body.innerText.includes('Looking for the first'), v);
    await ready(); await pick(anna, mon); await timeSet(mon);
    check(await fd.getByTestId('office').count() === 0 && !/office/i.test(await fd.innerText('main')), 'one office: no word about offices on the list or in the booking form');
    await fd.locator('.card button.primary:text-is("Book")').click(); await until(() => at(anna), '-', 'and a booking needs none');

    // ---- 2. the administrator adds the second office and says who is where
    const ad = await open(admin, '/settings#offices'), line = ad.getByTestId('set-offices'), add = ad.getByTestId('add-office');
    await add.waitFor(); check((await line.innerText()).includes('One office.'), 'Settings says: one office'); await shot(ad, '1-settings-one-office');
    await add.getByLabel('What do you call the office you have now?').fill('Plano'); await add.getByLabel('Name, as patients call it').fill('Frisco'); await add.getByLabel('City').fill('Frisco');
    await add.getByRole('button', { name: 'Add this office' }).click(); await line.getByText('Frisco is added.').waitFor();
    check(at(anna) === 'Plano', 'what was booked before is in the office that was there before'); check(/Nobody has said yet/.test(await line.innerText()), 'who is where on which day is still open, and the line says so');
    const plan = ad.getByTestId('office-plan'); for (const [d, o] of [['Monday', 'Plano'], ['Tuesday', 'Plano'], ['Wednesday', 'Plano'], ['Thursday', 'Frisco'], ['Friday', 'Frisco']]) await plan.getByLabel(`${docName}, ${d}`).selectOption({ label: o });
    await plan.getByRole('button', { name: 'Save days' }).click(); await line.getByText('Booking knows the office').waitFor(); await shot(ad, '2-settings-two-offices');
    const offices = (await api('/clinic/offices', { token: desk })).offices, P = offices.find((o) => o.name === 'Plano').office_id, F = offices.find((o) => o.name === 'Frisco').office_id;
    await ad.goto(WEB + '/settings#closed'); const shut = ad.getByTestId('closure-form'); await shut.getByRole('option', { name: 'Only Frisco' }).waitFor({ state: 'attached' });
    await shut.getByLabel('Who').selectOption({ label: 'Only Frisco' }); await shut.getByLabel('From').fill(plus(mon, 4)); await shut.getByRole('button', { name: 'Add' }).click(); await ad.getByTestId('closure').getByText(/Frisco closed/).waitFor(); check(true, 'one office is closed on a day, the other one is not');

    // ---- 3. booking: the office comes from the doctor's day, a closed office is passed over
    await fd.goto(WEB + '/patients'); await ready(); const office = fd.locator('.card').getByTestId('office');
    await pick(berta, plus(mon, 3)); await timeSet(plus(mon, 3)); await until(() => office.evaluate((e) => e.selectedOptions[0].text), 'Frisco', 'Thursday: the form says Frisco by itself'); await shot(fd, '3-booking');
    await pick(berta, plus(mon, 4)); await timeSet(plus(mon, 7)); await until(() => office.evaluate((e) => e.selectedOptions[0].text), 'Plano', 'Friday is closed in Frisco: the first free time is Monday in Plano');
    await pick(berta, plus(mon, 3)); await timeSet(plus(mon, 3)); await until(() => office.evaluate((e) => e.selectedOptions[0].text), 'Frisco', 'back to Thursday'); await fd.locator('.card button.primary:text-is("Book")').click(); await until(() => at(berta), 'Frisco', 'booked there');

    // ---- 4. today: two desks, one patient at the wrong one
    const today = async (p, o, urgent) => { const a = await api('/appointments', { token: desk, body: { patient_id: p.patient_id, provider_id: A, starts_at: `${mon}T1${urgent ? 4 : 5}:00:00Z`, office_id: o, reason: 'pressure check' } }); psql(`UPDATE appointments SET starts_at = now() WHERE appointment_id = '${a.appointment_id}'`); return a; };
    await today(carl, F); await today(dora, F, true); await api(`/patients/${dora.patient_id}/calls`, { token: desk, body: { call_id: crypto.randomUUID(), said: 'call her daughter about the glasses', eye_problem: false } }).catch(() => {});
    await fd.goto(WEB + '/patients'); await ready(); await fd.locator('.ph').getByTestId('office').selectOption({ label: 'Plano' }); const far = fd.getByTestId('far'); await far.waitFor();
    check(!(await fd.getByTestId('patient-list').innerText()).includes(carl.last_name) && /not shown/.test(await far.innerText()), 'the desk in Plano does not see who is booked only in Frisco, and the page says that somebody is not shown'); await shot(fd, '4-desk-plano');
    await far.getByRole('button', { name: 'Show all offices' }).click(); await fd.getByText(carl.last_name).first().waitFor(); check(true, 'one press shows everybody');
    const row = fd.locator('.li', { hasText: carl.last_name }).first(); check((await row.innerText()).includes('Frisco'), 'and the row says that it is at another office');
    await fd.waitForTimeout(800); await row.getByRole('button', { name: /^Check in/ }).click(); const asks = fd.getByTestId('other-office'); await asks.waitFor();
    const visitOf = (p) => psql(`SELECT coalesce(max(o.name), '-') FROM encounters e JOIN offices o USING (office_id) WHERE patient_id = '${p.patient_id}'`);
    check(/booked at Frisco/.test(await asks.innerText()) && visitOf(carl) === '-', 'Carl stands at the wrong desk: said, and nothing is opened yet'); await shot(fd, '5-wrong-office');
    await asks.getByRole('button', { name: 'Yes, they are seen at Plano' }).click(); await until(() => visitOf(carl), 'Plano', 'they are seen here all the same: the visit is in Plano');

    // ---- 5. the technician: lists, a visit at the wrong office, the refrigerator of this office
    const EC = psql(`SELECT encounter_id FROM encounters WHERE patient_id = '${carl.patient_id}'`), EB = (await api('/encounters', { token: tech, body: { patient_id: dora.patient_id, provider_id: A, office_id: F } })).encounter_id;
    await api(`/patients/${carl.patient_id}/treatments`, { token: tech, body: { name: 'Intravitreal injection', eye: 'OD', drug: 'aflibercept 2 mg (Eylea)', done_on: plus(mon, -75) } });
    const tp = await open(techMail, '/stock'), rec = tp.getByTestId('receive'); await tp.getByRole('button', { name: 'Receive boxes' }).click();
    const put = async (o, lot, n) => { await rec.getByLabel('Drug', { exact: true }).fill('Eylea'); await rec.getByLabel('Lot', { exact: true }).fill(lot); await rec.getByLabel('Last day on the box').fill(plus(mon, 200)); await rec.getByLabel('How many').fill(n); await rec.getByRole('button', { name: 'Bought' }).click(); if (o) await rec.getByTestId('office').selectOption({ label: o }); await rec.locator('button.primary').click(); };
    await rec.getByTestId('office').waitFor(); check(await rec.getByTestId('office').inputValue() === '', 'whose refrigerator is asked, not guessed'); await put('Plano', '5501', '3'); await tp.getByText('on the shelf in Plano, 3 left now').waitFor(); await put('Frisco', '7702', '2'); await tp.getByText('on the shelf in Frisco, 2 left now').waitFor();
    await rec.getByRole('button', { name: 'Close' }).click(); const shelf = (o) => tp.getByTestId('stock-row').filter({ hasText: `in ${o}` }); check(await shelf('Plano').count() === 1 && await shelf('Frisco').count() === 1, 'the same drug in two refrigerators is two rows');
    await shelf('Plano').getByTestId('row-more').click(); await shelf('Plano').getByRole('button', { name: 'Send to another office' }).click(); const send = tp.getByTestId('send-lot'); await send.getByLabel('To').selectOption({ label: 'Frisco' }); await send.getByLabel('How many').fill('1'); await shot(tp, '6-stock'); await send.getByRole('button', { name: 'Send' }).click();
    await tp.getByText('1 of lot 5501 is in Frisco now.').waitFor(); await until(async () => (await api('/stock', { token: tech })).products.map((p) => `${p.office} ${p.left}`).sort().join(), 'Frisco 3,Plano 2', 'sent: out of the one and into the other');
    await tp.goto(`${WEB}/intake?id=${EC}`); const out = tp.getByTestId('drug-out'); await out.getByRole('button', { name: 'Take out' }).click(); await out.getByRole('button', { name: 'Right eye' }).click(); await out.getByTestId('scan').waitFor();
    check(/5501/.test(await out.innerText()) && !/7702/.test(await out.innerText()), 'at the chair in Plano only what lies in Plano is offered'); await out.getByTestId('scan').fill('7702'); await out.getByTestId('scan').press('Enter'); await out.getByText('This box is counted in Frisco: lot 7702, not here.').waitFor(); check(true, 'a box of the other office that is scanned is not taken');
    await shot(tp, '7-take-out');
    await tp.goto(WEB + '/patients'); await tp.locator('.ph').getByTestId('office').selectOption({ label: 'Plano' }); await tp.getByTestId('far').waitFor(); await tp.reload(); await tp.getByTestId('far').waitFor(); check(true, 'the chosen office stays after a reload');
    await api(`/encounters/${EB}/findings`, { method: 'PUT', token: tech, body: { chief_complaint: 'sudden loss of vision, right eye' } }); await tp.reload(); await tp.locator('[data-group=first] .li', { hasText: dora.last_name }).waitFor({ timeout: 20000 }); check(true, 'somebody urgent at the other office stands on top here, too'); await shot(tp, '8-urgent-elsewhere');
    await more(tp, await entry(tp, 'wl-row', dora.last_name), /^.* is at Plano$/); await until(() => visitOf(dora), 'Plano', 'a visit that was opened at the wrong office is put right in the row');
    const ph = await open(techMail, '/patients', { width: 390, height: 844 }); await ph.locator('.ph').getByTestId('office').waitFor(); check(await ph.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'a phone: nothing is wider than the screen');
  } finally { await browser.close(); }
  console.log(`\nPASS offices_real (${count} checks)`);
})().catch((e) => { console.error(e); process.exit(1); });
