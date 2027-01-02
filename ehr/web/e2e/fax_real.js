// Papers from outside on the REAL stack (backend/app/documents.py, migration 081; components/IncomingPaper.tsx, list/useFaxes.tsx). A made-up fax line sends made-up papers; nothing real is connected.
//  F1 a referral of somebody new: one press registers, files and opens the booking; the doctors' list has nothing to do yet
//  F2 a report whose name and birthday fit: nobody answers in advance whether it is the answer to the referral; filed once, also after a double click
//  F3 another birthday: nobody chosen; what does not fit is said and needs a tick; two patients in one fax end on two charts, each with its own pages
//  F4 the same fax twice waits once; a paper put aside comes back; a second desk that files it first is said, nothing is filed twice
//  F5 only the front desk and administrators see them; a technician and a doctor have neither rows nor the button
const { chromium } = require('playwright');
const crypto = require('crypto'), fs = require('fs'), os = require('os'), path = require('path');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { entry } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS, BACKEND = path.join(__dirname, '../../backend');
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim(), flat = (s) => String(s ?? '').replace(/\s+/g, ' ').trim();
const secrets = {};
function person(role, name) {   // a fresh account of the demo clinic with a known second factor
  const email = `fx-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit(name)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}
const paper = (...pages) => execFileSync('python', ['-c', 'import sys, json; sys.path.insert(0, "tests"); from paper_maker import pdf; sys.stdout.buffer.write(pdf(*json.loads(sys.argv[1])))', JSON.stringify(pages)], { cwd: BACKEND, maxBuffer: 1 << 26 });

(async () => {
  const mail = Object.fromEntries(['provider', 'frontdesk', 'technician'].map((r) => [r, person(r, `Fax ${r}`)])), T = {};
  for (const r of ['provider', 'frontdesk']) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'fax-')), key = path.join(tmp, 'line.key');
  execFileSync('python', ['-m', 'app.connect_machines', 'new', sql("SELECT c.name FROM clinics c JOIN users u USING (clinic_id) WHERE u.email = 'frontdesk@demo.example'"), 'Fax line', key, 'fax'], { cwd: BACKEND, env: { ...process.env, APP_MODE: 'test', OWNER_DATABASE_URL: OWNER } });
  const fax = async (data, from) => { const r = await fetch(WEB + '/api/machine/fax', { method: 'POST', body: data, headers: { authorization: 'Bearer ' + fs.readFileSync(key, 'utf8').trim(), 'x-machine': 'Fax line', 'x-fax-from': from } }); if (r.status !== 201) throw new Error(`fax -> ${r.status} ${await r.text()}`); return r.json(); };
  const tag = Array.from(crypto.randomBytes(5), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join(''), last = 'Fax' + tag, us = (d) => `${d.slice(5, 7)}/${d.slice(8)}/${d.slice(0, 4)}`;
  const day = () => new Date(Date.UTC(1935 + crypto.randomInt(50), crypto.randomInt(12), 1 + crypto.randomInt(28))).toISOString().slice(0, 10), born = { Ines: day(), Otto: day(), Ruth: day() };
  const someone = async (first) => (await api('/patients?confirm_new=true', { token: T.frontdesk, body: { first_name: first, last_name: last, dob: born[first] } })).patient_id, head = (first, dob = born[first]) => `Patient: ${first} ${last}\nDate of birth: ${us(dob)}\n`;
  const ines = await someone('Ines'), otto = await someone('Otto'), E = (await api('/encounters', { token: T.provider, body: { patient_id: ines } })).encounter_id;
  const note = await api(`/encounters/${E}/process`, { token: T.provider, body: { transcript: 'Cornea OU clear. Assessment: cataract OU. Refer to retina OD. Return in 3 months.' } });
  await api(`/encounters/${E}/sign`, { token: T.provider, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, note[k]])) });
  check(sql(`SELECT count(*) FROM tasks WHERE patient_id = ${lit(ines)} AND kind = 'referral' AND status = 'open'`) === '1', 'a signed referral to a retina specialist waits for its report');
  const filed = (id) => sql(`SELECT coalesce(string_agg(s.paper || ' ' || (SELECT count(*) FROM imaging_instances i WHERE i.study_id = s.study_id AND i.status = 'stored'), ',' ORDER BY s.created_at), '') FROM imaging_studies s WHERE s.patient_id = ${lit(id)} AND s.kind = 'outside_report'`);

  const browser = await chromium.launch(), errs = [];
  const open = async (role) => { const p = await (await browser.newContext({ viewport: { width: 1366, height: 1000 }, timezoneId: 'UTC', deviceScaleFactor: SHOTS ? 2 : 1 })).newPage(); p.setDefaultTimeout(20000); p.on('pageerror', (e) => errs.push(e.message));
    await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")'); await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.keyboard.press('Enter');
    await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); await p.goto(WEB + '/patients'); await p.getByTestId('patient-list').waitFor(); return p; };
  const shot = async (p, n) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/fax_${n}.png` }); };
  const f = await open('frontdesk'), second = await f.context().newPage(), cardOf = (p) => p.getByTestId('paper');
  const look = async (p, who) => { const at = await entry(p, 'paper-row', who); await at.getByText('Look', { exact: true }).click(); await cardOf(p).waitFor(); await p.waitForFunction(() => { const c = document.querySelector('[data-testid=paper]'); return c && c.querySelector('img') && !/Loading/.test(c.innerText) && [...c.querySelectorAll('img')].every((i) => i.complete && i.naturalWidth > 0); }); return cardOf(p); };
  const fresh = async (p) => { await p.goto(WEB + '/patients'); await p.getByTestId('patient-list').waitFor(); };

  // ---- F1
  await fax(paper(`REFERRAL\n${head('Ruth')}Phone: 214-555-0163\nReason for referral: cataract evaluation\nReferring provider: Dr. Ellen Sampleworth`), 'Pretend Eye Care');
  await fresh(f); let c = await look(f, `Ruth ${last}`); check(await c.getByTestId('paper-kind').inputValue() === 'referral' && /cataract evaluation from Dr\. Ellen Sampleworth/.test(flat(await c.innerText())), 'F1 the referral says what for and from whom: ' + flat(await c.innerText())); await shot(f, 'referral');
  await c.getByTestId('register').click(); await c.waitFor({ state: 'detached' }); await f.locator('.li').filter({ hasText: last }).filter({ hasText: 'Referred by Dr. Ellen Sampleworth' }).locator('input').first().waitFor();
  const ruth = sql(`SELECT patient_id FROM patients WHERE last_name = ${lit(last)} AND first_name = 'Ruth'`); check(ruth && !ruth.includes('\n') && filed(ruth) === 'referral 1' && sql(`SELECT count(*) FROM recalls WHERE patient_id = ${lit(ruth)} AND status = 'due'`) === '1', 'F1 one press: one chart, the paper on it, one visit to book, and its booking form is open'); await shot(f, 'booking');

  // ---- F2
  const report = paper(`CONSULTATION REPORT\n${head('Ines')}Impression: early disease.\nFrom: Dr. Amir Notreal`); await fax(report, 'Invented Retina Group');
  await fresh(f); c = await look(f, 'Ines'); await c.getByTestId('paper-answers').waitFor(); check(await c.getByTestId('paper-file').isDisabled(), 'F2 the chart is filled in, but nobody says in advance that it answers the referral');
  await c.getByTestId('paper-answers').getByText(/retina/i).click(); await c.getByTestId('paper-file').dblclick(); await c.waitFor({ state: 'detached' });
  check(filed(ines) === 'report 1' && sql(`SELECT count(*) FROM tasks WHERE patient_id = ${lit(ines)} AND kind = 'referral' AND status = 'open'`) === '0', 'F2 a double click files it once, and the referral is closed by its report');
  const d = await open('provider'); await d.locator('.qlist.one .li').filter({ hasText: last }).filter({ hasText: 'Ines' }).filter({ hasText: /report/i }).first().waitFor(); check(true, 'F2 the doctor has it to read');

  // ---- F4 the same words again
  const again = await fax(report, 'Invented Retina Group'); check(again.was === 'filed' || again.status !== 'waiting', `F4 the very same fax does not wait a second time (${JSON.stringify(again)})`);

  // ---- F3
  const wrong = born.Otto.slice(0, 3) + (Number(born.Otto[3]) + 1) % 10 + born.Otto.slice(4); await fax(paper(`LABORATORY REPORT\n${head('Otto', wrong)}Glucose 101`), 'Demo Laboratory');
  await fresh(f); c = await look(f, `Otto ${last}`); check(await c.getByTestId('paper-file').count() === 0, 'F3 another birthday: nobody is chosen');
  await c.locator('.likely button').filter({ hasText: 'Otto' }).click(); await c.getByTestId('paper-differs').waitFor(); check((await c.getByTestId('paper-differs').innerText()).includes(us(wrong)) && await c.getByTestId('paper-file').isDisabled(), 'F3 what does not fit is said, and the button waits for a tick'); await shot(f, 'differs');
  await c.getByTestId('paper-differs').locator('input').check(); await c.getByTestId('paper-file').click(); await c.waitFor({ state: 'detached' }); check(filed(otto) === 'report 1', 'F3 after the tick it is on his chart');
  await fax(paper(`LABORATORY REPORT\n${head('Ines')}Glucose 99`, `LABORATORY REPORT\n${head('Otto')}Glucose 140`), 'Two in one');
  await fresh(f); c = await look(f, 'Ines'); check(await c.locator('figure input').nth(1).isChecked() === false && /may be somebody else/.test(await c.innerText()), 'F3 two patients in one fax: the second page is not ticked and says why'); await shot(f, 'two');
  await c.getByTestId('paper-file').click(); await c.waitFor({ state: 'detached' }); await fresh(f); c = await look(f, 'Otto'); await c.getByTestId('paper-file').click(); await c.waitFor({ state: 'detached' });
  check(filed(ines) === 'report 1,report 1' && filed(otto) === 'report 1,report 1' && sql(`SELECT count(*) FROM imaging_instances i JOIN imaging_studies s USING (study_id) WHERE s.patient_id IN (${lit(ines)}, ${lit(otto)}) AND s.kind = 'outside_report'`) === '4', 'F3 each page is on its own chart');

  // ---- F4
  await fax(paper(`SPECIAL OFFER ${tag}\n40% off every cartridge. Order now! Call to be removed from our fax list.`), 'Bargain Toner'); await fresh(f); c = await look(f, 'Bargain Toner');
  if (await c.getByTestId('paper-aside').count() === 0) { await c.getByTestId('paper-nobody').click(); await c.locator('input').first().fill('advertisement'); } await c.getByTestId('paper-aside').click(); await c.waitFor({ state: 'detached' });
  await f.getByRole('button', { name: 'Undo', exact: true }).click(); await (await entry(f, 'paper-row', 'Bargain Toner')).waitFor(); check(true, 'F4 a paper put aside comes back with Undo');
  await fresh(second); c = await look(f, 'Bargain Toner'); const two = await look(second, 'Bargain Toner'); for (const x of [c, two]) if (await x.getByTestId('paper-aside').count() === 0) { await x.getByTestId('paper-nobody').click(); await x.locator('input').first().fill('advertisement'); }
  await two.getByTestId('paper-aside').click(); await two.waitFor({ state: 'detached' }); await c.getByTestId('paper-aside').click(); await f.getByText(/meanwhile/).first().waitFor(); check(true, 'F4 a second desk was first: it is said');

  // ---- F5
  const t = await open('technician'); for (const [p, r] of [[t, 'a technician'], [d, 'a doctor']]) check(await p.getByTestId('paper-row').count() === 0 && await p.getByTestId('add-paper').count() === 0, `F5 ${r} has neither papers nor the button`);
  await f.getByTestId('add-paper').setInputFiles({ name: 'scan.pdf', mimeType: 'application/pdf', buffer: paper(`LABORATORY REPORT\n${head('Otto')}Scanned at the desk`) }); await cardOf(f).getByTestId('paper-file').waitFor().catch(async (e) => { await shot(f, 'scan'); console.log(flat(await f.getByTestId('patient-list').textContent()).slice(-1500)); throw e; }); check(true, 'F5 a paper scanned at the desk opens at once');
  check(!errs.length, 'no script errors ' + errs.join('; ')); await browser.close(); fs.rmSync(tmp, { recursive: true });
})().catch((e) => { console.error(e); process.exit(1); });
