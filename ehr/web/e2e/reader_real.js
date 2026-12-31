// Free wording on the REAL stack, with an AI model on a server of the clinic (backend/app/reader.py, lib/assistant/useReader.ts), built with NEXT_PUBLIC_ASSISTANT=1. The model is played by this script, so that it
// can also lie, be slow and be gone:
//  F1  what it understood is asked back ("Did you mean ...?"), and a yes, pressed or said, leads to the ordinary form or card; nothing is stored without the press; the server gets the key and nothing but the words
//  F2  a question it put into our wording is answered from the record; what our own rules know never goes to it
//  F3  what it made up, left out or turned round counts for nothing: another name, "don't", a relative, "yes" to an open card
//  F4  slow, broken or gone: the assistant answers as it did before there was a model, and no word is lost; F5 the same in a visit; no name is ever in an address
// Run: NEXT_PUBLIC_ASSISTANT=1 ASSISTANT_MODEL_URL=http://localhost:8099 ASSISTANT_MODEL_KEY=e2e-key E2E_REBUILD=1 E2E_SCRIPTS=reader_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto'), http = require('http');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', PORT = Number(process.env.E2E_MODEL_PORT || 8099);
const PASSWORD = 'demo-password-1234', secrets = {};
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
function person(role, name) {
  const email = `rd-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
  sql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled) SELECT clinic_id, ${lit(email)}, ${lit(name)}, role, password_hash, ${lit(secrets[email])}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
  return email;
}
async function api(p, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + p, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${p} -> ${r.status} ${text}`); return text ? JSON.parse(text) : null;
}
const login = async (email) => { const r = await api('/auth/login', { body: { email, password: PASSWORD } }); return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token; };
const letters = () => Array.from(crypto.randomBytes(7), (b) => 'abcdefghklmnoprstuvw'[b % 20]).join('');

(async () => {
  // ---- the model's server: what it answers to which words, what it was sent
  const says = new Map(), got = []; let mood = 'well';
  const serve = http.createServer((q, r) => { let t = ''; q.on('data', (x) => { t += x; }); q.on('end', () => {
    const b = JSON.parse(t), words = b.messages.at(-1).content; got.push({ words, url: q.url, key: q.headers.authorization, all: t });
    if (mood === 'slow') return; if (mood === 'broken') { r.statusCode = 500; return r.end('no'); }
    r.setHeader('content-type', 'application/json'); r.end(JSON.stringify({ choices: [{ message: { role: 'assistant', content: says.get(words) ?? 'none' } }] })); }); });
  await new Promise((ok) => serve.listen(PORT, '127.0.0.1', ok));

  const DOC = person('provider', 'Dana Reader'), DESK = person('frontdesk', 'Fay Reader'), doc = await login(DOC);
  const fam = 'Rd' + letters(), P = (await api('/patients?confirm_new=true', { token: doc, body: { first_name: 'Nora', last_name: fam, dob: '1951-06-03', phone: '555-0' + String(100 + crypto.randomInt(900)) } })).patient_id;
  const V = (await api('/encounters', { token: doc, body: { patient_id: P } })).encounter_id;
  const browser = await chromium.launch(), errs = [], urls = [];
  const open = async (email) => {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: 'UTC' })).newPage(); page.setDefaultTimeout(20000);
    page.on('pageerror', (e) => errs.push(new URL(page.url()).pathname + ': ' + e.message)); page.on('request', (r) => urls.push(r.url())); page.on('dialog', (d) => d.accept());
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/)); return page;
  };
  const box = (p) => p.locator('[data-testid=bar-box], [data-testid=ask-box]'), tell = async (p, words, line) => { if (line) says.set(words, line); await box(p).waitFor(); await box(p).fill(words); await box(p).press('Enter'); };
  const as = (p) => p.getByTestId('reader-as'), seen = (words) => got.some((x) => x.words === words), until = async (f, what) => { for (let i = 0; i < 100; i++) { if (await f()) return; await new Promise((ok) => setTimeout(ok, 100)); } throw new Error('FAILED: waited for ' + what); };
  const allergies = () => Number(sql(`SELECT count(*) FROM allergies WHERE patient_id = ${lit(P)}`)), booked = () => Number(sql(`SELECT count(*) FROM appointments WHERE patient_id = ${lit(P)}`));
  try {
    // ---- F1 the front desk
    const desk = await open(DESK); await desk.goto(WEB + '/patients');
    const free = `could you squeeze Nora ${fam} in tomorrow around 3 in the afternoon`; await tell(desk, free, `book Nora ${fam} tomorrow at 3`); await desk.getByTestId('reader-offered').waitFor(); check(new RegExp(`Did you mean: “book Nora ${fam} tomorrow at 3”`).test(await desk.getByTestId('reader-offered').innerText()) && /patients/.test(desk.url()), 'what the model made of it is asked back first'); await desk.getByTestId('reader-yes').click(); await desk.waitForURL(/patients/);
    await desk.waitForFunction(() => document.querySelector('input[type=datetime-local]')?.value.endsWith('T15:00')); check(booked() === 0, 'a yes fills in the ordinary booking form, nothing is booked');
    const sent = got.at(-1), body = JSON.parse(sent.all); check(sent.url === '/v1/chat/completions' && sent.key === 'Bearer e2e-key' && body.messages.at(-1).content === free, 'the server is asked with its key');
    check(!sent.all.includes('1951') && !sent.all.includes(P) && !/Fay|frontdesk/.test(sent.all), 'it is sent the words and nothing else: no birthday, no number, not who asks');
    // ---- the doctor, on a chart
    const d = await open(DOC), card = d.getByTestId('cmd'); await d.goto(`${WEB}/patient?id=${P}`); await d.locator(`[data-testid=assistant-bar][data-patient="${P}"]`).waitFor(); check(await d.getByTestId('reader-offer').count() === 0, 'a clinic with a server has nothing to load onto the device');
    await tell(d, 'penicillin gives her hives, write that down please', 'add an allergy to penicillin (hives) for her'); await d.getByTestId('reader-offered').waitFor(); check(!await card.getByTestId('cmd-add').count() && allergies() === 0, 'no card before the yes'); await tell(d, 'no'); await until(async () => !await d.getByTestId('reader-offered').count(), 'the question closes'); check(!await card.getByTestId('cmd-add').count() && !seen('no'), 'a no ends it');
    await tell(d, 'penicillin gives her hives, write that down please'); await d.getByTestId('reader-offered').waitFor(); await tell(d, 'yes'); await card.getByTestId('cmd-add').waitFor(); await as(d).waitFor();
    check(/Understood as: “add an allergy to penicillin \(hives\) for her”/.test(await as(d).innerText()) && /penicillin/i.test(await card.innerText()) && allergies() === 0, 'the page says how it was understood, and nothing is entered yet');
    // F3: with the card open, the model may not press it
    await tell(d, 'hm, that sounds about right to me', 'yes, add it'); await until(() => seen('hm, that sounds about right to me'), 'the question to the model'); await d.waitForTimeout(700); check(allergies() === 0, 'the model cannot say yes to a card');
    if (!await card.getByTestId('cmd-add').count()) { await tell(d, 'penicillin gives her hives, write that down please'); await d.getByTestId('reader-yes').click(); } await card.getByTestId('cmd-add').click(); await until(() => allergies() === 1, 'the entry'); check(true, 'the press enters it, once');
    // ---- F2 questions
    await tell(d, 'could you tell me what kinds of things make her break out', 'ask: what is she allergic to?'); await d.waitForFunction(() => /Allergy: Penicillin[\s\S]*You asked/i.test(document.querySelector('[data-testid=assistant-bar]')?.innerText ?? '')); check(/Understood as/.test(await as(d).innerText()), 'a question in free wording is answered from the record, in our own wording');
    const before = got.length; await tell(d, 'any allergies?'); await d.waitForTimeout(800); await tell(d, 'last pressure?'); await d.waitForTimeout(800); check(got.length === before && await as(d).count() === 0, 'what our own rules know never goes to the server');
    // ---- F3 made up, left out, turned round
    const was = d.url(); for (const [words, line] of [["we really must not add an allergy to sulfa in there", 'add an allergy to sulfa for her'], ['her mother breaks out from sulfa drugs all the time', 'add an allergy to sulfa for her'], ['let us have a look at the other lady', 'open Omar Testwell'], ['she would rather not come in on Friday any more', 'book her on Friday'], ['what is the weather like out there', 'Sunny.']]) {
      await tell(d, words, line); await until(() => seen(words), 'the question to the model: ' + words); await d.waitForTimeout(700); check(d.url() === was && !await as(d).count() && !await d.getByTestId('reader-offered').count() && !await card.getByTestId('cmd-add').count(), `not taken: “${words}” is not “${line}”`); }
    check(allergies() === 1 && booked() === 0, 'nothing was stored by any of it');
    // ---- F4 broken, slow, gone
    mood = 'broken'; await tell(d, 'could you kindly bring me over to the list of folks', 'open patients'); await d.getByText(/I found no list of the clinic/).first().waitFor(); check(d.url() === was, 'a broken server: the assistant answers as before');
    mood = 'slow'; const t0 = Date.now(); await tell(d, 'could you please kindly bring me over to the list of folks', 'open patients'); await d.waitForTimeout(500); await tell(d, 'open patients'); await d.waitForURL(/\/patients/); check(Date.now() - t0 < 6000, 'a slow server holds nobody up: the next words go at once');
    mood = 'well'; await tell(d, 'could you kindly bring me over to the day plan', 'open the schedule'); await d.waitForURL(/show=day/); check(true, 'and it is asked again once it answers');
    // ---- F5 in a visit
    // a visit that opens slowly: the bar of the other pages never stands there meanwhile (words typed into it went with it when the visit's own line came)
    const visit = (u) => new RegExp(`/api/encounters/${V}$`).test(u.pathname); await d.route(visit, async (r) => { await new Promise((ok) => setTimeout(ok, 1500)); await r.continue(); });
    await d.goto(`${WEB}/visit?id=${V}`); await d.getByText('Loading…').waitFor(); const early = await d.evaluate(() => new Promise((ok) => { let n = 0; const look = () => { if (document.querySelector('[data-testid=ask-box]')) return ok(n); if (document.querySelector('[data-testid=bar-box]')) n++; setTimeout(look, 30); }; look(); }));
    check(early === 0, 'while a visit is loading there is no box to type into that goes away again'); await d.unroute(visit);
    await d.goto(`${WEB}/visit?id=${V}`); await box(d).waitFor(); await tell(d, `could you please put latex down on Nora ${fam}'s allergies list`, `add an allergy to latex for Nora ${fam}`); await d.getByTestId('reader-yes').click(); await until(() => d.locator('button', { hasText: /latex/i }).count(), 'the card'); await d.waitForTimeout(500); check(allergies() === 1, 'in a visit nothing is entered without a press either');
    await d.goto(`${WEB}/visit?id=${V}`); await tell(d, 'get me out of here and back to the list of folks', 'open patients'); await d.getByRole('button', { name: 'Open the patient list' }).click(); await d.waitForURL(/\/patients/); check(true, 'and it leads to other pages, with one press: a visit is not left on a guess');
    await new Promise((ok) => { serve.closeAllConnections?.(); serve.close(ok); }); await tell(d, 'could you kindly bring me over to the day plan now', 'open the schedule'); await d.getByText(/I found no list of the clinic|Choose one|About which patient/i).first().waitFor(); check(/patients/.test(d.url()), 'the server is gone: as before there was one');
    check(!urls.some((u) => u.includes(fam) || /squeeze|penicillin|hives/i.test(u)), 'no name and no word is ever in an address'); check(!errs.length, 'no script error: ' + errs.join(' | '));
    console.log('reader_real: done');
  } catch (e) { console.error(e); for (const c of browser.contexts()) for (const p of c.pages()) console.error('--- ' + p.url() + '\n' + (await p.locator('[data-testid=assistant-bar], [data-testid=ask-drop]').allInnerTexts().catch(() => [])).join('\n').slice(0, 1200)); process.exitCode = 1; } finally { serve.closeAllConnections?.(); serve.close(); await browser.close(); }
})();
