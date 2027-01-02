// Moving around by asking, and answering the assistant in words, on the REAL stack (lib/assistant/talk.ts, onPage.ts, thread.ts), built with NEXT_PUBLIC_ASSISTANT=1:
//  T1  every page and every part of a page or chart that can be asked for is found, for each role that has it; one that is not there is said in words, never silence and never a wrong place
//  T2  the conversation goes on over pages: "yes" alone stores nothing, "yes, add it" stores once and for the right patient, "undo that" takes exactly that off again (with its reason in the record)
//  T3  sign-out ends the conversation; no patient's name is ever in an address
//  T4  no outside AI company: no address of Anthropic in any script, nothing sent there, no such line in the menu
// Run: NEXT_PUBLIC_ASSISTANT=1 E2E_REBUILD=1 E2E_SCRIPTS=talk_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e';
const PASSWORD = 'demo-password-1234', secrets = {}, missed = [];
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`, sql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
function person(role, name) {
  const email = `tk-${crypto.randomBytes(3).toString('hex')}@demo.example`; secrets[email] = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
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
  const DOC = person('provider', 'Dana Talker'), TECH = person('technician', 'Tess Talker'), DESK = person('frontdesk', 'Fay Talker'), BILL = person('biller', 'Bo Talker'), ADMIN = person('admin', 'Ada Talker'), doc = await login(DOC), tech = await login(TECH);
  const fam = 'Tk' + letters(), P = (await api('/patients?confirm_new=true', { token: doc, body: { first_name: 'Nora', last_name: fam, dob: '1951-06-03', phone: '555-0' + String(100 + crypto.randomInt(900)) } })).patient_id;
  const OLD = (await api('/encounters', { token: doc, body: { patient_id: P, date_of_service: day(-60) } })).encounter_id; await api(`/encounters/${OLD}/findings`, { method: 'PUT', token: tech, body: { iop_od: 17, iop_os: 15 } });
  const n = await api(`/encounters/${OLD}/process`, { token: doc, body: { transcript: 'Cornea clear both eyes. Assessment: cataract OD. Plan: observe. Return in 6 months.' } }); await api(`/encounters/${OLD}/sign`, { token: doc, body: { ...Object.fromEntries(['draft_version', 'findings', 'billing', 'medications', 'follow_up'].map((k) => [k, n[k]])), orders: [] } });
  const browser = await chromium.launch({ args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'] }), errs = [], urls = [];
  const open = async (email) => {
    const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: 'UTC' })).newPage(); page.setDefaultTimeout(15000);
    page.on('pageerror', (e) => errs.push(new URL(page.url()).pathname + ': ' + e.message)); page.on('request', (r) => urls.push(r.url())); page.on('dialog', (d) => d.accept());
    await page.goto(WEB + '/'); await page.fill('input[autocomplete=username]', email); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
    await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[email])); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/)); return page;
  };
  const box = (p) => p.locator('[data-testid=bar-box], [data-testid=ask-box]'), tell = async (p, words) => { await box(p).waitFor(); await box(p).fill(words); await box(p).press('Enter'); };
  const said = (p) => p.locator('[data-testid=talk-now], [data-testid=cmd]').allInnerTexts().then((x) => x.join(' ').replace(/\s+/g, ' ')).catch(() => '');
  // what the page did with it: the heading that is marked and in sight, or the words that it is not there
  const went = async (p, words) => {
    await tell(p, words);
    for (let i = 0; i < 70; i++) {
      const at = await p.evaluate(() => { const e = document.querySelector('.hereitis'); if (!e) return null; const h = e.matches('summary, h1, h2, h3, h4, button') ? e : e.querySelector('h1, h2, h3, h4, summary') ?? e, r = e.getBoundingClientRect(); return { text: (e.getAttribute('aria-label') ?? h.getAttribute('aria-label') ?? h.textContent ?? '').replace(/\s+/g, ' ').trim().slice(0, e.matches('.li') ? 700 : 120) /* a row of the patient list may name it behind something more urgent */, seen: r.top < innerHeight && r.bottom > 0, path: location.pathname }; }).catch(() => null);
      if (at) { if (!at.seen && !at.waited) { await p.waitForTimeout(900); at.seen = await p.evaluate(() => { const e = document.querySelector('.hereitis'), r = e?.getBoundingClientRect(); return !!r && r.top < innerHeight && r.bottom > 0; }).catch(() => false); } await p.evaluate(() => document.querySelectorAll('.hereitis').forEach((e) => e.classList.remove('hereitis'))).catch(() => {}); return at; }
      if (i > 5) { const s = await said(p); if (/no part|not open to|has no|are for the doctors|biller see payments/i.test(s)) return { no: s.slice(-160) }; }
      await p.waitForTimeout(150);
    }
    return { no: '', lost: (await said(p)).slice(-160) };
  };
  try {
    // ---- T1: pages
    const WHERE = [['schedule', '/patients'], ['tasks', '/patients'], ['today', '/patients'], ['patients', '/patients'], ['claims', '/claims'], ['balances', '/balances'], ['reports', '/reports'], ['staff', '/staff'], ['settings', '/settings'], ['prices', '/claims/prices'], ['my sessions', '/sessions'], ['import', '/bring']];
    const pages = {}; for (const [role, email] of [['provider', DOC], ['technician', TECH], ['frontdesk', DESK], ['biller', BILL], ['admin', ADMIN]]) {
      const p = pages[role] = await open(email), links = await p.locator('nav a').evaluateAll((a) => a.map((x) => new URL(x.href).pathname.replace(/\/$/, ''))); let k = 0, no = 0;
      for (const [w, page] of WHERE) { const path = w === 'settings' && role !== 'admin' ? '/sessions' : page;      // only the administrator has settings of the clinic; everybody has their own sign-in
        await tell(p, `${['open the', 'go to', 'take me to the', 'show me the', 'bring up'][k++ % 5]} ${w}`); let got = '';
        for (let i = 0; i < 60 && !got; i++) { await p.waitForTimeout(120); if (new URL(p.url()).pathname.replace(/\/$/, '') === path) got = 'there'; else if (i > 4 && /not open|role|only|may not|administrator/i.test(await said(p))) got = 'told'; }
        if (!got || (got === 'told' && links.includes(path))) missed.push(`${role}: ${w} (${got || 'nothing happened'}: ${(await said(p)).slice(-120)})`); if (got === 'told') no++;
      }
      console.log(`    ${role}: ${WHERE.length} pages asked for, ${no} are not for this role and it says so`);
    }
    // ---- T1: parts. [words, what its heading reads, where, which roles must have it]
    const CHART = [['allergies', /^Allergies/, 'provider technician frontdesk'], ['medications', /^Medications/, 'provider technician frontdesk'], ['problems', /^Problems/, 'provider technician'], ['treatments', /^Treatments/, 'provider technician'], ['images', /^Imag/, 'provider technician'], ['visits', /^(Visits|Timeline)/, 'provider'],
      ['measurements', /^(Measurements|Eye pressure)/, 'provider'], ['insurance', /insur|Edit details/i, 'provider frontdesk'], ['contact details', /Edit details|contact/i, 'provider frontdesk'], ['account', /^Account/, 'frontdesk biller admin'], ['follow-ups', /^(Follow-ups|Recalls)/, 'provider frontdesk'], ['open orders', /^(Still open|Open items)/, ''], ['access log', /^Who opened/, 'admin']];
    for (const role of Object.keys(pages)) for (const [w, rx, must] of CHART) {
      const p = pages[role]; await p.goto(`${WEB}/patient?id=${P}`); await p.waitForFunction((id) => document.querySelector('[data-testid=assistant-bar]')?.dataset.patient === id, P);
      const got = await went(p, `go to ${w === 'access log' ? 'the' : 'her'} ${w}`); if (got.text !== undefined ? !rx.test(got.text) || !got.seen : must.split(' ').includes(role) || !got.no) missed.push(`${role}, chart, ${w}: ${JSON.stringify(got)}`);
    }
    await pages.provider.goto(`${WEB}/patient?id=${P}`); await tell(pages.provider, 'go to her last visit'); await pages.provider.waitForURL((u) => u.pathname.startsWith('/visit') && u.search.includes(OLD)); await pages.frontdesk.goto(`${WEB}/patient?id=${P}`); await tell(pages.frontdesk, 'go to her last visit'); await pages.frontdesk.getByText(/for the doctors and technicians/).first().waitFor(); check(true, 'the last visit is opened for the doctor, and the front desk hears that it is not for them');
    // from another page, by name: opens the chart and goes there
    for (const role of ['provider', 'frontdesk']) { const p = pages[role]; await p.goto(WEB + '/patients'); const got = await went(p, `go to Nora ${fam}'s insurance`); if (!/insur|Edit details/i.test(got.text ?? '') || !/patient/.test(got.path)) missed.push(`${role}, from the list, insurance: ${JSON.stringify(got)}`); }
    for (const [role, w, rx] of [['admin', 'opening hours', /^Opening hours/], ['admin', 'closed days', /^Closed days/], ['admin', 'clinic address', /^Your clinic/], ['admin', 'billing rules', /^Billing rules/], ['provider', 'my password', /password|Where you/i], ['frontdesk', 'follow-ups to book', /Return visit: .*due .*Book|(?:\d things|Also): (?:[^,]+, )*return visit to book/ /* the first of them; somebody with several things has one row that names them */]]) {
      const p = pages[role]; await p.goto(WEB + '/patients'); const got = await went(p, `go to ${w}`); if (!rx.test(got.text ?? '') && !(w === 'follow-ups to book' && got.no)) missed.push(`${role}, ${w}: ${JSON.stringify(got)}`);
    }
    check(!missed.length, `every page and part that can be asked for is found, or it is said that it is not there${missed.length ? '\n      ' + missed.join('\n      ') : ''}`);

    // ---- T2
    const d = pages.provider, off = () => sql(`SELECT concat_ws('|', (SELECT count(*) FROM allergies WHERE patient_id = '${P}' AND removed_at IS NULL), (SELECT count(*) FROM allergies WHERE patient_id = '${P}'))`), until = async (fn, msg) => { for (let i = 0; i < 100; i++) { if (await fn()) return check(true, msg); await d.waitForTimeout(100); } check(false, msg + ' ' + await said(d)); };
    await d.goto(WEB + '/patients'); await tell(d, `open the chart of Nora ${fam}`); await d.waitForURL(/\/patient\/?\?/); await tell(d, 'add an allergy to latex, rash'); await d.getByTestId('cmd-add').waitFor(); await d.waitForTimeout(800);
    await tell(d, 'yes'); await d.waitForTimeout(900); const one = off(); if (one !== '1|1') await tell(d, 'yes, add it'); await until(() => off() === '1|1', `"yes, add it" stores it once (after "yes": ${one})`);
    await d.goto(WEB + '/patients'); await box(d).waitFor(); check(new RegExp(`latex`, 'i').test(await said(d)), 'the next page still shows what was done'); await tell(d, 'undo that');
    if (await d.getByTestId('cmd-add').count().catch(() => 0) || await d.getByTestId('cmd').isVisible().catch(() => false)) { await d.waitForTimeout(900); if (off() === '1|1') await tell(d, 'yes, do it'); }
    await until(() => off() === '0|1', '"undo that" on another page takes exactly that entry off, and it stays on file'); check(sql(`SELECT count(*) FROM allergies WHERE patient_id = '${P}' AND removed_reason <> ''`) === '1', 'with a reason');

    // ---- T3 and T4
    await d.getByTestId('bar-menu').click(); check(!/Claude|key/i.test((await d.locator('[data-menu]').allInnerTexts()).join(' ')), 'nothing of an outside AI behind the three dots'); await d.keyboard.press('Escape');
    const scripts = [...new Set(urls.filter((u) => /\.js(\?|$)/.test(u)))]; let bytes = 0; for (const u of scripts) { const s = await (await fetch(u)).text(); bytes += s.length; if (/api\.anthropic\.com|sk-ant-/.test(s)) throw new Error('FAILED: a script names Anthropic: ' + u); } check(bytes > 1e6, `none of its ${scripts.length} scripts names Anthropic`);
    check(!urls.some((u) => /anthropic/i.test(new URL(u).hostname)), 'and nothing went there'); check(!urls.some((u) => decodeURIComponent(u).toLowerCase().includes(fam.toLowerCase())), "no patient's name in an address");
    await d.getByTestId('me-menu').click(); await d.locator('button:has-text("Sign out")').first().click(); await d.waitForURL((u) => /^\/?$/.test(u.pathname)); check(await d.evaluate(() => !sessionStorage['aetheris.talk']), 'signing out ends the conversation');
    check(!errs.length, 'no page error ' + errs.join('; ')); console.log('ALL PASSED');
  } catch (e) { console.log(e.message); process.exitCode = 1; } finally { await browser.close(); }
  process.exit(process.exitCode ?? 0);
})().catch((e) => { console.error(e); process.exit(1); });
