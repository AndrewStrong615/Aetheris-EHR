// Which visit screen did this build open? The e2e scripts that drive /visit work on both: the new physician workspace and the classic screen
// (lib/encounter/flag.ts). A build that was asked for one of them (NEXT_PUBLIC_ENCOUNTER_WORKSPACE=1 or 0, the same variable the build reads) and
// opens the other is a failure, so a script can never pass on the wrong screen.
require('./questions');      // pressing inside a closed question opens it first, as a person does
const asked = { 1: 'workspace', 0: 'classic' }[process.env.NEXT_PUBLIC_ENCOUNTER_WORKSPACE];

async function visitScreen(page) {
  await page.waitForSelector('[data-testid=workspace], .card.banner');
  const is = await page.locator('[data-testid=workspace]').count() ? 'workspace' : 'classic';
  if (asked && is !== asked) throw new Error(`FAILED: this build was asked for the ${asked} visit screen and opened the ${is} one`);
  return is;
}

// The signing window is open and takes presses. A list that comes late (over 0.3 s, a busy test machine) makes the window ignore presses for 0.7 s,
// so that a finger already on its way does not hit something new (Actions.tsx, openFrom). A script presses in the very moment a button is there.
async function windowReady(page) {
  await page.waitForSelector('[data-testid=confirm-sign][aria-disabled=false]');
  await page.waitForTimeout(800);
}

// A new note is saved a moment after it stands there, and for that tenth of a second "Review & sign" is off: a script that presses it in between presses nothing.
async function noteSaved(page) {
  await page.waitForSelector('[data-testid=save-state][data-s=saved]');
  await page.waitForSelector('[data-testid=ready]');
}

// Press Sign in it the way a person does.
async function pressSign(page) {
  await windowReady(page);
  await page.click('[data-testid=confirm-sign]');
}

// The assistant (built in only with NEXT_PUBLIC_ASSISTANT=1) is there from the beginning and is another thing than the dictation: turning it on or off touches no microphone. Whether answers are read aloud is an item of the menu in its line.
async function assistant(page, want) {
  const at = page.getByTestId('assistant'), mode = () => at.getAttribute('data-mode'); await at.waitFor();
  if (want === 'off') { if (await mode() !== 'off') { await inMenu(page, 'assistant-menu', 'assistant-off'); await page.waitForTimeout(500); } }      // (a second press within half a second is a double click)
  else {
    if (await mode() === 'off') { await page.getByTestId('assistant-on').click(); await page.waitForTimeout(500); }
    if (await mode() !== want) await inMenu(page, 'assistant-menu', 'assistant-sound'); await page.keyboard.press('Escape'); }
  if (await mode() !== want) throw new Error(`FAILED: the assistant is ${await mode()}, not ${want}`);
}
async function micOff(page) {
  const mic = page.getByTestId('dict-toggle'); await page.waitForTimeout(600);      // a double click is one press
  if (/^Stop/.test(await mic.innerText())) await mic.click({ timeout: 3000 }).catch(() => {});      // no microphone in this browser: it has gone back by itself
  await page.waitForFunction(() => !/recording|finalizing|loading/.test(document.querySelector('[data-testid=dictation]').dataset.phase), null, { timeout: 90000 });
  await page.waitForTimeout(500);      // Start pressed right behind Stop would be the second half of a double click
}
// The part below its line: questions to press, the last answer, what was asked before.
async function assistantOpen(page) { if (!await page.locator('.askdrop .quick').count()) await page.getByTestId('ask-box').click(); await page.locator('.askdrop .quick').waitFor(); }
// A question that has a short answer: the entries below it stand behind "Show where this stands".
async function unfold(page) { const at = page.locator('[data-testid=found-more]:not([open]) > summary'); if (await at.count()) await at.click(); }
// What is needed rarely stands in a menu (components/encounter/Menu.tsx): press the menu's button, then the item. On the old visit screen the same button stands on the page itself.
async function inMenu(page, name, item) {
  await page.locator(`[data-testid=${name}], [data-testid=${item}]`).first().waitFor();
  if (!await page.getByTestId(item).count()) await page.getByTestId(name).click();
  await page.getByTestId(item).click();
}
// The Claims page: one claim's row, and what it offers once it is open.
const claimRow = (page, who, kind = 'claim-row') => page.getByTestId(kind).filter({ hasText: who }).first();
async function claimMenu(row, item) { await unrow(row); await row.getByTestId('choices').getByText(item, { exact: true }).click(); }
async function claimItems(row) { await unrow(row); const all = await row.getByTestId('choices').getByRole('button').allInnerTexts(); await row.getByTestId('row-more').click(); return all.map((x) => x.trim()); }
// what stands in a menu, without pressing any of it
async function menuItems(page, name) { await page.getByTestId(name).click(); const all = await page.locator('[data-menu] [role^=menuitem]').evaluateAll((e) => e.map((x) => ({ id: x.dataset.testid, text: x.innerText, off: !!x.disabled, on: x.getAttribute('aria-checked') }))); await (page.keyboard ?? page.page().keyboard).press('Escape'); return all; }

// The one patient list (app/patients, components/list/Rows.tsx). A row is a patient; several things about one of them stand folded in it.
// One entry of a patient: the row itself when it is the only or the first thing, else unfolded in the row. `who`: words of the row (its name), `kind`: the entry's data-testid.
async function entry(page, kind, who, words) {
  let all = page.locator(`.qlist.one .li[data-testid="${kind}"], .qlist.one .li:has([data-testid="${kind}"])`).filter({ hasText: who }); if (words) all = all.filter({ hasText: words }); const row = all.first(); await row.waitFor();
  // Both places in ONE locator, looked up anew at every use: when a list is read again the entry may move from "folded in the row" to "the row itself" (the visit answers a call, the call goes, the booking
  // stays), and whoever had looked once waited in the old place for good.
  const main = words ? row.and(page.getByTestId(kind)).filter({ hasText: words, hasNot: page.locator('.thing').filter({ hasText: words }) }) : row.and(page.getByTestId(kind));
  const at = main.or(words ? row.getByTestId(kind).filter({ hasText: words }) : row.getByTestId(kind)).first(); await at.waitFor({ state: 'attached' });
  const shut = row.locator('[data-testid=row-more][aria-expanded=false]');
  for (let i = 0; i < 20 && !await at.isVisible(); i++) { if (await shut.count()) await shut.click({ timeout: 1000 }).catch(() => {}); await page.waitForTimeout(50); }      // it may have become the row itself just now: then there is nothing to unfold
  await at.waitFor(); return at;
}
// What an entry offers once its row is open (its own steps, in words), and pressing one of them. `at`: what entry() gave back.
async function choices(page, at) {
  await unrow(at); const thing = await at.evaluate((e) => e.matches('.thing')); return thing ? at.locator(':scope > .choices') : at.locator(':scope > .more.things > .choices');
}
// opens the row an entry stands in, if it opens at all
async function unrow(at) { await at.waitFor(); const shut = at.locator('xpath=ancestor-or-self::*[contains(concat(" ", @class, " "), " li ")][1]').locator('[data-testid=row-more][aria-expanded=false]'); if (await shut.count()) await shut.click(); }
async function offers(page, at) { const c = await choices(page, at); return await c.count() ? (await c.getByRole('button').allInnerTexts()).map((x) => x.trim()) : []; }
async function more(page, at, label) { await (await choices(page, at)).getByRole('button', { name: label }).click(); }
// What is over for today is folded at the end of the list.
async function over(page) { const b = page.locator('.one .fold1'); await b.waitFor(); if (await b.getAttribute('aria-expanded') === 'false') await b.click(); }

module.exports = { entry, offers, more, unrow, over, visitScreen, windowReady, noteSaved, pressSign, assistant, assistantOpen, micOff, inMenu, claimRow, claimMenu, claimItems, menuItems, unfold };
