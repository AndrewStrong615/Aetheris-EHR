"use client";
// The week of bookings, above the day's list on the patient list. It shows and it points, nothing more: a press on a day shows that day's list below, a press on a booking opens
// its row there (check in, move, cancel stand where they always stand), a press on an empty place opens the booking form with that time, or fills it into the form that is open.
// With a mouse a booking can also be dragged: the form to move it opens with the new time, and one press on "Move" does it. Kinds of visits are told apart by words and
// by their length, never by a colour: colours mean eyes and urgency here. On a phone it is one day wide.
import { useEffect, useMemo, useRef, useState } from "react";
import { api, errText } from "@/lib/api";
import { clinicClosed, closedDay, clock as say, doctorAway, GONE, holiday, several as offices, lengthOf, plusDays, USUAL, type Hours } from "@/lib/hours";
import { clock } from "@/lib/time";
import type { Where } from "@/lib/offices";
import { aboutOf } from "@/lib/visitTypes";
import { TryAgain } from "@/components/TryAgain";
import { ymd, type Doctor } from "@/components/BookingTime";

const PX = 1.2, STEP = 5;      // pixels for a minute; a place begins at every fifth minute
const mins = (t: string) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5)), hhmm = (m: number) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
const at = (d: Date) => d.getHours() * 60 + d.getMinutes();
/** Sunday to Saturday, as the calendar on the wall: on a Sunday evening the coming week is already in sight. */
export const sundayOf = (day: string) => plusDays(day, -new Date(`${day}T12:00:00Z`).getUTCDay());
/** "Jan 3 to 9", "Jan 31 to Feb 6". */
export const weekWords = (day: string) => { const a = sundayOf(day), b = plusDays(a, 6), w = (d: string, o: Intl.DateTimeFormatOptions) => new Date(`${d}T12:00:00`).toLocaleDateString([], o); return `${w(a, { month: "short", day: "numeric" })} to ${w(b, a.slice(0, 7) === b.slice(0, 7) ? { day: "numeric" } : { month: "short", day: "numeric" })}`; };

type Block = { a: any; from: number; to: number; lane: number; lanes: number };
/** Bookings that overlap stand beside each other. */
export function beside(rows: { a: any; from: number; to: number }[]): Block[] {
  const out: Block[] = []; let group: Block[] = [], end = -1;
  const close = () => { const n = Math.max(0, ...group.map((b) => b.lane + 1)); group.forEach((b) => { b.lanes = n; }); group = []; };
  for (const r of [...rows].sort((x, y) => x.from - y.from || y.to - x.to)) {
    if (r.from >= end) { close(); end = -1; }
    let lane = 0; while (group.some((b) => b.lane === lane && b.to > r.from)) lane++;
    const b = { ...r, lane, lanes: 1 }; group.push(b); out.push(b); end = Math.max(end, r.to);
  }
  close(); return out;
}

/** picked: the time in the open form, so that it is seen in the week. rev: changes whenever the day was read anew. placing: a form waits for a time. */
export function WeekCalendar({ date, setDate, doctor, providers, hours, rev, picked, onPlace, onOpen, onMove, placing, where }: { where: Where; date: string; setDate: (day: string) => void; doctor: string; providers: Doctor[]; hours: Hours | null; rev: unknown;
  picked?: { at: string; minutes: number; id?: string } | null; onPlace: (at: string) => void; onOpen: (a: any) => void; onMove: (a: any, at: string) => void; placing: boolean }) {
  const sunday = sundayOf(date), [got, setGot] = useState<{ week: string; rows: any[] }>({ week: "", rows: [] }), [lost, setLost] = useState(""), asked = useRef(0), box = useRef<HTMLDivElement>(null);
  const load = (background = false) => { const n = ++asked.current; return api<any[]>(`/appointments/week?day=${sunday}`, { background }).then((rows) => { if (n === asked.current) { setGot({ week: sunday, rows }); setLost(""); } }).catch((x) => { if (n === asked.current) setLost(errText(x)); }); };
  useEffect(() => { void load(true); }, [sunday, rev]);
  const [ghost, setGhost] = useState<{ day: string; m: number } | null>(null), [drag, setDrag] = useState<{ a: any; by: number } | null>(null), [now, setNow] = useState(() => new Date());
  useEffect(() => { const t = setInterval(() => setNow(new Date()), 60000); return () => clearInterval(t); }, []);
  const h: Hours = hours ?? { hours: null, closures: [] }, e = h.hours ?? USUAL, every = (got.week === sunday ? got.rows : []).filter((a) => !doctor || a.provider_id === doctor), rows = every.filter((a) => !where.mine || !a.office_id || a.office_id === where.mine), far = every.length - rows.length, today = ymd(now), several = providers.length > 1 && !doctor;
  const here = rows.map((a) => { const d = new Date(a.starts_at), from = at(d); return { a, day: ymd(d), from, to: Math.min(1440, from + lengthOf(h, a)) }; });
  const days = Array.from({ length: 7 }, (_, i) => plusDays(sunday, i)).filter((d, i) => i % 6 > 0 || !!e.days[i] || d === date || here.some((x) => x.day === d));
  const spans = e.days.filter((x) => !!x) as [string, string][], first = Math.floor(Math.min(...spans.map((x) => mins(x[0])), ...here.map((x) => x.from), picked && days.includes(picked.at.slice(0, 10)) ? mins(picked.at.slice(11)) : 1440) / 60) * 60, last = Math.ceil(Math.max(...spans.map((x) => mins(x[1])), ...here.map((x) => x.to)) / 60) * 60;
  const y = (m: number) => (m - first) * PX, byDay = useMemo(() => Object.fromEntries(days.map((d) => [d, beside(here.filter((x) => x.day === d && !GONE.includes(x.a.status)))])), [got, doctor, hours, date, sunday]), off = Object.fromEntries(days.map((d) => [d, here.filter((x) => x.day === d && GONE.includes(x.a.status)).length]));
  // a day on which several patients are here at the same time is wider
  const cols = `52px ${days.map((d) => `minmax(0, ${Math.min(2.6, 0.6 + 0.4 * Math.max(1, ...byDay[d].map((b) => b.lanes)))}fr)`).join(" ")}`;
  // the minute under the pointer
  const minute = (ev: { clientY: number; currentTarget: Element }, less = 0) => Math.max(first, Math.min(last - STEP, first + Math.round(((ev.clientY - ev.currentTarget.getBoundingClientRect().top) / PX - less) / STEP) * STEP));
  const past = (day: string, m: number) => day < today || (day === today && m < at(now) - 20), take = (day: string, m: number) => { if (!past(day, m)) onPlace(`${day}T${hhmm(m)}`); };
  const long = picked?.minutes ?? (doctor || providers.length === 1 ? h.hours?.minutes?.[doctor || providers[0].user_id] : undefined) ?? 20;
  return <section className="card week" aria-label={`Week ${weekWords(date)}`} data-testid="week" ref={box}>
    <TryAgain what="The bookings of this week could not be loaded." err={lost} again={() => load()} />
    <div className="wkhead" style={{ gridTemplateColumns: cols }}><span />
      {days.map((d) => { const shut = clinicClosed(h, d, "") ? h.closures.find((c) => !c.provider_id && !c.office_id && c.from_day <= d && d <= c.to_day)?.label || "Closed" : !offices(h) && h.hours && !e.days[new Date(`${d}T12:00Z`).getUTCDay()] ? "Closed" : providers.filter((p) => (!doctor || p.user_id === doctor) && doctorAway(h, d, p.user_id)).map((p) => `${p.full_name} away`).join(", ") || (h.offices ?? []).filter((o) => offices(h) && (!where.mine || o.office_id === where.mine) && clinicClosed({ ...h, office: o.office_id }, d, "")).map((o) => `${o.name} closed`).join(", ") || (holiday(h, d) && (h.holidays ?? []).find((x) => x.day === d)?.name) || "", n = byDay[d].length;
        return <button key={d} type="button" className={"wkday" + (d === today ? " now" : "")} aria-pressed={d === date} onClick={() => setDate(d)} aria-label={`${new Date(`${d}T12:00`).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}, ${n} booked${shut ? `, ${shut}` : ""}`}>
          <span>{new Date(`${d}T12:00`).toLocaleDateString([], { weekday: "short" })}</span><b>{Number(d.slice(8))}</b><em>{shut ? <i className="warn">{shut}</i> : got.week === sunday ? `${n || "nobody"} booked` : " "}</em></button>; })}</div>
    <div className="wkbody" style={{ gridTemplateColumns: cols, height: y(last) + 8 }}>
      <div className="wkaxis" aria-hidden="true">{Array.from({ length: (last - first) / 60 }, (_, i) => first + i * 60).map((m) => <span key={m} style={{ top: y(m) }}>{say(hhmm(m)).replace(":00", "")}</span>)}</div>
      {days.map((d) => { const span = e.days[new Date(`${d}T12:00Z`).getUTCDay()], shut = !!closedDay(h, d, doctor || (providers.length === 1 ? providers[0].user_id : "")) || !span, mark = ghost?.day === d && !past(d, ghost.m) ? ghost.m : null, sel = picked?.at.slice(0, 10) === d ? mins(picked.at.slice(11)) : null;
        return <div key={d} className={"wkcol" + (d === date ? " sel" : "") + (shut ? " shut" : "")} data-day={d}
          onPointerMove={(ev) => { if (ev.pointerType === "mouse" && !drag) setGhost((ev.target as Element).closest("button") ? null : { day: d, m: minute(ev) }); }} onPointerLeave={() => setGhost(null)}
          onClick={(ev) => { if (!(ev.target as Element).closest("button")) take(d, minute(ev)); }}
          onDragOver={(ev) => { if (!drag) return; const m = minute(ev, drag.by); if (!past(d, m)) { ev.preventDefault(); if (ghost?.day !== d || ghost.m !== m) setGhost({ day: d, m }); } }}
          onDrop={(ev) => { ev.preventDefault(); if (drag) onMove(drag.a, `${d}T${hhmm(minute(ev, drag.by))}`); setDrag(null); setGhost(null); }}>
          {!shut && span && <>{mins(span[0]) > first && <i className="no" style={{ top: 0, height: y(mins(span[0])) }} />}{mins(span[1]) < last && <i className="no" style={{ top: y(mins(span[1])), height: y(last) - y(mins(span[1])) }} />}
            {e.lunch && <i className="no" style={{ top: y(mins(e.lunch[0])), height: (mins(e.lunch[1]) - mins(e.lunch[0])) * PX }} />}</>}
          {Array.from({ length: (last - first) / 60 }, (_, i) => <i key={i} className="hr" style={{ top: i * 60 * PX }} />)}
          {d === today && at(now) > first && at(now) < last && <i className="nowline" style={{ top: y(at(now)) }} />}
          {mark !== null && <i className="ghost" style={{ top: y(mark), height: (drag ? lengthOf(h, drag.a) : long) * PX - 2 }}>{say(hhmm(mark))}</i>}
          {sel !== null && <i className="ghost picked" data-testid="picked" style={{ top: y(sel), height: picked!.minutes * PX - 2 }}>{say(hhmm(sel))}</i>}
          {byDay[d].map(({ a, from, to, lane, lanes }) => { const high = (to - from) * PX - 2, done = ["signed", "billed"].includes(a.visit_status), may = a.status === "scheduled" && !past(d, from);
            return <button key={a.appointment_id} type="button" className={"wkb" + (high < 30 ? " one" : "") + (done || (d < today && a.status !== "checked-in") ? " over" : "") + (a.status === "checked-in" && !done ? " in" : "") + (picked?.id === a.appointment_id ? " moving" : "")} data-testid="week-booking" data-id={a.appointment_id}
              style={{ top: y(from), height: high, left: `calc(${(lane / lanes) * 100}% + 3px)`, width: `calc(${100 / lanes}% - 6px)` }} draggable={may} title={`${clock(a.starts_at)} ${a.first_name} ${a.last_name}, ${aboutOf(a)}${several ? `, ${a.provider}` : ""}${where.where(a.office_id) && `, ${where.where(a.office_id)}`}`}
              onDragStart={(ev) => { ev.dataTransfer.effectAllowed = "move"; ev.dataTransfer.setData("text/plain", ""); setDrag({ a, by: (ev.clientY - ev.currentTarget.getBoundingClientRect().top) / PX }); }} onDragEnd={() => { setDrag(null); setGhost(null); }}
              onClick={() => onOpen(a)} aria-label={`${clock(a.starts_at)}, ${a.first_name} ${a.last_name}, ${aboutOf(a)}${several ? `, with ${a.provider}` : ""}${where.where(a.office_id) && `, at ${where.where(a.office_id)}`}${a.status === "checked-in" ? done ? ", seen" : ", here" : a.confirmed_at && a.status === "scheduled" ? ", confirmed" : ""}`}>
              <b>{a.last_name}</b>{a.confirmed_at && a.status === "scheduled" && <i className="yes" aria-hidden="true"> ✓</i>} <span>{aboutOf(a)}</span>{several && lanes === 1 && <span className="dr"> · {a.provider}</span>}{where.where(a.office_id) && <span className="dr"> · {where.where(a.office_id)}</span>}</button>; })}
          {off[d] > 0 && d === date && <span className="wkoff">{off[d]} cancelled or missed</span>}
        </div>; })}
    </div>
    <p className="muted sm wkfoot">{placing ? "Press an empty place to take that time." : "Press an empty place to book it, a booking to open it below."}{far > 0 && <b data-testid="week-far"> Only {where.name(where.mine)} is shown: {far} {far === 1 ? "booking is" : "bookings are"} at another office.</b>}</p>
  </section>;
}
