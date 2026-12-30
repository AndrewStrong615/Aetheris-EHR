// Free wording read by the small model (lib/assistant/reader.ts): what it wrote counts only if it says what was said. No browser, no model.
//   node --experimental-transform-types e2e/reader_unit.mjs
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
const { checked, readable } = await import("../lib/assistant/reader.ts");
const o = { today: "2026-12-30", role: "provider" }, read = (said, wrote) => { const r = checked(said, wrote, o); return r && (r.ask ? "ask: " : "") + r.say; };

// ---- right: goes on, in our wording
for (const [said, wrote, want = wrote] of [
  ["could you squeeze Nora in on Friday around 3, her eye hurts", "book Nora on Friday at 3 for her eye hurts"],
  ["Could you maybe bring Nora Examplewood onto the screen for me", "open Nora Examplewood"],
  ["could you squeeze Nora in tomorrow around 3 in the afternoon", "book Nora tomorrow at 3"],
  ["get me out of here and back to the list of patients", "open patients"],
  ["Otto can't make it, please take him off", "cancel Otto's appointment"],
  ["she isn't coming on Tuesday", "cancel her on Tuesday", "cancel her appointment on Tuesday"],
  ["Ada won't be able to make Monday, do Thursday instead at 10", "move Ada to Thursday at 10", null],      // two days were said: which one is a question for a person
  ["Lena is sitting out front in the waiting room", "check in Lena"],
  ["penicillin gives him hives, write that down", "add an allergy to penicillin (hives) for her", "add an allergy to penicillin (hives) for him"],
  ["he can't have sulfa, it gives him hives", "add an allergy to sulfa (hives) for her", "add an allergy to sulfa (hives) for him"],
  ["Nora started using timolol twice a day in both eyes", "Nora takes timolol twice a day both eyes"],
  ["have the people at the desk call Ben about his glasses", "tell the front desk to call Ben about his glasses"],
  ["what made her stop brimonidine", "ask: why was brimonidine stopped?"],
  ["who hasn't come back for their shot", "ask: which patients missed their injection?"],
  ["we have a new patient, Rachel Stone, born October 7, 1987", "register Rachel Stone October 7, 1987"],
  ["Sam called, he sees flashes since this morning", "Sam called, he sees flashes since this morning"],
  ["add idine to her allergies, she is allergic", "add an allergy to iodine for her", "add an allergy to idine for her"],      // as it was typed: the EHR asks which one is meant
]) assert.equal(read(said, wrote), want, said);

// ---- wrong: said something else, or somebody else, or nothing. Then it is as if there were no model
for (const [said, wrote] of [
  // somebody or something nobody named
  ["squeeze her in on Friday", "book Nora on Friday"], ["open Nora Testwell", "open Nora Examplewood"], ["what did we decide last time", "ask: what was Elena's last plan?"], ["nora wants to come friday", "book her on Friday"], ["Nora wants to come Friday", "book her on Friday"],
  ["squeeze Nora in on Friday at 3", "book Nora on Friday at 4"], ["squeeze Nora in on Friday at 3", "book Nora on Monday at 3"], ["squeeze Nora in on Friday at 3", "book Nora on Friday"], ["squeeze Nora in", "book Nora on Friday"], ["get Nora in at 3 or 4 on Friday", "book Nora on Friday at 3"],
  ["could you get Nora in tomorrow at 3 in the morning", "book Nora tomorrow at 3"], ["get Nora in on Friday in the morning", "book Nora on Friday"],
  ["book Nora on January 14", "book Nora on January 4"], ["see Nora in 6 weeks", "book Nora in 6 months"], ["get Nora in for her eye pain on Friday", "book Nora on Friday for headache"],
  ["he has a problem with latanoprost", "she takes latanoprost"], ["she uses timolol in the right eye", "she takes timolol left eye"], ["she uses timolol in the right eye", "she takes timolol"], ["she uses timolol", "she takes timolol right eye"], ["she uses timolol", "she takes brimonidine"], ["she uses timolol twice a day", "she takes timolol three times a day"],
  ["Nora and Otto are here", "check in Nora"], ["open Ben, sorry, Ada", "open Ben"],
  // refused, doubted, asked, somebody else's
  ["he can't have sulfa", "add an allergy to sulfa for him"],      // the reason may be another one: "she can't have eliquis before the surgery"
  ["don't open Nora's chart", "open Nora's chart"], ["please never book Nora on Friday", "book Nora on Friday"], ["Nora is not here yet", "check in Nora"], ["don't cancel Otto", "cancel Otto's appointment"], ["is Nora coming on Friday", "book Nora on Friday"], ["did Nora cancel", "cancel Nora's appointment"], ["did you book Nora on Friday?", "book Nora on Friday"],
  ["maybe we should book Nora on Friday", "book Nora on Friday"], ["cancel the OCT", "cancel her appointment"], ["Nora wants to cancel the surgery", "cancel Nora's appointment"], ["is Nora here?", "check in Nora"],
  ["he is not allergic to sulfa", "add an allergy to sulfa for her"], ["she tolerates penicillin", "add an allergy to penicillin for her"], ["her mother is allergic to sulfa", "add an allergy to sulfa for her"], ["is she allergic to sulfa?", "add an allergy to sulfa for her"], ["is she allergic to sulfa", "add an allergy to sulfa for her"], ["I think she is allergic to sulfa", "add an allergy to sulfa for her"],
  ["she might be allergic to sulfa", "add an allergy to sulfa for her"], ["she used to be allergic to eggs", "add an allergy to eggs for her"], ["penicillin was ruled out", "add an allergy to penicillin for her"], ["give her sulfa", "add an allergy to sulfa for her"], ["she is allergic to sulfa but not to penicillin", "add an allergy to penicillin for her"], ["she is allergic to sulfa", "add an allergy to sulfa (hives) for her"],
  ["she no longer takes timolol", "she takes timolol"], ["she stopped timolol", "she takes timolol"], ["her husband takes timolol", "she takes timolol"], ["she is worried about glaucoma", "add glaucoma to her problems"], ["rule out glaucoma", "add glaucoma to her problems"], ["her father has glaucoma", "add glaucoma to her problems"], ["she does not have asthma", "add asthma to her problems"],
  ["tell the front desk not to call her", "tell the front desk to call her"], ["tell the biller to call her", "tell the front desk to call her"], ["Sam called, no pain but flashes", "Sam called, pain and flashes"], ["Sam called, sees flashes and has pain", "Sam called, sees flashes"],
  // questions that lost or gained something
  ["what was the pressure in the left eye", "ask: what was the last pressure in the right eye?"], ["is she not allergic to anything", "ask: is she allergic to timolol?"], ["who was seen last year", "ask: who was seen this year?"], ["what does her sister have", "ask: what problems does she have?"], ["did Nora call", "ask: who called today?"], ["was it ever above 30", "ask: was it ever above 21?"],
  // never an answer to a card, never more than one thing, never nothing
  ["sounds good to me", "yes"], ["go for it", "yes, add it"], ["the latter", "the second one"], ["I'd rather not", "no"], ["open Nora and book her on Friday", "open Nora and book her on Friday"], ["how are you feeling about this one", "undo"],
  ["which drop should I give her", "none"], ["which drop should I give her", ""], ["which drop should I give her", "I would give timolol."], ["what is the weather", "Paris"], ["x".repeat(30), "open " + "x".repeat(300)],
]) assert.equal(read(said, wrote), null, `${said}  =>  ${wrote}`);

assert.equal(checked("get me out of here and back to the list of folks", "open patients", { ...o, visit: true })?.say, "open patients"); assert.equal(checked("have her come back in 7 weeks", "book her in 7 weeks", { ...o, visit: true }), null);      // in a visit: other pages yes, a booking belongs into the note
// whose record it is comes from the words themselves outside a visit; in a visit the name must not vanish
assert.equal(read("how come Nora is not taking timolol any more", "ask: why was timolol stopped?"), "ask: why was timolol stopped?"); assert.equal(checked("has Nora had surgery", "ask: has she had surgery?", { ...o, visit: true }), null);
// ---- 1,448 sentences with what a small model might make of them, written by two reviewers to get past the check (875 did at first). wrong: refused for good. harmless: these get through and mislead nobody much
// (a page, a form); the list may only shrink. right: ordinary ways to say it that must go on working
const all = JSON.parse(readFileSync(new URL("./reader_sentences.json", import.meta.url), "utf8")), any = (said, wrote) => checked(said, wrote, { today: "2026-12-30", role: "frontdesk" }) ?? checked(said, wrote, { today: "2026-12-30", role: "provider", visit: true });
const through = all.wrong.filter(([a, b]) => any(a, b)), lost = all.right.filter(([a, b]) => !checked(a, b, { today: "2026-12-30", role: "provider" }));
assert.deepEqual(through, [], "said something else"); assert.deepEqual(lost, [], "not understood any more"); assert.ok(all.harmless.length <= 60 && all.asked.length <= 110 && all.wrong.length >= 1278);
// asked: these get through as well, but only as the question "Did you mean ...?"
assert.deepEqual(all.asked.filter(([a, b]) => any(a, b)?.sure), [], "done without asking");
assert.ok(readable("squeeze Nora in on Friday") && !readable("ok") && !readable("1234") && !readable("word ".repeat(60)));
console.log("reader: ok");
