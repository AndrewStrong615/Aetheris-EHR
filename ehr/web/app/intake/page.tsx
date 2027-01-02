"use client";
// Technician intake in the order of the workup, one slip with a line for each step (components/list/DESIGN.md): reason, allergies and medicines, vision and pressure with the last ones beside
// them, then what is often normal or not done, folded. What is still empty and the one button stand at the bottom, always in sight.
// A value that differs from one already on file is not overwritten silently: both are shown.
import { useEffect, useRef, useState } from "react";
import { api, errText, go, link, qs, role } from "@/lib/api";
import { useChartChanged, usePatientHere } from "@/lib/assistant/here";
import { askBeforeLeaving } from "@/lib/keys";
import { Loading, day, EYE, Msg, Shell } from "@/components/Shell";
import { CancelledView, CLOSED } from "@/components/CancelVisit";
import { ChartLists, saidNone } from "@/components/ChartLists";
import { History } from "@/components/checkin/History";
import { Consents } from "@/components/consent/Consents";
import { OtherChart } from "@/components/JoinCharts";
import { ImagingPanel } from "@/components/Imaging";
import { LanguageChip } from "@/components/Language";
import { FromMachine, MachineNumbers, numbers, type Machine } from "@/components/MachineNumbers";
import { DrugOut } from "@/components/Stock";
import { MissingTests } from "@/components/MissingTests";
import { NotApproved } from "@/components/Approvals";
import { SpecialBoxes } from "@/components/encounter/SpecialBoxes";
import { NextTime } from "@/components/encounter/NextTime";
import { measured, say, whenFree } from "@/lib/urgent";
import { Told } from "@/components/UrgentLine";
import { TryAgain } from "@/components/TryAgain";
import { dateWords } from "@/lib/time";

const FIELDS: [string, string, string][] = [
  ["va_sc", "VA uncorrected", "20/25-2, CF"], ["va_cc", "VA corrected", "20/20-1 ..."],
  ["iop", "IOP (mmHg)", "e.g. 16"], ["pupils", "Pupils", "e.g. PERRL, no APD"],
  ["visual_fields", "Fields (confrontation)", "e.g. full"],
  ["refraction", "Glasses (refraction)", "-2.25 -0.50 x 090 add +2.00 20/20"],
];
const KEYS = FIELDS.flatMap(([k]) => [`${k}_od`, `${k}_os`]);
const MEASURED = KEYS.filter((k) => k.startsWith("va_") || k.startsWith("iop"));
// as typed: the server reads the number or refuses it by name (Number("16 ta") became null here and erased the pressure)
const asTyped = (k: string, val: string) => (k.startsWith("iop") ? val.replace(/mm\s*hg/i, "") : val).trim() || null;
const about = (field: string, k: string) => field.slice(0, 2) === k.slice(0, 2) && field.slice(-2) === k.slice(-2);   // the same measurement of the same eye
// what "All three normal" writes, word for word as its line says it
const NORMAL: Record<string, string> = { pupils_od: "round and reactive, no APD", pupils_os: "round and reactive, no APD", visual_fields_od: "full", visual_fields_os: "full", eom: "full OU" }, THREE = Object.keys(NORMAL);
const both = (od = "", os = "") => (od.trim() === os.trim() ? od.trim() && `${od.trim()}, both eyes` : [od.trim() && `right ${od.trim()}`, os.trim() && `left ${os.trim()}`].filter(Boolean).join("; "));
const UNKNOWN = "\0";   // never equal to what a box holds
const EXTRA = ["eom", "chief_complaint", "dilation_time", "special_tests"];
const clock = (s: string) => new Date(s.replace(" ", "T")).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
const shown = (k: string, x: string) => (x && k === "dilation_time" ? clock(x) : x);
const labelOf = (k: string) => { if (k === "chief_complaint") return "Reason for visit"; if (k === "dilation_time") return "Dilating drops"; if (k === "special_tests") return "Special measurements"; const f = FIELDS.find(([n]) => k.startsWith(n)); return f ? `${f[1]} ${k.slice(-2).toUpperCase()}` : k.toUpperCase(); };

export default function Intake() {
  const [id, setId] = useState("");
  const [enc, setEnc] = useState<any>(null), [top, setTop] = useState<HTMLElement | null>(null);
  const [v, setV] = useState<Record<string, string>>({});
  const [conflicts, setConflicts] = useState<Record<string, { on_file: string; new: string }> | null>(null);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const [lost, setLost] = useState("");   // why it could not be loaded
  useEffect(() => setId(qs("id")), []);
  // What the boxes held when they last matched the server. A box that differs from it holds something typed and not saved yet:
  // a reload (after a save, or after an allergy was added below) never touches it.
  const saved = useRef<Record<string, string>>({});
  const [gone, setGone] = useState("");   // typed here, but the visit was closed before it was saved
  const [turn, setTurn] = useState(0);   // the visit was read again, or a scan was added: the tests on file may have changed
  const sent = useRef(0);   // only the newest answer counts: an older one arriving late would blank what was just saved
  const vNow = useRef(v); vNow.current = v;
  const reasonSeen = useRef("");   // the reason on file as this box last showed it; one set by someone else since was never seen
  const askNow = useRef(() => {});
  const load = (n = ++sent.current) => api(`/encounters/${id}`).then((e) => {
    if (n !== sent.current) return;
    setLost(""); setTurn((k) => k + 1);
    const was = saved.current;
    const now = Object.fromEntries([...KEYS, ...EXTRA].map((k) => [k, (k === "chief_complaint" ? e : e.findings)?.[k]?.toString() ?? ""]));
    saved.current = Object.fromEntries(Object.entries(now).map(([k, x]) => [k, was[k] === UNKNOWN ? UNKNOWN : x]));   // only a save settles those
    if ((vNow.current.chief_complaint ?? "") === (was.chief_complaint ?? "")) reasonSeen.current = now.chief_complaint;   // the box takes it below
    const nums = measured(e.urgent); setEnc(e); setFiled(say({ reasons: nums }));
    if (MEASURED.every((k) => (vNow.current[k] ?? "") === (was[k] ?? ""))) heard(nums);   // nothing typed and unsaved: what is on file
    else { askedFor.current = ""; setTimeout(() => askNow.current(), 0); }   // some boxes are typed, others may have changed on file: judged together
    if (CLOSED.includes(e.status)) {   // nothing can be saved any more: the boxes show what is on file, and what was typed is named, never shown as if recorded
      const left = Object.entries(vNow.current).filter(([k, x]) => x.trim() && x !== now[k] && x !== (was[k] ?? "")).map(([k, x]) => `${labelOf(k)}: ${shown(k, x)}`);
      if (left.length) setGone(left.join(" · "));
      for (const k in now) saved.current[k] = now[k];
      return setV(now);
    }
    setV((cur) => Object.fromEntries(Object.entries(now).map(([k, x]) => [k, (cur[k] ?? "") === (was[k] ?? "") ? x : cur[k]])));
  }).catch((x) => { if (n === sent.current) setLost(errText(x)); });
  useEffect(() => void (id && load()), [id]);
  usePatientHere(enc); useChartChanged(enc?.patient_id, () => load());
  useEffect(() => { if (enc && location.hash === "#images") document.getElementById("images")?.scrollIntoView(); }, [!!enc]);   // "Add scans" on the visit

  // Urgent measurements (the server decides, app/urgent.py), told while the patient still sits here: asked when a box is left, before anything is saved.
  const [hot, setHot] = useState<{ reasons: any[]; at: number }>({ reasons: [], at: 0 });
  const asked = useRef(0), askedFor = useRef("{}");
  const [filed, setFiled] = useState("");   // the urgent reasons of what is on file, as the server last said them
  const heard = (reasons: any[] = []) => setHot((h) => (say(h) === say({ reasons }) ? h : { reasons, at: Date.now() }));
  const ask = () => {
    const body = Object.fromEntries(MEASURED.filter((k) => (vNow.current[k] ?? "").trim() !== (saved.current[k] ?? "")).map((k) => [k, asTyped(k, vNow.current[k] ?? "")]));
    if (JSON.stringify(body) === askedFor.current) return;   // a box was only passed through
    askedFor.current = JSON.stringify(body);
    const n = ++asked.current, then = { ...vNow.current };   // a late answer still counts for every number that was not typed over meanwhile
    const current = (r: any) => !MEASURED.some((k) => about(r.field, k) && (vNow.current[k] ?? "") !== (then[k] ?? ""));
    api(`/encounters/${id}/urgent-check`, { body }).then((r) => whenFree(() => { if (n === asked.current) heard(r.urgent.filter(current)); })).catch(() => { askedFor.current = ""; });   // no answer: saving says it
  };
  askNow.current = ask;
  const [busy, setBusy] = useState(false);
  const [card, setCard] = useState("");   // the pressure machine's file is being read ("reading") or waits for an answer ("card")
  const cardNow = useRef(card); cardNow.current = card;   // as it is when the save has come back
  const [uploading, setUploading] = useState(false);   // the "Add images" form is open
  const turned = useRef<Record<string, number>>({});   // when such a button was pressed last
  const [wide, setWide] = useState<string[]>([]), flip = (k: string) => setWide((w) => (w.includes(k) ? w.filter((x) => x !== k) : [...w, k]));   // the steps whose boxes stand open
  const [adding, setAdding] = useState(false);   // an allergy, medication or problem typed below and not saved yet
  const unsaved = adding || Object.entries(v).some(([k, x]) => x.trim() !== (saved.current[k] ?? ""));
  useEffect(() => {   // leaving (J / K, a link, closing the tab) with something typed and not saved asks first
    return askBeforeLeaving(() => unsaved ? "What you typed is not saved yet. Leave and lose it?" : uploading ? "The form for new images is still open. Leave without adding them?" : card ? "The numbers from the machine's file are not used yet. Leave without them?" : "");
  }, [unsaved, uploading, card]);

  // No answer from the server: the values may be on file or not, so those boxes count as unsaved until a save says so.
  const unsure = (x: any, keys: object) => { if (!(x?.status < 500)) for (const k in keys) saved.current[k] = UNKNOWN; };

  // box -> the pressure machine's file its number came from, and what the box held before: not saved yet, saved together with the number as its source. Each
  // box has its own: some machines write one file per eye, and the second one must not take the first eye's number away.
  const mach = useRef<Record<string, { m: Machine; n: string; was: string }>>({});
  const fill = (m: Machine) => {
    for (const [k, n] of Object.entries(numbers(m))) { const old = mach.current[k], has = vNow.current[k] ?? ""; mach.current[k] = { m, n, was: old && has.trim() === old.n ? old.was : has }; type(k, n); }
    setTimeout(() => askNow.current(), 0);   // is the pressure urgent?
  };
  const withFile = (body: Record<string, any>) => { const from = Object.entries(mach.current).filter(([k, x]) => body[k] === x.n), files = [...new Set(from.map(([, x]) => x.m))];
    return files.length ? { ...body, machine: files.map((m) => ({ token: m.token, checked: !!m.checked, eyes: from.filter(([, x]) => x.m === m).map(([k]) => k.slice(-2).toUpperCase()) })) } : body; };
  // a file's number that stands in its box and is not saved (one that was typed over, or put back to what it was, is none)
  const waiting = () => Object.entries(mach.current).some(([k, x]) => (vNow.current[k] ?? "").trim() === x.n);
  // the server does not take this file (used at another visit, chosen hours ago): its numbers leave the boxes, or the next Save would store them as typed by hand
  const fileRefused = (x: any, at: Record<string, string>) => { if (x?.status === 409 && typeof x.detail === "string") { const all = mach.current; mach.current = {}; for (const [k, f] of Object.entries(all)) if ((at[k] ?? "").trim() === f.n) type(k, f.was); } };

  const onFile = useRef<any[] | null>(null);   // urgent reasons in the answer to the last save
  async function save(v0 = v): Promise<boolean> {
    const body: Record<string, string | null> = {};
    setMsg(null); setConflicts(null);
    const file = { ...mach.current };
    for (const [k, val] of Object.entries(v0)) {
      if (val.trim() === (saved.current[k] ?? "")) continue;   // send only what changed
      body[k] = asTyped(k, val);
    }
    // a number the file confirms is sent even when it stands on file already: it gets its source
    for (const [k, { n }] of Object.entries(file)) if ((v0[k] ?? "").trim() === n) body[k] = n;
    if (!Object.keys(body).length) return true;
    try {
      // the reason is edited knowing the old one, which stood in the box: asked only if someone else changed it meanwhile
      const was = reasonSeen.current;
      const r = await api(`/encounters/${id}/findings`, { method: "PUT", body: withFile("chief_complaint" in body && was ? { ...body, replaces: { chief_complaint: was } } : body) });
      for (const k in file) if (mach.current[k] === file[k] && body[k] === file[k].n) delete mach.current[k];   // not one that was filled in while this was on its way
      for (const k in body) saved.current[k] = v0[k];   // these boxes are saved; one typed into meanwhile is not
      if (r?.urgent) { asked.current++; heard(r.urgent); setFiled(say({ reasons: r.urgent })); askedFor.current = "{}"; onFile.current = r.urgent; }
      setMsg({ text: "Saved", cls: "ok" }); await load();
      return true;
    } catch (x: any) {
      unsure(x, body); fileRefused(x, v0);
      if (x?.status === 409 && typeof x.detail === "string") void load();   // signed or cancelled meanwhile: what was typed is named there
      if (x.detail?.conflicts) setConflicts(x.detail.conflicts);
      else if (Array.isArray(x.detail)) { const at = x.detail.map((d: any) => String(d.loc?.[1])); setWide((w) => [...new Set([...w, ...(at.some((k: string) => k.startsWith("refraction")) ? ["glasses"] : []), ...(at.some((k: string) => THREE.includes(k)) ? ["three"] : [])])]);   // the box that was refused must be in sight
        setMsg({ cls: "bad", text: "Not saved yet. " + x.detail.map((d: any) =>
        `${labelOf(d.loc?.[1] ?? "")} "${d.input}": ${String(d.msg).replace(/^Value error, /, "")}`).join(" · ") }); }
      else setMsg({ text: errText(x), cls: "bad" });
      return false;
    }
  }
  // The answer to a conflict covers exactly the values shown, never what was typed since; the rest is then saved as usual.
  async function answer(replace: boolean) {
    const c = conflicts!, next = { ...v };
    if (replace) {
      try { await api(`/encounters/${id}/findings`, { method: "PUT", body: withFile({ ...Object.fromEntries(Object.entries(c).map(([k, x]) => [k, x.new || null])),
        replaces: Object.fromEntries(Object.entries(c).map(([k, x]) => [k, x.on_file])) }) }); }
      catch (x: any) { unsure(x, c); fileRefused(x, v);
        return x.detail?.conflicts ? setConflicts(x.detail.conflicts)   // changed again meanwhile: ask again
          : setMsg({ text: errText(x), cls: "bad" }); }
    } else for (const k in c) { next[k] = c[k].on_file; saved.current[k] = UNKNOWN; }   // sent back: if it changed meanwhile, that is asked
    setV((cur) => ({ ...cur, ...Object.fromEntries(Object.keys(c).map((k) => [k, next[k]])) }));   // only these: a file may have filled another box meanwhile
    if (await save(next)) setMsg({ text: "Saved", cls: "ok" });
  }
  async function done() {
    try { await api(`/encounters/${id}/intake-done`, { method: "POST" }); go("/patients"); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
  }

  const again = <TryAgain what={enc ? "What others have entered may be missing here." : "The visit could not be loaded."} err={lost} again={() => load()} />;
  if (!enc) return <Shell>{!lost && <Loading />}{again}</Shell>;
  const locked = CLOSED.includes(enc.status);
  const orders = (enc.context.open_tasks ?? []).filter((t: any) => t.kind === "order");
  const ini = `${enc.first_name?.[0] ?? ""}${enc.last_name?.[0] ?? ""}`;
  const age = enc.dob ? Math.floor((Date.now() - new Date(enc.dob).getTime()) / 3.15576e10) : null;
  const lock = async (f: () => Promise<unknown>) => { setBusy(true); try { await f(); } finally { setBusy(false); } };   // nothing can be typed while saving
  const send = async () => {
    const known = Date.now() - hot.at > 1500 ? hot.reasons.map((r) => r.text) : [];   // what stood here long enough to be read
    onFile.current = null;
    if (await save()) {
      const news = (onFile.current ?? hot.reasons).filter((r: any) => !known.includes(r.text));
      if (news.length) return setMsg({ text: `Saved, not sent yet. Urgent: ${say({ reasons: news })}. Not sure? Measure again. If it is right, tell the doctor now and press "Save and send to doctor" again.`, cls: "bad" });
      if (cardNow.current) setMsg({ text: cardNow.current === "reading" ? "Not sent yet: the machine's file is still being read." : "Not sent yet: say below whether the numbers from the machine's file are used.", cls: "bad" });
      else if (waiting()) setMsg({ text: "Not sent yet: the numbers from the machine's file have just come. Look at them and press again.", cls: "bad" });
      else if (adding) setMsg({ text: "Not sent yet: something typed under allergies, medications or problems is not saved. Save or cancel it first.", cls: "bad" });
      else if (uploading) setMsg({ text: "Not sent yet: images below are not uploaded. Upload them or cancel the upload first.", cls: "bad" });
      else await done();
    }
  };
  const type = (k: string, x: string) => {
    setV((cur) => ({ ...cur, [k]: x }));
    setMsg((m) => (m?.cls === "ok" ? null : m));   // "Saved" is no longer true of the whole page
    if (MEASURED.includes(k)) {   // what was said about the old number goes at once; leaving the box asks again
      askedFor.current = "";
      setMsg((m) => (m?.text.startsWith("Saved, not sent yet") ? null : m));
      setHot((h) => (h.reasons.some((r) => about(r.field, k)) ? { ...h, reasons: h.reasons.filter((r) => !about(r.field, k)) } : h));
    }
    if (conflicts?.[k]) setConflicts(null);   // the question was about the value before: the next save asks again
  };
  const ctx = enc.context, val = (k: string) => (v[k] ?? "").trim();
  // the newest signed visit that measured this very thing (never the other kind of vision); none when the chart may hold two people
  const before = (k: string) => { const t = !(ctx.mixed_up ?? []).length && (ctx.trend ?? []).find((x: any) => x[k] != null && x[k] !== ""); return t && <span className="src was">Last {t[k]} · {dateWords(String(t.date_of_service).slice(0, 10))}{t.amended ? ", note corrected later" : ""}</span>; };
  const input = (k: string, label: string, ph: string, more: object = {}) => <input value={v[k] ?? ""} placeholder={ph} disabled={locked} aria-label={label} onChange={(ev) => type(k, ev.target.value)} {...more} />;
  const field = (k: string) => FIELDS.find(([n]) => n === k)!, EYES = ["od", "os"] as const;
  // one card per eye with what is measured at every visit, so the technician fills OD then OS without crossing
  const eyeBox = (e: "od" | "os") => (
    <div className={"box eyebox " + e + "box"}><h3><span className={e}>{e.toUpperCase()}</span> {e === "od" ? "Right eye" : "Left eye"}</h3>
      <div className="grid3s">
        {(["va_sc", "va_cc", "iop"] as const).map((k) => { const [, label, ph] = field(k); return (
          <label key={k} className="fld">{{ va_sc: "Vision uncorrected", va_cc: "Vision corrected", iop: "Pressure" }[k]}
            <span className="inw">{input(`${k}_${e}`, `${label} ${e.toUpperCase()}`, ph, { inputMode: k === "iop" ? "numeric" : "text", onBlur: ask })}{k === "iop" && <span className="u">mmHg</span>}</span>
            {before(`${k}_${e}`)}
            {k === "iop" && <FromMachine m={mach.current[`iop_${e}`]?.m ?? null} k={`iop_${e}`} v={v[`iop_${e}`] ?? ""} f={enc.findings} />}</label>); })}
      </div></div>);
  // the boxes of one test, right eye and left eye side by side
  const pair = (k: string) => { const [, label, ph] = field(k); return EYES.map((e) => <label key={k + e} className="fld"><span className={"eye " + e}>{e.toUpperCase()}</span> {label.replace(" (confrontation)", " by confrontation").replace(" (refraction)", "")}{input(`${k}_${e}`, `${label} ${e.toUpperCase()}`, ph)}
    {k === "refraction" && !(ctx.mixed_up ?? []).length && ctx.last_refraction?.[e] && <span className="src was">Last time: {ctx.last_refraction[e]} · {day(ctx.last_refraction.on)}{ctx.last_refraction.corrected ? `, ${ctx.last_refraction.corrected}` : ""}{ctx.last_refraction.amended ? ", note amended later" : ""}</span>}</label>); };
  const word = (label: string, aria: string, run: () => void, more: object = {}) => !locked && <button type="button" className="word" aria-label={aria} onClick={run} {...more}>{label}</button>;
  const fold = (k: string, of: string, any: boolean) => word(wide.includes(k) ? "Close" : any ? "Change" : "Write", `${wide.includes(k) ? "Close" : any ? "Change" : "Write"}: ${of}`, () => flip(k), { "aria-expanded": wide.includes(k) });
  // One press writes it and the same button then takes it back: the second half of a double click must not (drops would stand as "not given" in dilated eyes).
  const once = (of: string, run: () => void) => () => { if (Date.now() - (turned.current[of] ?? 0) < 700) return; turned.current[of] = Date.now(); run(); };
  const three = THREE.some(val), pressed = three && THREE.every((k) => val(k) === NORMAL[k] && !(saved.current[k] ?? "")), glasses = both(v.refraction_od, v.refraction_os);
  // what is still empty, said quietly beside the button; it holds nothing back
  const missing = (name: string, keys: string[]) => { const no = EYES.filter((e) => !keys.some((k) => val(`${k}_${e}`))); return no.length === 2 ? name : no.length ? `${name} ${no[0] === "od" ? "right" : "left"} eye` : ""; };
  // asked today, not once: a list that nobody has changed since last year still "holds"
  const went = (list: "allergies" | "medications") => ctx.asked?.[list]?.today && (ctx[list].length ? ctx.asked[list].holds : saidNone(ctx, list));
  const empty = [missing("vision", ["va_sc", "va_cc"]), missing("pressure", ["iop"]), !went("allergies") && "allergies", !went("medications") && "medications"].filter(Boolean);
  const onFileNow = filed === say(hot);
  const words = (enc.urgent?.reasons ?? []).filter((r: any) => !measured(enc.urgent).includes(r));   // what they came with
  // said before the drops, never refused; after them the pressure can no longer be taken first
  const noDrops = [...hot.reasons.filter((r) => r.field.startsWith("iop")).map((r) => r.text), ...(enc.context.before_drops ?? [])];
  const noIop = !v.dilation_time && !(v.iop_od ?? "").trim() && !(v.iop_os ?? "").trim();
  return (
    <Shell crumb={<><span>Intake</span><span aria-hidden="true">›</span><b>{enc.last_name}, {enc.first_name}</b></>}
      right={enc.intake_done_at ? <span className="chipl"><i />intake complete</span> : undefined}>
      <div className="ph"><div className="who2p"><span className="pav" aria-hidden="true">{ini}</span>
        <div><h1 className="nm">{enc.last_name}, {enc.first_name}</h1>
          <div className="meta">{age != null && `${age} y · `}DOB {enc.dob} <a href={link(`/patient?id=${enc.patient_id}`)}><LanguageChip p={enc} ask /></a></div></div></div>
        </div>
      {enc.status === "cancelled" && <CancelledView enc={enc} />}
      <div className="heads">
      {again}
      {gone && <div className="callout r" role="alert" data-testid="not-filed"><b>This visit was closed before these were saved. They are not on file, tell the doctor:</b><div>{gone}</div></div>}
      {/* "dilate him", "pressure before drops": the doctor's words from last time are often the technician's work */}
      {(enc.context.next_time ?? []).length > 0 && <div className="ws askchart"><NextTime rows={enc.context.next_time} visit={id} today={enc.date_of_service} provider={false} off={locked} reload={load}
        change={(rows) => { setEnc((old: any) => old && { ...old, context: { ...old.context, next_time: rows } }); void load(); }} /></div>}
      {orders.length > 0 && (
        <div className="callout" style={{ marginBottom: 14 }}><b>Orders still open from earlier visits. Check them while the patient is here.</b>
          {orders.map((t: any) => <div key={t.task_id}>{t.title} {EYE(t.eye)} <span className="src">ordered {day(t.created_at)}{t.due_on ? ` · look again ${t.due_on}` : ""}{t.detail ? ` · ${t.detail}` : ""}</span></div>)}
          <a className="word" href={link("/patients")}>Mark it done on the patient list</a>
        </div>)}
      {!locked && <NotApproved rows={enc.context.approvals} />}
      {!locked && <MissingTests id={id} turn={turn} drops={!!v.dilation_time} />}
      {!locked && words.length > 0 && <div className="urgline" data-testid="urgent-words"><b>Urgent: {say({ reasons: words })}</b><span>{enc.urgent.noted_by ? `${enc.urgent.noted_by} has seen this.` : "On top of the doctor's list until they begin."}</span></div>}
      {!locked && <Told e={enc} />}
      <OtherChart pid={enc.patient_id} rows={ctx.other_charts} mixed={ctx.mixed_up} />
      </div>
      <fieldset disabled={busy} className="slip card">
      <div ref={setTop} className="hx" />
      <div className="part"><label className="fld">Reason for visit
        {input("chief_complaint", "Reason for visit", "Ask the patient: what brings you in today?", { maxLength: 1000 })}</label></div>
      <ChartLists calm pid={enc.patient_id} lists={ctx} onChange={() => load()} onTyping={setAdding} />
      <History calm top={top} pid={enc.patient_id} visit={locked ? undefined : id} read={locked} turn={turn} onChange={() => load()} />
      {!locked && <Consents pid={enc.patient_id} visit={id} where="slip" turn={turn} />}
      <div className="part"><div className="grid2c">{eyeBox("od")}{eyeBox("os")}</div>
        {!locked && role() !== "admin" && <MachineNumbers id={id} name={`${enc.first_name} ${enc.last_name}`} v={v} fill={fill} off={busy} onCard={setCard} />}</div>
      <div className="part" data-testid="three"><div className="line"><div className="what"><h3>Pupils, fields, motility</h3>
          {!wide.includes("three") && (three ? <>{[["Pupils", both(v.pupils_od, v.pupils_os)], ["Fields", both(v.visual_fields_od, v.visual_fields_os)], ["Motility", val("eom")]].map(([k, x]) => <div key={k}>{k}: {x || <span className="muted">not written</span>}</div>)}</>
            : <span className="muted">{locked ? "Not written" : <>Not written yet. “All three normal” writes: pupils round and reactive, no APD; fields full; motility full, both eyes.</>}</span>)}</div>
        <div className="steps">{(!three || pressed) && !wide.includes("three") && word(pressed ? "Undo" : "All three normal", pressed ? "Undo: all three normal" : "All three normal: pupils, fields, motility", once("three", () => THREE.forEach((k) => type(k, pressed ? "" : NORMAL[k]))))}
          {fold("three", "pupils, fields, motility", three)}</div></div>
        {wide.includes("three") && <div className="boxes2">{pair("pupils")}{pair("visual_fields")}<label className="fld whole">Motility (EOM), both eyes{input("eom", "EOM", "e.g. full OU")}</label></div>}</div>
      <div className="part" data-testid="glasses"><div className="line"><div className="what"><h3>Glasses</h3>{!wide.includes("glasses") && <span className={glasses ? "" : "muted"}>{glasses || "Not measured today"}</span>}</div>
        <div className="steps">{fold("glasses", "glasses", !!glasses)}</div></div>{wide.includes("glasses") && <div className="boxes2">{pair("refraction")}</div>}</div>
      {/* children, eyelids, cornea, laser vision: nothing here unless the visit is about one of them */}
      <SpecialBoxes text={v.special_tests ?? ""} onText={(t) => type("special_tests", t)} reason={v.chief_complaint} problems={ctx.problems ?? []} age={age} before={(ctx.mixed_up ?? []).length ? undefined : ctx.previous} locked={locked} open={wide} flip={flip} />
      <div className="part"><div className="line"><div className="what"><h3>Dilating drops</h3>
          {v.dilation_time ? <span role="status">Given <b>{clock(v.dilation_time)}</b></span> : <span className="muted">Not given{!locked && noIop && ". Pressure first: not measured yet"}</span>}</div>
        <div className="steps">{v.dilation_time ? word("Take back", "Dilating drops not given", once("drops", () => type("dilation_time", ""))) : word("Given now", "Dilating drops given now", once("drops", () => type("dilation_time", new Date().toISOString())))}</div></div>
        {!locked && noDrops.length > 0 && <p className="warn" data-testid="before-drops">{v.dilation_time ? "Drops were given. Tell the doctor: " : "Ask the doctor before dilating drops: "}<b>{noDrops.join(" · ")}</b></p>}</div>
      <DrugOut enc={enc} off={locked} load={() => load()} />
      </fieldset>
      <div className="box" id="images" style={{ marginTop: 16 }}><ImagingPanel pid={enc.patient_id} encounterId={enc.encounter_id} visitDay={String(enc.date_of_service).slice(0, 10)} compact canUpload={!locked && role() !== "admin"} onForm={(open) => { setUploading(open); if (!open) setTurn((k) => k + 1); }} changed={() => setTurn((k) => k + 1)} /></div>
      {/* always in sight: what was said about the last press, what is urgent, what is still empty, and the one button */}
      {(!locked || msg) && <div className="endbar">
        <Msg m={unsaved && msg?.cls === "ok" ? null : msg} />
        {conflicts && (
          <div className="callout" role="alert">
            <b>Different from what is already on file ({Object.keys(conflicts).length}):</b>
            <div className="lines" tabIndex={0}>{Object.entries(conflicts).map(([k, c]) => <div key={k}>{labelOf(k)}: on file <b>{shown(k, c.on_file)}</b>, you entered <b>{shown(k, c.new) || "nothing (emptied)"}</b></div>)}</div>
            <div className="choices"><button className="word" disabled={busy} onClick={() => lock(() => answer(false))}>Keep what is on file</button>
              <button className="word" disabled={busy} onClick={() => lock(() => answer(true))}>Replace with my values</button></div>
          </div>)}
        {!locked && hot.reasons.length > 0 && (
          <div className="callout r urgnow" role="alert" data-testid="urgent">
            <b>Urgent: {say(hot)}</b>
            <div>{!onFileNow ? <>Not sure? Measure again. If it is right, save and tell the doctor now.<span className="more"> Once saved, this patient stands on top of the doctor's list.</span></>
              : enc.urgent?.noted_by && say({ reasons: measured(enc.urgent) }) === filed ? `${enc.urgent.noted_by} has seen this.` : <>Tell the doctor now.<span className="more"> This patient stands on top of the doctor's list.</span></>}</div>
          </div>)}
        {!locked && <div className="line"><span className="what muted" >{unsaved && !msg?.text.startsWith("Not saved") && <b className="unsaved" data-testid="unsaved">Not on file yet. </b>}<span data-testid="still-empty">{empty.length > 0 && `Not done yet: ${empty.join(", ")}`}</span></span>
          <button className="word" data-testid="intake-save" onClick={() => lock(() => save())} disabled={busy}>Save</button>
          <button className="primary" onClick={() => lock(send)} disabled={busy}>Save and send to doctor</button></div>}
      </div>}
    </Shell>
  );
}
