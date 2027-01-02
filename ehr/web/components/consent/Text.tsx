"use client";
// The words of a consent form: on the tablet (Forms.tsx), on paper (app/consent) and in Settings. Plain text with two signs: "## " begins a heading, "- " a point of a list.
export type Form = { mark: string; /** the patient's own name, to see that it is the right page */ name: string; title: string; eye: "OD" | "OS" | "OU" | "NA"; sheet: string; statement: string; example: boolean; doctor: string };
export const WHICH: Record<string, string> = { OD: "right eye", OS: "left eye", OU: "both eyes", NA: "" };
export const named = (x: { title: string; eye: string | null }) => x.title + (x.eye && WHICH[x.eye] ? `, ${WHICH[x.eye]}` : "");

export function Sheet({ text }: { text: string }) {
  const out: React.ReactNode[] = []; let points: string[] = [];
  const flush = () => { if (points.length) out.push(<ul key={out.length}>{points.map((p, i) => <li key={i}>{p}</li>)}</ul>); points = []; };
  for (const line of text.split("\n").map((l) => l.trim()).filter(Boolean)) {
    if (line.startsWith("- ")) { points.push(line.slice(2)); continue; }
    flush(); out.push(line.startsWith("## ") ? <h2 key={out.length}>{line.slice(3)}</h2> : <p key={out.length}>{line}</p>);
  }
  flush();
  return <div className="csheet">{out}</div>;
}
/** The eye, in words nobody can overlook. */
export const Eye = ({ eye }: { eye: string }) => (eye === "NA" ? null : <p className={`ceye ${eye.toLowerCase()}`}>{eye === "OU" ? <>For <b>BOTH</b> your eyes</> : <>For your <b>{eye === "OD" ? "RIGHT" : "LEFT"}</b> eye</>}</p>);
export const Ink = ({ d, title = "Signature" }: { d: string; title?: string }) => <svg className="cink" viewBox="0 0 1000 400" role="img" aria-label={title}><path d={d} /></svg>;
