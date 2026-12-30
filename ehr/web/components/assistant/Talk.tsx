"use client";
// The conversation under the assistant's box, on every page and in the visit: what was said, what came of it.
// The newest one stands open, the ones before wait behind "Earlier". An answer in it is as old as the time beside it; a press on the words asks anew.
import { useEffect, useRef, useState } from "react";
import * as thread from "@/lib/assistant/thread";
import { useReader } from "@/lib/assistant/useReader";
import { MenuItem } from "../encounter/Menu";
import { CLOSE, Round } from "../encounter/Assistant";
import "./bar.css";

const at = (t: number) => new Date(t).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

/** hide: the newest answer stands on the page already, as a card or a sheet of its own. only (in a visit, whose own assistant shows its answers): nothing but this one. */
export function Talk({ hide, only, here, ask, off }: { hide?: boolean; /** the patient of the page: what was answered about another one stands behind "Earlier", with the name */ here?: string; only?: number; ask: (words: string) => void; off?: boolean }) {
  const turns = thread.useThread(), last = turns.at(-1), shut = thread.useShut(), [more, setMore] = useState(false), [all, setAll] = useState(false), box = useRef<HTMLElement>(null);
  useEffect(() => { const f = () => { setMore(true); requestAnimationFrame(() => box.current?.scrollIntoView({ block: "nearest" })); }; addEventListener("aetheris:earlier", f); return () => removeEventListener("aetheris:earlier", f); }, []);
  const asks = !!useReader().offer;      // "Did you mean ...?" stands below, with its buttons
  const now = !!last && !asks && (only === undefined ? !hide : last.id === only) && !!last.it && last.id > shut && Date.now() - last.at < 10 * 60e3 && (!here || !last.pids?.length || last.pids.includes(here)) ? last : null, before = turns.filter((t) => t !== now && (t.it || t.you)).reverse();
  if (!now && !more) return null;
  const row = (t: thread.Turn) => <li key={t.id}><span className="muted small">{at(t.at)}{t.who ? ` · ${t.who}` : ""}</span> <button className="mini" onClick={() => ask(t.you)} disabled={off} title="Ask this again">{t.you}</button>{t.it && <div className="it muted">{t.it}</div>}</li>;
  return <section ref={box} className="cmd talk" aria-label="The conversation" data-testid="talk">
    <Round d={CLOSE} name="Close" onClick={() => { thread.shut(); setMore(false); }} data-testid="talk-close" />
    {now && <div data-testid="talk-now">
      <p className="you">{now.you}{now.who && <span className="muted small"> · {now.who}</span>}</p>
      <div className="it" role="status" data-testid="talk-it"><p>{now.it}</p></div>
    </div>}
    {(before.length > 0 || more) && <details open={more} onToggle={(e) => setMore(e.currentTarget.open)} data-testid="talk-before"><summary>Earlier ({before.length})</summary>
      {more && <><ul>{(all ? before : before.slice(0, 6)).map(row)}</ul><p className="acts">{!all && before.length > 6 && <button className="mini" onClick={() => setAll(true)}>{before.length - 6} more</button>}<button className="mini" onClick={() => { thread.forget(); dispatchEvent(new Event("aetheris:forget")); setMore(false); }} data-testid="talk-clear">Clear the conversation</button></p></>}</details>}
  </section>;
}

/** In the assistant's menu. */
export const TalkItems = () => <MenuItem onClick={() => dispatchEvent(new Event("aetheris:earlier"))} data-testid="talk-show">Show the conversation</MenuItem>;
