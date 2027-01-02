"use client";
// Operations in the patient list (GET /surgeries/open; lib/surgery.ts says who sees what): the front desk gives one its day; the surgeon writes the note, hears that no day was found, or that the lens is not chosen yet.
import { useEffect, useState } from "react";
import { api, claim, errText, go, role } from "@/lib/api";
import { dayName, left, type OpenSurgeries, type OpenSurgery } from "@/lib/surgery";
import { useLists } from "@/lib/useLists";
import { TryAgain } from "@/components/TryAgain";
import { nameOf, type Item, type Source, Say, Word } from "./Rows";

/** booked: the visits after the operation are on the front desk's list now */
export function useSurgery(on: boolean, booked: () => void): Source {
  const [d, setD] = useState<OpenSurgeries | null>(null), [lost, setLost] = useState(""), [form, setForm] = useState<{ id: string; day: string; place: string } | null>(null), [busy, setBusy] = useState(false), [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const load = () => api("/surgeries/open").then((x) => { setD(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => { if (on) void load(); }, []);
  const own = useLists("surgeries", (x: any) => { setD(x); setLost(""); });
  const save = async (s: OpenSurgery) => { setBusy(true); setMsg(null);
    try { await api(`/surgeries/${s.surgery_id}/change`, { body: { rev: s.rev, planned_on: form!.day, ...(form!.place.trim() ? { place: form!.place.trim() } : {}) } }); setForm(null); setMsg({ text: `${nameOf(s)}: ${s.called} on ${dayName(form!.day)}. The visits afterwards stand below, to be booked.`, cls: "ok" }); booked(); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    own(); await load(); setBusy(false); };
  const page = (s: OpenSurgery) => () => go(`/surgery?id=${s.patient_id}&op=${s.surgery_id}`);
  const items = (d?.rows ?? []).flatMap((s): Item[] => {
    const x = left(s, role(), claim("sub"), d!.today), open = form?.id === s.surgery_id; if (!x) return [];
    return [{ key: `surgery ${s.surgery_id}`, pid: s.patient_id, p: s, testid: "surgery-row", group: x.what === "today" ? "day" : "away", rank: x.hot ? 0 : 1, at: s.wanted_by ?? s.planned_on ?? s.ordered_on, what: x.text[0].toLowerCase() + x.text.slice(1), hot: x.hot,
      line: <><span className={"what" + (x.hot ? " warn" : "")}>{x.text}</span><span className="sub2">{x.sub}</span></>,
      act: x.what === "book" ? { label: open ? "Close" : "Give it a day", aria: `Give the operation of ${nameOf(s)} a day`, open, off: busy, run: () => setForm(open ? null : { id: s.surgery_id, day: "", place: "" }) }
        : x.what === "lens" ? { label: "Plan the lens", aria: `Plan the lens of ${nameOf(s)}`, run: () => go(`/lens?id=${s.patient_id}`) }
        : { label: x.what === "noday" ? "Open" : "Write the note", aria: `${x.what === "noday" ? "Open the operation" : "Write the operative note"} of ${nameOf(s)}`, run: page(s) },
      menu: ["noday", "note", "today"].includes(x.what) ? [{ label: "All planned operations", run: () => go("/surgery") }] : [{ label: "Open the operation", run: page(s) }],
      form: open && <form className="opday" data-testid="surgery-day-form" onSubmit={(e) => { e.preventDefault(); void save(s); }}><label>Day of the operation<input type="date" value={form.day} min={d!.today} autoFocus onChange={(e) => setForm({ ...form, day: e.target.value })} disabled={busy} /></label>
        <label>Where<input list="op-places" value={form.place} maxLength={120} onChange={(e) => setForm({ ...form, place: e.target.value })} disabled={busy} /></label><datalist id="op-places">{[...new Set(d!.rows.map((r) => r.place).filter(Boolean))].map((p) => <option key={p} value={p!} />)}</datalist>
        <Word act={{ label: busy ? "Saving..." : "Save the day", off: busy || !form.day, run: () => save(s) }} /></form> }];
  });
  return { items, busy: !!form, ready: !on || d !== null || !!lost, lost: !!lost, head: on && <><Say m={msg} /><TryAgain what="Could not check the planned operations." err={lost} again={load} /></> };
}
