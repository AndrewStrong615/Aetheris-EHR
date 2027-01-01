// The biller's day with the agent, on the REAL stack (backend/app/bill_agent.py, migration 069; app/claims, components/ClaimRows.tsx, BillingDone.tsx, lib/claimList.ts). The agent's pass is the worker's own function.
//  B1 what it did is ONE quiet line under the claims; its record says for whom and what; only an administrator switches it off, and then every claim still has its button to read the answer
//  B2 "Needs you" holds what the agent may not decide (a denial, a claim the insurer does not have, an answer that does not add up), each in a plain sentence; what was paid is off that list
//  B3 simpler than before: at most one button and the three dots on a row (before this change a row had up to five)
//  B4 a press on a list that has just moved does nothing, a double click counts once, and the page works when the agent's record cannot be read
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const fs = require('fs');
const { freshCode } = require('./totp');
const { claimMenu, claimRow, claimItems } = require('./visit');

const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PASSWORD = 'demo-password-1234', SHOTS = process.env.E2E_SHOTS;
if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qtA', '-v', 'ON_ERROR_STOP=1', '-c', q]).toString().trim();
const flat = (s) => String(s ?? '').replace(/\s+/g, ' ').trim(), secrets = {}, OUTBOX = fs.mkdtempSync('/tmp/billing-outbox-');
function person(role, name) {   // a fresh account of the demo clinic with a known second factor
  const email = `bl-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit(name)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}
const clinic = sql("SELECT clinic_id FROM users WHERE email = 'biller@demo.example'"), as = (user) => { const u = new URL(OWNER); u.username = user; u.password = user + '_dev'; return u.toString(); };
const py = (code) => execFileSync('python', ['-c', code], { cwd: __dirname + '/../../backend', env: { ...process.env, APP_MODE: 'test', OUTBOX_DIR: OUTBOX, DATABASE_URL: as('ehr_app'), WORKER_DATABASE_URL: as('ehr_worker') } }).toString().trim();
const work = () => py('from app import db, worker; worker.run_once(); db.close_all()');
// `odd`: this claim's answer does not add up
const agent = (odd = '') => JSON.parse(py(`import json
import app.main  # first, as in the worker: its parts import each other
from app import bill_agent, clearinghouse, db
real = clearinghouse.StubClearinghouse.remit
def remit(self, c):
    return clearinghouse.Remittance("paid", 10, 20, 0, detail="stub") if str(c["claim_id"]) == ${JSON.stringify(odd)} else real(self, c)
clearinghouse.StubClearinghouse.remit = remit
print(json.dumps(bill_agent.run(${JSON.stringify(clinic)}))); db.close_all()`).split('\n').pop());

(async () => {
  const mail = Object.fromEntries(['provider', 'biller', 'admin'].map((r) => [r, person(r, `Bill ${r}`)])), T = {}, tag = Array.from(crypto.randomBytes(5), (b) => 'abcdefghijklmnopqrstuvwxyz'[b % 26]).join('');
  for (const r of Object.keys(mail)) { const a = await api('/auth/login', { body: { email: mail[r], password: PASSWORD } }); T[r] = (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[mail[r]]) }, token: a.pending_token })).access_token; }
  const PLAIN = 'Cornea OU clear. Assessment: cataract OU. Plan: observe. Return in 3 months.', SHOT = 'Macula OS subretinal fluid. Eylea injection OS. Assessment: wet AMD OS. Plan: return 4 weeks.';
  const claim = (p, what) => sql(`SELECT ${what} FROM billing_claims WHERE encounter_id = ${lit(p.visit)} ORDER BY created_at DESC LIMIT 1`);
  const someone = async (first, member = 'M1', words = PLAIN) => {
    const p = { name: first + 'bill' + tag }; p.id = (await api('/patients?confirm_new=true', { token: T.provider, body: { first_name: first, last_name: p.name, dob: `19${50 + first.length}-0${first.length % 9 + 1}-1${first.charCodeAt(0) % 10}`, insurance_payer_id: 'DEMO1', insurance_member_id: member } })).patient_id;
    p.visit = (await api('/encounters', { body: { patient_id: p.id }, token: T.provider })).encounter_id; const n = await api(`/encounters/${p.visit}/process`, { token: T.provider, body: { transcript: words } });
    await api(`/encounters/${p.visit}/sign`, { token: T.provider, body: Object.fromEntries(['draft_version', 'findings', 'billing', 'orders', 'medications', 'follow_up'].map((k) => [k, n[k]])) }); p.claim = claim(p, 'claim_id'); return p;
  };
  const paid = await someone('Paid'), denied = await someone('Denied', 'M2', SHOT), slow = await someone('Slow', 'SLOW1'), lost = await someone('Lost', 'LOST1'), odd = await someone('Oddsum', 'M3'), wait = await someone('Waits', 'M4', SHOT);
  const q = JSON.parse(claim(denied, 'to_do')); await api(`/claims/${denied.claim}/drug`, { token: T.biller, body: { drug: q[0].drug, not_billed: 'a sample' } });
  for (const p of [paid, denied, slow, lost, odd]) if (claim(p, 'clearinghouse_status') === 'review') await api(`/claims/${p.claim}/approve`, { method: 'POST', token: T.biller });
  work(); for (const p of [paid, denied, slow, lost, odd]) check(['submitted', 'accepted'].includes(claim(p, 'clearinghouse_status')), `${p.name}: sent`);
  sql(`SET session_replication_role = replica; UPDATE billing_claims SET submitted_at = now() - interval '40 days', last_attempt_at = now() - interval '40 days' WHERE claim_id IN (${lit(slow.claim)}, ${lit(lost.claim)})`);

  const browser = await chromium.launch(), errs = [];
  const open = async (role) => { const p = await (await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: SHOTS ? 2 : 1 })).newPage(); p.setDefaultTimeout(15000); p.on('pageerror', (x) => errs.push(x.message));
    await p.goto(WEB + '/'); await p.fill('input[autocomplete=username]', mail[role]); await p.fill('input[type=password]', PASSWORD); await p.click('button:has-text("Continue")'); await p.fill('input[autocomplete=one-time-code]', await freshCode(secrets[mail[role]])); await p.click('button:has-text("Sign in")');
    await p.waitForURL((u) => !u.pathname.match(/^\/?$/)); await p.goto(WEB + '/claims'); await p.getByTestId('needs-you').or(p.getByText('Nothing needs you now.')).first().waitFor(); return p; };
  const shot = async (p, n) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/${n}.png`, fullPage: true }); };
  const b = await open('biller'), line = b.getByTestId('billing-done'), on = (p) => claimRow(b, p.name), tab = (name) => b.getByRole('tab', { name }).click();
  check(await on(slow).isVisible() && await on(lost).isVisible() && await on(paid).count() === 0, 'before the agent: who has no answer for 30 days needs the biller, a claim that is under way does not');

  // ---- B1 and B2
  const did = agent(odd.claim); console.log('    the agent:', JSON.stringify(did)); await b.reload(); await line.waitFor(); const head = line.getByRole('button').first();
  await b.waitForFunction(() => /\d+ things? w(as|ere) done for you today/.test(document.querySelector('[data-testid=billing-done]')?.innerText ?? ''));
  check(await head.getAttribute('aria-expanded') === 'false' && await b.locator('nav a', { hasText: /agent|robot|automat/i }).count() === 0, `one quiet line, closed, and no page of its own: "${flat(await line.innerText())}"`);
  const says = async (p, words) => { const t = flat(await on(p).innerText()); check(words.test(t), `${p.name.slice(0, 6)}...: "${t.replace(p.name, '').slice(0, 150)}"`); };
  await says(denied, /Denied: they wanted to approve it beforehand, and have no approval \(CO-197\)/); await says(lost, /The insurer says it has no such claim/); await says(odd, /does not add up: it paid \$10\.00, left \$20\.00 to the patient/);
  check(await on(paid).count() === 0 && await on(slow).count() === 0 && claim(paid, 'clearinghouse_status') === 'paid' && claim(odd, 'clearinghouse_status') !== 'paid', 'paid, or asked about and still worked on: off the list; an answer that does not add up is not recorded');
  await shot(b, 'billing_needs_you'); await head.click(); const record = flat(await line.innerText()); await shot(b, 'billing_done');
  check([paid, denied, slow, lost, odd].every((p) => record.includes(p.name)) && !record.includes(wait.name) && /they are working on it/.test(record) && /they have no such claim/.test(record), 'the record names every claim the agent touched, and no other');
  check(await line.getByRole('button', { name: /Switch it/ }).count() === 0, 'a biller cannot switch it off'); await head.click();

  // ---- B3
  const few = async (where) => { const n = await b.locator('[data-testid=claim-row], [data-testid=second-row]').evaluateAll((all) => all.map((r) => [...r.querySelectorAll('button')].filter((x) => x.offsetParent && x.dataset.testid !== 'row-more').map((x) => x.innerText)));
    check(n.length > 0 && n.every((x) => x.length <= 1), `${where}: at most one button on a row beside its three dots (${n.length} rows, ${n.flat().length} buttons)`); };
  await few('Needs you'); check(await on(wait).getByRole('button', { name: /^Answer/ }).count() === 1 && !(await claimItems(on(wait))).some((x) => /Approve/.test(x)), 'a claim with an open question cannot be approved, not from the menu either');
  await tab(/^All claims/); await on(paid).waitFor(); await few('All claims'); await says(paid, /Paid \$.*patient owes \$/); await says(slow, /Looked at again on/); await shot(b, 'billing_all');
  check((await claimItems(on(slow))).some((x) => /Read the insurer's answer/.test(x)), 'the answer can still be read by hand');

  // ---- B4
  await tab(/^Needs you/); await on(odd).waitFor(); await b.waitForTimeout(900); let posts = 0; b.on('request', (r) => { if (r.method() === 'POST' && /\/(remit|approve|resubmit)$/.test(r.url())) posts++; });
  await on(odd).getByRole('button', { name: /^Record it as it is/ }).dblclick(); await b.getByText("the insurer's answer is recorded").waitFor(); check(posts === 1 && claim(odd, 'clearinghouse_status') === 'paid', 'pressed twice: recorded once');
  const moved = await someone('Moved', 'SLOW2'); if (claim(moved, 'clearinghouse_status') === 'review') await api(`/claims/${moved.claim}/approve`, { method: 'POST', token: T.biller }); work();
  sql(`SET session_replication_role = replica; UPDATE billing_claims SET submitted_at = now() - interval '50 days' WHERE claim_id = ${lit(moved.claim)}`);
  await b.route('**/api/billing/done', (r) => r.fulfill({ status: 500, body: '{}' })); await b.reload(); await on(moved).waitFor(); check(await on(lost).isVisible(), "the claims are there when the agent's record cannot be read"); await b.unroute('**/api/billing/done');
  for (const [w, h] of [[1024, 768], [820, 1180], [390, 800]]) { await b.setViewportSize({ width: w, height: h }); await b.waitForTimeout(150); check(await b.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${w} px: nothing is pushed sideways`); await shot(b, `billing_${w}`); }

  // ---- B5: two claims to approve, one below the other: the press that sends the first one moves the second one under the finger
  await b.setViewportSize({ width: 1440, height: 900 }); sql("UPDATE clinics SET auto_submit_clean_claims = false WHERE clinic_id = (SELECT clinic_id FROM users WHERE email = 'biller@demo.example')");
  const two = [await someone('Firstly'), await someone('Secondly')]; sql("UPDATE clinics SET auto_submit_clean_claims = true WHERE clinic_id = (SELECT clinic_id FROM users WHERE email = 'biller@demo.example')");
  await b.reload(); const yes = (p) => on(p).getByRole('button', { name: /^Approve and send/ }); await yes(two[0]).waitFor(); await yes(two[1]).waitFor(); await b.waitForTimeout(900);
  const [p1, p2] = (await yes(two[0]).boundingBox()).y < (await yes(two[1]).boundingBox()).y ? two : [two[1], two[0]];
  await yes(p1).click(); await b.waitForFunction((n) => !document.querySelector('[data-testid=needs-you]').innerText.includes(n), p1.name); await yes(p2).click({ timeout: 3000 }); await b.getByText('The list has just changed').waitFor(); check(claim(p2, 'clearinghouse_status') === 'review' && claim(p1, 'clearinghouse_status') !== 'review', 'pressed again at once: the next claim does not go out with it');

  // ---- off and on again
  const a = await open('admin'), l = a.getByTestId('billing-done'); await l.waitFor(); await l.getByRole('button').first().click(); await l.getByRole('button', { name: 'Switch it off' }).click(); await l.getByText('Switched off.').waitFor();
  const late = await someone('Later'); if (claim(late, 'clearinghouse_status') === 'review') await api(`/claims/${late.claim}/approve`, { method: 'POST', token: T.biller }); work(); agent(); check(claim(late, 'clearinghouse_status') === 'accepted', 'switched off: it reads nothing');
  await b.setViewportSize({ width: 1440, height: 900 }); await b.reload(); await tab(/^All claims/); await on(late).waitFor(); await b.waitForTimeout(900); await claimMenu(on(late), "Read the insurer's answer"); await b.getByText("the insurer's answer is recorded").waitFor(); check(claim(late, 'clearinghouse_status') === 'paid', 'and the biller reads it with one press, as before');
  check(/The billing agent is off/.test(await line.innerText()), 'the biller is told'); await l.getByRole('button', { name: 'Switch it on' }).click(); await l.getByText('Switched on.').waitFor();
  check(errs.length === 0, 'no page errors: ' + errs.join(' | ')); await browser.close(); console.log('PASS billing_real');
})().catch((x) => { console.error(x); process.exit(1); });
