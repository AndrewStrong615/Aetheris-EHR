// The waiting list: who is offered which freed time (backend/app/waiting.py says which times are free, and who waits). Pure: e2e/waiting_unit.mjs.
export type Free = { freed_id: string; provider_id: string; provider: string; starts_at: string; day: string; room: number; office_id?: string | null; office?: string | null };      // room: minutes until the next booking
export type Waits = { appointment_id: string; patient_id: string; provider_id: string; starts_at: string; day: string; minutes: number; sooner_since: string; sooner_note: string | null; sooner_no: string[];
  not_before: string | null; late: boolean; other_days: string[]; office_id?: string | null; first_name: string; last_name: string; phone?: string | null; reason?: string | null };

/** May this patient be offered this time? With their own doctor at the same office, earlier than their booking, long enough, not before the day the doctor wanted, not on a day they are here anyway, not one they have refused. */
export const suits = (f: Free, w: Waits) => f.provider_id === w.provider_id && (f.office_id ?? null) === (w.office_id ?? null) && f.day < w.day && w.minutes <= f.room && !(w.not_before && f.day < w.not_before) && !w.other_days.includes(f.day) && !w.sooner_no.includes(f.freed_id);

/** Each freed time for the first in the line whom it suits: whoever comes later than the doctor wanted goes first, then who waits longest. One offer per patient, and no two
 *  offers over the same minutes: two people on the phone never promise the same time. */
export function offer(free: Free[], waiting: Waits[]): { f: Free; w: Waits }[] {
  const queue = [...waiting].sort((a, b) => Number(b.late) - Number(a.late) || a.sooner_since.localeCompare(b.sooner_since) || a.appointment_id.localeCompare(b.appointment_id)), out: { f: Free; w: Waits }[] = [];
  const at = (x: Free) => new Date(x.starts_at).getTime(), clash = (f: Free, w: Waits) => out.some((o) => o.f.provider_id === f.provider_id && at(f) < at(o.f) + o.w.minutes * 6e4 && at(o.f) < at(f) + w.minutes * 6e4);
  for (const f of [...free].sort((a, b) => a.starts_at.localeCompare(b.starts_at) || a.freed_id.localeCompare(b.freed_id))) {
    const i = queue.findIndex((w) => suits(f, w) && !clash(f, w));
    if (i >= 0) out.push({ f, w: queue.splice(i, 1)[0] });
  }
  return out;
}
