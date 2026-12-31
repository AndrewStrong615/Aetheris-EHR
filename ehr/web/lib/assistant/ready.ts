// "Get me ready for today": one line per patient of the day, with what is new, what is open and which test is not on file (backend/app/get_ready.py finds it).
//   readyAsk(words, day, alone) = is it asked, and for which day? Whole known wordings only: "get me ready for surgery" and "prep the left eye" are something else.
//   readyAnswer(answer, …)      = the same as an answer about the clinic (clinic.ts): the count names nobody, the patients stand in `rows`.
// It repeats what the server found and adds no word of its own about anybody: not who is worst, not what to do first, not "nothing has changed".
import { clock, dateWords } from "../time.ts";

export type Part = { label: string; items: string[]; more: number };
type Found = { patient_id: string; encounter_id: string | null; times: string[]; came: boolean; name: string; reason: string | null; note_started: boolean; /** "left before being seen", with something the doctor still has to look at */ left?: boolean; last: { on: string; by: string | null } | null; parts: Part[] };
export type Ready = { day: string; signed: number; rows: Found[] };

const EACH = "(?:today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)";
// ANY = several patients whoever is on the screen; "the schedule", "the list" or "the visits" may be this patient's (a drop schedule), so they need "my" or a day while a record is open
const ANY = "(?:clinic(?: day)?|patients|day|charts)", LIST = "(?:clinic(?: day)?|patients|schedule|list|day|appointments|visits|charts)", HALF = "(?:morning|afternoon)";
let forms: { any: RegExp[]; alone: RegExp[]; when: string } | null = null;
/** `when` = the days clinic.ts understands ("today", "next tuesday", "in 3 days"), a group named "day" is put around it. */
function build(when: string) {
  if (forms?.when === when) return forms;
  let k = 0; const day = () => `(?<day${++k}>${when})`, days = () => `(?<day${++k}>${EACH})s`;
  const later = () => `(?: (?:on |for )?${day()}(?: ${HALF})?| here ${day()}| (?:this )?${HALF})?`;
  // what one gets ready for: a day, a list of a day, the clinic. loose: also "the visits", where the verb already says that it is about the doctor's day, or no record is open
  const what = (loose = true) => `(?:${day()}(?: ${HALF})?|${days()} ${HALF}?(?: ?${LIST})?|(?:(?:the|my|this|a) )?(?:${day()}|${HALF}) ${LIST}|(?:all )?(?:of )?(?:(?:my|this) )?(?:${LIST}|${HALF}|work)${later()}|(?:the )?(?:${loose ? LIST : ANY}|${HALF})${later()}|(?:the )?${LIST} (?:on |for )?${day()}|(?:the )?rest of (?:the day|${day()}))`;
  const mine = (loose = false) => `(?:${days()} (?:clinic |booked )?${LIST}|(?:all )?(?:(?:of )?my |the )?(?:clinic |booked )?(?:patients|people|charts)(?: i (?:have|see|will see|am seeing))?(?: (?:on |for |booked |booked for )?${day()})|my (?:clinic |booked )?(?:patients|charts)|(?:the|my) (?:day|clinic(?: day)?)${later()}|my (?:schedule|list|appointments|visits)${later()}|the (?:schedule|list|appointments|visits)${loose ? later() : ` (?:on |for )?${day()}`})`;
  const re = (s: string) => new RegExp(`^${s}$`), READY = "(?:ready|redy|read|set|set up|prepared|prepped|up to speed)";      // "get me read for today" is how it is heard at times
  // about something of the day's: the same words with "the visits" or "today" alone may ask about the patient on the screen
  const told = (loose: boolean) => { const w = () => loose ? what() : `(?!${when}$)${what(false)}`, m = () => mine(loose); return [
    re(`brief me (?:for|on|about) ${loose ? what() : what(false)}`), re(`(?:prep|prepare|pre chart|prechart) ${m()}`), re(`catch me up (?:on|about|for|with) ${m()}`), re(`(?:bring|get) me up to (?:speed|date) (?:on|about|with) ${m()}`),
    re(`(?:let us |lets |let s )?(?:(?:walk|run|take) me through|run (?:through|down)|go (?:over|through)|review|summarize|preview) ${m()}`), re(`tell me about ${m()}`), re(`about ${m()}`), re(`what is up with ${m()}`),
    re(`what (?:(?:do|should) )?i (?:need to |have to |want to |should )?know (?:for|about|before|on) ${loose ? what() : what(false)}`), re(`(?:is there )?anything (?:that )?i (?:should|need to|have to) know (?:for|about|before) ${loose ? what() : what(false)}`),
    re(`what (?:should|do) i (?:need to |have to )?(?:prepare|get ready) for ${loose ? what() : what(false)}`),
    re(`(?:what is|what|anything|is there anything|whats|what has|has anything) (?:new|open|still open|new or open|new and open|going on|pending|outstanding|changed)(?: (?:with|for|about|on))? ${m()}`), re(`(?:(?:which|what) tests? (?:is|are) missing|(?:which|what) missing tests?) for ${m()}`),
    ...(loose ? [re(`(?:catch me up|get me up to speed|bring me up to speed) on ${what()}`), re(`(?:(?:walk|run|take) me through|go (?:over|through)|preview|summarize) ${w()}`)] : [])]; };
  const RUN = "(?:brief|briefing|run ?down|overview|summary|heads up)";
  forms = { when, any: [
    re(`(?:get|make|have) me (?:all )?${READY} (?:for|to see) ${what()}`), re(`get me up to speed on (?:${day()}|the day|my day)`), re(`set me up for ${what()}`), re(`catch me up for ${what()}`), re(`(?:get|make) (?:me|my (?:clinic|day)|the clinic|everything) ready for ${what()}`), re(`get (?:my (?:day|clinic|patients)|${days()} (?:patients|clinic)) ready`),
    re(`help me (?:to )?(?:get ready|prepare|prep) for ${what()}`), re(`(?:prep|prepare) me (?:for|on|about) ${what()}`), re(`(?:i am |i m )?(?:getting ready|preparing|prepping) for ${what()}`), re(`(?:i (?:want|need|have) to |let us |lets |let s |let me )(?:get ready|be ready|prepare|prep) for ${what()}`),
    re(`(?:prep|prepare|get ready) for ${what()}`), re(`(?:chart prep|pre charting|precharting|clinic prep)(?: for ${what()})?`),
    re(`(?:(?:the|my|a|our) )?(?:quick )?(?:morning|daily|clinic|pre clinic|day) (?:brief|briefing|huddle|prep|preparation|run ?down)(?: for ${what()})?`), re(`(?:(?:a|the) )?(?:quick )?(?:brief|briefing) (?:for|on) ${what()}`), re(`(?:(?:a|the|an) )?(?:quick )?${RUN} (?:of|on|for) (?:${days()} (?:clinic|patients)|(?:all )?my (?:patients|day|clinic)(?: ${day()})?)`), re(`(?:a|the) (?:quick )?run ?down (?:of|on|for) ${day()}`), re(`${days()} patients at a glance`),
    re(`(?:which|what)(?: of)?(?: my| the)? (?:patients ${day()}|${days()} patients) (?:have (?:something|anything) (?:new|open)|(?:are|is) missing (?:a |any )?tests?|have (?:a |any )?(?:missing|open|unread|pending) (?:tests?|orders?|results?|scans?))`),
    re(`(?:who|which(?: of)?(?: my)? patients)(?: is| are) missing (?:a |any )?tests? ${day()}`), ...told(false),
  ], alone: [...told(true), re("(?:get|make) me (?:ready|prepared|prepped)"), re("(?:prep|prepare|brief) me"), re("(?:start|begin) (?:my|the) (?:day|clinic)"), re("huddle"), re("what is new(?: today)?"), re(`(?:which|what) tests? (?:is|are) missing ${day()}`), re(`what (?:do|should) i (?:need to |have to )?know(?: ${day()}| before i start)?`), re("(?:is there )?anything i (?:should|need to) know(?: today| before i start)?"), re(`(?:an? |the )?(?:quick )?${RUN} (?:of|on|for) ${day()}`)] };
  return forms;
}
/** `s` = the words as clinic.ts flattens them. alone: no patient's record is open. Null: something else is meant. half: one half of a day was named, the list holds the whole day. */
export function readyAsk(s: string, when: string, alone = false): { kind: "ready"; day: string; half?: true } | null {
  const f = build(when), t = s.replace(/^good (?:morning|afternoon|evening) (?=\S)/, "").replace(/\b(?:the )?day after tomorrow\b/, "in two days");
  for (const re of alone ? [...f.any, ...f.alone] : f.any) { const m = re.exec(t); if (m) return { kind: "ready", day: Object.entries(m.groups ?? {}).find(([, v]) => v)?.[1] ?? "today", ...(/\b(?:morning|afternoon) (?!brief|huddle|prep|run)|\b(?:morning|afternoon)$/.test(t) && { half: true as const }) }; }
  return null;
}

const n = (k: number, one: string, more: string) => `${k} ${k === 1 ? one : more}`;
/** `on` = the day in words; null = today. */
export function readyAnswer(a: Ready, on: string | null, half = false) {
  const LOOK = "Please look", left = a.rows.filter((r) => r.left).length, all = a.rows.filter((r) => !r.left), some = all.filter((r) => r.parts.some((p) => p.label !== LOOK)).length, look = a.rows.filter((r) => r.parts.some((p) => p.label === LOOK)).length, day = on ?? "today", went = a.signed > 0 && `${n(a.signed, "visit is", "visits are")} signed already and not in here.`;
  return {
    line: all.length ? `${n(all.length, "patient of yours", "patients of yours")} ${on ? `on ${day}` : a.signed ? "still to see today" : "today"}, ${some ? `${some === all.length ? (some === 1 ? "" : "all ") : `${some} `}with something new or open` : "nothing found to list for them"}.` : a.signed || left ? `Nobody is left to see ${on ? `on ${day}` : "today"}.` : `Nobody is booked with you ${on ? `on ${day}` : "today"}.`,
    rows: a.rows.map((r) => ({ key: r.patient_id, when: r.times.map(clock).join(", "), name: r.name, href: r.encounter_id ? `/visit?id=${r.encounter_id}` : `/patient?id=${r.patient_id}`, parts: r.parts,
      text: r.reason || "no reason given", tag: [r.last ? `last visit ${dateWords(r.last.on)}${r.last.by ? ` (${r.last.by})` : ""}` : r.parts.some((p) => p.label === "Please look") ? "" : "no signed visit here", r.left ? "left before being seen" : r.came && "not on the schedule", r.note_started && "note begun"].filter(Boolean).join(" · ") || undefined })),
    notes: [left > 0 && `${n(left, "patient", "patients")} left before being seen and ${left === 1 ? "is" : "are"} still in the list.`, look > 0 && `Please look: the chart of ${n(look, "patient", "patients")} could not be shown in full.`, half && a.rows.length > 0 && "This is the whole day, not only the morning or the afternoon.", a.rows.length > 0 && "Looked at since the last signed visit: calls, scans and reports, missed appointments, lists, corrected visits, open work, and tests on file for a drug or disease on the list. What stands only in the words of a note is not in here, and a patient without a line may still have something there.", went],
  };
}
