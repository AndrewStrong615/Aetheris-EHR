"use client";
// The rows of the one patient list. Every source (useVisits, useTasks, useDay, useFollowUps, useToMove, Calls.tsx) describes its entries as `Item`; here they all look
// the same: when | who | what is going on | state | the next step, in words. THE ROW ITSELF OPENS (a press anywhere on it, or its arrow for the keyboard): then whatever is needed rarely
// stands below it in words, too. One row of the whole list has a real button (`solid`), nobody else. Several things about one patient are one row: with somebody who is here the others stand
// as "Also: ...", else it reads "2 things: ..."; opened, each has its own steps. The pattern: components/list/DESIGN.md.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { link } from "@/lib/api";
import { ageOf, dateWords } from "@/lib/time";
import type { Entry, Row } from "@/lib/patientList";
import { LanguageChip } from "@/components/Language";
import { moved } from "@/components/Calls";
import { Msg } from "@/components/Shell";

/** aria: what a screen reader hears, with the patient's name. off: not now. open: its form or answer stands open below. */
export type Act = { label: string; aria?: string; run: () => unknown; off?: boolean; open?: boolean; key?: string };
type Person = { patient_id?: string | null; first_name?: string; last_name?: string; dob?: string | null; language?: string | null; needs_interpreter?: boolean | null };
export type Item = Entry & {
  p: Person | null; name?: string;      // name: an entry about nobody, or about two charts
  what: string; hot?: boolean;           // in a few words: "2 things: ..." and "Also: ..."; hot: in red there, like everything that is urgent
  time?: ReactNode; long?: boolean;      // long: they have waited long
  line: ReactNode; pill?: [string, string?];
  act?: Act; strong?: boolean; menu?: Act[]; menuText?: string;   // menuText: no single answer is the usual one, so the button itself opens the choices
  form?: ReactNode;                      // open below the row, at once
  body?: ReactNode; open?: boolean;      // the same, but it stays in the page while closed: what is typed in it is not lost
  visit?: () => void;                    // the whole row opens the visit
  next?: boolean; facts?: () => ReactNode; testid?: string };   // facts: more about the next one
/** What a source hands over. busy(): a form of it is open, nothing may move. ready: it has answered once, or failed (then `head` says so). lost: the last reading failed, so an empty list does not mean that there is nothing. */
export type Source = { items: Item[]; head?: ReactNode; news?: ReactNode; busy: boolean; ready: boolean; lost: boolean };
export const NOTHING: Source = { items: [], busy: false, ready: true, lost: false };

/** What became of a press, above the list. The row may stand far below: a warning or a refusal comes into sight, or the press would seem to have done nothing. */
export function InSight({ of, children }: { of: unknown; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { const r = of ? box.current?.getBoundingClientRect() : null; if (r && (r.top < 0 || r.bottom > innerHeight)) { box.current!.scrollIntoView({ block: "center" }); moved(); } }, [of]);
  return <div ref={box}>{children}</div>;
}
export const Say = ({ m }: { m: { text: string; cls: string } | null }) => <InSight of={m && m.cls !== "ok" && m}><Msg m={m} /></InSight>;

export const nameOf = (p: Person) => `${p.last_name}, ${p.first_name}`;
/** The day of an entry, short: "Today", "Nov 26". */
export const dayOf = (s?: string | null) => (!s ? "" : dayLocal(s) === new Date().toLocaleDateString("en-CA") ? "Today" : dateWords(dayLocal(s)));
const dayLocal = (s: string) => (s.length > 10 ? new Date(s).toLocaleDateString("en-CA") : s);

/** A step in words: no box, always in the same place of a row. `solid`: the one real button of the page. */
export const Word = ({ act, solid, kbd }: { act: Act; solid?: boolean; kbd?: boolean }) =>
  <button type="button" className={solid ? "primary mini" : "word"} aria-label={act.aria} aria-expanded={act.open} disabled={act.off} onClick={(e) => { e.stopPropagation(); if (e.detail < 2) void act.run(); /* a double click is one press: the row below may have moved up under it */ }}>{act.label}{kbd && <> <kbd>N</kbd></>}</button>;
/** What is needed rarely, once the row is open. */
export const Choices = ({ of, acts }: { of: string; acts: Act[] }) => <div className="choices" role="group" aria-label={`More for ${of}`} data-testid="choices">{acts.map((m) => <Word key={m.label} act={m} />)}</div>;
/** The arrow at the end of a row that opens: the same as a press on the row, for the keyboard and for a screen reader. */
export const Arrow = ({ open, of, text, off, flip }: { open: boolean; of: string; text?: string; off?: boolean; flip: () => void }) =>
  <button type="button" className={text ? "word" : "arrow"} aria-expanded={open} aria-label={`${open ? "Close" : text || "Open"}: ${of}`} disabled={off} data-testid="row-more" onClick={(e) => { e.stopPropagation(); flip(); }}>{text}<i className="tri" aria-hidden="true" /></button>;
/** A press on the row, not on something in it, and not the end of marking a word. */
export const onRow = (f: () => void) => (e: React.MouseEvent) => { if (e.detail < 2 && !(e.target as Element).closest("a, button, input, label, select, textarea, .more") && !String(getSelection())) f(); };
const whoIs = (x: Item) => (x.p?.last_name ? nameOf(x.p) : x.name ?? "");
const Below = ({ x }: { x: Item }) => x.gone ? null : <>{x.form && <div className="more">{x.form}</div>}{x.body && <div className="more" hidden={!x.open}>{x.body}</div>}</>;
const Pill = ({ x }: { x: Item }) => <span className="s">{x.gone ? <span className="pill">done meanwhile</span> : x.pill && <span className={"pill " + (x.pill[1] ?? "")}>{x.pill[0]}</span>}</span>;

export function PatientRow({ row, n, solid, at, again }: { row: Row<Item>; /** N opens this one */ n: boolean; /** the one row of the list with a real button */ solid?: boolean; /** the entry somebody came here for */ at?: string; /** asked for once more */ again?: number }) {
  const [main, ...rest] = row.items, [of, setOf] = useState(""), box = useRef<HTMLDivElement>(null);      // of: what stood in the row when it was opened
  const [here, setHere] = useState(""), [shut, setShut] = useState(false), it = !!at && row.items.some((x) => x.key === at), stays = !!here && row.items.some((x) => x.key === here);      // it may come later than the row: every list answers in its own time
  useEffect(() => { if (!it) return; setHere(at!); setShut(false); const e = box.current!; e.scrollIntoView({ block: "center" }); e.classList.add("hereitis"); setTimeout(() => e.classList.remove("hereitis"), 2600); }, [it, again]);
  // here, first or booked: the row says that, the rest is "Also". Somebody who is not here has just "2 things"
  const together = rest.length > 0 && !["first", "here", "day"].includes(row.group), others = together ? row.items : rest, menu = !together && !main.gone && main.menu || [];
  // another booking of the same patient now stands in the row: what was open closes, it never changes hands
  const shown = of === main.key || stays && !shut, form = others.some((x) => x.form || x.open), more = others.length > 0 || menu.length > 0, open = more && (shown || form);
  const flip = () => { if (form && !shown) return; setShut(shown); setOf(shown ? "" : main.key); };
  const lent = !open && !main.gone && !main.act && !menu.length ? others.find((x) => x.group === "day" && x.act) : undefined;   // they are booked today and wait for a doctor's answer: check in with one press all the same
  const p = main.p, age = ageOf(row.items.find((x) => x.p?.dob)?.p?.dob), goes = main.visit && !together && !main.gone;
  const words = others.filter((x, k) => others.findIndex((y) => y.what === x.what) === k).map((x, k) => <span key={x.key}>{k > 0 && ", "}{!x.gone && (x.hot || x.group === "first") ? <b className="bad">{x.what}</b> : x.what}</span>);
  const act = main.gone || together ? undefined : main.act ?? lent?.act, text = !together && !act && !main.gone ? main.menuText : undefined;
  const arrow = more && <Arrow open={open} of={[whoIs(main), ...new Set(others.map((x) => x.what))].join(", ")} text={text} off={form && !shown /* a form is open in it */} flip={flip} />;
  return (
    <div ref={box} className={"li" + (main.next && !together ? " next" : "") + (row.group === "first" ? " first" : "") + (row.group === "done" ? " dim" : "") + (goes || more ? " goes" : "")} data-testid={(!together && main.testid) || "pl-row"} data-patient={p?.patient_id ?? undefined} data-what={row.items.map((x) => x.what).join(" · ")}
      onClick={goes ? onRow(main.visit!) : more ? onRow(flip) : undefined}>
      <span className={"t" + (main.long ? " long" : "")}>{main.time ?? dayOf(main.at)}</span>
      <span className="n">{!p?.last_name ? <b>{main.name ?? "Nobody in particular"}</b> : main.visit && !together ? <button type="button" className="nc-name" onClick={main.visit}><b>{nameOf(p)}</b></button>
        : <a className="nmlink" href={link(`/patient?id=${p.patient_id}`)}>{nameOf(p)}</a>}{age != null && <span> {age}</span>}</span>
      <div className="w">{together ? <span>{others.length} things: {words}</span> : main.line}{main.next && !together && main.facts?.()} {p && <LanguageChip p={p} />}
        {!together && rest.length > 0 && <span className="also">Also: {words}</span>}</div>
      {together ? <span className="s" /> : <Pill x={main} />}
      <span className="a">{act && <Word act={act} solid={solid} kbd={n} />}{arrow}</span>
      {!together && <Below key={main.key} x={main} />}
      {more && <div className="more things" hidden={!open}>
        {others.map((x) => <div key={x.key} className="thing" data-testid={x.testid ?? "pl-thing"}><div className="w">{x.line}</div><Pill x={x} />
          {!x.gone && (x.act || !!x.menu?.length) && <Choices of={whoIs(x)} acts={[...(x.act ? [x.act] : []), ...(x.menu ?? [])]} />}<Below x={x} /></div>)}
        {menu.length > 0 && <Choices key={main.key} of={whoIs(main)} acts={menu} />}</div>}
    </div>);
}
