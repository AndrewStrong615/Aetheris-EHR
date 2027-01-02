// Real-stack check: a button looks like a button. On every page, for every role, on a laptop, a tablet and a phone, nothing that can be pressed is bare or underlined
// text: every <button> has a border or a fill, and a link that DOES something ("Open viewer", "Add scans") is drawn like a button (a.btn). Left as they are:
// the menu, tabs, rows of a list and names that open a chart. On a tablet a small button is at least 40 px high.
// And none is faint: its edge or its face stands out at least 3 : 1 from what lies around it (WCAG 1.4.11), its words 4.5 : 1 from its face. A button that cannot be pressed just now is
// meant to be pale. The same for every word in it, for the edge of a box to type in, and once more as if the mouse stood on it; no button has the colour of an eye or of urgency, and the chosen one
// of several is told from the others.
// Then the visit with a drafted note, its questions and the signing window. Synthetic patients only.
// Run: E2E_REBUILD=1 E2E_SCRIPTS=buttons_real.js bash e2e/real_stack.sh
const { chromium } = require('playwright');
const crypto = require('crypto');
const { execFileSync } = require('child_process');
const { freshCode } = require('./totp');
const { visitScreen } = require('./visit');
const WEB = process.env.E2E_WEB || 'http://localhost:3000', OWNER = process.env.E2E_OWNER_URL || 'postgresql://postgres:postgres@localhost/ehr_e2e', SHOTS = process.env.E2E_SHOTS || '/tmp/shots-real';
const PASSWORD = 'demo-password-1234', secrets = {}, users = {};
const lit = (s) => `'${String(s).replace(/'/g, "''")}'`;
const psql = (q) => execFileSync('psql', [OWNER, '-qAt', '-v', 'ON_ERROR_STOP=1', '-c', q], { encoding: 'utf8' }).trim();
function own(role) {   // a fresh copy of a seeded account with a known TOTP secret
  if (!users[role]) {
    const email = `btn-${crypto.randomBytes(3).toString('hex')}-${role}@demo.example`, secret = Array.from(crypto.randomBytes(16), (b) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'[b % 32]).join('');
    psql(`INSERT INTO users (clinic_id, email, full_name, role, password_hash, mfa_secret, mfa_enabled)
      SELECT clinic_id, ${lit(email)}, full_name, role, password_hash, ${lit(secret)}, true FROM users WHERE email = ${lit(role + '@demo.example')}`);
    users[role] = email; secrets[email] = secret;
  }
  return users[role];
}
const check = (ok, msg) => { if (!ok) throw new Error('FAILED: ' + msg); console.log('ok  ' + msg); };
async function api(path, { method, body, token } = {}) {
  const r = await fetch(WEB + '/api' + path, { method: method || (body ? 'POST' : 'GET'), headers: { 'content-type': 'application/json', ...(token ? { authorization: 'Bearer ' + token } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text(); if (!r.ok) throw new Error(`${path} -> ${r.status} ${text}`);
  return text ? JSON.parse(text) : null;
}
const apiLogin = async (role) => { const email = own(role), r = await api('/auth/login', { body: { email, password: PASSWORD } }); return (await api('/auth/mfa/verify', { body: { code: await freshCode(secrets[email]) }, token: r.pending_token })).access_token; };

// what on this page can be pressed and does not look like it
const plain = (touch) => {
  const seen = (e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true }) && e.getBoundingClientRect().width > 0, clear = (c) => c === 'transparent' || /^rgba\(.*, 0\)$/.test(c);
  const bare = (s) => (parseFloat(s.borderTopWidth) === 0 || clear(s.borderTopColor)) && clear(s.backgroundColor) && s.backgroundImage === 'none' && s.boxShadow === 'none';
  const NAV = '.side, [role=tab], .palette, .nmlink, .nc-name, [role=option]', ROW = '.tabs > button, button.li, a.li, .dxrow, .rvline';   // a row of a list is the button itself: buttons inside a row are checked
  // steps in words (components/list/DESIGN.md): only in the places made for them, always the same strong words. On the doctor's pages (.ws) and around images (.calm) every small step is one,
  // and the answers to the one open question stand below each other in one tray (.acts, .answers, .eyes: components/encounter/DESIGN.md)
  const CALM = '.word, .arrow, .fold1, .tray > button, select.bare, .ws :is(.link, .mini, a.btn, .dotsb, .round, .actions .mic), .calm :is(.link, .mini, a.btn), .offer, .rv .acts button, .answers button, .eyes button';
  const PLACES = '.one, .receive, .slip, .endbar, .heads, .checkout, .ph, .didit, .claims, .listhead, [data-testid=took], .ws, .calm, .clens, .est, .words';
  const FLAT = CALM + ', .rvline, .menu .pop > *, .list > button';   // a line in an open menu, the line that unfolds a group, a whole row: they need words one can read, not an edge
  const rgba = (c) => { const m = c.match(/[\d.]+/g).map(Number); return m.length < 4 ? [...m, 1] : m; }, over = (a, b) => [0, 1, 2].map((i) => a[i] * a[3] + b[i] * (1 - a[3]));
  const lum = (c) => { const [r, g, b] = c.map((v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }); return .2126 * r + .7152 * g + .0722 * b; };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + .05) / (Math.min(x, y) + .05); };
  const face = (e) => { const all = []; for (let x = e; x; x = x.parentElement) all.push(rgba(getComputedStyle(x).backgroundColor)); return all.reverse().reduce((under, c) => over(c, under), [255, 255, 255]); };
  const faint = (e, s) => { if (e.matches(':disabled, [aria-disabled=true]')) return '';
    const around = face(e.parentElement), mine = face(e), edge = parseFloat(s.borderBottomWidth) && s.borderBottomStyle !== 'none' ? ratio(over(rgba(s.borderBottomColor), around), around) : 1, stands = Math.max(edge, ratio(mine, around)), words = ratio(over(rgba(s.color), mine), mine);
    return !e.matches(FLAT) && stands < 3 ? `too faint, ${stands.toFixed(2)} : 1` : e.innerText.trim() && words < 4.5 ? `its words are too faint, ${words.toFixed(2)} : 1` : ''; };
  // every word in it, also the small ones (a key, a count): each against what lies directly behind it
  const pale = (e) => { for (const x of [e, ...e.querySelectorAll('*')]) { const said = [...x.childNodes].filter((n) => n.nodeType === 3).map((n) => n.data.trim()).join(' ').trim(); if (!said || !seen(x)) continue;
    const under = face(x), n = ratio(over(rgba(getComputedStyle(x).color), under), under); if (n < 4.5) return `"${said.slice(0, 30)}" is too pale, ${n.toFixed(2)} : 1`; } return ''; };
  // blue, violet and teal are the eyes, red, amber and green how urgent something is: a button's face is black, white or grey (the microphone, recording and "ok" have a colour of their own)
  const coloured = (e) => { const c = face(e); return !e.matches('.mic, .rec, .ok') && Math.max(...c) - Math.min(...c) > 40 ? `its face has a colour, rgb(${c.map(Math.round)})` : ''; };
  // the chosen one of several must be told from the others
  const lost = (e) => { const on = (x) => x.matches('[aria-pressed=true], .on'), other = e.matches('button') && !e.matches('.dxrow') && on(e) && [...e.parentElement.children].find((x) => x !== e && x.matches('button:not(:disabled)') && !on(x) && !x.matches('.primary') && (x.hasAttribute('aria-pressed') || x.closest('.tabs')));
    return other && ratio(face(e), face(other)) < 3 ? `chosen, but looks like "${other.innerText.trim().slice(0, 30)}"` : ''; };
  const DOES = /^(open|add|edit|show|hide|read|use|mark|print|download|remove|withdraw|correct|book|cancel|close|change|go to|back to|try|save|check|start|stop|note|prices|chart|full chart|look)\b/i;
  return [...document.querySelectorAll('button, a')].filter(seen).filter((e) => !e.closest(NAV) && !e.matches(ROW)).map((e) => {
    const s = getComputedStyle(e), text = (e.innerText.trim() || e.getAttribute('aria-label') || '').replace(/\s+/g, ' ').slice(0, 60), acts = e.tagName === 'BUTTON' || e.classList.contains('btn');
    const calm = e.matches(CALM), why = calm && !e.closest(PLACES) ? 'words that act, outside the places for them' : calm && bare(s) && !e.matches('.arrow, .offer, .dotsb, .round, .fold1, select') && text && !e.matches(':disabled') && parseInt(s.fontWeight) < 600 ? 'its words are not strong' : acts && !calm && bare(s) ? 'no border and no fill' : acts && s.textDecorationLine.includes('underline') ? 'underlined' : !acts && bare(s) && DOES.test(text) && !e.closest('.crumb') && !calm ? 'a link that acts, drawn as text'
      : touch && e.matches('button.link, a.btn, .mini, .acts button, .word, .arrow, .rvline, .offer, .answers button, .eyes button, .tray > button') && e.getBoundingClientRect().height < 39.5 ? `only ${Math.round(e.getBoundingClientRect().height)} px high` : acts ? faint(e, s) : '';
    const next = acts && e.nextElementSibling?.matches('button, a.btn') && seen(e.nextElementSibling) && e.nextElementSibling, a = e.getBoundingClientRect(), b = next && next.getBoundingClientRect();
    const glued = b && !(next.matches('.arrow, .tray > button') || e.matches('.arrow')) && b.top < a.bottom && b.bottom > a.top && b.left - a.right < 3 && b.left >= a.left || b && b.top >= a.bottom && b.top - a.bottom < 2;
    return (why || glued) && `"${text}" (${e.tagName.toLowerCase()}.${e.className}): ${why || 'it touches the next button'}`; }).filter(Boolean)
    .concat([...document.querySelectorAll('input:not([type=checkbox], [type=radio], [type=file]), select, textarea, a.pill')].filter(seen).filter((e) => !e.matches(':disabled, [readonly], select.bare, .daypick input, .ws :is(.ap, .fu) :is(textarea, input):not(:placeholder-shown), .dict.compact .tx' /* the note reads like a page: a box that holds its words shows its edge under the mouse and the cursor, an empty one always */) && !e.closest('.askbar, .askbox, .palette, table.exam, .ap')).map((e) => { const s = getComputedStyle(e), n = parseFloat(s.borderBottomWidth) ? ratio(over(rgba(s.borderBottomColor), face(e.parentElement)), face(e.parentElement)) : 1;
      return n < 3 && `${e.tagName.toLowerCase()} "${e.getAttribute('aria-label') || e.placeholder || e.name || e.innerText || ''}": its edge is too faint, ${n.toFixed(2)} : 1`; }).filter(Boolean))
    .concat(['', 'under the mouse: '].flatMap((when) => { if (when) under(); const all = [...document.querySelectorAll('button:not(:disabled, [aria-disabled=true]), a.btn')].filter(seen); if (when) all.forEach((e) => e.classList.add('e2e-hover'));
      const l = all.map((e) => { const why = pale(e) || coloured(e) || lost(e); return why && `"${e.innerText.trim().replace(/\s+/g, ' ').slice(0, 40)}" (${e.className.replace(' e2e-hover', '')}): ${when}${why}`; }).filter(Boolean); all.forEach((e) => e.classList.remove('e2e-hover')); return l; }));
  // every rule for :hover once more for a class, right behind it: so all buttons can be looked at as if the mouse stood on them
  function under() { if (document.getElementById('e2e-still')) return; const twice = (list) => { for (let i = list.cssRules.length - 1; i >= 0; i--) { const r = list.cssRules[i]; if (r.selectorText?.includes(':hover')) list.insertRule(r.cssText.replaceAll(':hover', '.e2e-hover'), i + 1); else if (r.cssRules?.length && !r.selectorText) twice(r); } };
    for (const sheet of document.styleSheets) twice(sheet); const still = document.createElement('style'); still.id = 'e2e-still'; still.textContent = '*, *::before, *::after { transition: none !important; }'; document.head.append(still); }
};

(async () => {
  const desk = await apiLogin('frontdesk'), prov = await apiLogin('provider');
  const p = await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Bea', last_name: 'Button' + crypto.randomBytes(3).toString('hex'), dob: '1948-07-19', insurance_payer_id: 'DEMO1', insurance_member_id: 'M7' } }), P = p.patient_id;
  const Q = (await api('/patients?confirm_new=true', { token: desk, body: { first_name: 'Bea', last_name: p.last_name, dob: '1948-07-19', insurance_payer_id: 'AETNA' } })).patient_id;      // a second chart of the same person
  await api(`/patients/${P}/allergies`, { token: prov, body: { substance: 'sulfa', reaction: 'rash' } });
  await api(`/patients/${P}/medications`, { token: prov, body: { name: 'latanoprost 0.005% both eyes at bedtime' } });
  await api(`/patients/${P}/surgeries`, { token: prov, body: { kind: 'cataract', eye: 'OU' } }); psql(`UPDATE surgeries SET planned_on = current_date WHERE patient_id = '${P}' AND eye = 'OD'`);      // one with everything open, the note among it, and one without a day
  psql(`UPDATE clinics SET surgery_center = true WHERE clinic_id = (SELECT clinic_id FROM patients WHERE patient_id = '${P}')`); const DAY = `/surgery/day?id=${P}&op=${psql(`SELECT surgery_id FROM surgeries WHERE patient_id = '${P}' AND eye = 'OD'`)}`;      // the day of it in the clinic's own surgery center
  const visit = async (transcript) => { const E = (await api('/encounters', { token: prov, body: { patient_id: P } })).encounter_id; if (transcript) await api(`/encounters/${E}/process`, { token: prov, body: { transcript } }); return E; };
  const NOTE = 'Cornea clear both eyes. Eylea or Avastin right eye today. Done without complication. Macular edema right eye. Assessment: wet macular degeneration right eye. Plan: stop latanoprost. Return in 4 weeks.';
  await api('/stock/receive', { token: prov, body: { product: 'Eylea', lot: 'E2E1', expires_on: new Date(Date.now() + 9 * 864e5).toISOString().slice(0, 10), count: 4, source: 'bought' } });      // the stock page, and its line on the technician's page
  psql(`UPDATE clinics SET portal = true WHERE clinic_id = (SELECT clinic_id FROM patients WHERE patient_id = '${P}')`);      // the box of the patient's own page
  psql(`UPDATE clinics SET glasses_shop = true WHERE clinic_id = (SELECT clinic_id FROM patients WHERE patient_id = '${P}')`); await api('/frames/receive', { token: desk, body: { brand: 'Madeup', model: 'Harbor', count: 2 } });      // the glasses shop
  const drafts = { laptop: await visit(NOTE), tablet: await visit(NOTE), phone: await visit(NOTE) }, empty = await visit();
  const signed = psql(`SELECT encounter_id FROM encounters JOIN users u ON u.user_id = provider_id WHERE u.email = 'provider@demo.example' AND status IN ('signed', 'billed') ORDER BY encounters.created_at DESC LIMIT 1`);
  const PAGES = { provider: ['/patients', `/patient?id=${P}`, `/lens?id=${P}`, `/lens?id=${P}&check=1`, '/surgery', `/surgery?id=${P}`, `/surgery?id=${P}&plan=1`, DAY, `/visit?id=${empty}`, `/visit?id=${empty}&view=classic`, `/visit?id=${drafts.laptop}&view=classic`, ...(signed ? [`/visit?id=${signed}`, `/summary?id=${signed}`] : []), '/sessions'],
    technician: ['/patients', '/stock', DAY, `/intake?id=${empty}`, `/patient?id=${P}`], frontdesk: ['/patients', '/glasses', '/glasses?show=frames', '/patients?show=find', `/patient?id=${P}`, `/surgery?id=${P}`, `/join?a=${P}&b=${Q}`, `/record?id=${P}`, '/balances', `/statement?id=${P}`, `/estimate?id=${P}`], biller: ['/claims', '/claims/prices', '/patients', '/balances', `/patient?id=${P}`], admin: ['/patients', '/reports/quality', '/reports/feedback', '/notices', '/settings', '/settings#hours', '/settings#closed', '/staff', '/bring', '/reports', '/balances', `/patient?id=${P}`] };
  const browser = await chromium.launch(), found = [];   // every page is looked at before the script says what is wrong
  try {
    for (const [size, width, height, touch] of [['laptop', 1366, 900, false], ['tablet', 834, 1194, true], ['phone', 390, 844, true]]) await Promise.all(Object.entries(PAGES).map(async ([role, pages]) => {
      const ctx = await browser.newContext({ viewport: { width, height }, hasTouch: touch, isMobile: touch }), page = await ctx.newPage(), errs = [];
      page.setDefaultTimeout(15000); page.on('pageerror', (e) => errs.push(e.message)); page.on('dialog', (d) => d.accept());
      await page.goto(WEB + '/'); const at = async (name) => { const l = await page.evaluate(plain, touch); if (l.length) await page.screenshot({ path: `${SHOTS}/buttons_${role}_${size}.png`, fullPage: true }).catch(() => {}); console.log(`${l.length ? 'BAD' : 'ok '} ${role}, ${size}, ${name}`); l.forEach((x) => found.push(`${role}, ${size}, ${name}: ${x}`)); };
      await page.fill('input[autocomplete=username]', own(role)); await page.fill('input[type=password]', PASSWORD); await page.click('button:has-text("Continue")');
      await page.fill('input[autocomplete=one-time-code]', await freshCode(secrets[own(role)])); await at('sign-in'); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !u.pathname.match(/^\/?$/));
      const go = async (url) => { await page.goto(WEB + url); await page.waitForLoadState('networkidle'); await page.evaluate(() => document.querySelectorAll('details').forEach((d) => { d.open = true; })); await page.waitForTimeout(250);
        await page.waitForFunction(() => document.body.innerText.length > 180).catch(() => {});   // the list may arrive a moment after the page
        const words = await page.locator('body').innerText(); check(words.length > 180 && !/not found|cannot reach/i.test(words), `${role}, ${size}: ${url.split('?')[0]} opened`); };
      for (const url of pages) { await go(url); await at(url.replace(/[0-9a-f-]{30,}/, '…')); }
      if (role === 'provider') {   // the note, its questions, and the signing window
        await go(`/visit?id=${drafts[size]}`);
        if (await visitScreen(page) === 'workspace') {
          await page.locator('[data-testid=review-item][data-open=true]').first().waitFor(); await at('a drafted note with its questions');
          for (const id of ['add-dictated', 'confirm-item', 'dx-offer']) for (let n = 0; n < 6; n++) { await page.waitForFunction((i) => ![...document.querySelectorAll(`[data-testid=review-item][data-open=true] [data-testid=${i}]`)].some((b) => b.disabled), id);      // the answer before is still being saved: its button may go away under the press
            const all = page.locator('[data-testid=review-item][data-open=true], .dxpick').getByTestId(id), done = all.filter({ hasText: 'done today' }), b = await done.count() ? done : all; if (!await b.count() || (id === 'dx-offer' && n)) break; await b.first().click(); await page.waitForTimeout(150); }
          await page.getByText('Named in the dictation:').waitFor(); await at('the drugs that were named');
          await page.waitForFunction(() => { const b = document.querySelector('[data-testid=review-sign]'); return b && !b.disabled; }); await page.getByTestId('review-sign').click(); await page.getByTestId('sign-dialog').waitFor(); await page.waitForTimeout(1200);
          await page.screenshot({ path: `${SHOTS}/buttons_signing_${size}.png` }); await at('the signing window'); const drug = page.getByTestId('sign-dialog').getByRole('button', { name: /Eylea/ }).first(); await drug.click(); await page.waitForFunction((b) => b.getAttribute('aria-pressed') === 'true', await drug.elementHandle()); await at('a drug chosen there');
        }
      }
      check(!errs.length, `${role}, ${size}: no page error ${errs.join('; ')}`); await ctx.close();
    }));
  } finally { await browser.close(); }
  check(!found.length, `every button on every page looks like one${found.map((x) => '\n    ' + x).join('')}`);
})().catch((e) => { console.error(e.message || e); process.exit(1); });
