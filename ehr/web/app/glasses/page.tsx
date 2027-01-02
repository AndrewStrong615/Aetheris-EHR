"use client";
// The clinic's own glasses shop: the pairs on their way, and the frames on the shelf. Reached from the line under the patient list, from a patient's page and from Settings; it has no place in the menu.
// "?for=<patient>" opens a new order, "?order=<pair>" one that exists, "?show=frames" the shelf. Pattern: components/list/DESIGN.md.
import { useEffect, useRef, useState } from "react";
import { api, errText, qs } from "@/lib/api";
import { findFrames, stopped, type Frame, type OfPatient, type Pair } from "@/lib/glassesShop";
import type { PriceList } from "@/lib/glassesMoney";
import { askBeforeLeaving } from "@/lib/keys";
import { useReturn } from "@/lib/useReturn";
import { Loading, Msg, Shell } from "@/components/Shell";
import { GlassesReceipt } from "@/components/GlassesMoney";
import { LabSheet, OrderForm, PairRow } from "@/components/GlassesShop";
import { Arrow, Choices, nameOf, onRow, Word } from "@/components/list/Rows";
import { usd, usePaper } from "@/components/Paper";
import { PatientPicker } from "@/components/PatientPicker";
import { ScanBox } from "@/components/Stock";
import { TryAgain } from "@/components/TryAgain";

const STILL = 700;   // ms: after the list has moved a press was meant for the row that stood there before
type M = { text: string; cls: string } | null;
type Shop = { on: boolean; clinic: any; prices: PriceList; today: string; open: Pair[]; done: Pair[] };
export default function Page() { return <Shell crumb={<b>Glasses shop</b>}><Room /></Shell>; }

function Room() {
  const [tab, setTab] = useState<"orders" | "frames">(qs("show") === "frames" ? "frames" : "orders"), [d, setD] = useState<Shop | null>(null), [frames, setFrames] = useState<Frame[] | null>(null), [lost, setLost] = useState(""), [msg, setMsg] = useState<M>(null);
  const [adding, setAdding] = useState<"" | "find" | "frames">(""), [form, setForm] = useState<{ pid: string; of: OfPatient; instead: Pair | null; n: number } | null>(null), [open, setOpen] = useState(qs("order")), [fresh, setFresh] = useState(""), { print, paper } = usePaper();
  const turn = useRef(0);
  const load = () => { const n = ++turn.current; return Promise.all([api("/glasses-shop" + (/^[\w-]{1,40}$/.test(qs("order")) ? `?order=${qs("order")}` : "")), api("/frames")]).then(([x, f]) => { if (n !== turn.current) return;      // the answer to an older question never replaces a newer one
    setD(x); setFrames(f); setLost(""); }).catch((x) => { if (n === turn.current) setLost(errText(x)); }); };
  const begin = async (pid: string, instead: Pair | null = null) => {
    setMsg(null);
    try {
      const of: OfPatient = await api(`/patients/${pid}/glasses`), no = of.mixed ? "This chart may hold things of another person. Settle that first." : !of.rx ? `${nameOf(of)} has no signed glasses prescription here. Glasses are only ordered from one.` : of.rx.why ? `No glasses can be ordered for ${nameOf(of)} now. ${of.rx.why}` : "";
      setAdding(""); if (no) { setForm(null); return setMsg({ text: no, cls: "warn" }); }
      setForm({ pid, of, instead: instead && of.orders.find((o) => o.order_id === instead.order_id) || null, n: Date.now() }); setTab("orders"); scrollTo({ top: 0 });
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  };
  useEffect(() => { void load(); const pid = qs("for"); if (pid) void begin(pid); }, []);      // eslint-disable-line react-hooks/exhaustive-deps
  const said = async (text: string, cls = "ok") => { if (text) setMsg({ text, cls }); await load(); };
  const sheet = (o: Pair) => print(<LabSheet o={o} clinic={d?.clinic} />);
  // printed again: as it stands now. The doctor, or another window, may have changed it since this page was loaded
  const reprint = async (o: Pair) => {
    try {
      const now = ((await api(`/patients/${o.patient_id}/glasses`)) as OfPatient).orders.find((x) => x.order_id === o.order_id);
      if (now?.state === "lab" && !stopped(now)) return sheet(now);
      await said(`Order ${o.number} is not printed. ${now?.todo?.says ?? "It is not at the lab any more."}`, "warn");
    } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  };
  // the prescription turned out to be another one while the form was open: show the new one, keep what was typed
  const refresh = async () => {
    void load(); if (!form) return;
    try { const of: OfPatient = await api(`/patients/${form.pid}/glasses`); if (of.rx && !of.rx.why && !of.mixed) setForm((f) => f && { ...f, of, instead: f.instead && (of.orders.find((o) => o.order_id === f.instead!.order_id) ?? f.instead) }); } catch { /* the form says what the server said */ }
  };
  const moved = useRef(0), was = useRef(""), now = (d?.open ?? []).map((o) => o.order_id + !!o.todo + !!o.todo?.hot).join();
  useEffect(() => { if (was.current && was.current !== now) moved.current = Date.now(); was.current = now; }, [now]);
  const held = () => { if (Date.now() - moved.current > STILL) return false; setMsg({ text: "The list has just changed. Please look again and press once more.", cls: "warn" }); return true; };
  useReturn(() => void load());
  if (d && !d.on) return <><div className="ph"><h1>Glasses shop</h1></div><p className="muted">The glasses shop is switched off. An administrator switches it on in Settings.</p></>;
  const priceOf = (o: Pair) => frames?.find((f) => f.frame_id === o.frame_id)?.price;
  const row = (o: Pair) => <PairRow key={o.order_id} o={o} today={d!.today} open={open === o.order_id} here={(fresh || qs("order")) === o.order_id} listed={{ ...d!.prices, ...(priceOf(o) != null && { frame: priceOf(o)! }) }} receipt={(x) => print(<GlassesReceipt o={x} clinic={d!.clinic} today={d!.today} />)} flip={() => setOpen(open === o.order_id ? "" : o.order_id)} done={said} held={held} print={(x) => void reprint(x)} anew={(x) => { if (!held()) void begin(x.patient_id, x); }} />;
  const rank = (o: Pair) => (o.todo?.hot ? 0 : o.todo ? 1 : o.state === "lab" ? 3 : 2), all = [...(d?.open ?? [])].sort((a, b) => rank(a) - rank(b) || a.due.localeCompare(b.due) || a.number - b.number), needs = all.filter((o) => o.todo), rest = all.filter((o) => !o.todo);
  return <>
    <div className="ph"><div><h1>Glasses shop</h1><div className="sub">{d && frames && (tab === "orders" ? `${all.length} open ${all.length === 1 ? "order" : "orders"}` : `${frames.reduce((n, f) => n + Math.max(0, f.left), 0)} frames on the shelf`)}</div></div>
      <div className="r row"><span className="tray" role="group" aria-label="What to show"><button type="button" aria-pressed={tab === "orders"} onClick={() => { setTab("orders"); setAdding(""); }}>Orders</button><button type="button" aria-pressed={tab === "frames"} onClick={() => { setTab("frames"); setAdding(""); }}>Frames</button></span>
        {!form && !adding && d && (tab === "orders" ? <button className="primary" onClick={() => { setMsg(null); setAdding("find"); }}>New order</button> : <button className="primary" onClick={() => { setMsg(null); setAdding("frames"); }}>Receive frames</button>)}</div></div>
    <Msg m={msg} />
    <TryAgain what={d ? "The list below may be out of date." : "The glasses shop could not be loaded."} err={lost} again={load} />
    {adding === "find" && <div className="card" data-testid="whose-glasses"><PatientPicker find action="Order glasses" onPick={(p) => begin(p.patient_id)} /><Word act={{ label: "Close", run: () => setAdding("") }} /></div>}
    {form && frames && d && <OrderForm key={form.n} of={form.of} instead={form.instead} frames={frames} today={d.today} close={() => { setForm(null); if (qs("for")) history.replaceState(null, "", location.pathname); }} stale={refresh}
      done={async (o) => { setForm(null); sheet(o); history.replaceState(null, "", location.pathname); await said(`Order ${o.number} for ${nameOf(o)} is saved. Nothing was sent: give the printed sheet and the frame to the lab.`); if (o.money.left) { setOpen(o.order_id); setFresh(o.order_id); } /* the patient stands there: what they pay is the next thing */ }} />}
    {!d && !lost && <Loading />}
    {d && tab === "orders" && <div className="qlist one pairs">
      {!all.length && !form && <p className="muted">No open orders. “New order” turns a patient’s signed glasses prescription into a printed sheet for the lab. From then on the pair stands here until it is picked up.</p>}
      {needs.length > 0 && <section><h2 className="grp"><span>Needs you</span><em>{needs.length}</em></h2><div className="rows">{needs.map(row)}</div></section>}
      {rest.length > 0 && <section><h2 className="grp"><span>On the way, or waiting for the patient</span><em>{rest.length}</em></h2><div className="rows">{rest.map(row)}</div></section>}
      {d.done.length > 0 && <details className="fold" open={d.done.some((o) => o.order_id === qs("order")) || undefined}><summary>Finished: {d.done.length === 40 ? "the last 40" : d.done.length}</summary><div className="rows">{d.done.map(row)}</div></details>}</div>}
    {tab === "frames" && frames && <Shelf frames={frames} adding={adding === "frames"} close={() => setAdding("")} done={said} />}
    {paper}
  </>;
}

const NONE = { brand: "", model: "", colour: "", size: "", barcode: "", price: "", count: "1" };
const body = (f: typeof NONE) => ({ brand: f.brand.trim(), model: f.model.trim(), colour: f.colour.trim(), size: f.size.trim(), barcode: f.barcode.trim() || null, price: f.price.trim() || null });
const Boxes = ({ f, set }: { f: typeof NONE; set: (v: Partial<typeof NONE>) => void }) => <>{([["brand", "Brand", 60], ["model", "Model", 60], ["colour", "Color", 40], ["size", "Size on the temple", 20], ["barcode", "Barcode", 40]] as const).map(([k, t, n]) =>
  <label key={k} className="fld">{t}<input required={k === "brand" || k === "model"} maxLength={n} value={f[k]} autoComplete="off" placeholder={k === "size" ? "52-18-140" : undefined} onChange={(e) => set({ [k]: e.target.value })} /></label>)}
  <label className="fld">Price, $<input type="number" min={0} max={9999} step={0.01} value={f.price} onChange={(e) => set({ price: e.target.value })} /></label></>;

function Shelf({ frames, adding, close, done }: { frames: Frame[]; adding: boolean; close: () => void; done: (text: string, cls?: string) => Promise<unknown> }) {
  const [open, setOpen] = useState(""), [find, setFind] = useState(""), here = frames.filter((f) => f.left !== 0), gone = frames.filter((f) => f.left === 0), hits = find.trim() ? findFrames(frames, find) : null;
  const row = (f: Frame) => <FrameRow key={f.frame_id} f={f} open={open === f.frame_id} flip={() => setOpen(open === f.frame_id ? "" : f.frame_id)} done={done} />;
  return <>{adding && <Receive frames={frames} close={close} done={done} />}
    <div className="qlist one stock frames">
      {!frames.length && !adding && <p className="muted">No frames yet. Scan or type them when they are delivered; an order then takes one off by itself.</p>}
      {frames.length > 8 && <label className="fld">Find a frame<input value={find} autoComplete="off" spellCheck={false} placeholder="Scan it, or type a part of its name" onChange={(e) => setFind(e.target.value)} /></label>}
      {hits ? <div className="rows">{hits.map(row)}{!hits.length && <p className="muted">No frame of ours is called that.</p>}</div> : <>
        {here.length > 0 && <div className="rows">{here.map(row)}</div>}
        {gone.length > 0 && <details className="fold"><summary>None left: {gone.length}</summary><div className="rows">{gone.map(row)}</div></details>}</>}</div></>;
}

function FrameRow({ f, open, flip, done }: { f: Frame; open: boolean; flip: () => void; done: (text: string) => Promise<unknown> }) {
  const was = { ...NONE, brand: f.brand, model: f.model, colour: f.colour, size: f.size, barcode: f.barcode ?? "", price: f.price == null ? "" : String(f.price) };
  const [form, setForm] = useState<"" | "count" | "correct">(""), [v, setV] = useState(was), [seen, setSeen] = useState(was), [left, setLeft] = useState(""), [reason, setReason] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const typed = form === "count" ? !!left || !!reason : form === "correct" && JSON.stringify(v) !== JSON.stringify(seen);
  useEffect(() => askBeforeLeaving(() => (typed ? `What you typed about ${f.name} is not saved. Leave and lose it?` : "")), [typed]);
  const show = (k: typeof form) => () => { setForm(form === k ? "" : k); setV(was); setSeen(was); setLeft(""); setReason(""); setErr(""); };
  const save = async (path: string, b: object, text: string) => { setBusy(true); setErr(""); try { await api(`/frames/${f.frame_id}/${path}`, { body: b }); setForm(""); await done(text); } catch (x: any) { setErr(errText(x)); if (x?.status === 409) { if (path === "correct" && /meanwhile/.test(errText(x))) setForm(""); await done(""); } } setBusy(false); };
  return <div className="li goes" data-testid="frame" data-name={f.name} onClick={onRow(() => { if (!form) flip(); })}>
    <span className={"t" + (f.left < 1 ? " long" : "")}><b>{f.left}</b> left</span><span className="n"><b>{f.brand} {f.model}</b></span>
    <div className="w"><span>{[f.colour, f.size].filter(Boolean).join(", ")}</span>{f.left < 0 && <span className="warn"> More were ordered than were counted in. Count them.</span>}</div><span className="s">{f.price == null ? <span className="muted">no price</span> : usd(f.price)}</span>
    <span className="a"><Arrow open={open} of={f.name} flip={flip} /></span>
    {open && <div className="more things"><p className="muted sm">{f.used ? `${f.used} went into orders.` : "None went into an order yet."}{f.barcode && ` Barcode ${f.barcode}.`}</p>
      <Choices of={f.name} acts={[{ label: "Count", open: form === "count", run: show("count") }, { label: "Correct", open: form === "correct", run: show("correct") }]} />
      {err && <p className="bad" role="alert">{err}</p>}
      {form === "count" && <form className="gform" onSubmit={(e) => { e.preventDefault(); void save("count", { left: Number(left), shown: f.left, reason: reason.trim() }, `${f.name}: ${left} left.`); }}><div className="gpd">
        <label className="fld">How many are there?<input type="number" min={0} max={1000} required autoFocus value={left} onChange={(e) => setLeft(e.target.value)} /></label>
        <label className="fld gnote">Why is it another number than {f.left}?<input required minLength={3} maxLength={200} value={reason} placeholder="e.g. one broke, counted again" onChange={(e) => setReason(e.target.value)} /></label></div><div className="row"><button disabled={busy}>Save</button></div></form>}
      {form === "correct" && <form className="gform" onSubmit={(e) => { e.preventDefault(); void save("correct", { ...body(v), shown: body(seen) }, `${v.brand} ${v.model} corrected.`); }}><div className="gpd"><Boxes f={v} set={(x) => setV({ ...v, ...x })} /></div><div className="row"><button disabled={busy || !typed}>Save</button></div></form>}</div>}</div>;
}

function Receive({ frames, close, done }: { frames: Frame[]; close: () => void; done: (text: string) => Promise<unknown> }) {
  const [f, setF] = useState(NONE), [err, setErr] = useState(""), [busy, setBusy] = useState(false), typed = JSON.stringify(f) !== JSON.stringify(NONE);
  useEffect(() => askBeforeLeaving(() => (typed ? "These frames are not on the shelf list yet. Leave and lose what you typed?" : "")), [typed]);
  const scan = (t: string) => {
    const code = t.trim(), known = frames.find((x) => x.barcode === code);
    if (code.length < 3) return;
    if (f.barcode === code) { setErr(""); return setF({ ...f, count: String(Number(f.count || 0) + 1) }); }                       // the next one of the same frame
    if (f.barcode) return setErr("This is another frame. Save the first one, then scan this one again.");
    setErr(known ? "" : "A new frame: type its brand and model. The next scan knows it.");
    setF(known ? { ...NONE, brand: known.brand, model: known.model, colour: known.colour, size: known.size, price: known.price == null ? "" : String(known.price), barcode: code } : { ...f, barcode: code });
  };
  const save = async () => { setBusy(true); setErr(""); try { const r = await api("/frames/receive", { body: { ...body(f), count: Number(f.count) } }); setF(NONE); await done(`${f.count} of ${r.name}: on the shelf, ${r.left} left now.`); } catch (x) { setErr(errText(x)); } setBusy(false); };
  return <form className="card receive" data-testid="receive-frames" onSubmit={(e) => { e.preventDefault(); if (!busy) void save(); }}>
    <ScanBox auto label="Scan each frame, or type it below" onScan={scan} />
    <div className="gpd"><Boxes f={f} set={(v) => setF({ ...f, ...v })} /><label className="fld">How many<input type="number" required min={1} max={200} value={f.count} onChange={(e) => setF({ ...f, count: e.target.value })} /></label></div>
    {err && <p className="warn" role="alert">{err}</p>}
    <div className="row"><button className="primary" disabled={busy}>Put {Number(f.count) > 1 ? `${f.count} frames` : "it"} on the shelf</button><Word act={{ label: "Close", run: () => { if (!typed || confirm("These frames are not on the shelf list yet. Close and lose what you typed?")) close(); } }} /></div></form>;
}
