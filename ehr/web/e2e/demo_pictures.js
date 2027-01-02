// The eye pictures of the public demo and the large view (components/PictureView.tsx): today's scan beside last time's, zoom, measure, write the length into the read, save it; a photo's sizes are "about",
// a visual field has no length at all; the same on the patient's chart and with two fingers on a tablet. Run: node e2e/demo_pictures.js (the built workspace demo served at E2E_BASE)
const { chromium } = require('playwright');
const fs = require('fs');
const { visitScreen } = require('./visit');
const B = process.env.E2E_BASE || 'http://localhost:8766/Aetheris-EHR', SHOTS = process.env.E2E_SHOTS || '/tmp/shots_pictures';
fs.mkdirSync(SHOTS, { recursive: true });
let fails = 0;
const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) fails++; };
const errs = [];
(async () => {
  const browser = await chromium.launch();
  async function open(size, more = {}, role = 'provider') {
    const page = await (await browser.newContext({ viewport: size, deviceScaleFactor: Number(process.env.DSF || 1), ...more })).newPage(); page.setDefaultTimeout(15000);
    page.on('pageerror', (e) => errs.push('pageerror ' + e.message)); page.on('console', (m) => { if (m.type() === 'error') errs.push('console ' + m.text()); });
    page.on('response', (r) => { if (r.status() >= 400) errs.push('http ' + r.status() + ' ' + r.url()); }); page.on('dialog', (d) => d.accept());
    await page.goto(B + '/'); await page.fill('input[autocomplete=username]', role + '@demo.example'); await page.fill('input[type=password]', 'x'); await page.click('text=Continue');
    await page.fill('input[autocomplete=one-time-code]', '123456'); await page.click('button:has-text("Sign in")'); await page.waitForURL((u) => !/\/Aetheris-EHR\/?$/.test(u.pathname)); await page.waitForLoadState('networkidle', { timeout: 30000 });   // the note maker loads (10 MB): as long as in demo.js and demo_workspace.js
    return page;
  }
  const db = (page) => page.evaluate(() => JSON.parse(Object.entries(localStorage).find(([, v]) => v.startsWith('{') && v.includes('"scans"'))[1]));
  const visitOf = async (page, first) => { const d = await db(page), p = d.patients.find((x) => x.first_name === first); return { pid: p.patient_id, eid: d.encounters.find((e) => e.patient_id === p.patient_id && ['queued', 'in-progress'].includes(e.status)).encounter_id, d }; };
  const view = (page) => page.getByTestId('pictures'), glass = (page, n = 0) => view(page).locator('[data-pane]').nth(n);
  const loaded = (page) => page.waitForFunction(() => { const x = [...document.querySelectorAll('[data-testid=pictures] [data-pane] img')]; return x.length && x.every((i) => i.complete && i.naturalWidth && i.style.width); });
  const shot = (page, n) => page.screenshot({ path: `${SHOTS}/${n}.png` });
  /** Draws a line on the picture itself, by parts of its width and height, as it stands on the screen now. */
  const draw = async (page, n, [x1, y1], [x2, y2]) => { const b = await glass(page, n).locator('img').boundingBox(); await page.mouse.move(b.x + x1 * b.width, b.y + y1 * b.height); await page.mouse.down(); await page.mouse.move(b.x + (x1 + x2) / 2 * b.width, b.y + (y1 + y2) / 2 * b.height); await page.mouse.move(b.x + x2 * b.width, b.y + y2 * b.height); await page.mouse.up(); };
  const lengths = (page) => view(page).getByTestId('length').allInnerTexts();

  // ---- the visit: today's scan beside last time's ----
  const page = await open({ width: 1366, height: 900 });
  const omar = await visitOf(page, 'Omar');
  await page.goto(`${B}/visit/?id=${omar.eid}`); await visitScreen(page); await page.getByTestId('imaging').scrollIntoViewIfNeeded();
  await page.getByTestId('scan-prior').first().locator('img').waitFor(); await page.waitForTimeout(500); await page.getByTestId('imaging').scrollIntoViewIfNeeded(); await shot(page, 'visit');
  ok(!await page.getByTestId('add-scans').count(), 'no way to add a picture in the demo');
  await page.getByTestId('scan-today').first().locator('button.pic').click(); await view(page).waitFor(); await loaded(page);
  ok(/Testwell, Omar/.test(await view(page).locator('.whose').innerText()) && /DOB 1951/.test(await view(page).locator('.whose').innerText()), 'whose picture it is stands on top');
  await view(page).getByLabel('Beside it').selectOption({ index: 1 }); await page.waitForFunction(() => document.querySelectorAll('[data-testid=pictures] [data-pane] img').length === 2); await loaded(page); await page.waitForTimeout(300);
  const heads = await view(page).locator('figcaption').allInnerTexts();
  ok(/right eye/.test(heads[0]) && /right eye/.test(heads[1]) && /prior/.test(heads[0]) && /this visit/.test(heads[1]) && heads.every((h) => /made-up picture/.test(h)), 'the older one stands on the left, the same eye, both named as made up: ' + heads.join(' | ').replace(/\n/g, ' '));
  const boxes = () => Promise.all([0, 1].map((n) => glass(page, n).locator('img').boundingBox()));
  let [l, r] = await boxes(); ok(Math.abs(l.y - r.y) < 1 && Math.abs(l.width - r.width) < 1, 'both at the same height and size'); await shot(page, 'beside');
  // the wheel makes both larger around the same place
  await page.mouse.move(l.x + l.width / 2, l.y + l.height / 2); for (let i = 0; i < 4; i++) await page.mouse.wheel(0, -120); await page.waitForTimeout(150);
  const [l2, r2] = await boxes(); ok(l2.width > l.width * 1.8 && Math.abs(l2.width - r2.width) < 1 && Math.abs(l2.y - r2.y) < 1, `zoomed together ${(l2.width / l.width).toFixed(1)} times`);
  // measuring: a tenth of the picture's height is 0.1 x 496 x 0.0039 mm = 193 um, whatever the zoom
  await view(page).getByText('Measure', { exact: true }).click(); await page.waitForTimeout(100); const still = await glass(page, 1).boundingBox(); await draw(page, 1, [0.47, 0.55], [0.47, 0.65]);
  const at = await lengths(page); ok(JSON.stringify(await glass(page, 1).boundingBox()) === JSON.stringify(still), 'the picture does not move under the finger'); ok(at.length === 1 && Math.abs(parseInt(at[0]) - 193) <= 4 && /µm/.test(at[0]), 'a line in micrometres: ' + at);
  await shot(page, 'measured');
  const said = await view(page).getByTestId('write-measure').getAttribute('title'); await view(page).getByTestId('write-measure').click();
  ok(/Measured by hand on the picture, right eye: \d+ µm\./.test(said) && /not saved yet/.test(await view(page).locator('footer').innerText()), 'the words go into the read: ' + said);
  ok(await page.evaluate(() => document.querySelector('[data-testid=pictures]').contains(document.activeElement)), 'the keys still belong to the picture');
  // a line that was corrected takes the place of the first words; a line on the older picture (read long ago) is written nowhere
  const end = await glass(page, 1).locator('circle.end').nth(1).boundingBox(); await page.mouse.move(end.x + 8, end.y + 5); await page.mouse.down(); await page.mouse.up(); ok((await lengths(page))[0] === at[0], 'a touch beside the end of a line does not move it');
  await page.mouse.move(end.x + 8, end.y + 5); await page.mouse.down(); await page.mouse.move(end.x + 8, end.y + 45, { steps: 3 }); await page.mouse.up();
  const button = view(page).getByTestId('write-measure'), now = await button.getAttribute('title'); ok(now !== said && /^Correct it in my read \(right eye, /.test(await button.innerText()), 'it names the eye and the day: ' + await button.innerText()); await button.click();
  await draw(page, 0, [0.48, 0.5], [0.48, 0.6]); ok((await lengths(page)).length === 2 && !await button.count(), 'a line on the older picture goes into no read');
  await view(page).getByText('Remove last line').click(); ok((await glass(page, 1).getByTestId('length').count()) === 1 && !await glass(page, 0).getByTestId('length').count(), 'the line drawn last is the one that goes');
  await view(page).getByText('Move', { exact: true }).click(); await glass(page, 0).dblclick({ position: { x: 300, y: 300 } }); await page.waitForTimeout(150);
  [l, r] = await boxes(); ok(l.width < l2.width, 'double tap: the whole picture again');
  await page.keyboard.press('Escape'); await view(page).waitFor({ state: 'detached' });
  const reads = page.locator('#scans textarea'); ok((await reads.evaluateAll((x) => x.map((t) => t.value))).filter(Boolean).join('|') === now, 'the corrected words alone stand in the box of that scan'); await shot(page, 'in_the_read');
  ok((await db(page)).scans.filter((x) => !x.interpretation).length === 6, 'nothing is saved before the doctor saves it');

  // ---- measured words stay beside dictated ones: when the note is made again, the new words replace the old ones and the length stays ----
  const box = page.locator('#scans textarea').first(), dictated = page.getByTestId('dictation').locator('textarea').first(), save = page.getByTestId('save-reads');
  // the page reads the words anew once or twice right after a note: for a moment only the length stands in the box. It must never be possible to save that alone: a saved read is final
  await page.evaluate((length) => { window.__alone = 0; const look = () => { const t = document.querySelector('#scans textarea'), b = document.querySelector('#scans [data-testid=save-reads]'); if (window.__watch && t?.value === length && b && !b.disabled) window.__alone++; requestAnimationFrame(look); }; look(); }, now);
  const make = async (t) => {
    await dictated.fill(t); await page.waitForTimeout(150); ok(await box.inputValue() === now && await save.isDisabled(), 'dictated and not in a note yet: the length alone cannot be saved'); await page.evaluate(() => { window.__watch = true; });
    await page.getByTestId('structure').click();
    await page.waitForFunction((w) => { const on = document.querySelector('#scans textarea')?.value.includes(w); window.__since = on ? window.__since || Date.now() : 0; return on && Date.now() - window.__since > 1000; }, /dry/.test(t) ? 'dry' : 'fluid', { timeout: 40000 });
    ok(await page.evaluate(() => { window.__watch = false; return window.__alone; }) === 0 && !await save.isDisabled(), 'never saveable without the dictated words, and with them it is'); };
  await make('OCT macula right eye trace fluid. Assessment: wet AMD OD.'); const one = await box.inputValue(); ok(/trace fluid\. Measured/.test(one) && one.endsWith(now), 'dictated and measured: ' + one);
  await make('OCT macula right eye dry. Assessment: wet AMD OD.'); const two = await box.inputValue(); ok(!/fluid/.test(two) && /dry/.test(two) && two.endsWith(now), 'said anew: ' + two);

  // ---- a photo: sizes worked out for an average eye; a visual field: none ----
  const pick = async (word) => { const o = await view(page).getByLabel('Beside it').locator('option').allInnerTexts(), k = o.find((x) => x.includes(word)); await view(page).getByLabel('Beside it').selectOption({ label: k }); await loaded(page); await page.waitForTimeout(300); };
  await page.getByTestId('scan-today').first().locator('button.pic').click(); await view(page).waitFor(); await loaded(page); await pick('Fundus photo');
  ok(/Two different eyes/.test(await view(page).locator('footer').innerText()), 'another eye beside it is said');
  await view(page).getByText('Measure', { exact: true }).click(); await page.waitForTimeout(100); await draw(page, 0, [0.3, 0.3], [0.3, 0.4]); const on = await lengths(page);
  ok(on.length === 1 && /^about 1\.2 mm$/.test(on[0]) && /average eye/.test(await view(page).locator('footer').innerText()), 'on a photo it says "about": ' + on); await shot(page, 'photo');
  await page.keyboard.press('Escape');

  // ---- the earlier, signed visits of the demo can be opened ----
  const past = (await db(page)).encounters.filter((e) => ['signed', 'billed'].includes(e.status)); let open2 = 0;
  for (const e of past) { await page.goto(`${B}/visit/?id=${e.encounter_id}`); await page.getByText('Assessment').first().waitFor().then(() => open2++, () => console.log('  not opened: ' + e.chief_complaint)); }
  ok(past.length >= 5 && open2 === past.length, `${open2} of ${past.length} signed visits open`);

  const ada = await visitOf(page, 'Ada');
  await page.goto(`${B}/patient/?id=${ada.pid}`); await page.getByTestId('fold-images').locator('summary').first().click(); await page.locator('[data-testid=fold-images] .study').first().waitFor(); await page.waitForTimeout(300);
  ok(!await page.locator('[data-testid=fold-images]').getByText(/^(Add images|Remove|Withdraw.*)$/).count(), 'the chart offers no adding or removing either');
  await page.locator('[data-testid=fold-images] .study', { hasText: 'Visual field' }).first().locator('.shead').click({ position: { x: 300, y: 12 } }); await page.locator('[data-testid=fold-images] button.pic').first().click(); await view(page).waitFor(); await loaded(page);
  await view(page).getByText('Measure', { exact: true }).click(); await page.waitForTimeout(100); await draw(page, 0, [0.2, 0.2], [0.5, 0.5]);
  ok(!await view(page).locator('figcaption .pill').count(), 'away from a visit no picture is called prior'); ok((await lengths(page)).every((x) => !/\d/.test(x)) && /no length here/.test(await view(page).locator('footer').innerText()), 'a visual field gives a line no length'); await shot(page, 'field'); await page.keyboard.press('Escape');

  // ---- a tablet: two fingers ----
  const pad = await open({ width: 820, height: 1180 }, { hasTouch: true }), ben = await visitOf(pad, 'Cleo');
  await pad.goto(`${B}/visit/?id=${ben.eid}`); await visitScreen(pad); await pad.getByTestId('scan-today').first().locator('button.pic').click(); await view(pad).waitFor(); await loaded(pad);
  const touch = await pad.context().newCDPSession(pad), b = await glass(pad).locator('img').boundingBox(), cx = b.x + b.width / 2, cy = b.y + b.height / 2;
  const fingers = (type, d) => touch.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x: cx - d, y: cy, id: 1 }, { x: cx + d, y: cy, id: 2 }] });
  await fingers('touchStart', 60); for (const d of [80, 120, 160, 180]) await fingers('touchMove', d); await fingers('touchEnd'); await pad.waitForTimeout(200);
  const b2 = await glass(pad).locator('img').boundingBox(); ok(Math.abs(b2.width / b.width - 3) < 0.2, `two fingers, three times as far apart: ${(b2.width / b.width).toFixed(2)} times as large`); await shot(pad, 'tablet');
  // measuring, the first finger of a zoom comes down on the end of a line: the line stays as it was
  await view(pad).getByText('Measure', { exact: true }).click(); await page.waitForTimeout(100); await draw(pad, 0, [0.5, 0.45], [0.5, 0.55]); const was = (await lengths(pad))[0], e1 = await glass(pad).locator('circle.end').nth(1).boundingBox(), px = e1.x + e1.width / 2, py = e1.y + e1.height / 2;
  const pair = (type, a, c) => touch.send('Input.dispatchTouchEvent', { type, touchPoints: [a && { ...a, id: 1 }, c && { ...c, id: 2 }].filter(Boolean) });
  await pair('touchStart', { x: px, y: py }); await pair('touchMove', { x: px, y: py + 30 }); await pair('touchStart', { x: px, y: py + 30 }, { x: px + 80, y: py + 30 }); await pair('touchMove', { x: px - 30, y: py + 30 }, { x: px + 110, y: py + 30 }); await pair('touchEnd'); await pad.waitForTimeout(200);
  ok((await lengths(pad)).join() === was, `a zoom that begins on the end of a line leaves it at ${was}`); await view(pad).getByText('Move', { exact: true }).click();
  await view(pad).getByLabel('Beside it').selectOption({ index: 1 }); await loaded(pad); await pad.waitForTimeout(300); await shot(pad, 'tablet_two');
  await browser.close();
  console.log([...new Set(errs)].join('\n'));
  ok(!errs.length, 'no errors on the pages');
  if (fails) process.exit(1);
})().catch((e) => { console.error(e); process.exit(1); });
