"use client";
// The money of a pair of glasses: its price, line by line, what was paid, the receipt (backend/app/glasses_money.py has the rules). Recorded only: no card is charged and no vision insurer hears of it.
import { useState } from "react";
import { cents, money, price, type Line, type Price, type PriceList } from "@/lib/glassesMoney";
import { lensWords, type Pair } from "@/lib/glassesShop";
import { dateWords } from "@/lib/time";
import { Head, longDay, Sheet, usd } from "@/components/Paper";
import { nameOf, Word } from "@/components/list/Rows";

export const HOW: [string, string][] = [["card", "Card"], ["cash", "Cash"], ["check", "Check"], ["other", "Other"]];
/** What a person adds to the price list. Amounts stay as typed. */
export type Typed = { typed: Record<string, string>; items: { what: string; amount: string }[]; discount: string | null; why: string; plan: string; plan_pays: string | null };
export const startAt = (p: Price | null): Typed => ({ typed: Object.fromEntries((p?.lines ?? []).filter((l) => l[3] && l[0] !== "item").map((l) => [l[0], l[2]])), items: (p?.lines ?? []).filter((l) => l[0] === "item").map((l) => ({ what: l[1], amount: l[2] })),
  discount: p && Number(p.discount) ? p.discount : null, why: p?.why ?? "", plan: p?.plan ?? "", plan_pays: p && Number(p.plan_pays) ? p.plan_pays : null });
const amountOk = (x: string) => /^\d{1,4}(\.\d{1,2})?$/.test(x.trim());

/** What these boxes come to. `price`: all is said. `says`: why not yet. `touched`: somebody has typed something, so it must not be left out in silence. */
export function worked(of: [string, string][], listed: PriceList, was: Price | null, v: Typed): { price: Price | null; missing: string[]; says: string; touched: boolean; body: object | null } {
  const byUs = (k: string) => !!was?.lines.some((l) => l[0] === k && l[3]), need = of.filter(([k]) => byUs(k) || listed[k] == null && !was?.lines.some((l) => l[0] === k)), typed = Object.fromEntries(need.filter(([k]) => v.typed[k]?.trim()).map(([k]) => [k, v.typed[k].trim()]));
  const touched = !!Object.keys(typed).length || v.items.length > 0 || !!v.discount?.trim() || !!v.plan_pays?.trim(), no = (says: string, missing: string[] = []) => ({ price: null, missing, says, touched, body: null });
  const odd = [...Object.values(typed), ...v.items.map((x) => x.amount), v.discount ?? "", v.plan_pays ?? ""].find((x) => x.trim() && !amountOk(x));
  if (odd) return no(`“${odd}” is no amount`);
  if (v.items.some((x) => x.what.trim().length < 2 || !x.amount.trim())) return no("name the added item and its price, or take it off");
  const empty = need.filter(([k]) => byUs(k) && !typed[k]).map(([, name]) => name);      // it was typed once and is taken out now: that is no price, not the old one
  if (empty.length) return no(`no price yet for: ${empty.join(", ")}`, empty);
  const ask = { typed, items: v.items.map((x): [string, string] => [x.what.trim(), x.amount.trim()]), discount: v.discount?.trim() || "0", why: v.why.trim() || null, plan: v.plan.trim() || null, plan_pays: v.plan_pays?.trim() || "0" }, p = price(of, listed, was, ask);
  if ("missing" in p) return no(`no price yet for: ${p.missing.join(", ")}`, p.missing);
  if ("error" in p) return no(p.error);
  return { price: p, missing: [], says: "", touched, body: { ...ask, why: p.why, plan: p.plan, items: ask.items.map(([what, amount]) => ({ what, amount })), pays: p.pays } };
}

const Row = ({ name, amount, cls }: { name: React.ReactNode; amount: React.ReactNode; cls?: string }) => <div className={cls}><span>{name}</span><span>{amount}</span></div>;
const below = (p: Price): [string, string][] => [...(Number(p.discount) ? [[`Discount: ${p.why}`, `−${usd(p.discount)}`]] : []), ...(Number(p.tax) ? [[`Sales tax, ${p.rate}%`, usd(p.tax)]] : []), ...(Number(p.plan_pays) ? [[`${p.plan} pays`, `−${usd(p.plan_pays)}`]] : [])] as [string, string][];

/** The boxes: what the price list says stands there, what it lacks is typed. */
export function PriceBoxes({ of, listed, was, v, set }: { of: [string, string][]; listed: PriceList; was: Price | null; v: Typed; set: (v: Typed) => void }) {
  const w = worked(of, listed, was, v), fixed = (k: string) => { const l = was?.lines.find((x) => x[0] === k); return l ? (l[3] ? null : l[2]) : listed[k]; };
  const box = (label: string, x: string, on: (t: string) => void, hint?: string) => <input aria-label={label} className="amt" inputMode="decimal" maxLength={7} autoComplete="off" placeholder={hint ?? "0.00"} value={x} onChange={(e) => on(e.target.value)} />;
  return <div className="gbill" data-testid="price-boxes">
    {of.map(([k, name]) => <Row key={k} name={name} amount={fixed(k) != null ? usd(fixed(k)) : <>$ {box(`Price of ${name}`, v.typed[k] ?? "", (t) => set({ ...v, typed: { ...v.typed, [k]: t } }))}</>} />)}
    {v.items.map((x, n) => { const to = (y: Partial<typeof x>) => set({ ...v, items: v.items.map((z, m) => (m === n ? { ...z, ...y } : z)) });
      return <Row key={n} name={<><input aria-label="Item" maxLength={80} value={x.what} placeholder="e.g. case, frame from the lab" onChange={(e) => to({ what: e.target.value })} /><Word act={{ label: "Take off", aria: `Take off: ${x.what || "this item"}`, run: () => set({ ...v, items: v.items.filter((_, m) => m !== n) }) }} /></>} amount={<>$ {box("Price of the item", x.amount, (t) => to({ amount: t }))}</>} />; })}
    {v.discount !== null && <Row name={<input aria-label="Why there is a discount" maxLength={120} value={v.why} placeholder="Why is there a discount?" onChange={(e) => set({ ...v, why: e.target.value })} />} amount={<>− $ {box("Discount", v.discount, (t) => set({ ...v, discount: t }))}</>} />}
    {w.price && Number(w.price.tax) > 0 && <Row name={`Sales tax, ${w.price.rate}%`} amount={usd(w.price.tax)} />}
    {v.plan_pays !== null && <Row name={<input aria-label="Vision plan" maxLength={80} value={v.plan} placeholder="Which vision plan?" onChange={(e) => set({ ...v, plan: e.target.value })} />} amount={<>− $ {box("The plan pays", v.plan_pays, (t) => set({ ...v, plan_pays: t }))}</>} />}
    <Row cls="sum" name="Patient pays" amount={w.price ? <b data-testid="pays">{usd(w.price.pays)}</b> : <span className={w.touched ? "warn" : "muted"}>{w.says[0].toUpperCase() + w.says.slice(1)}</span>} />
    <div className="choices">{v.items.length < 8 && <Word act={{ label: "Add an item", run: () => set({ ...v, items: [...v.items, { what: "", amount: "" }] }) }} />}<Word act={{ label: v.discount === null ? "Discount" : "No discount", run: () => set({ ...v, discount: v.discount === null ? "" : null, why: "" }) }} /><Word act={{ label: v.plan_pays === null ? "Vision plan" : "No vision plan", run: () => set({ ...v, plan_pays: v.plan_pays === null ? "" : null, plan: "" }) }} /></div>
    {v.plan_pays !== null && <p className="muted sm">What the plan told you it pays. Nothing is sent to it, and nobody here follows whether its money came.</p>}
  </div>;
}

/** The price while an order is typed: one line that says it, the boxes behind "Change". They open by themselves when the price list lacks something. */
export function PriceLine({ of, listed, v, set, paid }: { of: [string, string][]; listed: PriceList; v: Typed; set: (v: Typed) => void; paid?: { number: number; amount: number } | null }) {
  const [open, setOpen] = useState<boolean | null>(null), w = worked(of, listed, null, v), some = Object.keys(listed).some((k) => k !== "frame"), show = open ?? ((some && !!w.missing.length) || w.touched), left = w.price && paid ? cents(w.price.pays) - cents(paid.amount) : null;
  return <div className="fld gprice" data-testid="order-price"><span>Price</span><div>
    {!show && <div className="row">{w.price ? <b>{usd(w.price.pays)}</b> : <span className="muted">Not entered. {!some && "There is no price list yet: an administrator enters it in Settings."}</span>}<Word act={{ label: w.price ? "Change" : "Enter it", aria: w.price ? "Change the price" : "Enter the price", run: () => setOpen(true) }} /></div>}
    {show && <PriceBoxes of={of} listed={listed} was={null} v={v} set={set} />}
    {paid && <p className="muted sm">{usd(paid.amount)} was paid for order {paid.number} and goes over{left !== null && (left > 0 ? `: ${usd(money(left))} is left to pay` : left < 0 ? `: ${usd(money(-left))} goes back to the patient` : ": nothing is left to pay")}.</p>}</div></div>;
}

const paidWords = (x: Pair["money"]["payments"][number]) => `${x.kind === "refund" ? "Given back" : "Paid"} ${dateWords(x.day)}${x.method === "other" ? "" : `, ${x.method}`}`;
/** Price, payments and what is open, in the opened row of a pair. */
export function Bill({ o, asks }: { o: Pair; /** the clinic has a price list */ asks: boolean }) {
  const m = o.money, p = m.price;
  if (!m.holds) return null;
  if (!p && !m.payments.length) return asks && o.state !== "cancelled" ? <p className="warn sm">No price yet.</p> : null;
  return <div className="gbill" data-testid="bill">
    {p?.lines.map((l: Line, i) => <Row key={i} name={l[1]} amount={usd(l[2])} />)}{p && below(p).map(([n, a]) => <Row key={n} name={n} amount={a} />)}
    {p && <Row cls="sum" name={o.over ? `Price, before the order was ${o.over}` : "Patient pays"} amount={usd(p.pays)} />}
    {m.payments.map((x) => <Row key={x.payment_id} name={<>{paidWords(x)} <span className="muted">{x.by && `(${x.by})`}</span></>} amount={`${x.kind === "refund" ? "" : "−"}${usd(x.amount)}`} />)}
    {o.over && !!m.due && <Row name="The clinic keeps" amount={usd(m.due)} />}
    {m.left !== null && (m.payments.length > 0 || m.left < 0) && <Row cls="sum" name={m.left < 0 ? "To give back" : "Left to pay"} amount={<b data-testid="left">{usd(Math.abs(m.left))}</b>} />}</div>;
}

/** On paper: what was bought, what was paid and when, what is open. No lens powers and no diagnosis stand on it. */
export function GlassesReceipt({ o, clinic, today }: { o: Pair; clinic: any; today: string }) {
  const m = o.money, p = m.price, R = ([name, amount]: [React.ReactNode, React.ReactNode], i: number) => <tr key={i}><th>{name}</th><td>{amount}</td></tr>;
  return <Sheet data-testid="glasses-receipt" what={`Receipt for glasses, order ${o.number}`} who={nameOf(o)}><Head c={clinic} />
    <h1>Receipt for glasses</h1><p>{o.first_name} {o.last_name}, order {o.number} of {longDay(o.ordered_at)}: {lensWords(o).toLowerCase()}. Printed {longDay(today)}.</p>
    {o.over && <p><b>These glasses were {o.over} on {longDay(o.since)}.</b></p>}
    {p && <table className="plain"><tbody>{([...p.lines.map((l) => [l[1], usd(l[2])]), ...below(p), [<b key="p">{o.over ? "Price" : "You pay"}</b>, <b key="a">{usd(p.pays)}</b>]] as [React.ReactNode, React.ReactNode][]).map(R)}</tbody></table>}
    {m.payments.length > 0 && <table className="plain"><tbody>{m.payments.map((x, i) => R([`${x.kind === "refund" ? "Given back" : "Paid"}, ${longDay(x.day)}`, `${usd(x.amount)}${x.method === "other" ? "" : `, ${x.method}`}`], i))}</tbody></table>}
    {o.over && !!m.due && <p>The clinic keeps {usd(m.due)}.</p>}
    {m.left !== null && <p className="ask"><span>{m.left < 0 ? "We owe you" : "Left to pay"}</span> <b>{usd(Math.abs(m.left))}</b></p>}
    <footer>{!o.over && "Thank you. "}Please keep this page{clinic?.phone ? `. Questions: ${clinic.phone}` : ""}.</footer></Sheet>;
}
