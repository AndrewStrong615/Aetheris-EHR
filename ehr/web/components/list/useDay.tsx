"use client";
// The bookings of one day as entries of the patient list, and the form that books, moves and checks in: the front desk's work. Check-in runs the insurance check and opens the visit for
// the technician in one step. A doctor or technician sees it only when they ask for it (`on`).
import { useEffect, useRef, useState, type ReactNode } from "react";
import { clock } from "@/lib/time";
import type { Where } from "@/lib/offices";
import { api, claim, DEMO, errText, go, link, qs, role } from "@/lib/api";
import { handed, HANDED } from "@/lib/assistant/handover";
import { booked } from "@/lib/assistant/thread";
import { askBeforeLeaving } from "@/lib/keys";
import { usd } from "@/components/Account";
import { money } from "@/components/CheckOut";
import { Receipt, usePaper } from "@/components/Paper";
import { alsoThen, BookingTime, canBook, dayWords, slotBody, ymd, type Doctor, type Slot } from "@/components/BookingTime";
import { clinicClosed, closedDay, doctorAway, several as offices, visitMinutes, type Hours } from "@/lib/hours";
import { LanguageChip } from "@/components/Language";
import { PatientPicker, type Patient } from "@/components/PatientPicker";
import { WeekCalendar, weekWords } from "@/components/WeekCalendar";
import { aboutOf, kindOf, lasting } from "@/lib/visitTypes";
import { TryAgain } from "@/components/TryAgain";
import { InSight, nameOf, type Act, type Item, type Source, Say } from "./Rows";
import { TOLD } from "./useFollowUps";

const WEEK = "aetheris_week";      // on this device: the week stands above the list
const local = (d = new Date()) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString();

/** desk: whose work this is; then what is over goes to the end of the list. booked: something was booked, the follow-ups are read again. */
export function useDay(on: boolean, desk: boolean, again: () => unknown, where: Where): Source & { rows: any[]; isToday: boolean; got: unknown; load: () => Promise<unknown>; adding: boolean; move: (a: any, free?: boolean, text?: { id: string; said: string }) => void; openWeek: () => void; weekly: ReactNode; to?: { key: string; n: number }; view: string; title: React.ReactNode; tools: React.ReactNode; add: React.ReactNode } {
  const [date, setDate] = useState(local().slice(0, 10));
  const [got, setGot] = useState<{ day: string; rows: any[] }>({ day: "", rows: [] });
  const rows = got.day === date ? got.rows : [];   // never one day's list under another date
  const [providers, setProviders] = useState<Doctor[]>([]);
  const [doctor, setDoctor] = useState("");   // whose day is shown; "" = everybody's
  const [booking, setBooking] = useState<Slot & { p: Patient; reason: string; move?: string; call?: { task: string; said: string; today: boolean }; text?: { id: string; said: string } } | null>(null);   // text: what the patient wrote, dealt with once the booking has moved; move: the appointment that gets another time; call: from the task "Call the patient: come today", which the booking ends
  const [second, setSecond] = useState<any[] | null>(null);   // the patient's other bookings that day: asked before a second one
  const [asking, setAsking] = useState<{ of: string; ask: boolean }>({ of: "", ask: false });   // may this reason of this patient (of) be a complaint nobody has a word for? The desk says so with one press
  const eye = useRef(false);   // what was pressed there
  const [adding, setAdding] = useState(false);
  const begun = useRef(false); begun.current = adding;   // a form is open: a call that loads slowly does not take its place
  const [busy, setBusy] = useState(false);
  const begins = useRef(date);   // the day that was "today" when it was last looked at
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState(""), [noDoctors, setNoDoctors] = useState("");   // why the day, or the list of doctors, could not be loaded
  const [taking, setTaking] = useState<{ of: string; id: string } | null>(null), [took, setTook] = useState<{ text: string; id: string } | null>(null);   // the copay of this booking is being taken; id: the payment's own number, so a second press is the same payment
  const { print, paper } = usePaper();
  const [seen, setSeen] = useState<{ a: any; by: string; here?: boolean } | null>(null), [far, setFar] = useState<{ a: any; text: string; at: string; seen?: boolean } | null>(null);   // far: booked at another office than the one this desk works at
     // the doctor signed a visit today before this check-in: which visit is it?
  const asked = useRef(0);   // the newest request wins: a late answer never shows one day's rows under another date
  const shownDay = useRef(date); shownDay.current = date;   // the day on screen now, not the one when a button was pressed
  const [hours, setHours] = useState<Hours | null>(null);
  const [week, setWeek] = useState(() => localStorage.getItem(WEEK) === "1"), [place, setPlace] = useState(""), [to, setTo] = useState<{ key: string; n: number; day: string }>();   // the week stands above the list. place: a time pressed there, before the patient is chosen. to: a booking pressed there, its row below is brought into sight
  useEffect(() => { if (to && to.day !== date) setTo(undefined); }, [date]);      // another day was chosen: coming back later must not jump there again
  const see = (w: boolean) => { localStorage.setItem(WEEK, w ? "1" : "0"); setWeek(w); };
  const load = (n = ++asked.current, day = shownDay.current, background = false) => api(`/appointments?day=${day}`, { background }).then((r) => { if (n === asked.current) { setGot({ day, rows: r }); setLost(""); } })
    .catch((x) => { if (n === asked.current && !background) setLost(errText(x)); });
  useEffect(() => {
    if (!on) return;
    setLost(""); void load();
    const t = setInterval(() => {   // shows who the doctor is finished with; a page left open overnight goes on to the new day, unless another day was chosen or a form is open
      const today = ymd(new Date());
      if (today !== begins.current && !begun.current) { const follow = shownDay.current === begins.current; begins.current = today; if (follow) return setDate(today); }
      void load(asked.current, shownDay.current, true);
    }, 20000);
    return () => clearInterval(t);
  }, [date, on]);
  useEffect(() => { if (on) void api<Hours>("/clinic/hours", { background: true }).then(setHours).catch(() => {}); }, [got]);   // only for the words "closed" and "away" under the date
  const loadDoctors = () => api<Doctor[]>("/providers").then((x) => { setProviders(x); setNoDoctors(""); return x; }).catch((x) => { setNoDoctors(errText(x)); return null; });
  useEffect(() => { if (on) void loadDoctors(); }, [on]);
  useEffect(() => setBooking((b) => (b && !b.provider ? { ...b, provider: own(b.p, !!b.move) } : b)), [providers, booking?.call?.task]);   // the list came after the patient was chosen, or a call opened the form

  useEffect(() => {   // "Book" on a doctor's "come today": patient, doctor, today and their words are filled in
    const id = qs("call"), task = qs("task");
    if (!id || !task) return;
    history.replaceState(null, "", link("/patients"));   // reloaded later, the form of a call that is booked must not open again
    api<any[]>(`/calls?brief=true&call_id=${id}`).then(([c]) => {
      if (begun.current) return setMsg({ text: `The call of ${c?.last_name}, ${c?.first_name} was slow to open, and you have started something else. Press Book on the task again.`, cls: "bad" });
      if (!["today", "week"].includes(c?.answer)) return setMsg({ text: "The doctor's answer to this call has changed. Look at the tasks again.", cls: "bad" });
      const said = c.said.slice(0, 200).trim();
      setAdding(true);
      start({ ...c, provider_id: c.doctor_id ?? c.answered_by }, { reason: said, call: { task, said, today: c.answer === "today" } });
    }).catch((x) => setMsg({ text: `Could not open the call. ${errText(x)} Press Book on the task again.`, cls: "bad" }));
  }, []);
  const told = useRef(() => {}); told.current = () => {   // "Book Nora tomorrow at 3": the assistant filled the form in; nothing is booked before the button is pressed
    const b = handed("book"), m = b ? null : handed("move"), slot = (x: { day?: string; time?: string }, was?: string) => ({ at: `${x.day ?? was?.slice(0, 10) ?? ymd(new Date())}T${x.time ?? was?.slice(11, 16) ?? "09:00"}`, auto: x.time ? undefined : "looking" as const });   // a time that was named stands, whoever has it
    if (b) void loadDoctors().then((all) => { const k = (b.doctor ?? "").toLowerCase().split(/\s+/).filter(Boolean), named = k.length ? (all ?? []).filter((d) => { const w = d.full_name.toLowerCase().split(/[^\p{L}'-]+/u); return k.every((x) => w.includes(x)); }) : [];
      setAdding(true); start(b.p, { ...slot(b), reason: b.reason ?? (booking?.p.patient_id === b.p.patient_id && !booking?.move ? booking?.reason : "") ?? "", ...(k.length && { provider: named.length === 1 ? named[0].user_id : "" }) });
      if (b.doctor && named.length !== 1) setMsg({ text: `No single doctor here is called ${b.doctor}. Please choose the doctor.`, cls: "warn" }); });
    else if (m) { move(m.a); if (m.day || m.time) edit(slot(m, local(new Date(m.a.starts_at)).slice(0, 16))); }
    else { const d = handed("day"); if (d) setDate(d.day); }      // "Open tomorrow's schedule"
  };
  useEffect(() => { const f = () => told.current(); f(); addEventListener(HANDED, f); return () => removeEventListener(HANDED, f); }, []);      // again while the page is open: "no, Friday"
  const reason = booking?.reason.trim() ?? "", of = `${booking?.p.patient_id}|${reason}`, plain = !booking || !!booking.move || DEMO || role() === "provider" || reason.length < 2 || reason === booking.call?.said;   // nothing to ask about
  const check = () => api<{ ask: boolean }>(`/patients/${booking!.p.patient_id}/calls/check`, { body: { said: reason, booked: true }, background: true })
    .then((r) => r.ask, () => true).then((ask) => { setAsking({ of, ask }); return ask; });   // no answer: ask
  useEffect(() => { if (plain || asking.of === of) return; const t = setTimeout(() => void check(), 300); return () => clearTimeout(t); }, [of, plain]);
  const ask = !plain && asking.of === of && asking.ask;

  async function book(anyway = false, pressed?: boolean) {   // pressed: "Eye problem" or "Can wait"
    if (busy || !canBook(booking!)) return;
    if (pressed !== undefined) eye.current = pressed;
    else if (!anyway) { eye.current = false; if (!plain && asking.of !== of) { setBusy(true); const a = await check(); setBusy(false); if (a) return; } }
    const b = booking!, starts_at = new Date(b.at).toISOString(), provider_id = b.provider;
    setBusy(true);
    try {
      const r: any = b.move ? await api(`/appointments/${b.move}/move`, { body: slotBody(b, b.reason) })
        : await api("/appointments" + (anyway ? "?confirm_second=true" : ""), { body: { patient_id: b.p.patient_id, ...slotBody(b, b.reason, b.p.fresh), reason: b.reason || undefined, ...(eye.current && { eye_problem: true }), ...(b.call && { call_task: b.call.task }) } });
      if (r?.appointment_id) { const t = local(new Date(starts_at)); booked(b.p.patient_id, r.appointment_id, t.slice(0, 10), t.slice(11, 16)); }      // "no, Friday": this very booking is meant, as it was saved
      setMsg({ text: `${b.move ? "Moved" : "Booked"} ${b.p.last_name}, ${b.p.first_name}: ${dayWords(b.at)} ${clock(starts_at)}${providers.length > 1 ? ` with ${providers.find((x) => x.user_id === provider_id)?.full_name}` : ""}.${r.called ? " The doctors see it now: tell one yourself as well if nobody answers within a few minutes." : eye.current && !b.move ? " The doctors have these words already." : ""}${b.call ? " The task to call them is closed." : ""}${r.late ? TOLD : ""}${alsoThen(r)}`, cls: r.also_then?.length || r.unusual ? "warn" : "ok" });
      if (b.text) await api(`/texts/${b.text.id}/over`, { body: { how: "dealt" } }).catch(() => {});      // no answer: the row stays, and a person closes it
      if (doctor && doctor !== provider_id) setDoctor(provider_id);   // the row just made is never hidden
      close(); setDate(b.at.slice(0, 10)); load(); again();
    } catch (x: any) {
      if (x.detail?.already_booked) { setMsg(null); setSecond(x.detail.already_booked); } else setMsg({ text: errText(x), cls: "bad" });
    }
    setBusy(false);
  }
  // the doctor whose day is shown, else the patient's own, else the only one there is; one who has left the clinic is never filled in
  const own = (p: Patient, moving = false) => (moving ? [p.provider_id] : [doctor, p.provider_id, providers.length === 1 ? providers[0].user_id : ""]).find((x) => x && providers.some((d) => d.user_id === x)) ?? "";
  // the day on screen (today when it is over)
  const start = (p: Patient, more: Partial<NonNullable<typeof booking>> = {}) => { setMsg(null); setPlace(""); change({ p, at: `${date > ymd(new Date()) ? date : ymd(new Date())}T09:00`, auto: "looking", reason: "", provider: own(p), ...(place && { at: place, auto: undefined }), ...more }); };
  const form = useRef(""); form.current = booking && !booking.move && !busy && booking.reason.trim() && booking.reason.trim() !== booking.call?.said ? `The booking of ${booking.p.first_name} ${booking.p.last_name} is not saved yet. Leave anyway?` : "";
  useEffect(() => askBeforeLeaving(() => form.current), []);
  const close = () => { setBooking(null); setPlace(""); setAdding(false); setSecond(null); };
  const change = (b: typeof booking) => { setBooking(b); setSecond(null); };
  const edit = (x: Partial<NonNullable<typeof booking>>) => { setBooking((b) => b && (x.auto === "ours" && b.auto !== "looking" ? b /* the search for a free time answers after somebody has pressed one in the week */ : { ...b, ...x })); setSecond(null); };
  // an empty place of the week: the time of the form that is open, or a new booking. A booking dragged there: the form to move it, with that time
  const at = (t: string) => { setMsg(null); setDate(t.slice(0, 10)); if (booking) return edit({ at: t, auto: undefined }); setAdding(true); setPlace(t); };
  const drop = (a: any, t: string) => { if (adding && booking?.move !== a.appointment_id) return setMsg({ text: "Another booking is open above. Finish or close it first.", cls: "warn" }); if (!adding) move(a); edit({ at: t, auto: undefined }); setDate(t.slice(0, 10)); };
  // free: the day is closed or the doctor away, so the first free time after it is looked for
  const move = (a: any, free = false, text?: { id: string; said: string }) => { setMsg(null); setAdding(true); const at = local(new Date(a.starts_at)).slice(0, 16); change({ p: a, at: free ? `${at.slice(0, 10)}T09:00` : at, ...(free && { auto: "looking" as const }), provider: own(a, true), reason: a.reason ?? "", move: a.appointment_id, text, kind: a.visit_type ?? undefined, sooner: a.sooner_since ? a.sooner_note ?? "" : undefined, was: a.sooner_since ? a.sooner_note ?? "" : null }); };
  async function checkIn(a: any, was?: boolean, here = false) {
    setSeen(null); setFar(null);
    const q = new URLSearchParams({ ...(was !== undefined && { seen: String(was) }), ...(where.mine && { desk: where.mine }), ...(here && { here: "true" }) }).toString();
    try {
      const r = await api(`/appointments/${a.appointment_id}/check-in${q && `?${q}`}`, { method: "POST" });
      const e = r.eligibility, to = r.joined ? `The visit was already ${r.encounter.status === "signed" || r.encounter.status === "billed" ? "seen and signed" : "open"}; this appointment now belongs to it.` : "Sent to the technician.";
      setMsg(!e ? { text: `${a.last_name} checked in, but the insurance could not be checked: it is on the task list. ${to}`, cls: "warn" }
        : e.active ? { text: `${a.last_name} checked in. ${a.second_payer ? `No copay now: ${a.second_payer} is asked for it first. ` : ""}${to}`, cls: "ok" }
        : { text: `${a.last_name} checked in, but insurance is NOT active: ${e.detail}. ${to} Collect payment details.`, cls: "warn" });
      load(); again();
    } catch (x: any) { if (x.detail?.booked_at) { setMsg(null); setFar({ a, text: x.detail.message, at: x.detail.desk_at, seen: was }); } else if (x.detail?.seen_by) { setMsg(null); setSeen({ a, by: x.detail.seen_by, here }); } else { if (x.detail?.doctor_left) move(a); setMsg({ text: errText(x), cls: "bad" }); load(); } }
  }
  async function take(a: any, method: string) {
    if (busy) return;
    setBusy(true); setMsg(null);
    try { await api(`/patients/${a.patient_id}/payments`, { body: { payment_id: taking!.id, amount: Number(a.copay_due), method, copay_of: a.encounter_id } }); setTook({ text: `Took ${money(a.copay_due)} from ${a.first_name} ${a.last_name}, ${method}.`, id: taking!.id }); setTaking(null); }
    catch (x) { setMsg({ text: `${a.last_name}: ${errText(x)}`, cls: "bad" }); }
    await load(); setBusy(false);
  }
  async function mark(a: any, status: string) {
    try { await api(`/appointments/${a.appointment_id}/status`, { body: { status } }); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    load(); again();
  }

  async function sooner(a: any, on: boolean) {
    try { await api(`/appointments/${a.appointment_id}/sooner`, { body: { sooner: on ? "" : null } }); setMsg({ text: on ? `${a.first_name} ${a.last_name} is asked when an earlier time opens with ${a.provider}.` : `${a.first_name} ${a.last_name} does not wait for an earlier time any more.`, cls: "ok" }); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    load();
  }

  // once the technician is done the code is hardly needed any more: then it stands in the row only when somebody asked for it
  const [codeFor, setCodeFor] = useState<string[]>([]);
  // the patient's own check-in on the clinic's tablet: the code to type there, and what they wrote differently from our record
  async function tabletCode(a: any) {
    setCodeFor((x) => [...x, a.encounter_id]);
    try { await api(`/encounters/${a.encounter_id}/tablet`, { method: "POST" }); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    await load();
  }
  async function takeOver(a: any, keep: boolean) {
    const t = a.tablet, who = `${a.first_name} ${a.last_name}`, kept = t.contact.filter((c: any) => c.key !== "insurance");
    try { const r = await api(`/tablet-checkins/${t.contact_id}/contact`, { body: { keep: keep ? kept.map((c: any) => c.key) : [], state: t.contact_state } }); setMsg({ text: r.changed.length ? `${who}: the new details are on file.` : `${who}: nothing was changed.`, cls: "ok" }); }
    catch (x) { setMsg({ text: `${who}: ${errText(x)}`, cls: "bad" }); }
    await load();
  }

  const shift = (d: number) => { const x = new Date(date + "T12:00:00"); x.setDate(x.getDate() + d); setDate(local(x).slice(0, 10)); };
  const dayName = !date ? "No day chosen" : new Date(date + "T12:00:00").toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
  // the clinic's doctors, and one who has left but still has patients that day
  const doctors = [...providers, ...rows.filter((a) => !providers.some((p) => p.user_id === a.provider_id)).map((a) => ({ user_id: a.provider_id, full_name: a.provider }))].filter((d, i, all) => all.findIndex((x) => x.user_id === d.user_id) === i);
  const shown = doctor ? rows.filter((a) => a.provider_id === doctor) : rows, several = doctors.length > 1;
  const shut = hours && date ? [clinicClosed(hours, date, "") || (!offices(hours) && hours.hours && closedDay(hours, date, "")), ...(hours.offices ?? []).map((o) => clinicClosed({ ...hours, office: o.office_id }, date, "")).filter((x, _, all) => offices(hours) && x !== clinicClosed(hours, date, "") && all.length), ...providers.filter((d) => !doctor || doctor === d.user_id).map((d) => doctorAway(hours, date, d.user_id))].filter(Boolean) : [];
  const mayTake = !DEMO && ["frontdesk", "admin"].includes(role() ?? "");
  const seenBy = (a: any) => a.status === "checked-in" && ["signed", "billed"].includes(a.visit_status);
  const left = (a: any) => { if (confirm(`Did ${a.first_name} ${a.last_name} leave without being seen? They go to the follow-ups to book. If anything was measured, the doctor still has the visit to finish or cancel.`)) mark(a, "left"); };
  const isToday = date === ymd(new Date()), first = shown.find((x) => x.status === "scheduled" && x.days_away === 0 && !(where.mine && x.office_id && x.office_id !== where.mine));
  const item = (a: any): Item => {
    const seen = seenBy(a), out = seen && (DEMO || a.checked_out), who = `${a.first_name} ${a.last_name}`, over = out || ["no-show", "cancelled", "left"].includes(a.status);
    const act: Act | undefined = a.status === "scheduled" && a.days_away === 0 ? { label: "Check in", aria: `Check in ${who}`, run: () => checkIn(a) } : a.status === "left" && a.days_away === 0 ? { label: "Still here", aria: `Still here: ${who}`, run: () => mark(a, "checked-in") }
      : seen && !DEMO && !out ? { label: "Check out", aria: `Check out and print the summary for ${who}`, run: () => go(`/summary?id=${a.encounter_id}`) }
      : mayTake && a.copay_due && a.status === "checked-in" && !seen ? { label: taking?.of === a.appointment_id ? "Close" : `Take ${money(a.copay_due)}`, aria: `Take the copay of ${who}, ${money(a.copay_due)}`, off: busy, open: taking?.of === a.appointment_id, run: () => { setTook(null); setTaking(taking?.of === a.appointment_id ? null : { of: a.appointment_id, id: crypto.randomUUID() }); } }
      : mayTake && !a.copay_due && a.copay_open && a.status === "checked-in" && !seen ? { label: `Copay ${money(a.copay_open)}`, aria: `Copay of ${who}, ${money(a.copay_open)}: the account is not at zero, look at it first`, run: () => go(`/patient?id=${a.patient_id}#account`) } : undefined;
    // someone who comes on another day is moved to today first, then checked in
    const menu: Act[] = a.status === "scheduled" ? [...(a.days_away >= 0 ? [{ label: "Move", off: busy, run: () => move(a) }] : []), ...(a.days_away <= 0 ? [{ label: "No-show", run: () => mark(a, "no-show") }] : []), ...(a.days_away > 0 ? [a.sooner_since ? { label: "Stop asking for an earlier time", aria: `Stop asking ${who} about an earlier time`, run: () => sooner(a, false) } : { label: "Wants to come sooner", aria: `${who} wants to come sooner`, run: () => sooner(a, true) }] : []), ...(desk ? [{ label: "Cost estimate", aria: `Cost estimate for ${who}`, run: () => go(`/estimate?id=${a.patient_id}&appt=${a.appointment_id}&kind=${a.visit_type ?? kindOf(a.reason)}`) }] : []), { label: "Cancel", run: () => mark(a, "cancelled") }]
      : a.status === "checked-in" && !seen && !a.note_started ? [{ label: "Left", run: () => left(a) }] : out && !DEMO ? [{ label: "Print summary", aria: `Print summary for ${who}`, run: () => go(`/summary?id=${a.encounter_id}`) }] : [];
    const t = a.status === "checked-in" && !seen ? a.tablet : null, told: any[] = a.tablet?.contact ?? [], mayTell = ["frontdesk", "admin", "technician"].includes(role() ?? "");
    if (mayTell && told.some((c) => c.key !== "insurance")) menu.unshift({ label: "Take over the new details", aria: `Take over the new details of ${who}`, run: () => takeOver(a, true) });
    if (mayTell && told.length) menu.push({ label: told.some((c) => c.key !== "insurance") ? "Keep the old details" : "Seen the new card", aria: `Change nothing for ${who}`, run: () => takeOver(a, false) });
    const quiet = t?.state === "waiting" && a.intake_done && !codeFor.includes(a.encounter_id);
    if (mayTell && quiet) menu.push({ label: "Tablet code", aria: `Tablet code for ${who}`, run: () => setCodeFor((x) => [...x, a.encounter_id]) });
    if (mayTell && t && !a.note_started && t.state !== "waiting") menu.push({ label: t.state === "none" ? "Ask on the tablet" : "New tablet code", aria: `Tablet code for ${who}`, run: () => tabletCode(a) });
    // beside "Check in" nobody needs to read "not here yet"
    const pill: [string, string?] | undefined = a.status === "scheduled" ? (a.days_away === 0 ? undefined : a.days_away > 0 ? (a.confirmed_at ? ["confirmed", "ok"] : [({ booked: "booked online", moved: "moved online" } as Record<string, string>)[a.by_patient] ?? "booked"]) : ["never checked in", "warn"]) : a.status !== "checked-in" ? [a.status, a.status === "cancelled" ? "" : "bad"]
      : seen ? [out ? "seen" : "ready to leave", "ok"] : a.note_started ? ["with the doctor", "info"] : a.intake_done ? ["ready for doctor", "info"] : ["with technician", "info"];
    return {
      key: `booking ${a.appointment_id}`, pid: a.patient_id, office: role() === "provider" && a.provider_id === claim("sub") ? null : a.office_id, p: a, testid: "booking", here: a.status === "checked-in" && !out && a.days_away === 0, group: over && desk ? "done" : "day", rank: 0, at: a.starts_at, time: clock(a.starts_at), next: desk && a === first, strong: seen && !out, act, menu,
      what: `${a.status === "scheduled" ? "booked" : pill?.[0]} ${clock(a.starts_at)}${isToday ? "" : `, ${dayName}`}`,
      line: <><span>{aboutOf(a)}</span>
        {several && <span className="sub2">{a.provider}</span>}{where.where(a.office_id) && <span className="sub2" data-testid="at-office">{where.where(a.office_id)}</span>}
        {a.status === "scheduled" && a.days_away > 0 && a.sooner_since && <span className="sub2">Wants to come sooner{a.sooner_note && `: “${a.sooner_note}”`}</span>}
        {desk && a.estimate_due && a.days_away >= 0 && <span className="sub2" data-testid="estimate-due">No insurance on file: they have a right to a <a href={link(`/estimate?id=${a.patient_id}&appt=${a.appointment_id}&kind=${a.visit_type ?? kindOf(a.reason)}`)}>cost estimate</a> before they come</span>}
        {a.insurance_active === false && <span className="bad sub3">Insurance not active: ask for a new card or self-pay before the doctor sees them.</span>}
        {a.insurance_active && !over && a.status === "checked-in" && a.second_payer && <span className="sub2">Insurance active, then {a.second_payer}</span>}
        {mayTell && t?.code && !quiet && <span className="sub2" data-testid="tablet">{t.state === "waiting" ? "Tablet code" : "Filling in on the tablet, code"} <b className="code8">{t.code.slice(0, 4)} {t.code.slice(4)}</b>{DEMO && <> <a href={link(`/tablet?code=${t.code}`)} target="_blank" rel="noreferrer" aria-label={`Open the tablet of ${who}`}>open the tablet</a></>}</span>}
        {t?.state === "done" && !t.seen && role() !== "frontdesk" && <span className="sub2">Answered on the tablet</span>}
        {mayTell && told.length > 0 && <span className="sub3 warn" data-testid="tablet-new">{told.map((c) => (c.new ? `New ${c.label.toLowerCase()}: ${c.new}${c.was ? ` (was ${c.was})` : ""}` : c.label)).join(". ")}</span>}
        {Number(a.balance) > 0 && <span className="sub2"><a className="warn" href={link(`/patient?id=${a.patient_id}`)}>Owes {usd(a.balance)}</a></span>}</>,
      pill,
      form: taking?.of === a.appointment_id && a.copay_due && <div className="row takes" data-testid="take">
        <span>{money(a.copay_due)} paid by</span><span className="tray" role="group" aria-label={`How did ${who} pay?`}>{["card", "cash", "check"].map((m) => <button key={m} type="button" disabled={busy} onClick={() => void take(a, m)}>{m[0].toUpperCase() + m.slice(1)}</button>)}</span>
        <a className="word" href={link(`/patient?id=${a.patient_id}#account`)}>Another amount</a></div>,
    };
  };
  const day1 = useRef<HTMLInputElement>(null);
  const tools = <div className="daynav"><button className="arrow back" onClick={() => shift(week ? -7 : -1)} aria-label={week ? "Previous week" : "Previous day"}><i className="tri" aria-hidden="true" /></button>
    {/* the day in words; the browser's own calendar opens on it */}
    <label className="daypick" onClick={() => { try { day1.current?.showPicker(); } catch { /* an older browser: it can be typed */ } }}><span aria-hidden="true">{week && date ? weekWords(date) : dayName}</span><input ref={day1} type="date" value={date} onChange={(e) => setDate(e.target.value)} aria-label="Day" /></label>
    <button className="arrow on" onClick={() => shift(week ? 7 : 1)} aria-label={week ? "Next week" : "Next day"}><i className="tri" aria-hidden="true" /></button>
    <span className="tray small" role="group" aria-label="Show">{[false, true].map((w) => <button key={String(w)} type="button" aria-pressed={week === w} onClick={() => see(w)}>{w ? "Week" : "Day"}</button>)}</span>
    {!isToday && <button className="word" onClick={() => setDate(ymd(new Date()))}>Today</button>}
    {(several || doctor) && <select className="bare" aria-label="Doctor" value={doctor} onChange={(e) => setDoctor(e.target.value)}><option value="">All doctors</option>
      {doctors.map((d) => <option key={d.user_id} value={d.user_id}>{d.full_name}</option>)}{doctor && !doctors.some((d) => d.user_id === doctor) && <option value={doctor}>Nobody that day</option>}</select>}</div>;
  const title = <span data-testid="day-title">{isToday ? "Today" : dayName}{got.day === date ? !shown.length && <span className="m"> · No appointments on this day{rows.length > 0 && " with this doctor"}</span> : on && !lost && <span className="m"> · Loading…</span>}
    {shown.length > 0 && shown.length < rows.length && <span className="m"> · {shown.length} of {rows.length}</span>}{shut.length > 0 && <b className="warn" data-testid="day-closed"> · {shut.join(" ")}</b>}</span>;
  return {
    to, openWeek: () => { if (localStorage.getItem(WEEK) === null) setWeek(true); },
    weekly: on && week && !!date && <WeekCalendar date={date} setDate={setDate} doctor={doctor} providers={providers} hours={hours} where={where} rev={got} placing={adding} onPlace={at} onMove={drop} onOpen={(a) => { setDate(local(new Date(a.starts_at)).slice(0, 10)); setTo((x) => ({ key: `booking ${a.appointment_id}`, n: (x?.n ?? 0) + 1, day: local(new Date(a.starts_at)).slice(0, 10) })); }}
      picked={booking?.at && booking.auto !== "looking" ? { at: booking.at, minutes: visitMinutes(lasting(hours ?? { hours: null, closures: [] }, booking.kind ?? kindOf(booking.reason, booking.p.fresh)), booking.provider), id: booking.move } : place ? { at: place, minutes: 20 } : null} />,
    items: on ? shown.map(item) : [], rows, isToday, got, load: () => load(), adding, move, view: `${date} ${doctor} ${got.day === date}`, busy: adding || busy || !!taking, ready: !on || got.day === date || !!lost, lost: on && !!lost, title, tools,
    add: <button disabled={busy} onClick={() => (adding ? close() : setAdding(true))}>{adding ? "Close" : "+ Book"}</button>,
    head: on && <>
      <Say m={msg} />{paper}
      {took && <div className="callout ok" role="status" data-testid="took">{took.text} <button type="button" className="word" onClick={() => void api(`/payments/${took.id}/receipt`).then((r) => print(<Receipt r={r} />)).catch((x) => setMsg({ text: errText(x), cls: "bad" }))}>Print receipt</button></div>}
      <TryAgain what="The appointments of this day could not be loaded." err={lost} again={() => load()} />
      <TryAgain what="The list of doctors did not load." err={noDoctors} again={loadDoctors} />
      <InSight of={seen}>{seen && <div className="callout" role="alert" style={{ marginBottom: 14 }}><b>{seen.by} has already seen {seen.a.first_name} {seen.a.last_name} today and signed the visit.</b>
        <div>Was that this appointment ({clock(seen.a.starts_at)}{seen.a.reason ? `, ${seen.a.reason}` : ""})?</div>
        <div className="row" style={{ marginTop: 10, gap: 8 }}><button className="mini" onClick={() => checkIn(seen.a, true, seen.here)}>Yes, already seen</button>
          <button className="mini" onClick={() => checkIn(seen.a, false, seen.here)}>No, here for another visit</button><button className="link" onClick={() => setSeen(null)}>Cancel</button></div></div>}</InSight>
      <InSight of={far}>{far && <div className="callout warn" role="alert" data-testid="other-office" style={{ marginBottom: 14 }}><b>{far.a.first_name} {far.a.last_name}: {far.text}</b>
        <div>Is a doctor at {far.at} going to see them today?</div>
        <div className="row" style={{ marginTop: 10, gap: 8 }}><button className="mini" onClick={() => checkIn(far.a, far.seen, true)}>Yes, they are seen at {far.at}</button>
          <button className="mini" onClick={() => { const a = far.a; setFar(null); move(a); }}>Move the booking</button><button className="link" onClick={() => setFar(null)}>Cancel</button></div></div>}</InSight>
      {adding && (
        <div className="card">
          {!booking && place && <p className="muted" style={{ marginTop: 0 }} data-testid="placed">{dayWords(place)}, {clock(place)}. Who is it for?</p>}
          {!booking ? <PatientPicker action="Book" onPick={(p) => start(p)} /> : (
            <fieldset disabled={busy} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
              <h2>{booking.move && "Move: "}{booking.p.last_name}, {booking.p.first_name} <LanguageChip p={booking.p} ask /></h2>{booking.text && <p className="muted sm">Wrote: “{booking.text.said}”</p>}
              <div className="grid">
                <BookingTime reason={booking.reason} fresh={booking.p.fresh} key={booking.p.patient_id + (booking.move ?? "")} slot={booking} set={edit} providers={providers} besides={booking.move} moved={booking.move ? booking.p : undefined} due={booking.move ? booking.p.due_on : undefined} limit={booking.move ? booking.p.late_after : undefined} roll={!booking.call?.today} autoFocus />
                <label>Reason<input value={booking.reason} disabled={!!booking.move} onChange={(e) => edit({ reason: e.target.value })} placeholder="e.g. glaucoma follow-up" /></label>
              </div>
              {second && <div className="callout" role="alert" style={{ marginTop: 14 }}><b>Already booked that day:</b>
                {second.map((s) => <div key={s.appointment_id}>{clock(s.starts_at)} with {s.provider}{s.reason ? `, ${s.reason}` : ""}</div>)}
                <button className="mini" style={{ marginTop: 10 }} disabled={busy} onClick={() => book(true)}>Book a second appointment</button></div>}
              {ask ? <p>Is something wrong with the eye? Then the doctors see it now. If not, it is only booked.</p> : <p />}<div className="row">{ask ? <><button className="primary" disabled={!canBook(booking)} onClick={() => book(false, true)}>Eye problem: put it first</button><button disabled={!canBook(booking)} onClick={() => book(false, false)}>Can wait (refill, booking, papers)</button></>
                : <button className="primary" onClick={() => book()} disabled={!canBook(booking)}>{booking.move ? "Move" : "Book"}</button>}<button onClick={() => (booking.move ? close() : change(null))}>{booking.move ? "Cancel" : "Back"}</button></div>
            </fieldset>
          )}
        </div>
      )}
    </> };
}
