// An injection into the eye is about to be signed and nobody filled in that eye's vision today: chart audits find exactly this (no vision beside the injection).
// One quiet line in the signing window (components/encounter/Actions.tsx), with the last vision and the last injection of that eye beside it.
// Pure (e2e/injection_chart_unit.mjs). It reads the rows the visit page has anyway: the server's `context()`, which come from the same signed tables as the insurer's sheet
// (backend/app/papers.py). It says which box is empty, never that somebody forgot something; it judges nothing, gives no advice and holds nothing up.
import type { Note } from "./model";
import { byEye, daysBetween, doneToday, isInjection, span, what, type Given } from "./treatments.ts";
import type { Past } from "./trend";

const INTO_THE_EYE = ["67028", "67516", "67027", "0465T"];     // intravitreal, suprachoroidal (two codes), intravitreal implant; not around the eye, not under the conjunctiva
const KINDS = ["cc", "sc"], blank = (v: unknown) => v == null || String(v).trim() === "";
type Visit = { encounter_id: string; date_of_service: string; findings?: Record<string, unknown> | null; context?: { trend?: Past[]; treatments?: Given[]; mixed_up?: string | null } };

/** Every vision of that eye in a row, each with its kind: with and without correction are two things, and none is chosen in silence. */
const seen = (row: Record<string, unknown>, e: string) => KINDS.filter((k) => !blank(row[`va_${k}_${e}`])).map((k) => `${row[`va_${k}_${e}`]} ${k}`).join(", ");

/** One line per injected eye without a vision today; none for every other visit. `on` writes a day the way the page does. */
export function visionMissing(n: Pick<Note, "billing" | "treatments" | "findings">, visit: Visit, on: (day: string) => string): { eye: "OD" | "OS"; text: string }[] {
  const eyes = new Set(doneToday(n).filter((t) => INTO_THE_EYE.includes(t.code)).map((t) => t.eye)), ctx = visit.context ?? {};
  return (["OD", "OS"] as const).flatMap((eye) => {
    const e = eye.toLowerCase();
    // the technician's numbers and the note's: signing keeps both
    if (!eyes.has(eye) || seen(n.findings as Record<string, unknown>, e) || seen(visit.findings ?? {}, e)) return [];
    const text = ["Not filled in for today."];
    if (!ctx.mixed_up) {      // a chart two people shared: whose numbers these are is not known
      const trend = ctx.trend ?? [], last = trend.find((r) => seen(r, e)), star = (r: Past) => (r.amended ? " (note corrected later)" : "");
      const past = byEye(ctx.treatments, visit), shot = past.find((g) => g.eye === eye)?.rows.find(isInjection), noEye = past.find((g) => g.eye === "NA")?.rows.find(isInjection);
      // the visit it was given at; one typed in by hand belongs to the visit of its day, as in the treatment history
      const then = shot && (trend.find((r) => r.encounter_id === shot.encounter_id) ?? trend.find((r) => !shot.encounter_id && r.date_of_service === shot.done_on)), ago = shot && daysBetween(shot.done_on, visit.date_of_service);
      const since = !ago ? "today" : `${span(ago)} ago`;
      if (last) text.push(`Last ${seen(last, e)} on ${on(last.date_of_service)}${star(last)}${shot && then === last ? `, at the last injection: ${what(shot)}, ${since}` : ""}.`);
      else if (trend.length) text.push(`Not at the last ${trend.length > 1 ? `${trend.length} signed visits` : "signed visit"} either.`);
      if (shot && !(then && then === last)) text.push(`Last injection ${on(shot.done_on)}: ${what(shot)}, ${since}${then && seen(then, e) ? `; vision then ${seen(then, e)}${star(then)}` : ""}.`);
      if (noEye && (!shot || noEye.done_on >= shot.done_on)) text.push(`An injection on ${on(noEye.done_on)} is on file without its eye.`);
    }
    return [{ eye, text: text.join(" ") }];
  });
}
