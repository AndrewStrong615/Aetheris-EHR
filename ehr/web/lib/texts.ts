// What a text message before a visit says, and what an answer means, for the public demo (lib/demo_reminders.ts). The real EHR works this out on its server (backend/app/reminders.py); both read
// text_replies.json, and e2e/texts_unit.mjs compares them on the same answers. Pure.
import W from "./text_replies.json" with { type: "json" };

export type Kind = "yes" | "no" | "stop" | "start" | "wrong" | "thanks" | "other";
const KINDS = ["yes", "no", "stop", "start", "wrong", "thanks"] as const;
const plain = (t: string) => t.replace(/['’`]/g, "").replace(/[.,!;:()"“”*_-]+|[\u{1F3FB}-\u{1F3FF}\uFE0F]/gu, " ").split(/\s+/).filter(Boolean).join(" ");
/** "ok", a thumb: behind an answer of ours it only says that they have read it */
export const heard = (said: string) => /^(?:liked|loved) /i.test(said.trim()) || W.heard.includes(plain(said.trim().toLowerCase()));
/** What a whole message is. One word more than we know, and it is "other": a person reads it. */
export function read(said: string, about = ""): Kind {
  let t = said.trim().toLowerCase();
  const like = /^(?:liked|loved) ["“]([^]{12,}?)(?:…|\.\.\.)?["”]$/.exec(t);
  if (like) return about.toLowerCase().startsWith(like[1]) ? "yes" : "other";
  t = plain(t);
  for (const k of KINDS) if (W[k].includes(t)) return k;
  return W.polite.some((p) => t.endsWith(" " + p) && W.yes.includes(t.slice(0, -p.length - 1))) ? "yes" : "other";
}
const day = (d: Date) => d.toLocaleDateString("en-CA");
/** "tomorrow, Tuesday, Jan 5 at 10:00 AM with Dr. A" */
export function when(starts_at: string, provider: string, now = new Date()): string {
  const d = new Date(starts_at), t = new Date(now); t.setDate(t.getDate() + 1);
  return `${day(d) === day(t) ? "tomorrow, " : ""}${d.toLocaleDateString("en-US", { weekday: "long" })}, ${d.toLocaleDateString("en-US", { month: "short", day: "numeric" })} at ${d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" })} with ${provider}`;
}
export const text = (key: keyof typeof W.texts, clinic: { name: string; phone: string }, more: { first?: string; when?: string; link?: string; words?: string } = {}) =>
  W.texts[key].replace(/\{(\w+)\}/g, (_, k: string) => ({ clinic: clinic.name, phone: clinic.phone, ...more })[k] ?? "");
