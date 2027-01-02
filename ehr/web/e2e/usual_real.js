// Real-stack check of what this doctor usually writes (backend/app/usual.py, components/encounter/Usual.tsx):
//  1. a doctor without a habit sees nothing of it, nor does one whose list cannot be read;
//  2. Follow-up and Plan: the list hangs below the box that has the cursor, moves nothing, chooses nothing in advance; a press or the arrow keys write exactly those words; Escape closes only the list;
//  3. "Write the prescription" without directions: the doctor's own for that very medicine as words to press, none marked; what is pressed is what is signed;
//  4. a laptop, a tablet and a phone: every line of the list can be pressed, nothing lies over it.
// Synthetic patients only. Run: E2E_REBUILD=1 E2E_SCRIPTS=usual_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { noteSaved, visitScreen } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
function own(seeded) {   // a fresh copy of a seeded account with a known TOTP secret (as missed_treatment_real.js)
  if (!users[seeded]) {
    const email = `rx-${crypto.randomBytes(3).toString('hex')}-${seeded}`;
    const secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    execFileSync('psql', [OWNER, '-q', '-v', 'ON_ERROR_STOP=1', '-c', `INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(seeded)}`]);
    users[seeded] = email; secrets[email] = secret;
  }
  return users[seeded];
}
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const same = (a, b, msg) => check(JSON.stringify(a) === JSON.stringify(b), `${msg}: ${JSON.stringify(a)}`);
async function api(path, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + path, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${path} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
async function apiLogin(seeded) {
  const email = own(seeded);
  const r = await api('/auth/login', { body: { email, password: PASSWORD } });
  return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token;
}

(async () => {
  const desk = await apiLogin('frontdesk@demo.example'), prov = await apiLogin('provider@demo.example'), PROV = own('provider@demo.example');
  const psql = (q) => execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
  const patient = async () => (await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Hanna', last_name: 'Habit' + crypto.randomBytes(3).toString('hex'), dob: '1950-05-02', insurance_payer_id: 'DEMO1', insurance_member_id: 'M7' } })).patient_id;
  const visit = async (transcript) => { const P = await patient(), E = (await api('/encounters', { token: prov, body: { patient_id: P } })).encounter_id; await api(`/encounters/${E}/process`, { token: prov, body: { transcript } }); return { P, E }; };
  // three signed notes of this doctor (one medicine as a tablet, too), as signing leaves them (signing itself is tested elsewhere)
  const habit = async () => { for (let k = 0; k < 3; k++) { const P = await patient(), c = { findings: { plan_text: 'Warm compresses twice a day. Lid scrubs at bedtime. Her niece Peggy drives her.' }, follow_up: k ? 'Return in 4 weeks' : 'Return in 4 weeks.', medications: [{ name: 'prednisolone acetate 1%', eye: 'OU', sig: 'one drop four times a day' }, { name: 'prednisolone', eye: 'NA', sig: '40 mg daily' }] };
    psql(`SET session_replication_role = replica; WITH e AS (INSERT INTO encounters (clinic_id, patient_id, provider_id, date_of_service, status) SELECT p.clinic_id, p.patient_id, u.user_id, current_date - 40, 'signed' FROM patients p, users u WHERE p.patient_id = '${P}' AND u.email = ${lit(PROV)} RETURNING clinic_id, encounter_id) INSERT INTO notes (clinic_id, encounter_id, version, kind, content) SELECT clinic_id, encounter_id, 1, 'signed', ${lit(JSON.stringify(c))}::jsonb FROM e`); } };
  const browser = await chromium.launch(); let page;
  try {
    page = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage(); const errs = []; page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', PROV); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[PROV])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
    const t = (id) => page.getByTestId(id), list = t('usual'), lines = () => list.locator('[role=option]'), plan = page.locator('#f-plan_text'), back = page.locator('#fu');
    const shot = async (n) => { if (process.env.E2E_SHOTS) { require('fs').mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: `${SHOTS}/usual_${n}.png` }); } };
    const open = async (v) => { await page.goto(`${WEB}/visit?id=${v.E}`); check(await visitScreen(page) === 'workspace', 'the new visit screen'); await plan.waitFor(); await noteSaved(page).catch(() => {}); };
    const answered = () => page.waitForResponse((r) => r.url().endsWith('/usual-choices')), where = () => page.evaluate(() => [...document.querySelectorAll('#f-assessment_text, #f-plan_text, #fu, [data-testid=review-sign], [data-testid=review]')].map((e) => Math.round(e.getBoundingClientRect().top)).join());
    const SAY = 'Lids with meibomian gland dysfunction both eyes. Assessment: dry eye syndrome both eyes. Plan: none.';

    // ---- 1. no habit, no answer
    const a = await visit(SAY); await open(a); let got = answered(); await back.click(); await got; await page.waitForTimeout(300); check(await list.count() === 0, 'a doctor without a habit sees no list'); 
    await habit(); await page.route('**/usual-choices', (r) => r.fulfill({ status: 404, body: '{"detail":"no"}' })); await open(a); await back.click(); await page.waitForTimeout(400); await page.keyboard.type('9');
    check(await list.count() === 0 && /9$/.test(await back.inputValue()), 'a list that cannot be read: the box is the box it was'); await page.unroute('**/usual-choices'); await page.keyboard.press('Backspace');

    // ---- 2. follow-up and plan
    await open(a); check(await list.count() === 0, 'nothing stands there before a box has the cursor');
    await back.fill(''); await back.blur(); await page.waitForTimeout(300); const stood = await where(); await back.click(); await list.waitFor();
    check((await lines().allInnerTexts()).join() === 'Return in 4 weeks', 'the follow-up this doctor writes'); check(await where() === stood, 'and nothing on the page has moved'); check(await list.locator('[aria-selected=true]').count() === 0, 'none is chosen in advance'); await shot('followup');
    await page.keyboard.press('Enter'); check(await back.inputValue() === '', 'Enter alone writes nothing');
    await page.keyboard.press('Escape'); check(await list.count() === 0 && await back.evaluate((e) => e === document.activeElement), 'Escape closes the list and nothing else');
    await page.keyboard.type('4'); await list.waitFor(); await page.keyboard.press('ArrowDown'); await page.keyboard.press('Enter'); check(await back.inputValue() === 'Return in 4 weeks' && await list.count() === 0, 'arrow down and Enter write it');
    await plan.fill('Start artificial tears.'); await plan.press('End'); await page.keyboard.type(' war'); await list.waitFor(); await shot('plan');
    check((await lines().allInnerTexts()).join() === 'Warm compresses twice a day.', 'a sentence that is begun goes on in the doctor\'s words'); await page.waitForTimeout(500); await lines().first().click();
    check(await plan.inputValue() === 'Start artificial tears. Warm compresses twice a day.', 'one press writes that sentence and leaves the rest'); check(await plan.evaluate((e) => e === document.activeElement), 'the cursor stays in the box');
    await page.keyboard.type(' her'); await page.waitForTimeout(300); check(await list.count() === 0, 'what was about one patient is never offered'); for (let k = 0; k < 4; k++) await page.keyboard.press('Backspace');
    // as typed: the cursor behind the new words also with lines below, undo brings back what was there, and the list is not in the way of a cursor that only moves
    const was = await plan.inputValue(); await plan.fill('warm\nOrder an OCT of the macula.'); await plan.evaluate((e) => { e.setSelectionRange(4, 4); }); await page.keyboard.type(' '); await page.keyboard.type('c'); await list.waitFor(); await page.waitForTimeout(450); await lines().first().click();
    check(await plan.inputValue() === 'Warm compresses twice a day.\nOrder an OCT of the macula.' && await plan.evaluate((e) => e.selectionStart) === 28, 'the line below stays, the cursor stands behind the new words');
    await page.keyboard.press('Control+z'); check((await plan.inputValue()).startsWith('warm'), 'undo brings back what was typed: ' + JSON.stringify(await plan.inputValue()));
    await plan.fill('Start artificial tears. lid'); await list.waitFor(); await page.keyboard.press('ArrowDown'); await page.keyboard.type(' s'); await page.keyboard.press('Enter'); check(!/Lid scrubs/.test(await plan.inputValue()), 'a line that was marked is not taken after more was typed');
    await plan.fill('Start artificial tears. lid'); await page.keyboard.press('Home'); check(await list.count() === 0, 'the cursor goes elsewhere: the list is gone'); await page.keyboard.press('End'); await page.waitForTimeout(200); check(await list.count() === 0, 'and moving the cursor never opens it');
    await plan.fill('Avoid: contact lenses. lid'); await page.waitForTimeout(300); check(await list.count() === 0, 'behind "Avoid:" nothing is offered'); await plan.fill(was);
    await plan.blur(); await noteSaved(page).catch(() => {}); await page.waitForTimeout(1500);
    const kept = JSON.parse(psql(`SELECT content FROM physician_drafts WHERE encounter_id = '${a.E}' ORDER BY revision DESC LIMIT 1`)); check(kept.follow_up === 'Return in 4 weeks' && kept.findings.plan_text.endsWith('Warm compresses twice a day.'), 'both are saved like typed words');

    // ---- 3. the prescription
    const b = await visit('Cornea clear both eyes. Anterior chamber with 2 plus cell right eye. Assessment: iritis right eye. Plan: Start prednisolone acetate 1% right eye.'); await open(b);
    const card = page.locator('[data-testid=review-item]', { hasText: /prednisolone/i }).first(); await card.getByRole('button', { name: 'Write the prescription' }).click(); const form = t('write-rx'), usual = t('usual-directions'); await usual.waitFor();
    check(await form.getByLabel('Directions').inputValue() === '' && await t('write-rx-file').isDisabled(), 'nothing is filled in by itself'); check(await usual.locator('[aria-pressed=true]').count() === 0, 'and nothing is marked'); check(!/40 mg/.test(await usual.innerText()), 'the tablet of that name is not offered for a drop'); await shot('rx');
    await form.getByLabel('Directions').fill('every hour'); check(await usual.count() === 0, 'typed directions: the words go away'); await form.getByLabel('Directions').fill(''); await usual.waitFor(); await page.waitForTimeout(500);
    await usual.getByRole('button').click(); check(await form.getByLabel('Directions').inputValue() === 'one drop four times a day', 'a press writes the directions'); check(/right eye: one drop four times a day/.test(await t('write-rx-file').innerText()), 'the button says what it will file');
    await form.getByLabel('Medicine').fill('prednisolone phosphate 1%'); await page.waitForTimeout(200); check(await usual.count() === 0, 'another medicine: none of it');
    await form.getByLabel('Medicine').fill('prednisolone acetate 1%'); await t('write-rx-file').click(); await form.waitFor({ state: 'detached' }); await page.waitForTimeout(1500);
    const rx = JSON.parse(psql(`SELECT content FROM physician_drafts WHERE encounter_id = '${b.E}' ORDER BY revision DESC LIMIT 1`)).medications.map((m) => [m.name, m.eye, m.sig].join(' / ')).join(); check(rx === 'prednisolone acetate 1% / OD / one drop four times a day', 'the note holds exactly that line');

    // ---- 4. every size
    for (const [w, h] of [[1366, 768], [1024, 768], [820, 1180], [390, 844]]) {
      await page.setViewportSize({ width: w, height: h }); await open(a); await back.fill(''); await back.blur(); await back.click(); await list.waitFor(); await page.waitForTimeout(500);
      for (const [box, type] of [[back, ''], [plan, ' lid']]) {
        if (type) { await back.press('Escape'); await list.waitFor({ state: 'detached' });      // the open list of the box above may lie over this one: a person's press closes it first
          await box.click(); await box.press('Control+End'); await page.keyboard.type(type); await list.waitFor(); await page.waitForTimeout(450); } await shot(`${w}_${type ? 'plan' : 'followup'}`);
        const hit = await lines().last().evaluate((e) => { const r = e.getBoundingClientRect(), x = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return { on: !!x && e.contains(x), wide: r.left >= 0 && r.right <= innerWidth, by: x?.outerHTML.slice(0, 80) }; }); check(hit.on && hit.wide, `${w} x ${h}: the last line of the list can be pressed ${hit.on ? '' : hit.by}`);
        if (type) for (let k = 0; k < type.length; k++) await page.keyboard.press('Backspace');
      }
    }
    check(!errs.length, 'no page errors ' + errs.join(' | '));
    console.log('PASS usual_real');
  } catch (e) { await page?.screenshot({ path: `${SHOTS}/usual_failure.png`, fullPage: true }).catch(() => {}); throw e; }
  finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
