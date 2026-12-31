"use client";
// The rows of the one patient list. Every source (useVisits, useTasks, useDay, useFollowUps, useToMove, Calls.tsx) describes its entries as `Item`; here they all look
// the same: when | who | what is going on | state | ONE button, and what is needed rarely behind the three dots. Several things about one patient are one row: with somebody who is
// here the others stand below as "Also: ...", else it reads "2 things: ...", and "Show" unfolds them, each with its own button.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { link } from "@/lib/api";
import { ageOf, dateWords } from "@/lib/time";
import type { Entry, Row } from "@/lib/patientList";
import { LanguageChip } from "@/components/Language";
import { moved } from "@/components/Calls";
import { Msg } from "@/components/Shell";
import { Menu, MenuItem } from "@/components/encounter/Menu";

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

const Button = ({ act, strong, kbd }: { act: Act; strong?: boolean; kbd?: boolean }) =>
  <button type="button" className={(strong ? "primary " : "") + "mini"} aria-label={act.aria} aria-expanded={act.open} disabled={act.off} onClick={(e) => { e.stopPropagation(); void act.run(); }}>{act.label}{kbd && <> <kbd>N</kbd></>}</button>;

function Acts({ x, strong, kbd }: { x: Item; strong?: boolean; kbd?: boolean }) {
  if (x.gone) return <span className="a" />;      // ended meanwhile; its row stays only until the open form is closed
  const who = x.p?.last_name ? nameOf(x.p) : x.name ?? "";
  return <span className="a" onClick={(e) => e.stopPropagation()}>
    {x.act && <Button act={x.act} strong={strong || x.strong} kbd={kbd} />}
    {!!x.menu?.length && <Menu label={`More for ${who}`} text={x.menuText} testId="row-menu">{x.menu.map((m) => <MenuItem key={m.label} aria-label={m.aria} disabled={m.off} onClick={() => void m.run()}>{m.label}</MenuItem>)}</Menu>}
  </span>;
}
const Below = ({ x }: { x: Item }) => x.gone ? null : <>{x.form && <div className="more">{x.form}</div>}{x.body && <div className="more" hidden={!x.open}>{x.body}</div>}</>;
const Pill = ({ x }: { x: Item }) => <span className="s">{x.gone ? <span className="pill">done meanwhile</span> : x.pill && <span className={"pill " + (x.pill[1] ?? "")}>{x.pill[0]}</span>}</span>;

export function PatientRow({ row, n, at }: { row: Row<Item>; /** N opens this one */ n: boolean; /** the entry somebody came here for */ at?: string }) {
  const [main, ...rest] = row.items, [shown, show] = useState(false), box = useRef<HTMLDivElement>(null);
  const it = !!at && row.items.some((x) => x.key === at);      // it may come later than the row: every list answers in its own time
  useEffect(() => { if (!it) return; show(true); const e = box.current!; e.scrollIntoView({ block: "center" }); e.classList.add("hereitis"); setTimeout(() => e.classList.remove("hereitis"), 2600); }, [it]);
  // here, first or booked: the row says that, the rest is "Also". Somebody who is not here has just "2 things"
  const together = rest.length > 0 && !["first", "here", "day"].includes(row.group), others = together ? row.items : rest, open = shown || others.some((x) => x.form || x.open);
  useEffect(() => { if (!rest.length) show(false); }, [rest.length]);
  const lent = !open && !main.gone && !main.act && !main.menu?.length ? others.find((x) => x.group === "day" && x.act) : undefined;   // they are booked today and wait for a doctor's answer: check in with one press all the same
  const p = main.p, age = ageOf(row.items.find((x) => x.p?.dob)?.p?.dob), said = [...new Set(others.map((x) => x.what))].join(", ");
  const words = others.filter((x, k) => others.findIndex((y) => y.what === x.what) === k).map((x, k) => <span key={x.key}>{k > 0 && ", "}{!x.gone && (x.hot || x.group === "first") ? <b className="bad">{x.what}</b> : x.what}</span>);
  const toggle = <button type="button" className="mini" aria-expanded={open} aria-label={`${open ? "Close" : "Show"} ${p ? nameOf(p) : ""}: ${said}`} data-testid="row-show" disabled={open && !shown /* a form is open in it */} onClick={(e) => { e.stopPropagation(); show(!open); }}>{open ? "Close" : together ? others.length === 2 ? "Show both" : `Show all ${others.length}` : "Show"}</button>;
  return (
    <div ref={box} className={"li" + (main.next && !together ? " next" : "") + (row.group === "first" ? " first" : "") + (row.group === "done" ? " dim" : "") + (main.visit && !together && !main.gone ? " goes" : "")} data-testid={(!together && main.testid) || "pl-row"} data-patient={p?.patient_id ?? undefined} data-what={row.items.map((x) => x.what).join(" · ")}
      onClick={main.visit && !together ? (e) => { if (!(e.target as Element).closest("a, button, input, .more") && !String(getSelection())) main.visit!(); } : undefined}>
      <span className={"t" + (main.long ? " long" : "")}>{main.time ?? dayOf(main.at)}</span>
      <span className="n">{!p?.last_name ? <b>{main.name ?? "Nobody in particular"}</b> : main.visit && !together ? <button type="button" className="nc-name" onClick={main.visit}><b>{nameOf(p)}</b></button>
        : <a className="nmlink" href={link(`/patient?id=${p.patient_id}`)}>{nameOf(p)}</a>}{age != null && <span> {age}</span>}</span>
      <div className="w">{together ? <span>{others.length} things: {words}</span> : main.line}{main.next && !together && main.facts?.()} {p && <LanguageChip p={p} />}
        {!together && rest.length > 0 && <span className="also"><span>Also: {words}</span> {toggle}</span>}</div>
      {together ? <span className="s" /> : <Pill x={main} />}
      {together ? <span className="a">{toggle}</span> : lent ? <span className="a"><Button act={lent.act!} /></span>  : <Acts key={`acts ${main.key}` /* another booking of the same patient: an open menu closes, it never changes hands */} x={main} strong={main.next || row.group === "first"} kbd={n} />}
      {!together && <Below key={main.key} x={main} />}
      {others.length > 0 && <div className="more things" hidden={!open}>{others.map((x) => <div key={x.key} className="thing" data-testid={x.testid ?? "pl-thing"}><div className="w">{x.line}</div><Pill x={x} /><Acts x={x} /><Below x={x} /></div>)}</div>}
    </div>);
}
