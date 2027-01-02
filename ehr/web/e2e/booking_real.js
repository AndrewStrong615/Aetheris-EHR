// Real-stack check of booking by kind of visit, of the week above the patient list, and of the waiting list: a time pressed in the week, the length that follows from the reason,
// a booking opened from the week, somebody who would like to come sooner and gets the time another patient gave back, a booking dragged to another day, the doctor's view, a phone.
// Made-up patients only. Run: E2E_REBUILD=1 E2E_SCRIPTS=booking_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234';
const users = {}, secrets = {}, lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const psql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
let count = 0;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
function own(role, name) {   // a fresh copy of a seeded account with a known TOTP secret
  const email = `booking-${crypto.randomBytes(3).toString('hex')}-${role}@demo.example`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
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
const shot = (page, name) => process.env.E2E_SHOTS && page.screenshot({ path: `${process.env.E2E_SHOTS}/booking-${name}.png`, fullPage: true });

(async () => {
  const tag = Array.from(crypto.randomBytes(4), (b) => 'abcdefghijklmnop'[b % 16]).join(''), name = 'Dr. Week ' + tag, docMail = own('provider', name), deskMail = own('frontdesk');
  const desk = await signInApi(deskMail), A = (await api('/providers', { token: desk })).find((d) => d.full_name === name).user_id;
  let mon = new Date(Date.now() + 33 * 864e5).toISOString().slice(0, 10); while (new Date(`${mon}T12:00Z`).getUTCDay() !== 1) mon = plus(mon, 1);
  const holidays = (await api('/clinic/hours', { token: desk })).holidays.map((x) => x.day); while (holidays.some((x) => x >= mon && x <= plus(mon, 14))) mon = plus(mon, 7);
  psql("UPDATE appointments SET status = 'cancelled' WHERE status = 'scheduled' AND starts_at >= now(); DELETE FROM freed_times");
  const person = (first) => api('/patients?confirm_new=true', { token: desk, body: { first_name: first, last_name: `Woche${tag}${first.toLowerCase()}`, dob: '1950-01-02', phone: '214-555-0188' } });
  const anna = await person('Anna'), berta = await person('Berta'), carl = await person('Carl');
  const row = (p) => psql(`SELECT to_char(starts_at, 'YYYY-MM-DD"T"HH24:MI') || ' ' || coalesce(visit_type, '-') || ' ' || coalesce(minutes, 0) || ' ' || status || CASE WHEN sooner_since IS NULL THEN '' ELSE ' waits' END FROM appointments WHERE patient_id = '${p.patient_id}' ORDER BY created_at DESC LIMIT 1`);
  const until = async (p, want, msg) => { let is; for (let i = 0; i < 50; i++) { is = row(p); if (is === want) return check(true, msg); await new Promise((r) => setTimeout(r, 200)); } check(false, `${msg}: is "${is}", wanted "${want}"`); };
  await api('/appointments', { token: desk, body: { patient_id: berta.patient_id, provider_id: A, starts_at: `${plus(mon, 1)}T09:00:00Z`, reason: 'pressure check', visit_type: 'follow-up' } });

  const browser = await chromium.launch();
  const open = async (email, at) => {
    const page = await (await browser.newContext({ viewport: { width: 1366, height: 900 }, timezoneId: 'UTC', deviceScaleFactor: process.env.E2E_SHOTS ? 2 : 1 })).newPage(); page.setDefaultTimeout(15000);
    page.on('pageerror', (x) => { throw x; }); await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => u.pathname !== '/');
    await page.goto(WEB + at); return page;
  };
  // a place in the week: its day's column, the minutes from the top of the grid (the first hour shown is 9)
  const spot = async (page, day, t) => { const col = page.locator(`.wkcol[data-day="${day}"]`); await col.scrollIntoViewIfNeeded(); const top = Number((await page.locator('.wkaxis span').first().innerText()).match(/\d+/)[0]); return { col, position: { x: 30, y: ((Number(t.slice(0, 2)) - top) * 60 + Number(t.slice(3))) * 1.2 + 1 } }; };
  const block = (page, p) => page.getByTestId('week-booking').filter({ hasText: p.last_name });
  try {
    const page = await open(deskMail, '/patients'); page.on('dialog', (d) => d.accept());
    await page.getByRole('button', { name: 'Week', exact: true }).click(); await page.getByTestId('week').waitFor();
    await page.getByLabel('Day', { exact: true }).fill(mon); await block(page, berta).waitFor();
    check(await page.locator('.wkday[aria-pressed=true]').innerText().then((x) => /Mon/.test(x)), 'the week of the chosen day stands above its list');
    if (await page.locator('select[aria-label=Doctor]').count()) await page.selectOption('select[aria-label=Doctor]', { label: name }).catch(() => {});

    let s = await spot(page, plus(mon, 9 - 7), '10:00'); await s.col.click({ position: s.position });
    check(/10:00 AM/.test(await page.getByTestId('placed').innerText()), 'an empty place opens the booking with that time');
    await page.fill('input[aria-label="Search patients"]', anna.last_name); await page.locator('.picker .li').filter({ hasText: anna.last_name }).click();
    const when = page.locator('label.when input'), kind = page.getByTestId('kind'); await when.waitFor();
    if (!await page.getByLabel('Provider').inputValue()) await page.getByLabel('Provider').selectOption(A);
    await page.getByLabel('Reason').fill('Eylea, right eye');
    await page.waitForFunction(() => document.querySelector('[data-testid=kind]').value === 'injection'); check(/Injection, 15 min/.test(await kind.locator('option:checked').innerText()), 'the reason says which kind of visit it is, and how long it takes');
    check((await when.inputValue()).startsWith(`${plus(mon, 2)}T10:00`), 'the pressed time stands, nothing else is looked for');
    s = await spot(page, plus(mon, 2), '14:00'); await s.col.click({ position: s.position }); check((await when.inputValue()).startsWith(`${plus(mon, 2)}T14:00`), 'another place fills its time into the open form');
    await page.getByRole('checkbox', { name: /come sooner/ }).check(); await page.getByLabel('When could they come?').fill('mornings'); await shot(page, 'form');
    await page.locator('button.primary', { hasText: /^Book$/ }).click(); const reply = page.getByRole('button', { name: /Can wait/ });
    await Promise.race([reply.waitFor().then(() => reply.click()), page.getByText(/^Booked Woche/).waitFor()]).catch(() => {});
    await until(anna, `${plus(mon, 2)}T14:00 injection 15 scheduled waits`, 'booked with its kind, its length and the wish to come sooner');

    await block(page, anna).waitFor(); await page.getByLabel('Day', { exact: true }).fill(mon); await block(page, anna).click();
    const li = page.locator('[data-testid=booking]').filter({ hasText: anna.last_name }); await li.getByTestId('choices').getByText('Move', { exact: true }).waitFor();
    check(/Wants to come sooner: “mornings”/.test(await li.innerText()), 'a booking pressed in the week opens its row below'); await shot(page, 'week');
    check(await page.getByTestId('sooner-offer').count() === 0, 'nothing is offered while no time was given back');

    await block(page, berta).click(); const b = page.locator('[data-testid=booking]').filter({ hasText: berta.last_name }); await b.getByTestId('choices').getByText('Cancel', { exact: true }).click();
    const offer = page.getByTestId('sooner-offer').filter({ hasText: anna.last_name }); await offer.waitFor(); check(/9:00 AM.*is free again/.test(await offer.innerText()), 'the time that was given back is offered to who waits'); await shot(page, 'offer');
    await offer.getByRole('button', { name: /^Give/ }).click();
    await until(anna, `${plus(mon, 1)}T09:00 injection 15 scheduled`, 'one press moves the booking there, and the wait is over'); await offer.waitFor({ state: 'detached' });

    await api('/appointments', { token: desk, body: { patient_id: carl.patient_id, provider_id: A, starts_at: `${plus(mon, 1)}T11:00:00Z`, reason: 'visual field', visit_type: 'testing' } });
    await page.reload(); check(await page.getByTestId('week').waitFor().then(() => true), 'this computer remembers the week'); await page.getByLabel('Day', { exact: true }).fill(mon); await block(page, carl).waitFor();
    s = await spot(page, plus(mon, 3), '13:00'); await block(page, carl).dragTo(s.col, { sourcePosition: { x: 20, y: 1 }, targetPosition: s.position });
    await page.getByRole('heading', { name: /^Move:/ }).waitFor(); const to = await when.inputValue(); check(to.startsWith(`${plus(mon, 3)}T13:0`) || to.startsWith(`${plus(mon, 3)}T12:55`), `dragged: the form to move it has the new time (${to})`);
    check(row(carl).startsWith(`${plus(mon, 1)}T11:00`), 'nothing is moved before the button is pressed');
    await page.locator('button.primary', { hasText: /^Move$/ }).click(); await until(carl, `${to.slice(0, 16)} testing 30 scheduled`, 'moved, with its kind and length');

    const doc = await open(docMail, '/patients'); check(await doc.getByTestId('week').count() === 0, 'a doctor sees no bookings before asking');
    await doc.getByRole('button', { name: 'Schedule' }).click(); await doc.getByTestId('week').waitFor(); await doc.getByLabel('Day', { exact: true }).fill(mon); await block(doc, carl).waitFor(); check(true, '"Schedule" shows a doctor the week'); await shot(doc, 'doctor');
    await page.setViewportSize({ width: 390, height: 800 }); await page.waitForTimeout(300);
    check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'a phone shows one day, nothing stands out to the side'); await shot(page, 'phone');
  } finally { await browser.close(); }
  console.log(`booking_real: ${count} checks passed`);
})().catch((x) => { console.error(x.stack || x); process.exit(1); });
