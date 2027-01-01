// How answers are laid out (lib/assistant/looks.ts): no word is lost, added or put to another eye, and a value stands large only when it is surely one value. No browser.
import { readFileSync } from "node:fs";
import { blocks, line, big } from "../lib/assistant/looks.ts";
let bad = 0; const is = (got, want, what) => { const a = JSON.stringify(got), b = JSON.stringify(want); if (a !== b) { bad++; console.log(`WRONG ${what}\n  got  ${a}\n  want ${b}`); } };
const said = (b) => b.k === "ul" || b.k === "ol" ? b.items.map((x, i) => (b.k === "ol" ? `${b.from + i} ` : "") + x) : b.k === "table" ? [b.head, ...b.rows].map((r) => r.join(" ")) : b.k === "eyes" ? b.lines.map((e) => `${e.label}: ${e.big}${e.rest}`) : [b.text];
const words = (t) => t.replace(/^\s*(?:[*•]\s|-\s(?!\d+(?:\.\d|[ \t]*(?:D|dB)\b|[ \t]*$))|#+\s|>(?!\s*\d)\s?|-{3,}$|\|[\s:|-]*$)/gm, " ").replace(/^\s*(\d+)[.)]\s/gm, " $1 ").replace(/\*\*|\|/g, " ").split(/\s+/).filter(Boolean).join(" ");

// the forms Claude is asked to use
is(blocks("The pressure is above the target.[[1]]\nRight eye: 26 mmHg on Nov 7, 2026[[1]]\nLeft eye: **15 mmHg**, target 18\n\n> Not signed yet: the visit of Dec 1.\n### Still open\n- **OCT** ordered Nov 7\n- field").map((b) => b.k), ["lead", "eyes", "note", "h", "ul"], "a typical answer");
is(blocks("Right eye: 26 mmHg on Nov 7\nLeft eye: 15")[0].lines.map((e) => [e.eye, e.big, e.rest]), [["od", "26 mmHg", " on Nov 7"], ["os", "15", ""]], "the eyes");
is(blocks("- **Right eye:** 20/40 with correction\n- **Left eye**: HM")[0].lines.map((e) => [e.eye, e.label, e.big, e.rest]), [["od", "Right eye", "20/40", " with correction"], ["os", "Left eye", "", "HM"]], "the eyes as a list");
is(blocks("| Day | Right eye |\n|---|---|\n| Nov 7 | 26 |\n| Aug 1 | 19 |"), [{ k: "table", head: ["Day", "Right eye"], rows: [["Nov 7", "26"], ["Aug 1", "19"]] }], "a table");
is(blocks("2. Call her\n3. Write it down\n7. Something else").map((b) => [b.k, b.from, b.items?.length]), [["ol", 2, 2], ["ol", 7, 1]], "numbers stay the numbers that were written");
is(blocks("She takes **timo")[0].text, "She takes **timo**", "a bold word that is still being written");
is(blocks("<img src=x onerror=alert(1)>")[0].text, "<img src=x onerror=alert(1)>", "nothing is read as a page");
// one value, or none
for (const [t, want] of [["17 on Nov 7", "17"], ["17", "17"], ["17 today, 18 on Nov 7", "17"], ["20/40 with correction", "20/40"], ["545 µm", "545 µm"], ["26 mmHg.", "26 mmHg"], ["10 to 12", ""], ["17, 18 and 26", ""], ["17 or 18", ""], ["2 weeks ago", ""], ["about 17", ""], ["4 injections of aflibercept", ""], ["below 18", ""], ["17?", ""], ["17/18", ""], ["17-19", ""], ["not measured", ""], ["1.5", "1.5"], ["not 17", ""], ["17, not signed", "17"], ["26 on the last visit, target 18", "26"], ["26 mmHg, target 18", "26 mmHg"], ["**26** on Nov 7", "**26**"],
  ["**no 26** on file", ""], ["**not 26**.", ""], ["**was 26**, now 15", ""], ["**10 to 12** on Nov 7", ""], ["**26 or 27**", ""], ["26 (corrected to 16 on Dec 1)", ""], ["26, now 15", ""], ["26 on Nov 7, 2019; 15 today", ""], ["18 (target), 26 today", ""], ["3, all aflibercept", ""], ["26 on Nov 7, corrected later to 16", ""]]) is(big(t), want, `the value in "${t}"`);
// a sign in front of a number is no form, a card belongs to one eye, and a line that is still coming has no value yet
is(blocks("First.\n> 30 mmHg in both eyes").at(-1), { k: "p", text: "> 30 mmHg in both eyes" }, "more than 30"); is(blocks("First.\n- 2.25 right eye").at(-1), { k: "p", text: "- 2.25 right eye" }, "minus 2.25"); is(blocks("First.\n- 6 dB").at(-1).k, "p", "minus 6 dB"); is(blocks("First.\n- 3 injections").at(-1).k, "ul", "three injections");
is(blocks("Right eye: 26, left eye 15")[0].k, "lead", "two eyes in one line are no card"); is("eye" in line("Right eye: 17 today, left eye 15."), false, "ours neither"); is(blocks("Both eyes: 17, right eye 18 before")[0].k, "lead", "nor here");
is(blocks("Right eye: 20/20", true)[0].lines[0].big, "", "20/200 may be coming"); is(blocks("Right eye: 20/20\nLeft", true)[0].lines[0].big, "20/20", "a finished line");
// our own sentences: joined they are the same sentence, and every part carries its own eye
const join1 = (x) => "eye" in x ? `${x.eye.label} ${x.eye.big}${x.eye.rest}` : x.parts.map((p) => p.t).join("");
const OURS = [...readFileSync("../backend/tests/test_short_answer.py", "utf8").matchAll(/"([A-Z][^"\\{}]{12,400})"/g)].flatMap((m) => m[1].split(" // ")).concat("Last signed visit, Nov 7, 2026: right eye vision 20/50, pressure 18; left eye vision 20/20, pressure 15.", "Pressure Nov 7, 2026: right eye 26, 16; left eye 15, 14.", "Said of the right eye: “left eye worse”.", "On the list now: latanoprost 0.005%, both eyes, at bedtime.");
if (OURS.length < 60) { bad++; console.log("WRONG: too few sentences were found"); }
for (const s of OURS) { const x = line(s); is(join1(x), s, "the same words"); for (const p of x.parts ?? []) if (p.eye && !p.t.startsWith({ od: "right eye", os: "left eye", ou: "both eyes" }[p.eye])) { bad++; console.log("WRONG eye", p); } }
is(line("Pressure Nov 7, 2026: right eye 26, 16; left eye 15, 14.").parts.map((p) => [p.t, p.eye ?? ""]), [["Pressure Nov 7, 2026: ", ""], ["right eye 26, 16", "od"], ["; ", ""], ["left eye 15, 14", "os"], [".", ""]], "two eyes in one sentence");
is(line("Said of the right eye: “left eye worse”.").parts.some((p) => p.eye), false, "words in quotes get no colour");
// random answers: every word is still there, in its order, also while the answer is being written
let seed = +(process.env.SEED ?? 7); const rnd = (n) => { seed = (seed * 1103515245 + 12345) % 2147483648; return (seed >>> 12) % n; }, pick = (l) => l[rnd(l.length)];
const W = ["pressure", "17", "20/40", "right eye", "left eye", "**timolol**", "|", "stopped", "Nov 7, 2026", "#3", "-2.00", "> 30", "x", "1.", "and", "“gritty”", "[[1]]", "ruled out"], HEAD = ["", "", "- ", "* ", "1. ", "2. ", "### ", "> ", "| ", "Right eye: ", "Left eye: ", "**Both eyes:** ", "|---|---|", "Right eye "];
for (let n = 0; n < 20000; n++) { const t = Array.from({ length: 1 + rnd(7) }, () => rnd(6) ? pick(HEAD) + Array.from({ length: 1 + rnd(6) }, () => pick(W)).join(" ") : "").join("\n"), got = words(blocks(t).flatMap(said).join("\n").replace(/^/gm, "\u0001 ")).replace(/\u0001 ?/g, ""), want = words(t);
  const plain = (x) => x.replace(/(\d)[.)](?=\s|$)/g, "$1").replace(/\s/g, ""); if (plain(got) !== plain(want)) { bad++; if (bad < 6) console.log(`WRONG words\n${t}\n  got  ${got}\n  want ${want}`); } }
if (bad) { console.log(`FAILED: ${bad}`); process.exit(1); } console.log(`OK: ${OURS.length} sentences of ours, 20,000 random answers`);
