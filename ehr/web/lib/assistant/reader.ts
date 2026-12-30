// Free wording -> our own wording. A small AI model of our own (reader/README.md) reads what the assistant's rules did not understand and says the same thing in a sentence they do know:
// "could you squeeze Nora in on Friday around 3, her eye hurts" -> "book Nora on Friday at 3 for her eye hurts". It runs on this device (the public demo) or on a server of the clinic (lib/assistant/useReader.ts),
// never at an AI company. It is a translator and nothing else: it answers no question, says no "yes", stores nothing. What it wrote goes through the same rules, cards and presses as typed words (commands.ts, talk.ts).
// A model can write down things nobody said. So this file, which is pure (e2e/reader_unit.mjs), compares its sentence with the words word by word, and when in doubt there is no sentence:
//  - every name, number, day, time, eye, medicine and complaint in it was said; a name, a day, an eye or a number that WAS said is in it;
//  - "not", "if", "maybe", somebody's mother: no command. An allergy needs a word that means one;
//  - the sentence is one our rules understand. The page shows it: "Understood as: ..." beside a page, chart or answer; "Did you mean: ...?" before anything else, and only the yes to that goes on to the usual card.
import { clinicAsk } from "./clinic.ts";
import { DRUGS, edits } from "../speech/names.ts";
import { command, eyeIn, namesIn, plainWords, when, type Cmd } from "./commands.ts";
import { talk, type Talk } from "./talk.ts";

/** say: our own sentence. ask: it is a question for the record or the clinic's lists, else something to do. */
export type Reading = { say: string; ask: boolean; /** it only shows something. Everything else is offered first ("Did you mean ...?"): whatever a model wrote is read by a person before anything comes of it */ sure: boolean };
const SURE = new Set(["open", "page", "help", "phone", "part", "back", "scroll", "how", "say", "earlier", "refresh"]);
type On = { today: string; visit?: boolean; role?: Parameters<typeof talk>[1]["role"] };

const NUM: Record<string, string> = { two: "2", three: "3", four: "4", five: "5", six: "6", seven: "7", eight: "8", nine: "9", ten: "10", eleven: "11", twelve: "12", couple: "2", noon: "12", tmrw: "tomorrow", tmr: "tomorrow", wed: "wednesday", tues: "tuesday", thurs: "thursday", fri: "friday", cuz: "because", cause: "because", u: "you", appt: "appointment", pt: "patient", meds: "medicines" };
const toks = (s: string) => (s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/[\u2018\u2019]/g, "'").replace(/(\d)(?:st|nd|rd|th)\b/g, "$1").replace(/(\d)\s*([ap])\.?m\.?(?![a-z])/g, "$1 $2m").replace(/:00\b/g, "").match(/[\p{L}\d]+(?:['-][\p{L}\d]+)*/gu) ?? []).map((w) => NUM[w] ?? w);
const bare = (w: string) => w.replace(/'s?$/, "").replace(/[-']/g, "");
/** The word was said: as it stands, or with another ending ("headaches", "itching" / "itchy"). A number, a name or a short word only as it stands; "lately" is no form of "latex". */
const END = /^(?:s|es|d|ed|ing|ings|y|ies|e|er|ers|ion|ions|n|ly|al|ic|ation|en|ful|ness)?$/;
const same = (a: string, b: string) => { const x = bare(a), y = bare(b); if (x === y || x + "s" === y || y + "s" === x) return true; if (/\d/.test(x + y) || x.length < 5 || y.length < 5) return false; let n = 0; while (n < x.length && x[n] === y[n]) n++; return n >= 4 && END.test(x.slice(n)) && END.test(y.slice(n)); };
const strict = (a: string, b: string) => { const x = bare(a), y = bare(b); return x === y || x + "s" === y; };      // "noras chart"
const SMALL = new Set("a an the and or of at on in to for with from by about is are was be has have her his she he him they them their it its this that patient patient's patients please".split(" "));
/** Said to the assistant, or only a way to begin: such a word at the front is nobody's name. */
const OPENERS = new Set("fetch pop graph swap clear flip jump skip load reverse wrong pass somebody dont give keep get next time flipping ready sign pencil scroll quickly quick mark remove write jump include right alright fine scratch any some find help need want note record enter remind have has had had's which whose there theres there's that thats this take put set fit squeeze reserve schedule scheduling reschedule postpone push shift change changing switch keep leave show go going back drop strike delete continue search run lovely create start working problems ask asking message notify inform report log document read look looking where wheres where's what whats what's who whos who's how hows why when whens did does do is are was were been compare pictures jumping id im ill i've ive we we're we've you our us me my mine she's shes he's hes she he her him his they alternatively actually also then now next new one another brand first last after before if while since because got getting move moving book booking bill".split(" "));
const NOT = /\b(?:not|no|never|without|neither|nor|none|nobody|nothing|cannot|stop|don't|doesn't|didn't|isn't|aren't|wasn't|weren't|won't|wouldn't|shouldn't|can't|couldn't|hasn't|haven't|hadn't|\w+n't|dont|doesnt|didnt|isnt|wasnt|wont|cant|hasnt|havent|un(?:signed|read|booked|paid|answered|finished|tested|seen)|declin\w+|refus\w+|den(?:y|ies|ied)|instead of|rather than)\b/i;
const DOUBT = /\b(?:if|unless|whether|maybe|perhaps|might|possibly|probably|not sure|unsure|i think|i guess|wonder\w*|would have|should have been|was going to|suspect\w*|(?:was|were) supposed|rule[ds]? out|question of)\b/i;
const OVER = /\b(?:used to|no longer|any ?more|stopped|quit|outgrew|outgrown|discontinued|ran out|as a (?:child|kid)|years? ago|in the past|previously|formerly|resolved|cured|tolerat\w+|fine with|okay with|ok with|does well|handles)\b/i;
const KIN = /\b(?:(?:step|grand)?(?:mother|father|mom|dad|son|daughter|parents?)|wife|husband|spouse|partner|brother|sister|sibling|twin|aunt|uncle|cousin|nephew|niece|family|friend|neighbou?r|relatives?|(?:grand)?(?:ma|pa|child|children|kids?|baby)|boyfriend|girlfriend|roommate|boss|caregiver|carer|aide)(?:'s)?\b(?! (?:doctor|physician|practi|dr\b))/i;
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

// ---------- every word is accounted for ----------
// A model drops the word that matters: "take sulfa OFF her allergies", "she WAS on timolol", "cancel Nora's MRI", "NORA says she is allergic". Lists of such words were walked past by a reviewer 460 times out of 732, so it is
// the other way round: every word that was said stands in the sentence, or in the short list of its command below, which holds only words that change nothing. One other word, and nothing is understood.
// To understand more, add harmless WORDS (or a whole phrase to PHRASES); never let an unknown word pass.
const set = (s: string) => new Set(s.split(/\s+/));
const FILL = set("a an the and of at on in into onto to for with is are has have it its it's this that that's thats there patient patients patient's pt she he they her his him them their hers she's he's they're");
/** Ways to begin and to end that say nothing. */
const FRAME = /^(?:(?:hey|hi|hello|ok|okay|alright|well|so|now|um+|uh+|please|pls|plz|just|quick|quickly|go ahead and|and|then|assistant|computer|(?:can|could|would|will) (?:you|u|we|i)(?: (?:please|maybe|just|kindly|quickly|possibly))*|(?:do|would) you mind(?: and)?|(?:let's |lets )?see if (?:you|we|i) can|id like(?: you)?(?: to)?|id want|is there any (?:way|chance) (?:you|we) (?:can|could)|any chance (?:you|we) (?:can|could)|(?:i|we)(?:'d| would)? (?:need|want|like|love|have)(?: you)? to|(?:i|we) (?:gotta|wanna)|lets|(?:i|we)(?:'d| would)? (?:need|like)(?= (?:the|a|an) )|i(?:'d| would) like(?= you)|let(?:'s| us| me)|help me(?: to)?|you (?:can|could)|for me|thanks|thank you)\b[\s,.:!]*)+/i;
const TAIL = /(?:[\s,.!?]*\b(?:please|pls|plz|thanks|thank you|for me|for us|real quick|quickly|would you|will you|could you|can you|now|right now|right away|ok|okay|then|if (?:you|u) (?:can|could|would|don't mind)|when you (?:can|get a (?:chance|minute|second)))\b)+[\s,.!?]*$/i;
const PHRASES: [RegExp, string][] = [[/\bafter all\b|\bfrom (?:another|a different|an outside) doctor\b|\b(?:we|i) need to (?:put|add|enter)(?: in)?\b|\bin front of me\b|\bout front\b/gi, " "], [/\bwhen you give (?=her|him|them|\p{L}+)/giu, "when "], [/\b(?:please|pls|plz|thanks|thank you|kindly|fyi|heads up|if you (?:don't|dont|do not) mind|do me a favor|go ahead and|real quick|quickly|just|um+|uh+)\b/gi, " "], [/(?<=\b(?:list|chart|record|allergies|problems|medications|meds) )should (?:have|include|say|show|list)\b/gi, " "], [/\b(?:should|ought to) (?:be|say)(?: so)?(?= (?:on|in|to) (?:her|his|the|\p{L}+'s) (?:[\p{L}']+ ){0,2}(?:list|problems?|chart|allerg\p{L}+|med\p{L}*)\b)/giu, " "], [/\bmake sure(?: that)?(?= (?:that's|it's|it is|that is|(?:her|his|the|\p{L}+'s) (?:chart|list|record|\p{L}+ list)))/giu, " "], [/\b(?:mark|put) (?:her|him|\p{L}+(?: \p{L}+)?) (?:as|down as|down for)\b/giu, " "], [/\b(?:last time|the last time)\b/gi, " "],
  [/\b(?:another|her|his|the|an outside|a different|\p{L}+'s) (?:doctor|cardiologist|physician|pcp) (?:has|keeps) (?=\S+ on\b)/giu, " "],[/\b(?:breaks?|broke|breaking|comes?|came|coming) out in\b|\b(?:breaks?|broke|breaking) out\b/gi, "gets"], [/\b(?:it )?turns out(?: that)?\b/gi, " "], [/\b(write|note|put|jot|take|mark) (?:that|this|it|down|that down|this down|it down)\b/gi, "$1 down"], [/\b(?:was|been|got|is|were) diagnosed\b/gi, "diagnosed"], [/\b(?:he|she) (?:just )?(?:said|says|told me|tells me|mentioned)(?: that)?\b/gi, " "],
  [/\bif you give (?=her|him|them|\p{L}+)/giu, "when "], [/\bif (?=(?:she|he|they) (?:takes?|has|gets?|uses?|touch\w*)\b)/gi, "when "], [/\bo'?clock\b/gi, " "], [/\b(?:in|into|on|to) (?:the |our )?system\b/gi, " "], [/\b(?:let'?s see|you know)\b/gi, " "], [/\bbrand[- ]new\b/gi, "new"], [/\b(?:just )?(?:called|rang|phoned) (?:to say|and said|saying)(?: that)?\b/gi, " "], [/^\W*(?:can|could) (?:somebody|someone)\b/i, " "], [/\bwork(?:ing)? up\b/gi, "visit"], [/^\W*can (?=.*\b(?:be seen|come)\b)/i, " "], [/'s got\b/gi, "'s"], [/\bfor (?:many )?years\b/gi, " "], [/\bcall(?:ed)? off\b/gi, "cancel"], [/\bback(ed|s)? out\b/gi, "out"]];
const HARMLESS = {
  allergy: set("had something should get badly ought as touches note allergy allergies allergic react reacts reacted reaction reactions gets got gives gave makes made causes caused bad when whenever add put enter down write record document chart list file entry also new says said told me us mentioned"),
  medicine: set("as include current log takes taking started uses using puts been currently also list add put enter medication medications medicine medicines meds med drop drops eye chart file says said told me us mentioned down write note record"),
  problem: set("make as log diagnosed problem problems diagnosis list add put enter chart file also says said told me us mentioned down write note record"),
  book: set("you if see id we i i'd i'm down again bring pencil supposed here getting checked due complaining keeps grab stick throw room one next morning afternoon gonna gotta them ought should could book booked get fit squeeze put add schedule reserve slot spot opening time appointment appt visit come comes coming back seen be need needs want wants would like likes find make set up give around about because cause got us our calendar hoping hopes there something"),
  move: set("be postpone go going bring we i around only until till let should asked conflict something someone else got day date he'd she'd gonna gotta same thing called phoned rang now over patient's different she'll he'll works that'd suits suit move push shift change reschedule switch swap bump instead rather can't cannot can make made come would better work appointment appt visit booking slot back forward needs need wants want prefers prefer like likes other time put get do up us"),
  cancel: set("down dropped we i away more from cant wont isnt doesn't doesnt don't gonna him them coming she'll he'll cancel called off appointment appt visit booking slot can't cannot can won't not isn't make come be able take remove drop delete scratch scrap schedule calendar book books wants want needs need anymore out up backed backing today's going no longer get rid"),
  checkin: set("as get sitting down put door through ahead counter window have check checked checking in here arrived arrive just showed shown showing up came come waiting wait lobby room front desk now made make sign signed appointment appt visit early late walked turned standing reception got o'clock am pm there us our finally already without no walk-in walk today"),
  walkin: set("start starting visit walk walk-in walked walkin without no appointment appt wants want be seen work up in here came come we i just new them"),
  phone: set("date birthday birth old you we i i'd best where which by again phone number cell telephone mobile contact what's what how do i can reach call get find give look up need me us our"),
  register: set("as theres i i've we've i'd born birthday birth date dob desk there's one lady man woman patient's first-timer timer gets new register registering sign up set add make create start chart file named called name name's never been here before first time first-time not we us our get got somebody someone person who needs need an want wants enter put"),
  task: set("people folks id we i i'd ought sure knows give that's from up front ring who tell ask let know have get remind message notify say send note needs need want wants should someone somebody desk office reception receptionist scheduler tech techs technician technicians nurse assistant biller billers billing doctor doctors physician provider task add make create leave put"),
};
/** The words that were said and are neither in the sentence nor known to be harmless. */
function left(words: string, line: string, known: Set<string>): string[] {
  let t = (known === HARMLESS.allergy ? words.replace(/\bfrom (?!(?:her|his|the|their|\S+'s)\b)/gi, " ") : words).replace(FRAME, "").replace(TAIL, ""); for (const [x, y] of PHRASES) t = t.replace(x, y);
  const has = toks(line.replace(/\bo'?clock\b/gi, " ")); return toks(t.replace(FRAME, "")).filter((w) => !FILL.has(w) && !known.has(w) && !known.has(w.replace(/s$/, "")) && !has.some((x) => same(x, w)));
}
/** An allergy has to be told as one: "allergic to X", "X gives her hives", "gets hives from X". A rash beside a medicine is mostly its reason ("prednisone for her hives"). */
function toldAllergy(words: string, c: { substance: string; reaction: string }): boolean {
  if (/\bfor (?:[^\s:]+ )?(?:[^\s:]+ )?allerg/i.test(words)) return false;
  if (/\ballerg/i.test(words) || !c.substance) return !c.reaction || !new RegExp(`\\bfor (?:the |her |his |a )?${esc(c.reaction)}`, "i").test(words);
  let t = words; for (const [x, y] of PHRASES) t = t.replace(x, y); const sub = esc(c.substance), re = c.reaction ? esc(c.reaction) : "";
  if (re && new RegExp(`\\b(?:gets?|got) (?:an? )?${re} on ${sub}`, "i").test(t)) return true;
  return new RegExp(`${sub}\\b(?:,? (?:because |since |as )?(?:it|which|that))?[^.;,]*\\b(?:gives?|gave|causes?|caused|makes?|made|got)\\b[^.;,]*${re}`, "i").test(t) || new RegExp(`${re || "\\breact\\w*"}[^.;,]*\\b(?:from|to|with|after|when|whenever)\\b(?: (?:she|he|they|her|his|the|taking|takes|took|has|had|gets|got|on|using|uses|a|any))* ${sub}`, "i").test(t);
}
const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/^(?:an?|the) /i, "");
/** Words of a question that may go: they name no person, no thing of the record and no limit. */
const ASKING = set("kinds things make makes react reacts break high low bad worst skipped diseases refraction days different visual here real chance thank know reason chart done most recent all again like didn't didnt safe use shot seeing anybody using according speak happened already measure through tolerate more general develop against ring brings say someone covers begin complaint translator translate birthday phoned otherwise good point looks bad short version pending forget name aiming treated speaker examined regular along speed decide loose ends putting mind ago supposed room conditions touch went expect space gp pcp sight gone we'd ahead looked can't hasn't haven't hasnt havent rundown fell forgot forgotten once finish cracks outstanding favor doing answer stood isn't aren't arent current moment among busy comes decided fill shows made overview plate reading new should shouldn't shouldnt emergency emergencies image images picture pictures number numbers");
/** Opposites a small model mixes up: said and written, or neither. */
const SIDES: RegExp[] = [/\b(?:first|initial|earliest)\b/i, /\bdr\b/i, /\b(?:above|over|higher|highest|high|max(?:imum)?|peak|greater|more than|worst)\b/i, /\b(?:below|under|lower|lowest|low|min(?:imum)?|less than|best)\b/i, /\b(?:before|prior)\b/i, /\b(?:after|since|following)\b/i, /\bblood\b/i, /\bnext\b/i, /\blast\b(?! (?:year|month|week|spring|summer|fall|winter))/i, /\b(?:better|improv\w*)\b/i, /\bwors\w*\b/i, /\b(?:stop\w*|quit|discontinu\w*|any ?more|no longer|(?:take|took|taken|came|come|get|got|pulled?|go|went) (?:\S+ ){0,2}off|off)\b/i, /\b(?:start\w*|began|begin|(?:put|went|go|gone|been|got) (?:\S+ ){0,2}on|since when|how long)\b/i, /\b(?:dose|dosage|how much|how many)\b/i];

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
  // "is the left eye worse than the right", turned round
  const sides = (x: string) => (x.toLowerCase().match(/\b(?:left|right|od|os)\b/g) ?? []).filter((w, i, all) => w !== all[i - 1]).join(); if (sides(line) && sides(line).includes(",") && sides(line) !== sides(words)) return null;
  // "What is Will on?", "Is Mark allergic?": an ordinary word with a capital in the middle of a sentence is somebody's name
  if (said !== said.toUpperCase() && [...said.matchAll(/(?<=[\p{Ll},] )\p{Lu}\p{Ll}+/gu)].map((m) => m[0]).some((n) => !DAYS.test(n.toLowerCase()) && !/^(?:Dr|Mrs?|Ms|Miss|English|Spanish|American|Medicare|Medicaid)$/.test(n) && !drugs(n).length && ordinaryWord(n.toLowerCase()) && !told.some((x) => same(x, n.toLowerCase())))) return null;
  const num = (x: string[]) => [...new Set(x.filter((w) => /^\d/.test(w) && w !== "1"))].sort().join(), got = num(has); if (got !== num(had) && !(has.every((w) => !/^\d/.test(w) || had.includes(w)) && !ask && /^(?:open|go to|what is|check)\b/i.test(line))) return null;
  if (drugs(line).some((d) => !had.some((w) => strict(w, d))) || drugs(words).some((d) => !has.some((w) => strict(w, d)))) return null;
  const pron = /\b(?:he|him|his)\b/i.test(words) && !/\b(?:she|her|hers)\b/i.test(words); if (pron) line = line.replace(/\bher (?=(?:to|with|on|in|at|for|as|today|tomorrow|next|this|of|about)\b)|\bher$/gi, (x) => "him" + (x.endsWith(" ") ? " " : "")).replace(/\bshe\b/gi, "he").replace(/\bher\b/gi, "his");

  if (ask) {
    // "who hasn't come back" / "who missed": the no is in another word
    if ((NOT.test(words) && !NOT.test(line) && !/\b(?:missed|failed|unsigned|unread|overdue|open|left|waiting|urgent|call|called|come in|declined|stopped|need|above .*target|can i dilate|allergic)\b/i.test(line)) || (/\bnot (?:\p{L}+ )?allergic/iu.test(words) && !NOT.test(line)) || (NOT.test(line) && !NOT.test(words) && !/\b(?:everything|all|yet|any|still|left|open|finished|waiting|need|pending|to (?:read|sign|do|answer|call))\b/i.test(words)) || KIN.test(words) !== KIN.test(line)) return null;
    if (has.some((w) => !ASKED.has(bare(w)) && !ASKED.has(w) && !SMALL.has(w) && !was(w))) return null;
    if (had.some((w) => DAYS.test(w) && !has.some((x) => same(x, w)) && !(w === "today" && !/\blast\b/i.test(line)) && !/\bborn\b/.test(words) && !(w === "week" && /\bcall\b/.test(line)) && !(/^years?$/.test(w) && /\b(?:history|over time)\b/.test(line)))) return null;
    const span = (s: string) => [...s.toLowerCase().matchAll(/\b(last|past|this|next) (year|month|week|spring|summer|fall|winter)\b/g)].map((m) => m[0].replace("past", "last")).join(); if (span(line) && span(line) !== span(words)) return null;
    if (had.some((w) => THING.test(w) && !(/^retin/.test(w) && /\b(?:oct|photos?)\b/i.test(line)) && !has.some((x) => THING.test(x) && x.slice(0, 5) === w.slice(0, 5)))) return null;      // "who looks after her diabetes" is not "who is next?"
    const bareOf = (x: string) => x.replace(/\bover (?:the (?:years|last|past)|time)\b|\b(?:pull|bring|look|come|went|go|get) (?:\w+ )?over\b|\bbefore (?:i|we) (?:go|see|start)\b/gi, " ");
    const how = /\bhow (high|bad|low)\b/i.exec(words)?.[1].toLowerCase();      // "how high was it last time" may be written without a word for it, never with the other one
    if (SIDES.some((x) => x.test(bareOf(words)) !== x.test(bareOf(line)) && !(how && x.test(how === "low" ? "low" : "high")))) return null;
    const people = toks(names.join(" ")); if (had.some((w) => !SMALL.has(w) && !ordinaryWord(w) && !ASKING.has(w) && !(w === "out" && /\bbreaks? out\b/i.test(words)) && !has.some((x) => same(x, w)) && !people.includes(w) && !people.includes(bare(w)))) return null;
    if (command(line, o)) return null;      // a question that is a command was not a question
    return { say: line.replace(/[?.!]*$/, "?"), ask: true, sure: true };
  }
  let all = command(line, o); const t = talk(line, o), first = all?.[0];
  // "go to closed days" is no patient called Closed Days (as in useCommands.ts)
  if (t?.do === "part" && t.go && first?.do === "open" && first.what === "" && !t.who) all = null;
  // in a visit another page is opened by the clinic's own words (clinic.ts), not by a command
  if (!all && o.visit) { const page = command(line, { ...o, visit: false }); if (page?.length === 1 && page[0].do === "page" && clinicAsk(line)?.kind === "page") all = page; }
  if (!all) {
    if (NOT.test(words) && t?.do !== "undo" && t?.do !== "say" && t?.do !== "how") return null;
    if (t?.do === "part") return KIN.test(words) || had.some((w) => !SMALL.has(w) && !ordinaryWord(w) && !LOOKING.has(w) && !has.some((x) => same(x, w))) || DOUBT.test(words) || (t.who && !toks(t.who).every((w) => had.some((x) => strict(x, w) || strict(w, x)))) ? null : { say: line, ask: false, sure: SURE.has(t?.do ?? "") };
    if (t?.do === "undo") return !/\b(?:not|n't) (?:\S+ ){0,3}(?:wrong|mistake)\b|^\W*(?:what|who|how|when|which)\b|\bwas (?:that|it|this) (?:wrong|a mistake)\b/i.test(words) && !/\bnot (?:a|my) mistake\b|n't (?:a )?(?:mistake|wrong)\b|\bwanted (?:that|this|it)\b/i.test(words) && /\b(?:undo|revers\w*|revert|take (?:that|it|this) (?:back|off|out)|wrong|mistake|didn't mean|not what i)\b/i.test(words) && !left(words, line, UNDOING).length && !/^\W*(?:is|was|did|do|don't|dont|never)\b/i.test(words) ? { say: line, ask: false, sure: SURE.has(t?.do ?? "") } : null;
    if ((t?.do === "back" || t?.do === "refresh" || t?.do === "scroll") && left(words, line, t.do === "scroll" ? SCROLLING : GOING).length) return null;
    return t && ["how", "say", "back", "earlier", "refresh", "scroll"].includes(t.do) && !DOUBT.test(words) ? { say: line, ask: false, sure: SURE.has(t?.do ?? "") } : null;      // never a "yes", and never an answer to an open card
  }
  if (all.length !== 1) return null;
  return fits(all[0], line, words, had, o) ? { say: line, ask: false, sure: SURE.has(all[0].do) } : null;
}
const ordinaryWord = (w: string) => ASKED.has(w) || OPENERS.has(w) || SMALL.has(w) || DAYS.test(w) || /^(?:mrs?|ms|miss|dr|i|i'm|i'd|i'll|ok|okay|hey|hi|let|lets|let's|can|could|would|will|please|thanks|just|so|um|uh|no|yes|pull|bring|get|go|make|put|give|add|open|book|move|cancel|register|check|tell|english|spanish|oct|ct|mri|od|os|ou|iop)$/.test(w);

/** Around the opening of a chart, a page or a part of it: no name, no relation. */
const LOOKING = set("part down wrote write here happened section most recent previous thank chart file real details numbers chance conditions drugs info information ahead say like someone something favor employee access user hired away mind nobody's screen stuff seeing onto into through front again peek wanna gotta sec print everything handout lunch say page place spot thing things needs doing");
const UNDOING = set("undo take back off out last one thing what i did do didn't mean not wrong mistake was made right reverse revert oops whoops sorry wanted change we me my");
const SCROLLING = set("scroll go move page down up top bottom end further farther lower higher see more bit little rest below above show me all way");
const GOING = set("go back take me where i was were we previous page last before return one step came from screen that this there what had reload refresh again update load newest latest");
/** What must have been spoken of when a page is opened: the model names one also for words that mean none. */
const PAGE: Record<string, RegExp> = { "/worklist": /\b(?:today\w*|day|lists?|home|start|main|first|worklist|front page|dashboard|overview|patients?|begin\w*|landing)\b/i, "/schedule": /\b(?:schedul\w*|calendar|appointments?|bookings?|booked|agenda|plan(?:ner)?|day|week|slots?|coming|comes|times?|diary|appts?|appointment book|today\w*|tomorrow\w*)\b/i,
  "/tasks": /\b(?:tasks?|to[- ]?dos?|jobs?|work|open|do|done|finish\w*|chores|follow\w*|pending|left|list)\b/i, "/patients": /\b(?:patients?|people|persons?|folks|names?|search|everybody|everyone|charts?|somebody|someone|find|list)\b/i };

/** One command against the words it was made of. */
function fits(c: Cmd, line: string, words: string, had: string[], o: On): boolean {
  const stands = (s: string | undefined, close = same) => toks(s ?? "").every((w) => SMALL.has(w) || had.some((x) => close(x, w) || close(w, x)));
  const no = NOT.test(words), keeps = NOT.test(line), entry = ["allergy", "medicine", "problem"].includes(c.do), question = /^\W*(?:is|are|was|were|does|do(?! me| \p{L}+(?: \p{L}+)?(?:'s visit)?(?: next)?$)|did|has|hasn't|isn't|doesn't|didn't|who|whose|what|which|when|where|why|how|should|shall|may)\b/iu.test(words) || (/\?\s*$/.test(words) && !/^\W*(?:can|could|would|will|mind|any chance|please|have|let|do me|help|add|enter|put|write|note|record|book|find|fit|squeeze|get|give|make|set|schedule|move|change|push|cancel|take|remove|drop|check|sign|tell|ask|remind|open|show|bring|pull)\b/i.test(words));
  const sure = c.do === "allergy" ? words.replace(/\bif (?=you give\b|(?:she|he|they) (?:takes?|has|gets?|uses?)\b)/gi, " ") : words;      // "hives if she takes sulfa" is no doubt
  if ("who" in c && !stands(c.who, strict)) return false;
  // whatever is on no list may be the word that matters, or a name nobody noticed ("nora says she is allergic": not the patient on the screen)
  if ((c.do === "open" || c.do === "page") && /\b(?:close|closed|hide|shut|lock|exit|leave|off|clear|delete|(?:before|after) (?!i\b|we\b|this\b|that\b)\p{L}+)\b/iu.test(words) && !/\b(?:left|sign\w*|money|time) off\b/i.test(words)) return false;
  if (c.do === "open") { if (KIN.test(words) || /\b(?:next|other|another|previous|else) (?:patient|one|chart|person|lady|guy|man|woman)/i.test(words) || (!c.who && had.some((w) => !SMALL.has(w) && !ordinaryWord(w) && !LOOKING.has(w) && !toks(line).some((x) => same(x, w))))) return false; }
  else if (c.do in HARMLESS) { if (left(c.do === "move" ? words.replace(CANT, " ") : c.do === "allergy" ? words.replace(MAY_NOT, " ") : words, line, HARMLESS[c.do as keyof typeof HARMLESS]).filter((w) => !((c.do === "checkin" || c.do === "walkin") && /^\d+$/.test(w))).length) return false; }
  if (!straight(c, words, line)) return false;
  // "Ben, no, Ada": two people were named and one is left
  if (/\b(?:sorry|i mean|scratch that|wait|actually no|no wait|correction)\b/i.test(words)) return false;
  if (entry && (question || KIN.test(words) || OVER.test(words.replace(MAY_NOT, " ")) || DOUBT.test(sure))) return false;
  if (DOUBT.test(sure) && !DOUBT.test(line) && !/\b(?:wonder\w*|i think|i guess)\b/i.test(words)) return false;
  const day = () => { const a = when(c.do === "move" ? words.replace(CANT, " ") : words, o.today), b = c as { day?: string; time?: string }; return (a.day === undefined ? !b.day || stands(dayWords(line)) : a.day === b.day) && (a.time === undefined ? !b.time || stands(dayWords(line)) : a.time === b.time) && (c.do === "move" ? toks(words.replace(CANT, " ")) : had).every((w) => !DAYS.test(w) || (/^(?:morning|afternoon)$/.test(w) && !!a.time) || toks(line).some((x) => same(x, w))); };
  switch (c.do) {
    case "help": return !no;
    case "page": return (PAGE[c.path] ?? /./).test(words) && (!no || /\b(?:un)?(?:paid|pay|signed)\b/i.test(words)) && (day() || (c.path === "/worklist" && /\btoday/i.test(words))) && !KIN.test(words);
    case "open": return !no && !c.then && had.every((w) => !DAYS.test(w) || w === "today" || toks(line).some((x) => same(x, w))) && (!question || /\b(?:open|show|see|pull|bring|look|jump|get|take|go|put|fetch|pop|flip)\b/i.test(words));
    case "phone": return !no;
    case "register": return inOrder(line.replace(/^register\b/i, ""), had) && (!no || /\bnever been\b|\bnot (?:in|here|been)\b/i.test(words)) && stands(line.replace(/^register\b/i, ""));
    case "walkin": case "checkin": return (!no || (c.do === "walkin" && /\b(?:without|no) (?:an? |any )?app/i.test(words))) && !/\bcheck on\b/i.test(words) && !question && (HERE.test(words) || (c.do === "walkin" && /\b(?:came|walk\w*|start\w*|work\w* up)\b/i.test(words)));
    case "book": return (/\b(?:book\w*|schedul\w*|get|squeeze|fit|put|slot|spot|opening|room|appointment|appt|needs?|wants?|come|coming|see|seen|find|reserve|add|make|set|pencil|bring|grab|stick|throw|back|due|supposed|would like|hoping)\b/i.test(words) || !/\b(?:is|was|has|had|have|been|will)\b|'s\b/i.test(words)) && (!no || keeps) && !question && !/\b(?:swap\w*|switch\w*|mov(?:e|ed|ing)|reschedul\w*|instead|chang(?:e|ed|ing)|push(?:ed)?|postpon\w*|earlier|later)\b/i.test(words) && inOrder(c.reason ?? "", had) && stands(c.doctor, strict) && day();
    case "move": return !question && day() && (!no || /\b(?:can't|cannot|cant|won't|wont|doesn't|not) (?:make|come|do|work|be)\b/i.test(words));
    case "cancel": return !question && CANCEL.test(words) && !(OTHER_THING.test(words) && !/\b(?:appointment|appt|visit|booking|slot)\b/i.test(words)) && !/(?:n't|\bnot|\bnever|\bdont)\b[^,.;]{0,14}\bcancel/i.test(words) && day();
    case "task": return (!no || keeps) && inOrder(c.title.replace(/\b(?:her|she|his|he)\b/gi, " "), had) && c.role === roleIn(words);
    // what a patient said on the phone is written down as it was said: every word of it, or not at all
    case "call": return inOrder(c.said, had) && !/\bbe called\b|\b(?:i|we) (?:just )?(?:called|phoned|rang|spoke|talked)\b/i.test(words) && toks(words.replace(TAIL, "")).every((w) => SMALL.has(w) || /^(?:i|have|on|off|phone|line|phoned|rang|got|from|says?|said|saying|called|calls?|calling|in|because|please|write|down|that|just|there|who|and|tell|me|message|note|to|complain\w*|report\w*|about|mentioned|mentions)$/.test(w) || toks(line).some((x) => same(x, w)));
    case "allergy": return !NOT.test(words.replace(MAY_NOT, " ")) && stands(c.substance) && stands(c.reaction) && toldAllergy(words.replace(MAY_NOT, " "), c);
    case "medicine": return !/\b(?:put|get|keep) (?:her|him|them|\p{L}+) on (?!her\b|his\b|the\b|their\b|\p{L}+'s )/iu.test(words) && !no && TAKES.test(words) && !/\b(?:problems?|trouble|side effects?|allerg\w*|react\w*|hates?|dislikes?|asked|asks|wants?|needs?|offer\w*|consider\w*|discuss\w*|out of)\b/i.test(words) && stands(c.name, strict) && inOrder(`${c.name} ${c.sig}`, had) && eyeIn(words).eye === c.eye;
    case "problem": return !no && /\b(?:has|have|(?:she|he)'s|diagnos\w+|problems?|add|put|enter|record|write|note|list|log|make)\b/i.test(words) && stands(c.description) && !/\b(?:screen\w*|risk|worried|afraid|asked about|concern\w*)\b/i.test(words);
  }
}
/** Harmless words that turn the sense around together ("no need to cancel", "nora's friday should be monday"), found by the second reviewer. One rule for each thing that is done; it only ever refuses. */
function straight(c: Cmd, words: string, line: string): boolean {
  const x = words.toLowerCase(), has = (r: RegExp) => r.test(x), no = NOT.test(x);
  switch (c.do) {
    case "cancel": {
      if (has(/\b(?:we|you|i|already|was|were) (?:already |just )?cancell?ed\b|\bcancell?ed (?:appointment|visit|booking)\b|\bcancell?ed\b.*\b(?:back|again|wants?)\b|\b(?:want|get|come|coming|bring)s?\b.*\bback\b|\bwaiting list\b|\bcancel(?:lation)? list\b/)) return false;
      // a "no" may only be that somebody does not come; beside a word for cancelling it means the opposite
      return !no || (has(/\b(?:can't|cannot|cant|can not|won't|wont|not|isn't|isnt|ain't) (?:be able to )?(?:make|come|coming|be coming|be here|be in|gonna make|going to make)\b|\b(?:doesn't|doesnt|does not|no longer|don't|not) (?:want|wants|need|needs)\b/) && !has(/\b(?:cancel|drop|remove|delete|take|scrap|scratch|get rid|call(?:ed)? off)\w*\b/) || /\b(?:can't|cannot|cant|won't|wont|isn't|not) (?:gonna |going to )?(?:be )?(?:make|come|coming|able)\b[^,.;]*(?:[,.;]|\band\b|\bso\b|\bplease\b)(?:(?!\b(?:no|not|don't|dont|never)\b)[^,.;])*\b(?:cancel|take|remove|drop|delete|get rid|scratch|free)/.test(x) || /\b(?:doesn't|doesnt|does not|no longer) (?:want|wants|need|needs)\b[^,.;]*\b(?:appointment|appt|visit|booking|slot)\b[^,.;]*[,.;](?:(?!\b(?:no|not|don't|dont|never)\b)[^,.;])*\b(?:cancel|take|remove|drop|delete|get rid|scratch|free)/.test(x));
    }
    case "move": return target(x, line, no);
    case "book": return twice(c.who) < 2 && !names2(c) && !has(/\b(?:has|had|have) (?:already )?(?:got )?an? (?:appointment|appt|visit)\b|\bbooked\b(?! (?:in|for me)\b)|\bshould(?:'ve| have)\b|\bis on\b|\b(?:visit|appointment|appt) (?:is|was)\b/) && (!/\bnext month\b/i.test(line) || has(/\bnext month\b/)) && (!/\bnext week\b/i.test(line) || has(/\bnext week\b/));
    case "checkin": case "walkin": return !has(/\bwith\b|\b(?:have|get|needs?|wants?)\b.*\b(?:come|appointment)\b|\b(?:has|had) an? (?:appointment|visit)\b|\bcheck (?:on|\S+'s?|nora at)\b(?!.*\bin\b)/) && (c.do === "walkin" || has(/\bhere\b|\barriv|\bshow\w* up|\bcheck\w* (?:\S+ ){0,3}in\b|\bcheck-in\b|\bwait|\b(?:walked|came|come|signed|just got|turned) (?:right |just )?(?:in|up|through|here)\b|\bmade it\b|\bin (?:the|our) (?:waiting|lobby|front|reception|office)|\bat the (?:desk|front|window|counter|door)|\bsitting\b|\bstanding\b|\bsign \S+(?: \S+)? in\b/));
    case "register": return !has(/\bnew (?:name|phone|number|address|insurance|email|last name)\b|\bnot (?:here|in)\b|\bwith\b/);
    case "call": return has(/\b(?:called|calls|rang|rings|phoned|calling|hung up|voicemail|left a message|got a call|(?:on|off) (?:the )?(?:phone|line)|over the phone|by phone)\b/) && !has(/^\W*(?:tell|message|text|note to|let|have|make|get|ask|remind|call|ring|phone)\b|\b(?:have|need|needs|got|want) to (?:call|ring|phone|tell)\b/) && twice(words) < 2 && (!/\bnow\b/.test(x) || /\bnow\b/i.test(line)) && toks(words).filter((w) => !SMALL.has(w)).join(" ").includes(toks(c.said).filter((w) => !SMALL.has(w)).join(" "));
    case "task": {
      const roles = [/\b(?:billers?|billing)\b/, /\b(?:tech\w*|nurse|assistant)\b/, /\b(?:front ?desk|desk|reception\w*|scheduler|office|up front)\b/, /\b(?:doctors?|dr|physician|provider)\b(?! \p{Lu})/u].filter((r) => r.test(x.replace(/\bdr\.? \p{L}+/gu, " ")));
      if (roles.length > 1 || (c.role === "biller" && !has(/\bbill(?:er|ers|ing)\b/))) return false;
      if (has(/\bask\b.*\b(?:can|could|should|may|is|does|do|will)\b/) && !/\b(?:can|could|should|may|whether|if)\b/i.test(line)) return false;      // a question is not an order
      if (/\b(?:now|asap|urgent\w*|immediately|right away|stat|today|tonight)\b/i.test(words.replace(/\bright now\b/gi, "now")) && !/\b(?:now|asap|urgent\w*|immediately|right away|stat|today|tonight)\b/i.test(line)) return false;
      if ((x.match(/\b\p{L}{4,}ed\b/gu) ?? []).some((w) => !/^(?:need|want|ask|call|inform)ed$/.test(w) && !toks(line).includes(w))) return false;      // done is not to do
      return pairs(c.title).every((p) => pairs(words).includes(p));
    }
    case "medicine": return !has(/\b(?:start|get|put|keep|try|ought|should|once(?! (?:a|an|daily|every|per|each)\b)|write|prescribe|order|refill)\b(?!.*\b(?:list|chart|record|file|medications?|medicines?|meds)\b)|\b(?:get|got) (?:her|him|\S+) (?:started|on)\b|\blist for\b|\bnow and then\b|\bstill on (?:her|his|the|\S+'s) list\b/);
    case "problem": return !has(/\b(?:from|off|remove|out of|missing|one patient)\b/) && inOrder(c.description, toks(words));
    case "allergy": return !has(/\bput (?:her|him|\S+) on\b/) && !has(/\b(?:off|away|remove|out of|no longer)\b|\bfrom (?:her|his|the|their|\S+'s) (?:allerg|list|chart|record)/);
  }
  return true;
}
/** "from Omar" is not "to Omar": the small word of direction and what stands behind it. */
const pairs = (s: string) => [...s.toLowerCase().replace(/\b(?:the|a|an|her|his|dr\.?|mrs?\.?|ms\.?)\s+/g, "").matchAll(/\b(from|to|with|of|by) (\p{L}+)/gu)].filter((m) => !/^(?:front|desk|tech|nurse|biller|billing|doctor|know|call|tell|ask|that)/.test(m[2])).map((m) => `${m[1]} ${bare(m[2])}`);
/** Two people are booked in one breath: the second one stands in the reason, with a day of their own. */
const names2 = (c: { who: string; reason?: string }) => /\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow)\b/i.test(c.reason ?? "") || /\b(?:and|if|tonight|today)\b/i.test(c.who);
/** How many people are named. */
const twice = (s: string) => new Set(namesIn(s, true).map((n) => bare(n.toLowerCase().split(" ")[0])).filter((n) => !ordinaryWord(n))).size;
const DAY = "(?:(?:this|next|on) )*(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow|(?:january|february|march|april|may|june|july|august|september|october|november|december) \\d+|week|month|\\d{1,2}(?::\\d\\d)?(?: ?[ap]\\.?m\\.?)?)";
/** The new time has to be told as one ("to Monday", "Monday works", "instead"): the day somebody cannot come, or comes now, is none. "Two weeks back" is counted from the old day, which nobody here knows. */
function target(x: string, line: string, no: boolean): boolean {
  const t = /\b(?:appointment|visit|move \S+(?: \S+)?) (?:from .+? )?(?:to )?(.+)$/i.exec(line)?.[1].toLowerCase(); if (!t) return true;
  if (/\bin (?:a|an|\d+|two|three|four|five|six) (?:day|week|month)/.test(t)) return /\bin (?:a|an|\d+|two|three|four|five|six|a couple of) (?:day|week|month)|\bfrom (?:now|today)\b/.test(x);
  if (/\bnext (?:week|month)\b/.test(t) && !/\bnext (?:week|month)\b/.test(x)) return false;
  const last = toks(t).filter((w) => DAYS.test(w)).at(-1) ?? toks(t).find((w) => /\d/.test(w)) ?? toks(t)[0], at = [...x.replace(/\ban? (?:week|month) from\b/g, "from").matchAll(new RegExp(`${DAY}(?!\\d)`, "g"))], mine = at.filter((m) => toks(m[0]).includes(last)); if (!mine.length) return at.length === 0 || !/\p{L}{3}/u.test(last);
  const m = mine.at(-1)!, before = x.slice(0, m.index).trimEnd(), after = x.slice(m.index + m[0].length);
  if (/^(?:'s)? (?:(?:\S+ )?(?:appointment|appt|visit|slot|booking|time|one)\b|(?:can't|cannot|cant|won't|doesn't|isn't|is out|is bad|needs|should|has to)\b)/.test(after)) return false;
  if (no && new RegExp(`\\b(?:can't|cannot|cant|can not|won't|not able to|couldn't|not|doesn't)\\b(?:(?!,|;|\\.|\\bbut\\b|\\bso\\b|\\bmove\\b|\\bpush\\b|\\bwants?\\b|\\bcan we\\b|\\binstead\\b|\\bmake it\\b|\\bswitch\\b|\\bput\\b).)*$`).test(before)) return false;
  return /\b(?:to|for|until|till|on|it|be|do|prefers?|likes?|wants?|needs|rather|how about|come|better|by|at)$/.test(before.replace(/\b(?:around|about|the|like|maybe)$/, "").trimEnd()) && !/\b(?:visit|appointment|appt|slot|one|time|her|his|is|was|booked|scheduled) (?:is |was )?(?:on|for|at)$/.test(before) || /^ (?:instead|works?|would|suits?|is (?:better|good|fine|ok)|if|please)\b/.test(after) || /[,;.] *(?:maybe |then )?$/.test(x.slice(0, m.index)) || (/\b(?:move|push|bump|reschedule|switch|change)\b/.test(before) && !/^ ?back\b/.test(after) && !/'s$/.test(before));
}
/** "2 drops 3 times a day" is not "3 drops 2 times a day". */
const inOrder = (s: string, had: string[]) => { let at = -1; return toks(s).every((w) => { const k = had.findIndex((x, i) => i > at && (same(x, w) || same(w, x))); if (k < 0) return SMALL.has(w); at = k; return true; }); };
/** "She can't do Friday anymore, Wednesday works": the day that does not count. */
const CANT = /\b(?:can't|cannot|cant|can not|won't|not able to) (?:do|make|come(?: in)?)(?: it)?(?: on| for)?(?: (?:this|next))? (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow)(?: anymore)?/i;
const dayWords = (s: string) => toks(s).filter((w) => DAYS.test(w) || /\d/.test(w)).join(" ");
const roleIn = (s: string) => (/\b(?:bill\w*|claims? (?:person|team)|coder)\b/i.test(s) ? "biller" : /\b(?:tech\w*|assistant|nurse)\b/i.test(s) ? "technician" : /\b(?:front ?desk|desk|reception\w*|scheduler|front office|front)\b/i.test(s) ? "frontdesk" : /\b(?:doctor|dr|physician|provider)\b/i.test(s) ? "provider" : "");
/** What the model is given. Its lessons have one sentence each; more is cut off by nobody, it is not read at all. */
export const readable = (said: string) => { const t = plainWords(said); return t.length >= 4 && t.length <= 220 && /\p{L}{2}/u.test(t); };
