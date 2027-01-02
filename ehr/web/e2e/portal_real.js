// The patient's own page at home, on the REAL stack (backend/app/portal.py, migration 082; app/portal, components/PatientPortal). The patient's telephone is a browser of its own: nobody of the staff is signed in there.
//  P1 an administrator switches it on, the front desk invites on the patient's page; the message names nobody (the test sender writes it into a file)
//  P2 an unknown number hears the same as a known one; a wrong code opens nothing; the key is in a cookie that no script sees and that ends with the browser
//  P3 the physician releases one of two scans, with words; the patient sees that one and no other, and the picture really loads
//  P4 the questions: an allergy typed at home; a lost connection is said and made up for; a second tab takes over and the first one writes nothing any more; sent, and it stands at the front desk
//  P5 messages: worrying words are on the doctors' call list at once and the page says "call now"; a question waits at the front desk, a second desk's older page sends nothing, the answer is read; the bill says what the paper says
//  P6 signed out: reload and Back show nothing, the old key opens nothing; the patient's browser gets no page of the staff; the access is ended while the patient is signed in
const { chromium } = require('playwright');
const crypto = require('crypto'), fs = require('fs'), path = require('path'), zlib = require('zlib');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp'), { entry } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim();
const secrets = {}, letters = (n) => Array.from(crypto.randomBytes(n), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join('');
const number = '214555' + String(1000 + crypto.randomInt(9000)), OUTBOX = path.join(__dirname, '../../backend/outbox/portal.jsonl');      // other scripts write there, too: only what went to this number counts
const messages = () => (fs.existsSync(OUTBOX) ? fs.readFileSync(OUTBOX, 'utf8').split('\n').filter(Boolean).map((x) => JSON.parse(x)).filter((m) => m.to === number).map((m) => m.text) : []);
function person(role) {
  const email = `po-${letters(6)}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit('Portal ' + role)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token, raw } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body || raw ? 'POST' : 'GET'), headers: { 'content-type': raw ? 'image/png' : 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: raw || (body && JSON.stringify(body)) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}
/** A picture of one colour, no two alike. */
function png() {
  const w = 64, [r, g, b] = crypto.randomBytes(3), chunk = (t, d) => { const c = Buffer.concat([Buffer.from(t), d]), n = Buffer.alloc(4), s = Buffer.alloc(4); n.writeUInt32BE(d.length); s.writeUInt32BE(zlib.crc32(c)); return Buffer.concat([n, c, s]); }, head = Buffer.alloc(13);
  head.writeUInt32BE(w, 0); head.writeUInt32BE(w, 4); head.set([8, 2, 0, 0, 0], 8);
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', head), chunk('IDAT', zlib.deflateSync(Buffer.concat(Array.from({ length: w }, () => Buffer.concat([Buffer.from([0]), Buffer.concat(Array.from({ length: w }, () => Buffer.from([r, g, b])))]))))), chunk('IEND', Buffer.alloc(0))]);
}

(async () => {
  const mail = Object.fromEntries(['provider', 'frontdesk', 'technician', 'admin'].map((r) => [r, person(r)])), T = {};
  for (const r of ['provider', 'frontdesk', 'technician']) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  const doc = sql(`SELECT user_id FROM users WHERE email = ${lit(mail.provider)}`), last = 'Portal' + letters(5);
  const pid = (await api('/patients?confirm_new=true', { token: T.frontdesk, body: { first_name: 'Paula', last_name: last, dob: '1951-04-09', sex: 'F', phone: number } })).patient_id;
  const booking = (await api('/appointments?confirm_second=true', { token: T.frontdesk, body: { patient_id: pid, provider_id: doc, starts_at: new Date(Date.now() + 3 * 864e5).toISOString(), reason: 'SECRET glaucoma suspicion' } })).appointment_id;
  const scan = async (words) => { const s = await api(`/patients/${pid}/imaging`, { token: T.technician, body: { kind: 'fundus_photo', eye: 'OD' } }); await api(`/imaging/${s.study_id}/instances?eye=OD`, { token: T.technician, raw: png() });
    const now = await api(`/imaging/${s.study_id}`, { token: T.provider }); await api(`/imaging/${s.study_id}`, { token: T.provider, method: 'PUT', body: { interpretation: words, image_revision: now.image_revision } }); };
  await scan('A few drusen, no fluid.'); await scan('Not for the patient yet.');

  const browser = await chromium.launch(), errs = [];
  const open = async (who, o = {}) => { const p = await (await browser.newContext({ viewport: { width: 1366, height: 900 }, timezoneId: 'UTC', deviceScaleFactor: SHOTS ? 2 : 1, ...o })).newPage(); p.setDefaultTimeout(20000); p.on('pageerror', (e) => errs.push(`${who}: ${e.message}`)); return p; };
  const staff = async (role) => { const p = await open(role); await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")'); await p.waitForSelector('input[autocomplete=one-time-code]');
    await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.click('button:has-text("Sign in")'); await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); return p; };
  const shot = async (p, n) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/${n}.png`, fullPage: true }); }, button = (p, name) => p.getByRole('button', { name, exact: true }), view = (p, v) => p.getByTestId('portal-' + v).waitFor();

  // ---- P1
  const [a, f, d] = await Promise.all(['admin', 'frontdesk', 'provider'].map(staff));
  await a.goto(WEB + '/settings#portal'); const tray = a.getByRole('group', { name: 'Patient portal' }); await tray.getByRole('button', { name: 'On' }).click(); await a.getByText('On: patients who were invited').waitFor();
  check(sql(`SELECT portal FROM clinics c JOIN users u USING (clinic_id) WHERE u.email = ${lit(mail.admin)}`) === 't', 'switched on by an administrator');
  await f.goto(`${WEB}/patient?id=${pid}`); const box = f.getByTestId('portal-box'); await box.getByRole('button', { name: /^Invite/ }).click(); await box.getByText(/Invitation on its way/).waitFor(); await box.scrollIntoViewIfNeeded(); await shot(f, 'real_portal_front_desk');
  check(messages().length === 1 && !/Paula|Portal[a-z]|glaucoma/.test(messages()[0]), 'the invitation goes to the number on the chart and names nobody');

  // ---- P2
  const phone = { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }, p = await open('patient', phone);
  const askCode = async (q, n) => { await q.goto(WEB + '/portal'); await view(q, 'who'); await q.getByLabel('Your phone number or e-mail address').fill(n); await q.fill('#p-m', '04'); await q.fill('#p-d', '09'); await q.fill('#p-y', '1951'); await button(q, 'Send me a code').click(); await view(q, 'code'); return q.locator('main').innerText(); };
  const nobody = await askCode(p, '2145550000'); check(messages().length === 1, 'an unknown number gets no message');
  check((await askCode(p, number)) === nobody, 'and the page says the same as for a known one');
  const code = async () => { for (let i = 0; i < 50; i++) { const m = messages().at(-1).match(/code is (\d{6})/); if (m) return m[1]; await new Promise((r) => setTimeout(r, 100)); } throw new Error('no code came'); }, good = await code();
  await p.getByLabel('The 6 digits').fill(String((Number(good) + 1) % 1e6).padStart(6, '0')); await button(p, 'Sign in').click(); await p.getByText('That code is not right').waitFor();
  await p.getByLabel('The 6 digits').fill(good); await button(p, 'Sign in').click(); await view(p, 'home'); await p.getByText('Hello, Paula').waitFor();
  const cookie = (await p.context().cookies(WEB + '/api/portal')).find((c) => c.name === 'aetheris_portal');
  check(cookie.httpOnly && cookie.sameSite === 'Strict' && cookie.path === '/api/portal' && cookie.expires === -1 && !(await p.evaluate(() => document.cookie + JSON.stringify({ ...localStorage, ...sessionStorage }))).includes(cookie.value), 'the key stands in a cookie that no script sees and that ends with the browser');
  check(await p.getByTestId('p-results').count() === 0 && !/SECRET|glaucoma|drusen/.test(await p.locator('main').innerText()), 'nothing is released yet, and the reason of the booking is not shown');

  // ---- P3
  await d.goto(`${WEB}/patient?id=${pid}`); const dbox = d.getByTestId('portal-box'); await dbox.getByRole('button', { name: 'Release results' }).click(); const form = d.getByTestId('release-form');
  check(await form.getByRole('checkbox').count() === 2 && await form.getByRole('checkbox', { checked: true }).count() === 0, 'two scans with a reading, none of them chosen in advance');
  await form.locator('label.check', { hasText: 'A few drusen' }).getByRole('checkbox').check(); await form.getByLabel(/few words/).fill('Nothing to worry about.'); await shot(d, 'real_portal_release'); await form.getByRole('button', { name: 'Release 1 result' }).click(); await d.getByTestId('released').waitFor();
  await p.reload(); await view(p, 'home'); const res = p.getByTestId('p-results').locator('details'); await res.first().waitFor(); check(await res.count() === 1, 'the patient sees the released one alone');
  await res.locator('summary').click(); const img = res.locator('img'); await img.scrollIntoViewIfNeeded(); await p.waitForFunction((i) => i.complete && i.naturalWidth > 0, await img.elementHandle());
  check(/Nothing to worry about/.test(await res.innerText()) && !/Not for the patient/.test(await p.locator('main').innerText()), 'with the picture, the reading and the words for the patient'); await shot(p, 'real_portal_home');

  // ---- P4
  const stored = () => JSON.parse(sql(`SELECT coalesce(json_build_object('a', answers, 's', sent_at)::text, '{}') FROM portal_forms WHERE patient_id = ${lit(pid)} ORDER BY begun_at DESC LIMIT 1`) || '{}'), step = (q) => q.locator('[data-step]').getAttribute('data-step');
  const next = async (q) => { await q.waitForTimeout(600); await q.locator('.tablet footer button.primary').click(); }, to = async (q, s) => { for (let i = 0; i < 14 && (await step(q)) !== s; i++) { const was = await step(q); if (was === 'allergies') { const none = q.getByRole('button', { name: /no allerg/i }); if (await none.count()) await none.click(); } await next(q); await q.waitForFunction((x) => document.querySelector('[data-step]')?.getAttribute('data-step') !== x, was); } };
  await button(p, 'Answer the questions').click(); await view(p, 'ask'); await p.locator('[data-step]').waitFor(); check((await step(p)) === 'contact', 'no reason for the visit is asked: nobody would read it in time');
  await p.route('**/api/portal/form?**', (r) => r.abort()); await p.getByLabel('Phone', { exact: true }).fill('214-555-0177'); await p.getByText('not saved yet').waitFor(); await p.unroute('**/api/portal/form?**');
  await p.waitForFunction(() => !document.body.innerText.includes('not saved yet'), null, { timeout: 30000 }); check(stored().a.contact.phone === '214-555-0177', 'a lost connection is said, and made up for by itself');
  const second = await p.context().newPage(); second.setDefaultTimeout(20000); await second.goto(WEB + '/portal'); await view(second, 'home'); await button(second, 'Go on with the questions').click(); await view(second, 'ask'); await second.locator('[data-step]').waitFor();
  await p.getByLabel('Phone', { exact: true }).fill('214-555-0199'); await p.getByText('opened again somewhere else').waitFor(); check(stored().a.contact.phone === '214-555-0177', 'an older tab writes nothing over the newer one');
  await to(second, 'end'); await next(second); await view(second, 'home'); await second.getByText('Thank you, your answers are with us').waitFor(); check(!!stored().s, 'sent');
  await f.reload(); await box.getByText(/answered at home/).waitFor(); check(true, 'and the front desk sees it');

  // ---- P5
  const wrote = async (words) => { const n = await second.getByTestId('p-message').count(); await second.getByRole('textbox').fill(words); await button(second, 'Send').click(); await second.waitForFunction((k) => document.querySelectorAll('[data-testid=p-message]').length > k, n); };
  await second.getByTestId('p-messages').getByRole('button').first().click(); await wrote('I suddenly cannot see with my left eye'); await second.getByText(/Please call us now/).waitFor(); await shot(second, 'real_portal_call_now');
  await d.goto(WEB + '/patients'); await d.getByText('I suddenly cannot see with my left eye').first().waitFor(); check(true, 'worrying words are on the doctors\' list at once, and the page says: call us now');
  await wrote('Do I have to bring my sunglasses?'); if (await second.getByTestId('p-eye').count()) { await button(second, 'No').click(); await second.getByTestId('p-eye').waitFor({ state: 'detached' }); }
  await f.goto(WEB + '/patients'); await entry(f, 'message-row', last, 'sunglasses'); const mine = f.locator('.li', { hasText: last }); await mine.getByRole('button', { name: /^Answer/ }).first().click(); const to1 = f.getByRole('textbox', { name: /^To Paula/ }); await to1.fill('Yes, please bring them.'); await shot(f, 'real_portal_answer');
  await wrote('And my old glasses?'); if (await second.getByTestId('p-eye').count()) await button(second, 'No').click();
  await button(f, 'Send').click(); await f.getByText(/was written here meanwhile/).waitFor(); check(sql(`SELECT count(*) FROM portal_messages WHERE patient_id = ${lit(pid)} AND sent_by IS NOT NULL`) === '0', 'an answer to an older page is not sent: the newer question is read first');
  await f.reload(); await entry(f, 'message-row', last, 'old glasses'); await mine.getByRole('button', { name: /^Answer/ }).first().click(); await to1.fill('Yes, please bring both.'); await button(f, 'Send').click(); await f.getByText(/^Sent to Paula/).waitFor();
  await button(second, 'Back').click(); await second.reload(); await view(second, 'home'); await second.getByTestId('p-news').getByRole('button').click(); await second.getByText('Yes, please bring both.').waitFor(); await shot(second, 'real_portal_messages');
  for (let i = 0; i < 50 && sql(`SELECT count(*) FROM portal_messages WHERE patient_id = ${lit(pid)} AND read_at IS NOT NULL`) !== '1'; i++) await new Promise((r) => setTimeout(r, 100)); check(sql(`SELECT count(*) FROM portal_messages WHERE patient_id = ${lit(pid)} AND read_at IS NOT NULL`) === '1', 'the answer was read, and the clinic knows it');
  check(messages().some((m) => /message/i.test(m) && !/Paula|glasses/.test(m)), 'the notice about the answer names nobody and says nothing of it');
  await button(second, 'Back').click(); await view(second, 'home'); check(/Nothing to pay right now/.test(await second.getByTestId('p-bill').innerText()), 'nothing is owed, and the page says so');

  // ---- P6
  await f.goto(`${WEB}/patient?id=${pid}`); await p.close(); await button(second, 'Sign out').click(); await view(second, 'who'); await second.reload(); await view(second, 'who'); await second.goBack().catch(() => {}); await second.waitForTimeout(400); check(!/Paula|drusen/.test(await second.locator('body').innerText()), 'signed out: reload and Back show nothing');
  check((await fetch(WEB + '/api/portal/me', { headers: { cookie: `aetheris_portal=${cookie.value}` } })).status === 401, 'the old key opens nothing');
  await askCode(second, number); await second.getByLabel('The 6 digits').fill(await code()); await button(second, 'Sign in').click(); await view(second, 'home');
  const other = await second.context().newPage(); for (const at of ['/patients', `/patient?id=${pid}`]) { await other.goto(WEB + at); await other.locator('input[autocomplete=username]').waitFor(); } check(true, "the patient's browser gets the staff's sign-in page and nothing else"); await other.close();
  f.on('dialog', (x) => x.accept()); await box.getByRole('button', { name: 'End access' }).click(); await box.getByText('The access is over.').waitFor();
  await second.getByTestId('p-visits').getByRole('button', { name: 'Change my answers' }).click(); await view(second, 'who'); check(!/Paula/.test(await second.locator('main').innerText()), 'ended by the front desk: out at the next press');
  check(sql(`SELECT count(*) FROM appointments WHERE appointment_id = ${lit(booking)} AND status = 'scheduled'`) === '1' && !errs.length, 'no script errors ' + errs.join());
  await browser.close();
})().catch((x) => { console.error(x); process.exit(1); });
