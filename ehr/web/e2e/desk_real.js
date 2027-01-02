// The front desk's day with its agent, on the REAL stack (backend/app/desk.py, migration 067; components/list/useDesk.tsx, useDay.tsx, components/CheckOut.tsx). The agent's pass is the worker's own function.
//  D1 what it did is ONE quiet line under the list; its record says for whom, what was changed can be taken back, and only an administrator switches it off
//  D2 whoever comes in the next days with a plan that is not active stands on the list; "The patient knows" ends it
//  D3 the copay is taken on the row: one row in the database, also after a double click, a lost answer and a closed form
//  D4 check out is one card: the next visit, the money, the paper; nothing is booked or taken that was not on the button, and a step that failed is said
//  D5 simpler than before: at most one button and the three dots on a row, and fewer words on the page than on 2027-01-01
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { entry, more, offers, over } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim();
const secrets = {};
function person(role, name) {   // a fresh account of the demo clinic with a known second factor
  const email = `pl-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit(name)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token, raw } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body || raw ? 'POST' : 'GET'), headers: { 'content-type': raw ? 'image/png' : 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: raw ?? (body ? JSON.stringify(body) : undefined) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}
const flat = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();
const DB = new URL(OWNER); DB.username = 'ehr_app'; DB.password = 'ehr_app_dev';
const agent = () => JSON.parse(execFileSync('python', ['-c', `import json; from app import main, db, desk; print(json.dumps(desk.run(${JSON.stringify(sql("SELECT clinic_id FROM users WHERE email = 'frontdesk@demo.example'"))}), default=str)); db.close_all()`], { cwd: require('path').join(__dirname, '..', '..', 'backend'), env: { ...process.env, APP_MODE: 'test', DATABASE_URL: DB.toString(), JWT_SECRET: process.env.E2E_JWT_SECRET || 'e2e-only-secret' } }).toString().trim().split('\n').pop());

(async () => {
  const mail = Object.fromEntries(['provider', 'frontdesk', 'admin'].map((r) => [r, person(r, `Desk ${r}`)])), T = {};
  for (const r of Object.keys(mail)) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  const doc = sql(`SELECT user_id FROM users WHERE email = ${lit(mail.provider)}`), tag = Array.from(crypto.randomBytes(5), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join('');
  const at = (days, hour = 15) => new Date(new Date().setUTCHours(hour, 0, 0, 0) + days * 864e5).toISOString();
  const someone = async (first, member = 'M1') => ({ name: first + 'desk' + tag, id: (await api('/patients?confirm_new=true', { token: T.frontdesk, body: { first_name: first, last_name: first + 'desk' + tag, dob: `19${40 + Math.floor(Math.random() * 50)}-0${1 + Math.floor(Math.random() * 9)}-1${Math.floor(Math.random() * 9)}`, phone: '214-555-0100', insurance_payer_id: 'DEMO1', insurance_member_id: member } })).patient_id });
  const book = async (p, when, why) => { p.booking = (await api('/appointments?confirm_second=true', { token: T.frontdesk, body: { patient_id: p.id, provider_id: doc, starts_at: when, reason: why } })).appointment_id; return p; };
  const arrive = async (p) => { p.visit = (await api(`/appointments/${p.booking}/check-in`, { token: T.frontdesk, method: 'POST' })).encounter.encounter_id; return p; };
  const sign = async (p, words) => { const n = await api(`/encounters/${p.visit}/process`, { token: T.provider, body: { transcript: words } }); return api(`/encounters/${p.visit}/sign`, { token: T.provider, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) }); };
  const paid = (p) => sql(`SELECT coalesce(string_agg(method || ' ' || amount, ',' ORDER BY taken_at), '') FROM patient_payments WHERE patient_id = ${lit(p.id)}`), ahead = (p) => Number(sql(`SELECT count(*) FROM appointments WHERE patient_id = ${lit(p.id)} AND status = 'scheduled' AND starts_at > now() + interval '20 days'`));

  // ---- yesterday: one patient came, one never did (in the morning: the list asks after twelve hours, also when this runs soon after midnight). Then the next days: a plan that is not active, and one that is
  const came = await arrive(await book(await someone('Came'), at(0), 'check')), gone = await book(await someone('Gone'), at(0, 8), 'pressure check');
  for (const p of [came, gone]) sql(`SET session_replication_role = replica; UPDATE appointments SET starts_at = starts_at - interval '1 day', created_at = created_at - interval '9 days' WHERE appointment_id = ${lit(p.booking)}; UPDATE encounters SET date_of_service = date_of_service - 1 WHERE encounter_id = (SELECT encounter_id FROM appointments WHERE appointment_id = ${lit(p.booking)})`);
  const old = await book(await someone('Oldplan', 'X1'), at(1), 'cataract check'), fine = await book(await someone('Fine'), at(1, 16), 'check');
  const two = await arrive(await book(await someone('Takes'), at(0, 9), 'dry eye')), out = await arrive(await book(await someone('Leaves'), at(0, 10), 'glaucoma check'));
  await sign(out, 'Cornea OU clear. Assessment: cataract OU. Plan: observe. Return in 3 months.');
  const did = agent(); console.log('    the agent:', JSON.stringify(did));
  check(sql(`SELECT status FROM appointments WHERE appointment_id = ${lit(gone.booking)}`) === 'no-show' && sql(`SELECT status FROM appointments WHERE appointment_id = ${lit(came.booking)}`) === 'checked-in', 'the one who never came is marked, the one who came is not');

  const browser = await chromium.launch(), errs = [];
  const open = async (role) => { const p = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: 'UTC', deviceScaleFactor: SHOTS ? 2 : 1 })).newPage(); p.setDefaultTimeout(15000); p.on('pageerror', (e) => errs.push(`${role}: ${e.message}`)); p.on('dialog', (d) => d.accept());
    await p.addInitScript(() => { window.printed = []; window.print = () => { window.printed.push(document.body.innerText.length); }; });
    await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")'); await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.click('button:has-text("Sign in")');
    await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); await p.goto(WEB + '/patients'); await p.getByTestId('patient-list').waitFor(); return p; };
  const shot = async (p, n) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/${n}.png`, fullPage: true }); };
  const f = await open('frontdesk'), line = f.getByTestId('desk-done');

  // ---- D1
  await line.waitFor(); const head = line.getByRole('button').first();
  check(/^\d+ things? w(as|ere) done for you today$/.test(flat(await line.innerText())) && await head.getAttribute('aria-expanded') === 'false', `one quiet line, closed: "${flat(await line.innerText())}"`);
  check(await f.locator('nav a', { hasText: /agent|robot|automat/i }).count() === 0, 'no page and no menu item of its own'); await shot(f, 'desk_list');
  // ---- D5: what stands on the page (before this change a booking had up to three things to press and a line about its insurance)
  const rows = await f.locator('.one .li').evaluateAll((all) => all.map((r) => ({ n: [...r.querySelectorAll('button, a.btn, a.word')].filter((b) => b.offsetParent && b.dataset.testid !== 'row-more' && !b.matches('.nc-name')).map((b) => b.innerText.trim()), boxed: [...r.querySelectorAll('button, a.btn')].filter((b) => b.offsetParent && (parseFloat(getComputedStyle(b).borderTopWidth) || getComputedStyle(b).boxShadow !== 'none')).length, words: r.innerText.trim().split(/\s+/).length })));
  check(rows.every((r) => r.n.length <= 1), `at most one step on a row, beside its arrow (${rows.length} rows, ${rows.reduce((a, r) => a + r.n.length, 0)} steps)`); check(rows.reduce((a, r) => a + r.boxed, 0) <= 1, 'one button that looks like one in the whole list, the others are words');
  const all = flat(await f.getByTestId('patient-list').innerText()); check(!/not here yet|Insurance active|ready for checkout/.test(all), 'nothing is said that the button says, and insurance only when it is wrong');
  await head.click(); const record = flat(await line.innerText()); await shot(f, 'desk_done');
  check(record.includes(gone.name) && /Did not come/.test(record) && record.includes(old.name) && record.includes(fine.name) && !record.includes(came.name), 'the record names everybody');
  check(await line.getByRole('button', { name: /Switch it/ }).count() === 0, 'the front desk cannot switch it off');
  await line.getByRole('button', { name: new RegExp(`Take back: .*${gone.name}`) }).click(); await line.getByText('taken back. Say on the list').waitFor();
  check(sql(`SELECT status FROM appointments WHERE appointment_id = ${lit(gone.booking)}`) === 'scheduled', 'taken back: nobody has said what happened, as before');
  await entry(f, 'unresolved', gone.name, 'What happened'); agent(); check(sql(`SELECT status FROM appointments WHERE appointment_id = ${lit(gone.booking)}`) === 'scheduled', 'and the agent does not do it again');

  // ---- D2
  const plan = await entry(f, 'plan-row', old.name); check(/Insurance not active for the visit on/.test(flat(await plan.innerText())), 'who needs a call about the card stands on the list'); check(await f.locator('.one .li', { hasText: fine.name }).count() === 0 || !/not active/.test(await f.locator('.one .li', { hasText: fine.name }).first().innerText()), 'and nobody whose plan is active');
  await more(f, plan, 'The patient knows'); await f.getByText('nobody is reminded before this visit').waitFor(); await f.waitForFunction((n) => ![...document.querySelectorAll('.one .li')].some((r) => r.innerText.includes(n) && /not active/.test(r.innerText)), old.name); check(true, 'the patient knows: the row is gone');

  // ---- D3
  const row = await entry(f, 'booking', two.name), take = row.getByRole('button', { name: /^Take the copay/ }); check(flat(await take.innerText()) === 'Take $40', 'the button says how much');
  await take.click(); const form = f.getByTestId('take'); await form.waitFor(); await shot(f, 'desk_take'); await take.click(); await form.waitFor({ state: 'detached' }); check(paid(two) === '', 'closed again: nothing was taken');
  await take.click(); let lose = 1; await f.route('**/payments', async (r) => { if (r.request().method() === 'POST' && lose-- > 0) { await r.fetch(); return r.abort(); } return r.continue(); });      // the first answer is lost
  await form.getByRole('button', { name: 'Card' }).dblclick(); await f.getByTestId('took').waitFor(); await f.unroute('**/payments');
  check(paid(two) === 'card 40.00', 'pressed twice, the answer lost once: taken once'); check(/Took \$40 from .*, card\./.test(flat(await f.getByTestId('took').innerText())), 'and said');
  await take.waitFor({ state: 'detached' }); await f.getByTestId('took').getByRole('button', { name: 'Print receipt' }).click(); await f.waitForFunction(() => window.printed.length === 1); check(true, 'the receipt is one press');

  // ---- D4
  await (await entry(f, 'booking', out.name)).getByRole('button', { name: /^Check out/ }).click(); const card = f.getByTestId('checkout'); await card.getByTestId('next-visit').waitFor(); await card.getByTestId('to-pay').waitFor();
  const finish = card.getByRole('button', { name: /^Book(,| and)/ }); await f.waitForFunction(() => !/Looking/i.test(document.querySelector('[data-testid=next-visit]').innerText)); await shot(f, 'desk_checkout');
  check(/wanted by/.test(await card.innerText()) && /\$40 copay/.test(flat(await card.getByTestId('to-pay').innerText())), 'one card: the next visit and the copay'); const boxed = () => card.locator('button, a.btn').evaluateAll((all) => all.filter((b) => b.offsetParent && !b.closest('.tray') && parseFloat(getComputedStyle(b).borderTopWidth)).length); check(await boxed() === 1, 'one button, everything else is words');
  check(/^Next visit .*, \d+:\d\d [AP]M/.test(flat(await card.getByTestId('next-visit').innerText())) && await card.locator('input').evaluateAll((all) => all.every((e) => !e.offsetParent)), 'the next visit is one line, its boxes stand behind "Change"');
  await card.getByRole('button', { name: 'Change' }).click(); await card.locator('input[type=datetime-local]').waitFor(); await shot(f, 'desk_checkout_change'); await card.getByRole('button', { name: 'Done' }).click();
  await finish.click(); await card.getByText('Say how the $40 was paid').waitFor(); check(ahead(out) === 0 && paid(out) === '', 'how it was paid is asked: nothing was booked or taken before');
  await card.getByRole('button', { name: 'Cash' }).click();
  await f.route('**/payments', (r) => (r.request().method() === 'POST' ? r.fulfill({ status: 422, json: { detail: 'The cash book is closed.' } }) : r.continue()));
  await finish.click(); await card.getByText('The payment was not saved. The cash book is closed.').waitFor(); check(ahead(out) === 1 && paid(out) === '' && /Booked/.test(await card.getByTestId('did').innerText()), 'the booking stands, the payment does not, and both are said'); check(await f.evaluate(() => window.printed.length) === 0, 'and nothing was printed yet');
  await f.unroute('**/payments'); check(await card.getByTestId('next-visit').count() === 0, 'what is done is not asked again');
  await card.getByRole('button', { name: 'Take $40 and print' }).click(); await f.getByText(/Last printed on/).waitFor(); await shot(f, 'desk_checkout_done');
  check(ahead(out) === 1 && paid(out) === 'cash 40.00' && await f.evaluate(() => window.printed.length) === 1, 'booked once, paid once, printed once'); check(/Your next visit|next visit/i.test(await f.getByTestId('summary').innerText()) && !/Not booked yet/.test(await f.getByTestId('summary').innerText()), 'the paper names the visit that was just booked');
  await card.getByRole('link', { name: 'Back to the list' }).click(); await f.getByTestId('patient-list').waitFor(); await over(f); const end = await entry(f, 'booking', out.name);
  check(await end.getByRole('button', { name: /^Check out/ }).count() === 0 && (await offers(f, end)).some((x) => /Print summary/.test(x)), 'over for today, the page can be printed again from its row');
  await f.setViewportSize({ width: 390, height: 800 }); check(await f.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'a phone is not pushed sideways'); await f.setViewportSize({ width: 1440, height: 1000 });

  // ---- what the separate reviewer found at check out: a visit that is booked already, an old visit, a second desk, a note corrected while the page is open, a lost answer
  const sit = async (first, when = 0) => { const p = await arrive(await book(await someone(first), at(when, 11), 'check')); await sign(p, 'Cornea OU clear. Assessment: cataract OU. Plan: observe. Return in 3 months.'); return p; };
  const show = async (p) => { await f.goto(`${WEB}/summary?id=${p.visit}`); await card.getByTestId('next-visit').waitFor(); await f.waitForFunction(() => !/Looking/i.test(document.querySelector('[data-testid=next-visit]').innerText)); };
  const notNow = async () => { await card.getByRole('button', { name: 'Change' }).click(); await card.getByRole('button', { name: 'Do not book now' }).click(); };
  const has = await sit('Booked'); await book(has, at(80), 'eye check'); await show(has); await card.getByRole('button', { name: 'Not today' }).click(); await card.getByRole('button', { name: /^Print/ }).click(); await card.getByText('Say whether the visit that is booked already').waitFor(); check(ahead(has) === 1, 'booked already: nobody gets a second visit without an answer');
  await card.getByRole('button', { name: 'That one is it' }).click(); await finish.click(); await f.getByText(/Last printed on/).waitFor(); check(ahead(has) === 1 && sql(`SELECT count(*) FROM appointments WHERE patient_id = ${lit(has.id)} AND recall_id IS NOT NULL AND status = 'scheduled'`) === '1', 'it counts as the visit the doctor asked for');
  const past = await sit('Past'); sql(`SET session_replication_role = replica; UPDATE encounters SET date_of_service = date_of_service - 12 WHERE encounter_id = ${lit(past.visit)}`); await show(past); check(await f.getByRole('heading', { level: 1 }).first().innerText().then((t) => /^Take-home page for/.test(t)) && await finish.count() === 0, 'an old visit is no check out'); await card.getByRole('button', { name: 'Print', exact: true }).click(); await f.getByText(/Last printed on/).waitFor(); check(ahead(past) === 0, 'and printing it books nothing');
  const both = await sit('Both'); await show(both); await api(`/patients/${both.id}/payments`, { token: T.admin, body: { payment_id: crypto.randomUUID(), amount: 40, method: 'cash' } });
  await notNow(); await card.getByRole('button', { name: 'Card' }).click(); await card.getByRole('button', { name: 'Take $40 and print' }).click(); await card.getByText('This copay is not open any more').waitFor(); check(paid(both) === 'cash 40.00', 'the other desk was faster: taken once, and said');
  const fix = await sit('Fixed'); await show(fix); await card.getByRole('button', { name: 'Not today' }).click(); const before = await f.evaluate(() => window.printed.length); await api(`/encounters/${fix.visit}/amend`, { token: T.provider, body: { text: 'Return in 4 months, not 3.' } });
  await finish.click(); await card.getByText('has changed since it was opened, and it is not printed yet').waitFor(); check(await f.evaluate(() => window.printed.length) === before && await f.getByTestId('fix').isVisible(), 'corrected meanwhile: shown first, not printed');
  const slow = await sit('Slow'); await show(slow); await notNow(); await card.getByRole('button', { name: 'Check', exact: true }).click(); await f.route('**/payments', async (r) => { if (r.request().method() !== 'POST') return r.continue(); await r.fetch(); return r.abort(); });
  await card.getByRole('button', { name: 'Take $40 and print' }).click(); await card.getByText('It was stored: look below').waitFor({ timeout: 60000 }); await f.unroute('**/payments'); check(paid(slow) === 'check 40.00' && await card.getByTestId('to-pay').count() === 0, 'every answer lost: the page looks, and says that it was stored');

  const shuts = await arrive(await book(await someone('Shuts'), at(0, 9), 'dry eye')); await f.goto(WEB + '/patients'); const copay = (await entry(f, 'booking', shuts.name)).getByRole('button', { name: /^Take the copay/ });
  await copay.click(); await form.waitFor(); check(flat(await copay.innerText()) === 'Close', 'while the copay is open its word says what a press does now: Close'); await copay.click(); await form.waitFor({ state: 'detached' });
  // the doctor who asked for the visit has left the clinic: nobody can be looked up, so somebody is chosen, or it is not booked now
  const quit = await sit('Gone'); sql(`UPDATE users SET disabled_at = now() WHERE user_id = ${lit(doc)}`); await show(quit); check(/Next visit: choose a doctor/.test(await card.innerText()) && await card.getByLabel('Provider').isVisible(), 'the doctor has left: another one is asked for, the page does not search for ever');
  await card.getByRole('button', { name: 'Not today' }).click(); await finish.click(); await card.getByText('Choose a doctor, a day and a time').waitFor(); await card.getByRole('button', { name: 'Do not book now' }).click(); await card.getByRole('button', { name: 'Print', exact: true }).click(); await f.getByText(/Last printed on/).waitFor(); check(ahead(quit) === 0, 'and the paper can be printed without it');

  // ---- off and on again
  const a = await open('admin'), l = a.getByTestId('desk-done'); await l.waitFor(); await l.getByRole('button').first().click(); await l.getByRole('button', { name: 'Switch it off' }).click(); await l.getByText('The front desk agent is off').waitFor();
  check(agent().off === true || sql("SELECT bool_or(desk_agent) FROM clinics WHERE clinic_id = (SELECT clinic_id FROM users WHERE email = 'frontdesk@demo.example')") === 'f', 'an administrator switches it off'); await l.getByRole('button', { name: 'Switch it on' }).click(); await l.getByText('Switched on').waitFor(); await shot(a, 'desk_admin');
  check(!errs.length, `no page error ${errs.join(' | ')}`); await browser.close(); console.log('PASSED');
})().catch((e) => { console.error(e); process.exit(1); });
