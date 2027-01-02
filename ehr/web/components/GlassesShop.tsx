"use client";
// The pieces of the glasses shop (app/glasses/page.tsx): ordering a pair from the signed prescription, one pair as a row that opens, the sheet for the lab, and the line on the patient's page.
// Calm rows, see components/list/DESIGN.md: the next step stands at the end of the row in words, everything rare in the opened row, one real button per page.
import { useEffect, useRef, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { at, EXTRAS, findFrames, lensWords, MATERIAL, SAID, settled, STATE, stopped, USE, type Frame, type OfPatient, type Pair, type Use } from "@/lib/glassesShop";
import { askBeforeLeaving } from "@/lib/keys";
import { dateWords } from "@/lib/time";
import { parts, type PriceList } from "@/lib/glassesMoney";
import { Bill, HOW, PriceBoxes, PriceLine, startAt, worked } from "@/components/GlassesMoney";
import { Head, longDay, Sheet, usd } from "@/components/Paper";
import { Arrow, Choices, nameOf, onRow, Word, type Act } from "@/components/list/Rows";
import { TryAgain } from "@/components/TryAgain";

const inDays = (today: string, n: number) => { const d = new Date(today + "T12:00:00"); d.setDate(d.getDate() + n); return d.toLocaleDateString("en-CA"); };
const born = (s: string | null) => (s ? new Date(s + "T12:00:00").toLocaleDateString("en-US") : "");
function Tray<T extends string>({ name, all, v, set, many }: { name: string; all: [T, string][]; v: T[]; set: (x: T) => void; many?: boolean }) {
  return <div className="fld"><span>{name}</span><span className="tray" role="group" aria-label={name + (many ? ", several are possible" : "")}>{all.map(([k, t]) => <button key={k} type="button" aria-pressed={v.includes(k)} onClick={() => set(k)}>{t}</button>)}</span></div>;
}

/** What goes to the lab, on paper: the prescription's numbers, where the eyes look through, the frame. */
export function LabSheet({ o, clinic }: { o: Pair; clinic: any }) {
  const H = o.height_od != null;
  return <Sheet data-testid="lab-sheet" what={`Glasses order ${o.number}`} who={nameOf(o)}>
    <Head c={clinic} />
    <h1>Glasses order {o.number}</h1>
    <p>{nameOf(o)}. Ordered {longDay(o.ordered_at)}{o.instead_of_number && <b>. This replaces order {o.instead_of_number}: do not make that one</b>}.</p>
    <table data-testid="lab-numbers"><thead><tr>{["", "Sphere", "Cylinder", "Axis", "Prism", "Add", "PD (far)", ...(H ? ["Height"] : [])].map((x) => <th key={x}>{x}</th>)}</tr></thead>
      <tbody>{o.cells.map((r, i) => <tr key={r[0]}>{r.map((x, k) => <td key={k}>{k ? x || "none" : <b>{x}</b>}</td>)}<td>{(i ? o.pd_os : o.pd_od).toFixed(1)} mm</td>{H && <td>{(i ? o.height_os : o.height_od)!.toFixed(1)} mm</td>}</tr>)}</tbody></table>
    <table className="plain"><tbody>
      <tr><th>Made for</th><td><b>{USE[o.use]}</b>{o.use === "reading" && `. The add goes into the lens: right ${o.right}, left ${o.left}`}{o.use === "distance" && o.cells.some((r) => r[5] && r[5] !== "–") && ". Without the add"}</td></tr>
      <tr><th>Lens</th><td>{[MATERIAL[o.material], ...o.extras].join(", ")}</td></tr>
      <tr><th>Frame</th><td>{o.frame}{o.frame_id ? (o.instead_of_number ? ` (enclosed, unless you still have it from order ${o.instead_of_number})` : " (enclosed)") : ""}</td></tr>
      {o.note && <tr><th>Note</th><td>{o.note}</td></tr>}
      <tr><th>Expected back</th><td>{longDay(o.due)}</td></tr>
      <tr><th>Prescribed by</th><td>{o.doctor}, exam of {longDay(o.date_of_service)}, good until {longDay(o.expires_on)}</td></tr></tbody></table>
    <footer>The height is measured from the lower edge of the lens. If a number cannot be made, call us{clinic?.phone ? ` at ${clinic.phone}` : ""} before you change it.</footer>
  </Sheet>;
}

/** A new pair, or one in the place of `instead`. Use, material and frame are never chosen in advance. */
export function OrderForm({ of, frames, today, instead, close, done, stale }: { of: OfPatient; frames: Frame[]; today: string; instead?: Pair | null; close: () => void; done: (o: Pair) => unknown; stale: () => unknown }) {
  const rx = of.rx!, i = instead;      // both may be read anew while the form is open (stale): what was typed stays
  const [use_, setUse] = useState<Use | "">(i && rx.uses.includes(i.use) ? i.use : ""), [material, setMaterial] = useState(i?.material ?? ""), [extras, setExtras] = useState<string[]>(i?.extras ?? []);
  const [n, setN] = useState({ pd_od: i ? String(i.pd_od) : "", pd_os: i ? String(i.pd_os) : "", height_od: i?.height_od ? String(i.height_od) : "", height_os: i?.height_os ? String(i.height_os) : "" });
  const [frame, setFrame] = useState<Frame | null>(i && i.state !== "picked" && frames.find((f) => f.frame_id === i.frame_id) || null), [other, setOther] = useState(!!i?.own_frame), [own, setOwn] = useState(i?.own_frame ?? ""), [find, setFind] = useState("");
  const [note, setNote] = useState(i?.note ?? ""), [noting, setNoting] = useState(!!i?.note), [due, setDue] = useState(inDays(today, 10)), [back, setBack] = useState<boolean | null>(null);
  const [pv, setPv] = useState(startAt(i?.state !== "picked" && i?.money.holds ? i.money.price : null)), [look, setLook] = useState<string[]>([]), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const use = use_ && rx.uses.includes(use_) ? use_ : "";
  const bill = use && material && (other || frame) ? parts(use, material, extras, other ? null : frame!.name) : null, listed: PriceList = { ...of.prices, ...(frame?.price != null && { frame: frame.price }) }, cost = bill && worked(bill, listed, null, pv), over = i && i.state !== "picked" && i.money.holds && i.money.paid ? { number: i.number, amount: i.money.paid } : null;
  const typed = !!(use || material || n.pd_od || n.pd_os || frame || own || note), tall = use === "bifocal" || use === "progressive";
  useEffect(() => askBeforeLeaving(() => (typed ? "These glasses are not ordered yet. Leave and lose what you typed?" : "")), [typed]);
  const found = findFrames(frames, find), left = !!i?.frame_id && i.state !== "picked" && i.frame_id !== frame?.frame_id;      // left: the frame of the old order stays over
  const changed = <T,>(f: (x: T) => void) => (x: T) => { setLook([]); f(x); };      // what was read belongs to what stood there
  const save = async () => {
    const no = [!use && "what the glasses are for", !material && "the lens material", !(other ? own.trim() : frame) && "the frame", left && back === null && `where the frame of order ${i!.number} is`].filter(Boolean);
    if (no.length) return setErr(`Please say ${no.join(", ")}.`);
    if (cost && !cost.price && (cost.touched || over)) return setErr(`The price: ${cost.says}.`);      // typed and not finished, or paid already: never left out in silence
    setBusy(true); setErr("");
    try {
      const o = await api(`/encounters/${rx.encounter_id}/glasses-orders`, { body: { rx_id: rx.rx_id, use, material, extras, pd_od: n.pd_od, pd_os: n.pd_os, height_od: tall ? n.height_od : null, height_os: tall ? n.height_os : null, frame_id: other ? null : frame!.frame_id, own_frame: other ? own.trim() : null,
        note: note.trim() || null, due, looked: look, price: cost?.body ?? null, ...(i && { instead_of: i.order_id, instead_step: at(i), frame_back: !!back }) } });
      done(o);
    } catch (x: any) { if (x?.detail?.code === "look") setLook(x.detail.lines); else { setErr(errText(x)); if (x?.status === 409) { setLook([]); void stale(); } } }
    setBusy(false);
  };
  const num = (k: keyof typeof n, label: string, min: number) => <label className="fld">{label}<input type="number" inputMode="decimal" required min={min} max={40} step={0.5} value={n[k]} onChange={(e) => changed((v: string) => setN({ ...n, [k]: v }))(e.target.value)} /></label>;
  return <form className="card receive gorder" data-testid="glasses-form" onSubmit={(e) => { e.preventDefault(); if (!busy) void save(); }}>
    <div><h2>{i ? `Glasses for ${nameOf(of)}, in the place of order ${i.number}` : `Glasses for ${nameOf(of)}`}</h2><p className="muted sm">Born {born(of.dob)}. Prescription of {dateWords(rx.on)}, good until {dateWords(rx.until)}.</p>
      <div className="gnum" data-testid="rx-numbers"><span><i className="od">Right</i> {rx.od}</span><span><i className="os">Left</i> {rx.os}</span></div></div>
    <Tray name="What for" all={rx.uses.map((u) => [u, USE[u]])} v={use ? [use] : []} set={changed(setUse)} />
    {rx.uses.length === 1 && <p className="muted sm">The prescription has no add, so only distance glasses can be made from it.</p>}
    <Tray name="Lens" all={Object.entries(MATERIAL)} v={material ? [material] : []} set={changed(setMaterial)} />
    <Tray name="Extras" many all={EXTRAS.map((x) => [x, x[0].toUpperCase() + x.slice(1)])} v={extras} set={(x) => setExtras(extras.includes(x) ? extras.filter((y) => y !== x) : [...extras, x])} />
    <div className="gpd">{num("pd_od", "Pupil distance right, mm", 20)}{num("pd_os", "Pupil distance left, mm", 20)}{tall && <>{num("height_od", "Height right, mm", 8)}{num("height_os", "Height left, mm", 8)}</>}</div>
    <p className="muted sm">Each eye from the middle of the nose, looking far.{tall && " The height from the lower edge of the lens."}</p>
    <Tray name="Frame" all={[["ours", "One of ours"], ["other", "The patient’s own, or from the lab"]]} v={[other ? "other" : "ours"]} set={(x) => { setLook([]); setOther(x === "other"); }} />
    {other ? <label className="fld">Which frame<input required minLength={2} maxLength={120} value={own} placeholder="e.g. own frame, brown, 50-20" onChange={(e) => setOwn(e.target.value)} /></label>
      : frame ? <div className="row"><b>{frame.name}</b><span className={frame.left < 1 ? "warn" : "muted"}>{frame.left} left</span><Word act={{ label: "Another one", run: () => { setLook([]); setFrame(null); setFind(""); } }} /></div>
      : <div><label className="fld">Scan it, or type its name<input value={find} autoComplete="off" spellCheck={false} data-testid="find-frame" onChange={(e) => setFind(e.target.value)} onKeyDown={(e) => { if (e.key !== "Enter") return; e.preventDefault(); if (found.length === 1) setFrame(found[0]); }} /></label>
        {find.trim() && <div className="gfound">{found.slice(0, 6).map((f) => <Word key={f.frame_id} act={{ label: `${f.name}, ${f.left} left`, run: () => { setLook([]); setFrame(f); } }} />)}{!found.length && <span className="muted">No frame of ours is called that.</span>}{found.length > 6 && <span className="muted">{found.length - 6} more, type on.</span>}</div>}</div>}
    {left && <Tray name={`The frame of order ${i!.number}, ${i!.frame}`} all={[["yes", "Is on the shelf again"], ["no", "Is not"]]} v={back === null ? [] : [back ? "yes" : "no"]} set={(x) => setBack(x === "yes")} />}
    <div className="gpd"><label className="fld">Expected back<input type="date" required value={due} onChange={(e) => setDue(e.target.value)} /></label>
      {noting && <label className="fld gnote">Note for the lab<input maxLength={300} value={note} onChange={(e) => changed(setNote)(e.target.value)} /></label>}</div>
    {bill && <PriceLine of={bill} listed={listed} v={pv} set={setPv} paid={over} />}
    {look.length > 0 && <div className="callout" role="alert" data-testid="glasses-look"><b>Please read this again</b><ul>{look.map((x) => <li key={x}>{x}</li>)}</ul></div>}
    {err && <p className="bad" role="alert">{err}</p>}
    <div className="row"><button className="primary" disabled={busy}>{look.length ? "It is right, order and print" : "Order and print for the lab"}</button>{!noting && <Word act={{ label: "Note for the lab", run: () => setNoting(true) }} />}<Word act={{ label: "Close", run: () => { if (!typed || confirm("These glasses are not ordered yet. Close and lose what you typed?")) close(); } }} /></div>
  </form>;
}

type Form = "" | "came" | "later" | "again" | "cancelled" | "kept" | "returned" | "price" | "pay" | "mistake" | "unpaid";
/** One pair. `anew`: order it once more from the prescription that counts now. */
export function PairRow({ o, today, listed, open, flip, done, print, receipt, anew, here, held }: { o: Pair; today: string; /** the price list, and the price of this frame */ listed: PriceList; receipt: (o: Pair) => void; open: boolean; flip: () => void; done: (text: string, cls?: string) => Promise<unknown>; print: (o: Pair) => void; anew: (o: Pair) => void; here?: boolean; /** the list has just moved: the press was meant for another row */ held: () => boolean }) {
  const [form, setForm] = useState<Form>(""), [v, setV] = useState({ right: "", left: "", reason: "", due: "" }), [back, setBack] = useState<boolean | null>(null), [says, setSays] = useState(""), [unmeasured, setUnmeasured] = useState(false), [wrong, setWrong] = useState<string[]>([]), [never, setNever] = useState(false), [pv, setPv] = useState(startAt(null)), [pay, setPay] = useState({ amount: "", how: "", which: "", of: 0 }), [err, setErr] = useState(""), [busy, setBusy] = useState(false), payId = useRef("");      // one number per form: pressed again after a lost answer, it is one payment
  const box = useRef<HTMLDivElement>(null), m = o.money, left = m.left ?? 0, typed = !!form && !!(v.right || v.left || v.reason || form === "price" && JSON.stringify(pv) !== JSON.stringify(startAt(m.price)) || pay.how || form !== "pay" && pay.amount), set = (x: Partial<typeof v>) => setV((y) => ({ ...y, ...x }));
  useEffect(() => askBeforeLeaving(() => (typed ? `What you typed about order ${o.number} is not saved. Leave and lose it?` : "")), [typed]);
  useEffect(() => { if (here) box.current?.scrollIntoView({ block: "center" }); }, [here]);
  const show = (f: Form) => () => { if (held()) return; setForm(form === f && open ? "" : f); setV({ right: "", left: "", reason: "", due: f === "later" || f === "again" ? inDays(today, 7) : "" }); setBack(null); setUnmeasured(false); setWrong([]); setErr(""); setPv(startAt(m.price)); payId.current = crypto.randomUUID(); setPay({ amount: f === "pay" ? Math.abs(left).toFixed(2) : "", how: "", of: left, which: f === "mistake" && m.payments.length === 1 ? m.payments[0].payment_id : "" }); if (!open) flip(); };
  const send = async (path: string, body: object, text: string, paper?: boolean) => {
    if (busy || held()) return; setBusy(true); setErr("");
    try { const now = await api(path, { body }); setForm(""); setWrong([]); if (paper) receipt(now); await done(text); }
    catch (x: any) { if (x?.detail?.code === "unpaid") { if (!open) flip(); set({ reason: "" }); setSays(x.detail.message); setForm("unpaid"); } else if (x?.detail?.code === "differs") { setWrong(x.detail.lines); setNever(!!x.detail.never); } else { setErr(errText(x)); if (form === "") await done(errText(x), "bad"); else if (x?.status === 409) await done(""); } }
    setBusy(false);
  };
  const step = (kind: string, body: object, text: string, paper?: boolean) => send(`/glasses-orders/${o.order_id}/steps`, { kind, step: at(o), ...body }, text, paper);
  const who = nameOf(o), stop = stopped(o), R = o.right !== "balance", L = o.left !== "balance";
  const told: Act = { label: o.state === "told" ? "Told them again" : "Told them", aria: `Told them: ${who}`, off: busy, run: () => step("told", {}, `${who} knows that the glasses are ready.`) };
  const picked: Act = { label: "Picked up", aria: `Picked up: ${who}`, off: busy, run: () => step("picked", {}, `Order ${o.number} picked up by ${who}.`) };
  const due$: Act | null = left > 0 && (!stop || ["picked", "cancelled"].includes(o.state)) ? { label: `Take ${usd(left)}`, aria: `Take ${usd(left)}: ${who}`, open: form === "pay", run: show("pay") } : left < 0 ? { label: `Give back ${usd(-left)}`, aria: `Give back ${usd(-left)}: ${who}`, open: form === "pay", run: show("pay") } : null;
  const next: Act | null = stop ? (o.changed?.what === "corrected" && !o.replaced_by ? { label: "Order anew", aria: `Order anew: ${who}`, run: () => anew(o) } : null)
    : o.state === "lab" ? { label: "They came", aria: `They came: ${who}`, open: form === "came", run: show("came") } : o.state === "came" ? told : o.state === "told" ? due$ ?? picked : due$;
  const may = (k: string) => ({ lab: ["later", "again", "cancelled"], came: ["again", "cancelled"], told: ["again", "cancelled"], picked: ["again", "returned"], cancelled: [] as string[] })[o.state].includes(k);
  const mistaken: Act = { label: "Payment entered by mistake", open: form === "mistake", run: show("mistake") };      // stands in the form "Correct the bill", by itself only where the price cannot change any more
  const acts: Act[] = [
    ...(due$ && next !== due$ ? [due$] : []), ...(!stop && o.state === "told" && next !== picked ? [picked] : []),
    ...(stop && o.state === "lab" ? [{ label: "They came", open: form === "came", run: show("came") }] : []),
    ...(!stop && o.state === "came" ? [picked] : !stop && o.state === "told" ? [told] : []),
    ...(o.todo?.what === "apart" ? [{ label: "Asked the patient", open: form === "kept", run: show("kept") }] : []),
    ...(o.todo?.what === "changed" && (o.state === "picked" || !o.changed!.firm) ? [{ label: o.state === "picked" ? "The patient knows" : "These are still wanted", open: form === "kept", run: show("kept") }] : []),
    ...(o.state !== "cancelled" && !o.replaced_by && !(next?.label === "Order anew") ? [{ label: "Order anew", run: () => anew(o) }] : []),
    ...(!stop && o.state === "lab" ? [{ label: "Print for the lab", run: () => print(o) }] : []),
    ...(may("later") && !stop ? [{ label: "Another day", open: form === "later", run: show("later") }] : []),
    ...(may("again") && !stop && !o.replaced_by ? [{ label: "Have them made again", open: form === "again", run: show("again") }] : []),
    ...(m.holds && o.state !== "cancelled" ? [{ label: !m.price ? "Enter the price" : m.payments.length ? "Correct the bill" : "Change the price", open: form === "price", run: show("price") }] : []),
    ...(m.payments.length ? [{ label: "Receipt", run: () => receipt(o) }, ...(!m.holds || o.state === "cancelled" || form === "mistake" ? [mistaken] : [])] : []),
    ...(may("returned") ? [{ label: "They were returned", open: form === "returned", run: show("returned") }] : []),
    ...(may("cancelled") ? [{ label: "Cancel", open: form === "cancelled", run: show("cancelled") }] : []),
    ...(o.can_go_back ? [{ label: "Take back the last step", off: busy, run: () => step("back", {}, `Order ${o.number}: the last step was taken back.`) }] : [])];
  const submit = (kind: string, body: object, text: string) => (e: React.FormEvent) => { e.preventDefault(); void step(kind, body, text); };
  // what was paid for a pair that is cancelled or came back: how much of it goes back is a person's word, never filled in
  const gives = Number(pay.amount), paid = m.holds ? m.paid ?? 0 : 0, moneyOk = !paid || pay.amount !== "" && gives >= 0 && gives <= paid && (!gives || !!pay.how), goesBack = paid ? { paid, give_back: pay.amount, method: gives && pay.how !== "later" ? pay.how : null, payment_id: gives && pay.how !== "later" ? payId.current : null } : {};
  const amount = (label: string, max: number) => <label className="fld">{label}<input type="number" inputMode="decimal" required min={form === "pay" ? 0.01 : 0} max={max} step={0.01} value={pay.amount} onChange={(e) => setPay({ ...pay, amount: e.target.value })} /></label>;
  const over = (kind: "cancelled" | "returned", button: string, hint: string) => <form className="gform" onSubmit={submit(kind, { reason: v.reason.trim(), frame_back: o.frame_id ? back : null, ...goesBack }, `Order ${o.number} is ${kind}.${gives ? ` ${usd(gives)} ${pay.how === "later" ? "is still to be given back" : "was given back"}.` : ""}`)}><div className="gpd">{why(kind === "cancelled" ? "Why is it cancelled?" : "Why did they come back?", hint)}</div>
    {o.frame_id && <Tray name={`Our frame, ${o.frame}`} all={[["yes", "Is on the shelf again"], ["no", "Is not"]]} v={back === null ? [] : [back ? "yes" : "no"]} set={(x) => setBack(x === "yes")} />}
    {paid > 0 && <div className="gpd">{amount(`How much of the ${usd(paid)} that was paid goes back?`, paid)}</div>}
    {gives > 0 && <Tray name="How it goes back" all={[...HOW, ["later", "Later"]]} v={pay.how ? [pay.how] : []} set={(x) => setPay({ ...pay, how: x })} />}
    <div className="row"><button disabled={busy || !!o.frame_id && back === null || !moneyOk}>{button}</button></div></form>;
  const reading = (k: "right" | "left", want: string) => <label className="fld">{k === "right" ? "Right" : "Left"} lens reads<input required value={v[k]} autoFocus={k === (R ? "right" : "left")} maxLength={80} autoComplete="off" spellCheck={false} placeholder="-2.25 -0.50 x 90" onChange={(e) => { setWrong([]); set({ [k]: e.target.value }); }} /><span className="muted sm">ordered {want}</span></label>;
  const why = (label: string, hint: string) => <label className="fld gnote">{label}<input required minLength={3} maxLength={300} value={v.reason} placeholder={hint} onChange={(e) => set({ reason: e.target.value })} /></label>;
  const bill = parts(o.use, o.material, o.extras, o.frame_id ? o.frame : null), cost = worked(bill, listed, m.price, pv);
  const day = <label className="fld">Expected on<input type="date" required value={v.due} onChange={(e) => set({ due: e.target.value })} /></label>;
  return <div ref={box} className={"li goes" + (here ? " hereitis" : "")} data-testid="pair" data-number={o.number} data-state={o.state} onClick={onRow(() => { if (!form && !held()) flip(); })}>
    <span className="t"><b>{o.number}</b></span>
    <span className="n"><a className="nmlink" href={link(`/patient?id=${o.patient_id}`)}>{who}</a> <span>born {born(o.dob)}</span></span>
    <div className="w"><span className="what">{lensWords(o)}</span><span className="sub2">{o.frame}</span>{o.todo && o.todo.what !== "tell" && <span className={"sub2 " + (o.todo.hot ? "bad" : "warn")} data-testid="pair-says">{o.todo.hot ? <b>{["picked", "cancelled"].includes(o.state) ? "" : "Stop. "}{o.todo.says}</b> : o.todo.says}</span>}{left > 0 && o.todo?.what !== "owes" && !stop && <span className="sub2" data-testid="to-pay">{usd(left)} to pay</span>}</div>
    <span className="s"><span className={"pill" + (stop ? " bad" : "")}>{stop ? (["picked", "cancelled"].includes(o.state) ? "Call them" : "Stop") : o.state === "lab" ? `Due ${dateWords(o.due)}` : o.over === "returned" ? "Returned" : STATE[o.state]}</span></span>
    <span className="a">{next && <Word act={next} />}<Arrow open={open} of={`order ${o.number}, ${who}`} flip={() => { if (!held()) flip(); }} /></span>
    {open && <div className="more things">
      <div className="thing gfacts"><div className="w">
        {stop && o.changed!.firm && o.state !== "picked" ? <p className="bad">The numbers of this order must not be used.</p> : <div className="gnum"><span><i className="od">Right</i> {o.od}</span><span><i className="os">Left</i> {o.os}</span></div>}
        <p className="muted sm">Pupil distance {o.pd_od} / {o.pd_os} mm{o.height_od != null && `, height ${o.height_od} / ${o.height_os} mm`}. {o.doctor && `Prescribed by ${o.doctor}, `}{dateWords(o.date_of_service)}.{o.phone && ` Phone ${o.phone}.`}{o.note && ` Note for the lab: ${o.note}`}</p>
        {o.came && (o.came.measured ? <p className={"sm " + (o.came.wrong.length ? "warn" : "muted")}>The lenses read: right {o.came.right}, left {o.came.left}.{o.came.wrong.length > 0 && ` Kept although: ${o.came.wrong.join(" ")}`}</p> : <p className="warn sm">The lenses were not measured when they came.</p>)}
        {o.changed && settled(o) && <p className="muted sm">{o.changed.says} {o.kept[o.changed.mark].by}: {o.kept[o.changed.mark].reason}</p>}
        <Bill o={o} asks={Object.keys(listed).some((k) => k !== "frame")} />
        <p className="muted sm gsteps">{o.steps.map((s) => <span key={s.n}>{dateWords(s.done_at.slice(0, 10))}: {SAID[s.kind].toLowerCase()}{s.kind === "price" && ` ${usd(s.facts.pays)}`}{s.reason && `, “${s.reason}”`}{s.by && ` (${s.by})`}</span>)}</p></div></div>
      {acts.length > 0 && <Choices of={`order ${o.number}`} acts={acts} />}
      {err && <p className="bad" role="alert">{err}</p>}
      {form === "came" && <form className="gform" onSubmit={submit("came", unmeasured ? { unmeasured, reason: v.reason.trim() } : { right: R ? v.right : null, left: L ? v.left : null, reason: wrong.length ? v.reason.trim() : null }, `Order ${o.number} is here. ${who} can be told.`)}>
        {!unmeasured ? <div className="gpd">{R && reading("right", o.right)}{L && reading("left", o.left)}</div> : <div className="gpd">{why("Why were they not measured?", "e.g. the lab enclosed its own readings")}</div>}
        {wrong.length > 0 && <div className="callout" role="alert" data-testid="lenses-differ"><b>These are not the lenses that were ordered</b><ul>{wrong.map((x) => <li key={x}>{x}</li>)}</ul></div>}
        {wrong.length > 0 && stop && <p className="warn sm">This order is stopped anyway: {o.changed?.what === "corrected" ? "order anew" : "cancel it"}, and tell the lab about the lenses.</p>}
        {wrong.length > 0 && never && !stop && <p className="warn sm">Too far from the order to be kept. Send them back, or order anew.</p>}
        {wrong.length > 0 && !stop && <div className="gpd">{why("What is done about it, and why", "e.g. lab swapped the lenses")}</div>}
        {!wrong.length && !unmeasured && <p className="muted sm">This compares the powers only. Look yourself: pupil distance {o.pd_od} / {o.pd_os} mm{o.height_od != null && `, height ${o.height_od} / ${o.height_os} mm`}, {[o.material, ...o.extras].join(", ")}, {o.frame}.</p>}
        {wrong.length ? !stop && <div className="row"><button type="button" disabled={busy || v.reason.trim().length < 3} onClick={() => step("again", { reason: `${wrong.join(" ")} ${v.reason.trim()}`.slice(0, 300), due: inDays(today, 7) }, `Order ${o.number} goes back to the lab, expected in a week.`)}>Send them back</button>{!never && <Word act={{ label: "Keep them all the same", off: busy || v.reason.trim().length < 3, run: () => step("came", { right: R ? v.right : null, left: L ? v.left : null, reason: v.reason.trim() }, `Order ${o.number} is here.`) }} />}</div>
          : <div className="row"><button disabled={busy}>{unmeasured ? "Save without measuring" : "Compare and save"}</button><Word act={{ label: unmeasured ? "Measure them" : "Not measured", run: () => { setUnmeasured(!unmeasured); set({ reason: "" }); } }} /></div>}</form>}
      {form === "later" && <form className="gform" onSubmit={submit("later", { due: v.due, reason: v.reason.trim() || null }, `Order ${o.number} is expected on ${dateWords(v.due)}.`)}><div className="gpd">{day}<label className="fld gnote">Note<input maxLength={300} value={v.reason} placeholder="e.g. the lab waits for the frame" onChange={(e) => set({ reason: e.target.value })} /></label></div><div className="row"><button disabled={busy}>Save</button></div></form>}
      {form === "again" && <form className="gform" onSubmit={submit("again", { due: v.due, reason: v.reason.trim() }, `Order ${o.number} is made again.`)}><div className="gpd">{day}{why("Why are they made again?", "e.g. scratched")}</div><div className="row"><button disabled={busy}>Save</button></div></form>}
      {form === "kept" && <form className="gform" onSubmit={submit("kept", { about: o.todo?.about, reason: v.reason.trim() }, `Order ${o.number}: noted.`)}><div className="gpd">{why(o.state === "picked" || o.state === "cancelled" ? "What was said to the patient?" : "Why are these still right?", o.state === "picked" ? "e.g. called, comes in for new ones" : "e.g. wants them as a second pair, asked the doctor")}</div><div className="row"><button disabled={busy}>Save</button></div></form>}
      {form === "cancelled" && over("cancelled", "Cancel the order", "e.g. the patient changed their mind")}
      {form === "returned" && over("returned", "Take the glasses back", "e.g. cannot get used to them")}
      {form === "price" && <form className="gform" onSubmit={(e) => { e.preventDefault(); void send(`/glasses-orders/${o.order_id}/price`, { step: at(o), ...cost.body }, `Order ${o.number}: the patient pays ${usd(cost.price!.pays)}.`); }}><PriceBoxes of={bill} listed={listed} was={m.price} v={pv} set={setPv} /><div className="row"><button disabled={busy || !cost.price}>Save the price</button>{m.payments.length > 0 && <Word act={mistaken} />}</div></form>}
      {form === "pay" && <form className="gform" data-testid="take-money" onSubmit={(e) => { e.preventDefault(); void send(`/glasses-orders/${o.order_id}/payments`, { payment_id: payId.current, kind: pay.of > 0 ? "payment" : "refund", amount: pay.amount, method: pay.how, left: pay.of /* as it stood when the form was opened: taken is never turned into given back */ }, `Order ${o.number}: ${usd(pay.amount)} ${pay.of > 0 ? "paid by" : "given back to"} ${who}.`, true); }}>
        <div className="gpd">{amount(pay.of > 0 ? "Amount" : "Amount given back", Math.abs(pay.of))}</div><Tray name="How" all={HOW} v={pay.how ? [pay.how] : []} set={(x) => setPay({ ...pay, how: x })} />
        <p className="muted sm">This only records it. {pay.of > 0 ? "Take the money on your card terminal or in cash first." : "Give the money back first."}</p>
        <div className="row"><button disabled={busy || !pay.how || !pay.amount}>Record and print the receipt</button></div></form>}
      {form === "mistake" && <form className="gform" onSubmit={(e) => { e.preventDefault(); void send(`/payments/${pay.which}/void`, { payment_id: payId.current, reason: v.reason.trim() }, `Order ${o.number}: that payment does not count any more.`); }}>
        <Tray name="Which one" all={m.payments.map((x) => [x.payment_id, `${dateWords(x.day)}, ${usd(x.amount)} ${x.kind === "refund" ? "given back" : "paid"}`])} v={pay.which ? [pay.which] : []} set={(x) => setPay({ ...pay, which: x })} /><div className="gpd">{why("What was wrong?", "e.g. typed twice, the card was declined")}</div><div className="row"><button disabled={busy || !pay.which}>It does not count</button></div></form>}
      {form === "unpaid" && <div className="callout" role="alert" data-testid="unpaid"><b>{says}</b><div className="row">{due$ && <button type="button" onClick={show("pay")}>{due$.label}</button>}<Word act={{ label: "Hand them out all the same", off: busy, run: () => step("picked", { unpaid: says }, `Order ${o.number} picked up by ${who}. ${says}`) }} /></div></div>}
    </div>}
  </div>;
}

/** On the patient's page: where this patient's glasses are, and the way to order some. Nothing stands here when the clinic has no shop, or there is neither a prescription nor an order. */
export function GlassesLine({ pid }: { pid: string }) {
  const [d, setD] = useState<OfPatient | null>(null), [lost, setLost] = useState("");
  const load = () => api(`/patients/${pid}/glasses`).then((x) => { setD(x); setLost(""); }, (x) => setLost(errText(x)));
  useEffect(() => { void load(); }, [pid]);
  if (!lost && (!d?.on || !d.rx && !d.orders.length)) return null;
  const now = (d?.orders ?? []).filter((o) => o.todo || !["picked", "cancelled"].includes(o.state)), last = (d?.orders ?? []).find((o) => o.state === "picked");
  return <section className="line" data-testid="glasses-line"><h3>Glasses</h3><TryAgain what="The glasses orders could not be loaded." err={lost} again={load} />
    {now.map((o) => <div key={o.order_id} className="item"><a href={link(`/glasses?order=${o.order_id}`)}>Order {o.number}</a>, {USE[o.use].toLowerCase()}: {stopped(o) || o.todo?.hot ? <span className="bad">{o.todo?.says ?? o.changed!.says}</span> : o.state === "lab" ? `at the lab, expected ${dateWords(o.due)}` : o.over === "returned" ? "returned" : STATE[o.state].toLowerCase()}{(o.money.left ?? 0) !== 0 && !stopped(o) && <span className="muted">, {usd(Math.abs(o.money.left!))} {o.money.left! > 0 ? "to pay" : "to give back"}</span>}</div>)}
    {!now.length && last && <div className="item muted"><a href={link(`/glasses?order=${last.order_id}`)}>Last pair</a> picked up {dateWords(last.since)}</div>}
    {d?.rx && (d.rx.why ? <div className="item muted">None can be ordered now. {d.rx.why}</div> : <div style={{ marginTop: 6 }}><a className="btn mini" href={link(`/glasses?for=${pid}`)}>Order glasses</a></div>)}</section>;
}
