"use client";
// One consent form (backend/app/consents.py): as it was signed, word for word, or not signed yet and printed to be signed on paper. Shows and prints; what is done with it stands on the patient's page.
import { useEffect, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { usePatientHere } from "@/lib/assistant/here";
import { Loading, Shell, day } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";
import { Ink, Sheet, WHICH, named } from "@/components/consent/Text";
import "@/components/consent/consent.css";
import "../letter/letter.css";

const full = (s: string) => new Date(s.slice(0, 10) + "T12:00:00").toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric" });
export default function ConsentPage() {
  const [id, setId] = useState(""), [c, setC] = useState<any>(null), [lost, setLost] = useState("");
  const load = async (i: string) => { try { setC(await api(`/consents/${i}`)); setLost(""); } catch (x) { setLost(errText(x)); } };
  useEffect(() => { const i = new URLSearchParams(location.search).get("id") ?? ""; setId(i); void load(i); }, []);
  usePatientHere(c);
  const again = <TryAgain what="The form could not be loaded." err={lost} again={() => load(id)} />;
  if (!c) return <Shell crumb={<b>Consent form</b>}>{!lost && <Loading />}{again}</Shell>;
  const other = c.signer_is === "representative";
  return <Shell crumb={<><a href={link(`/patient?id=${c.patient_id}`)}>{c.last_name}, {c.first_name}</a><span aria-hidden="true">›</span><b>Consent form</b></>}>
    <div className="noprint"><h1>{named(c)}</h1>
      <p data-testid="consent-state">{c.ended_at ? <b className="warn">{{ withdrawn: "The patient withdrew this consent", mistake: "Signed by mistake, it does not count" }[c.ended_kind as string] ?? "Not needed"}{c.ended_why && `: ${c.ended_why}`} ({c.ended_name}, {full(day(c.ended_at))})</b>
        : c.signed_at ? `Signed ${c.signed_how === "paper" ? `on paper, noted by ${c.recorded_name}. The signed sheet is kept by the clinic` : "on the tablet"}, ${full(c.signed_on)}.` : "Not signed yet. Print it, have it signed, then press “It was signed on paper” on the patient's page."}</p>
      <div className="row letteracts"><button className="primary" onClick={() => window.print()}>Print</button></div>{again}</div>
    <article className="letter cpaper" data-testid="consent-paper">
      <header><b>{c.clinic}</b><div>{c.name} · born {full(c.dob)}</div></header>
      {c.ended_at && <p><b>This form does not count any more.</b></p>}
      <h1>{c.title}</h1>{WHICH[c.eye] && <p><b>{WHICH[c.eye].toUpperCase()}</b></p>}<p>Doctor: {c.doctor}</p>
      <Sheet text={c.sheet} /><p className="cstate">{c.statement}</p>
      {c.signed_how === "tablet" ? <div className="csign"><Ink d={c.drawn} title={`Signature of ${other ? c.signer : c.name}`} /><p>{other ? `${c.signer} (${c.relation}), for ${c.name}` : c.name}<br />Signed on the clinic&apos;s tablet, {new Date(c.signed_at).toLocaleString("en-US", { dateStyle: "long", timeStyle: "short" })}{c.interpreter && <><br />Translated by {c.interpreter}</>}</p></div>
        : c.signed_how === "paper" ? <p className="csign">Signed on paper, {full(c.signed_on)}.</p>
        : !c.ended_at && <div className="cblank"><span>Signature of the patient, or of the person who signs for the patient</span><span>Name, and who you are to the patient</span><span>Date</span><span>Name of the interpreter, if there was one</span></div>}
      {c.example && <p className="fine">Example wording, not approved by a doctor or a lawyer.</p>}
    </article>
  </Shell>;
}
