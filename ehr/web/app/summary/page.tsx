"use client";
// The page a patient takes home, written from the signed note (backend/app/summary.py). Nobody types anything here: whoever stands with the patient
// reads what is still missing (the yellow box, not on the paper) and presses Print. What was printed is kept, so a later correction can be told to the patient.
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText, link, role } from "@/lib/api";
import { usePatientHere } from "@/lib/assistant/here";
import { Loading, Msg, Shell } from "@/components/Shell";
import "./summary.css";
import { PatientPortal } from "@/components/PatientPortal";
import { SummaryPaper } from "@/components/SummaryPaper";
import { CheckOut } from "@/components/CheckOut";
import { TryAgain } from "@/components/TryAgain";

const words = (s: any) => JSON.stringify({ ...s.content, version: "", visits: [], to_book: [] });
export default function SummaryPage() {
  const [s, setS] = useState<any>(null);
  usePatientHere(s);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState("");   // why it could not be loaded
  const id = useRef(""), version = useRef(""), paper = useRef<HTMLElement>(null);
  // only a page that was just written down as printed comes out of the printer (see summary.css): from the browser's own menu it would be the page as it was when it was opened
  // for three minutes: the browser says "printing is over" (afterprint) too early on an iPad, and sometimes never
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const ready = (on: boolean) => { clearTimeout(timer.current); paper.current?.classList.toggle("ready", on); if (on) timer.current = setTimeout(() => ready(false), 180000); };
  const load = async () => {
    try { const x = await api(`/encounters/${id.current}/summary`); if (x.content.version !== version.current) ready(false); version.current = x.content.version; setS(x); setLost(""); }
    catch (x) { setLost(errText(x)); }
  };
  // after a visit was booked here: the page with that visit on it. False when more than that is different: whoever prints has not read it yet
  const shown = useRef(""); shown.current = s ? words(s) : "";
  const booked = async () => { const was = shown.current; let same = false; try { const x = await api(`/encounters/${id.current}/summary`); same = words(x) === was; version.current = x.content.version; ready(false); setS(x); setLost(""); } catch (x) { setLost(errText(x)); } return same; };
  // what the patient gets is written down before the paper comes out; a page that has changed meanwhile is not printed
  const keep = async () => {
    try { await api(`/encounters/${id.current}/summary/printed`, { body: { version: version.current } }); return true; }
    catch (x: any) { setMsg({ text: errText(x), cls: "bad" }); if (x?.status === 409) await load(); return false; }
  };
  useEffect(() => {
    id.current = new URLSearchParams(location.search).get("id") ?? ""; void load();
    return () => clearTimeout(timer.current);
  }, []);
  const print = async () => {
    if (busy) return false;
    setBusy(true); setMsg(null);
    const kept = await keep();
    if (kept) { ready(true); window.print(); await load(); }
    setBusy(false);
    return kept;
  };
  const again = <TryAgain what={s ? "This page could not be refreshed." : "The page could not be loaded."} err={lost} again={load} />;
  if (!s) return <Shell crumb={<b>Take-home page</b>}>{!lost && <Loading />}{again}</Shell>;
  const c = s.content, desk = role() === "frontdesk", out = (desk || role() === "admin") && !DEMO, fresh = out && s.today && !s.printed;      // out: the front desk does all of check out here
  const tell = s.tell.filter((t: string) => !out || !t.startsWith("A return visit is not booked yet"));      // it stands on the card, with its time
  const printed = <span className="muted" data-testid="printed">{s.printed ? `Last printed on ${s.printed.on} by ${s.printed.by}.` : "Written from the signed note. Not printed yet."}</span>;
  return (
    <Shell crumb={<><a href={link(desk ? "/patients" : `/patient?id=${s.patient_id}`)}>{desk ? "Patients" : "Patient"}</a><span aria-hidden="true">›</span><b>{fresh ? "Check out" : "Take-home page"}</b></>}>
      <div className="noprint">
        <h1>{fresh ? "Check out" : "Take-home page for"} {c.patient}</h1>
        <Msg m={msg} />{again}
        {s.printed?.out_of_date && <p className="warn" data-testid="out-of-date"><b>The page printed on {s.printed.on} is out of date.</b> Tell the patient what is different and give them this one.</p>}
        {tell.length > 0 && <div className="callout" data-testid="tell"><b>Before the patient leaves</b><ul>{tell.map((t: string) => <li key={t}>{t}</li>)}</ul>{c.glasses?.state === "newer" && <a href={link(`/summary?id=${c.glasses.visit}`)} className="btn" data-testid="newer-glasses">Open the page with the newer glasses prescription</a>}</div>}
        {out ? <><CheckOut id={id.current} name={c.patient} print={print} here={fresh} again={booked} />{printed}</>
          : <div className="row summaryacts"><button className="primary" disabled={busy} onClick={() => void print()}>Print</button>{printed}</div>}
        {role() !== "biller" && s.printed && <PatientPortal pid={s.patient_id} line />}
      </div>
      <p className="paperonly">Nothing was printed. Press the Print button on the page: it checks that the page is still right.</p>
      <SummaryPaper c={c} paper={paper} />
    </Shell>
  );
}
