// How an answer is laid out, so that it is read in two seconds: pure, and it never changes, drops or adds a word (e2e/looks_unit.mjs).
// blocks(): what Claude writes, in the few forms its instructions name (backend/app/converse.py). line(): one sentence of our own answers.
// The eyes have their colours as everywhere in the EHR: right blue, left violet, both teal. Nothing here says how good or bad a value is.

export type Eye = "od" | "os" | "ou";
export type EyeLine = { eye: Eye; label: string; /** the value, shown large; empty when it is not surely ONE value */ big: string; rest: string };
export type Block = { k: "p" | "lead" | "h" | "note"; text: string } | { k: "ul"; items: string[] } | { k: "ol"; items: string[]; from: number } | { k: "table"; head: string[]; rows: string[][] } | { k: "eyes"; lines: EyeLine[] };

const EYE: Record<string, Eye> = { "right eye": "od", "left eye": "os", "both eyes": "ou" };
/** The value at the beginning, only when it surely is the ONE value that is told: a plain value (bold or not), and behind it nothing but when or how it was measured, or what it is held against. Never the "10" of "10 to 12", the "2" of "2 weeks",
 *  the 26 of "26, now 15" or "26 (corrected to 16)". What is not surely one stays as large as the rest. */
const VALUE = String.raw`(?:\d{1,3}(?:\.\d+)?|20\/\d+(?: ?[+-] ?\d)?)(?: (?:mmHg|µm|microns|%))?`, ONE = new RegExp(`^(?:\\*\\*${VALUE}\\*\\*|${VALUE})(?=(?:\\[\\[\\d+\\]\\])*(?:\\.?$|\\.\\s|,? (?:on|as of|at) (?:the |her |his |their )?(?:last|first|[A-Z][a-z]{2,8} \\d)| today\\b|,? with(?:out)? correction|, (?:target|goal) \\d|, not signed\\b))`);
export const big = (t: string): string => {
  const m = ONE.exec(t)?.[0] ?? "", rest = t.slice(m.length);
  return !m || /\b(?:corrected|wrong|was|were|now|instead|earlier|but|later|actually|not|or)\b/i.test(rest.replace(/, not signed(?: yet)?\b/, "")) || /\btoday\b/i.test(rest.replace(/^ today\b/, "")) ? "" : m;
};
/** Something is said of the other eye, too: then it is no card of this one. */
const other = (eye: Eye, rest: string) => (eye === "od" ? /\b(?:left|both|O\.?S|O\.?U)\b/ : eye === "os" ? /\b(?:right|both|O\.?D|O\.?U)\b/ : /\b(?:right|left|O\.?D|O\.?S)\b/).test(rest.replace(/\b(?:Left|Right|Both)\b/g, (x) => x.toLowerCase()));
/** writing: this line is not finished yet ("20/20" may become "20/200"). */
const eyeLine = (l: string, writing = false): EyeLine | null => {
  const m = /^(?:[-*•]\s+)?(\*\*)?(right eye|left eye|both eyes)(\*\*)?:(\*\*)?\s+(\S.*)$/i.exec(l); if (!m || (m[1] ? 1 : 0) !== (m[3] ? 1 : 0) + (m[4] ? 1 : 0)) return null;
  const eye = EYE[m[2].toLowerCase()]; if (other(eye, m[5])) return null;
  const b = writing ? "" : big(m[5]); return { eye, label: m[2], big: b, rest: m[5].slice(b.length) };
};
const cells = (l: string) => l.replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
const bold = (l: string) => ((l.match(/\*\*/g)?.length ?? 0) % 2 ? l + "**" : l);      // while it is being written, a bold word has no end yet

/** writing: the answer is still coming, so its last line may be half a line. */
export function blocks(text: string, writing = false): Block[] {
  const out: Block[] = [], rows = text.split("\n").map((l) => l.trim());
  for (let i = 0; i < rows.length; i++) {
    const l = rows[i], last = out.at(-1), near = i > 0 && !!rows[i - 1]; if (!l) continue;
    if (l.startsWith("|") && l.length > 1) {
      if (/^\|[\s:|-]*$/.test(l)) { if (last?.k !== "table") continue; if (!last.head.length && last.rows.length === 1) last.head = last.rows.pop()!; continue; }
      const c = cells(l).map(bold); if (last?.k === "table" && near) last.rows.push(c); else out.push({ k: "table", head: [], rows: [c] }); continue;
    }
    const e = eyeLine(bold(l), writing && i === rows.length - 1); if (e) { if (last?.k === "eyes") last.lines.push(e); else out.push({ k: "eyes", lines: [e] }); continue; }
    const h = /^#{1,6}\s+(.+)$/.exec(l); if (h) { out.push({ k: "h", text: h[1].replace(/\*\*/g, "") }); continue; }
    // "> 30 mmHg" is more than 30, "- 2.25" a minus: a sign in front of a number is no form
    const n = /^>(?!\s*\d)\s?(.*)$/.exec(l); if (n) { if (n[1]) { if (last?.k === "note" && near) last.text += "\n" + bold(n[1]); else out.push({ k: "note", text: bold(n[1]) }); } continue; }
    const u = /^-\s+\d+(?:\.\d.*|\s*(?:D|dB|diopters?)\b.*|)$/.test(l) ? null : /^[-*•]\s+(.+)$/.exec(l); if (u) { if (last?.k === "ul") last.items.push(bold(u[1])); else out.push({ k: "ul", items: [bold(u[1])] }); continue; }
    const o = /^(\d{1,2})[.)]\s+(.+)$/.exec(l); if (o) { if (last?.k === "ol" && +o[1] === last.from + last.items.length) last.items.push(bold(o[2])); else out.push({ k: "ol", from: +o[1], items: [bold(o[2])] }); continue; }
    if (/^(?:-{3,}|\*{3,})$/.test(l)) continue;
    out.push({ k: "p", text: bold(l) });
  }
  if (out[0]?.k === "p" && out[0].text.length <= 180) out[0].k = "lead";
  return out;
}

export type Part = { t: string; /** the words of one eye */ eye?: Eye; /** "Allergies:" in front of what it names */ label?: true };
/** One sentence of ours: a line of its own for an eye ("Right eye: 17 today, 18 on ..."), or the same words in parts: the label in front, and what is said of each eye. Joined, the parts are the sentence again. */
export function line(l: string): { eye: EyeLine } | { parts: Part[] } {
  const e = /^(Right eye|Left eye|Both eyes)(: |, )(\S.*)$/.exec(l); if (e && !other(EYE[e[1].toLowerCase()], e[3])) { const b = e[2] === ": " ? big(e[3]) : ""; return { eye: { eye: EYE[e[1].toLowerCase()], label: e[1] + e[2].trim(), big: b, rest: e[3].slice(b.length) } }; }
  const out: Part[] = [], m = /^[A-Z][^:;“”().\d]{1,38}:(?= )/.exec(l); let rest = l; if (m) { out.push({ t: m[0], label: true }); rest = l.slice(m[0].length); }
  // only a plain row of eyes ("right eye 18; left eye 15."): each part goes up to the next ";" or the end, and nothing else in it may be quoted
  const at = [...rest.matchAll(/(?<=^ |[:;,] )(right eye|left eye|both eyes)\b(?=:? ["“\d\w])[^;“”]*?(?=; |, (?:right|left) eye\b|\.$|$)/g)];
  let from = 0; if (at.length > 1) for (const x of at) { if (x.index! > from) out.push({ t: rest.slice(from, x.index!) }); out.push({ t: x[0], eye: EYE[x[1]] }); from = x.index! + x[0].length; }
  if (rest.length > from) out.push({ t: rest.slice(from) });
  return { parts: out };
}
