"use client";
// The conversation above the assistant's line, on every page and in the visit: what was said, what came of it, and Claude's answers (lib/assistant/useLive.ts) with the places they come from.
// The newest one stands open, the ones before wait behind "Earlier". An answer in it is as old as the time beside it; a press on the words asks anew.
// It lies over the lower part of the page: a press on the page folds it to one small button, so that nothing stays hidden behind it.
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { leaveTo } from "@/lib/api";
import type { Source } from "@/lib/assistant/live";
import { blocks } from "@/lib/assistant/looks";
import * as thread from "@/lib/assistant/thread";
import type { Live } from "@/lib/assistant/useLive";
import { useReader } from "@/lib/assistant/useReader";
import { MenuItem } from "../encounter/Menu";
import { CLOSE, Round, SPARK, Svg } from "../encounter/Assistant";
import { EyeCard } from "./Looks";
import "./bar.css";

const at = (t: number) => new Date(t).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const NAME = { chart: "Record", list: "List", ref: "Reference" } as const;
/** Bold words and the numbers of the sources. The forms of an answer (lib/assistant/looks.ts: eyes, lists, a small table, one line to mind) are drawn by us: what Claude writes is never read as a page. */
const inline = (s: string, sources: readonly Source[], open: (n: number) => void): ReactNode[] => s.split(/(\*\*.+?\*\*|\[\[\d+\]\])/g).map((x, i) => {
  const n = /^\[\[(\d+)\]\]$/.exec(x), src = n && sources.find((y) => y.n === +n[1]);
  return n ? src && <button key={i} type="button" className={"srcn " + src.kind} onClick={() => open(src.n)} aria-label={`Source ${src.n}: ${NAME[src.kind]}, ${src.title}`} title={src.title} data-testid="src-n">{src.n}</button> : /^\*\*.+\*\*$/.test(x) ? <b key={i}>{inline(x.slice(2, -2), sources, open)}</b> : <Fragment key={i}>{x}</Fragment>; });
export function Rich({ text, sources = [], open = () => {}, writing }: { text: string; /** it is still coming */ writing?: boolean; sources?: readonly Source[]; open?: (n: number) => void }) {
  const w = (t: string) => inline(t, sources, open), eye = (h: string) => ({ "right eye": "od", "left eye": "os", "both eyes": "ou" })[h.toLowerCase()];
  return <div className="rich">{blocks(text, writing).map((b, i) => b.k === "h" ? <h4 key={i}>{w(b.text)}</h4>
    : b.k === "ul" ? <ul key={i}>{b.items.map((x, k) => <li key={k}>{w(x)}</li>)}</ul>
    : b.k === "ol" ? <ol key={i} start={b.from}>{b.items.map((x, k) => <li key={k}>{w(x)}</li>)}</ol>
    : b.k === "eyes" ? <div key={i} className={"eyes2" + (b.lines.length === 1 ? " one" : "")}>{b.lines.map((e, k) => <p key={k} className={"eyel " + e.eye}><EyeCard e={e} words={w} /></p>)}</div>
    : b.k === "table" ? <div key={i} className="tab"><table>{b.head.length > 0 && <thead><tr>{b.head.map((c, k) => <th key={k} className={eye(c)}>{w(c)}</th>)}</tr></thead>}<tbody>{b.rows.map((r, k) => <tr key={k}>{r.map((c, n) => <td key={n}>{w(c)}</td>)}</tr>)}</tbody></table></div>
    : b.k === "note" ? <div key={i} className="mind" role="note">{b.text.split("\n").map((l, k) => <p key={k}>{w(l)}</p>)}</div>
    : <p key={i} className={b.k === "lead" ? "lead" : undefined}>{w(b.text)}</p>)}</div>;
}
/** Where an answer comes from. The patient's record and the clinic's lists stand apart from published articles, which say nothing about this patient. */
function Sources({ all, open, shown }: { all: readonly Source[]; /** the one whose number was pressed */ open: number; shown: boolean }) {
  const box = useRef<HTMLDetailsElement>(null), ours = all.filter((s) => s.kind !== "ref"), refs = all.filter((s) => s.kind === "ref");
  useEffect(() => { if (open) box.current?.querySelector(`[data-n="${open}"]`)?.scrollIntoView({ block: "nearest" }); }, [open]);
  if (!all.length) return null;
  const row = (s: Source) => <li key={s.n} data-n={s.n} className={s.n === open ? "on" : ""} data-testid="src" data-kind={s.kind}><b className={"srcn " + s.kind}>{s.n}</b><span>{s.path ? <button className="mini" onClick={() => leaveTo(s.path!)}>{s.title}</button> : s.url ? <a href={s.url} target="_blank" rel="noopener noreferrer">{s.title}</a> : <b>{s.title}</b>}{s.quote && <q>{s.quote}</q>}</span></li>;
  return <details ref={box} className={"srcs" + (open ? " atonce" : "")} open={shown || !!open} data-testid="srcs"><summary>{[ours.length && `${ours.length} from the records here`, refs.length && `${refs.length} from published articles`].filter(Boolean).join(" · ")}</summary>
    {ours.length > 0 && <><h4>From the records here</h4><ul>{ours.map(row)}</ul></>}
    {refs.length > 0 && <><h4>From published articles, not about this patient</h4><ul>{refs.map(row)}</ul></>}</details>;
}

/** hide: the newest answer stands on the page already, as a card or a sheet of its own. only (in a visit, whose own assistant shows its answers): nothing but this one and Claude's. */
export function Talk({ live, hide, only, here, ask, off }: { live: Live; hide?: boolean; /** the patient of the page: what was answered about another one stands behind "Earlier", with the name */ here?: string; only?: number; ask: (words: string) => void; off?: boolean }) {
  const turns = thread.useThread(), last = turns.at(-1), shut = thread.useShut(), [more, setMore] = useState(false), [all, setAll] = useState(false), [src, setSrc] = useState({ turn: 0, n: 0 }), [folded, setFolded] = useState(0), box = useRef<HTMLElement>(null), end = useRef<HTMLDivElement>(null);
  useEffect(() => { const f = () => { setMore(true); setFolded(0); requestAnimationFrame(() => box.current?.scrollIntoView({ block: "nearest" })); }; addEventListener("aetheris:earlier", f); return () => removeEventListener("aetheris:earlier", f); }, []);
  const asks = !!useReader().offer;      // "Did you mean ...?" stands below, with its buttons
  const other = !!here && !!last?.pids?.length && !last.pids.includes(here);      // about somebody else than the patient of this page: open only where it was asked, and then it says so
  const now = !!last && !asks && (live.busy || last.live || (only === undefined ? !hide : last.id === only)) && (live.busy || (!!last.it && last.id > shut && Date.now() - last.at < 10 * 60e3 && (!other || (last.live && live.fresh === last.id)))) ? last : null, before = turns.filter((t) => t !== now && (t.it || t.you)).reverse();
  // a press on the page itself folds it away; the answer goes on being written
  const id = now?.id ?? 0, some = !!now || more;
  useEffect(() => { if (!some) return; const f = (e: PointerEvent) => { const t = e.target as Element; if (t.closest?.("main") && !t.closest(".asstbar, .helper, [aria-modal=true]")) { setMore(false); setFolded(id || -1); } }; addEventListener("pointerdown", f); return () => removeEventListener("pointerdown", f); }, [some, id]);
  // what is being written stays in sight, unless somebody scrolled up to read; the question goes no higher than the top, so a long answer stands there from its beginning
  const text = live.say?.text ?? ""; useEffect(() => { const d = end.current?.closest<HTMLElement>(".asksheet, .askready"), q = box.current?.querySelector<HTMLElement>(".you"); if (!text || !d || !q) return;
    const low = d.scrollHeight - d.clientHeight, top = d.scrollTop + q.getBoundingClientRect().top - d.getBoundingClientRect().top - 12; if (d.scrollTop < Math.min(low, top) && low - d.scrollTop < 400) d.scrollTop = Math.min(low, top); }, [text]);
  if (!some) return null;
  if (now && folded === now.id && !more) return <p className="unfold"><button className="mini" onClick={() => setFolded(0)} data-testid="talk-unfold"><Svg d={SPARK} /> {live.busy ? "Claude is answering…" : "Show the answer"}</button></p>;
  const shows = now?.live && !live.busy ? now.sources ?? [] : [], open = (turn: number) => (n: number) => setSrc({ turn, n });
  const row = (t: thread.Turn) => <li key={t.id}><span className="muted small">{at(t.at)}{t.who ? ` · ${t.who}` : ""}</span> <button className="mini" onClick={() => ask(t.you)} disabled={off || live.busy} title="Ask this again">{t.you}</button>{t.it && <div className={"it" + (t.live ? "" : " muted")}>{t.live ? <><Rich text={t.it} sources={t.sources} open={open(t.id)} /><Sources all={t.sources ?? []} open={src.turn === t.id ? src.n : 0} shown={false} /></> : t.it}</div>}</li>;
  return <section ref={box} className={"cmd talk" + (now && !now.live && !live.busy && !more ? " brief" : "")} aria-label="The conversation" data-testid="talk">
    {!live.busy && <Round d={CLOSE} name="Close" onClick={() => { thread.shut(); setMore(false); }} data-testid="talk-close" />}
    {(before.length > 0 || more) && <details open={more} onToggle={(e) => setMore(e.currentTarget.open)} data-testid="talk-before"><summary>Earlier ({before.length})</summary>
      {more && <><ul>{(all ? before : before.slice(0, 6)).map(row)}</ul><p className="acts">{!all && before.length > 6 && <button className="mini" onClick={() => setAll(true)}>{before.length - 6} more</button>}<button className="mini" onClick={() => { thread.forget(); dispatchEvent(new Event("aetheris:forget")); setMore(false); }} data-testid="talk-clear">Clear the conversation</button></p></>}</details>}
    {now && <div data-testid="talk-now" data-live={now.live || live.busy ? "" : undefined}>
      <p className="you"><span className="sr">You: </span>{now.you}</p>
      {now.who && !live.busy && <p className={"about" + (other ? " other" : "")} data-testid="talk-about">About <b>{now.who}</b>{other && ", not the patient of this page"}</p>}
      <div className="it" role="status" aria-busy={live.busy} data-testid="talk-it">{live.say ? <><Rich text={live.say.text} sources={live.say.sources} writing={!live.say.doing} />{live.say.doing && <p className="muted doing">{live.say.doing}</p>}</> : now.live ? <Rich text={now.it} sources={now.sources} open={open(now.id)} /> : <p>{now.it}</p>}</div>
      <Sources all={shows} open={src.turn === now.id ? src.n : 0} shown={false} />
      {live.busy ? <p className="acts"><button onClick={live.stop} data-testid="talk-stop">Stop</button></p> : now.live && <p className="muted small">Claude can be wrong. Check the record before you act on it.</p>}
    </div>}
    <div ref={end} />
  </section>;
}

/** In the assistant's menu. */
export const TalkItems = ({ live }: { live: Live }) => <><MenuItem onClick={() => dispatchEvent(new Event("aetheris:earlier"))} data-testid="talk-show">Show the conversation</MenuItem>
  {live.on && <span className="said" data-testid="live-said">Questions are answered by Claude. What it reads to answer goes to Anthropic.</span>}</>;
