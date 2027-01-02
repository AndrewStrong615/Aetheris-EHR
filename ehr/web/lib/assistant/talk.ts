// The small words of a conversation: "yes", "the second one", "no, Friday", "and Otto?", "undo that", "go back", "thanks", "how do I ...?", and "go to her insurance".
// Pure (e2e/talk_unit.mjs): which words mean what. What they refer to is known to useCommands.ts: the card that is open, and what was said last (thread.ts).
// Whole wordings only, like commands.ts. Null: these are no such words, and they go where they always went.
import type { Role } from "../api.ts";
import { DRUGS, PARTS as DRUG_WORDS } from "../speech/names.ts";
import { eyeIn, name, plainWords, when, type Eye } from "./commands.ts";

export type Verb = "add" | "send" | "open" | "check" | "start" | "cancel" | "move";
export type Talk =
  | { do: "yes"; /** "yes, add it": the action is named, so that a misheard "yes" alone never stores anything */ verb?: Verb | "it"; /** "great", "fine": praise as often as a yes, so it presses nothing */ weak?: boolean }
  | { do: "no" }
  | { do: "nth"; /** 1 = the first, -1 = the last */ n: number }
  | { do: "eye"; eye: Eye }
  | { do: "when"; day?: string; time?: string }
  | { do: "shift"; days?: number; minutes?: number }
  | { do: "other"; who: string }
  | { do: "undo" | "back" | "earlier" | "clear" | "refresh" | "signout" }
  | { do: "scroll"; to: "top" | "bottom" | "up" | "down" }
  | { do: "say"; lines: string[] }
  | { do: "how"; /** null: a question of this kind that nobody here can answer */ how: How | null }
  | { do: "part"; part: Part; who: string; /** "go to ...": only that. "show ..." may be a question about the record */ go: boolean };

// ---------- the parts of a page that can be asked for ----------
/** at: the page it stands on; "chart" = the page of the patient. find: its heading there, as it is written; on the patient list, what a row says it is (components/list/Rows.tsx `data-what`). */
export type Part = { key: string; label: string; say: RegExp; at: string; find: RegExp };
const part = (key: string, label: string, say: string, at: string, find: RegExp): Part => ({ key, label, say: new RegExp(`^(?:${say})(?: (?:section|part|box|list|area|page))?$`, "i"), at, find });
export const PARTS: Part[] = [
  part("allergies", "Allergies", "allerg(?:y|ies)", "chart", /^Allergies/), part("medications", "Medications", "med(?:ication|icine)s?|meds|drugs|drops|prescriptions", "chart", /^Medications/),
  part("problems", "Problems", "problems?|diagnos[ei]s|conditions", "chart", /^Problems/), part("treatments", "Treatments", "treatments?|injections?|lasers?|procedures?|surger(?:y|ies)", "chart", /^Treatments/),
  part("images", "Images", "images?|imaging|scans?|octs?|photos?|pictures?", "chart", /^(?:Images\b|Imaging\b)/), part("visits", "Visits", "visits|timeline|history|visit history|(?:old|earlier|previous|past) (?:visits|notes)|notes", "chart", /^(?:Visits|Timeline)$/),
  part("measurements", "Measurements", "measurements?|numbers|pressures?|eye pressures?|iops?|vision|acuity|visual acuity|trends?", "chart", /^(?:Measurements|Eye pressure over time)/), part("insurance", "Insurance", "insurances?|insurer|plan details|coverage|eligibility", "chart", /^(?:First insurer|Insurance)|, insurance|^Edit details$/),
  part("contact", "Contact details", "contact(?: details| info(?:rmation)?)?|address|demographics|details|personal details", "chart", /^Edit details$|, contact$/), part("account", "Account", "account|payments?|balance|money", "chart", /^Account/),
  part("followups", "Follow-ups", "follow[- ]?ups?|recalls?|return visits?", "chart", /^(?:Follow-ups|Recalls)/), part("open", "Still open", "open (?:items|tasks|orders|work)|(?:her|his|their) tasks|orders?", "chart", /^(?:Still open|Open items)/),
  part("calls", "Phone calls", "(?:phone )?calls|call history", "chart", /^(?:Phone calls|The patient called|Patient called)/), part("access", "Who opened this chart", "access log|who opened (?:this|the|her|his) chart|audit log", "chart", /^Who opened this chart/),
  part("lastvisit", "Last visit", "last visit(?: note)?|last plan", "chart", /^Last visit/),
  part("phones", "Patients’ calls", "(?:phone|patient|patients'|waiting|open) calls|calls that wait(?: for a doctor)?|phone list|callbacks?", "/patients", /called: “/), part("tobook", "Follow-ups to book", "follow[- ]?ups to book|(?:the )?recall list|recalls to book|return visits to book", "/patients", /return visit to book/),
  part("unread", "Unread scans", "unread (?:scans?|images?|imaging|octs?|results?)|(?:scans?|images?) to read", "/patients", /scans? to read/),
  part("hours", "Opening hours", "opening hours|clinic hours|office hours|working hours|hours", "/settings", /^Opening hours/), part("closed", "Closed days", "closed days|closing days|holidays|days? (?:off|away)|vacations?", "/settings", /^Closed days/),
  part("clinic", "Your clinic", "clinic (?:details|address|settings|name)|our address", "/settings", /^Your clinic/), part("rules", "Billing rules", "billing rules|write[- ]?off (?:limit|rules)|self[- ]pay discount", "/settings", /^Billing rules/),
  part("settings", "Settings", "(?:the )?settings|clinic setup", "/settings", /^Settings$/),
  part("password", "Change your password", "(?:change )?(?:my |your )?password|my settings|(?:my )?(?:profile|preferences)", "/sessions", /^(?:Change your password|Where you)/), part("newstaff", "Add a person", "(?:add|invite|create) (?:an? )?(?:new )?(?:staff member|person|doctor|physician|technician|biller|colleague|user|employee|account)|new (?:staff member|doctor|physician|technician|biller|colleague|user|employee|account)|(?:staff members?|staff accounts?|employees?|user accounts?)", "/staff", /^Add a person/),
];
/** The parts of an open visit, by the headings that stand on it. */
export const VISIT_PARTS: Part[] = [
  part("exam", "Exam", "exam(?:ination)?|exam fields|findings", "visit", /^Exam$/), part("plan", "Assessment & plan", "assessment(?: (?:and|&) plan)?|plan", "visit", /^Assessment (?:&|and) plan/), part("codes", "Diagnoses", "diagnos[ei]s|icd(?: codes)?|diagnosis codes?", "visit", /^Diagnoses/),
  part("orders", "Prescriptions and orders", "prescriptions?|orders?|prescriptions and orders", "visit", /^Prescriptions and orders/), part("claimcodes", "Visit and procedures", "(?:billing |visit |procedure )?codes|procedures", "visit", /^Visit and procedures/),
  part("treatments", "Treatments", "treatments|injections", "visit", /^Treatments/), part("followups", "Follow-ups", "follow[- ]?ups?", "visit", /^Follow-ups/), part("lastvisit", "Last visit", "last visit|last plan", "visit", /^Last visit/), part("open", "Still open", "open (?:items|tasks|orders)", "visit", /^Still open/),
  part("done", "Done today", "done today|today's treatments?", "visit", /^Done today/), part("dictation", "Dictation", "dictation|dictated (?:words|text)|transcript", "visit", /^Dictation/),
];

// ---------- how something is done ----------
export type How = { key: string; say: RegExp; lines: string[]; /** words that can be given to the assistant */ example?: string; path?: string; part?: string; label?: string };
const how = (key: string, say: string, lines: string[], more: Partial<How> = {}): How => ({ key, say: new RegExp(say, "i"), lines, ...more });
export const HOWS: How[] = [
  how("move", "\\b(?:move|change|reschedule|cancel)\\b.*\\b(?:appointment|booking|visit|time)|\\breschedule\\b", ["Say whose booking and the new day. I list the bookings, you press the right one."], { example: "Move Nora’s appointment to Friday" }),
  how("checkin", "\\bcheck(?:ing)?\\b.*\\bin\\b|\\barriv", ["Say who is here, or press Check in on their row of the list."], { example: "Check in Nora", path: "/patients?show=day", label: "Open the schedule" }),
  how("book", "\\b(?:book|schedule|make)\\b.*\\b(?:patient|appointment|visit|somebody|someone|follow)|\\bappointments?\\b|^book", ["Say who and when. I fill the form in, you press Book."], { example: "Book Nora next Tuesday at 10:30 for a pressure check", path: "/patients?show=day", label: "Open the schedule" }),
  how("register", "\\b(?:register|add|create|enter|new)\\b.*\\b(?:new )?(?:patient|chart)\\b", ["Say the name and birthday. The form opens filled in, and it asks if that patient is here already."], { example: "Register Maria Garcia 3/14/1950", path: "/patients", label: "Open Patients" }),
  how("allergy", "\\ballerg", ["Say what and for whom. You see the entry first, then press Add."], { example: "Add an allergy to sulfa (hives) for Nora" }),
  how("rx", "\\bprescri|\\brefill|\\border\\b", ["That happens in the visit: dictate it, or type it to me there. It becomes a line of the note, and signing sends it on."], { path: "/patients", label: "Open the patient list" }),
  how("medicine", "\\b(?:medication|medicine|drug|drop)s?\\b", ["Say what the patient takes. You see the entry first, then press Add. In a visit, a new prescription goes into the note instead."], { example: "Nora takes latanoprost at bedtime, both eyes" }),
  how("problem", "\\b(?:problem|diagnosis)\\b", ["Say what and for whom. You see the entry first, then press Add."], { example: "Add glaucoma, both eyes, to Nora’s problems" }),
  how("scan", "\\b(?:scan|image|photo|picture|oct)s?\\b", ["A technician adds them on the intake page of the visit. On the chart they stand behind Images."]),
  how("sign", "\\bsign (?:a |the |my |off )?(?:note|visit|encounter)|\\bfinish\\b.*\\b(?:visit|note)", ["In the visit press “Review & sign”. It shows everything signing does, and you sign with one press. I never sign for you."]),
  how("dictate", "\\bdictat|\\btake notes?\\b|\\bwrite (?:a |the )?note", ["Open the visit and press Dictate. What you say there is written down; I am separate from it. When you stop, the note is made from your words."]),
  how("visit", "\\b(?:start|begin|open)\\b.*\\b(?:visit|encounter|walk)", ["Say whose visit. I ask before a new one is made."], { example: "Start a visit for Nora" }),
  how("call", "\\bcall", ["Say who called and why. The words stand ready on the patient’s page, and one press sends them to the doctors."], { example: "Nora called, her right eye hurts" }),
  how("task", "\\b(?:task|message|tell|ask)\\b", ["Say whom to tell and what. You see the task first, then press Send."], { example: "Tell the front desk to call Nora about her glasses" }),
  how("settings", "\\bprices?\\b|\\bclinic(?:'s)? (?:name|address|phone|details)\\b|\\bbilling rules\\b|\\bdiscount\\b|\\bwrite[- ]?off limit\\b", ["An administrator changes that in Settings."], { part: "settings", label: "Open Settings" }),
  how("pay", "\\b(?:payment|copay|statement|bill|receipt|money)\\b", ["Payments, receipts and statements stand on the patient’s account. The front desk and the biller open it."], { example: "Open Nora’s account", path: "/balances", label: "Open Balances" }),
  how("claim", "\\bclaims?\\b", ["Every claim that needs somebody stands on the Claims page, with what is missing."], { path: "/claims", label: "Open Claims" }),
  how("join", "\\b(?:join|merge|combine|duplicate|double)\\b.*\\bcharts?\\b|\\bduplicates?\\b", ["Open one of the two charts and press “Join with another chart”. You see both side by side first."]),
  how("record", "\\bcopy\\b.*\\b(?:record|chart)|\\brecords?\\b.*\\bcopy", ["Open the chart and press “Copy of the record”."], { example: "Open a copy of Nora’s record" }),
  how("staff", "\\b(?:staff|user|colleague|doctor|technician|account)s?\\b.*|\\binvite\\b", ["An administrator does that on the Staff page. The person gets a one-time code and sets their own password."], { part: "newstaff", label: "Open Staff" }),
  how("hours", "\\b(?:hours|holiday|closed|vacation|day off|days off)\\b", ["An administrator sets opening hours, closed days and doctors’ days away in Settings."], { part: "hours", label: "Open opening hours" }),
  how("password", "\\bpassword\\b|\\bsign[- ]?in\\b", ["You change it on the Sessions page."], { part: "password", label: "Open it" }),
  how("find", "\\b(?:find|open|search|look up)\\b.*\\b(?:patient|chart|somebody|someone)", ["Say or type the name, a birthday or a phone number."], { example: "Open Nora Examplewood" }),
  how("off", "\\bturn\\b.*\\boff\\b|\\bstop you\\b|\\bhide you\\b", ["The three dots beside the box: “Turn off the assistant”."]),
];

const FIRM = "yes|yep|yeah|yup|ya|sure|correct|exactly|absolutely|ok(?:ay)?|alright|please|confirm(?:ed)?|that's (?:right|correct|it)", WEAK = "sounds good|perfect|great|good|fine|that's (?:good|fine)", YES = `(?:${FIRM}|${WEAK})`;
const DO: [RegExp, Verb | "it"][] = [[/^(?:please )?(?:add|enter|save|put|store) (?:it|that|them|this|both)(?: in| there| to the chart)?$/i, "add"], [/^(?:please )?send (?:it|that|this)(?: off| to them)?$/i, "send"], [/^(?:please )?open (?:it|that|that one|this|this one|them|her|him|the chart)$/i, "open"], [/^(?:please )?check (?:her|him|them|it) in$/i, "check"], [/^(?:please )?start (?:it|the visit|a visit)$/i, "start"], [/^(?:please )?cancel (?:it|that one|the appointment|the booking)$/i, "cancel"], [/^(?:please )?move (?:it|that|that one|her|him)$/i, "move"],
  [/^(?:please )?(?:do (?:it|that|so)|go ahead|go for it|confirm(?: it| that)?|please do|make it so|press it|book it)$/i, "it"]];
const NO = /^(?:no|nope|nah|no thanks|no thank you|never ?mind|nevermind|forget (?:it|that|about it)|(?:do not|don't)(?: (?:do|add|send|open|enter|save|store) (?:it|that|this|them))?|cancel(?: (?:it|that|this))?|stop(?: (?:it|that))?|leave it|not (?:now|that|that one|her|him|this one)|close(?: (?:it|this|that))?|(?:that's|that is) (?:not (?:it|right|her|him|the one|what i (?:meant|said))|wrong)|none(?: of (?:them|these|those))?|neither|wrong(?: (?:one|patient|person))?|discard(?: (?:it|that))?)$/i;
const NTH: [RegExp, number][] = [["first|1st|top|number one|number 1", 1], ["second|2nd|number two|number 2", 2], ["third|3rd|number three|number 3", 3], ["fourth|4th|number four|number 4", 4], ["fifth|5th|number five|number 5", 5], ["last|bottom", -1]].map(([w, n]) => [new RegExp(`^(?:the |that )?(?:${w})(?: (?:one|patient|booking|appointment|person))?$`, "i"), n as number]);
/** "no, Friday", "actually 4 pm", "make it Thursday instead" */
const FIX = /^(?:(?:no|nope|actually|sorry|wait|i mean(?:t)?|rather|better|make (?:it|that)|change (?:it|that)(?: to)?|move (?:it|that) to|let's (?:do|say|make it)|how about|what about|instead|maybe|say|it's)[\s,:.]+)+/i;
const NUM: Record<string, number> = { a: 1, an: 1, one: 1, two: 2, three: 3, four: 4, half: 0.5 }, UNIT: Record<string, number> = { minute: 1, min: 1, hour: 60, day: 1440, week: 10080 };
const GO = "open(?: up)?|go to|go back to|take me (?:back )?to|bring me (?:back )?to|jump to|scroll (?:down |up )?to|switch to|navigate to|get me to|where(?:'s| is| are| do i (?:find|see))", SHOW = "show(?: me)?|see|find|pull up|bring up|view|look at|let me see|give me";
const HIS = "her|his|their|the|this patient's|the patient's|my|our";

/** "What about timolol?", "for Medicare", "for now": what stands there is no patient. */
const NOBODY = /^(?:(?:medicare|medicaid|insurances?|insurers?|aetna|cigna|humana|vsp|eyemed|tricare|blue ?cross|free|now|sure|good|real|fun|example|instance|certain|later|lunch|surgery|me|us|you|everyone|everybody|anyone|both|once|work|school|pain|dilation|billing|money|price|cost|costs|safety|blood|sugar|pressure|vision)(?:\s+(?:card|plan|reasons?|now|please|too))?)$/i;
const drug = (s: string) => { const w = s.toLowerCase().replace(/[^\p{L}\d\s-]/gu, "").trim(); return DRUGS.some((d) => d.toLowerCase() === w) || w.split(/[\s-]+/).some((x) => DRUG_WORDS.has(x)); };

/** visit: in an open visit "order", "plan" and the like are parts of the note. role: for whom an answer is meant (the words of HOWS do not differ yet). */
export function talk(words: string, o: { today: string; visit?: boolean; role?: Role }): Talk | null {
  const raw = words.replace(/[\u2018\u2019]/g, "'").replace(/\s+/g, " ").trim().replace(/[\s.!,]+$/, ""), t = raw.replace(/\?+$/, "").trim(); if (!t || t.length > 200) return null;
  // ---- an answer
  const yes = new RegExp(`^${YES}(?:[\\s,.!]+(?=\\S)|$)`, "i"); let rest = t, said = false, firm = false, praise = false; for (let m = yes.exec(rest); m; m = rest ? yes.exec(rest) : null) { said = true; const w = m[0].replace(/[\s,.!]+$/, ""); if (new RegExp(`^(?:${WEAK})$`, "i").test(w)) praise = true; else if (!/^(?:ok(?:ay)?|alright)$/i.test(w)) firm = true; rest = rest.slice(m[0].length).trim(); }
  if (/^that(?:'s| is)? (?:one|her|him|the one|the right one)$/i.test(rest)) { said = firm = true; rest = ""; }
  if (said && !rest) return { do: "yes", ...(praise && !firm && { weak: true }) };      // "ok great" is praise, "yes, great" is a yes
  const verb = DO.find(([x]) => x.test(rest)); if (verb && (said || !/^cancel/i.test(rest))) return { do: "yes", verb: verb[1] };
  if (!said && NO.test(t)) return { do: "no" };
  const nth = NTH.find(([x]) => x.test(rest)); if (nth) return { do: "nth", n: nth[1] };
  // ---- the conversation itself
  if (/^(?:undo(?: (?:that|it|this|the last (?:one|thing|step)))?|take (?:that|it) back|(?:that|it) was (?:a mistake|wrong|an accident)|i (?:didn't|did not) mean (?:that|to do that)|revert(?: (?:that|it))?|remove (?:that|it) again|take (?:that|it) off again)$/i.test(t)) return { do: "undo" };
  if (/^(?:(?:please )?(?:go |take me |bring me )?back|(?:go |take me |bring me )?(?:back )?to (?:the )?(?:previous|last) (?:page|screen)|(?:go |take me )?back to where i was|(?:the )?previous page)(?: please)?$/i.test(t)) return { do: "back" };
  if (/^(?:show (?:me )?(?:the |our )?(?:conversation|chat)|what (?:did|have) (?:i|we) (?:just )?(?:ask(?:ed)?|said|say|talk(?:ed)? about|do|done)(?: (?:you|before|so far|last|earlier|today))*|what did you (?:say|do|answer)(?: (?:before|last))?|(?:please )?(?:say|repeat) (?:that|it)(?: again)?|come again|what was that)$/i.test(t)) return { do: "earlier" };
  if (/^(?:(?:clear|delete|forget|erase|reset) (?:the |this |our )?(?:conversation|chat|history of this chat)|start over|(?:start (?:a )?)?new (?:conversation|chat)|forget everything)$/i.test(t)) return { do: "clear" };
  if (/^(?:refresh|reload|update)(?: (?:the |this )?page)?$/i.test(t) && !/^update$/i.test(t)) return { do: "refresh" };
  if (/^(?:please )?(?:sign|log)(?: me)? ?(?:out|off)$/i.test(t)) return { do: "signout" };
  let m = /^(?:please )?(?:scroll|go|jump|take me)(?: (?:back|all the way))? (?:to (?:the )?)?(top|bottom|end|up|down)(?: of (?:the|this) page)?$/i.exec(t) ?? /^page (up|down)$/i.exec(t); if (m) return { do: "scroll", to: (m[1].toLowerCase() === "end" ? "bottom" : m[1].toLowerCase()) as "top" };
  // ---- small talk
  if (/^(?:hi|hello|hey|good (?:morning|afternoon|evening)|hi there|hello there|hey there)(?:[\s,]+(?:assistant|claude|there))?$/i.test(t)) return { do: "say", lines: ["Hello. What can I do for you?"] };
  if (/^(?:(?:ok(?:ay)?|great|perfect|good),? )?(?:thanks|thank you|thx|cheers|many thanks)(?: (?:a lot|so much|very much|you))?$|^(?:good job|well done|nice(?: work)?|awesome|cool|got it|that's all|i'm done|all good)$/i.test(t)) return { do: "say", lines: ["You’re welcome."] };
  if (/^how are you(?: doing)?(?: today)?$/i.test(t)) return { do: "say", lines: ["Ready when you are."] };
  if (/^(?:who|what) are you$|^are you (?:an? |the )?(?:real |live )?(?:ai|robot|bot|human|person|claude|chat ?gpt|computer|listening|there)$|^(?:do you|can you) (?:understand|learn|think)(?: (?:me|this|that|it|english|everything|anything|things|new things|for yourself|by yourself))?$/i.test(t)) return { do: "say", lines: ["I am the assistant of this EHR. I open patients and pages, fill in forms, add to charts and look things up in the record.", "I know many wordings, not every sentence. I store nothing before you say so, and what you tell me stays in this EHR."] };

  // ---- a part of the page, or how something is done
  const visit = !!o.visit, plain = plainWords(t);
  if ((m = new RegExp(`^(${GO}|${SHOW}) (?:(${HIS}) |(\\S.*?)'s? )?(\\S.*?)(?: (?:of|for) (\\S.*))?$`, "i").exec(plain)) || (m = /^()()()(change (?:my |your )?password|(?:add|invite|create) (?:an? )?(?:new )?(?:staff member|colleague|user|employee|doctor|technician))()$/i.exec(plain))) {
    const what = m[4], p = (visit ? VISIT_PARTS : PARTS).find((x) => x.say.test(what) || x.say.test(`${m![2] ?? ""} ${what}`.trim())), who = m[3] || m[5] ? name(m[3] || m[5]) : ""; const go = !m[1] || new RegExp(`^(?:${GO})$`, "i").test(m[1]);
    // in a visit "show the treatments" and "where is the tumor" are questions about the record
    if (p && who !== null && !(who && p.at !== "chart") && (!visit || (go && !/^(?:where|open)/i.test(m[1])))) return { do: "part", part: p, who, go };
  }
  if ((m = /^(?:how (?:do|can|would|should|could) (?:i|you|we|one)|how to|where (?:do|can|should) (?:i|we)|where(?:'s| is| are)|show me how(?: to| i)?|is there a way to|what's the way to|teach me(?: how)? to) (.+)$/i.exec(plain))) {
    const h = HOWS.find((x) => x.say.test(m![1]) && !(x.key === "staff" && /^where(?:'s| is| are)/i.test(plain)));      // "Where is the doctor?" is no question about accounts
    if (/^where(?:'s| is| are)/i.test(plain) || visit) return h && !/\b(?:her|his|she|he|patient's)\b/i.test(m[1]) && !visit ? { do: "how", how: h } : null;
    return { do: "how", how: h ?? null };
  }
  if (visit) return null;
  if (/^(?:sign|finish|complete|close)(?: off)? (?:the |my |her |his |this )?(?:note|visit|encounter)$/i.test(plain)) return { do: "how", how: HOWS.find((x) => x.key === "sign")! };

  // ---- the same once more, for another day or somebody else
  const fixed = t.replace(FIX, "").replace(/[\s,]+(?:instead|rather|then|please|better)$/i, "").trim(), w = when(fixed, o.today); if (!w.rest && (w.day || w.time)) return { do: "when", ...(w.day && { day: w.day }), ...(w.time && { time: w.time }) };
  if ((m = /^(?:make it |move it )?(an?|one|two|three|four|half an?|\d{1,2}) (minute|min|hour|day|week)s? (later|earlier|sooner)$/i.exec(fixed))) { const k = /^half/i.test(m[1]) ? 0.5 : NUM[m[1].toLowerCase()] ?? Number(m[1]), min = k * UNIT[m[2].toLowerCase()] * (/later/i.test(m[3]) ? 1 : -1); return Math.abs(min) >= 1440 ? { do: "shift", days: min / 1440 } : { do: "shift", minutes: min }; }
  const { eye, rest: none } = eyeIn(fixed); if (eye !== "NA" && !none.replace(/^(?:the|in|for)$/i, "").trim()) return { do: "eye", eye };
  m = /^(?:and |also |now |then |ok(?:ay)?,? |no,? |sorry,? |actually,? )*(?:and|what about|how about|(?:do )?the same (?:for|with)|same (?:thing )?(?:for|with)|now(?: for)?|also (?:for)?|for|i mean(?:t)?|not \S+,? (?:but )?)\s+(?:for |with |the one of )?(\S.*?)(?:,? (?:too|instead|as well|now))?$/i.exec(t);
  if (m) { const who = name(m[1]); if (who && /\p{L}{2}/u.test(who) && !NOBODY.test(who) && !drug(who)) return { do: "other", who }; }
  return null;
}

/** The rows a few words fit: "born 1950", "the one from March", "Maria", "3/14/1950". Null = these words say nothing about the rows. */
export function narrow<T extends { first_name: string; last_name: string; dob?: string; phone?: string | null }>(rows: T[], words: string): T[] | null {
  const t = words.toLowerCase().replace(/[\u2019]/g, "'").replace(/^(?:the one |the |that is |it's |i mean |no,? |yes,? )*(?:who (?:is|was) |with (?:the )?(?:birthday |phone(?: number)? )?|called |named )?/i, "").replace(/\b(?:born|in|on|birthday|dob|from|one|patient|please|ending)\b|[.,?!]/g, " ").split(/\s+/).filter(Boolean); if (!t.length || t.length > 4) return null;
  const fits = (r: T, w: string) => { const [y, mo, d] = (r.dob ?? "").slice(0, 10).split("-"), names = `${r.first_name} ${r.last_name}`.toLowerCase().split(/[\s-]+/); return names.includes(w) || (/^\d{4}$/.test(w) && (w === y || (r.phone ?? "").replace(/\D/g, "").endsWith(w))) || (/^\d{1,2}\/\d{1,2}(?:\/\d{2,4})?$/.test(w) && (([a, b, c]) => +a === +mo && +b === +d && (!c || y.endsWith(c)))(w.split("/"))); };
  const got = rows.filter((r) => t.every((w) => fits(r, w))); return got.length ? got : null;
}

/** "open scedule": a page or part whose name is nearly this. Only offered, never opened by itself, when a patient might be meant. */
export function nearly(words: string, names: readonly string[]): string | null {
  const w = words.toLowerCase().trim(); if (w.length < 5) return null;
  const far = (a: string, b: string) => { let row = [...Array(b.length + 1).keys()]; for (let i = 1; i <= a.length; i++) { const next = [i]; for (let j = 1; j <= b.length; j++) next[j] = Math.min(row[j] + 1, next[j - 1] + 1, row[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1)); row = next; } return row[b.length]; };
  const [best] = names.map((x) => [far(w, x.toLowerCase()), x] as const).sort((a, b) => a[0] - b[0]); return best && best[0] > 0 && best[0] <= (w.length > 7 ? 2 : 1) + (w[0] === best[1][0].toLowerCase() && w.length > 5 ? 1 : 0) && best[0] < w.length / 3 ? best[1] : null;
}

/** "Dr. Kim is waiting", "The nurse can't come Friday": no patient. */
const STAFF = /^(?:the |our |my )?(?:dr\b|doctor|prof\b|nurse|tech\b|technician|interpreter|driver|daughter|son|wife|husband|mother|father|family|everyone|everybody|somebody|someone|nobody)/i;
/** Everyday ways to ask for what commands.ts knows, turned into its words. Tried only when the words themselves are no command, and only outside a visit. */
export function reword(s: string, today: string): string | null {
  const N = "(\\S.*?)"; let m: RegExpExecArray | null; const who = (x: string) => name(x) !== null && !STAFF.test(x.trim()), x = (re: string) => (m = new RegExp(`^${re}$`, "i").exec(s));
  if (x(`${N} (?:needs|wants|would like|should (?:have|get)|is due for|asks? for|has to have|gets)(?: to (?:make|book|schedule|have|get))? (?:an? |another |the )?(?:new |next )?(?:follow[- ]?up )?(?:appointment|appt|booking|slot|visit|follow[- ]?up)\\b(.*)`) && who(m![1])) return `book ${m![1]}${m![2]}`;
  if (x(`(?:can|could|would) ${N} (?:come|be seen|be booked|get)(?: (?:in|back|by|over|here))?((?: (?:on|at|next|this|in|for|today|tomorrow|${"mon|tues|wednes|thurs|fri|satur|sun"})).*)`) && who(m![1]) && when(m![2], today).day) return `book ${m![1]}${m![2]}`;
  if (x(`(?:put|pencil|fit|squeeze|slot|get) ${N} (?:down|in)(?: (?:for|on))?( .+)`) && who(m![1])) { const w = when(m![2], today); if (w.day || w.time) return `book ${m![1]}${m![2]}`; }
  if (x(`${N} (?:can't|cannot|can not|won't|will not|isn't able to|is not able to)(?: be able to)? (?:make it|come|be here|be there|keep (?:the|her|his|their) (?:appointment|booking)|make (?:the|her|his|their) (?:appointment|booking))\\b.*`) && who(m![1])) return `move ${m![1]}'s appointment`;
  if (x(`${N} (?:wants|needs|would like|has|asked|asks|is asking) to (?:reschedule|come (?:later|earlier|another (?:day|time)|on another day)|(?:move|change) (?:the|her|his|their) (?:appointment|booking|visit|time))(?: (?:to|until|for) (.+))?`) && who(m![1])) return `move ${m![1]}'s appointment${m![2] ? ` to ${m![2]}` : ""}`;
  if (x(`${N} (?:wants|needs|would like|has|asked|called) to cancel(?: (?:the|her|his|their) (?:appointment|booking|visit))?`) && who(m![1])) return `cancel ${m![1]}'s appointment`;
  if (x(`${N} is (?:in the (?:waiting room|lobby|clinic|office)|waiting|checked in|out front)(?: now)?`) && who(m![1])) return `check in ${m![1]}`;
  if (x(`(?:there(?:'s| is)|we have|i have|we've got) (?:an? )?new patient(?:[\\s,:]+(?:named |called )?${N})?`) || x(`add ${N} as (?:an? )?(?:new )?patient`)) return `register ${m![1] ?? "a new patient"}`.replace(/^register a new/, "register new");
  if (x(`(?:message|notify|text|page|email|write(?: to)?|alert) (?:the |our |my )?(front desk|front office|receptionist|reception|desk|office|technicians?|techs?|nurse|billers?|billing|doctors?|provider|physician)(?: know)?(?: (?:that|to|about))?[\\s,:]+(.+)`)) return `tell the ${m![1]} ${m![2]}`;
  if (x(`(?:let me )?(?:see|look at|take a look at|have a look at|view|give me|get me|get|bring me to|take me (?:back )?to|navigate to|bring me back to|pull|display|load|bring me|where(?:'s| is)|move (?:over )?to|over to)(?: up)? ${N}(?: up| open)?`) && !when(m![1], today).time) return `open ${m![1]}`;
  if (x(`show(?: me)? (next week|this week|today|tomorrow|(?:next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day)`) || x(`what does (.+?) look like`)) return `open ${m![1]}'s schedule`;
  if (x(`(?:open|show(?: me)?|see) (?:the |all |my )*((?:unpaid|rejected|denied|late|open|unsent|failed|new) claims|claims that .+)`)) return "open claims";
  return null;
}
