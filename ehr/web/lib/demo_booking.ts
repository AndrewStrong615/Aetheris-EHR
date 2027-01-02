// The booking part of the public demo (backend/app/waiting.py and hours.py are the real one): kinds of visits, times that were given back, who waits. WHO IS OFFERED WHAT is not
// worked out here: lib/waiting.ts does that for the demo and the real EHR alike.
import { DRUGS, TROUBLE } from "@/lib/visitTypes";
import { GONE, lengthOf, notFilled, oddTime, plusDays, USUAL, type Hours } from "@/lib/hours";

type Row = Record<string, any>;
type Db = { patients: Row[]; appointments: Row[]; encounters: Row[]; recalls: Row[]; treatments?: Row[]; freed?: Row[]; booked?: boolean };
/** backend/app/hours.py TYPES; backend/tests/test_booking.py compares them. */
export const LENGTHS: Record<string, number | null> = { "new": 40, "follow-up": null, "injection": 15, "laser": 30, "post-op": 15, "testing": 30, "glasses": 30 };
export const SHOT = new RegExp(`\\b(?:injections?|injected|intravitreal|implant|anti-?vegf|${DRUGS})\\b`, "i");
const pad = (n: number) => String(n).padStart(2, "0"), dayOf = (at: string) => new Date(at).toLocaleDateString("en-CA"), localOf = (at: string) => { const d = new Date(at); return `${dayOf(at)}T${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const mins = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5));

/** What a new or a moved booking keeps besides its time. */
export const kept = (body: Row, was: Row = {}): Row => { const visit_type = body.visit_type ?? was.visit_type ?? null, on = body.sooner !== undefined ? body.sooner !== null : !!was.sooner_since;
  return { visit_type, minutes: (visit_type && LENGTHS[visit_type]) || 20, sooner_since: on ? was.sooner_since ?? new Date().toISOString() : null, sooner_note: body.sooner !== undefined ? body.sooner || null : was.sooner_note ?? null, sooner_no: on ? was.sooner_no ?? [] : [] }; };
/** A booking that is cancelled, or moved away, gives its time back (the trigger frees_its_time). */
export function gaveBack(db: Db, a: Row, id: () => string) {
  if (Date.parse(a.starts_at) < Date.now()) return;
  const f = (db.freed ??= []).find((x) => x.provider_id === a.provider_id && x.starts_at === a.starts_at);
  if (f) f.freed_at = new Date().toISOString(); else db.freed.push({ freed_id: id(), provider_id: a.provider_id, starts_at: a.starts_at, freed_at: new Date().toISOString() });
}
const open = (db: Db) => db.appointments.filter((a) => !GONE.includes(a.status));
function free(db: Db, hours: Hours, provider: string) {
  return (db.freed ?? []).flatMap((f) => {
    const at = Date.parse(f.starts_at), t = localOf(f.starts_at), others = open(db).filter((a) => a.provider_id === f.provider_id).map((a) => [Date.parse(a.starts_at), Date.parse(a.starts_at) + lengthOf(hours, a as any) * 6e4]);
    if (at < Date.now() + 2 * 36e5 || oddTime({ ...hours, takes: 5 }, t, f.provider_id) || others.some(([a, b]) => a <= at && at < b)) return [] as Row[];
    const e = hours.hours ?? USUAL, ends = [e.days[new Date(at).getDay()]![1], ...(e.lunch ? [e.lunch[0]] : [])].map((x) => at + (mins(x) - mins(t.slice(11))) * 6e4);
    return [{ ...f, provider, day: t.slice(0, 10), room: Math.floor((Math.min(...[...ends, ...others.map(([a]) => a)].filter((x) => x > at)) - at) / 6e4) } as Row];
  }).sort((a: Row, b: Row) => a.starts_at.localeCompare(b.starts_at) || a.freed_id.localeCompare(b.freed_id));
}
export function waiting(db: Db, hours: Hours, provider: string, limit: (r: Row) => string | null) {
  const line = db.appointments.filter((a) => a.status === "scheduled" && a.sooner_since && Date.parse(a.starts_at) > Date.now()).sort((a, b) => a.sooner_since.localeCompare(b.sooner_since) || a.appointment_id.localeCompare(b.appointment_id)).map((a) => {
    const p = db.patients.find((x) => x.patient_id === a.patient_id)!, r = db.recalls.find((x) => x.recall_id === a.recall_id && x.encounter_id && x.status === "scheduled"), day = dayOf(a.starts_at), late_after = r ? limit(r) : null;
    // as line() there: nobody within four weeks of another injection, given or booked, whatever the booking calls itself; only a complaint is not held back
    const trouble = a.visit_type !== "injection" && TROUBLE.test((a.reason ?? "").toLowerCase()), held = !trouble && (!["glasses", "testing", "laser"].includes(a.visit_type) || SHOT.test(a.reason ?? ""));
    const shot = held && (db.treatments ?? []).filter((t) => t.patient_id === a.patient_id && !t.removed_at && (t.code === "67028" || SHOT.test(`${t.name} ${t.drug ?? ""}`))).map((t) => t.done_on).sort().pop();
    const wanted = trouble ? null : db.recalls.filter((x) => x.patient_id === a.patient_id && x.encounter_id && x.status === "due" && x.due_on <= day).map((x) => x.due_on).sort().pop();
    const others = open(db).filter((x) => x !== a && x.patient_id === a.patient_id && dayOf(x.starts_at) >= dayOf(new Date().toISOString())), near = held ? others.filter((x) => x.visit_type === "injection" || SHOT.test(x.reason ?? "")) : [];
    return { ...a, day, minutes: lengthOf(hours, a as any), provider, first_name: p.first_name, last_name: p.last_name, dob: p.dob, phone: p.phone, language: p.language ?? null, needs_interpreter: p.needs_interpreter ?? null, due_on: r?.due_on ?? null, late_after,
      late: !!late_after && day > late_after, not_before: [r?.due_on, wanted, shot && plusDays(shot, 28)].filter(Boolean).sort().pop() ?? null, other_days: [...new Set([...others.map((x) => dayOf(x.starts_at)), ...near.flatMap((x) => Array.from({ length: 55 }, (_, n) => plusDays(dayOf(x.starts_at), n - 27)))])].sort() } as Row;
  });
  return { free: line.length ? free(db, hours, provider) : [], waiting: line };
}
/** Sunday to Saturday, as the calendar on the wall. */
export function week(db: Db, day: string, provider: string, limit: (r: Row) => string | null) {
  const first = plusDays(day, -new Date(`${day}T12:00:00Z`).getUTCDay()), last = plusDays(first, 6);
  return db.appointments.filter((a) => { const d = dayOf(a.starts_at); return d >= first && d <= last; }).sort((a, b) => a.starts_at.localeCompare(b.starts_at)).map((a) => { const p = db.patients.find((x) => x.patient_id === a.patient_id)!, r = db.recalls.find((x) => x.recall_id === a.recall_id && x.encounter_id && x.status === "scheduled");
    return { ...a, due_on: r?.due_on ?? null, late_after: r ? limit(r) : null, minutes: a.minutes ?? null, visit_type: a.visit_type ?? null, visit_status: db.encounters.find((e) => e.encounter_id === a.encounter_id)?.status ?? null, first_name: p.first_name, last_name: p.last_name, provider }; });
}

// Made-up people who only have a booking: a calendar with nobody in it shows nothing. [first, last, birthday, sex, working day from now, time, kind, reason]
const BOOKED: [string, string, string, string, number, string, string, string][] = [
  ["Ivy", "Notional", "1951-02-08", "F", 0, "09:00", "injection", "Eylea, right eye"], ["Omar", "Exemplar", "1944-10-19", "M", 0, "09:20", "injection", "Vabysmo, left eye"], ["Petra", "Imaginova", "1979-07-02", "F", 0, "10:20", "new", "new patient, dry eyes"],
  ["Silas", "Pretendham", "1938-12-27", "M", 0, "11:20", "post-op", "after cataract surgery, one week"], ["Mira", "Fabricant", "1963-04-15", "F", 0, "13:40", "follow-up", "glaucoma follow-up"], ["Theo", "Makebelieve", "2009-09-09", "M", 0, "14:20", "glasses", "glasses check"], ["Lena", "Storybrook", "1970-01-31", "F", 0, "15:20", "testing", "visual field"],
  ["Hugo", "Inventson", "1955-08-22", "M", 1, "09:20", "follow-up", "dry eye follow-up"], ["Anya", "Modelska", "1947-03-03", "F", 1, "10:00", "laser", "SLT, right eye"], ["Felix", "Dummyworth", "1988-11-11", "M", 1, "11:00", "new", "new patient, second opinion on cataracts"], ["Rosa", "Specimen", "1941-05-26", "F", 1, "13:20", "injection", "Eylea, left eye"],
  ["Jonas", "Hypotheca", "1966-06-06", "M", 1, "14:00", "follow-up", "diabetic eye exam"], ["Clara", "Testarosa", "1959-09-17", "F", 2, "09:00", "post-op", "after cataract surgery, one month"], ["Emil", "Phantomas", "1973-02-14", "M", 2, "09:40", "follow-up", "glaucoma follow-up"], ["Greta", "Notareal", "1950-10-05", "F", 2, "10:40", "testing", "visual field and OCT of the nerve"],
  ["Milo", "Conjecture", "1992-12-01", "M", 2, "13:00", "glasses", "contact lens check"], ["Tessa", "Fauxley", "1948-07-28", "F", 3, "09:20", "injection", "Avastin, right eye"], ["Arlo", "Supposeit", "1961-01-20", "M", 3, "10:00", "new", "new patient, cataract evaluation"], ["Nina", "Mythwell", "1976-08-13", "F", 3, "14:40", "follow-up", "iritis follow-up"],
  ["Otis", "Figment", "1953-04-04", "M", 4, "10:20", "laser", "YAG, left eye"], ["Vera", "Allegory", "1945-11-23", "F", 4, "11:20", "follow-up", "macular degeneration check"], ["Dora", "Placeholt", "1957-05-09", "F", 12, "10:00", "follow-up", "blurry near vision"]];
/** Once per browser: bookings of the coming working days, somebody who would like to come sooner, and a time that was given back. */
export function seedBookings(db: Db, id: () => string, hours: Hours, provider: string): boolean {
  if (db.booked) return false;
  db.booked = true;
  const today = dayOf(new Date().toISOString()), days: string[] = [];
  for (let d = plusDays(today, 1); days.length < 13; d = plusDays(d, 1)) if (!notFilled(hours, d, provider)) days.push(d);
  const at = (n: number, t: string) => new Date(`${days[n]}T${t}:00`).toISOString(), now = new Date().toISOString();
  BOOKED.forEach(([first_name, last_name, dob, sex, n, time, visit_type, reason], i) => {
    const patient_id = `b${i}`, waits = n === 12;
    db.patients.push({ patient_id, first_name, last_name, dob, sex, language: null, needs_interpreter: null, phone: `214-555-02${pad(i)}`, insurance_payer_id: "DEMO-PAYER", insurance_member_id: `M-200-${first_name}`, created_at: now });
    db.appointments.push({ appointment_id: id(), patient_id, provider_id: provider, starts_at: at(n, time), reason, status: "scheduled", encounter_id: null, ...kept({ visit_type, sooner: waits ? "mornings only" : undefined }) });
  });
  (db.freed ??= []).push({ freed_id: id(), provider_id: provider, starts_at: at(3, "11:00") });      // the texts of the demo make another one (demo_reminders.ts)
  return true;
}
