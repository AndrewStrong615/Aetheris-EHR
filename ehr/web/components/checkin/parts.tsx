"use client";
// The questions of the check-in tablet, as large cards to press. The staff's own form for the history (components/checkin/History.tsx) uses the same parts.
// Nothing is ever chosen in advance, and "None of these" is an answer of its own: a question nobody answered stays "not asked".
import Q from "@/lib/checkin_questions.json";

export type Eye = "OD" | "OS" | "OU" | "NA";
export type Said = { health: string[]; health_none: boolean; eyes: string[]; eyes_none: boolean; operations: { what: string; eye: Eye }[]; operations_other: string; operations_none: boolean; family: { what: string; who: string[] }[]; family_none: boolean;
  social: { smoking: string | null; alcohol: string | null; driving: string | null }; other: string };
export const NOTHING_SAID: Said = { health: [], health_none: false, eyes: [], eyes_none: false, operations: [], operations_other: "", operations_none: false, family: [], family_none: false, social: { smoking: null, alcohol: null, driving: null }, other: "" };
type Part = { said: Said; set: (x: Partial<Said>) => void };

/** One card to press. It is a switch: pressed again, it is not chosen any more. */
export const Pick = ({ on, press, children }: { on: boolean; press: () => void; children: React.ReactNode }) => <button type="button" className={"pick" + (on ? " on" : "")} aria-pressed={on} onClick={press}><i aria-hidden="true" />{children}</button>;
/** One of a few. Pressed again, the answer is taken back. */
export function Tray({ label, of, is, set, named }: { label: string; of: [string, string][]; is: string | null | undefined; set: (x: any) => void; named?: boolean }) {
  return <div className="trayrow">{named !== false && <span>{label}</span>}<span className="tray" role="group" aria-label={label}>{of.map(([k, text]) => <button key={k} type="button" aria-pressed={is === k} onClick={() => set(is === k ? null : k)}>{text}</button>)}</span></div>;
}
export const EYES: [Eye, string][] = [["OD", "Right eye"], ["OS", "Left eye"], ["OU", "Both eyes"]];
const flip = (all: string[], k: string) => (all.includes(k) ? all.filter((x) => x !== k) : [...all, k]);

/** Diseases: pressed is yes, "None of these" is no to all the others. */
export function Diseases({ said, set, part, pregnant }: Part & { part: "health" | "eyes"; pregnant?: boolean }) {
  const of = [...(Q[part] as string[][]), ...(part === "health" && pregnant ? [Q.pregnant] : [])], none = `${part}_none` as "health_none" | "eyes_none";
  return <div className="picks2">{of.map(([k, name]) => <Pick key={k} on={said[part].includes(k)} press={() => set({ [part]: flip(said[part], k), [none]: false })}>{name}</Pick>)}
    <Pick on={said[none]} press={() => set({ [none]: !said[none], ...(!said[none] && { [part]: [] }) })}>None of these</Pick></div>;
}
export function Operations({ said, set }: Part) {
  const has = (k: string) => said.operations.find((x) => x.what === k);
  return <><div className="picks2">{Q.operations.map(([k, name]) => <div key={k} className="withmore"><Pick on={!!has(k)} press={() => set({ operations: has(k) ? said.operations.filter((x) => x.what !== k) : [...said.operations, { what: k, eye: "NA" }], operations_none: false })}>{name}</Pick>
      {has(k) && <Tray label={`${name}: which eye?`} named={false} of={EYES} is={has(k)!.eye} set={(eye) => set({ operations: said.operations.map((x) => (x.what === k ? { ...x, eye: eye ?? "NA" } : x)) })} />}</div>)}
      <Pick on={said.operations_none} press={() => set({ operations_none: !said.operations_none, ...(!said.operations_none && { operations: [], operations_other: "" }) })}>None of these</Pick></div>
    <label>Another eye operation, or anything you want to add<input autoComplete="off" maxLength={300} value={said.operations_other} onChange={(e) => set({ operations_other: e.target.value, ...(e.target.value.trim() && { operations_none: false }) })} /></label></>;
}
export function Family({ said, set }: Part) {
  const has = (k: string) => said.family.find((x) => x.what === k);
  return <div className="picks2">{Q.family.map(([k, name]) => <div key={k} className="withmore"><Pick on={!!has(k)} press={() => set({ family: has(k) ? said.family.filter((x) => x.what !== k) : [...said.family, { what: k, who: [] }], family_none: false })}>{name}</Pick>
      {has(k) && <div className="trayrow"><span className="tray" role="group" aria-label={`${name}: who in the family?`}>{Q.relatives.map(([w, text]) => <button key={w} type="button" aria-pressed={has(k)!.who.includes(w)} onClick={() => set({ family: said.family.map((x) => (x.what === k ? { ...x, who: flip(x.who, w) } : x)) })}>{text}</button>)}</span></div>}</div>)}
    <Pick on={said.family_none} press={() => set({ family_none: !said.family_none, ...(!said.family_none && { family: [] }) })}>None of these</Pick></div>;
}
export const Social = ({ said, set }: Part) => <>{(Object.entries(Q.social) as [keyof Said["social"], [string, [string, string][]]][]).map(([k, [ask, of]]) => <Tray key={k} label={ask} of={of} is={said.social[k]} set={(x) => set({ social: { ...said.social, [k]: x } })} />)}</>;
