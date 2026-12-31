// An injection into the eye is about to be signed and nobody filled in that eye's vision today: chart audits find exactly this (no vision beside the injection).
// One quiet line in the signing window (components/encounter/Actions.tsx), with the last vision and the last injection of that eye beside it.
// Pure (e2e/injection_chart_unit.mjs). It reads the rows the visit page has anyway: the server's `context()`, which come from the same signed tables as the insurer's sheet
// (backend/app/papers.py). It says which box is empty, never that somebody forgot something; it judges nothing, gives no advice and holds nothing up.
import type { Note } from "./model";
import { byEye, daysBetween, doneToday, isInjection, span, what, type Given } from "./treatments.ts";
import type { Past } from "./trend";

const INTO_THE_EYE = ["67028", "67516", "67027", "0465T"];     // intravitreal, suprachoroidal (two codes), intravitreal implant; not around the eye, not under the conjunctiva
const KINDS = ["cc", "sc"], blank = (v: unknown) => v == null || String(v).trim() === "";
type Visit = { encounter_id: string; date_of_service: string; findings?: Record<string, unknown> | null; context?: { trend?: Past[]; treatments?: Given[]; mixed_up?: string | null; newer_visit?: string | null } };

/** Every vision of that eye in a row, each with its kind: with and without correction are two things, and none is chosen in silence. */
const seen = (row: Record<string, unknown>, e: string) => KINDS.filter((k) => !blank(row[`va_${k}_${e}`])).map((k) => `${row[`va_${k}_${e}`]} ${k}`).join(", ");
/** An injection into the eye: by its code, or, typed in by hand, by its name. A name that cannot be read is no injection here, and is named as it stands ("on file"). */
const intoTheEye = (t: Given) => (t.code ? INTO_THE_EYE.includes(t.code) : isInjection(t) && !/intracameral|chalazion/i.test(t.name));

/** One line per injected eye without a vision at this visit; none for every other visit. `on` writes a day the way the page does. A visit may be signed days later, so nothing here says "today" or "ago". */
export function visionMissing(n: Pick<Note, "billing" | "treatments" | "findings">, visit: Visit, on: (day: string) => string): { eye: "OD" | "OS"; text: string }[] {
  const eyes = new Set(doneToday(n).filter((t) => INTO_THE_EYE.includes(t.code)).map((t) => t.eye)), ctx = visit.context ?? {};
  return (["OD", "OS"] as const).flatMap((eye) => {
    const e = eye.toLowerCase();
    // the technician's numbers and the note's: signing keeps both
    if (!eyes.has(eye) || seen(n.findings as Record<string, unknown>, e) || seen(visit.findings ?? {}, e)) return [];
    const text = ["The vision box of this visit is empty."];
    if (!ctx.mixed_up) {      // a chart two people shared: whose numbers these are is not known
      const trend = ctx.trend ?? [], last = trend.find((r) => seen(r, e)), star = (r?: Past) => (r?.amended ? " (note amended later)" : "");
      const past = byEye(ctx.treatments, visit), of = (side: string) => past.find((g) => g.eye === side)?.rows ?? [], mine = of(eye);
      const newest = mine.find(intoTheEye), shots = mine.filter((t) => intoTheEye(t) && t.done_on === newest!.done_on);      // two drugs on one day are both named
      // the visit it was given at; one typed in by hand belongs to the visit of its day
      const own = trend.filter((r) => shots.some((t) => (t.encounter_id ? t.encounter_id === r.encounter_id : t.done_on === r.date_of_service))), then = own.find((r) => seen(r, e)) ?? own[0];
      const days = newest && daysBetween(newest.done_on, visit.date_of_service), drug = [...new Set(shots.map(what))].join(" and "), gap = days ? `${span(days)} earlier` : "the same day";
      if (last) text.push(`Last before it: ${seen(last, e)} on ${on(last.date_of_service)}${then === last ? `, with the last injection: ${drug}, ${gap}` : ""}${star(last)}.`);
      else if (trend.length) text.push(`Empty at the last ${trend.length > 1 ? `${trend.length} signed visits` : "signed visit"}, too${trend.some((r) => r.amended) ? " (a note was amended later)" : ""}.`);
      if (newest && !(then && then === last)) text.push(`Last injection before it, ${on(newest.done_on)}: ${drug}, ${gap}${then && seen(then, e) ? `; vision then ${seen(then, e)}` : ""}${star(then)}.`);
      // whatever else was done to this eye since, or names no eye, is named as it was written: no list of names is complete, and one of these may be the last injection
      const rest = [...mine, ...of("NA").map((t) => ({ ...t, name: `${t.name} (no eye recorded)` }))].filter((t) => !shots.includes(t) && (!newest || t.done_on >= newest.done_on)).sort((a, b) => b.done_on.localeCompare(a.done_on));
      if (rest.length) text.push(`${newest ? "Since then on file" : "On file"}: ${rest.slice(0, 2).map((t) => `${t.drug ? `${t.name}, ${t.drug}` : t.name}, ${on(t.done_on)}`).join("; ")}${rest.length > 2 ? `; and ${rest.length - 2} more` : ""}.`);
      if (ctx.newer_visit) text.push("Later visits are on file and not in this line.");
    }
    return [{ eye, text: text.join(" ") }];
  });
}
