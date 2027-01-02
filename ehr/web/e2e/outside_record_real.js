// A record from another practice's computer on the REAL stack (backend/app/record_reading.py, outside_records.py, migration 083; components/IncomingPaper.tsx, checkin/History.tsx). Made-up files only.
//  R1 a file that fits exactly: one press of the front desk files it; nothing of it is on the chart's lists yet
//  R2 meanwhile the doctor sees it on the open visit, and the drug check counts it
//  R3 the technician unticks one line and puts the rest on the chart with one press
//  R4 another birthday: nobody is chosen, and a tick is needed
//  R5 a hostile file, and one that is no record, are refused in plain words
const { chromium } = require('playwright');
const crypto = require('crypto'), path = require('path');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS, BACKEND = path.join(__dirname, '../../backend');
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim(), flat = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();
const secrets = {};
function person(role, name) {   // a fresh account of the demo clinic with a known second factor
  const email = `rc-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit(name)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}
const record = (rec, form = 'ccda') => execFileSync('python', ['-c', `import sys, json; sys.path.insert(0, "."); from tests import record_maker as m; sys.stdout.buffer.write(m.${form}(json.loads(sys.argv[1])))`, JSON.stringify(rec)], { cwd: BACKEND, maxBuffer: 1 << 26 });

(async () => {
  const mail = Object.fromEntries(['provider', 'frontdesk', 'technician'].map((r) => [r, person(r, `Record ${r}`)])), T = {};
  for (const r of ['provider', 'frontdesk']) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  const last = 'Rec' + Array.from(crypto.randomBytes(5), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join(''), born = `19${30 + crypto.randomInt(50)}-0${1 + crypto.randomInt(9)}-${10 + crypto.randomInt(18)}`, us = (d) => `${d.slice(5, 7)}/${d.slice(8)}/${d.slice(0, 4)}`;
  const pid = (await api('/patients?confirm_new=true', { token: T.frontdesk, body: { first_name: 'Ines', last_name: last, dob: born } })).patient_id, E = (await api('/encounters', { token: T.provider, body: { patient_id: pid } })).encounter_id;
  const lists = { allergies: [{ what: 'Penicillin', state: 'now', how: 'hives' }, { what: 'Latex', state: 'vague' }], medications: [{ what: 'Latanoprost 0.005%', state: 'now', how: '1 drop at bedtime', eye: 'OU' }, { what: 'Timolol 0.5%', state: 'over' }], problems: [{ what: 'Asthma', state: 'now', code: 'J45.909' }, { what: 'Hypertension', state: 'now', code: 'I10' }] };
  const onChart = () => sql(`SELECT (SELECT count(*) FROM allergies WHERE patient_id = ${lit(pid)}) || ' ' || (SELECT count(*) FROM medications WHERE patient_id = ${lit(pid)}) || ' ' || (SELECT count(*) FROM problems WHERE patient_id = ${lit(pid)})`);

  const browser = await chromium.launch(), errs = [];
  const open = async (role) => { const p = await (await browser.newContext({ viewport: { width: 1366, height: 1000 }, timezoneId: 'UTC', deviceScaleFactor: SHOTS ? 2 : 1 })).newPage(); p.setDefaultTimeout(20000); p.on('pageerror', (e) => errs.push(e.message));
    await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")'); await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.keyboard.press('Enter');
    await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); return p; };
  const shot = async (p, n) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/record_${n}.png` }); };
  const f = await open('frontdesk'), card = f.getByTestId('paper'); await f.goto(WEB + '/patients'); await f.getByTestId('patient-list').waitFor();
  const add = (name, buffer) => f.getByTestId('add-paper').setInputFiles({ name, mimeType: '', buffer });

  // ---- R1
  await add('record.xml', record({ who: { first_name: 'Ines', last_name: last, dob: born }, ...lists })); await card.getByTestId('paper-file').waitFor(); await card.locator('img').first().waitFor();
  check(/Lakeside Eye/.test(await card.getByTestId('paper-kind').innerText()) && flat(await card.getByTestId('paper-who').innerText()).includes(last) && await card.locator('select').count() === 0, 'R1 it says from whom it is and whose it is; what it is needs no choice'); await shot(f, 'card');
  await card.getByTestId('paper-file').dblclick(); await card.waitFor({ state: 'detached' });
  check(sql(`SELECT count(*) FROM imaging_studies WHERE patient_id = ${lit(pid)} AND paper = 'outside'`) === '1' && onChart() === '0 0 0', 'R1 one press files it once, and nothing of it stands on the lists');

  // ---- R2
  const d = await open('provider'); await d.goto(`${WEB}/visit?id=${E}`); await d.getByTestId('from-outside').waitFor(); await shot(d, 'visit');
  const meds = await api(`/encounters/${E}/check-meds`, { token: T.provider, body: { medications: [{ name: 'amoxicillin', eye: 'NA', sig: 'twice a day' }, { name: 'timolol', eye: 'OU', sig: 'twice a day' }] } }), said = JSON.stringify(meds);
  check(/enicillin/.test(said) && /sthma/.test(said) && /another practice/.test(said), 'R2 the drug check counts the allergy and the asthma before anybody has looked');

  // ---- R3
  const t = await open('technician'); await t.goto(`${WEB}/patient?id=${pid}`); const box = t.getByTestId('from-outside'); await box.waitFor();
  const ticks = await box.locator('label').evaluateAll((ls) => ls.map((l) => [l.innerText.replace(/\s+/g, ' '), l.querySelector('input').checked])); check(ticks.length === 5 && ticks.filter(([, on]) => !on).length === 1 && /Latex/.test(ticks.find(([, on]) => !on)[0]), 'R3 all but the doubtful line are ticked: ' + JSON.stringify(ticks));
  check(/Timolol/.test(await box.innerText()), 'R3 what is over there is named, not offered'); await shot(t, 'box');
  await box.locator('label').filter({ hasText: 'Hypertension' }).locator('input').uncheck(); check(/Put 3 on the chart/.test(await t.getByTestId('take-record').innerText()), 'R3 the button says how many'); await t.getByTestId('take-record').dblclick(); await box.waitFor({ state: 'detached' });
  check(onChart() === '1 1 1' && sql(`SELECT source FROM allergies WHERE patient_id = ${lit(pid)}`) === 'record from Lakeside Eye', 'R3 exactly the ticked lines are on the chart, once, with where they came from');
  await d.reload(); await d.locator('h1, h2').first().waitFor(); await d.getByText('Penicillin').first().waitFor(); check(await d.getByTestId('from-outside').count() === 0, 'R3 the visit shows them on the lists now, and no box any more');

  // ---- R4
  const other = born.slice(0, 3) + (Number(born[3]) + 1) % 10 + born.slice(4); await add('record.json', record({ who: { first_name: 'Ines', last_name: last, dob: other }, ...lists }, 'fhir')); await card.waitFor();
  await card.locator('.likely button').filter({ hasText: 'Ines' }).first().click(); await card.getByTestId('paper-differs').waitFor(); check((await card.getByTestId('paper-differs').innerText()).includes(us(other)) && await card.getByTestId('paper-file').isDisabled(), 'R4 another birthday: nobody is chosen, it is said, and the button waits for a tick'); await shot(f, 'differs');

  // ---- R5
  await f.goto(WEB + '/patients'); await f.getByTestId('patient-list').waitFor(); await add('evil.xml', Buffer.from('<!DOCTYPE x [<!ENTITY f SYSTEM "file:///etc/passwd">]><ClinicalDocument xmlns="urn:hl7-org:v3">&f;</ClinicalDocument>')); await f.getByText(/document type or an entity/).waitFor();
  await add('thing.json', Buffer.from('{"hello": 1}')); await f.getByText(/no record in one of the two standard forms/).waitFor(); check(true, 'R5 a hostile file and one that is no record are refused in plain words');
  check(!errs.length, 'no script errors ' + errs.join('; ')); await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
