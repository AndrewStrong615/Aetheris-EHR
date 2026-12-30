"use client";
// The conversation under the assistant's box, on every page and in the visit: what was said, what came of it, and Claude's answers in the public demo (lib/assistant/live.ts).
// The newest one stands open, the ones before wait behind "Earlier". An answer in it is as old as the time beside it; a press on the words asks anew.
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { isKey, LIVE, MODELS, dollars } from "@/lib/assistant/live";
import * as thread from "@/lib/assistant/thread";
import { dropKey, setKey, type Live } from "@/lib/assistant/useLive";
import { MenuItem } from "../encounter/Menu";
import { CLOSE, Round } from "../encounter/Assistant";
import "./bar.css";

const at = (t: number) => new Date(t).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
/** Bold words and lists, nothing else: what Claude writes is never read as a page. */
const bold = (s: string): ReactNode => s.split(/\*\*(.+?)\*\*/g).map((x, i) => (i % 2 ? <b key={i}>{x}</b> : <Fragment key={i}>{x}</Fragment>));
export function Rich({ text }: { text: string }) {
  const out: ReactNode[] = []; let list: string[] = [];
  const flush = () => { if (list.length) out.push(<ul key={out.length}>{list.map((l, i) => <li key={i}>{bold(l)}</li>)}</ul>); list = []; };
  for (const line of text.split("\n")) { const l = line.trim(), m = /^(?:[-*•]|\d+[.)])\s+(.+)$/.exec(l); if (m) { list.push(m[1]); continue; } flush(); if (l) out.push(<p key={out.length}>{bold(l.replace(/^#+\s*/, ""))}</p>); }
  flush(); return <>{out}</>;
}

/** hide: the newest answer stands on the page already, as a card or a sheet of its own. only (in a visit, whose own assistant shows its answers): nothing but this one and Claude's. */
export function Talk({ live, hide, only, here, ask, off }: { live: Live; hide?: boolean; /** the patient of the page: what was answered about another one stands behind "Earlier", with the name */ here?: string; only?: number; ask: (words: string) => void; off?: boolean }) {
  const turns = thread.useThread(), last = turns.at(-1), shut = thread.useShut(), [more, setMore] = useState(false), [all, setAll] = useState(false), box = useRef<HTMLElement>(null);
  useEffect(() => { const f = () => { setMore(true); requestAnimationFrame(() => box.current?.scrollIntoView({ block: "nearest" })); }; addEventListener("aetheris:earlier", f); return () => removeEventListener("aetheris:earlier", f); }, []);
  const now = !!last && (live.busy || last.live || (only === undefined ? !hide : last.id === only)) && (live.busy || (!!last.it && last.id > shut && Date.now() - last.at < 10 * 60e3 && (!here || !last.pids?.length || last.pids.includes(here)))) ? last : null, before = turns.filter((t) => t !== now && (t.it || t.you)).reverse();
  if (!now && !more) return null;
  const row = (t: thread.Turn) => <li key={t.id}><span className="muted small">{at(t.at)}{t.who ? ` · ${t.who}` : ""}</span> <button className="mini" onClick={() => ask(t.you)} disabled={off || live.busy} title="Ask this again">{t.you}</button>{t.it && <div className={"it" + (t.live ? "" : " muted")}>{t.live ? <Rich text={t.it} /> : t.it}</div>}</li>;
  return <section ref={box} className="cmd talk" aria-label="The conversation" data-testid="talk">
    {!live.busy && <Round d={CLOSE} name="Close" onClick={() => { thread.shut(); setMore(false); }} data-testid="talk-close" />}
    {now && <div data-testid="talk-now" data-live={now.live || live.busy ? "" : undefined}>
      <p className="you">{now.you}{now.who && !live.busy && <span className="muted small"> · {now.who}</span>}</p>
      <div className="it" role="status" aria-busy={live.busy} data-testid="talk-it">{live.say ? <><Rich text={live.say.text} />{live.say.doing && <p className="muted">{live.say.doing}</p>}</> : now.live ? <Rich text={now.it} /> : <p>{now.it}</p>}</div>
      {live.busy ? <p className="acts"><button onClick={live.stop} data-testid="talk-stop">Stop</button></p> : now.live && <p className="muted small">Claude can be wrong: check the record before you act on it. So far {dollars(live.cost)} on your key.</p>}
    </div>}
    {(before.length > 0 || more) && <details open={more} onToggle={(e) => setMore(e.currentTarget.open)} data-testid="talk-before"><summary>Earlier ({before.length})</summary>
      {more && <><ul>{(all ? before : before.slice(0, 6)).map(row)}</ul><p className="acts">{!all && before.length > 6 && <button className="mini" onClick={() => setAll(true)}>{before.length - 6} more</button>}<button className="mini" onClick={() => { thread.forget(); dispatchEvent(new Event("aetheris:forget")); setMore(false); }} data-testid="talk-clear">Clear the conversation</button></p></>}</details>}
  </section>;
}

/** In the assistant's menu. */
export const TalkItems = ({ live, settings }: { live: Live; settings: () => void }) => <>
  <MenuItem onClick={() => dispatchEvent(new Event("aetheris:earlier"))} data-testid="talk-show">Show the conversation</MenuItem>
  {LIVE && <MenuItem onClick={settings} hint={live.on ? `On, ${dollars(live.cost)} so far` : "With your own API key"} data-testid="live-open">Talk freely with Claude</MenuItem>}</>;

/** The visitor's own key, in the public demo only: the build of the real EHR leaves the whole box out (e2e/talk_real.js looks for it). */
export const LiveBox = process.env.NEXT_PUBLIC_DEMO === "1" ? KeyBox : () => null;
function KeyBox({ live, close }: { live: Live; close: () => void }) {
  const [key, setK] = useState(""), [model, setModel] = useState(live.model), [bad, setBad] = useState(""), field = useRef<HTMLInputElement>(null);
  useEffect(() => { field.current?.focus({ preventScroll: true }); }, []);
  if (!LIVE) return null;
  const save = () => { const k = key.trim(); if (!k && live.on) { setKey(live.key(), model); return close(); } if (!isKey(k)) return setBad("That is not a Claude API key. It begins with “sk-ant-”."); setKey(k, model); setK(""); close(); };
  return <section className="cmd" aria-label="Talk freely with Claude" data-testid="live-box"><Round d={CLOSE} name="Close" onClick={close} />
    <form onSubmit={(e) => { e.preventDefault(); save(); }} autoComplete="off">
      <p className="ans">Talk freely with Claude</p>
      <p>With your own API key, whatever the assistant does not do by itself is answered by Claude. It reads these made-up records, opens pages and prepares entries; you still press the button that stores something.</p>
      <div className="grid"><label>API key<input ref={field} type="password" value={key} onChange={(e) => { setK(e.target.value); setBad(""); }} placeholder={live.on ? "A key is in use. Paste another one to change it" : "sk-ant-…"} autoComplete="off" spellCheck={false} data-testid="live-key" /></label></div>
      <fieldset className="models"><legend className="small">Model</legend>{MODELS.map((m) => <label key={m.id}><input type="radio" name="live-model" checked={model === m.id} onChange={() => setModel(m.id)} data-testid={`live-${m.id}`} /> <b>{m.name}</b> <span className="muted small">{m.hint}</span></label>)}</fieldset>
      {bad && <p className="bad" role="alert" data-testid="live-bad">{bad}</p>}
      <p className="acts"><button className="primary" data-testid="live-save">{live.on ? "Save" : "Start talking"}</button>{live.on && <button type="button" onClick={() => { dropKey(); close(); }} data-testid="live-drop">Remove the key</button>}</p>
      <p className="muted small">Get a key at <a href="https://platform.claude.com/settings/keys" target="_blank" rel="noopener noreferrer">platform.claude.com</a> (credit starts at $5; set a spending limit there). It stays in this browser tab until you sign out or close it. What you ask and the made-up records go from your browser straight to Anthropic, which bills your account. The cents are estimates. Never type anything about a real patient.</p>
    </form></section>;
}
