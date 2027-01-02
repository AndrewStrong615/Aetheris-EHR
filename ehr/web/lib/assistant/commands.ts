// "Open Nora Examplewood", "Book Maria Garcia tomorrow at 3 for eye pain", "Add sulfa to her allergies": something to DO in the EHR, told to the assistant on any page.
// Pure (e2e/commands_unit.mjs): which words are a command, and what they hold. It never decides who is meant: `who` is what was said ("" = the patient on the screen, or nobody
// was named), the server's search finds the chart and a person presses when there is any doubt (components/assistant/useCommands.tsx).
// Whole known openings only. Null = no command: the words are a question, or an instruction for the note, and go where they always went. The parts that were read stand in the boxes
// of a form, where they can be corrected before the press, so a part that was cut in the wrong place costs a correction and never a wrong entry.
import { DRUGS, PARTS } from "../speech/names.ts";
import { daysOf } from "./clinic.ts";
import { reword } from "./talk.ts";

export type Eye = "OD" | "OS" | "OU" | "NA";
export type Staff = "frontdesk" | "technician" | "biller" | "provider";
/** What of a patient is opened. "" = whatever is needed now: today's visit, else the chart. */
export type Place = "" | "chart" | "visit" | /** the newest signed one */ "last" | "statement" | "record" | "summary" | "account";
export type Cmd =
  | { do: "help" }
  | { do: "page"; path: string; /** "open ..." goes there, "show ..." may mean something else */ go: boolean; /** "tomorrow's schedule" */ day?: string }
  | { do: "open"; who: string; what: Place; /** "open Nora and show her last visit" */ then?: string }
  | { do: "book"; who: string; day?: string; time?: string; reason?: string; doctor?: string }
  | { do: "move"; who: string; day?: string; time?: string }
  | { do: "cancel"; who: string; day?: string }
  | { do: "checkin" | "walkin" | /** "What's Nora's phone number?" */ "phone"; who: string }
  | { do: "register"; text: string }
  | { do: "allergy"; who: string; substance: string; reaction: string }
  | { do: "medicine"; who: string; name: string; eye: Eye; sig: string }
  | { do: "problem"; who: string; description: string; eye: Eye }
  | { do: "task"; who: string; role: Staff; title: string; /** words in it that may be somebody's name */ names: string[] }
  | { do: "call"; who: string; said: string };

const LEAD = /^(?:(?:hey|hi|ok|okay|please|now|so|and|then|also|chart|assistant|(?:can|could|would|will) you|(?:can|could) (?:i|we)|i (?:want|need|would like|(?:would|'d) like) (?:you )?to|i'd like (?:you )?to|let(?:'s| us)|help me(?: to)?|go ahead and)\b[\s,.:]*)+/i;
const tidy = (s: string) => s.replace(/[\u2018\u2019]/g, "'").replace(/[\u201c\u201d]/g, '"').replace(/\s+/g, " ").trim();
/** Without "please", "can you" and the full stop. */
export const plainWords = (words: string) => tidy(words).replace(LEAD, "").replace(/[\s,.!]+$/, "").replace(/[\s,]+(?:please|thanks|thank you)$/i, "").replace(/[\s,.!]+$/, "");

const PRON = "(?:her|him|them|she|he|they|(?:this|the) patient|(?:this|the) pt|pt|patient|this one|this person)";
const HIS = "(?:her|his|their|the|this patient's|the patient's|patient's)";
// what stands where a name could stand and is none: a thing of the record, a list, a question word
const NO_NAME = /^(?:the|an?|all|any|every|my|our|her|his|their|this|that|these|those|it|its|last|latest|previous|next|new|old|first|more|another|other|some|who|whose|what|which|when|where|how|why|if|to|in|on|at|for|of|from|with|and|or|no|not|today|tomorrow|yesterday|right|left|both|eyes?|od|os|ou)\b/i;
const THING = /\b(?:octs?|scans?|images?|imaging|photos?|pictures?|fields?|pressures?|iops?|vision|acuity|exams?|notes?|plans?|allerg\w*|medications?|medicines?|meds|drops?|drugs?|problems?|diagnos\w+|treatments?|injections?|lasers?|surger\w+|history|record|chart|visits?|schedule|tasks?|claims?|labs?|results?|reports?|letters?|referrals?|orders?|glasses|refraction|cornea|retina|macula|disc|lens|nerve|glaucoma|cataracts?|patients?|appointments?|follow ?-?ups?|everything|reminders?|settings?|menu|help)\b/i;
// words that stand in nobody's name, wherever they stand: "has anybody called her", "dr patel's office called", "Mrs. Garcia's son is here"
const NOBODY = /(?:^|[\s,])(?:i|he|she|they|we|any(?:body|one)|nobody|no one|every(?:body|one)|some(?:body|one)|has|have|is|was|who|with|the|me|his|told|isn'?t|ain'?t|used|be|been|not|longer|every|before|after|since|until|office|clinic|pharmacy|pharmacist|hospital|optom\w*|interpreter|driver|nurse|doctor|technician|biller)(?=$|[\s,'])|'s\s+\S/i;
const TITLE = /^(?:(?:the )?(?:patient|pt)(?: named)?|mrs?|ms|miss)\.?\s+/i;
/** Another sentence follows: a ? or !, or a full stop behind anything but a short form ("St. James", "Maria J. Garcia"). */
const more = (s: string) => [...s.matchAll(/(\S*?)([.?!])(?=\s+\S)/g)].some((m) => m[2] !== "." || !/^(?:\p{L}|st|jr|sr|dr|mrs?|ms|vs)$/iu.test(m[1].replace(/^[^\p{L}\d]+/u, "")));
/** The words that may be a patient's name, or "" for the patient on the screen, or null: no name can be meant. */
export function name(s: string): string | null {
  let t = tidy(s).replace(/^[\s,:]+|[\s,:.]+$/g, "");
  if (!t || new RegExp(`^${PRON}$`, "i").test(t)) return "";
  t = t.replace(TITLE, "").replace(/'s?$/i, "").trim();
  const birthday = /[\s,]*(?:born |dob )?\(?\d{1,4}[-/.]\d{1,2}[-/.]\d{2,4}\)?$/i, bare = t.replace(birthday, "").trim();
  if (!bare || NO_NAME.test(bare) || NOBODY.test(bare) || THING.test(bare) || bare.split(" ").length > 4 || !/^\p{L}[\p{L}\p{M}'’.\-, ]*$/u.test(bare) || more(bare)) return null;
  return t;
}

// ---------- when ----------
const MON = "january|february|march|april|may|june|july|august|september|october|november|december", SHORT = "jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec", WEEKDAY = "sunday|monday|tuesday|wednesday|thursday|friday|saturday";
const COUNT = "an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\\d{1,2}";
const DAY = new RegExp(`(?:^|[\\s,])(?:on |for )?(today|tomorrow|(?:(?:this|next|coming) )?(?:${WEEKDAY})|(?:this|next) week|in (?:${COUNT}) (?:days?|weeks?|months?)|(?:${MON}|${SHORT})\\.? \\d{1,2}(?:st|nd|rd|th)?|(?:1[0-2]|0?[1-9])/(?:3[01]|[12]\\d|0?[1-9]))(?=$|[\\s,.])`, "i");
const FULL = new RegExp(`(?:^|[\\s,])(?:on |for )?(?:(\\d{4})-(\\d{2})-(\\d{2})|(\\d{1,2})/(\\d{1,2})/(\\d{4}|\\d{2})|(${MON}|${SHORT})\\.? (\\d{1,2})(?:st|nd|rd|th)?,? (\\d{4}))(?=$|[\\s,.])`, "i");
const LONG = "days?|weeks?|wks?|months?|mos?|years?|yrs?|hours?|hrs?|min(?:ute)?s?|drops?|times?|mm|eyes?", NOT_LONG = `(?!\\s*(?:-|to |or )?\\s*\\d*[\\s-]*(?:${LONG})\\b|\\s*[/%-])`;      // "for 3 days" and "at 4 weeks" are no times
const TIME = new RegExp(`(?:^|[\\s,])(?:(?:at|for|@) ?(noon|\\d{1,2}(?:[:.]\\d{2})?)${NOT_LONG}(?: ?(a\\.?m\\.?|p\\.?m\\.?|o'?clock))?|(noon|\\d{1,2}:\\d{2}|\\d{1,2}(?= ?[ap]\\.?m))(?: ?(a\\.?m\\.?|p\\.?m\\.?))?)(?=$|[\\s,.])`, "i"), PART = /(?:^|[\s,])(?:in the |on the |this )?(morning|afternoon)(?=$|[\s,.])/i;
// "eye pain since Monday", "after January 12", "in the last 2 weeks": a day that tells something else than when the visit is
const TOLD = /(?:^|[\s,])(?:since|after|before|until|till|from|over|within|last|past|every|by)\s*$/i;
const first = (re: RegExp, s: string, good: (m: RegExpMatchArray) => boolean = () => true) => [...s.matchAll(new RegExp(re.source, re.flags + "g"))].find((m) => !TOLD.test(s.slice(0, m.index! + (/^[\s,]/.test(m[0]) ? 1 : 0))) && good(m));
const off = (s: string, m: RegExpMatchArray) => `${s.slice(0, m.index)} ${s.slice(m.index! + m[0].length)}`;
const iso = (d: Date) => d.toISOString().slice(0, 10), DAYS_OF: Record<string, string> = { mon: "monday", tue: "tuesday", tues: "tuesday", wed: "wednesday", thu: "thursday", thur: "thursday", thurs: "thursday", fri: "friday", sat: "saturday", sun: "sunday" };
/** Short forms and roundabout days in the words DAY knows. "Thu" and "Mon" are names, too: they need a word in front that only a day has. */
const written = (s: string) => s.replace(/\b(?:tmrw|tmr|tmw|tomm?orr?ow|tommorow)\b/gi, "tomorrow").replace(/\b(?:the )?day after tomorrow\b/gi, "in 2 days").replace(/\bweek after next\b/gi, "in 2 weeks").replace(new RegExp(`\\b(?:in )?(${COUNT}) (days?|weeks?|months?) from (?:today|now)\\b`, "gi"), "in $1 $2")
  .replace(/\b(tues|thurs?|fri)\b\.?(?=[\s,]|$)/gi, (_, x) => DAYS_OF[x.toLowerCase()]).replace(/\b(on|next|this|coming|to|for) (mon|tue|wed|thu|sat|sun)\b\.?(?=[\s,]|$)/gi, (_, a, x) => `${a} ${DAYS_OF[x.toLowerCase()]}`);
/** Takes the day and the time out of the words. today: the clinic's day. "At 3" is the afternoon: nobody is seen at 3 in the night. */
export function when(s: string, today: string): { rest: string; day?: string; time?: string } {
  let rest = ` ${written(s)} `, day: string | undefined, time: string | undefined;
  const t = first(TIME, rest);
  if (t) {
    const said = (t[1] ?? t[3]).toLowerCase(), half = (t[2] ?? t[4] ?? "").toLowerCase(), [h, m] = said === "noon" ? [12, 0] : said.split(/[:.]/).map(Number), part = PART.exec(rest)?.[1].toLowerCase();
    const pm = half.startsWith("p") || (!half.startsWith("a") && (part === "afternoon" || (part !== "morning" && h >= 1 && h <= 6)));
    if (h <= 23 && (m || 0) < 60) { time = `${String(h >= 13 || said === "noon" ? h : (h % 12) + (pm || (h === 12 && !half.startsWith("a")) ? 12 : 0)).padStart(2, "0")}:${String(m || 0).padStart(2, "0")}`; rest = off(rest, t); }
  }
  // with its year, any day; one that is over is no day to book: a birthday beside the name ("Maria Garcia 3/14/1950") stays there
  const full = first(FULL, rest, (x) => { const [y, m, d] = x[1] ? [+x[1], +x[2], +x[3]] : x[4] ? [+x[6] + (+x[6] < 100 ? 2000 : 0), +x[4], +x[5]] : [+x[9], MON.split("|").findIndex((k) => k.startsWith(x[7].slice(0, 3).toLowerCase())) + 1, +x[8]], on = `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`, real = new Date(`${on}T12:00:00Z`); if (isNaN(+real) || iso(real) !== on || on < today) return false; day = on; return true; });
  if (full) rest = off(rest, full);
  const nth = day ? undefined : first(/(?:^|[\s,])(?:on |for )?the (\d{1,2})(?:st|nd|rd|th)(?=$|[\s,.])/i, rest);
  if (nth && +nth[1] >= 1 && +nth[1] <= 31) {      // "on the 7th": the next one there is
    for (let i = 0; i < 62 && !day; i++) { const x = new Date(`${today}T12:00:00Z`); x.setUTCDate(x.getUTCDate() + i); if (x.getUTCDate() === +nth[1]) day = iso(x); }
    rest = off(rest, nth);
  }
  const far = day ? undefined : first(new RegExp(`(?:^|[\\s,])(?:in )?(${COUNT}) weeks? from (${WEEKDAY}|tomorrow)(?=$|[\\s,.])`, "i"), rest);      // "a week from Friday"
  if (far) { const [on] = daysOf(far[2].toLowerCase(), today), k = daysOf(`in ${far[1].toLowerCase()} weeks`, today)[0]; if (on && k) { const x = new Date(`${on}T12:00:00Z`); x.setUTCDate(x.getUTCDate() + Math.round((+new Date(`${k}T12:00:00Z`) - +new Date(`${today}T12:00:00Z`)) / 864e5)); day = iso(x); rest = off(rest, far); } }
  const later = day ? undefined : first(/(?:^|[\s,])(?:for |in )?next month(?=$|[\s,.])/i, rest);      // its first weekday, as "next week" is its Monday
  if (later) { const x = new Date(`${today.slice(0, 7)}-01T12:00:00Z`); x.setUTCMonth(x.getUTCMonth() + 1); while (x.getUTCDay() % 6 === 0) x.setUTCDate(x.getUTCDate() + 1); day = iso(x); rest = off(rest, later); }
  const d = day ? undefined : first(DAY, rest);
  if (d) {
    const long = d[1].toLowerCase().replace(/^coming /, "this ").replace(new RegExp(`^(${SHORT})\\.?(?= \\d)`), (x) => MON.split("|").find((y) => y.startsWith(x.replace(".", "").slice(0, 3))) ?? x), days = daysOf(long, today);
    day = long === "next week" ? days[1] : days.at(-1); if (long === "this week") day = days[0];
    if (day) rest = off(rest, d);
  }
  const p = PART.exec(rest); if (p && (day || time)) { time ??= p[1].toLowerCase() === "afternoon" ? "13:00" : undefined; rest = rest.replace(p[0], " "); }
  return { rest: tidy(rest).replace(/\s+,/g, ",").replace(/^[,\s]+|[,\s]+$/g, ""), ...(day && { day }), ...(time && { time }) };
}

// ---------- which command ----------
const OPEN = "(?:open(?: up)?|go to|go back to|take me to|switch to|pull up|bring up|find|look up|search for|jump to)", SHOW = "(?:show(?: me)?|get|see)";
const PLACES: [RegExp, Place][] = [[/^(?:last|latest|previous|most recent) (?:visit|note)$/i, "last"], [/^(?:chart|file|record|page|profile)$/i, "chart"], [/^(?:visit|note|encounter|intake|visit today|today's visit)$/i, "visit"], [/^(?:statement|bill|invoice)$/i, "statement"], [/^(?:copy of (?:the |her |his )?(?:records?|chart)|records copy)$/i, "record"],
  [/^(?:take[- ]home page|(?:visit |patient )?summary|after[- ]visit summary|handout)$/i, "summary"], [/^(?:account|balance|payments?)$/i, "account"]];
const PLACE = "(?:last|latest|previous|most recent) (?:visit|note)|chart|file|record|page|profile|(?:today's )?visit(?: today)?|note|encounter|intake|statement|bill|invoice|copy of (?:the |her |his )?(?:records?|chart)|take[- ]home page|(?:visit |patient |after[- ]visit )?summary|handout|account|balance|payments?";
const PAGES: [RegExp, string][] = [[/^(?:schedule|calendar|appointments?(?: book| list)?)$/i, "/patients?show=day"], [/^(?:tasks?(?: list| page)?|to[- ]do list)$/i, "/patients"], [/^(?:today|today page|worklist|home(?: page)?|today's (?:list|patients|visits)|waiting list|intake(?: queue| list)?)$/i, "/patients"], [/^(?:patients(?: page| list)?|patient (?:list|search))$/i, "/patients"],
  [/^(?:claims(?: page| list)?|billing)$/i, "/claims"], [/^(?:balances(?: page)?|patient balances|who owes)$/i, "/balances"], [/^(?:reports(?: page)?|numbers)$/i, "/reports"], [/^(?:staff(?: page| accounts| list)?|users)$/i, "/staff"], [/^settings(?: page)?$/i, "/settings"], [/^(?:prices|price list|fee schedule)$/i, "/claims/prices"], [/^(?:(?:my )?sessions|my sign-?ins)$/i, "/sessions"], [/^(?:bring patients(?: page)?|import(?: page)?|patient import)$/i, "/bring"]];
const STAFF: [RegExp, Staff][] = [[/^(?:front desk|front office|reception(?:ist)?|desk|office|scheduler)$/i, "frontdesk"], [/^(?:tech(?:nician)?s?|nurse|medical assistant|assistant)$/i, "technician"], [/^(?:billers?|billing(?: office| department)?)$/i, "biller"], [/^(?:doctors?|provider|physician)$/i, "provider"]];
const TO = "(?:the |our |my )?(front desk|front office|reception(?:ist)?|desk|office|scheduler|tech(?:nician)?s?|nurse|medical assistant|billers?|billing(?: office| department)?|doctors?|provider|physician)";
const staff = (s: string) => STAFF.find(([x]) => x.test(s))![1], cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s);
const DOUBT = /\?|\b(?:not|no|never|maybe|might|possibly|if|whether|denies|denied|isn't|doesn't|don't)\b/i;
const EYES: [RegExp, Eye][] = [[/(?:^|[\s,(])(?:in |for |on |of )?(?:the )?both eyes\)?(?=$|[\s,.])|(?:^|[\s,(])(?:OU|bilateral(?:ly)?)\)?(?=$|[\s,.])/, "OU"], [/(?:^|[\s,(])(?:in |for |on |of )?(?:the |her |his )?right eye\)?(?=$|[\s,.])|(?:^|[\s,(])OD\)?(?=$|[\s,.])/, "OD"], [/(?:^|[\s,(])(?:in |for |on |of )?(?:the |her |his )?left eye\)?(?=$|[\s,.])|(?:^|[\s,(])OS\)?(?=$|[\s,.])/, "OS"]];
/** The eye that is named, and the words without it. Two different ones: none is taken, the words stay whole and the form asks. */
export function eyeIn(s: string): { eye: Eye; rest: string } {
  const low = s.replace(/\b(Both|Right|Left) (Eyes?)\b/g, (x) => x.toLowerCase()), found = EYES.filter(([x]) => x.test(low));
  return found.length === 1 ? { eye: found[0][1], rest: tidy(low.replace(found[0][0], " ")).replace(/\s+,/g, ",").replace(/^[,\s]+|[,\s]+$/g, "") } : { eye: "NA", rest: s };
}
const SIG = /[\s,]+(?=(?:(?:one|two|three|four|six|\d{1,2}) (?:drops?|tabs?|tablets?|times?|puffs?)\b|(?:once|twice|daily|nightly|hourly|every|bid|tid|qid|qhs|qam|qpm|qd|q\d+h?|prn|as needed|at (?:bedtime|night)|in the (?:morning|evening)|by mouth|when needed|before bed|for|from|because)\b))/i;
const list = (s: string) => s.split(/\s*(?:,\s*(?:and\s+)?|;\s*|\s+and\s+|\s*&\s*)/i).map((x) => x.trim()).filter(Boolean);
/** "sulfa (hives)", "penicillin, causes a rash", "latex: itching" */
const reacts = (s: string): [string, string] => { const m = /^(.+?)\s*(?:\(([^)]+)\)|[,:]?\s+(?:(?:which |it )?(?:gives?|gave|causes?|caused|makes?)(?: (?:her|him|them))?|(?:she|he) (?:gets?|got|gets? an?)|with (?:an? )?reaction(?: of)?|reaction(?: is| was)?:?)\s+(?:an? )?(.+))$/i.exec(s); return m ? [m[1].trim(), (m[2] ?? m[3]).trim()] : [s.trim(), ""]; };
// what is said about an allergy behind a comma: how it showed, not a second one
const SHOWED = /^(?:(?:(?:she|he) )?(?:gets?|got|had|has|with|causes?|both|mild|severe|bad|an?|the|itchy|red|skin|facial|throat|lip|trouble|difficulty|shortness of) )*(?:rash|hives|itch(?:ing|y|es)?|swelling|swollen|nausea|vomiting|wheez(?:ing|e)|anaphylaxis|anaphylactic(?: shock)?|redness|burning|stinging|breath(?:ing)?|diarrhea|dizz(?:y|iness)|faint(?:ing|ed)?|blisters?|stomach (?:upset|pain)|upset stomach|(?:red|itchy|swollen) eyes?|shock|unknown(?: reaction)?|childhood)$/i;
// what people are allergic to, beside the medicines the page knows by name (PARTS)
const ALLERGEN = new Set(("pcn sulfa sulfas sulfonamide sulfonamides sulfite sulfites penicillins cephalosporins cephalosporin macrolides quinolones nsaid nsaids opioid opioids opiates narcotics statins steroid steroids beta blocker blockers ace inhibitors inhibitor aminoglycosides tetracyclines anesthetic anesthetics anesthesia local general vaccine vaccines flu insulin iv oral topical eye drop drops ointment antibiotic antibiotics medicine medicines medication medications drug drugs product products preservative preservatives " +
  "benzalkonium chloride bak thimerosal fluorescein dye dyes contrast iodine iodide povidone betadine latex rubber glove gloves adhesive adhesives tape bandage bandages bandaid bandaids band aid nickel cobalt gold silver copper metal metals cat cats dog dogs horse horses pet pets animal dander hair feathers wool dust mite mites pollen pollens mold molds mould grass grasses tree trees weed weeds ragweed oak cedar birch hay fever seasonal environmental outdoor bee bees wasp wasps hornet hornets ant ants fire yellow jacket jackets sting stings venom insect insects mosquito mosquitoes " +
  "food foods shellfish seafood fish shrimp crab lobster peanut peanuts nut nuts almond almonds cashew cashews walnut walnuts pecan pecans hazelnut pistachio pistachios egg eggs milk dairy cheese lactose casein whey soy gluten wheat corn oat oats rice barley rye sesame mustard cinnamon garlic onion onions pepper peppers tomato tomatoes potato strawberry strawberries berry berries kiwi mango banana bananas avocado pineapple peach peaches apple apples melon citrus orange oranges lemon lemons chocolate coconut wine beer alcohol red beef pork chicken meat msg " +
  "perfume perfumes fragrance fragrances soap detergent bleach shampoo makeup mascara cosmetics lotion sunscreen nail polish henna formaldehyde lanolin plastic silicone sun sunlight poison ivy oak sumac paper silk surgical contact lens lenses solution saline").split(" "));
// one word nobody here knows may be a medicine with a new name, unless it is one of these
const NO_ALLERGEN = /^(?:reviewed|updated|checked|unchanged|same|pending|multiple|several|many|various|see|above|below|known|everything|anything|something|work|people|be|to|allerg\w*|reactions?|resolved|entered|added|today|now|yes|good|fine|okay|per|chart|list|bad|others?|two|three|sorry|right|left|both|correct|and|also|actually|wait|they|eyes|meds|order|start|stop\w*|please|then|repeat|check|refer|return)$/i;
const SOMEBODY = /\b(?:mother|father|mom|mum|dad|parents?|sister|brother|sibling|son|daughter|wife|husband|spouse|partner|aunt|uncle|cousin|grand\w+|child(?:ren)?|kids?|family|friend|relatives?)\b/i;
/** Each substance with its own reaction; a comma inside brackets cuts nothing. A CLOSED RULE, as for the medicines: every word of a substance is known, or it is one single word nobody knows. A list of words that must
 *  not be there let "tolerates penicillin", "penicillin ruled out", "sulfa sorry penicillin" and "sulfa for her mother" through as entries. Null: nothing is offered. To understand more, add words to ALLERGEN. */
function allergies(who: string, what: string): Cmd[] | null {
  if (!what.trim()) return [{ do: "allergy", who, substance: "", reaction: "" }];      // "Add an allergy": the empty form
  if (/^(?:none|no|nil|nothing|not|nkd?a|unknown|denies|never|takes|uses|this|that|it|them|these|those|his|her|their)\b/i.test(what.trim()) || /\bor\b|:/i.test(what) || SOMEBODY.test(what)) return null;      // "Allergies: none" is an answer, not an entry (ChartLists: "asked the patient")
  const held: string[] = [], open = what.replace(/^(?:an? |the )/i, "").replace(/\([^)]*\)/g, (x) => `\u0001${held.push(x) - 1}\u0002`), full = (x: string) => x.replace(/\u0001(\d+)\u0002/g, (_, n) => held[+n]);
  const rows: { substance: string; reaction: string }[] = [], known = (w: string) => ALLERGEN.has(w) || PARTS.has(w) || PARTS.has(w.replace(/s$/, ""));
  for (const part of list(open.replace(/\bas well as\b/gi, ","))) {
    const as = /^(\S.*?)(?:\s+with\s+|\s+[-\u2013]\s*|\s+)(\S.*)$/.exec(full(part)), short = as && SHOWED.test(as[2]) && !SHOWED.test(full(part)) ? [as[1], as[2].replace(/^(?:an?|the) /i, "")] : null, [one, reaction] = short ?? reacts(full(part)), before = rows.at(-1), words = one.toLowerCase().split(/[\s/-]+/).filter(Boolean);
    if (before && SHOWED.test(full(part))) { if (before.reaction) return null; before.reaction = full(part).replace(/^(?:(?:she|he) )?(?:(?:gets?|got|had|has|with|causes?|an?|the) )+/i, ""); continue; }
    if (!words.length || one.length > 120 || !(words.every(known) || (words.length === 1 && /^\p{L}[\p{L}-]{3,}$/u.test(one) && !NO_ALLERGEN.test(one)))) return null;
    if (/\b(?:but|not|no|except|tolerat\w*|fine|ok|okay|sorry|mean|resolved|ruled|suspected|mistake|never|if)\b/i.test(reaction) || reaction.split(/\s+/).length > 8) return null;
    rows.push({ substance: cap(one), reaction });
  }
  return rows.length && rows.length <= 6 ? rows.map((r) => ({ do: "allergy" as const, who, ...r })) : null;
}
/** "He takes ...": only medicines the page knows by name, each with strength, eye and directions of its own, and every word of it accounted for. "He takes care of his wife" and "timolol in the
 *  right eye, something in the left" are null: then nothing is offered. A new word goes into these lists; the rule is not to be loosened. */
const FORM = /^(?:\d[\d.,/-]*(?:mg|mcg|g|ml|%)?|mg|mcg|ml|%|units?|gram|percent|acetate|phosphate|tartrate|maleate|forte|hd|xr|er|sr|la|cr|xl|hct|z|p|pf|preservative[- ]?free|eye|drops?|ointment|gel|tears|spray|tabs?|tablets?|pills?|capsules?|half|low[- ]dose|baby|oil|d)$/i;
const DIRECTS = /^(?:one|two|three|four|five|six|eight|ten|twelve|\d{1,2}|drops?|tabs?|tablets?|capsules?|puffs?|times?|once|twice|a|an|the|per|each|daily|nightly|hourly|every|other|hours?|days?|weeks?|nights?|mornings?|evenings?|weekly|bid|tid|qid|qhs|qam|qpm|qd|q\d+h?|prn|as|needed|at|bedtime|night|in|and|on|by|mouth|when|before|bed|breakfast|with|meals|food|half)$/i;
function takes(who: string, what: string): Cmd[] | null {
  const parts: string[] = [], at = (x: string) => PARTS.has((x.replace(/^(?:an? |the |low[- ]dose |baby |half )+/i, "").split(/\s+/)[0] ?? "").toLowerCase());
  for (const m of what.matchAll(/\s*([,;]\s*(?:and\s+)?|\band\s+|^)(.+?)(?=\s*[,;]|\s+and\s|$)/gi)) { if (at(m[2])) parts.push(m[2]); else if (parts.length) parts[parts.length - 1] += `${/^and/i.test(m[1]) ? " " : ""}${m[1]}${m[2]}`; else return null; }
  const rows = parts.map((x) => medicine(who, x)?.[0] as Extract<Cmd, { do: "medicine" }> | undefined);
  return rows.length && rows.length <= 6 && rows.every((r) => r && r.name.split(/\s+/).every((w) => PARTS.has(w.toLowerCase()) || FORM.test(w)) && !/\bod\b/i.test(r.sig + r.name)
    && r.sig.replace(/(?:^|[\s,]+)(?:for|because of) (?:(?:her|his|the|an?|high|low) )?[\w' -]{3,40}$/i, (y) => (/\b(?:right|left|both|eyes?|until|then|not)\b/i.test(y) || y.split(/\s+/).some((w) => PARTS.has(w.toLowerCase())) ? y : "")).split(/[\s,]+/).filter(Boolean).every((w) => DIRECTS.test(w))) ? rows as Cmd[] : null;
}
// "OD" is the right eye behind an eye drop and "once a day" behind a tablet: then it is no eye, and stands where it was said, in the directions
const BY_MOUTH = new Set("acetazolamide methazolamide diamox prednisone doxycycline amoxicillin cephalexin valacyclovir acyclovir hydroxychloroquine plaquenil methotrexate adalimumab humira tamsulosin flomax areds azithromycin aspirin lisinopril metformin atorvastatin lipitor eliquis warfarin coumadin metoprolol amlodipine losartan simvastatin gabapentin omeprazole levothyroxine insulin ozempic xarelto plavix clopidogrel furosemide hydrochlorothiazide".split(" ")), FOR_EYE = new Set(DRUGS.flatMap((d) => d.toLowerCase().split(" ")).filter((w) => !BY_MOUTH.has(w)));
const TABLET = /(?:\d|\b)(?:mg|mcg|iu)\b|\b(?:tabs?|tablets?|caps?|capsules?|pills?|units?|by mouth|vitamins?|multivitamin|inhaler|puffs?)\b/i, DROP = /\b(?:eye ?drops?|drops?|gtts?|ointment|gel)\b|\d ?%/i;
/** Taken by mouth, or not surely into an eye: nobody has to be asked for one. */
export const noEye = (r: { name: string; sig: string }) => !DROP.test(`${r.name} ${r.sig}`) && (TABLET.test(`${r.name} ${r.sig}`) || BY_MOUTH.has(r.name.split(/\s+/)[0].toLowerCase()));
/** What was told to go onto the list: known names as above, else the words as they are, in the boxes of the form. */
function medicine(who: string, what: string): Cmd[] | null {
  if (/^(?:no|less|more|too|any|his|her|their|this|that|it|them|these|those|nothing|only|all|both|one|some|the (?:drops?|same|other))\b/i.test(what.trim())) return null;
  const od = /(?:^|[\s,(])(o\.?d\.?)\)?(?=$|[\s,.])/i.exec(what), daily = od && (noEye({ name: what.trim(), sig: "" }) || od[1] !== od[1].toUpperCase() || !(DROP.test(what) || what.toLowerCase().split(/[\s,]+/).some((w) => FOR_EYE.has(w)))) ? od[1] : "";
  if (daily) { const r = medicine(who, what.replace(od![0], " ")); return r && r.map((x) => ({ ...x, sig: [(x as { sig: string }).sig, daily].filter(Boolean).join(" ") } as Cmd)); }
  const { eye, rest } = eyeIn(what), at = rest.search(SIG), name = (at < 0 ? rest : rest.slice(0, at)).replace(/^(?:an? |the )/i, "").trim(), sig = at < 0 ? "" : rest.slice(at).replace(/^[\s,]+/, "").trim();
  return name.length > 1 && name.length <= 200 && sig.length <= 200 ? [{ do: "medicine", who, name: cap(name), eye, sig }] : null;
}
const possessor = (s: string) => name(s.replace(/'s?$/, ""));

// words that begin a sentence of their own behind "open Nora and ..."
const THEN = /(?:[.?!;]\s+|,?\s+(?:and|then)(?:\s+then)?\s+)(?=(?:what|when|which|who|how|why|where|is|are|was|were|did|does|do|has|have|had|show|tell|add|book|start|order|check|refill|remind|list|catch|summarize|find|any|give|open|go)\b)/i;

/** visit: said in an open visit, where "book her in 7 weeks" and "tell the front desk ..." belong into the note (doing.ts): only what names a patient, or a list of the chart, counts there. An allergy of this patient
 *  goes the way of facts.ts, where it counts in every drug check at once, also before anybody has pressed. */
export function command(words: string, o: { today: string; visit?: boolean }): Cmd[] | null {
  const s = plainWords(words); if (!s || s.length > 400) return null;
  if (/^(?:(?:i (?:want|need|have) to|let us|let'?s) )?get (?:(?:me|my|the|everything|everybody|all) (?:(?:clinic|patients?) )?(?:all )?)?(?:ready|redy|read(?= for\b)|set(?: up)?|prepared|prepped)\b/i.test(s)) return null;      // "Get me ready for today" (ready.ts): "get" opens charts, but nobody is called "ready for today"
  const asks = /\?\s*$/.test(words) && !/^\s*(?:please |ok(?:ay)?,? |hey,? )*(?:can|could|would|will) (?:you|i|we)\b/i.test(words), said = s.replace(/\?+$/, "").trim(), other = o.visit ? null : reword(said, o.today), all = read(said, asks, o) ?? (other && !more(said) ? read(other, false, o) : null);      // "Can Nora come in on Friday?" is "book Nora on Friday"
  if (!all) return null;
  const c0 = all[0]; if (c0.do === "open" && c0.then && /\?\s*$/.test(words)) c0.then += "?";      // it is still a question on the page it is asked on
  // what goes onto a list of the chart is one sentence: a second one may be a finding, a doubt or a correction ("Add sulfa to her allergies. Sorry, penicillin.")
  if (more(s) && (o.visit || all.some((c) => ["allergy", "medicine", "problem"].includes(c.do)))) return null;
  if (!o.visit) return all;
  return all.every((c) => (c.do === "open" || c.do === "book" || c.do === "move" || c.do === "cancel" || c.do === "checkin" || c.do === "walkin" || c.do === "call" || c.do === "allergy" ? !!c.who : c.do === "register" || c.do === "medicine" || c.do === "problem")) ? all : null;
}
function read(s: string, asks: boolean, { today, visit }: { today: string; visit?: boolean }): Cmd[] | null {
  let m: RegExpExecArray | null, who: string | null;
  if (/^(?:help|what can (?:you|i) (?:do|say|ask)(?: here)?|what do you do|how do(?:es)? (?:you|this) work)$/i.test(s)) return [{ do: "help" }];

  // ---- a new chart
  if (!asks && (m = /^(?:(?:register|add|create|enter|make|set up) (?:an? )?(?:new )?(?:patient|chart for)|new patient|register)\b[\s,:]*(?:named |called |for )?(.*)$/i.exec(s)) && (/^register\b/i.test(s) || !visit) && (!m[1].trim() || name(inDigits(m[1])))) return [{ do: "register", text: inDigits(m[1].trim()) }];

  // ---- the lists of the chart. First "for Nora" at the end, or in front of a colon
  if (!asks) {
    if ((m = /^(?:add|put|enter|record|write down|list|note)? ?(?:an? |the |new |another )*allerg(?:y|ies)(?: entry)?(?: (?:for|of) ([^:]+?))?(?:\s*:\s*| to )(.+)$/i.exec(s)) && !DOUBT.test(m[2])) {
      const back = m[1] ? null : /^(.+?) (?:for|to|on) (\S.*?)(?:(?:'s)? (?:chart|list|record))?$/i.exec(m[2]); who = m[1] ? possessor(m[1]) : back ? possessor(back[2]) : ""; const what = back && who !== null ? back[1] : m[2];
      return allergies(who ?? "", what);
    }
    if ((m = /^(?:add|enter|record|write down) (?:an? |the |new |another )*allergy(?: (?:for|to|of) (.+?))?$/i.exec(s)) && (who = name(m[1] ?? "")) !== null) return allergies(who, "");
    if ((m = new RegExp(`^(?:add|put|enter|record|write|list) (.+) (?:to|on|onto|in|into|as) (?:(?:${HIS}) |(.+?)'s? )?allerg(?:y|ies)(?: list)?(?: (?:for|of) (.+))?$`, "i").exec(s)) && !DOUBT.test(m[1])) { who = m[2] ?? m[3] ? possessor(m[2] ?? m[3]) : ""; return who === null ? null : allergies(who, m[1]); }
    if ((m = /^(?:add|enter|record) (?:an? |the )?(.+?) allergy(?: (?:for|to|on) (.+?)(?:'s (?:chart|list|record))?)?$/i.exec(s)) && !DOUBT.test(m[1])) { who = m[2] ? possessor(m[2]) : ""; return who === null ? null : allergies(who, m[1]); }
    if (!visit && (m = /^(.+?) (?:is )?(?:also )?allergic to (.+)$/i.exec(s)) && !DOUBT.test(s) && (who = name(m[1])) !== null) return allergies(who, m[2]);
    if ((m = new RegExp(`^(?:add|put|enter|record|write|list) (.+) (?:to|on|onto|in|into) (?:(?:${HIS}) |(.+?)'s? )?(?:(?:medications?|medicines?|meds?|drugs?|drops?)(?: list)?|list of (?:medications|medicines|meds))(?: (?:for|of) (.+))?$`, "i").exec(s)) && !DOUBT.test(m[1])) { who = m[2] ?? m[3] ? possessor(m[2] ?? m[3]) : ""; return who === null ? null : takes(who, m[1]) ?? medicine(who, m[1]); }
    if (!visit && (m = /^(.+?) (?:takes|uses|is taking|is using|is on) (.+)$/i.exec(s)) && !DOUBT.test(s) && !/^(?:the |my |a )?(?:phone|line|way|schedule|table|list)\b/i.test(m[2]) && (who = name(m[1])) !== null) return takes(who, m[2]);
    if ((m = new RegExp(`^(?:add|put|enter|record|write|list) (.+) (?:to|on|onto|in|into|as) (?:(?:an? |${HIS} )|(.+?)'s? )?(?:problems?(?: list)?|diagnos[ei]s(?: list)?|list of (?:problems|diagnoses))(?: (?:for|of) (.+))?$`, "i").exec(s)) && !DOUBT.test(m[1])) {
      who = m[2] ?? m[3] ? possessor(m[2] ?? m[3]) : ""; const { eye, rest } = eyeIn(m[1]); return who === null || rest.length > 200 || /^(?:this|that|it|these|those|them)\b/i.test(rest) ? null : [{ do: "problem", who, description: cap(rest), eye }]; }
  }

  // ---- somebody of the clinic is asked to do something
  if (!visit && !asks && ((m = new RegExp(`^(?:tell|ask|remind|have|let|get|inform) ${TO}(?: know)?,? (?:to |that |about )?(.+)$`, "i").exec(s)) || (m = new RegExp(`^(?:(?:add|make|create|write|send|leave|put|new) )?(?:an? |the )?(?:new )?(?:task|message|note|to[- ]do|reminder) (?:to|for) ${TO}\\b[\\s,:]*(?:(?:to|that|about|saying) )?(.+)$`, "i").exec(s)))) {
    const title = m[2].trim(); return title.length < 3 || title.length > 300 ? null : [{ do: "task", who: "", role: staff(m[1]), title: cap(title), names: namesIn(title) }];
  }

  // ---- the phone
  if (!asks && ((m = /^(?:take |write down |note |record |add )?(?:an? |the )?(?:new )?(?:phone )?call (?:from|by|for) ([^:,]+)(?:[\s,:]+(.*))?$/i.exec(s)) || (m = /^(.+?) (?:just )?(?:called|is calling|phoned|is on the (?:phone|line))(?: (?:in|us|today|now))*(?:[\s,:.]+(?:(?:and )?(?:says?|said|to say)(?: that)?[\s,:]*)?(.*))?$/i.exec(s))) && (who = name(m[1])) !== null) return [{ do: "call", who, said: cap((m[2] ?? "").trim()) }];

  // ---- the schedule. "Make Nora an appointment for Friday", "Add Nora to the schedule Friday at 9": other words for "book Nora ..."
  if (!asks) s = s.replace(/^(?:make|get|give|find) (\S.*?) (?:an? |another )(?:new )?(?:appointment|appt|booking|slot|visit)\b/i, (x, who: string) => (name(who) === null ? x : `book ${who}`)).replace(/^(?:add|put) (\S.*?) (?:to|on|onto|in) the schedule\b/i, (x, who: string) => (name(when(who, today).rest) === null ? x : `book ${who}`));
  if (!asks) s = s.replace(new RegExp(`('s?) (?:next |this )?(?:${WEEKDAY}|today|tomorrow|morning|afternoon)(?:'s)?(?= (?:morning |afternoon )?(?:appointment|booking|visit)s?\\b)`, "i"), "$1");      // "Nora's Friday appointment": every booking is shown with its day anyway
  if (!asks && ((m = /^check (?:in )(.+?)(?: now| please)?$/i.exec(s)) || (m = /^check (.+?) in(?: now)?$/i.exec(s)) || (m = /^(.+?) (?:is here|(?:has |just )?arrived|has checked in|is at the (?:front )?desk)(?: now)?$/i.exec(s))) && (who = name(m[1])) !== null) return [{ do: "checkin", who }];
  if (!asks && ((m = /^(?:start|open|begin|create|add|new) (?:an? |the )?(?:new )?(?:visit|walk[- ]?in|encounter)(?: (?:for|with|of) (.+))?$/i.exec(s)) || (m = /^(.+?) (?:is an? )?walk(?:ed)?[- ]?in(?: now| today)?$/i.exec(s)) || (m = /^(?:start|begin) (.+?)(?:'s?)? (?:visit|encounter|exam)$/i.exec(s))) && (who = name(m[1] ?? "")) !== null) return [{ do: "walkin", who }];
  if (!asks && (m = /^(?:cancel|delete|remove|take off) (.+)$/i.exec(s))) {
    const w = when(m[1].replace(/\b(?:from|for)\b(?= (?:the schedule|today|tomorrow|next |this )|\s\S*day\b)/gi, "on").replace(/ (?:on|off) the schedule$/i, ""), today), x = /^(?:(?:the |an? )?(?:next )?(?:appointment|booking|visit)s? (?:for|of|with) (.+)|(.+?)(?:'s?)? (?:next |upcoming )?(?:appointment|booking)s?|(.+?)'s? visit)$/i.exec(w.rest), whom = x?.[1] ?? x?.[2] ?? x?.[3], on = w.day && { day: w.day };
    if (whom && /^(?:the|her|his|their|this)$/i.test(whom)) return [{ do: "cancel", who: "", ...on }];
    who = whom ? name(whom) : /^cancel/i.test(s) && !visit ? name(w.rest) : null; return who === null || (!whom && !who) ? null : [{ do: "cancel", who, ...on }]; }
  if (!asks && ((m = /^(?:reschedule|rebook|re-?schedule|move|change|push|shift|postpone) (?:(?:the |an? )?(?:next )?(?:appointment|booking|visit)s? (?:for|of|with) (.+)|(.+?)(?:'s?)? (?:next |upcoming )?(?:appointment|booking)(.*))$/i.exec(s)) || (m = /^(?:reschedule|rebook) ()(.+)()$/i.exec(s)) || (!visit && (m = /^(?:move|change|push|shift|postpone) ()(.+?)( (?:to|until) .+)$/i.exec(s)) && when(m[3].replace(/^ (?:to|until) /i, " "), today).rest === ""))) {
    const w = when(`${m[1] || m[2]} ${m[3] ?? ""}`.replace(new RegExp(`\\bfrom (?:next |this |tomorrow|today)?(?:${WEEKDAY})?(?: at \\d{1,2}(?::\\d{2})?)?(?=\\s+(?:to|until)\\b)`, "gi"), " ").replace(/\bto (?=(?:noon|\d{1,2}(?:[:.]\d{2})?)(?: ?(?:[ap]\.?m\.?|o'?clock))?$)/i, "at ").replace(/\b(?:to|until|for|from)\b(?=\s*(?:$|\S))/gi, " "), today); who = /^(?:the|her|his|their|this)$/i.test(w.rest) ? "" : name(w.rest);
    return who === null || /\d/.test(who) && !w.day ? null : [{ do: "move", who, ...(w.day && { day: w.day }), ...(w.time && { time: w.time }) }]; }
  if (!asks && (m = /^(?:(?:book|schedule)(?: in)?|(?:make|set up|create|add|arrange|new|get)(?= (?:an? |the |another |new )*(?:appointment|booking|slot|follow))|appointment(?= for)|new appointment|put(?=.* on the schedule))\b(?: (?:an? |the |another |new )*(?:(?:follow[- ]?up|return|new) )?(?:appointment|appt|booking|slot|follow[- ]?up|visit|time|exam)s?\b)?(?: (?:for|with)(?! \d))?\s*(.*)$/i.exec(s))) {
    let t = m[1].replace(/\s+(?:on|in|into) the schedule\b/i, "").replace(/\s+(?:an?|the) (?:appointment|appt|visit|slot|follow[- ]?up)\b/i, " ");
    const dr = /(?:^|\s)(?:with|to see) ((?:[Dd]r\.?|[Dd]octor) [\p{L}'’-]+(?: (?!(?:Mon|Tues?|Wed|Wednes|Thu|Thurs?|Fri|Sat|Satur|Sun)(?:day)?\b|Today|Tomorrow|Next|This|At|On|For|In|January|February|March|April|May|June|July|August|September|October|November|December)[A-Z][\p{L}'’-]+)?)/u.exec(t); if (dr) t = t.replace(dr[0], " ");
    // "for tomorrow" is a day, "for eye pain" the reason
    const w = when(t, today), why = /^(.*?)(?:^|\s|,\s*)(?:for|because of|because|due to|reason:?|about|regarding)\s+(.+)$/i.exec(w.rest); who = name(why ? why[1] : w.rest);
    const day = { ...(w.day && { day: w.day }), ...(w.time && { time: w.time }), ...(dr && { doctor: dr[1].replace(/^(?:dr\.?|doctor) /i, "") }) };
    return who === null || /\d/.test(who) && !w.day ? null : [{ do: "book", who, ...day, ...(why && { reason: cap(why[2].trim().replace(/^(?:an? |her |his |the )(?=\S)/i, "")).slice(0, 200) }) }];
  }

  // ---- money and paper
  if (!asks && (m = /^(?:take|enter|record|add) (?:an? |the )?payments? (?:from|for|of) (.+)$/i.exec(s)) && (who = name(m[1].replace(/\s*(?:of )?\$?\d[\d.,]*(?: dollars)?.*$/i, ""))) !== null) return [{ do: "open", who, what: "account" }];
  if (!asks && (m = /^print (.+)$/i.exec(s))) return open(m[1]);

  if (!visit && (m = new RegExp(`^(?:what(?:'s| is| are) |(?:show|give|tell|get|find|look up)(?: me)? )?(?:(${HIS})|((?!(?:change|update|correct|add|enter|call|text|fix|edit|new)\\b).+?)'s?) (?:(?:tele)?phone(?: number)?|number|birthday|birth ?date|date of birth|dob)$`, "i").exec(s)) && (who = m[1] ? "" : name(m[2])) !== null) return [{ do: "phone", who }];

  // ---- a page, or a patient
  if ((m = new RegExp(`^(${OPEN}|${SHOW}) (.+)$`, "i").exec(s))) {
    if (/^switch to$/i.test(m[1]) && PARTS.has(m[2].split(/[\s,.]+/)[0].toLowerCase())) return null;      // "Switch to latanoprost at bedtime." is a plan, and nobody of that name
    const go = new RegExp(`^${OPEN}$`, "i").test(m[1]), to = m[2].replace(/^(?:the |my |our )/i, "").replace(/ page$/i, (x) => (/^(?:the )?(?:take|patients|today|home)/i.test(m![2]) ? x : ""));
    const dated = /^(?:(.+?)(?:'s?)? (?:schedule|calendar|appointments|bookings)|(?:schedule|calendar|appointments|bookings) (?:for|of|on) (.+))$/i.exec(to), on = dated && when(dated[1] ?? dated[2], today); if (!asks && !visit && on?.day && !on.rest && !on.time) return [{ do: "page", path: "/patients?show=day", go, day: on.day }];
    if (!asks && !visit) for (const [x, path] of PAGES) if (x.test(to)) return [{ do: "page", path, go }];
    const cut = THEN.exec(m[2]), first = cut ? m[2].slice(0, cut.index) : m[2], got = open(first);
    if (!got || (!go && !(got[0] as { what: Place }).what)) return null;      // "show Nora" may be anything; "show Nora's chart" is not
    if (!go && (got[0] as { what: Place }).what === "last" && !(got[0] as { who: string }).who) return null;      // "show the last visit" is a question about the open record: its answer opens beside it
    return cut ? [{ ...(got[0] as Cmd & { do: "open" }), then: m[2].slice(cut.index + cut[0].length).trim() }] : got;
  }
  return null;
}
/** "Nora's chart", "the bill of Nora", "Nora Examplewood" */
function open(s: string): Cmd[] | null {
  const of = new RegExp(`^(?:an? |the )?(${PLACE}) (?:of|for) (.+)$`, "i").exec(s), his = new RegExp(`^(?:(${HIS}|${PRON})|(.+?)(?:'s?)?) (${PLACE})$`, "i").exec(s), what = of?.[1] ?? his?.[3], who = of ? name(of[2]) : his ? (his[1] ? "" : name(his[2])) : name(s);
  if (who === null || (!who && !what)) return null;
  return [{ do: "open", who, what: what ? PLACES.find(([x]) => x.test(what))?.[1] ?? "visit" : "" }];
}

// ---------- a name somewhere in the words ----------
const MR = /(?<![\p{L}'’])(?:Mrs?|MRS?|mrs|mr|Ms|Miss|MS\.|MISS)\.?\s+(?!(?:and|or)\b)(\p{L}[\p{L}\p{M}'’-]+(?:\s+\p{Lu}[\p{L}\p{M}'’-]+)?)/gu;      // whatever stands behind it is a name, also "Mrs. Long". "MS" alone is a disease
/** A word of ordinary sentences. As a name it counts only if a patient has exactly this name. */
export const ordinary = (who: string) => who.split(/\s+/).some((w) => COMMON.has(w.toLowerCase()));
// Ordinary words of questions and small jobs. Only a filter that saves searches: whether a word is a patient's name is answered by the search, never here.
// "her daughter Maria", "his wife Ann Garcia": somebody of this patient's, not another patient
const KIN = /\b(?:(?:step|grand|great-?grand)?(?:daughter|son|mother|father|mom|dad|parents?)|wife|husband|spouse|partner|brother|sister|aunt|uncle|cousin|nephew|niece|friend|neighbou?r|caregiver|aide)(?:-in-law)?,?\s+(?:is\s+|called\s+|named\s+)?\p{Lu}[\p{L}'’-]+(?:\s+\p{Lu}[\p{L}'’-]+)?/gu;
const COMMON = new Set(("a about above account add after again age ago all allergic allergies allergy also am an and any anybody anyone appointment are as ask at away back bad be because been before being below best better between bill blood book booked both bring by call called can care cataract change chart check clinic come coming concerning copy cornea could date day days did dilate dilated didn't disc do doctor does done dose drops drug drugs due during each either else ever every exam eye eyes far field fields find first follow for form found from full get getting give given glasses glaucoma go going good got had happened has have he help her here high higher highest him his history home hours how i if in injection injections insurance iop is it its just know language laser last lately latest left lens letter like list listed long look low lowest macula make many may me med medication medications medicine medicines meds message month months more morning most much must my name need needs nerve never new next no not note now number of off office on once one only open or order ordered orders other our out over owe owes owed paid pain papers patient pay payment phone photo photos plan please prescription pressure pressures print problem problems pt question read ready reason record red refill refills related report reschedule result results retina return right said saw say scan scans schedule see seen send she should show side since so some still stop stopped surgery take taken taking tasks tell test tests than that the their them then there these they thing this those time times to today told tomorrow too treated treatment treatments two under until up us use used using vision visit visits want wants was way we week weeks well went were what when where whether which while who whose why will with without work worse worst would year years yes yesterday yet you your today's " +
  "monday tuesday wednesday thursday friday saturday sunday january february march april june july august september october november december front desk technician tech biller billing nurse staff reception").split(" "));
const NEVER = /^(?:(?:today|yesterday|tomorrow|what|who|where|when|how|let|it|that|there|here|he|she|patient|pt|doctor|dr|nurse|(?:step|grand)?(?:mother|father|son|daughter)|wife|husband|brother|sister)['’]s?|mrs?|miss)\.?$/i;
const BORN = "january february march april may june july august september october november december".split(" ");
/** "Rachel Stone, October 7, 1987" -> "Rachel Stone, 10/7/1987": the form reads a birthday in numbers. */
export const inDigits = (s: string) => s.replace(new RegExp(`\\b(${BORN.join("|")}) (\\d{1,2})(?:st|nd|rd|th)?,? (\\d{4})\\b`, "i"), (_, m: string, d: string, y: string) => `${BORN.indexOf(m.toLowerCase()) + 1}/${d}/${y}`);
/** The words that may name a patient, best guess first: "Nora Examplewood", "Nora's". `sure`: only what is written like a name, by a capital inside the sentence or an 's. */
export function namesIn(words: string, sure = false): string[] {
  const out: { at: number; words: string[]; own: boolean }[] = [], t = tidy(words.replace(KIN, " ")).replace(MR, (_, x: string, at: number) => { out.push({ at: at - 1000, words: x.replace(/['’]s?$/, "").split(/\s+/), own: true }); return " , "; }); let run: { at: number; words: string[]; own: boolean } | null = null, first = true;
  for (const x of t.matchAll(/[\p{L}\p{M}][\p{L}\p{M}'’.-]*|[^\s\p{L}]+/gu)) {
    const raw = x[0].replace(/[.,;:?!]+$/, ""), own = /['’]s?$/.test(raw), w = raw.replace(/['’]s?$/, ""), is = /^\p{L}/u.test(w) && w.length > 1 && !NEVER.test(raw) && (!COMMON.has(w.toLowerCase()) || (own && /^\p{Lu}\p{Ll}/u.test(w))) && !PARTS.has(w.toLowerCase()) && (!sure || own || (!first && /^\p{Lu}\p{Ll}/u.test(w)) || (first && /^\p{Lu}\p{Ll}/u.test(w)));
    first = false;
    if (is) { run ??= { at: x.index!, words: [], own: false }; run.words.push(w); if (own) run.own = true; }
    if (!is || own || /[.;:?!]$/.test(x[0]) || run!.words.length === 3) { if (run) out.push(run); run = null; }
  }
  if (run) out.push(run);
  return [...new Set(out.sort((a, b) => Number(b.own) - Number(a.own) || b.words.length - a.words.length || a.at - b.at).map((r) => r.words.join(" ")))].slice(0, 3);
}
/** The question without the name, so that it can be asked of that patient's record: "What was Nora's last pressure?" -> "What was her last pressure?" */
export function without(words: string, who: string): string {
  const n = who.split(/\s+/).map((x) => x.replace(/[^\p{L}\p{M}'’-]/gu, "")).join("\\s+"), mr = "(?:(?:mrs?|ms|miss)\\.?\\s+)?", end = "(?![\\p{L}\\p{M}])";
  return tidy(words).replace(new RegExp(`\\s+(?:of|for)\\s+${mr}${n}${end}(?!['’])`, "iu"), "").replace(new RegExp(`(?<![\\p{L}\\p{M}])${mr}${n}['’]s?${end}`, "iu"), "her").replace(new RegExp(`(?<!\\b(?:is|was|did|does|do|has|had|with|about|on|and|can|should|how|ask|tell|call)\\s+)(?<![\\p{L}\\p{M}])${mr}${n}[\\s?.!]*$`, "iu"), "").replace(new RegExp(`(?<![\\p{L}\\p{M}])${mr}${n}${end}`, "iu"), "she").replace(/^(?:she|her)[,:]\s*/i, "").trim();
}
