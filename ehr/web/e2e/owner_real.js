// Real-stack check of the owner's numbers (app/reports, backend/app/owner.py): a payment made at the front desk is money in; a refused claim opens into its reason and its patient; what patients paid can be
// chosen although it names no doctor; a part that could not be loaded is said and brought by "Try again"; an answer that comes late never stands under another choice; only an administrator has the page.
// Synthetic patients only. Run: E2E_REBUILD=1 E2E_SCRIPTS=owner_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const crypto = require('crypto');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
require('fs').mkdirSync(SHOTS, { recursive: true });
const PASSWORD = 'demo-password-1234', check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const psql = (q) => execFileSync('psql', [OWNER, '-At', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
const secret = {}; for (const r of ['admin', 'biller']) { secret[r] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join(''); psql(`UPDATE users SET mfa_secret = '${secret[r]}', mfa_enabled = true WHERE email = '${r}@demo.example'`); }
const pid = crypto.randomUUID(), pid2 = crypto.randomUUID(), enc = crypto.randomUUID();
psql(`SET session_replication_role = replica;
  INSERT INTO patients (patient_id, clinic_id, first_name, last_name, dob, insurance_payer_id) SELECT x::uuid, clinic_id, n, 'Ownerby', '1950-01-02', 'PLAN-Q' FROM users, (VALUES ('${pid}', 'Rita'), ('${pid2}', 'Otto')) v (x, n) WHERE email = 'admin@demo.example';
  INSERT INTO encounters (encounter_id, clinic_id, patient_id, provider_id, status, signed_at, physician_seconds) SELECT '${enc}', clinic_id, '${pid}', user_id, 'billed', now(), 41 FROM users WHERE email = 'provider@demo.example';
  INSERT INTO billing_claims (clinic_id, encounter_id, clearinghouse_status, total_charges, posted_at, payer_id, payer_claim_number) SELECT clinic_id, encounter_id, 'denied', 1234.5, now(), 'PLAN-Q', 'Q1' FROM encounters WHERE encounter_id = '${enc}';
  INSERT INTO patient_payments (payment_id, clinic_id, patient_id, kind, amount, method, taken_by) SELECT gen_random_uuid(), clinic_id, '${pid2}', 'payment', 40, 'cash', user_id FROM users WHERE email = 'admin@demo.example'`);
(async () => {
  const browser = await chromium.launch(), signIn = async (role) => {
    const page = await (await browser.newContext({ viewport: { width: 1366, height: 900 } })).newPage(); await page.goto(WEB + '/');
    await page.fill('input[autocomplete=username]', `${role}@demo.example`); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secret[role])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => u.pathname !== '/'); return page; };
  const page = await signIn('admin'), errs = []; page.on('pageerror', (e) => errs.push(e.message));
  try {
    await page.goto(WEB + '/reports'); await page.waitForSelector('text=Right now'); await page.locator('.months label').last().click(); await page.waitForSelector('text=, so far');
    check((await page.innerText('.moneyin .hero')) === '$40.00' && /Insurers \$0\.00 · Patients \$40\.00/.test(await page.innerText('.moneyin')), 'what a patient paid today is money in');
    await page.click('button:has-text("Where it came from")'); await page.click('.behind .tray button:has-text("By doctor")');
    const none = page.locator('.part:has-text("Paid by patients, no doctor named")');
    check(await page.locator('.part:has-text("Everything") input').isChecked() && !await none.locator('input').isChecked(), 'by doctor: nothing is chosen before somebody chooses'); await none.click();
    await page.waitForSelector('.whos[aria-busy=false] a.nmlink:has-text("Ownerby, Otto")'); check(await none.locator('input').isChecked(), 'what patients paid can be chosen, too');
    let lose = true; await page.route('**/api/reports/owner/rows*', (r) => (lose ? r.abort() : r.continue()));
    await page.click('[data-testid=owner-refused] .big'); await page.waitForSelector('[data-testid=behind-refused] [data-testid=try-again]', { timeout: 30000 });
    check(/\$1,234\.50/.test(await page.innerText('[data-testid=owner-refused] .big')) && /^1 of 1 answer · 1 still open/.test(await page.innerText('[data-testid=owner-refused] .w')), 'a refused claim stands there with its amount');
    lose = false; await page.click('[data-testid=behind-refused] [data-testid=try-again] button'); await page.waitForSelector('.whos a.nmlink:has-text("Ownerby, Rita")');
    check(/No reason given · PLAN-Q · Still refused/.test(await page.innerText('.whos li')), 'a lost list is said, and "Try again" brings it, with what became of the claim');
    await page.locator('.part').nth(1).click(); await page.waitForSelector('.whos[aria-busy=false] a.nmlink:has-text("Ownerby, Rita")'); check(await page.locator('.part').nth(1).locator('input').isChecked(), 'a refusal without a reason can be chosen');
    await page.unroute('**/api/reports/owner/rows*'); let wait; await page.route('**/rows?*why=*', async (r) => { await new Promise((ok) => { wait = ok; }); await r.continue(); });
    await page.click('[data-testid=owner-visits] .big'); await page.click('.behind .tray button:has-text("New or known")'); await page.locator('.part').nth(1).click(); while (!wait) await page.waitForTimeout(50);
    await page.click('[data-testid=owner-unbilled] .big'); await page.waitForSelector('[data-testid=behind-unbilled] .whos[aria-busy=false] li:has-text("Ownerby, Rita")'); wait(); await page.waitForTimeout(500);
    check(/Claim refused/.test(await page.innerText('[data-testid=behind-unbilled] .whos li')) && await page.locator('.behind').count() === 1, 'a late answer never stands under another number');
    check(/^41 s/.test(await page.innerText('[data-testid=owner-time] .big')), "a doctor's time per visit"); await page.screenshot({ path: `${SHOTS}/owner.png`, fullPage: true });
    await page.click('.whos a.nmlink:has-text("Ownerby, Rita")'); await page.waitForURL((u) => u.pathname === '/patient' && u.searchParams.get('id') === pid); check(true, 'a name leads to the chart');
    const bill = await signIn('biller'), said = bill.waitForResponse((r) => /\/reports\/owner$/.test(r.url())).catch(() => null); await bill.goto(WEB + '/reports');
    const r = await Promise.race([said, bill.waitForURL((u) => u.pathname !== '/reports').then(() => null)]); check((!r || r.status() === 403) && !await bill.locator('.moneyin').count(), 'a biller does not get this page');
    check(!errs.length, 'no errors on the page ' + errs.join(' | '));
  } catch (e) { await page.screenshot({ path: `${SHOTS}/owner_fail.png`, fullPage: true }); throw e; }
  await browser.close();
})().catch((e) => { console.error(e.message); process.exit(1); });
