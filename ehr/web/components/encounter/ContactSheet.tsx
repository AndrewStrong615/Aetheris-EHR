// The contact lens prescription on paper (backend/app/contact_lens_routes.py `sheet`): a page of its own, and a sheet of the take-home page. Only what counts today gets here; the server leaves the numbers out otherwise.
import type { LensEye } from "./ContactLenses";

type Sheet = { od: LensEye | null; os: LensEye | null; replacement: string | null; notes: string | null; until: string; written: string };
export function ContactSheet({ x, clinic, patient, dob, exam, physician, home }: { home?: boolean; x: Sheet; clinic: { name: string; address?: string | null; phone?: string | null }; patient: string; dob: string; exam: string; physician: string }) {
  const rows = [["Right eye", x.od], ["Left eye", x.os]] as [string, LensEye | null][];
  return <section className="rx" data-testid="contacts-sheet">
    <header><div><b>{clinic.name}</b>{clinic.address && <div>{clinic.address}</div>}</div>{clinic.phone && <b className="phone">{clinic.phone}</b>}</header>
    <h1>Prescription for contact lenses</h1>
    <p className="who">{patient}, born {dob}. Eyes examined on {exam}. Written on {x.written}. <b>Good until {x.until}.</b></p>
    <table><thead><tr>{["", "Lens", "Base curve", "Diameter", "Power", "Cylinder", "Axis", "Add"].map((h) => <th key={h}>{h}</th>)}</tr></thead>
      <tbody>{rows.map(([name, e]) => <tr key={name}><td><b>{name}</b></td>{e ? <><td className="lens">{e.brand}</td>{[e.bc, e.dia, e.sph, e.cyl, e.axis, e.add].map((v, i) => <td key={i}>{v || <span className="was">none</span>}</td>)}</> : <td colSpan={7}>No contact lens for this eye</td>}</tr>)}</tbody></table>
    {x.replacement && <p>New lenses {x.replacement}.</p>}{x.notes && <p>{x.notes}</p>}
    <p>Prescribed and signed electronically by {physician}.</p>
    <p>This prescription is yours. You can buy your contact lenses wherever you like. It is not for glasses. Take the lenses out and call us at once if an eye hurts, turns red or sees less.</p>
    {!home && <div className="slip" data-testid="contacts-slip"><b>For the clinic&apos;s file. Keep it for three years.</b>
      <p>I was given a copy of my contact lens prescription when my fitting was finished.</p><p>{patient}, born {dob}</p>
      <div className="lines"><span>Patient&apos;s signature</span><span>Date</span></div></div>}
  </section>;
}
