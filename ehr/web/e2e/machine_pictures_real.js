// Pictures the eye machines send by themselves, on the REAL stack (next start + FastAPI + PostgreSQL; run by e2e/real_stack.sh): a made-up machine (ehr/bridge/fake_machine.py) speaks real DICOM with
// the bridge. A patient picked from the machine's list: the pictures appear on the open visit, nobody presses anything. A name typed at the machine: they wait, in one line with one button, and are on
// nobody's chart before a person has said whose they are. Made-up pictures of made-up eyes only.
const { chromium } = require('playwright');
const { execFileSync, spawn } = require('child_process');
const crypto = require('crypto'), net = require('net'), fs = require('fs'), os = require('os'), path = require('path');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234';
let count = 0; const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); count++; console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, secrets = {}, users = {};
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret
  if (!users[seeded]) {
    const email = `mp-${crypto.randomBytes(3).toString('hex')}-${seeded}`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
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
const BRIDGE = path.join(__dirname, '../../bridge'), BACKEND = path.join(__dirname, '../../backend');
const free = () => new Promise((ok) => { const s = net.createServer().listen(0, '127.0.0.1', () => { const { port } = s.address(); s.close(() => ok(port)); }); });

(async () => {
  const browser = await chromium.launch(), tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'pictures-')), port = await free();
  // ---- the key and the program, set up the way the README says
  execFileSync('python', ['-m', 'app.connect_machines', 'new', execFileSync('psql', [OWNER, '-Atc', "SELECT c.name FROM clinics c JOIN users u USING (clinic_id) WHERE u.email = 'technician@demo.example'"]).toString().trim(), 'Testing room', path.join(tmp, 'machine.key')], { cwd: BACKEND, env: { ...process.env, APP_MODE: 'test', OWNER_DATABASE_URL: OWNER } });
  fs.writeFileSync(path.join(tmp, 'bridge.json'), JSON.stringify({ ...JSON.parse(fs.readFileSync(path.join(BRIDGE, 'bridge.example.json'))), ehr: WEB + '/api', port }));
  const bridge = spawn('python', [path.join(BRIDGE, 'bridge.py'), path.join(tmp, 'bridge.json')]); let said = '';
  bridge.stdout.on('data', (x) => { said += x; }); bridge.stderr.on('data', (x) => { said += x; });
  process.on('exit', () => bridge.kill());
  for (let i = 0; i < 100 && !said.includes('waiting for'); i++) await new Promise((r) => setTimeout(r, 100));
  const machine = (...args) => execFileSync('python', [path.join(BRIDGE, 'fake_machine.py'), '--to', `127.0.0.1:${port}`, ...args]).toString();

  const doc = await apiLogin('provider@demo.example'), last = 'Optik' + crypto.randomBytes(3).toString('hex'), tag = last.toLowerCase();
  const patient = async (first_name, dob) => (await api('/patients?confirm_new=true', { token: doc, body: { first_name, last_name: last, dob } })).patient_id;
  const visit = async (patient_id) => (await api('/encounters', { token: doc, body: { patient_id } })).encounter_id;
  const studies = async (id) => (await api(`/patients/${id}/imaging`, { token: doc })).studies;
  const someday = () => new Date(Date.UTC(1935 + crypto.randomInt(50), crypto.randomInt(12), 1 + crypto.randomInt(28))).toISOString().slice(0, 10), dob = { ines: someday(), otto: someday(), nemo: someday() };      // nobody else of an earlier run has them
  const ines = await patient('Ines', dob.ines), otto = await patient('Otto', dob.otto), EI = await visit(ines); await visit(otto);

  // ---- 1. picked from the machine's list: on the open visit, by itself
  const page = await signIn(browser, 'provider@demo.example', { width: 1280, height: 900 });
  await page.goto(`${WEB}/visit?id=${EI}`); await page.getByTestId('no-imaging').waitFor();
  const sent = machine('--patient', last + '^Ines');
  check((sent.match(/stored/g) ?? []).length === 8 && !/FAILED/.test(sent), 'the machine sends eight pictures of the patient it took from the list, and hears "stored" each time');
  await page.getByTestId('no-imaging').waitFor({ state: 'detached', timeout: 45000 });
  await page.locator('[data-testid=imaging] img').first().waitFor();
  const got = await studies(ines);
  check(got.length === 8 && got.every((s) => s.encounter_id === EI && ['OD', 'OS'].includes(s.eye)), 'they stand on the open visit by themselves: nobody pressed anything, right and left from the file');
  check(!await page.getByTestId('held-pictures').locator('.callout').count(), 'and nothing is asked about them');
  await page.waitForFunction(() => [...document.querySelectorAll('[data-testid=imaging] img')].filter((i) => i.complete && i.naturalWidth).length >= 2);
  await page.locator('#scans').scrollIntoViewIfNeeded(); await shot(page, '1_by_itself');

  // ---- 2. a name typed at the machine, one letter off: on nobody's chart, one line on the technician's list
  machine('--typed', last + '^Oto', dob.otto.replace(/-/g, ''), '--only', 'oct_macula');
  check((await studies(otto)).length === 0, 'a misspelled name: nothing is on the chart');
  const tech = await signIn(browser, 'technician@demo.example', { width: 1180, height: 820 });
  const row = tech.locator(`.one .li[data-patient="${otto}"]`); await row.getByText('2 pictures to check').waitFor({ timeout: 30000 });
  check(/2 pictures to check/.test(await row.innerText()), 'the patient’s own row on the list says that two pictures are to be checked');
  check(await row.locator('.a').first().locator('button:visible').count() <= 2 && !/Put/.test(await row.innerText()), 'with no new button beside what the row had');
  await row.getByTestId('row-show').click();
  const thing = row.getByTestId('pictures-row'); await shot(tech, '2_waiting'); await thing.getByRole('button', { name: /^Look at/ }).click();
  const card = tech.getByTestId('arrival'); await card.locator('img').nth(1).waitFor(); await tech.waitForFunction(() => [...document.querySelectorAll('.arrival img')].every((i) => i.complete && i.naturalWidth));
  check(/No patient here has exactly this name and birthday/.test(await card.innerText()) && (await card.innerText()).includes(`${last}, Oto`), 'the card shows the pictures, the name in the file and why they wait');
  await shot(tech, '3_card');
  const buttons = (await card.locator('button:visible').allInnerTexts()).filter(Boolean);
  check(buttons.length === 1 && buttons[0] === `Put 2 pictures on Otto ${last}’s chart`, 'one button, and it names the patient: ' + buttons);
  await card.getByTestId('arrival-file').click(); await card.getByRole('alert').waitFor();
  check((await studies(otto)).length === 0 && await card.getByTestId('arrival-file').isDisabled(), 'the name is not the same, so a reason is needed first');
  await card.getByLabel('Why are you sure?').fill('I took them, the name was typed wrong'); await shot(tech, '4_reason'); await card.getByTestId('arrival-file').click();
  await tech.getByText(`2 pictures are Otto ${last}’s now, on the visit.`).waitFor();
  const of = await studies(otto);
  check(of.length === 2 && of.every((s) => s.instances[0].identity_check === 'mismatch_confirmed' && s.created_by_name && s.sent_by === 'OCT room 2'), 'then they are on the visit, with who said so and which machine');
  check(await row.getByTestId('pictures-row').count() === 0, 'and the line is gone');

  // ---- 3. nobody here has this name: found by hand, or put aside and taken back
  machine('--typed', `Nemo${tag}^Anna`, dob.nemo.replace(/-/g, ''), '--only', 'fundus_photo', '--eye', 'R');
  await tech.reload(); const nobody = tech.locator('.one .li', { hasText: `Nemo${tag}` }); await nobody.waitFor();
  check(!await nobody.getAttribute('data-patient'), 'a name nobody has stands on a row of its own');
  await nobody.getByRole('button', { name: /^Look at/ }).click(); await card.waitFor();
  check(!await card.getByTestId('arrival-file').count(), 'without a button before a patient was chosen');
  await card.getByTestId('arrival-menu').click(); await tech.getByRole('menuitem', { name: /put aside/ }).click();
  await card.getByLabel(/nobody/).fill('a test of the camera'); await card.getByRole('button', { name: 'Put 1 picture aside' }).click();
  await tech.getByText('1 picture put aside. The file is kept.').waitFor(); check(!await nobody.count(), 'put aside: off the list');
  await tech.getByRole('button', { name: 'Undo' }).click(); await nobody.waitFor(); check(true, 'and Undo brings it back');
  const put = async () => { await nobody.getByRole('button', { name: /^Look at/ }).click(); await card.getByTestId('arrival-menu').click(); await tech.getByRole('menuitem', { name: /put aside/ }).click(); await card.getByLabel(/nobody/).fill('a test of the camera'); await card.getByRole('button', { name: 'Put 1 picture aside' }).click(); await nobody.waitFor({ state: 'detached' }); };
  await put(); await tech.reload(); await tech.getByTestId('pictures-aside').locator('summary').click();
  const gone = tech.getByTestId('aside-list').locator('.row', { hasText: `Nemo${tag}` }); await gone.waitFor(); check(/a test of the camera/.test(await gone.innerText()), 'later it is found again behind one folded line at the end of the list, with who put it aside and why');
  await shot(tech, '6_aside'); await gone.getByRole('button', { name: 'Take back' }).click(); await nobody.waitFor(); check(true, 'and can be taken back there');
  await nobody.getByRole('button', { name: /^Look at/ }).click(); await card.getByLabel('Search patients').fill(`${last} Ines`); await card.locator('.qlist .li').first().click();
  check((await card.getByTestId('arrival-file').innerText()) === `Put 1 picture on Ines ${last}’s chart`, 'a patient found with the search: the button names them');
  await card.getByTestId('arrival-menu').click(); await tech.getByRole('menuitem', { name: 'Another patient' }).click(); check(!await card.getByTestId('arrival-file').count(), 'and the choice can be taken back');

  // ---- 4. beside the patient's own scans: the same line and the same card
  machine('--typed', last + '^Inez', dob.ines.replace(/-/g, ''), '--only', 'visual_field', '--eye', 'L');
  await tech.goto(`${WEB}/intake?id=${EI}`); const line = tech.getByTestId('held-pictures').locator('.callout'); await line.waitFor();
  check(/1 picture from Visual field room may be this patient’s/.test(await line.innerText()), 'the technician’s page of the visit says it too');
  await line.getByRole('button', { name: 'Look' }).click(); await card.locator('img').waitFor(); await line.scrollIntoViewIfNeeded(); await shot(tech, '5_intake');
  await card.getByTestId('arrival-file').click(); await card.getByLabel('Why are you sure?').fill('typed with a z'); await card.getByTestId('arrival-file').click();
  await tech.getByTestId('held-pictures').getByText(`1 picture is Ines ${last}’s now, on the visit.`).waitFor(); check((await studies(ines)).length === 9 && !await line.count(), 'one card later it is on the visit');
  // ---- 5. the physician's page, which has scans to read by now, moves nothing under the finger
  await page.getByTestId('more-pictures').waitFor({ timeout: 45000 }); check(await page.getByTestId('more-pictures').locator('button').count() === 1, 'the physician’s page says that there are more pictures, and shows them on a press');
  // ---- 6. the machine is still set to Ines when the next patient sits down
  machine('--patient', last + '^Ines', '--only', 'oct_macula');
  check((await studies(ines)).length === 9, 'the same pictures of the same patient once more: not on the chart');
  await page.goto(`${WEB}/patient?id=${ines}`); const held = page.getByTestId('held-pictures').locator('.callout').first(); await held.waitFor();
  check(/2 pictures from OCT room 2 may be this patient’s/.test(await held.innerText()) && /still have been set/.test(await held.innerText()), 'the physician’s chart says so, without unfolding anything');
  await held.getByRole('button', { name: 'Look' }).click(); const c2 = page.getByTestId('arrival'); await c2.locator('img').nth(1).waitFor();
  check(!await c2.getByTestId('arrival-file').count(), 'and nobody is chosen: not even the patient whose page this is'); await shot(page, '7_doubt');
  await c2.getByRole('radio').check(); check((await c2.getByTestId('arrival-file').innerText()) === `Put 2 pictures on Ines ${last}’s chart`, 'the button comes with the choice');
  check(!new RegExp(last, 'i').test(said), 'the program between them prints no name');
  await browser.close(); bridge.kill(); console.log(`${count} checks passed`); process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
