// Numbers out of the eye machines' own files on the REAL stack (next start + FastAPI + PostgreSQL; run by e2e/real_stack.sh; app/machine_files.py, app/visual_field.py).
// The pressure machine's file fills the pressure boxes of the technician's page: at once when it is plainly this patient's from today, after a tick when something is not
// sure, never when it names somebody else. The visual field machine's file shows its numbers and a picture drawn from them. Made-up files only.
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const crypto = require('crypto'), fs = require('fs'), os = require('os'), path = require('path');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234';
let count = 0; const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, secrets = {}, users = {};
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret
  if (!users[seeded]) {
    const email = `mf-${crypto.randomBytes(3).toString('hex')}-${seeded}`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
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
// a CT-1P's file the way the JOIA standard writes it; the clinic's day is UTC here
const now = () => new Date().toISOString();

(async () => {
  const browser = await chromium.launch(), tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'machine-'));
  const tech = await apiLogin('technician@demo.example'), doc = await apiLogin('provider@demo.example');
  const last = 'Machine' + crypto.randomBytes(3).toString('hex'), dob = '1949-05-06';
  const patient = async (first_name) => (await api('/patients?confirm_new=true', { token: doc, body: { first_name, last_name: last, dob } })).patient_id;
  const visit = async (patient_id) => (await api('/encounters', { token: doc, body: { patient_id } })).encounter_id;
  const file = async (id) => (await api(`/encounters/${id}`, { token: doc })).findings ?? {};
  // the files are made by the same helpers as the backend's tests
  const xml = (name, { first = '', family = '', born = '', day, time, r = [17, 19, 21], l = [17, 18, 19] }) => {
    const p = path.join(tmp, name + '.xml');
    execFileSync('python', ['-c', `import sys, json; from tests.test_machine_files import joia; a = json.loads(sys.argv[1]); s = lambda x: (x, sum(x) // len(x)) if x else None
open(sys.argv[2], 'wb').write(joia(r=s(a['r']), l=s(a['l']), first=a['first'], last=a['family'], dob=a['born'], day=a['day'], time=a['time']))`, JSON.stringify({ first, family, born, r, l, day: day ?? now().slice(0, 10), time: time ?? now().slice(11, 19) }), p], { cwd: path.join(__dirname, '../../backend') });
    return p;
  };
  const A = await patient('Ines'), B = await patient('Otto'), EA = await visit(A), EB = await visit(B);

  const page = await signIn(browser, 'technician@demo.example', { width: 1180, height: 820 });
  const box = (e) => page.locator(`[aria-label="IOP (mmHg) ${e}"]`), choose = (p) => page.setInputFiles('[data-testid=machine-file]', p), card = page.getByTestId('machine-card'), save = () => page.click('button:text-is("Save") >> nth=0');
  const values = async () => [await box('OD').inputValue(), await box('OS').inputValue()].join();

  // ---- 1. plainly this patient's, from today: the boxes are filled, nothing is saved before Save
  await page.goto(`${WEB}/intake?id=${EA}`);
  await choose(xml('a', { first: 'Ines', family: last, born: dob }));
  await page.getByTestId('from-iop_od').waitFor();
  check(await values() === '19,18' && !await card.count(), 'one choice of a file: both pressures stand in their boxes');
  const line = await page.getByTestId('from-iop_od').innerText();
  check(/TOPCON CT-1P.*17, 19, 21, average 19.*Not saved yet/.test(line) && (await file(EA)).iop_od === undefined, 'with the readings below them, and nothing is saved yet: ' + line);
  await shot(page, '1_filled');
  await save(); await page.waitForSelector('text="Saved"');
  const f = await file(EA);
  check(f.iop_od === 19 && f.iop_os === 18 && /^TOPCON CT-1P, .*: 17, 19, 21, average 19$/.test(f.machine_od), 'Save stores the numbers with their source');
  check(!/Not saved/.test(await page.getByTestId('from-iop_od').innerText()), 'the source stays under the box');

  // ---- 2. a number corrected by hand is not the machine's any more
  await box('OD').fill('21');
  check(!await page.getByTestId('from-iop_od').count() && await page.getByTestId('from-iop_os').count() === 1, 'a typed number has no source, the other eye keeps its own');
  await save(); await page.click('button:has-text("Replace with my values")'); await page.waitForSelector('text="Saved"');
  const g = await file(EA); check(g.iop_od === 21 && !g.machine_od && /CT-1P/.test(g.machine_os), 'on file as well');

  // ---- 3. another patient's file, and a file that was used already
  await page.goto(`${WEB}/intake?id=${EB}`); await page.getByTestId('machine').waitFor();
  await choose(xml('b_wrong', { first: 'Ines', family: last, born: dob }));
  await page.waitForSelector('[data-testid=machine-msg]:has-text("names another patient")');
  check(await values() === ',' && !await card.count(), "somebody else's file gives no number at all");

  // ---- 4. no name in the file: looked at first
  const nameless = xml('b', { r: [25, 27], l: null });
  await box('OD').fill('15'); await choose(nameless); await card.waitFor();
  const words = await card.innerText(), use = card.locator('button.primary');
  check(/does not say whose measurement it is/.test(words) && /26 mmHg/.test(words) && /The box holds 15/.test(words) && /Left eye: nothing in the file/.test(words), 'a card says what the file holds and what is not sure');
  check(await use.isDisabled() && await values() === '15,', 'nothing can be used before the tick, and the typed number stands');
  await shot(page, '2_not_sure');
  await page.click('button:has-text("Save and send to doctor")'); await page.waitForSelector('text=say below whether the numbers');
  check(!(await api(`/encounters/${EB}`, { token: doc })).intake_done_at, 'an open card holds the hand-over');
  await choose(nameless); await card.waitFor();
  await card.locator('input[type=checkbox]').check(); await use.click();
  check(await values() === '26,' && !await card.count(), "ticked and pressed: the file's number stands in the box");
  await save(); await page.click('button:has-text("Replace with my values")'); await page.waitForSelector('text="Saved"');
  check(/checked by .*does not say whose/.test((await file(EB)).machine_od), 'on file: who checked it, and what was not sure');

  // ---- 5. the same file at another patient's visit
  const EC = await visit(await patient('Uma'));
  await page.goto(`${WEB}/intake?id=${EC}`); await page.getByTestId('machine').waitFor(); await choose(nameless);
  await page.waitForSelector('[data-testid=machine-msg]:has-text("already used at another visit")'); check(await values() === ',', 'is refused');
  // used elsewhere between looking and saving: the numbers leave the boxes, or the next Save would keep them as typed
  const late = xml('c', { r: [14, 14], l: [13, 13] });
  await choose(late); await card.waitFor(); await card.locator('input[type=checkbox]').check(); await use.click(); check(await values() === '14,13', 'another nameless file fills them');
  const ED = await visit(await patient('Theo')), t = await api(`/encounters/${ED}/machine-file`, { token: tech, raw: fs.readFileSync(late) });
  await api(`/encounters/${ED}/findings`, { method: 'PUT', token: tech, body: { iop_od: 14, iop_os: 13, machine: [{ token: t.token, checked: true, eyes: ['OD', 'OS'] }] } });
  await save(); await page.waitForSelector('text=already used at another visit');
  check(await values() === ',' && (await file(EC)).iop_od === undefined, 'saved at another visit meanwhile: refused, and the boxes are empty again');

  // ---- 5b. found by a reviewer: a file for each eye, a file that is still being read, a card left behind
  const named = { first: 'Uma', family: last, born: dob }, one = xml('e1', { ...named, r: [31, 31], l: null }), two = xml('e2', { ...named, r: null, l: [16, 16] });
  await page.goto(`${WEB}/intake?id=${EC}`); await page.getByTestId('machine').waitFor();
  await choose(one); await page.getByTestId('from-iop_od').waitFor(); await choose(two); await page.getByTestId('from-iop_os').waitFor();
  check(await values() === '31,16' && /31 stays in its box/.test(await page.getByTestId('machine-msg').innerText()), "a machine that writes one file per eye: the second does not take the first eye's number away");
  await save(); await page.waitForSelector('text="Saved"'); const both = await file(EC);
  check(both.iop_od === 31 && both.iop_os === 16 && both.machine_od && both.machine_os, 'both are saved, each with its source');
  await choose(xml('e3', { ...named, r: [26], l: null })); await card.waitFor();
  check(/Left eye:.*nothing in the file\s*16 stays in its box/.test(await card.innerText()), 'a card names the number that stays when the file holds one eye only');
  await card.getByRole('button', { name: "Use the file" }).click(); await box('OD').fill('31');
  await page.click('button:has-text("Save and send to doctor")'); await page.waitForURL(/\/patients/, { timeout: 8000 });
  check((await file(EC)).iop_od === 31, "a file's number that was typed over again does not hold the hand-over for good");
  const EF = await visit(await patient('Vera')), last2 = xml('f', { r: [33], l: [32] });
  await page.goto(`${WEB}/intake?id=${EF}`); await page.getByTestId('machine').waitFor();
  await page.route('**/machine-file', async (r) => { await new Promise((ok) => setTimeout(ok, 1500)); await r.continue(); });
  await box('OD').fill('20'); await choose(last2); await page.click('button:has-text("Save and send to doctor")'); await page.waitForSelector('text=still being read');
  check(!(await api(`/encounters/${EF}`, { token: doc })).intake_done_at, 'a file that is still being read holds the hand-over');
  await card.waitFor(); page.asked = ''; await page.locator('a[href="/patients"]:visible').first().click(); await page.waitForTimeout(700);
  check(/file are not used yet/.test(page.asked) && page.url().includes('/intake'), 'leaving with an open card asks first');
  await card.getByRole('button', { name: 'Do not use' }).click();

  // ---- 6. the physician: where the pressure came from, and the visual field
  const field = path.join(tmp, 'field.dcm');
  execFileSync('python', ['-c', `import sys; from tests.test_visual_field import field
open(sys.argv[1], 'wb').write(field(eye='L', name=sys.argv[2] + '^Ines', dob='19490506'))`, field, last], { cwd: path.join(__dirname, '../../backend') });
  const s = await api(`/patients/${A}/imaging`, { token: tech, body: { kind: 'visual_field', eye: 'OS', encounter_id: EA } });
  await api(`/imaging/${s.study_id}/instances`, { token: tech, raw: fs.readFileSync(field), type: 'application/dicom' });
  const dr = await signIn(browser, 'provider@demo.example', { width: 1440, height: 900 });
  await dr.goto(`${WEB}/visit?id=${EA}`);
  check(/^from TOPCON CT-1P, /.test(await dr.getByTestId('from-machine').innerText()), 'the eye card says that the left pressure is from the machine, and only that one');
  const scan = dr.locator(`[data-testid=scan][data-study="${s.study_id}"]`);
  await dr.waitForFunction((x) => { const i = document.querySelector(`[data-study="${x}"] img`); return i?.complete && i.naturalWidth > 0; }, s.study_id);
  check(/24-2.*MD -4\.21 dB.*VFI 92%/.test(await scan.getByTestId('field-numbers').innerText()) && await scan.getByTestId('scan-text').inputValue() === '', "the field's numbers and its picture; the read is empty");
  await scan.scrollIntoViewIfNeeded(); await shot(dr, '3_visual_field');
  await scan.locator('button.offer:has-text("Numbers from the file")').click();
  await scan.getByTestId('scan-text').press('End'); await scan.getByTestId('scan-text').pressSequentially(' Superior nasal step.');
  await dr.getByTestId('save-reads').click(); await dr.getByText('1 read saved.').waitFor();
  check(/^24-2.*Superior nasal step\.$/.test((await api(`/imaging/${s.study_id}`, { token: doc })).interpretation), "one press begins the read with them; it is saved like any other");
  await dr.goto(`${WEB}/imaging?id=${s.study_id}`); await dr.waitForFunction(() => { const i = document.querySelector('.tile img'); return i?.complete && i.naturalWidth > 0; }); await shot(dr, '4_viewer');

  await browser.close(); fs.rmSync(tmp, { recursive: true });
  console.log(`\n${count} checks passed`);
})().catch((e) => { console.error(e); process.exit(1); });
