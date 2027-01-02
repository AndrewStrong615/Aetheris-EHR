// The questions before signing stand in one list, and only one of them is open (components/encounter/Note.tsx, useOneOpen). A person who wants to answer another one presses its line first,
// and so does a script: whatever it clicks, fills, chooses or waits to see inside a CLOSED question, that question's line is pressed first, with a real press. Nothing else is helped: a button that is not there, is
// covered or switched off fails as before. Loaded by visit.js; a script that does not use that one loads this itself. What the list promises by itself is checked in doctor_pages_real.js.
const { chromium } = require('playwright');
const SAFETY = ':is([data-kind=alert], [data-kind=allergy], [data-kind=contradiction], [data-kind=laterality]).shut';      // what a warning says must be seen without opening it: a wait for its words never opens it
let press, wait;
// a button that is looked for by its name is not found while its question is closed (Playwright leaves out what nobody can see): here it is
const also = (at) => at.page().locator(String(at._selector).replace(/internal:role=(\w+)/g, 'internal:role=$1[include-hidden=true]'));
async function unfoldQuestion(at, { timeout } = {}) {
  at = also(at); await wait.call(at, { state: 'attached', timeout }).catch(() => {});      // not there at all: the press itself says so
  if (await at.count().catch(() => 2) !== 1) return;
  const card = at.locator('xpath=ancestor::*[contains(concat(" ", @class, " "), " rv ") and contains(concat(" ", @class, " "), " shut ")][1]');
  if (!await card.count() || !await at.evaluate((e) => !e.matches('.rvline')).catch(() => false)) return;
  await press.call(card.locator('.rvline'), { timeout: timeout ?? 5000 }).catch(() => {});      // it may have come up by itself just now
  await at.page().mouse.move(2, 2).catch(() => {});      // the pointer stood on the line that is now an answer: under the mouse that one looks different
  await at.page().waitForTimeout(450);      // for 0.4 s a question that has just opened takes no press, so that a finger on its way does not hit it
}
function teach(locator, page) {
  if (press) return;      // two browsers started at once
  press = locator.click; wait = locator.waitFor;
  // waiting for words that stand inside a question: they can be read once it is open
  locator.waitFor = async function (o = {}) { if (!o.state || o.state === 'visible') { await wait.call(also(this), { ...o, state: 'attached' }).catch(() => {}); if (!await this.isVisible().catch(() => true) && !await also(this).evaluate((e) => !!e.closest(SAFETY) && !e.closest('.acts'), null, { timeout: 500 }).catch(() => false)) await unfoldQuestion(this, { timeout: 1000 }); } return wait.call(this, o); };
  const options = (a) => (a.at(-1) && typeof a.at(-1) === 'object' ? a.at(-1) : {});
  for (const does of ['click', 'fill', 'check', 'selectOption', 'focus', 'press', 'pressSequentially']) {
    const was = locator[does]; locator[does] = async function (...a) { await unfoldQuestion(this, options(a)); return was.apply(this, a); };
    if (page[does]) { const at = page[does]; page[does] = async function (selector, ...a) { await unfoldQuestion(this.locator(selector).first(), options(a)); return at.call(this, selector, ...a); }; }
  }
}
// the two kinds of object are only to be had from a page: the first browser of a script opens one for a moment
const launch = chromium.launch.bind(chromium);
chromium.launch = async (...a) => { const b = await launch(...a); if (!press) { const p = await b.newPage(); teach(Object.getPrototypeOf(p.locator('body')), Object.getPrototypeOf(p)); await p.close(); } return b; };
/** For a check that reads a whole question: opens it, if it is one of the closed ones. */
async function openQuestion(card) { const line = card.locator('.rvline'); if (await line.count()) await unfoldQuestion(card.locator('.acts').first()); }
module.exports = { unfoldQuestion, openQuestion };
