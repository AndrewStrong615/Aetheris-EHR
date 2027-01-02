"use client";
// When and with whom: the two fields every booking uses (schedule, follow-ups), with the first free time of that doctor filled in until
// someone types one, inside the clinic's opening hours (lib/hours.ts), and one line that says who already has that time and what is
// unusual about it. A warning, never a refusal: clinics do put two patients in one place, and see an emergency on a Sunday.
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import { days, dayWith, firstFree, GONE, holiday, nextOpen, notFilled, oddTime, offers, officeOf, opening, placeOf, places, planned, plusDays, several, taken, visitMinutes, type Hours, type Offer } from "@/lib/hours";
import { clock } from "@/lib/time";
import { KINDS, kindOf, lasting, type Kind } from "@/lib/visitTypes";
import { TryAgain } from "@/components/TryAgain";

// at: YYYY-MM-DDTHH:MM here. auto: the time is not typed: "looking" for a free one (nothing can be booked yet), or found and still "ours"
// kind: what somebody chose instead of the guess from the reason. sooner: they would like to come sooner if a time opens ("" or what they said: "mornings only"); undefined: no. was: what the booking that is moved said about it (null: no), so that only a change is sent: another desk may have written something meanwhile
// office: where somebody chose to have it. place: where it will be, chosen or by the doctor's plan ("": nobody knows, somebody has to choose; undefined: this clinic has one office)
export type Slot = { office?: string; place?: string; at: string; provider: string; auto?: "looking" | "ours"; kind?: Kind; sooner?: string; was?: string | null };
export type Doctor = { user_id: string; full_name: string };
export const ymd = (d: Date) => d.toLocaleDateString("en-CA");   // YYYY-MM-DD, local
/** Nothing is booked on a day that is over, at half a date, or before the first free time is known. */
export const canBook = (s: Slot) => !!s.provider && s.auto !== "looking" && s.place !== "" && /^20\d\d-\d\d-\d\dT\d\d:\d\d/.test(s.at) && s.at.slice(0, 10) >= ymd(new Date());
/** What is sent of it, whichever form it is: the time, the doctor, the kind of visit (its length follows from it), and whether they wait for an earlier one. */
export const slotBody = (s: Slot, reason?: string | null, fresh?: boolean) => ({ starts_at: new Date(s.at).toISOString(), provider_id: s.provider || undefined, office_id: s.place || undefined, visit_type: s.kind ?? kindOf(reason, fresh), sooner: s.was !== undefined && s.was === (s.sooner ?? null) ? undefined : s.sooner?.trim() ?? null });
/** The day as it is told after booking; the year only when it is another one. */
export const dayWords = (at: string) => { const d = new Date(at); return d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric", ...(d.getFullYear() !== new Date().getFullYear() && { year: "numeric" }) }); };

/** besides: the appointment that is being moved. roll: a full or closed day goes on to the next one. A follow-up goes to the day it is `due`, or to the
 *  nearest day with a free place the doctor can accept (`limit`: the last day this visit can wait); one that is moved, to the nearest one to the day it was
 *  booked for. Nothing past the limit is filled in while an earlier day can be offered: then a person chooses (`offered`). */
export function BookingTime({ slot, set, providers, besides, moved: old0, roll, due, limit, autoFocus, reason, fresh }: { /** the booking that is moved, as its row shows it: its day may not be loaded here */ moved?: any;  reason?: string | null; /** registered a moment ago */ fresh?: boolean; slot: Slot; set: (x: Partial<Slot>) => void; providers: Doctor[]; besides?: string; roll?: boolean; due?: string | null; limit?: string | null; autoFocus?: boolean }) {
  const [lists, setLists] = useState<Record<string, any[] | null>>({});   // who is booked, per day; null: could not be read
  const [all, setH] = useState<Hours & { failed?: boolean } | null>(null), kind = slot.kind ?? kindOf(reason, fresh);
  // a practice with several offices: a booking that is moved stays at its own office only when nobody has said where that doctor is
  const old = besides ? Object.values(lists).flat().find((a) => a?.appointment_id === besides) ?? old0 : undefined, samePlace = !!old?.starts_at && old.provider_id === slot.provider && ymd(new Date(old.starts_at)) === slot.at.slice(0, 10), plan = !!all && planned(all, slot.at.slice(0, 10), slot.provider).has, office = slot.office ?? (plan && !samePlace ? undefined : old?.office_id ?? undefined);
  const h = useMemo(() => all && { ...lasting(all, kind), office }, [all, kind, office]);      // the opening hours, for a visit of this length
  const date = slot.at.slice(0, 10), others = (day: string) => (lists[day] ?? []).filter((a) => a.appointment_id !== besides), rows = others(date);
  const known = !!h && !!lists[date], failed = lists[date] === null;
  const [from] = useState(date);   // where the search for a free time began: it gives up after three weeks of full days, never on a closed one, then the hint says who has the time
  const tomorrow = plusDays(ymd(new Date()), 1), first = from < tomorrow ? from : tomorrow, want = due && (besides && from <= (limit ?? from) ? from : due), onward = roll && !due;
  const [again, setAgain] = useState(0), afresh = () => { setAsked(0); setLists({}); setAgain(again + 1); };      // another doctor, or a line pressed after the phone call: who is booked is read again
  const [offered, setOffered] = useState<Offer[]>([]), [chosen, setChosen] = useState<Offer | null>(null);
  const readHours = () => api<Hours>("/clinic/hours").then(setH).catch(() => setH({ hours: null, closures: [], failed: true }));
  useEffect(() => void readHours(), []);
  const read = (days: string[], on: () => boolean) => Promise.all(days.map((x) => api<any[]>(`/appointments?day=${x}`).then((r) => [x, r], () => [x, null]))).then((got) => { if (on()) setLists((l) => ({ ...l, ...Object.fromEntries(got) })); });
  useEffect(() => {
    if (!/^20\d\d-/.test(date)) return;   // a year still being typed
    let on = true; void read([date], () => on);
    return () => { on = false; };
  }, [date, again]);
  const [asked, setAsked] = useState(0);
  // React runs the search below once more for the screen BEFORE a key or a press, but after it: its answer then replaced the day just typed
  const touched = useRef(false), choose = (x: Partial<Slot>) => { touched.current = true; set(x); };
  useLayoutEffect(() => { touched.current = false; });
  useEffect(() => {
    if (touched.current || slot.auto !== "looking" || !h || !slot.provider) return;
    if (h.failed && besides) return set({ at: "", auto: undefined });   // moved because of a closed day, and nobody knows which days are open: a person chooses
    if (due && want) {      // a follow-up: its days are compared, each with who is booked on it
      const now = `${ymd(new Date())}T${new Date().toTimeString().slice(0, 5)}`, spots = (day: string, who: string) => places({ ...h, holidays: [], now }, day, who);   // on a holiday too: a person can choose it
      const free = (day: string, who: string) => firstFree({ ...h, holidays: [], now }, day, who, others(day));
      const enough = Object.keys(lists).length >= 40;      // full for weeks: the day itself, and the hint says who has the time
      const search: Hours = { ...h, now, full: (day, who) => !enough && !!lists[day] && spots(day, who).length > 0 && !free(day, who) }, own = chosen ?? dayWith(search, due, first, slot.provider, limit, want);
      if (!chosen && limit && !h.failed && (own.day > limit || own.full) && !providers.length) return;      // who else could see the patient is not known yet
      const found = chosen || h.failed ? [] : offers(search, due, first, slot.provider, providers.map((p) => p.user_id), limit, want);
      const unread = [own, ...found].map((x) => x.day).filter((day) => lists[day] === undefined);
      if (unread.length && Object.keys(lists).length < 60) { let on = true; void read([...new Set(unread)], () => on); return () => { on = false; }; }
      if (found.length) { setOffered(found); return set({ at: "", auto: "ours" }); }
      return set({ at: free(own.day, own.provider) ?? spots(own.day, own.provider)[0] ?? `${own.day}T${opening(h, own.day, own.provider)}`, auto: lists[own.day] ? "ours" : undefined });
    }
    if (failed) {      // the form works without the list of the day, and says so; never on a closed day all the same
      if (!onward || !notFilled(h, date, slot.provider, true) || asked >= 25) return set({ auto: undefined });
      const to = nextOpen(h, date, slot.provider); setAsked(asked + 1); return set({ at: `${to}T${opening(h, to, slot.provider)}` });
    }
    if (!known) return;
    const worked = !h.hours && rows.some((a) => a.provider_id === slot.provider), closed = !!notFilled(h, date, slot.provider, worked);
    const free = closed && onward ? undefined : firstFree({ ...h, now: `${ymd(new Date())}T${new Date().toTimeString().slice(0, 5)}` }, date, slot.provider, rows, closed || worked);
    if (!free && onward && asked < (closed ? 25 : 21)) { const to = nextOpen(h, date, slot.provider, asked < 21); setAsked(asked + 1); return set({ at: `${to}T${opening(h, to, slot.provider)}` }); }
    set({ at: free ?? `${date}T${opening(h, date, slot.provider)}`, auto: "ours" });
  }, [slot.auto, slot.provider, slot.at, lists, h, chosen, providers]);
  // the reason now says that the visit takes longer, and the free time that was found is too short for it: another one is looked for
  const tight = slot.auto === "ours" && !!slot.at && known && !chosen && !offered.length && (taken(h!, rows, slot.at, slot.provider).length > 0 || !!oddTime(h!, slot.at, slot.provider)), was = useRef(kind);
  useEffect(() => { if (was.current === kind || !known) return; was.current = kind; if (tight) { setAsked(0); set({ at: `${from}T09:00`, auto: "looking" }); } }, [kind, known, tight]);
  // the same day with the same doctor: it stays where it is, whatever the plan says
  const place = !h || h.failed || !several(h) ? undefined : slot.office ?? (samePlace && old.office_id ? old.office_id : placeOf(h, date, slot.provider)?.office_id) ?? "", offices = place === undefined ? [] : h!.offices!, moved = place && old?.office_id && old.office_id !== place ? officeOf(h!, old.office_id)?.name : "";
  useEffect(() => { if (slot.place !== place && h) set({ place }); }, [place, slot.place, !h]);
  const d = new Date(slot.at), same = known ? taken(h, rows, slot.at, slot.provider) : [];
  const over = canBook({ ...slot, provider: "-", auto: undefined }) ? d.getTime() < Date.now() - 20 * 6e4 && "This time has passed." : !!slot.at && !/^[01]/.test(slot.at) && slot.at.slice(0, 10) < ymd(new Date()) && "This day is over: choose another.";
  const n = rows.filter((a) => a.provider_id === slot.provider && !GONE.includes(a.status)).length;
  const odd = h && slot.provider && !isNaN(d.getTime()) ? oddTime({ ...h, office: place || undefined }, slot.at, slot.provider) : "", start = !want ? from : want > first ? want : first;
  const late = !!limit && !isNaN(d.getTime()) && date > limit && !(besides && date === from && !slot.auto), who = (id: string) => providers.find((p) => p.user_id === id)?.full_name ?? "this doctor";
  return <>
    <label className="when">When<input type="datetime-local" autoFocus={autoFocus} required value={slot.at} min={`${ymd(new Date())}T00:00`} max="2099-12-31T23:59" onChange={(e) => choose({ at: e.target.value, auto: undefined })} /></label>
    <label>Provider<select value={slot.provider} required onChange={(e) => { afresh(); setOffered([]); setChosen(null); choose({ provider: e.target.value, ...(slot.auto && { at: `${from}T09:00`, auto: "looking" }) }); }}>
      {!providers.some((p) => p.user_id === slot.provider) && <option value="">Choose a doctor</option>}
      {providers.map((p) => <option key={p.user_id} value={p.user_id}>{p.full_name}</option>)}</select></label>
    {offices.length > 0 && <label>Office<select value={place} required data-testid="office" onChange={(e) => { afresh(); setOffered([]); setChosen(null); choose({ office: e.target.value, ...(slot.auto && { at: `${from}T09:00`, auto: "looking" }) }); }}>
      {!place && <option value="">Choose the office</option>}
      {offices.map((o) => <option key={o.office_id} value={o.office_id}>{o.name}</option>)}</select></label>}
    <label>Visit<select value={kind} data-testid="kind" onChange={(e) => set({ kind: e.target.value as Kind })}>
      {(Object.keys(KINDS) as Kind[]).map((k) => <option key={k} value={k}>{KINDS[k]}{all && `, ${visitMinutes(lasting(all, k), slot.provider)} min`}</option>)}</select></label>
    {offered.length > 0 && h && <div role="group" aria-label="Which day?" data-testid="offers" className="offers">
      <p className="sm warn" role="status">{dayWords(`${start}T12:00`)}: {notFilled(h, start, offered.at(-1)!.provider)} {who(offered.at(-1)!.provider)} has no free time near that day.</p>
      {offered.map((o) => { const n = days(due!, o.day), off = holiday(h, o.day);
        return <button key={o.day + o.provider} type="button" aria-pressed={chosen === o && !!slot.auto} onClick={() => { afresh(); setChosen(o); choose({ provider: o.provider, at: `${o.day}T09:00`, auto: "looking" }); }}>
          {dayWords(`${o.day}T12:00`)} with {who(o.provider)}{several(h) && placeOf(h, o.day, o.provider) && ` at ${placeOf(h, o.day, o.provider)!.name}`} <span className="muted">· {o.day <= limit! ? "in time" + (o.full ? ", but that day is full" : "") : `${n} day${n === 1 ? "" : "s"} late`}{off && `. ${off} Ask first.`}</span></button>; })}</div>}
    {slot.provider && (h?.failed || !isNaN(d.getTime())) && <div className={"sm booked-then " + (same.length || over || failed || odd || h?.failed ? "warn" : "muted")} role="status" data-testid="booked-then" style={{ flexBasis: "100%", margin: 0 }}>
      {slot.auto === "looking" ? !due || providers.length ? "Looking for the first free time…" : "Waiting for the list of doctors…" : <>
        {slot.auto === "ours" && h && date !== start && !offered.length && (want ? `${dayWords(`${start}T12:00`)}: ${notFilled(h, start, slot.provider) || "no free time."} ` : `First free time after ${dayWords(`${from}T12:00`)}${notFilled(h, from, slot.provider) ? `. ${notFilled(h, from, slot.provider)}` : " (no free time)."} `)}
        {known && `${d.toLocaleDateString([], { weekday: "long" })}, ${n === 0 ? "nothing else booked" : `${n} already booked`} with this provider.`}
        {same.length > 0 && ` ${same.map((a) => `${a.first_name} ${a.last_name} has ${clock(a.starts_at)}`).join(", ")}.`}{over && ` ${over}`}{odd && <b> {odd}</b>}{moved && <b> Until now this visit was at {moved}: tell the patient.</b>}
        {/* looked up again: the time that stands above stays, only what is said about it changes */}
        <TryAgain what={[failed && "Could not check who already has this time.", h?.failed && "Could not check the opening hours."].filter(Boolean).join(" ")} err={failed || h?.failed ? "You can book all the same." : ""} again={() => Promise.all([h?.failed && readHours(), failed && read([date], () => true)])} /></>}</div>}
    {late && <p className="sm warn booked-then" role="status" style={{ flexBasis: "100%", margin: 0 }}>The doctor wanted this visit by {dayWords(`${due}T12:00`)}. If no earlier day is possible, book it: the physicians will be told.</p>}
    {/* only where an earlier visit is possible at all: nobody waits for a day before the one the doctor wanted */}
    {(slot.sooner !== undefined || !isNaN(d.getTime()) && slot.auto !== "looking" && date > plusDays(ymd(new Date()), 2) && !(due && date <= due)) && <div className="row sooner" data-testid="sooner">
      <label className="row"><input type="checkbox" checked={slot.sooner !== undefined} onChange={(e) => set({ sooner: e.target.checked ? "" : undefined })} />Wants to come sooner if a time opens</label>
      {slot.sooner !== undefined && <input aria-label="When could they come?" maxLength={120} placeholder="When? e.g. mornings only" value={slot.sooner} onChange={(e) => set({ sooner: e.target.value })} />}</div>}
  </>;
}

/** Said after booking, by the server's word: someone else can have taken the time, or a day away been entered, while this was being typed. */
export const alsoThen = (r: { also_then?: any[]; unusual?: string | null; office?: string | null; other_office?: string | null } | null) => (r?.office ? ` At ${r.office}.` : "") + (r?.other_office ? ` ${r.other_office}` : "") + (r?.unusual ? ` ${r.unusual}` : "") + (r?.also_then?.length ? ` That time is shared: ${r.also_then.map((a) => `${a.first_name} ${a.last_name} has ${clock(a.starts_at)}`).join(", ")} with the same doctor.` : "");
