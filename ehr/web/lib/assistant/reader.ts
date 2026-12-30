// Free wording -> our own wording. A small AI model of our own (reader/README.md) reads what the assistant's rules did not understand and says the same thing in a sentence they do know:
// "could you squeeze Nora in on Friday around 3, her eye hurts" -> "book Nora on Friday at 3 for her eye hurts". It runs on this device (the public demo) or on a server of the clinic (lib/assistant/useReader.ts),
// never at an AI company. It is a translator and nothing else: it answers no question, says no "yes", stores nothing. What it wrote goes through the same rules, cards and presses as typed words (commands.ts, talk.ts).
// A model can write down things nobody said. So this file, which is pure (e2e/reader_unit.mjs), compares its sentence with the words word by word, and when in doubt there is no sentence:
//  - every name, number, day, time, eye, medicine and complaint in it was said; a name, a day, an eye or a number that WAS said is in it;
//  - "not", "if", "maybe", somebody's mother: no command. An allergy needs a word that means one;
//  - the sentence is one our rules understand. The page shows it ("Understood as: ...") beside what came of it.
import { clinicAsk } from "./clinic.ts";
import { DRUGS, edits } from "../speech/names.ts";
import { command, eyeIn, namesIn, plainWords, when, type Cmd } from "./commands.ts";
import { talk, type Talk } from "./talk.ts";

/** say: our own sentence. ask: it is a question for the record or the clinic's lists, else something to do. */
export type Reading = { say: string; ask: boolean };
type On = { today: string; visit?: boolean; role?: Parameters<typeof talk>[1]["role"] };

const NUM: Record<string, string> = { two: "2", three: "3", four: "4", five: "5", six: "6", seven: "7", eight: "8", nine: "9", ten: "10", eleven: "11", twelve: "12", couple: "2", noon: "12", tmrw: "tomorrow", tmr: "tomorrow", appt: "appointment", pt: "patient", meds: "medicines" };
const toks = (s: string) => (s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/[\u2018\u2019]/g, "'").replace(/(\d)(?:st|nd|rd|th)\b/g, "$1").replace(/(\d)\s*([ap])\.?m\.?(?![a-z])/g, "$1 $2m").replace(/:00\b/g, "").match(/[\p{L}\d]+(?:['-][\p{L}\d]+)*/gu) ?? []).map((w) => NUM[w] ?? w);
const bare = (w: string) => w.replace(/'s?$/, "").replace(/[-']/g, "");
/** The word was said: as it stands, or in another form ("headaches", "itching" / "itchy"). A number, a name or a short word only as it stands. */
const same = (a: string, b: string) => { const x = bare(a), y = bare(b); if (x === y || x + "s" === y || y + "s" === x) return true; if (/\d/.test(x + y) || x.length < 5 || y.length < 5) return false; let n = 0; while (n < x.length && x[n] === y[n]) n++; return n >= 4 && n >= Math.min(x.length, y.length) - 2 && Math.max(x.length, y.length) - n <= 4; };
const strict = (a: string, b: string) => { const x = bare(a), y = bare(b); return x === y || x + "s" === y; };      // "noras chart"
const SMALL = new Set("a an the and or of at on in to for with from by about is are was be has have her his she he him they them their it its this that patient patient's patients please".split(" "));
/** Said to the assistant, or only a way to begin: such a word at the front is nobody's name. */
const OPENERS = new Set("fetch pop graph swap clear flip jump skip load reverse wrong pass somebody dont give keep get next time flipping ready sign pencil scroll quickly quick mark remove write jump include right alright fine scratch any some find help need want note record enter remind have has had had's which whose there theres there's that thats this take put set fit squeeze reserve schedule scheduling reschedule postpone push shift change changing switch keep leave show go going back drop strike delete continue search run lovely create start working problems ask asking message notify inform report log document read look looking where wheres where's what whats what's who whos who's how hows why when whens did does do is are was were been compare pictures jumping id im ill i've ive we we're we've you our us me my mine she's shes he's hes she he her him his they alternatively actually also then now next new one another brand first last after before if while since because got getting move moving book booking bill".split(" "));
const NOT = /\b(?:not|no|never|without|neither|nor|none|nobody|nothing|cannot|stop|don't|doesn't|didn't|isn't|aren't|wasn't|weren't|won't|wouldn't|shouldn't|can't|couldn't|hasn't|haven't|hadn't|\w+n't|dont|doesnt|didnt|isnt|wasnt|wont|cant|hasnt|havent|un(?:signed|read|booked|paid|answered|finished|tested|seen)|declin\w+|refus\w+|den(?:y|ies|ied)|instead of|rather than)\b/i;
const DOUBT = /\b(?:if|unless|whether|maybe|perhaps|might|possibly|probably|not sure|unsure|i think|i guess|wonder\w*|would have|should have been|was going to|suspect\w*|(?:was|were) supposed|rule[ds]? out|question of)\b/i;
const OVER = /\b(?:used to|no longer|any ?more|stopped|quit|outgrew|outgrown|discontinued|ran out|as a (?:child|kid)|years? ago|in the past|previously|formerly|resolved|cured|tolerat\w+|fine with|okay with|ok with|does well|handles)\b/i;
const KIN = /\b(?:(?:step|grand)?(?:mother|father|mom|dad|son|daughter|parents?)|wife|husband|spouse|partner|brother|sister|sibling|twin|aunt|uncle|cousin|nephew|niece|family|friend|neighbou?r|relatives?)(?:'s)?\b(?! (?:doctor|physician|practi|dr\b))/i;
const MAY_NOT = /\b(?:can't|cannot|cant|can not|must not|must never|mustn't|should not|should never|shouldn't) (?:have|take|tolerate|do|use|get|be given)\b|\b(?:don't|dont|do not|never) give (?=.*\bgets\b)/gi;
const ALLERGY = /\ballerg|\breact(?:s|ed|ion|ions|ing)?\b|\bhives\b|\brash\b|\banaphyla|\bswell|\bswoll|\bbreaks? out\b|\bbroke out\b|\b(?:comes?|came) out in\b|\bintoleran/i, GAVE = /\b(?:gives?|gave|gets?|got|caus\w+|makes?|made)\b/i;
/** A disease, a treatment or a part of the eye that was asked about must be asked about. */
const THING = /^(?:laser\w*|inject\w*|surger\w*|glass\w*|diabet\w*|glaucom\w*|catarac\w*|macul\w*|retin\w*|corne\w*|optic|nerve|stroke|cancer|kidney\w*|heart|lungs?|asthma|pregnan\w*|insur\w*|allerg\w*|pressure\w*|vision)$/;
const TAKES = /\b(?:tak(?:es?|ing)|us(?:es?|ing)|on|start(?:ed|s)|list|medicines?|medications?|meds?|drops?|puts? in)\b/i;
const CANCEL = /\bcancel|\bcall(?:ed)? off\b|\b(?:can't|cannot|cant|won't|wont|not|isn't|isnt) (?:make|be able|come|coming|be coming|be here|be in)\b|\b(?:doesn't|doesnt|does not) (?:want|need) .*\b(?:appointment|visit|booking)\b|\bappointment is off\b|\bscra(?:p|tch)\b|\bdrop\b|\btake .+ (?:off|out)\b|\bremove\b|\bdelete\b|\bget rid\b|\b(?:back(?:ed|s)?|drop(?:ped|s)?) out\b|\bis out (?:on|for|today|tomorrow|this|next)\b|\bclear .+ (?:appointment|booking|slot)\b/i;
const OTHER_THING = /\b(?:order|orders|referral|prescription|refill|letter|task|surgery|test|oct|scan|visual field|claim|payment|drops?)\b/i;
const HERE = /\b(?:here|arriv\w*|in the (?:waiting|lobby|front|reception|office|building)|waiting|check\w*|show\w* up|came in|come in|just (?:came|got|walked)|walked in|at the (?:desk|front|window)|turned up|made it|signed in|in front of me)\b|\bsign .+ in\b/i;
const EYES = { OD: /\b(?:right|od)\b/i, OS: /\b(?:left|os)\b/i, OU: /\b(?:both|ou|each eye|bilateral)\b/i };
const eyesOf = (s: string) => { const t = s.replace(/\b(?:right (?:now|away|after|before|here)|(?:wasn't|isn't|not|that's|quite|what's|is that) right|all right|left (?:the|off|a|over|for|to|today)|(?:is|are|who's|whos|has|have|patients?|many|much|what's|still) left|both (?:of|patients))\b/gi, " "); return (["OD", "OS", "OU"] as const).filter((e) => EYES[e].test(t)).join(); };
const DAYS = /^(?:today|yesterday|tomorrow|tonight|monday|tuesday|wednesday|thursday|friday|saturday|sunday|january|february|march|april|may|june|july|august|september|october|november|december|week|month|year|morning|afternoon)s?$/;
const drugs = (s: string) => toks(s).filter((w) => [...DRUGS].some((d) => d.toLowerCase() === bare(w))).map(bare);

/** Words of the questions the EHR knows (ask.ts, clinic.ts, app/kinds.py, who.py ...). Any other word in a question has to have been said. */
const ASKED = new Set((`what what's which who who's whose when where why how many much long often old do does did is are was were has have had can could show me list find any anything there been be being
 today urgent dilate catch last latest newest first next highest lowest before after since over time history trend change changed changes new visit visits seen see come came coming back due today's day days now still open left left-over waiting wait dilated
 pressure pressures iop vision acuity target goal exam exams note notes plan assessment diagnosis diagnoses problem problems medicine medicines medication medications drops drop taking take takes on list allergy allergies allergic
 injection injections laser lasers surgery surgeries operation operations treatment treatments scan scans oct photo photos visual field fields test tests result results report reports order orders ordered referral referrals letter letters
 call calls called phone appointment appointments booked book booking return follow-up follow up missed schedule scheduled free time times opening openings slot patients patient tasks task open unsigned signed unread read overdue late sent back
 interpreter need needs language insurance insured primary care doctor doctors saw age glasses prescription prescribe refill refills refilled lens implant optic nerve cup angle angles thickness cornea corneal macula retina pupils
 i me my we you us our am with had compare compared fundus failed tried work worked tasks born old mean means used took given give anyone everyone any anything patient's visit's
 above below target untested tested eye eyes right left both far apart catch up story summary summarize clinic everyone everybody not no yet ever get getting got better worse stop stopped start started why`).split(/\s+/));

/** What the model wrote, if it says what was said. Null: nothing usable, and the page does what it did without a model. */
export function checked(said: string, wrote: string, o: On): Reading | null {
  let line = wrote.split("\n")[0].replace(/[\u2018\u2019]/g, "'").replace(/^\s*["']|["']\s*$/g, "").replace(/\s+/g, " ").trim();
  line = line.replace(/^(open|find) (her|him)$/i, "open $2 chart").replace(/^open him chart$/i, "open his chart").replace(/^cancel (?:her|him) (?=(?:on|in|for|today|tomorrow|next|this)\b)/i, "cancel her appointment ").replace(/\bher's\b/g, "her");
  if (!line || line.length > 200 || /^none\b/i.test(line)) return null;
  const words = plainWords(said.replace(/\b(?:around|about) (?=\d{1,2}(?::\d\d)? (?:in the (?:morning|afternoon)|[ap]m)\b)/gi, "at ").replace(/\b((?:can|could|would|will) you) (?:maybe|perhaps|possibly)\b/i, "$1")).replace(/[\u2018\u2019]/g, "'").replace(/[\s,]*\b(?:if (?:you (?:can|could|would|don't mind)|possible|that's (?:ok|okay|possible|alright))|when you get a chance|real quick)\b/gi, ""), ask = /^ask:\s*/i.test(line); if (ask) line = line.replace(/^ask:\s*/i, "");
  const had = toks(words), was = (w: string) => had.some((x) => same(x, w));
  // a word somebody misspelled ("idine") was written correctly: it goes on as it was typed, because which medicine or person was meant is asked where the names are known (backend/app/spelling.py, the patient search)
  for (const w of toks(line)) if (bare(w).length > 3 && !SMALL.has(w) && !ordinaryWord(w) && !had.some((x) => same(x, w))) { const near = had.filter((x) => !SMALL.has(x) && !/\d/.test(x) && x[0] === w[0] && edits(bare(x), bare(w)) <= (bare(w).length > 6 ? 2 : 1)); if (near.length === 1) line = line.replace(new RegExp(`(?<![\\p{L}])${bare(w)}(?![\\p{L}])`, "iu"), bare(near[0])); }
  const has = toks(line);
  // whose: a name that was said and is not in it would be answered from somebody else's record; one that nobody said is worse
  const names = namesIn(words, true).filter((n) => !/^(?:today|front desk)$/i.test(n)), told = toks(line).filter((w) => !SMALL.has(w));
  const lost = names.filter((n) => !KIN.test(n) && !drugs(n).length && toks(n).some((w) => !ordinaryWord(w) && !told.some((x) => strict(x, w) || strict(w, x)))); if (lost.length && (!ask || o.visit || clinicAsk(line, true))) return null;      // a question outside a visit is asked of whoever was named in the words themselves (AssistantBar.tsx), so the name need not stand in the line
  if (eyesOf(line) !== eyesOf(words)) return null;
  const num = (x: string[]) => [...new Set(x.filter((w) => /^\d/.test(w) && w !== "1"))].sort().join(), got = num(has); if (got !== num(had) && !(has.every((w) => !/^\d/.test(w) || had.includes(w)) && !ask && /^(?:open|go to|what is)\b/i.test(line))) return null;
  if (drugs(line).some((d) => !had.some((w) => strict(w, d))) || drugs(words).some((d) => !has.some((w) => strict(w, d)))) return null;
  const pron = /\b(?:he|him|his)\b/i.test(words) && !/\b(?:she|her|hers)\b/i.test(words); if (pron) line = line.replace(/\bher (?=(?:to|with|on|in|at|for|as|today|tomorrow|next|this|of|about)\b)|\bher$/gi, (x) => "him" + (x.endsWith(" ") ? " " : "")).replace(/\bshe\b/gi, "he").replace(/\bher\b/gi, "his");

  if (ask) {
    // "who hasn't come back" / "who missed": the no is in another word
    if ((NOT.test(words) && !NOT.test(line) && !/\b(?:missed|failed|unsigned|unread|overdue|open|left|waiting|urgent|call|called|come in|declined|stopped|need|target|can i dilate|allergic)\b/i.test(line)) || (NOT.test(line) && !NOT.test(words) && !/\b(?:everything|all|yet|any|still|left|open|finished|waiting|need|pending|to (?:read|sign|do|answer|call))\b/i.test(words)) || KIN.test(words) !== KIN.test(line)) return null;
    if (has.some((w) => !ASKED.has(bare(w)) && !ASKED.has(w) && !SMALL.has(w) && !was(w))) return null;
    if (had.some((w) => DAYS.test(w) && !has.some((x) => same(x, w)) && !(w === "today" && !/\blast\b/i.test(line)) && !/\bborn\b/.test(words) && !(w === "week" && /\bcall\b/.test(line)) && !(/^years?$/.test(w) && /\b(?:history|over time)\b/.test(line)))) return null;
    const span = (s: string) => [...s.toLowerCase().matchAll(/\b(last|past|this|next) (year|month|week|spring|summer|fall|winter)\b/g)].map((m) => m[0].replace("past", "last")).join(); if (span(line) && span(line) !== span(words)) return null;
    if (had.some((w) => THING.test(w) && !(/^retin/.test(w) && /\b(?:oct|photos?)\b/i.test(line)) && !has.some((x) => THING.test(x) && x.slice(0, 5) === w.slice(0, 5)))) return null;      // "who looks after her diabetes" is not "who is next?"
    if (command(line, o)) return null;      // a question that is a command was not a question
    return { say: line.replace(/[?.!]*$/, "?"), ask: true };
  }
  let all = command(line, o); const t = talk(line, o), first = all?.[0];
  // "go to closed days" is no patient called Closed Days (as in useCommands.ts)
  if (t?.do === "part" && t.go && first?.do === "open" && first.what === "" && !t.who) all = null;
  // in a visit another page is opened by the clinic's own words (clinic.ts), not by a command
  if (!all && o.visit) { const page = command(line, { ...o, visit: false }); if (page?.length === 1 && page[0].do === "page" && clinicAsk(line)?.kind === "page") all = page; }
  if (!all) {
    if (NOT.test(words) && t?.do !== "undo" && t?.do !== "say" && t?.do !== "how") return null;
    if (t?.do === "part") return DOUBT.test(words) || (t.who && !toks(t.who).every((w) => had.some((x) => strict(x, w) || strict(w, x)))) ? null : { say: line, ask: false };
    if (t?.do === "undo") return /\b(?:undo|revers\w*|revert|take (?:that|it|this) (?:back|off|out)|wrong|mistake|didn't mean|not what i)\b/i.test(words) && had.length < 12 ? { say: line, ask: false } : null;
    return t && ["how", "say", "back", "earlier", "refresh", "scroll"].includes(t.do) && !DOUBT.test(words) ? { say: line, ask: false } : null;      // never a "yes", and never an answer to an open card
  }
  if (all.length !== 1) return null;
  return fits(all[0], line, words, had, o) ? { say: line, ask: false } : null;
}
const ordinaryWord = (w: string) => ASKED.has(w) || OPENERS.has(w) || SMALL.has(w) || DAYS.test(w) || /^(?:mrs?|ms|miss|dr|i|i'm|i'd|i'll|ok|okay|hey|hi|let|lets|let's|can|could|would|will|please|thanks|just|so|um|uh|no|yes|pull|bring|get|go|make|put|give|add|open|book|move|cancel|register|check|tell|english|spanish|oct|ct|mri|od|os|ou|iop)$/.test(w);

/** What must have been spoken of when a page is opened: the model names one also for words that mean none. */
const PAGE: Record<string, RegExp> = { "/worklist": /\b(?:today\w*|day|lists?|home|start|main|first|worklist|front page|dashboard|overview|patients?|begin\w*|landing)\b/i, "/schedule": /\b(?:schedul\w*|calendar|appointments?|bookings?|booked|agenda|plan(?:ner)?|day|week|slots?|coming|comes|times?|diary|appts?|appointment book|today\w*|tomorrow\w*)\b/i,
  "/tasks": /\b(?:tasks?|to[- ]?dos?|jobs?|work|open|do|done|finish\w*|chores|follow\w*|pending|left|list)\b/i, "/patients": /\b(?:patients?|people|persons?|folks|names?|search|everybody|everyone|charts?|somebody|someone|find|list)\b/i };

/** One command against the words it was made of. */
function fits(c: Cmd, line: string, words: string, had: string[], o: On): boolean {
  const stands = (s: string | undefined, close = same) => toks(s ?? "").every((w) => SMALL.has(w) || had.some((x) => close(x, w) || close(w, x)));
  const no = NOT.test(words), keeps = NOT.test(line), entry = ["allergy", "medicine", "problem"].includes(c.do), question = /^\W*(?:is|are|was|were|does|do(?! me| \p{L}+(?: \p{L}+)?(?:'s visit)?(?: next)?$)|did|has|hasn't|isn't|doesn't|didn't|who|whose|what|which|when|where|why|how|should|shall|may)\b/iu.test(words) || (/\?\s*$/.test(words) && !/^\W*(?:can|could|would|will|mind|any chance|please|have|let|do me|help|add|enter|put|write|note|record|book|find|fit|squeeze|get|give|make|set|schedule|move|change|push|cancel|take|remove|drop|check|sign|tell|ask|remind|open|show|bring|pull)\b/i.test(words));
  if ("who" in c && !stands(c.who, strict)) return false;
  // "her" stands for somebody only if somebody was spoken of: else a name that was not noticed ("nora wants friday") would turn into the patient on the screen
  if ("who" in c && !c.who && c.do !== "task" && !/\b(?:she|her|hers|he|him|his|they|them|their|patients?|pt|this one|(?:she|he|they)'(?:s|d|ll|re)|(?:she|he)s)\b/i.test(words) && had.some((w) => !SMALL.has(w) && !ordinaryWord(w) && !toks(line).some((x) => same(x, w)))) return false;
  // "Ben, no, Ada": two people were named and one is left
  if (/\b(?:sorry|i mean|scratch that|wait|actually no|no wait|correction)\b/i.test(words)) return false;
  if (entry && (question || KIN.test(words) || OVER.test(words.replace(MAY_NOT, " ")) || DOUBT.test(words))) return false;
  if (DOUBT.test(words) && !DOUBT.test(line) && !/\b(?:wonder\w*|i think|i guess)\b/i.test(words)) return false;
  const day = () => { const a = when(words, o.today), b = c as { day?: string; time?: string }; return (a.day === undefined ? !b.day || stands(dayWords(line)) : a.day === b.day) && (a.time === undefined ? !b.time || stands(dayWords(line)) : a.time === b.time) && had.every((w) => !DAYS.test(w) || (/^(?:morning|afternoon)$/.test(w) && !!a.time) || toks(line).some((x) => same(x, w))); };
  switch (c.do) {
    case "help": return !no;
    case "page": return (PAGE[c.path] ?? /./).test(words) && (!no || /\b(?:un)?(?:paid|pay|signed)\b/i.test(words)) && (day() || (c.path === "/worklist" && /\btoday/i.test(words)));
    case "open": return !no && !c.then && had.every((w) => !DAYS.test(w) || w === "today" || toks(line).some((x) => same(x, w))) && (!question || /\b(?:open|show|see|pull|bring|look|jump|get|take|go|put|fetch|pop|flip)\b/i.test(words));
    case "phone": return !no;
    case "register": return (!no || /\bnever been\b|\bnot (?:in|here|been)\b/i.test(words)) && stands(line.replace(/^register\b/i, ""));
    case "walkin": case "checkin": return !no && !question && HERE.test(words);
    case "book": return (!no || keeps) && !question && !/\b(?:swap\w*|switch\w*|mov(?:e|ed|ing)|reschedul\w*|instead|chang(?:e|ed|ing)|push(?:ed)?|postpon\w*|earlier|later)\b/i.test(words) && stands(c.reason) && stands(c.doctor, strict) && day();
    case "move": return !question && day() && (!no || /\b(?:can't|cannot|cant|won't|wont|doesn't|not) (?:make|come|do|work|be)\b/i.test(words));
    case "cancel": return !question && CANCEL.test(words) && !(OTHER_THING.test(words) && !/\b(?:appointment|appt|visit|booking|slot)\b/i.test(words)) && !/\b(?:don't|do not|never|didn't) cancel\b/i.test(words) && day();
    case "task": return (!no || keeps) && stands(c.title.replace(/\b(?:her|she|his|he)\b/gi, " ")) && c.role === roleIn(words);
    // what a patient said on the phone is written down as it was said: every word of it, or not at all
    case "call": return had.every((w) => SMALL.has(w) || /^(?:i|have|on|phone|line|phoned|rang|got|from|says?|said|saying|called|calls?|calling|in|because|please|write|down|that|just|there|who|and|tell|me|message|note|to|complain\w*|report\w*|about|mentioned|mentions)$/.test(w) || toks(line).some((x) => same(x, w)));
    case "allergy": return (ALLERGY.test(words) || words.search(MAY_NOT) >= 0 || (!!c.reaction && GAVE.test(words))) && !NOT.test(words.replace(MAY_NOT, " ")) && stands(c.substance) && stands(c.reaction);
    case "medicine": return !no && TAKES.test(words) && !/\b(?:problems?|trouble|side effects?|allerg\w*|react\w*|hates?|dislikes?|asked|asks|wants?|needs?|offer\w*|consider\w*|discuss\w*|out of)\b/i.test(words) && stands(c.name, strict) && stands(c.sig) && eyeIn(words).eye === c.eye;
    case "problem": return !no && stands(c.description) && !/\b(?:screen\w*|risk|worried|afraid|asked about|concern\w*)\b/i.test(words);
  }
}
const dayWords = (s: string) => toks(s).filter((w) => DAYS.test(w) || /\d/.test(w)).join(" ");
const roleIn = (s: string) => (/\b(?:bill\w*|claims? (?:person|team)|coder)\b/i.test(s) ? "biller" : /\b(?:tech\w*|assistant|nurse)\b/i.test(s) ? "technician" : /\b(?:front ?desk|desk|reception\w*|scheduler|front office|front)\b/i.test(s) ? "frontdesk" : /\b(?:doctor|dr|physician|provider)\b/i.test(s) ? "provider" : "");
/** What the model is given. Its lessons have one sentence each; more is cut off by nobody, it is not read at all. */
export const readable = (said: string) => { const t = plainWords(said); return t.length >= 4 && t.length <= 220 && /\p{L}{2}/u.test(t); };
