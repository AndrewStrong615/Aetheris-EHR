"use client";
// Injection drug stock (backend app/stock.py) where the work is: one line on the technician's page to take a dose out, and one line under the claims. The stock itself: app/stock/page.tsx.
import { useEffect, useId, useRef, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { findLot, readCode, type Drawn, type Lot, type Product } from "@/lib/stock";
import { dateWords } from "@/lib/time";
import { EYE, Msg } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";

/** What a scanner types ends with Enter. A lot number typed by hand works the same way. */
export function ScanBox({ onScan, label, auto }: { onScan: (text: string) => void; label: string; auto?: boolean }) {
  const [text, setText] = useState("");
  return <label className="fld">{label}<input value={text} autoFocus={auto} maxLength={200} autoComplete="off" spellCheck={false} placeholder="Scan the barcode" data-testid="scan"
    onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key !== "Enter" || e.nativeEvent.isComposing) return; e.preventDefault(); const t = text; setText(""); if (t.trim()) onScan(t); }} /></label>;
}

const LIKELY = /\binject|intravitreal|\bshot\b|eylea|aflibercept|vabysmo|faricimab|avastin|bevacizumab|lucentis|ranibizumab|byooviz|cimerli|pavblu|beovu|syfovre|izervay|ozurdex|iluvien|yutiq|triesence|xipere/i;
/** At the chair: nothing stands here unless the clinic keeps a stock and this patient may get an injection: one before, one the visit is for, or the doctor has seen them (intake done). */
export function DrugOut({ enc, off, load }: { enc: any; off: boolean; load: () => unknown }) {
  const [lots, setLots] = useState<Lot[] | null>(null), elsewhere = useRef<Lot[]>([]), [lost, setLost] = useState(""), [open, setOpen] = useState(false), [eye, setEye] = useState(""), [all, setAll] = useState(false), [busy, setBusy] = useState(false), of = useId();
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null), pressed = useRef(0);
  const read = () => api("/stock").then((x: { products: Product[] }) => {
    const every = x.products.flatMap((p) => p.lots), here = every.filter((l) => !enc.office_id || !l.office_id || l.office_id === enc.office_id);      // only the refrigerator of the office this visit is in
    elsewhere.current = every.filter((l) => !here.includes(l)); setLots(here);
    setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void read(), [enc.encounter_id, enc.office_id]);
  const drawn: Drawn[] = enc.context.drawn ?? [], before = (enc.context.treatments ?? []).filter((t: any) => t.drug && !t.removed_at);
  const likely = before.length > 0 || !!enc.intake_done_at || LIKELY.test(enc.chief_complaint ?? "") || (enc.context.approvals ?? []).length > 0;
  if (!drawn.length && (off || !likely || lots !== null && !lots.length || !lots && !lost)) return null;
  const last = before.find((t: any) => t.eye === eye)?.drug, good = (lots ?? []).filter((l) => !l.expired && l.left > 0);      // the server has them in the order in which they end
  const offered = [...good.filter((l) => l.product === last), ...good.filter((l) => l.product !== last)], few = all ? offered : offered.slice(0, 4);
  const send = async (f: () => Promise<unknown>, said: string) => {
    if (busy || Date.now() - pressed.current < 700) return;      // the second half of a double click
    pressed.current = Date.now(); setBusy(true); setMsg(null);
    try { await f(); setMsg(said ? { text: said, cls: "ok" } : null); setOpen(false); setEye(""); setAll(false); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    await Promise.all([load(), read()]); setBusy(false);
  };
  const take = (l: Lot) => send(() => api(`/encounters/${enc.encounter_id}/draws`, { body: { lot_id: l.lot_id, eye } }), "");
  const scan = (t: string) => { const l = findLot(t, lots ?? []), far = l ? null : findLot(t, elsewhere.current); if (l === "several") setMsg({ text: "More than one box here has this number: choose it below.", cls: "warn" }); else if (l) void take(l);
    else if (far) setMsg({ text: `This box is counted ${far === "several" ? "at another office" : `in ${far.office}: lot ${far.lot}`}, not here. Is it really here? Then send it to this office under Drug stock first.`, cls: "warn" });
    else setMsg({ text: readCode(t) ? "This box is not in the stock yet, or its lot could not be read. Choose it below, or receive it under Drug stock first." : `No lot “${t.trim()}” in the stock here. Choose it below, or receive it under Drug stock first.`, cls: "warn" }); };
  const end = (d: Drawn, how: string, said: string) => () => void send(() => api(`/draws/${d.draw_id}/end`, { body: { how } }), said);
  return (
    <div className="part" data-testid="drug-out"><div className="line"><div className="what"><h3>Injection drug</h3>
        {drawn.map((d) => <div key={d.draw_id} data-testid="drawn"><b>{d.drug}</b> {EYE(d.eye)} · lot {d.lot} · until {dateWords(d.expires_on)}
          {d.source === "pharmacy" && <span className="warn"> · sent for one patient: read the name on the box</span>}
          {d.warn.map((x) => <span key={x} className="bad" role="alert" style={{ display: "block" }}>Ask the doctor before it is given: {x}</span>)}
          {!off && <span className="steps"><button type="button" className="word" disabled={busy} aria-label={`Put back: ${d.drug}, lot ${d.lot}`} onClick={end(d, "back", "Back on the shelf.")}>Put back</button>
            <button type="button" className="word" disabled={busy} aria-label={`Thrown away: ${d.drug}, lot ${d.lot}`} onClick={end(d, "wasted", "Counted as thrown away.")}>Thrown away</button></span>}</div>)}
        {!drawn.length && !open && <span className="muted">None taken out</span>}</div>
      {!off && !!lots?.length && <div className="steps"><button type="button" className="word" aria-expanded={open} aria-controls={of} onClick={() => { setOpen(!open); setMsg(null); }}>{open ? "Close" : drawn.length ? "Take out another" : "Take out"}</button></div>}</div>
      <TryAgain what="The drug stock could not be loaded." err={lost} again={read} />
      {open && <div id={of} className="drugout">
        <div className="row"><span>For the</span><span className="tray" role="group" aria-label="For which eye?">{[["OD", "Right eye"], ["OS", "Left eye"]].map(([k, l]) => <button key={k} type="button" aria-pressed={eye === k} disabled={busy} onClick={() => setEye(k)}>{l}</button>)}</span></div>
        {eye && <><ScanBox auto label="Scan the box, or choose it below" onScan={scan} key={eye} />
          <div className="lots">{few.map((l) => <button key={l.lot_id} type="button" className="word" disabled={busy} onClick={() => void take(l)} aria-label={`Take out ${l.product}, lot ${l.lot}`}>{l.product}<span className="muted"> · lot {l.lot} · until {dateWords(l.expires_on)}{!enc.office_id && l.office ? ` · in ${l.office}` : ""}{l.source === "sample" ? " · free sample" : l.source === "pharmacy" ? " · sent for one patient" : ""}</span></button>)}
            {offered.length > few.length && <button type="button" className="word" onClick={() => setAll(true)}>{offered.length - few.length} more</button>}
            {!offered.length && <p className="muted">Nothing that can be used is left by the count.</p>}</div></>}
      </div>}
      <Msg m={msg} /></div>);
}

/** Under the claims: what the clinic paid for and bills to nobody. Nothing to say, nothing there. */
export function Unbilled() {
  const [n, setN] = useState(0);
  useEffect(() => { api("/stock", { background: true }).then((x) => setN(x.unbilled)).catch(() => {}); }, []);      // the stock page says it if it cannot be read
  return n ? <p className="muted sm" data-testid="unbilled"><a href={link("/stock?show=unbilled")}>{n === 1 ? "1 injected drug the clinic bought is" : `${n} injected drugs the clinic bought are`} on no claim</a></p> : null;
}
