"use client";
// Texts before a visit (backend/app/reminders.py). They have no page: who answered YES is "confirmed" on the booking, who answered NO is cancelled there and the time is offered to whoever
// waits. What a person has to read stands on the patient list in the patient's own words. Everything else (who got one, who cannot, who has not answered) is in the one line under the list (useDesk).
import { useEffect, useRef, useState } from "react";
import { api, errText, go, link } from "@/lib/api";
import { clock, minsSince, span } from "@/lib/time";
import { dayWords } from "@/components/BookingTime";
import { TryAgain } from "@/components/TryAgain";
import { nameOf, type Act, type Item, type Source, Say, Word } from "./Rows";

const LOOK = 60_000;
const when = (s: string) => `${dayWords(s)}, ${clock(s)}`;
export type Told = { today: number; call: number; on: boolean; trouble: string | null; used: boolean; body: React.ReactNode };

/** again: bookings were changed here, so the day is read again. move: opens the form to move a booking; what the patient wrote is over once it has moved. got: the day was read anew. */
export function useTexts(on: boolean, { again, move, busy }: { again: () => unknown; move: (a: any, free: boolean, text: { id: string; said: string }) => void; busy: boolean }): Source & { told: Told | null; load: () => Promise<unknown> } {
  const [got, setGot] = useState<any>(null), [lost, setLost] = useState(""), [saving, setSaving] = useState(false), [msg, setMsg] = useState<{ text: string; cls: string } | null>(null), turn = useRef(0);
  const load = (background = false) => { const n = ++turn.current; return api("/texts", { background }).then((r) => { if (n === turn.current) { setGot(r); setLost(""); } }).catch((x) => { if (n === turn.current && !background) setLost(errText(x)); }); };
  useEffect(() => {
    if (!on) return;
    void load(); const back = () => void load(true), t = setInterval(back, LOOK);
    addEventListener("focus", back); return () => { clearInterval(t); removeEventListener("focus", back); };
  }, [on]);
  const was = useRef(busy);
  useEffect(() => { if (on && was.current && !busy) void load(true); was.current = busy; }, [busy]);      // the form was closed: moving the visit may have dealt with the text
  const press = async (path: string, body: any, said: string) => {
    if (saving) return;
    setSaving(true); setMsg(null);
    try { await api(path, body === undefined ? { method: "POST" } : body); setMsg({ text: said, cls: "ok" }); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    await load(); setSaving(false); again();
  };
  const off = busy || saving, over = (t: any, how: string, said: string) => press(`/texts/${t.text_id}/over`, { body: { how, starts_at: t.starts_at } }, said);
  const items = ((got?.open ?? []) as any[]).map((t): Item => {
    const who = `${t.first_name} ${t.last_name}`, may = t.status === "scheduled" && t.ahead && !t.several, dealt: Act = { label: "Dealt with", aria: `The text of ${who} is dealt with`, off, run: () => over(t, "dealt", `${who}: done. The booking was not changed.`) };
    return { key: `text ${t.text_id}`, pid: t.patient_id, p: t, testid: "text-row", group: "away", rank: 0, at: t.at, time: span(minsSince(t.at)), what: `wrote: “${t.said}”`,
      line: <><span className="what">Wrote: “{t.said}”</span><span className="sub2">{t.starts_at && <>{t.status === "scheduled" && t.ahead ? "Booked" : ["cancelled", "scheduled"].includes(t.status) ? "Was booked" : "Visit"} {when(t.starts_at)}{t.several && ", and a second visit that day"} · </>}{t.phone ?? "no phone on file"}</span>
        {t.why && <span className="sub2">{t.why[0].toUpperCase() + t.why.slice(1)}</span>}{t.call_id && <span className="sub2">The doctors have these words, too.</span>}</>,
      act: may ? { label: "Move", aria: `Move the visit of ${who}`, off, run: () => move(t, false, { id: t.text_id, said: t.said }) } : t.read_as === "wrong" ? { label: "Correct the number", aria: `Correct the phone number of ${who}`, off, run: () => go(`/patient?id=${t.patient_id}`) } : dealt,
      menu: [...(may ? [{ label: "Comes as booked", aria: `${who} comes as booked`, off, run: () => over(t, "comes", `${who} comes ${when(t.starts_at)}.`) }, { label: "Cancel the visit", aria: `Cancel the visit of ${who}`, off, run: () => over(t, "cancel", `${who}: the visit of ${when(t.starts_at)} is cancelled. It is on the list to book again.`) }] : []),
        ...(t.call_id || got.demo ? [] : [{ label: "Ask the doctors", aria: `Show the doctors what ${who} wrote`, off, run: () => press(`/texts/${t.text_id}/doctors`, undefined, `The doctors see what ${who} wrote. Tell one yourself as well if nobody answers within a few minutes.`) }]), ...(may || t.read_as === "wrong" ? [dealt] : [])] };
  });
  const today = (got?.today ?? []) as any[], of = (k: string) => today.filter((x) => x.what === k), call = (got?.call ?? []) as any[], quiet = (got?.quiet ?? []) as any[], name = (x: any) => <a className="nmlink" href={link(`/patient?id=${x.patient_id}`)}>{nameOf(x)}</a>;
  const list = (rows: any[]) => <ul>{rows.map((x) => <li key={x.appointment_id}><span>{name(x)} <span className="muted">{when(x.starts_at)} · {x.phone ?? "no phone on file"}{x.why && ` · ${x.why}`}</span></span>
    <Word act={{ label: "Confirmed", aria: `${nameOf(x)} confirmed by phone`, off, run: () => press(`/appointments/${x.appointment_id}/confirm`, { body: { starts_at: x.starts_at } }, `${nameOf(x)} comes ${when(x.starts_at)}.`) }} /></li>)}</ul>;
  const names = (rows: any[]) => <p>{rows.map((x, i) => <span key={x.text_id}>{i > 0 && " · "}{name(x)} <span className="muted">{when(x.starts_at)}</span></span>)}</p>;
  const sent = of("sent").length, yes = of("confirmed"), no = of("cancelled");
  const body = got && <div data-testid="texts-done">
    {got.trouble && <p className="warn" role="status">{got.trouble}</p>}
    {call.length > 0 && <><h3>Please call: they cannot get a text</h3>{list(call)}</>}
    {quiet.length > 0 && <><h3>Come tomorrow and have not answered</h3>{list(quiet)}</>}
    {no.length > 0 && <><h3>Cancelled by text</h3>{names(no)}<p className="muted sm">They are on the list to book again, and the time is offered to whoever waits for an earlier one.</p></>}
    {yes.length > 0 && <><h3>Confirmed by text</h3>{names(yes)}</>}
    {(got.on || sent > 0) && <p className="muted sm">{sent === 1 ? "1 reminder" : `${sent} reminders`} sent today. Test only: no real message leaves this system.</p>}
  </div>;
  return { items, load: () => load(), busy: false, ready: !on || got !== null || !!lost, lost: !!lost, told: got && { today: today.length, call: call.length, on: got.on, trouble: got.trouble, used: got.on || today.length > 0, body },
    head: on && <><Say m={msg} /><TryAgain what="Could not check what patients wrote." err={lost} again={() => load()} /></> };
}
