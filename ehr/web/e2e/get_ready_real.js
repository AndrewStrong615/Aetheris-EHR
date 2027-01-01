// "Get me ready for today" (lib/assistant/ready.ts, backend/app/get_ready.py) on the REAL stack, built with NEXT_PUBLIC_ASSISTANT=1:
//  R1  on the patient list: one press on the button, nobody types; one line per booked patient in the order of the day, with what is new, open or not on file, and the day of each
//  R2  a patient who is only booked opens their chart, one who is here their visit; tomorrow is asked in words
//  R3  in a visit and on a chart: only the count, no other patient's name before the press; the page for the patient refuses it
//  R4  it cannot be read: no number at all, and "Try again"; other roles have no button and get no answer; no command opens a patient called "ready for today"
//  R5  the access log has a list, no opened chart; nothing is written; it fits a tablet and a phone
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=get_ready_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { assistant } = require('./visit');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS;
const PASSWORD = 'demo-password-1234', secrets = {};
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
function person(role, name) {   // a fresh account of the demo clinic with a known second factor: its day holds only what this script books
  const email = `ready-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit(name)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: body ? 'POST' : 'GET', headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}
const login = async (email) => { const r = await api('/auth/login', { body: { email, password: PASSWORD } }); return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token; };
const dayOf = (days) => new Date(Date.now() + days * 864e5).toISOString().slice(0, 10);

(async () => {
  const DOC = person('provider', 'Rita Ready'), TECH = person('technician', 'Tess Tech'), DESK = person('frontdesk', 'Fay Desk'), doc = await login(DOC), desk = await login(DESK), me = sql(`SELECT user_id FROM users WHERE email = ${lit(DOC)}`);
  const NAMES = [], someone = async (first_name) => { const last_name = 'Rdy' + Array.from(crypto.randomBytes(9), (b) => 'abcdefghijklmnop'[b % 16]).join(''); NAMES.push(last_name); return (await api('/patients?confirm_new=true', { token: doc, body: { first_name, last_name, dob: `${1930 + crypto.randomInt(60)}-0${1 + crypto.randomInt(9)}-1${crypto.randomInt(9)}` } })).patient_id; };
  const book = (P, day, time, reason) => sql(`INSERT INTO appointments (clinic_id, patient_id, provider_id, starts_at, reason) SELECT clinic_id, patient_id, '${me}', '${day} ${time}Z', ${lit(reason)} FROM patients WHERE patient_id = '${P}'`);
  const seen = async (P, ago, iop) => { const e = (await api('/encounters', { token: doc, body: { patient_id: P } })).encounter_id; sql(`INSERT INTO clinical_findings (encounter_id, clinic_id, iop_od, iop_os) SELECT encounter_id, clinic_id, ${iop}, 15 FROM encounters WHERE encounter_id = '${e}'; UPDATE encounters SET date_of_service = current_date - ${ago}, created_at = now() - interval '${ago} days', status = 'signed', signed_at = now() - interval '${ago} days' WHERE encounter_id = '${e}'`); return e; };
  const [ann, bob, cy, dee] = [await someone('Ann'), await someone('Bob'), await someone('Cy'), await someone('Dee')];
  await seen(ann, 40, 16); /* the first minute of the day: Cy walks in now, whatever the hour of this run is, and stands behind them */ book(ann, dayOf(0), '00:00:00', 'pressure check'); book(bob, dayOf(0), '00:00:01', 'new patient'); book(dee, dayOf(1), '09:00', 'cataract evaluation'); await seen(cy, 60, 14);
  sql(`INSERT INTO medications (clinic_id, patient_id, name, eye, sig, source, recorded_at) SELECT clinic_id, patient_id, 'Pred Forte', 'OD', 'four times daily', 'technician', now() - interval '9 days' FROM patients WHERE patient_id = '${ann}'`);
  sql(`INSERT INTO tasks (clinic_id, patient_id, kind, title, eye, role, created_at) SELECT clinic_id, patient_id, 'order', 'Visual field', 'OU', 'technician', now() - interval '40 days' FROM patients WHERE patient_id = '${ann}'`);
  await api(`/patients/${ann}/calls`, { token: desk, body: { call_id: crypto.randomUUID(), said: 'red eye since last night', phone: null, can_wait: false } });
  const C = (await api('/encounters', { token: doc, body: { patient_id: cy, chief_complaint: 'follow-up' } })).encounter_id;
  const browser = await chromium.launch(), errs = [];
  const open = async (email) => {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: 'UTC', deviceScaleFactor: SHOTS ? 2 : 1 })).newPage(); await page.addInitScript(() => { Date.prototype.getHours = () => 9; }); page.setDefaultTimeout(15000);   /* which button stands there depends on the hour (leftToday.ofTheHour) */ page.on('pageerror', (e) => errs.push(e.message));
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/)); return page;
  };
  const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/${name}.png` }); } };
  const page = await open(DOC), rows = page.getByTestId('clinic-row'), named = (text) => NAMES.filter((n) => text.includes(n)), flat = async (x) => (await x.innerText()).replace(/\s+/g, ' ');
  const opened = () => sql(`SELECT count(*) FROM audit_logs WHERE action = 'READ' AND user_id = '${me}' AND record_id = '${ann}' AND detail->>'route' <> '/get-ready' AND table_name = 'patients'`), wrote = () => sql(`SELECT count(*) FROM audit_logs WHERE action <> 'READ' AND user_id = '${me}'`);
  try {
    // R1
    await page.goto(WEB + '/patients'); const bar = page.getByTestId('assistant-bar'), line = page.getByTestId('clinic-line'), press = page.getByTestId('bar-ready'); await press.waitFor(); await shot(page, 'today-button'); const before = [opened(), wrote()].join();
    await press.click(); await line.waitFor(); check(await line.innerText() === '3 patients of yours today, 1 with something new or open.', 'one press, nobody types: ' + await line.innerText());
    check(await rows.count() === 3 && !await press.count(), 'every patient of the day has a line, and the button makes room'); const texts = await rows.allInnerTexts(); check(NAMES.slice(0, 3).every((n, i) => texts[i].includes(n)) && !texts.join().includes(NAMES[3]), 'in the order of the day'); await shot(page, 'today');
    const a = await flat(rows.nth(0)); console.log('    ' + a);
    check(/12:00 AM.*pressure check.*last visit \w+ \d+/.test(a) && /Urgent or waiting A call waits for a doctor, today: .red eye since last night/.test(a) && /Added to the medication list: Pred Forte, right eye \(\w+ \d+, \d{4}\)/.test(a) && /Ordered, still open Visual field, both eyes \(/.test(a), 'what is new and what is still open, each with its day'); check(/no signed visit here/.test(texts[1]) && /No entry of this kind was found/.test(texts[1]), 'an empty line says what it is');
    check(!/\b(due|overdue|should|worse|unchanged)\b/i.test(await bar.innerText()), 'it concludes nothing'); check([opened(), wrote()].join() === before, 'logged as a list, no chart was opened and nothing written');
    for (const [w, h] of [[834, 1112], [390, 844]]) { await page.setViewportSize({ width: w, height: h }); check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `fits a screen ${w} wide`); await shot(page, `today-${w}`); } await page.setViewportSize({ width: 1440, height: 1000 });
    // R2
    const say = async (q, where = bar) => { await where.getByTestId('bar-box').fill(q); await where.getByTestId('bar-box').press('Enter'); await where.filter({ hasText: q }).waitFor(); await line.waitFor(); return line.innerText(); };
    const t = await say('Prepare me for tomorrow'); check(/^1 patient of yours on \w+, \w+ \d+(, \d{4})?, nothing found to list for them\.$/.test(t) && (await bar.innerText()).includes(NAMES[3]), t);
    await say('Get me ready for today'); await rows.nth(0).click(); await page.waitForURL((u) => u.pathname.startsWith('/patient') && u.search.includes(ann)); check(true, 'who is only booked: their chart');
    // R3
    const chart = page.getByTestId('assistant-bar'); await chart.waitFor(); await page.waitForTimeout(500); check(!await page.getByTestId('bar-ready').count(), 'no button on a chart'); await say('Get me ready for today', chart); check(!named(await chart.innerText()).some((n) => n !== NAMES[0]) && !/red eye|Pred Forte/.test(await page.getByTestId('clinic-answer').innerText()), 'on a chart: the count alone'); await shot(page, 'chart');
    await page.goto(`${WEB}/visit?id=${C}`); await page.getByTestId('dictation').waitFor(); await assistant(page, 'screen'); const drop = page.getByTestId('ask-drop'); await page.getByTestId('ask-box').fill('Get me ready for today'); await page.getByTestId('ask-box').press('Enter'); await page.getByTestId('clinic-names').waitFor();
    check(/3 patients of yours today/.test(await drop.innerText()) && !named(await drop.innerText()).length && !/red eye|Pred Forte/.test(await drop.innerText()), 'in a visit: the count, no name and no word of another chart'); await shot(page, 'visit');
    await page.getByTestId('ask-box').fill('show the patient'); await page.getByTestId('ask-box').press('Enter'); await page.waitForTimeout(700); check(!await page.getByTestId('for-patient').count(), 'it is never turned to the patient');
    await page.getByTestId('ask-box').fill('Get me ready for today'); await page.getByTestId('ask-box').press('Enter'); await page.getByTestId('clinic-names').click(); check(named(await drop.innerText()).length >= 2, 'one press: who'); await rows.filter({ hasText: NAMES[2] }).click(); await page.waitForURL((u) => u.search.includes(C)); check(true, 'who is here: their visit');
    // R4
    await page.goto(WEB + '/patients'); await press.waitFor(); await page.route('**/get-ready*', (r) => r.fulfill({ status: 503, body: '{}' })); await press.click(); await bar.getByTestId('try-again').waitFor({ timeout: 40000 }); check(!await line.count() && !await rows.count(), 'it cannot be read: no number and no empty day');
    await page.unroute('**/get-ready*'); await bar.getByRole('button', { name: 'Try again' }).click(); await line.waitFor(); check(/^3 patients/.test(await line.innerText()), 'Try again: answered');
    const tech = await open(TECH); await tech.goto(WEB + '/patients'); await tech.getByTestId('bar-box').waitFor(); check(!await tech.getByTestId('bar-ready').count(), 'a technician has no button'); await tech.getByTestId('bar-box').fill('Get me ready for today'); await tech.getByTestId('bar-box').press('Enter'); await tech.getByTestId('bar-not').waitFor(); check(!await tech.getByTestId('cmd-pick').count() && !await tech.getByTestId('clinic-sheet').count(), 'and gets no answer, nor a patient called "ready"');
    check(!errs.length, 'no error on any page: ' + errs.join(' | ')); console.log('get_ready_real: all good');
  } catch (e) { await page.screenshot({ path: '/tmp/get_ready_fail.png' }).catch(() => {}); console.log((await page.locator('body').innerText().catch(() => '')).slice(0, 1500)); throw e; } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
