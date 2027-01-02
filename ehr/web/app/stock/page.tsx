"use client";
// The injection drugs in the refrigerator: one row per drug, its lots behind it. Boxes come in here; they go out at the visit, and the count follows by itself. Pattern: components/list/DESIGN.md.
import { useEffect, useRef, useState } from "react";
import { api, errText, link, qs, role } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { useOffices, type Where } from "@/lib/offices";
import { lotKey, PAID, readCode, type Lot, type Product, type Source } from "@/lib/stock";
import { dateWords } from "@/lib/time";
import { EYE, Loading, Msg, Shell } from "@/components/Shell";
import { Arrow, Choices, onRow, Word } from "@/components/list/Rows";
import { ScanBox } from "@/components/Stock";
import { DRUGS } from "@/components/Treatments";
import { TryAgain } from "@/components/TryAgain";

type M = { text: string; cls: string } | null;
const keeper = () => role() !== "biller";
const Paid = ({ v, set, off }: { v: string; set: (s: Source) => void; off?: boolean }) => <span className="tray" role="group" aria-label="Who paid for them?">{(Object.keys(PAID) as Source[]).map((k) => <button key={k} type="button" aria-pressed={v === k} disabled={off} onClick={() => set(k)}>{PAID[k]}</button>)}</span>;

export default function Stock() { return <Shell crumb={<b>Drug stock</b>}><Shelf /></Shell>; }

function Shelf() {
  const [rows, setRows] = useState<Product[] | null>(null), [n, setN] = useState(0), [lost, setLost] = useState(""), [msg, setMsg] = useState<M>(null), [adding, setAdding] = useState(false), [open, setOpen] = useState(""), at = useOffices();
  const load = () => api("/stock").then((x) => { setRows(x.products); setN(x.unbilled); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const all = (rows ?? []).filter((p) => p.lots.some((l) => l.left !== 0) || p.news.length), away = at.mine ? all.filter((p) => p.office_id !== at.mine) : [], here = all.filter((p) => !away.includes(p)), gone = (rows ?? []).filter((p) => !all.includes(p)), ready = here.reduce((k, p) => k + Math.max(0, p.left), 0);
  const id = (p: Product) => `${p.product} ${p.office_id ?? ""}`;      // the same drug in two refrigerators is two rows
  const row = (p: Product) => <ProductRow key={id(p)} p={p} at={at} open={open === id(p)} flip={() => setOpen(open === id(p) ? "" : id(p))} done={async (m) => { await load(); setMsg(m); }} />;
  return <>
    <div className="ph"><div><h1>Drug stock</h1><div className="sub">{rows && (here.length ? `${ready} ${ready === 1 ? "dose" : "doses"} ready to use${at.mine ? ` in ${at.name(at.mine)}` : ""}` : at.mine ? `Nothing in ${at.name(at.mine)}` : "Nothing received yet")}</div></div>
      {keeper() && !adding && <div className="r"><button className="primary" onClick={() => { setMsg(null); setAdding(true); }}>Receive boxes</button></div>}</div>
    <Msg m={msg} />
    <TryAgain what={rows ? "The list below may be out of date." : "The drug stock could not be loaded."} err={lost} again={load} />
    <TryAgain what="Could not look up your offices." err={at.lost} again={at.load} />
    {adding && <Receive at={at} lots={(rows ?? []).flatMap((p) => p.lots)} close={() => setAdding(false)} done={async (text) => { await load(); setMsg({ text, cls: "ok" }); }} />}
    {!rows && !lost && <Loading />}
    {rows && !all.length && !adding && <p className="muted">{keeper() ? "Scan a box when it is delivered. At the visit one is taken out on the technician’s page; its lot then stands in the signed note, and the count goes down by itself." : "The technicians receive the boxes here."}</p>}
    <div className="qlist one stock">
      {here.length > 0 && <div className="rows">{here.map(row)}</div>}
      {away.length > 0 && <details className="fold" data-testid="other-shelves"><summary>At other offices: {away.length} {away.length === 1 ? "drug" : "drugs"}</summary><div className="rows">{away.map(row)}</div></details>}
      {gone.length > 0 && <details className="fold"><summary>Used up: {gone.length}</summary><div className="rows">{gone.map(row)}</div></details>}</div>
    {n > 0 && <details className="fold" open={qs("show") === "unbilled"} data-testid="unbilled"><summary>{n === 1 ? "1 dose the clinic bought is" : `${n} doses the clinic bought are`} on no claim</summary><Given path="/stock/given" /></details>}
  </>;
}

/** Who got them: name, day, eye and what became of it on the claim. */
function Given({ path }: { path: string }) {
  const [rows, setRows] = useState<any[] | null>(null), [lost, setLost] = useState("");
  const load = () => api(path).then((x) => { setRows(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), [path]);
  return <div className="given">{!rows && !lost && <Loading />}<TryAgain what="Could not look up who got them." err={lost} again={load} />
    {rows?.length === 0 && <p className="muted">Nobody yet.</p>}
    {rows?.map((g) => <div key={g.draw_id ?? g.treatment_id} className="item"><a className="nmlink" href={link(`/patient?id=${g.patient_id}`)}>{g.last_name}, {g.first_name}</a> · {dateWords(g.on)} {EYE(g.eye)}{path.endsWith("given") && ` · ${g.product}, lot ${g.lot}`} <span className={g.amiss ? "warn" : "muted"}>{g.claim}</span></div>)}</div>;
}

function ProductRow({ p, at, open, flip, done }: { p: Product; at: Where; open: boolean; flip: () => void; done: (m: M) => Promise<void> }) {
  const next = p.lots.find((l) => !l.expired && l.left > 0), [empty, setEmpty] = useState(false), some = p.lots.filter((l) => l.left !== 0), rest = p.lots.filter((l) => l.left === 0);
  return <div className="li goes" data-testid="stock-row" data-product={p.product} onClick={onRow(flip)}>
    <span className={"t" + (p.left <= 0 ? " long" : "")}><b>{p.left}</b> left</span><span className="n"><b>{p.product}</b>{at.several && p.office && <span className="muted" data-testid="at-office"> in {p.office}</span>}</span>
    <div className="w">{p.news.length ? p.news.map((x) => <span key={x} className="warn">{x}</span>) : next && <span className="muted">Use lot {next.lot} first, until {dateWords(next.expires_on)}</span>}</div><span className="s" />
    <span className="a"><Arrow open={open} of={p.product} flip={flip} /></span>
    {open && <div className="more things">{[...some, ...(empty ? rest : [])].map((l) => <LotLine key={l.lot_id} l={l} at={at} done={done} />)}
      {rest.length > 0 && !empty && <Choices of={p.product} acts={[{ label: `Lots that are used up (${rest.length})`, run: () => setEmpty(true) }]} />}</div>}</div>;
}

function LotLine({ l, at, done }: { l: Lot; at: Where; done: (m: M) => Promise<void> }) {
  const [drug, setDrug] = useState(l.product), [lot, setLot] = useState(l.lot), [form, setForm] = useState<"" | "count" | "correct" | "who" | "send">(""), [to, setTo] = useState(""), [left, setLeft] = useState(""), [reason, setReason] = useState(""), [until, setUntil] = useState(l.expires_on), [source, setSource] = useState<Source>(l.source), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const others = at.all.filter((o) => o.office_id !== l.office_id), typed = form === "send" ? !!left || !!to : form === "count" ? !!left || !!reason : form === "correct" && (until !== l.expires_on || source !== l.source || drug !== l.product || lot !== l.lot);
  useEffect(() => askBeforeLeaving(() => (typed ? `What you typed about lot ${l.lot} is not saved. Leave and lose it?` : "")), [typed]);
  const go = (k: typeof form) => () => { setErr(""); setTo(""); setLeft(""); setReason(""); setUntil(l.expires_on); setSource(l.source); setDrug(l.product); setLot(l.lot); setForm(form === k ? "" : k); };
  const save = async (path: string, body: object, text: string) => { setBusy(true); setErr(""); try { const r = await api(`/stock/${l.lot_id}/${path}`, { body }); setForm(""); await done({ text: text + (r?.also?.length ? ` The same boxes in ${r.also.join(" and ")} were corrected too.` : ""), cls: "ok" }); } catch (x: any) { setErr(errText(x)); if (x?.status === 409) await done(null); } setBusy(false); };
  return <div className="thing" data-testid="lot"><div className="w"><b>Lot {l.lot}</b> · {l.left} left · <span className={l.expired ? "warn" : ""}>until {dateWords(l.expires_on)}</span>{l.source !== "bought" && ` · ${PAID[l.source].toLowerCase()}`}</div><span className="s" />
    <Choices of={`lot ${l.lot}`} acts={[{ label: "Who got it", open: form === "who", run: go("who") }, ...(keeper() ? [{ label: "Count", open: form === "count", run: go("count") }, { label: "Correct", open: form === "correct", run: go("correct") }, ...(others.length && l.office && l.left > 0 ? [{ label: "Send to another office", open: form === "send", run: go("send") }] : [])] : [])]} />
    {form && <div className="more">{err && <p className="bad" role="alert">{err}</p>}
      {form === "who" && <Given path={`/stock/given?lot_id=${l.lot_id}`} />}
      {form === "count" && <form className="row" onSubmit={(e) => { e.preventDefault(); void save("count", { left: Number(left), shown: l.left, reason: reason.trim() }, `Lot ${l.lot}: ${left} left.`); }}>
        <label>How many are there?<input type="number" min={0} max={1000} required autoFocus value={left} onChange={(e) => setLeft(e.target.value)} style={{ width: 110 }} /></label>
        <label style={{ flex: 1 }}>Why is it another number than {l.left}?<input required minLength={3} maxLength={200} value={reason} placeholder="e.g. one broke, counted again" onChange={(e) => setReason(e.target.value)} /></label><button disabled={busy}>Save</button></form>}
      {form === "send" && <form className="row" data-testid="send-lot" onSubmit={(e) => { e.preventDefault(); void save("send", { office_id: to, count: Number(left), shown: l.left }, `${left} of lot ${l.lot} ${left === "1" ? "is" : "are"} in ${at.name(to)} now.`); }}>
        <label>To<select required value={to} onChange={(e) => setTo(e.target.value)}><option value="">Choose</option>{others.map((o) => <option key={o.office_id} value={o.office_id}>{o.name}</option>)}</select></label>
        <label style={{ width: 110 }}>How many<input type="number" min={1} max={l.left} required value={left} onChange={(e) => setLeft(e.target.value)} /></label><button disabled={busy}>Send</button></form>}
      {form === "correct" && <form className="row" onSubmit={(e) => { e.preventDefault(); void save("correct", { expires_on: until, source, product: drug.trim(), lot: lot.trim() }, `Lot ${lot.trim()} corrected. Claims that wait have followed; the biller hears of those already sent.`); }}>
        <label style={{ flex: 1 }}>Drug<input required minLength={2} maxLength={120} value={drug} onChange={(e) => setDrug(e.target.value)} /></label>{!l.used && <label>Lot<input required maxLength={40} value={lot} onChange={(e) => setLot(e.target.value)} style={{ width: 150 }} /></label>}
        <label>Last day on the box<input type="date" required value={until} onChange={(e) => setUntil(e.target.value)} /></label><Paid v={source} set={setSource} off={busy} /><button disabled={busy || !typed}>Save</button></form>}</div>}</div>;
}

const NONE = { product: "", lot: "", until: "", count: "1", source: "" as Source | "", gtin: "", office: "" };
function Receive({ lots, at, close, done }: { lots: Lot[]; at: Where; close: () => void; done: (text: string) => Promise<void> }) {
  const [f, setF] = useState(NONE), [busy, setBusy] = useState(false), [msg, setMsg] = useState<M>(null), last = useRef(""), set = (v: Partial<typeof NONE>) => setF((x) => ({ ...x, ...v }));
  const begun = !!(f.product || f.lot || f.until), office = f.office || at.mine;      // whose refrigerator: the office this computer stands in, else it is asked
  useEffect(() => askBeforeLeaving(() => (begun ? "These boxes are not on the shelf list yet. Leave and lose what you typed?" : "")), [begun]);
  const scan = (t: string) => {
    const c = readCode(t);
    if (!c) return setMsg({ text: "This is not the barcode of a drug box. Scan the square code, or type what stands on the box.", cls: "warn" });
    if (begun && f.gtin === c.gtin && c.lot && lotKey(c.lot) === lotKey(f.lot)) { set({ count: String(Number(f.count || 0) + 1) }); return setMsg(null); }      // the next box of the same lot
    if (begun && f.gtin === c.gtin && !c.lot && (!c.expires || c.expires === f.until)) return setMsg({ text: "The lot of this box could not be read. If it is the same lot, raise the number yourself. If not, save the first one, then scan this box again.", cls: "warn" });
    if (begun && f.gtin) return setMsg({ text: "This is another lot. Save the first one, then scan this box again.", cls: "warn" });
    const names = [...new Set(lots.filter((l) => l.gtin === c.gtin).map((l) => l.product))], name = names.length === 1 ? names[0] : "";
    setF({ product: name || f.product, lot: c.lot ?? f.lot, until: c.expires ?? f.until, count: f.gtin ? "1" : f.count, source: f.source, gtin: c.gtin, office: f.office });
    const no = [!name && !f.product && "which drug it is", !c.lot && !f.lot && "the lot", !c.expires && !f.until && "the last day"].filter(Boolean);
    setMsg(no.length ? { text: `Please type ${no.join(" and ")}${!name && !f.product ? ". The next scan of this drug knows it" : ""}.`, cls: "warn" } : null);
  };
  const save = async () => {
    if (!f.source) return setMsg({ text: "Choose who paid for them: only what the clinic bought is ever billed.", cls: "warn" });
    if (at.several && !office) return setMsg({ text: "Choose the office they were delivered to.", cls: "warn" });
    setBusy(true); setMsg(null);
    try { const r = await api("/stock/receive", { body: { product: f.product.trim(), lot: f.lot.trim(), expires_on: f.until, count: Number(f.count), source: f.source, gtin: f.gtin || null, ...(at.several ? { office_id: office } : {}) } });
      last.current = `${f.count} of ${r.product}, lot ${r.lot}: on the shelf${at.several ? ` in ${at.name(office)}` : ""}, ${r.left} left now.`; setF({ ...NONE, office }); await done(last.current); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    setBusy(false);
  };
  return <form className="card receive" data-testid="receive" onSubmit={(e) => { e.preventDefault(); if (!busy) void save(); }}>
    <ScanBox auto label="Scan each box" onScan={scan} />
    <datalist id="stock-drugs">{DRUGS.map((d) => <option key={d} value={d} />)}</datalist>
    <div className="boxes">
      <label className="fld wide">Drug<input list="stock-drugs" required minLength={2} maxLength={120} value={f.product} onChange={(e) => set({ product: e.target.value })} /></label>
      <label className="fld">Lot<input required maxLength={40} value={f.lot} onChange={(e) => set({ lot: e.target.value })} /></label>
      <label className="fld">Last day on the box<input type="date" required value={f.until} onChange={(e) => set({ until: e.target.value })} /></label>
      <label className="fld">How many<input type="number" required min={1} max={500} value={f.count} onChange={(e) => set({ count: e.target.value })} /></label>
      {at.several && <label className="fld">Office<select required data-testid="office" value={office} onChange={(e) => set({ office: e.target.value })}><option value="">Choose</option>{at.all.map((o) => <option key={o.office_id} value={o.office_id}>{o.name}</option>)}</select></label>}</div>
    <div className="fld"><span>Who paid for them</span><Paid v={f.source} set={(source) => set({ source })} off={busy} /></div>
    <Msg m={msg} />
    <div className="row"><button className="primary" disabled={busy}>Put {Number(f.count) > 1 ? `${f.count} doses` : "it"} on the shelf</button><Word act={{ label: "Close", run: () => { if (!begun || confirm("These boxes are not on the shelf list yet. Close and lose what you typed?")) close(); } }} /></div>
  </form>;
}
