"use client";
// The take-home page itself (backend/app/summary.py), word for word what the server made of the signed note: on the staff's page that prints it (app/summary), and at home on the patient's own page (app/portal, `home`):
// there a booking may have been moved since, nobody can ask "before you leave" any more, and there is no slip to sign. Nothing else may differ.
import "@/app/summary/summary.css";
import { DropSchedule } from "./DropSchedule";
import { ContactSheet } from "./encounter/ContactSheet";

const STATUS: Record<string, string> = { "Ask us": "ASK US", "Read this": "READ THIS", Stop: "STOP" };

function List({ title, lines }: { title: string; lines: (string | null | undefined)[] }) {
  const some = lines.filter(Boolean);
  return some.length ? <section><h2>{title}</h2><ul>{some.map((x, i) => <li key={i}>{x}</li>)}</ul></section> : null;
}

/** "Ask us before you leave" is too late at home. The words come from the server, so every text of the page is gone through. */
const athome = (x: any): any => (typeof x === "string" ? x.replace(/ask us before you leave/g, "call us").replace(/Ask us before you leave/g, "Call us") : Array.isArray(x) ? x.map(athome) : x && typeof x === "object" ? Object.fromEntries(Object.entries(x).map(([k, v]) => [k, athome(v)])) : x);

export function SummaryPaper({ c: said, home, paper }: { c: any; home?: boolean; paper?: React.Ref<HTMLElement> }) {
  const c = home ? { ...athome(said), plan: said.plan, corrections: said.corrections } : said, ask = home ? "call us" : "ask us before you leave", Ask = home ? "Call us" : "Ask us before you leave";      // the doctor's own words stay as they are
  return (
  <article ref={paper} className="summary" aria-label="The take-home page" data-testid="summary">
    <header><div><b>{c.clinic}</b>{c.address && <div>{c.address}</div>}</div>{c.phone && <b className="phone">{c.phone}</b>}</header>
    <h1>Your eye visit on {c.visit}</h1>
    <p className="who">{c.patient}, born {c.dob}. Seen by {c.physician}.{c.interpreter && <> <b>Interpreter needed: {c.interpreter}.</b></>}</p>
    {c.glasses?.state === "withdrawn" && <section className="fix" data-testid="rx-withdrawn"><h2>Your glasses prescription was withdrawn</h2><p>If you have a copy of the one from this visit, do not use it, and no glasses numbers anywhere else on this page. Ask us about a new one.</p></section>}
    {c.glasses?.moved && c.glasses.state !== "withdrawn" && <section className="fix" data-testid="rx-moved"><h2>Your glasses prescription was changed after your visit</h2><p>{c.glasses.state ? "Glasses numbers in your doctor's words on this page do not count any more." : "Only the prescription on its own sheet counts. Glasses numbers in your doctor's words on this page do not count any more."}</p></section>}
    {c.corrections.length > 0 && <section className="fix" data-testid="fix"><h2>Corrected after your visit</h2>{c.corrections.map((x: any, i: number) => <p key={i}>{x.day}: {x.text}</p>)}
      <p>Where this is different from the rest of the page, this counts.</p></section>}
    {c.plan && <section data-testid="plan"><h2>What your doctor wrote</h2><p className="plan">{c.plan}</p></section>}
    <section><h2>Your medicines</h2>
      {c.newer_visit ? <p><b>Your medicines may have changed since.</b> Follow the page of your visit on {c.newer_visit}.</p> : <>
        {c.plan && c.medicines.length > 0 && <p>This is the list on your chart. Your doctor&apos;s words above count more: if the list says something else, {ask}.</p>}
        {c.medicines.length > 0 ? <table data-testid="medicines"><thead><tr><th>Medicine</th><th>Which eye</th><th>How to use it</th><th>Today</th></tr></thead>
          <tbody>{c.medicines.map((m: any, i: number) => <tr key={i} className={m.status === "Stop" ? "stop" : ""}><td><b>{m.name}</b></td><td>{m.eye}</td>
            <td>{m.status === "Stop" ? <b>Do not use it any more</b> : m.how}{m.corrected && <div className="was"><b>Read the correction above first.</b></div>}{m.was && <div className="was">{m.was}</div>}</td><td className="st">{STATUS[m.status] ?? m.status}</td></tr>)}</tbody></table>
          : <p>No medicine is listed for this visit. If your doctor spoke of one, {ask}.</p>}
        {c.also_named.length > 0 && <p><b>Your doctor&apos;s plan also speaks of {c.also_named.join(", ")}. {Ask} whether to use it, and how.</b></p>}
        {c.more_in_plan.length > 0 && <p><b>Your doctor&apos;s plan also says: {c.more_in_plan.join(" ")}</b> If you are not sure which medicine that is, {ask}.</p>}
        {c.schedule && <p>Times of the day for your eye drops: see the sheet &quot;Your eye drops&quot;.</p>}
        {c.old_schedule && <p><b>An older sheet &quot;Your eye drops&quot; does not count any more. Throw it away.</b></p>}
        {c.which_stops && <p><b>One of your medicines is stopped. {home ? "Call us and ask which one." : "Ask us which one before you leave."}</b></p>}
        {c.other_medicines.length > 0 && <p>Also on your list, not changed by us: {c.other_medicines.join(", ")}.</p>}</>}
    </section>
    <List title="Done at this visit" lines={c.done.map((d: any) => d.name + (d.drug ? `: ${d.drug}` : ""))} />
    <List title="Diagnosis" lines={c.diagnoses} />
    <List title="Your next visit" lines={[c.follow_up && `Your doctor wrote: ${c.follow_up}`, ...(home ? [(c.visits.length > 0 || c.to_book.length > 0) && "The visits booked for you now stand on the first page here."] : [...c.visits, ...c.to_book])]} />
    <List title="Tests and referrals still to come" lines={c.orders} />
    <section><h2>Questions, or something gets worse</h2><p>{c.phone ? <>Call {c.clinic}: <b>{c.phone}</b></> : <>Contact {c.clinic}.</>}</p></section>
    <footer>Written from the visit note signed by {c.physician}.{/\bO[DSU]\b/.test(JSON.stringify([c.medicines, c.plan, c.corrections, c.follow_up, c.orders])) && " OD = right eye, OS = left eye, OU = both eyes."}</footer>
    {c.schedule && <DropSchedule c={c} home={home} />}
    {c.glasses && !c.glasses.state && <section className="rx" data-testid="rx-sheet">
      <header><div><b>{c.clinic}</b>{c.address && <div>{c.address}</div>}</div>{c.phone && <b className="phone">{c.phone}</b>}</header>
      <h1>Prescription for eyeglasses</h1>
      <p className="who">{c.patient}, born {c.dob}. Eyes examined on {c.visit}. <b>Good until {c.glasses.until}.</b>{c.glasses.written && <> Written on {c.glasses.written}{c.glasses.replaces && "; it replaces any older copy"}.</>}</p>
      <table><thead><tr>{["", "Sphere", "Cylinder", "Axis", "Prism", "Add"].map((x) => <th key={x}>{x}</th>)}</tr></thead>
        <tbody>{c.glasses.eyes.map((r: string[]) => <tr key={r[0]}>{r.map((x, i) => <td key={i}>{i ? x || <span className="was">none</span> : <b>{x}</b>}</td>)}</tr>)}</tbody></table>
      {c.glasses.notes && <p>{c.glasses.notes}</p>}
      <p>Prescribed and signed electronically by {c.physician}.</p>
      <p>This prescription is yours. You can have your glasses made wherever you like. It is not for contact lenses.</p>
      {!home && <div className="slip" data-testid="rx-slip"><b>For the clinic&apos;s file. Keep it for three years.</b>
        <p>I was given a copy of my eyeglass prescription after my eye exam on {c.visit}.</p>
        <p>{c.patient}, born {c.dob}</p>
        <div className="lines"><span>Patient&apos;s signature</span><span>Date</span></div></div>}
    </section>}
    {c.contacts && !c.contacts.state && <ContactSheet home={home} x={c.contacts} clinic={{ name: c.clinic, address: c.address, phone: c.phone }} patient={c.patient} dob={c.dob} exam={c.visit} physician={c.physician} />}
  </article>
  );
}
