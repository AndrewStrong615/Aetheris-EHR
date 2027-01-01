"use client";
// How the assistant's own sentences look (lib/assistant/looks.ts splits them): eyes side by side in their colours with the value large, the label in front of what it names. Every word stays as it was.
import { type ReactNode } from "react";
import { line, type EyeLine } from "@/lib/assistant/looks";
import "./bar.css";

/** One eye: its name in its colour, the value large, the rest beside it. words: how the text is drawn (Claude's may hold bold words and source numbers). */
export const EyeCard = ({ e, words = (t) => t }: { e: EyeLine; words?: (t: string) => ReactNode }) => <><span className="nm">{e.label + " "}</span>{e.big && <b className="val">{e.big.replace(/^\*\*|\*\*$/g, "")}</b>}<span className="more">{words(e.rest)}</span></>;

/** The lines of one answer. hidden: a line that stands on the record below already, said for a screen reader only. */
export function AnsLines({ lines, id, hidden = () => false }: { lines: readonly string[]; id?: string; hidden?: (l: string) => boolean }) {
  const out: ReactNode[] = []; let eyes: ReactNode[] = []; const flush = () => { if (eyes.length) out.push(<div key={"e" + out.length} className={"eyes2" + (eyes.length === 1 ? " one" : "")}>{eyes}</div>); eyes = []; };
  lines.forEach((l, i) => {
    const x = line(l); if ("eye" in x && !hidden(l)) { eyes.push(<p key={i} className={"ans eyel " + x.eye.eye} data-testid={id}><EyeCard e={x.eye} /></p>); return; }
    flush(); out.push(<p key={i} className={"ans" + (hidden(l) ? " sr" : l.length > 70 ? " long" : "")} data-testid={id}>{"eye" in x ? l : x.parts.map((p, k) => p.label ? <span key={k} className="lab">{p.t}</span> : p.eye ? <span key={k} className={"eyet " + p.eye}>{p.t}</span> : <span key={k} className={/^\s*[;,.]\s*$/.test(p.t) ? "sep" : undefined}>{p.t}</span>)}</p>);
  });
  flush(); return <>{out}</>;
}
