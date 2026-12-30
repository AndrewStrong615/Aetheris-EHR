// The conversation with the assistant, its rules without a browser: lib/assistant/talk.ts (answers, small words, places) and live.ts (what the demo's Claude may ask for).
// Run: node --experimental-transform-types e2e/talk_unit.mjs
import { HOWS, narrow, nearly, PARTS, reword, talk, VISIT_PARTS } from "../lib/assistant/talk.ts";
// Both builds, whatever this machine has set: the real EHR first (with the assistant built in), then the demo.
process.env.NEXT_PUBLIC_ASSISTANT = "1"; process.env.NEXT_PUBLIC_DEMO = "0"; const real = await import("../lib/assistant/live.ts?real");
process.env.NEXT_PUBLIC_DEMO = "1"; const { check, compact, costOf, isKey, LIVE, MODELS, toCmd, TOOLS, whyNot } = await import("../lib/assistant/live.ts");      // the form of a key is known to the demo only
let n = 0; const bad = [], eq = (got, want, what) => { n++; const a = JSON.stringify(got), b = JSON.stringify(want); if (a !== b) bad.push(`${what}: ${a}, not ${b}`); };
const today = "2026-12-30", say = (w, visit = false) => talk(w, { today, visit });

// ---- an answer. "yes" alone carries no verb, so it never stores; a verb must be the card's own
for (const w of ["yes", "Yes.", "yep", "ok", "okay, sure", "that's right", "yes please", "that one"]) eq(say(w), { do: "yes" }, w);
for (const [w, v] of [["yes, add it", "add"], ["add it", "add"], ["ok, send it", "send"], ["yes, do it", "it"], ["go ahead", "it"], ["yes, cancel it", "cancel"], ["check her in", "check"], ["please open it", "open"]]) eq(say(w), { do: "yes", verb: v }, w);
for (const w of ["no", "never mind", "don't add it", "not that one", "cancel", "cancel it", "that's wrong", "leave it"]) eq(say(w), { do: "no" }, w);
for (const [w, k] of [["the second one", 2], ["first", 1], ["the last one", -1], ["yes, the third", 3], ["number two", 2]]) eq(say(w), { do: "nth", n: k }, w);
for (const [w, eye] of [["the right eye", "OD"], ["left eye", "OS"], ["both eyes", "OU"], ["no, the left eye", "OS"]]) eq(say(w), { do: "eye", eye }, w);
for (const [w, x] of [["no, Friday", { day: "2027-01-01" }], ["make it 4 pm", { time: "16:00" }], ["actually tomorrow at 9", { day: "2026-12-31", time: "09:00" }]]) eq(say(w), { do: "when", ...x }, w);
eq(say("an hour later"), { do: "shift", minutes: 60 }, "an hour later"); eq(say("two days earlier"), { do: "shift", days: -2 }, "two days earlier");
for (const w of ["undo that", "take it back", "that was a mistake"]) eq(say(w), { do: "undo" }, w); for (const w of ["go back", "back to where I was"]) eq(say(w), { do: "back" }, w);
eq(say("and Otto Beispiel?")?.do, "other", "and Otto?"); eq(say("thanks")?.do, "say", "thanks"); eq(say("hello")?.do, "say", "hello");
// ---- never a small word: these carry something, and it must not be swallowed
for (const w of ["yes, she has asthma", "no known allergies", "no edema", "ok, add timolol", "yes, the left eye hurts", "back pain", "right eye is red", "undo the last claim of Otto", "stop timolol", "cancel the OCT", "good vision both eyes", "clear cornea", "no, add latex", "fine drusen", "left eye 20/40", "last pressure", "thanks to timolol the pressure is down", "send Nora's record to Dr. Kim"])
  if (["yes", "no", "undo", "back", "clear", "say", "eye", "nth"].includes(say(w)?.do)) bad.push(`“${w}” was taken for a small word: ${JSON.stringify(say(w))}`); else n++;
// ---- places: every part answers to its own name, on the page or in the visit it belongs to, and to nothing else's
for (const [all, visit] of [[PARTS, false], [VISIT_PARTS, true]]) for (const p of all) { const name = p.label.toLowerCase().replace(/’/g, "'").replace("your clinic", "clinic details").replace("change your password", "password").replace("add a person", "new staff member").replace("who opened this chart", "access log").replace("visit and procedures", "procedures").replace("still open", "open items").replace("patients' calls", "patient calls"); eq(say(`go to ${name}`, visit)?.part?.key, p.key, `go to ${name}${visit ? " (visit)" : ""}`); }
eq(say("go to Nora's insurance")?.who, "Nora", "whose insurance"); eq(say("show the treatments", true), null, "a question about the record in a visit");
for (const w of ["how do I book an appointment", "how can I add an allergy", "how do I sign the note", "how do I check in a patient", "where do I change my password", "how do I turn you off"]) if (!say(w)?.how && say(w)?.do !== "part") bad.push(`no answer: ${w}`); else n++;
for (const h of HOWS) if (h.example && talk(h.example, { today })?.do === "how") bad.push(`the example of "${h.key}" explains instead of doing it`); else n++;
eq(say("how do I fly a plane"), { do: "how", how: null }, "a how nobody knows");
// ---- everyday ways to ask for what is a command
for (const [w, x] of [["Nora needs an appointment next Tuesday at 10", "book Nora next Tuesday at 10"], ["Nora can't make it tomorrow", "move Nora's appointment"], ["Nora wants to cancel her appointment", "cancel Nora's appointment"], ["Nora is in the waiting room", "check in Nora"], ["take me to Nora's chart", "open Nora's chart"], ["let me see the claims", "open the claims"]]) eq(reword(w, today)?.replace(/\s+/g, " "), x, w);
eq(nearly("scedule", ["Schedule", "Tasks"]), "Schedule", "a slip"); eq(nearly("Tashi", ["Schedule", "Tasks"]) === "Schedule", false, "a name is no slip of Schedule"); eq(nearly("nora", ["Schedule"]), null, "nora");
const rows = [{ first_name: "Marta", last_name: "Muster", dob: "1960-01-02", phone: "214-555-0110" }, { first_name: "Marta", last_name: "Muster", dob: "1988-11-30", phone: "214-555-0199" }];
eq(narrow(rows, "the one born 1988")?.length, 1, "born 1988"); eq(narrow(rows, "1/2/1960")?.[0].dob, "1960-01-02", "a birthday"); eq(narrow(rows, "Otto"), null, "somebody else"); eq(narrow(rows, "Marta")?.length, 2, "both");

// ---- the demo's Claude: off here (no demo build), nothing it asks for is taken unchecked, and nothing it can ask for stores, signs or sends
eq(real.LIVE, false, "live in the real EHR"); eq(real.isKey("sk-ant-" + "a".repeat(40)), false, "a key in the real EHR");
eq(LIVE, true, "live in the demo"); eq(isKey("sk-ant-" + "a".repeat(40)), true, "a key in the demo");
for (const [name, i] of [["prepare", { action: "sign", patient_id: "p1" }], ["prepare", { action: "add_allergy", patient_id: "p1" }], ["prepare", { action: "add_allergy", what: "latex" }], ["prepare", { action: "book", patient_id: "p1", day: "2026-02-30" }], ["prepare", { action: "book", patient_id: "p1", time: "9" }], ["prepare", { action: "add_medicine", patient_id: "p1", what: "timolol", eye: "right" }], ["prepare", { action: "task", to: "nobody", text: "x" }], ["prepare", {}],
  ["open_page", { page: "/etc" }], ["open_page", { page: "constructor" }], ["open_patient", { patient_id: "p1", place: "x" }], ["go_to_part", { part: "x" }], ["read_list", { list: "users" }], ["find_patient", {}], ["find_patient", { query: 5 }], ["delete_chart", { patient_id: "p1" }], ["tell_visit", { words: " " }]]) { n++; if (!check(name, i)) bad.push(`taken unchecked: ${name} ${JSON.stringify(i)}`); }
for (const a of TOOLS.find((t) => t.name === "prepare").input_schema.properties.action.enum) { const i = { action: a, patient_id: "p1", what: "latex", text: "call her", to: "frontdesk", day: "2026-12-31", time: "09:00", eye: "OD" }; eq(check("prepare", i), "", a); n++; if (!toCmd("prepare", i)) bad.push(`no command for ${a}`); }
n++; if (TOOLS.some((t) => /sign|send|store|delete|bill/.test(t.name))) bad.push("a tool that acts by itself");
eq(toCmd("open_page", { page: "schedule", day: "2026-12-31" }), { do: "page", path: "/schedule", go: true, day: "2026-12-31" }, "a day of the schedule");
for (const [k, y] of [["sk-ant-" + "a".repeat(40), true], [" sk-ant-" + "a".repeat(40) + " ", true], ["hunter2", false], ["sk-ant-", false], ["sk-" + "a".repeat(40), false], ["sk-ant-" + "a".repeat(40) + "\nx", false]]) eq(isKey(k), y, "key");
eq(costOf(MODELS[0].id, { input_tokens: 1e6, output_tokens: 1e6, cache_read_input_tokens: 0, cache_creation_input_tokens: null }), 24, "cost"); eq(costOf("claude-haiku-5-5", { input_tokens: 5e4, output_tokens: 0 }).toFixed(4), "0.0050", "short"); eq(costOf("claude-haiku-5-5", { input_tokens: 2e5, output_tokens: 0 }).toFixed(4), "0.1000", "long");
eq(compact({ patient_id: "p1", visit_id: "x", a: null, b: "", c: [], d: { e: 0, f: false } }), '{"patient_id":"p1","d":{"e":0,"f":false}}', "empty fields go, 0 and false stay"); eq(/Nothing is on file/.test(compact({})), true, "nothing"); eq(/CUT HERE/.test(compact({ a: Array(50).fill("x".repeat(50)) }, 500)), true, "a cut is said");
for (const x of [{ status: 401 }, { status: 403 }, { status: 429 }, { status: 529 }, { status: 400, message: "credit balance too low" }, { status: 413 }, {}]) { n++; if (/sk-ant|undefined/.test(whyNot(x)) || whyNot(x).length < 20) bad.push("no reason"); }
// ---- what a reviewer broke: praise is no yes, a thing is no patient, a question is no order
for (const w of ["great", "good", "fine", "perfect", "ok great", "sounds good", "that's good"]) eq(say(w), { do: "yes", weak: true }, w); eq(say("yes, great"), { do: "yes" }, "yes, great"); eq(say("great, add it"), { do: "yes", verb: "add" }, "great, add it");
for (const w of ["What about timolol?", "i mean latanoprost", "for Medicare", "for free", "for now", "how about surgery?", "where is the doctor", "where is the technician", "open doctor", "can you think of a reason her pressure is up", "do you think she has glaucoma?", "can you understand why her vision is worse"]) eq(say(w), null, w);
for (const w of ["for Otto", "and Otto?", "what about Otto?"]) eq(say(w), { do: "other", who: "Otto" }, w); eq(say("can you understand me?")?.do, "say", "understand me"); for (const w of ["add a doctor", "new user", "go to new user"]) if (w !== "new user") eq(say(w)?.part?.key, "newstaff", w);
for (const w of ["Should Otto come back in 2 weeks?", "Will Nora come tomorrow?", "Dr. Kim is waiting", "The nurse can't come Friday", "Her daughter is waiting"]) eq(reword(w.replace(/[?]$/, ""), today), null, w); eq(reword("Can Otto come tomorrow", today), "book Otto tomorrow", "can Otto come");
if (bad.length) { console.log(bad.join("\n")); console.log(`${bad.length} of ${n} failed`); process.exit(1); } console.log(`all ${n} passed`);
