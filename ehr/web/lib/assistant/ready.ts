// "Get me ready for today": one line per patient of the day, with what is new, what is open and which test is not on file (backend/app/get_ready.py finds it).
//   readyAsk(words, day, alone) = is it asked, and for which day? Whole known wordings only: "get me ready for surgery" and "prep the left eye" are something else.
//   readyAnswer(answer, …)      = the same as an answer about the clinic (clinic.ts): the count names nobody, the patients stand in `rows`.
// It repeats what the server found and adds no word of its own about anybody: not who is worst, not what to do first, not "nothing has changed".
import { clock, dateWords } from "../time.ts";

export type Part = { label: string; items: string[]; more: number };
type Found = { patient_id: string; encounter_id: string | null; times: string[]; came: boolean; name: string; reason: string | null; note_started: boolean; last: { on: string; by: string | null } | null; parts: Part[] };
export type Ready = { day: string; signed: number; rows: Found[] };

const EACH = "(?:today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)";
const LIST = "(?:clinic(?: day)?|patients|schedule|list|day|appointments|visits)", HALF = "(?:morning|afternoon)";
let forms: { any: RegExp[]; alone: RegExp[]; when: string } | null = null;
/** `when` = the days clinic.ts understands ("today", "next tuesday", "in 3 days"), a group named "day" is put around it. */
function build(when: string) {
  if (forms?.when === when) return forms;
  let k = 0; const day = () => `(?<day${++k}>${when})`, days = () => `(?<day${++k}>${EACH})s`;
  const what = () => `(?:${day()}(?: ${HALF})?|${days()} ${HALF}?(?: ?${LIST})?|(?:(?:the|my|this) )?(?:${LIST}|${HALF}|work)(?: (?:on |for )?${day()}| here ${day()})?)`;
  const mine = () => `(?:${days()} (?:clinic |booked )?${LIST}|(?:all )?(?:(?:of )?my |the )?(?:clinic |booked )?(?:patients|people)(?: i (?:have|see|will see|am seeing))?(?: (?:on |for |booked |booked for )?${day()})|(?:the|my) (?:day|clinic(?: day)?|schedule)(?: (?:on |for )?${day()})?)`;
  const re = (s: string) => new RegExp(`^${s}$`);
  forms = { when, any: [
    re(`(?:get|make|have) me (?:all )?(?:ready|set|set up|prepared|prepped|up to speed) for ${what()}`), re(`(?:get|make) (?:me|my clinic|the clinic|everything) ready for ${what()}`),
    re(`help me (?:to )?(?:get ready|prepare|prep) for ${what()}`), re(`(?:prep|prepare|brief) me (?:for|on|about) ${what()}`), re(`(?:i am |i m )?(?:getting ready|preparing|prepping) for ${what()}`), re(`(?:i (?:want|need|have) to |let us |lets |let me )(?:get ready|prepare|prep) for ${what()}`),
    re(`(?:prep|prepare|get ready) for ${what()}`), re(`(?:prep|prepare|pre chart|prechart) ${mine()}`), re(`(?:chart prep|pre charting|precharting|clinic prep)(?: for ${what()})?`),
    re(`catch me up (?:on|about|for|with) ${mine()}`), re(`(?:(?:walk|run|take) me through|run (?:through|down)|go (?:over|through)|review) ${mine()}`),
    re(`(?:(?:the|my|a|our) )?(?:quick )?(?:morning|daily|clinic|pre clinic|day) (?:brief|briefing|huddle|prep|preparation|run ?down)(?: for ${what()})?`), re(`(?:brief|briefing) (?:for|on) ${what()}`), re(`(?:(?:a|the) )?(?:quick )?(?:run ?down|overview|summary) (?:of|on|for) (?:${days()} (?:clinic|patients)|my patients ${day()})`), re(`${days()} patients at a glance`), re(`tell me about ${mine()}`), re(`about ${mine()}`), re(`what is up with ${mine()}`),
    re(`what (?:do|should) i (?:need to |have to |want to )?know (?:for|about|before|on) ${what()}`), re(`what (?:should|do) i (?:need to |have to )?(?:prepare|get ready) for ${what()}`),
    re(`(?:what is|what|anything|is there anything|whats) (?:new|open|still open|new or open|new and open|going on)(?: (?:with|for|about|on))? ${mine()}`),
    re(`(?:which|what)(?: of)?(?: my| the)? patients ${day()} (?:have (?:something|anything) (?:new|open)|(?:are|is) missing (?:a |any )?tests?|have (?:a |any )?(?:missing|open) (?:tests?|orders?|results?))`),
    re(`(?:who|which(?: of)?(?: my)? patients)(?: is| are) missing (?:a |any )?tests? ${day()}`), re(`(?:which|what) tests? (?:is|are) missing (?:${day()}|for ${mine()})`),
  ], alone: [re("(?:get|make) me (?:ready|prepared|prepped)"), re("(?:prep|prepare|brief) me"), re("(?:start|begin) (?:my|the) (?:day|clinic)"), re("huddle"), re("what is new(?: today)?")] };
  return forms;
}
/** `s` = the words as clinic.ts flattens them. alone: no patient's record is open. Null: something else is meant. */
export function readyAsk(s: string, when: string, alone = false): { kind: "ready"; day: string } | null {
  const f = build(when);
  for (const re of alone ? [...f.any, ...f.alone] : f.any) { const m = re.exec(s); if (m) return { kind: "ready", day: Object.entries(m.groups ?? {}).find(([, v]) => v)?.[1] ?? "today" }; }
  return null;
}

const n = (k: number, one: string, more: string) => `${k} ${k === 1 ? one : more}`;
/** `on` = the day in words; null = today. */
export function readyAnswer(a: Ready, on: string | null) {
  const some = a.rows.filter((r) => r.parts.length).length, day = on ?? "today", went = a.signed > 0 && `${n(a.signed, "visit is", "visits are")} signed already and not in here.`;
  return {
    line: a.rows.length ? `${n(a.rows.length, "patient of yours", "patients of yours")} ${on ? `on ${day}` : a.signed ? "still to see today" : "today"}, ${some ? `${some === a.rows.length ? (some === 1 ? "" : "all ") : `${some} `}with something new or open` : "nothing found to list for them"}.` : a.signed ? `Everybody booked with you ${on ? `on ${day}` : "today"} has a signed visit.` : `Nobody is booked with you ${on ? `on ${day}` : "today"}.`,
    rows: a.rows.map((r) => ({ key: r.patient_id, when: r.times.map(clock).join(", "), name: r.name, href: r.encounter_id ? `/visit?id=${r.encounter_id}` : `/patient?id=${r.patient_id}`, parts: r.parts,
      text: r.reason || "no reason given", tag: [r.last ? `last visit ${dateWords(r.last.on)}${r.last.by ? ` (${r.last.by})` : ""}` : r.parts.some((p) => p.label === "Please look") ? "" : "no signed visit here", r.came && "not on the schedule", r.note_started && "note begun"].filter(Boolean).join(" · ") || undefined })),
    notes: [a.rows.length > 0 && "Looked at since the last signed visit: calls, scans and reports, missed appointments, lists, open work, and tests on file for a drug or disease on the list. What stands only in the words of a note is not in here, and a patient without a line may still have something there.", a.rows.length > 0 && went],
  };
}
