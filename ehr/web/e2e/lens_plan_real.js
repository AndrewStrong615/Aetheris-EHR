// The cataract lens plan on the REAL stack (app/lens_plan.py, components/LensPlan.tsx). Synthetic patients only.
//  L1 the surgeon plans a lens: the sign of the target is needed, unusual things are read once more, the button says what it saves, one eye at a time, leaving asks
//  L2 the day of surgery: the plan is not on the page before the box is typed; the other eye's lens, a wrong birthday = Stop; then the same; the backup lens
//  L3 a plan changed in another window meanwhile is not overwritten; the newest check belongs to the plan that counts
//  L4 one line on the chart and on the open visit; nothing for the front desk; after the operation the plan is over
// Run: E2E_SCRIPTS=lens_plan_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS;
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim();
const secrets = {};
function person(role) {   // a fresh account of the demo clinic with a known second factor
  const email = `lp-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit('Lens ' + role)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}

(async () => {
  const ROLES = ['provider', 'technician', 'frontdesk'], mail = Object.fromEntries(ROLES.map((r) => [r, person(r)])), T = {};
  for (const r of ROLES) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  const tag = Array.from(crypto.randomBytes(5), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join(''), day = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);
  const browser = await chromium.launch(), errs = [], P = {};
  const signIn = async (role) => {
    const p = await (await browser.newContext({ viewport: { width: 1280, height: 860 }, timezoneId: 'UTC', deviceScaleFactor: process.env.E2E_SHOTS ? 2 : 1 })).newPage(); p.setDefaultTimeout(15000); p.on('pageerror', (e) => errs.push(`${role}: ${e.message}`));
    await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")');
    await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.click('button:has-text("Sign in")'); await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); return p;
  };
  for (const r of ROLES) P[r] = await signIn(r);
  const doc = P.provider, tech = P.technician, shot = async (p, name) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/lens_${name}.png`, fullPage: true }); };
  const someone = async (first) => (await api('/patients?confirm_new=true', { token: T.frontdesk, body: { first_name: first, last_name: first[0] + 'lens' + tag, dob: '1950-01-02' } })).patient_id;
  const eye = (p, e) => p.getByTestId('lens-' + e), form = doc.getByTestId('lens-form'), result = tech.getByTestId('lens-result');
  const plan = (pid, x) => api(`/patients/${pid}/lens-plan`, { token: T.provider, body: { was: null, charts: '', seen: [], ...x } });

  // ---- L1
  const ada = await someone('Ada'); await api(`/patients/${ada}/problems`, { token: T.provider, body: { description: 'Nuclear cataract', code: 'H25.13', eye: 'OU' } });
  await doc.goto(`${WEB}/patient?id=${ada}`); const line = doc.getByTestId('lens-line'); await line.getByText('No lens planned.').waitFor(); await line.getByRole('link', { name: 'Plan a lens' }).click();
  await eye(doc, 'od').getByRole('button', { name: 'Plan a lens' }).click();
  check(await eye(doc, 'os').getByRole('button', { name: 'Plan a lens' }).isDisabled(), 'L1 one eye at a time: the other form cannot be opened beside it');
  await form.getByLabel('Lens model for the right eye').fill('sn60wf'); await form.getByLabel('Power (D)').first().fill('31.5'); await form.getByLabel('Target').fill('0.25');
  await form.getByText('Write + or - in front of the target.').waitFor(); check(await form.getByRole('button', { name: 'Save', exact: true }).isDisabled(), 'L1 a target without its sign cannot be saved');
  await form.getByLabel('Target').fill('-0.25'); await form.getByText('Backup lens').click(); await form.getByLabel('Model', { exact: true }).fill('MA60MA'); await form.getByLabel('Power (D)').nth(1).fill('20,5');
  const save = form.getByRole('button', { name: 'Save for the RIGHT EYE: SN60WF +31.5 D, target -0.25, backup MA60MA +20.5 D' }); await save.waitFor();
  let asked = ''; doc.once('dialog', (d) => { asked = d.message(); void d.dismiss(); }); await doc.getByRole('link', { name: 'Patients' }).first().click(); await doc.waitForTimeout(400);
  check(/right eye is not saved/.test(asked) && /\/lens/.test(doc.url()), 'L1 leaving with a typed lens asks');
  await save.click(); await form.getByTestId('lens-look').filter({ hasText: 'outside of the usual' }).waitFor(); await shot(doc, 'look');
  await form.getByLabel('Power (D)').first().fill('21.5'); check(await form.getByTestId('lens-look').count() === 0, 'L1 an unusual power is read once more before it is stored; correcting it starts anew');
  await form.getByRole('button', { name: /^Save for the RIGHT EYE: SN60WF \+21.5/ }).click();
  for (let i = 0; i < 2 && !(await eye(doc, 'od').getByTestId('lens-planned').count()); i++) { await doc.waitForTimeout(600); const yes = form.getByRole('button', { name: /^It is right/ }); if (await yes.count()) await yes.click(); }
  await eye(doc, 'od').getByTestId('lens-planned').filter({ hasText: 'SN60WF +21.5 D' }).waitFor(); await plan(ada, { eye: 'OS', model: 'SN6AT4', power: 19, cylinder: 2.25, axis: 85, target: 0, seen: ['SN6AT4 was never planned in this clinic before: compare its letters with the box or the catalogue.'] });
  await doc.reload(); await eye(doc, 'os').getByText('85°').waitFor(); await shot(doc, 'plan'); check(true, 'L1 both eyes stand side by side');

  // ---- L2
  await tech.goto(`${WEB}/patient?id=${ada}`); await tech.getByTestId('lens-line').getByText('SN60WF +21.5 D').waitFor(); await tech.getByRole('link', { name: 'Open the lens plan' }).click();
  await eye(tech, 'od').waitFor(); check(await tech.getByRole('button', { name: /Change|Plan a lens|Take away/ }).count() === 0, 'L2 a technician sees the plan and cannot change it');
  await tech.getByRole('link', { name: 'Day of surgery: compare the lens box' }).click(); const box = tech.getByTestId('lens-check'); await box.waitFor(); const seen = await tech.locator('main').innerText();
  check(!/21\.5|SN60WF|1950|SN6AT4/.test(seen) && !(await box.locator('input:checked').count()), 'L2 neither the plan nor the birthday stands there, and no eye is chosen');
  const typed = async (x) => { await box.waitFor(); await box.getByLabel('Birthday').fill(x.birthday ?? '1950-01-02'); await box.getByRole('radio', { name: x.eye }).check(); await box.getByLabel('Lens model').fill(x.model); await box.getByLabel('Power on the box').fill(x.power); if (x.cylinder) await box.getByLabel('Cylinder').fill(x.cylinder); if (x.shot) await shot(tech, x.shot); await box.getByRole('button', { name: 'Compare with the plan' }).click(); await result.waitFor(); return result.innerText(); };
  const more = () => tech.getByRole('button', { name: 'Compare another box' }).click();
  let t = await typed({ eye: 'right eye', model: 'SN6AT4', power: '19.0', cylinder: '2.25', shot: 'check' }); await shot(tech, 'stop');
  check(/^Stop/.test(t) && t.includes('planned for the LEFT EYE') && t.includes('Ask the surgeon'), 'L2 the lens of the other eye = Stop, and the page says whose it is'); await more();
  t = await typed({ birthday: '1951-01-02', eye: 'right eye', model: 'SN60WF', power: '21.5' }); check(/^Stop/.test(t) && !t.includes('Planned:'), 'L2 a wrong birthday = Stop, nothing of the plan is shown'); await more();
  t = await typed({ eye: 'right eye', model: 'MA60MA', power: '20.5' }); check(/^This is the backup lens/.test(t), 'L2 the backup lens is named as the backup'); await more();
  t = await typed({ eye: 'left eye', model: 'sn6at4', power: '19', cylinder: '2.25' }); check(/^The same as the plan/.test(t) && t.includes('85°') && t.includes('does not replace'), 'L2 the same lens, with the axis it has to lie at'); await shot(tech, 'same');
  await more(); t = await typed({ eye: 'right eye', model: 'SN60WF', power: '21.5' }); check(/^The same as the plan/.test(t), 'L2 the right lens is the same');

  // ---- L3
  await doc.reload(); await eye(doc, 'od').getByText('Lens box compared: the same').waitFor(); await eye(doc, 'od').getByRole('button', { name: 'Change' }).click();
  const now = (await api(`/patients/${ada}/lens-plan`, { token: T.provider })).eyes.OD.plan.plan_id; await plan(ada, { eye: 'OD', was: now, model: 'SN60WF', power: 22, target: -0.5 });
  await form.getByLabel('Lens model').fill('SN60WF'); await form.getByLabel('Power (D)').first().fill('20.5'); await form.getByLabel('Target').fill('0'); await form.getByRole('button', { name: /^Save for/ }).click();
  await eye(doc, 'od').getByRole('alert').waitFor(); await eye(doc, 'od').getByTestId('lens-planned').filter({ hasText: '+22.0 D' }).waitFor();
  check((await api(`/patients/${ada}/lens-plan`, { token: T.provider })).eyes.OD.plan.power == 22, 'L3 a plan made meanwhile in another window is shown, not overwritten');
  check(await form.getByLabel('Power (D)').first().inputValue() === '20.5', 'L3 what was typed is still there');
  await form.getByRole('button', { name: /^Save for/ }).click(); await eye(doc, 'od').getByTestId('lens-planned').filter({ hasText: '+20.5 D' }).waitFor(); check(true, 'L3 and can be saved once the new plan was shown');
  await plan(ada, { eye: 'OD', was: (await api(`/patients/${ada}/lens-plan`, { token: T.provider })).eyes.OD.plan.plan_id, model: 'SN60WF', power: 22, target: -0.5 }); await doc.reload(); await eye(doc, 'od').getByTestId('lens-planned').filter({ hasText: '+22.0 D' }).waitFor(); check(await eye(doc, 'od').getByTestId('lens-checked').count() === 0, 'L3 the comparison of the older plan does not stand beside the new one');

  // ---- L4
  const E = (await api('/encounters', { token: T.provider, body: { patient_id: ada } })).encounter_id; await doc.goto(`${WEB}/visit?id=${E}`); await doc.getByTestId('lens-line').getByText('SN60WF +22.0 D').waitFor(); await shot(doc, 'visit');
  await doc.goto(`${WEB}/patient?id=${ada}`); await doc.getByTestId('lens-line').getByText('SN60WF +22.0 D').waitFor(); await shot(doc, 'chart');
  await P.frontdesk.goto(`${WEB}/patient?id=${ada}`); await P.frontdesk.getByRole('heading', { level: 1 }).first().waitFor(); await P.frontdesk.waitForTimeout(800); check(await P.frontdesk.getByTestId('lens-line').count() === 0, 'L4 the front desk sees no lens plan');
  const bob = await someone('Bob'), F = (await api('/encounters', { token: T.provider, body: { patient_id: bob } })).encounter_id; await doc.goto(`${WEB}/visit?id=${F}`); await doc.getByTestId('visit-menu').click(); await doc.getByRole('menuitem', { name: 'Cataract lens plan' }).click(); await eye(doc, 'od').waitFor();
  check(true, 'L4 the line stands on the chart and the visit; every other patient has it in the visit menu only');
  await api(`/patients/${ada}/treatments`, { token: T.provider, body: { name: 'Cataract surgery', eye: 'OD', done_on: day(0) } });
  await doc.goto(`${WEB}/lens?id=${ada}`); await eye(doc, 'od').getByTestId('lens-why').waitFor(); await shot(doc, 'done');
  await more(); t = await typed({ eye: 'right eye', model: 'SN60WF', power: '22' }); check(/^Stop/.test(t) && /Cataract surgery.* was written down after this plan was made/.test(t), 'L4 after the operation the old plan does not say "the same" any more');
  await doc.setViewportSize({ width: 390, height: 800 }); await eye(doc, 'os').getByRole('button', { name: 'Change' }).click(); await shot(doc, 'phone'); check(await doc.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'L4 the page fits a phone');
  check(!errs.length, 'no page errors ' + errs.join(' | '));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
