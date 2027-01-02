"use client";
// The contact lens prescription of one visit, to print and to hand over. It is written and corrected on the visit; this page only shows what counts today, or why nothing does.
import { useEffect, useRef, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { usePatientHere } from "@/lib/assistant/here";
import { Loading, Shell } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";
import { ContactSheet } from "@/components/encounter/ContactSheet";
import "../summary/summary.css";

export default function ContactsPage() {
  const [c, setC] = useState<any>(null), [lost, setLost] = useState(""), [busy, setBusy] = useState(false), [changed, setChanged] = useState(false), id = useRef(""), paper = useRef<HTMLElement>(null), timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const load = async () => { try { const x = await api(`/encounters/${id.current}/contact-lenses`); setC(x); setLost(""); return x; } catch (x) { setLost(errText(x)); return null; } };
  const ready = (on: boolean) => { clearTimeout(timer.current); paper.current?.classList.toggle("ready", on); if (on) timer.current = setTimeout(() => ready(false), 180000); };
  useEffect(() => { id.current = new URLSearchParams(location.search).get("id") ?? ""; void load(); return () => clearTimeout(timer.current); }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  usePatientHere(c && { patient_id: c.patient.id, first_name: c.patient.first_name, last_name: c.patient.last_name, dob: c.patient.born });
  const say = (x: any) => JSON.stringify([x.rx, x.state, x.until, x.patient]);
  // asked once more right before the paper comes out: a prescription that was corrected or withdrawn since this page was opened is not printed
  const print = async () => {
    if (busy) return;
    setBusy(true); ready(false);
    const was = say(c), x = await load();
    setChanged(!!x && say(x) !== was);
    if (x && say(x) === was && !x.state) { ready(true); window.print(); }
    setBusy(false);
  };
  const again = <TryAgain what="The contact lens prescription could not be loaded." err={lost} again={load} />;
  if (!c) return <Shell crumb={<b>Contact lenses</b>}>{!lost && <Loading />}{again}</Shell>;
  return <Shell crumb={<><a href={link(`/patient?id=${c.patient.id}`)}>{c.patient.name}</a><span aria-hidden="true">›</span><b>Contact lenses</b></>}>
    <div className="noprint"><h1>Contact lens prescription for {c.patient.name}</h1>
      {changed && <p className="warn" role="alert"><b>It was changed since you opened this page. Nothing was printed: read it again first.</b></p>}
      {c.tell.length > 0 && <div className="callout" data-testid="contacts-tell"><b>{c.state ? "Not printed" : "Before you print"}</b><ul>{c.tell.map((t: string) => <li key={t}>{t}</li>)}</ul></div>}{again}
      {!c.state && <div className="row summaryacts"><button className="primary" disabled={busy} onClick={() => void print()}>Print</button><span className="muted">Give it to the patient without being asked, and keep the signed slip.</span></div>}</div>
    <p className="paperonly">Nothing was printed. Press the Print button on the page: it checks that the prescription still counts.</p>
    {!c.state && <article ref={paper} className="summary rxonly" data-testid="contacts-paper"><ContactSheet x={c} clinic={c.clinic} patient={c.patient.name} dob={c.patient.dob} exam={c.exam} physician={c.physician} /></article>}
  </Shell>;
}
