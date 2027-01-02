// What kind of visit is booked, and so how long it takes. Guessed from the reason, so that nobody has to choose; a person can change it in the form.
// The lengths come from the server with the opening hours (backend/app/hours.py TYPES, and the clinic's own from the Settings page).
import type { Hours } from "@/lib/hours";

export const KINDS = { "follow-up": "Follow-up", new: "New patient", injection: "Injection", laser: "Laser", "post-op": "After surgery", testing: "Tests only", glasses: "Glasses or contact lenses" } as const;
export type Kind = keyof typeof KINDS;

export const DRUGS = "eylea|avastin|lucentis|vabysmo|beovu|byooviz|cimerli|pavblu|susvimo|syfovre|izervay|ozurdex|iluvien|triesence|aflibercept|bevacizumab|ranibizumab|faricimab|brolucizumab|pegcetacoplan|avacincaptad|ivt|shots?";
const TEST = "visual fields?|fields?|[hv]vf|hvf 24-2|24-2|10-2|oct|scans?|macula|optic|nerves?|disc|fundus|photos?|photographs?|pictures?|topography|biometry|a-?scan|b-?scan|ultrasound|pachymetry|gonioscopy|angiography|fa|icg|tests?|testing|only";
const SMALL = "and|of|the|for|with|both|right|left|eyes?|o[dsu]|repeat|visit|,|\\+|&|/|-|\\.";
const ALL_TESTS = new RegExp(`^(?=.*\\b(?:${TEST})\\b)(?:\\s*(?:${TEST}|${SMALL})(?![\\w]))+\\s*$`, "i");

export const TROUBLE = /\b(?:pain\w*|hurt\w*|sore|ache\w*|aching|red|redness|worse\w*|blurr?\w*|sudden\w*|loss|lost|can'?t see|cannot see|flash\w*|floaters?|curtain|shadow|discharge|pus|swollen|swelling|burn\w*|splash\w*|chemical\w*|trauma|injur\w*|hit|scratch\w*|ulcers?|infect\w*|bleed\w*|double vision|conjunctival injection)\b/;
/** fresh: registered a moment ago, so nobody has seen them here. When nothing fits it is a follow-up: as long as any visit with that doctor. */
export function kindOf(reason: string | null | undefined, fresh = false): Kind {
  const r = (reason ?? "").toLowerCase(), has = (re: RegExp) => re.test(r);
  if (/^referr(?:ed by|al)\b/.test(r)) fresh = true;      // another doctor sent them (a paper that was filed): a first look, as long as a new patient's
  // a complaint is no routine visit, whatever it came after: the usual length, and never kept waiting like the next injection
  if (!fresh && !has(/\bnew (?:patient|pt)\b/) && has(TROUBLE)) return "follow-up";
  const shot = has(new RegExp(`\\binjections?\\b|\\bintravitreal\\b|\\banti-?vegf\\b|\\b(?:${DRUGS})\\b`)) && !has(/\b(?:no|after|since|without)\b[^,;.]*\binjections?\b/);
  if (!shot && has(/\bpost[- ]?op(?:erative)?\b|\bafter (?:the |her |his |their )?(?:\w+ )?(?:surgery|operation)\b/)) return "post-op";
  if (fresh || has(/\bnew (?:patient|pt)\b/)) return "new";
  if (shot) return "injection";
  if (has(/\blaser\b|\b(?:slt|lpi|prp|yag)\b|\biridotomy\b|\btrabeculoplasty\b|\bcapsulotomy\b/) && !has(/\b(?:after|since|post|s\/p|status post)\b[^,;.]*\b(?:laser|slt|lpi|prp|yag|iridotomy|trabeculoplasty|capsulotomy)\b/)) return "laser";
  if (ALL_TESTS.test(r)) return "testing";
  if (has(/\bglasses\b|\brefraction\b|\bcontact lens(?:es)? (?:fitting|fit|check|exam|prescription)\b|\bcontacts\b/)) return "glasses";
  return "follow-up";
}

/** What the booking form knows about the length of this visit, given to every rule of lib/hours.ts. */
export const lasting = <H extends Hours>(h: H, kind: Kind): H => ({ ...h, takes: h.types?.[kind] ?? undefined });
/** What a booking is about, in a few words: the reason as it was typed, else its kind. */
export const aboutOf = (a: { reason?: string | null; visit_type?: string | null }) => a.reason || (a.visit_type && KINDS[a.visit_type as Kind]) || "visit";
