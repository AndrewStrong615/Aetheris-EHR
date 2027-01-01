// The conversation with Claude on the REAL stack (lib/assistant/useLive.ts, backend/app/converse.py), built with NEXT_PUBLIC_ASSISTANT=1. Anthropic is a stand-in inside our own server
// (backend/tests/claude_stand_in.py): nothing leaves the machine, nothing is paid. It refuses what Anthropic would refuse: a call without its result, and a conversation that was changed afterwards.
//  C1  a question is answered out of the record and the references, each sentence with its numbered source; the two stand apart; the next words go on from it
//  C2  "take me to her chart" opens the page, and the answer goes on there; a press on the page folds the answer away
//  C3  what would store something is only a card: nothing is stored before its press; in a visit an instruction waits as a line
//  C4  Stop, an account without credit, a made-up patient number: said in words, and the next question is answered
//  C5  the browser talks only to our own server, no key and no words of a patient in an address; sign-out ends the conversation
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_APP=tests.claude_stand_in:app E2E_SCRIPTS=claude_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const PASSWORD = 'demo-password-1234', secrets = {}, missed = [];
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
function person(role, name) {
  const email = `cl-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit(name)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}
const login = async (email) => { const r = await api('/auth/login', { body: { email, password: PASSWORD } }); return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token; };
const day = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10), letters = () => Array.from(crypto.randomBytes(7), (b) => 'abcdefghklmnoprstuvw'[b % 20]).join('');

(async () => {
  const DOC = person('provider', 'Dana Claudia'), TECH = person('technician', 'Tess Claudia'), DESK = person('frontdesk', 'Fay Claudia'), BILL = person('biller', 'Bo Claudia'), ADMIN = person('admin', 'Ada Claudia'), doc = await login(DOC), tech = await login(TECH);
  const fam = 'Cl' + letters(), P = (await api('/patients?confirm_new=true', { token: doc, body: { first_name: 'Nora', last_name: fam, dob: '1951-06-03', phone: '555-0' + String(100 + crypto.randomInt(900)) } })).patient_id;
  const OLD = (await api('/encounters', { token: doc, body: { patient_id: P, date_of_service: day(-60) } })).encounter_id; await api(`/encounters/${OLD}/findings`, { method: 'PUT', token: tech, body: { iop_od: 17, iop_os: 15 } });
  const n = await api(`/encounters/${OLD}/process`, { token: doc, body: { transcript: 'Cornea clear both eyes. Assessment: cataract OD. Plan: observe. Return in 6 months.' } }); await api(`/encounters/${OLD}/sign`, { token: doc, body: { ...Object.fromEntries(['draft_version', 'findings', 'billing', 'medications', 'follow_up'].map((k) => [k, n[k]])), orders: [] } });
  const other = 'Ot' + letters(); await api('/patients?confirm_new=true', { token: doc, body: { first_name: 'Otto', last_name: other, dob: '1948-02-11', phone: '555-0' + String(100 + crypto.randomInt(900)) } });
  const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] }), errs = [], urls = [];
  const open = async (email) => {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: 'UTC' })).newPage(); page.setDefaultTimeout(15000);
    page.on('pageerror', (e) => errs.push(new URL(page.url()).pathname + ': ' + e.message)); page.on('request', (r) => urls.push(r.url())); page.on('dialog', (d) => d.accept());
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/)); return page;
  };
  const box = (p) => p.locator('[data-testid=bar-box], [data-testid=ask-box]'), tell = async (p, words) => { await box(p).waitFor(); await box(p).fill(words); await box(p).press('Enter'); };
  const it = (p) => p.getByTestId('talk-it'), done = (p, re) => p.waitForFunction((x) => { const e = document.querySelector('[data-testid=talk-it]'); return !!e && e.getAttribute('aria-busy') === 'false' && new RegExp(x, 'i').test(e.textContent); }, re.source);
  const shot = (p, n) => process.env.E2E_SHOTS && p.screenshot({ path: `${process.env.E2E_SHOTS}/claude_${n}.png` });
  try {
    const p = await open(DOC), card = p.getByTestId('cmd');
    // ---- C1
    await p.goto(`${WEB}/patient?id=${P}`); await p.waitForSelector(`[data-testid=assistant-bar][data-patient="${P}"]`); await p.waitForTimeout(500);
    await tell(p, 'Anything on screening for Plaquenil, and how is the pressure?'); await done(p, /yearly screening/);
    const answer = (await it(p).innerText()).replace(/\s+/g, ' '); check(/^The last pressure was 17 on the right\. ?1 Published advice is yearly screening after five years\. ?2/.test(answer), 'the answer, each sentence with the number of its source: ' + answer);
    await p.getByTestId('srcs').locator('summary').click(); const srcs = await p.getByTestId('src').evaluateAll((e) => e.map((x) => ({ kind: x.dataset.kind, text: x.innerText, url: x.querySelector('a')?.href }))), heads = await p.getByTestId('srcs').locator('h4').allInnerTexts();
    check(srcs.length === 2 && srcs[0].kind === 'chart' && srcs[0].text.includes(fam) && /17/.test(srcs[0].text) && srcs[1].kind === 'ref' && /^https:\/\/(pmc\.ncbi|doi\.org|www\.ncbi)/.test(srcs[1].url) && /records here/.test(heads[0]) && /not about this patient/.test(heads[1]), 'the record and the article stand apart, each with its place'); await shot(p, 'answer');
    check(/Claude can be wrong/.test(await p.getByTestId('talk-now').innerText()), 'and it says that it can be wrong');
    const looked = () => +sql(`SELECT count(*) FROM audit_logs WHERE record_id = ${lit(P)} AND action = 'READ' AND detail->>'route' LIKE '%record%'`); check(looked() > 0, 'the look at the record is in the access log');
    await tell(p, 'And the left?'); await done(p, /15 on the left/); check(true, 'the next words go on from it');
    await p.locator('main h1').first().click(); await p.getByTestId('talk-unfold').waitFor(); check(!await it(p).count(), 'a press on the page folds the answer away'); await p.getByTestId('talk-unfold').click(); await it(p).waitFor();
    // ---- how an answer looks: the eyes beside each other in their colours, a table, lists, one line to mind; what Claude writes is never read as a page
    await tell(p, 'Catch me up on the numbers'); await done(p, /Its numbers are not in this answer/); const look = await p.evaluate(() => { const q = (s) => [...document.querySelectorAll('[data-testid=talk-it] ' + s)], b = (e) => e.getBoundingClientRect(); const e = q('.eyel'), c = (x) => getComputedStyle(x).backgroundColor;
      return { lead: q('.lead').map((x) => x.textContent), eyes: e.map((x) => x.querySelector('.nm').textContent + x.querySelector('.val')?.textContent), beside: b(e[0]).top === b(e[1]).top && b(e[0]).right < b(e[1]).left && c(e[0]) !== c(e[1]), head: q('th').map((x) => x.textContent).join(), rows: q('tbody tr').length, h: q('h4').length, li: q('li').length, mind: q('.mind').map((x) => x.textContent), b: q('.mind b').length, lost: /\*\*|###|\|/.test(document.querySelector('[data-testid=talk-it]').textContent) }; });
    check(/above its target/.test(look.lead[0]) && look.eyes.join() === 'Right eye 26 mmHg,Left eye 15 mmHg' && look.beside && look.head === 'Day,Right eye,Left eye' && look.rows === 3 && look.h === 2 && look.li === 3 && /<b>x<\/b>/.test(look.mind[0]) && !look.b && !look.lost, 'an answer is laid out, and nothing in it is read as a page: ' + JSON.stringify(look)); await shot(p, 'look');
    // about somebody else than the patient of this page: it stays open where it was asked, and says so
    await tell(p, `And what about the other one, ${other}`); await done(p, /Nothing worrying there/); await p.waitForTimeout(300); check(await it(p).count() === 1 && new RegExp(`About .*${other}, not the patient of this page`).test(await p.getByTestId('talk-about').innerText()), 'an answer about another patient says whom it is about');
    await p.reload(); await p.waitForSelector(`[data-testid=assistant-bar][data-patient="${P}"]`); await p.waitForTimeout(600); check(!/Nothing worrying/.test(await p.locator('[data-testid=talk-now]').allInnerTexts().then((x) => x.join())), 'and after a new page it does not stand open there any more');
    // ---- C2
    await p.goto(WEB + '/patients'); await box(p).waitFor(); await p.waitForTimeout(400); await tell(p, `Could you take me to her chart, the one of ${fam}`); await p.waitForURL(/\/patient\?/); await done(p, /Her chart is open\. I can see it/); check(!/One moment/.test(await it(p).innerText()), 'the page was opened, the same answer goes on there, and what only announced a look-up is not in it');
    // ---- C3
    const allergies = () => +sql(`SELECT count(*) FROM allergies WHERE patient_id = ${lit(P)}`); await tell(p, 'By the way latex gives her hives'); await card.getByTestId('cmd-add').waitFor(); await p.waitForTimeout(700); check(allergies() === 0, 'an allergy is a card, nothing is stored yet'); await shot(p, 'card');
    await p.waitForFunction(() => !document.querySelector('[data-testid=talk-stop]')); await card.getByTestId('cmd-add').click(); for (let i = 0; i < 40 && !allergies(); i++) await p.waitForTimeout(150); check(allergies() === 1 && /latex/i.test(sql(`SELECT substance FROM allergies WHERE patient_id = ${lit(P)}`)), 'the press stores it');
    const V = (await api('/encounters', { token: doc, body: { patient_id: P, date_of_service: day(0) } })).encounter_id; await p.goto(`${WEB}/visit?id=${V}`); await p.getByTestId('ask-box').waitFor(); await p.waitForTimeout(800);
    await tell(p, 'I think we need one more macula scan for the right side, what do you say'); await p.getByTestId('ready').first().waitFor(); await done(p, /waits for the doctor/); check(!(await p.getByLabel(/dictat/i).first().inputValue().catch(() => '')), 'in a visit an instruction waits as a line, nothing is in the note'); await shot(p, 'visit');
    const lines = await p.getByTestId('ready').count(); await tell(p, 'Please hand that to the visit'); await done(p, /Nothing was done/); await p.waitForTimeout(900); const had = [await p.getByTestId('ready').count() - lines, await p.locator('#tx').inputValue(), await p.locator('ul.facts').allInnerTexts(), +sql(`SELECT count(*) FROM allergies WHERE patient_id = ${lit(P)} AND substance ILIKE 'sulfa%'`)]; check(!had[0] && !/sulfa|asthma/i.test(had[1]) && !/sulfa|asthma/i.test(had[2].join()) && !had[3], 'an allergy or a disease Claude hands over is refused: it would count at once: ' + JSON.stringify(had));
    // ---- C4
    await p.goto(`${WEB}/patient?id=${P}`); await p.waitForSelector(`[data-testid=assistant-bar][data-patient="${P}"]`); await p.waitForTimeout(400);
    await tell(p, 'Tell me a long story'); await p.waitForFunction(() => /word3/.test(document.querySelector('[data-testid=talk-it]')?.textContent ?? '')); await p.getByTestId('talk-stop').click(); await done(p, /Stopped/); check(!/word150/.test(await it(p).innerText()), 'Stop ends it at once');
    await tell(p, 'Say something with no credit'); await done(p, /no credit left/); check(true, 'an account without credit is said in words');
    await tell(p, 'Look at the made up patient'); await done(p, /patient_id is not one/); check(true, 'a number Claude made up is no patient');
    await tell(p, 'And now something else entirely, please'); await done(p, /only a stand-in/); check(true, 'and the next question is answered');
    await p.goto(WEB + '/patients'); await box(p).waitFor(); await p.waitForTimeout(400); await tell(p, 'Anybody I should worry about'); await done(p, /Here is your day/); check(true, 'the doctor’s day');
    // ---- C5
    const t = await open(TECH); await box(t).waitFor(); await tell(t, 'Anybody I should worry about'); await done(t, /role may not see/); check(true, 'a technician does not get the doctor’s day: Claude sees what the person may see');
    await p.getByTestId('bar-menu').click(); check(/goes to Anthropic/.test(await p.getByTestId('live-said').innerText()), 'the menu says where the words go'); await p.keyboard.press('Escape');
    check(!urls.some((u) => !u.startsWith(WEB) && !/^(data|blob):/.test(u)), 'the browser talks to our own server alone'); check(!urls.some((u) => decodeURIComponent(u).toLowerCase().includes(fam.toLowerCase()) || /plaquenil|latex/i.test(u)), 'no name and no words in an address');
    const scripts = await p.evaluate(async () => (await Promise.all([...new Set(performance.getEntriesByType('resource').map((r) => r.name).filter((n) => /\.js/.test(n)))].map((n) => fetch(n).then((r) => r.text())))).join('')); check(!/api\.anthropic\.com|sk-ant|stand-in-key/.test(scripts), 'no address of Anthropic and no key in any script');
    await p.getByTestId('me-menu').click(); await p.click('button:has-text("Sign out")'); await p.waitForURL((u) => !/patient/.test(u.pathname)); check(!await p.evaluate(() => sessionStorage.getItem('aetheris.live')), 'sign-out ends the conversation');
    check(!errs.length, 'no error on a page: ' + errs.join(' | '));
  } finally { await browser.close(); }
})().catch((e) => { console.error(e.message); process.exit(1); });
