"use client";
// The administrator's one page (2027-01-02): what is set once for the whole clinic. Each line says its answer; the boxes stand behind it. Before, these stood under Balances, Claims and Staff.
// Calm rows, see components/list/DESIGN.md. "/settings#hours" opens that line.
import { useEffect, useState } from "react";
import { api, DEMO, errText, link, role } from "@/lib/api";
import { NAMES, type PriceList } from "@/lib/glassesMoney";
import { Msg, Shell } from "@/components/Shell";
import { rulesInWords } from "@/components/Account";
import { ClinicHours } from "@/components/ClinicHours";
import { Offices } from "@/components/Offices";
import type { Office } from "@/lib/offices";
import { Setting, useSaved } from "@/components/Setting";

const many = (n: number, one: string, more: string) => `${n} ${n === 1 ? one : more}`;

export default function Settings() {
  return (
    <Shell crumb={<b>Settings</b>}>
      <div className="ph"><div><h1>Settings</h1><div className="sub">What is set once for the whole clinic.</div></div></div>
      <Lines />
    </Shell>
  );
}
// a part of its own: in a new tab nobody knows who is signed in until Shell has asked, and only then is this put on the page
function Lines() {
  const [some, setSome] = useState<Office[]>([]);      // the offices, when there are several
  if (role() !== "admin") return <p className="muted">An administrator sets these.</p>;
  return <div className="card slip settings">
    {!DEMO && <><ClinicDetails /><Offices said={setSome} /><ClinicHours offices={some} /></>}
      <Reminders />
      <Surveys />
      <Setting id="notices" name="Notices to patients" says="One short text to many patients, for example a closed day. Test only." href="/notices" />
      <OnTablet /><OwnPage />
    <ConsentForms />
    <SurgeryCenter />
    <Prices />
    <BillingRules />
    <GlassesShop />
    <Setting id="stock" name="Drug stock" says="Injection drugs: which lots are there, until when, and who got them." href="/stock" />
    {!DEMO && <><People /><Setting id="bring" name="Patients from an old system" says="Brings patients, bookings and chart lists over from files, once, when the clinic starts." href="/bring" /></>}
  </div>;
}

// texts before a visit (app/reminders): on or off. Only a test sender exists
function Reminders() {
  const [r, setR] = useState<{ on: boolean; possible: boolean; phone: boolean; example: string } | null>(null), [lost, setLost] = useState(""), [busy, setBusy] = useState(false), [m, setM] = useState<{ text: string; cls: string } | null>(null);
  const load = () => api("/clinic/reminders").then((x) => { setR(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const set = async (on: boolean) => { if (busy || on === r?.on) return; setBusy(true); setM(null); try { setR(await api("/clinic/reminders", { method: "PUT", body: { on } })); } catch (x) { setM({ text: errText(x), cls: "bad" }); } setBusy(false); };
  return <Setting id="reminders" name="Visit reminders by text" says={r === null ? null : r.on ? "On, test only: no real message leaves this system." : "Off"} lost={lost} again={load}>
    <span className="tray" role="group" aria-label="Visit reminders by text">{([["On", true], ["Off", false]] as const).map(([t, x]) => <button key={t} type="button" aria-pressed={r?.on === x} disabled={busy || r === null} onClick={() => void set(x)}>{t}</button>)}</span><Msg m={m} />
    {r && <p className="texts"><span className="out">{r.example}</span></p>}
    <p className="muted sm">Three days before a visit, and once more the day before if nobody answered, between 9 AM and 7 PM. YES confirms the booking. NO cancels it, and the time is offered to whoever waits. Any other answer comes to the front desk. Patients have to agree to texts first.</p>
  </Setting>;
}

// "How was your visit?" the day after (app/feedback): on or off, and whether the page also shows the way to a public review
function Surveys() {
  const [r, setR] = useState<{ on: boolean; reviews: boolean; example: string } | null>(null), [lost, setLost] = useState(""), [busy, setBusy] = useState(false), [m, setM] = useState<{ text: string; cls: string } | null>(null);
  const load = () => api("/clinic/surveys").then((x) => { setR(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const set = async (to: { on?: boolean; reviews?: boolean }) => { if (busy || !r) return; setBusy(true); setM(null); try { setR(await api("/clinic/surveys", { method: "PUT", body: { on: r.on, reviews: r.reviews, ...to } })); } catch (x) { setM({ text: errText(x), cls: "bad" }); } setBusy(false); };
  const tray = (name: string, now: boolean | undefined, press: (x: boolean) => unknown) => <span className="tray" role="group" aria-label={name}>{([["On", true], ["Off", false]] as const).map(([t, x]) => <button key={t} type="button" aria-pressed={now === x} disabled={busy || r === null} onClick={() => { if (now !== x) void press(x); }}>{t}</button>)}</span>;
  return <Setting id="surveys" name="“How was your visit?” after a visit" says={r && (r.on ? `On, test only${r.reviews ? ", with the invitation to write a public review" : ""}.` : "Off")} lost={lost} again={load}>
    {tray("Ask after a visit", r?.on, (on) => set({ on }))}<Msg m={m} />
    {r && <p className="texts"><span className="out">{r.example}</span></p>}
    <p className="muted sm">The day after a visit, to everybody who can get a text, at most once in 90 days. If the eyes got worse, the doctors have it at once and the page says to call. A poor visit, or anything that is not plain praise, comes to the front desk. While something a patient wrote still waits for us, the question waits, too.</p>
    {r?.on && <><h3>Invitation to write a public review</h3>{tray("Invitation to write a public review", r.reviews, (reviews) => set({ reviews }))}
      <p className="muted sm">Everybody who answers sees it, happy or not: asking only happy patients is against federal rules, and so is a reward for a good one. No review site is connected yet. Never answer a public review with anything about the person, not even that they were here.</p></>}
  </Setting>;
}

// patients check in on the clinic's tablet (app/tablet): on or off, and how
function OnTablet() {
  const [on, setOn] = useState<boolean | null>(null), [lost, setLost] = useState(""), [busy, setBusy] = useState(false), [m, setM] = useState<{ text: string; cls: string } | null>(null);
  const load = () => api("/clinic/tablet").then((x) => { setOn(x.on); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const set = async (to: boolean) => { if (busy || to === on) return; setBusy(true); setM(null); try { setOn((await api("/clinic/tablet", { method: "PUT", body: { on: to } })).on); } catch (x) { setM({ text: errText(x), cls: "bad" }); } setBusy(false); };
  return <Setting id="tablet" name="Patients check in on a tablet" says={on === null ? null : on ? "On: checking somebody in makes a code for the tablet." : "Off"} lost={lost} again={load}>
    <span className="tray" role="group" aria-label="Patients check in on a tablet">{([["On", true], ["Off", false]] as const).map(([t, x]) => <button key={t} type="button" aria-pressed={on === x} disabled={busy || on === null} onClick={() => void set(x)}>{t}</button>)}</span><Msg m={m} />
    <p className="muted sm">On the tablet, open <b>{typeof location !== "undefined" && `${location.host}${link("/tablet")}`}</b> and do not sign in there. Lock the tablet to that one page before it goes to patients (iPad: Guided Access). The patient types the code from the patient list and the birthday, and sees only the own questions.</p>
  </Setting>;
}

// the patients' own page from home (app/portal): on or off. Sign-in codes go through a stand-in until a real sender is connected, so a real clinic cannot switch it on yet
function OwnPage() {
  const [of, setOf] = useState<{ on: boolean; possible: boolean } | null>(null), [lost, setLost] = useState(""), [busy, setBusy] = useState(false), [m, setM] = useState<{ text: string; cls: string } | null>(null);
  const load = () => api("/clinic/portal").then((x) => { setOf(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const set = async (to: boolean) => { if (busy || to === of?.on) return; setBusy(true); setM(null); try { setOf(await api("/clinic/portal", { method: "PUT", body: { on: to } })); } catch (x) { setM({ text: errText(x), cls: "bad" }); } setBusy(false); };
  return <Setting id="portal" name="Patient portal" says={of && (of.on ? "On: patients who were invited see their own page at home." : "Off")} warn={of?.on && "No real text or e-mail is sent: codes go to a test sender."} lost={lost} again={load}>
    <span className="tray" role="group" aria-label="Patient portal">{([["On", true], ["Off", false]] as const).map(([t, x]) => <button key={t} type="button" aria-pressed={of?.on === x} disabled={busy || !of} onClick={() => void set(x)}>{t}</button>)}</span><Msg m={m} />
    <p className="muted sm">Patients open <b>{typeof location !== "undefined" && `${location.host}${link("/portal")}`}</b> and sign in with a code. They see their next visits, the take-home pages that were printed, and the scans a doctor released; before a visit they answer the check-in questions. The front desk invites each patient on the patient's page. Off signs everybody out at once.</p>
    {of?.on && <OnlineBooking />}
  </Setting>;
}

const GLASSES_PRICES: [string, string][] = [...["distance", "reading", "bifocal", "progressive"].map((k): [string, string] => [k, `${NAMES[k]}, $`]), ...["polycarbonate", "trivex", "high index", "anti-reflective", "light-adaptive", "tinted", "polarized"].map((k): [string, string] => [k, `${NAMES[k]}, more, $`]), ["tax", "Sales tax, %"]];
// the clinic's own glasses shop (app/glasses_shop): on or off, and what things cost (app/glasses_money). Off: nobody sees anything of it
function GlassesShop() {
  const [of, setOf] = useState<{ on: boolean; open: number } | null>(null), [lost, setLost] = useState(""), [busy, setBusy] = useState(false), [m, setM] = useState<{ text: string; cls: string } | null>(null);
  const load = () => api("/clinic/glasses-shop").then((x) => { setOf(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const set = async (to: boolean) => { if (busy || to === of?.on) return; setBusy(true); setM(null); try { setOf(await api("/clinic/glasses-shop", { method: "PUT", body: { on: to } })); } catch (x) { setM({ text: errText(x), cls: "bad" }); } setBusy(false); };
  const [list, setList] = useState<PriceList | null>(null), [v, setV] = useState<Record<string, string>>({}), was = Object.fromEntries(Object.entries(list ?? {}).map(([k, x]) => [k, String(x)])), filled = Object.fromEntries(Object.entries(v).map(([k, x]) => [k, x.trim()]).filter(([, x]) => x)), typed = list !== null && GLASSES_PRICES.some(([k]) => (filled[k] ?? "") !== (was[k] ?? "")), n = Object.keys(was).filter((k) => k !== "tax").length;
  const prices = () => api("/clinic/glasses-prices").then((x) => { setList(x); setV(Object.fromEntries(Object.entries(x).map(([k, y]) => [k, String(y)]))); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => { if (of?.on) void prices(); }, [of?.on]);
  useSaved(typed, "The glasses prices are not saved yet. Leave and lose what you typed?");
  const save = async () => { setBusy(true); setM(null); const { tax, ...rest } = filled; try { const x = await api("/clinic/glasses-prices", { method: "PUT", body: { prices: rest, tax: tax ?? null, was: list } }); setList(x); setV(Object.fromEntries(Object.entries(x).map(([k, y]) => [k, String(y)]))); setM({ text: "Saved, for orders from now on. What was agreed for a pair stays.", cls: "ok" }); } catch (x) { setM({ text: errText(x), cls: "bad" }); } setBusy(false); };
  return <Setting id="glasses" name="Glasses shop" says={of && (of.on ? `On: ${many(of.open, "pair", "pairs")} on the way or ready to pick up.${list ? (n ? ` ${many(n, "price", "prices")} entered${was.tax === undefined ? ", and no sales tax: none is added" : ""}.` : " No prices entered.") : ""}` : "Off")} unsaved={typed} lost={lost} again={async () => { await load(); if (of?.on) await prices(); }}>
    <span className="tray" role="group" aria-label="Glasses shop">{([["On", true], ["Off", false]] as const).map(([t, x]) => <button key={t} type="button" aria-pressed={of?.on === x} disabled={busy || !of} onClick={() => void set(x)}>{t}</button>)}</span><Msg m={m} />
    <p className="muted sm">For a clinic that sells glasses itself. The front desk and the technicians order a pair from the signed prescription, check the lenses when they come, and see which frames are left. The order is printed for the lab; nothing is sent.</p>
    {of?.on && <p><a className="btn mini" href={link("/glasses")}>Open the glasses shop</a></p>}
    {of?.on && list && <form data-testid="glasses-prices" onSubmit={(e) => { e.preventDefault(); if (!busy) void save(); }}><h3>Prices</h3>
      <p className="muted sm">Each for a whole pair. Frames have a price of their own, on the shelf. What you leave empty is asked at the order, it never counts as free; while nothing is entered, nobody is asked about money.</p>
      <div className="gpd">{GLASSES_PRICES.map(([k, t]) => <label key={k} className="fld">{t}<input type="number" inputMode="decimal" min={0} max={k === "tax" ? 25 : 9999} step={k === "tax" ? 0.001 : 0.01} value={v[k] ?? ""} onChange={(e) => setV({ ...v, [k]: e.target.value })} /></label>)}</div>
      <p className="muted sm">Whether glasses are taxed, and how much, differs from state to state: ask your accountant.</p><div className="row"><button disabled={busy || !typed}>Save the prices</button></div></form>}
  </Setting>;
}

// patients book, move and cancel visits on that page (app/online_booking): a part of the portal, so it stands in the same line
function OnlineBooking() {
  const [b, setB] = useState<{ on: boolean; missing: string | null } | null>(null), [busy, setBusy] = useState(false), [m, setM] = useState<{ text: string; cls: string } | null>(null);
  const load = () => api("/clinic/online-booking").then((x) => { setB(x); setM(null); }).catch((x) => setM({ text: errText(x), cls: "bad" }));
  useEffect(() => void load(), []);
  const set = async (on: boolean) => { if (busy || on === b?.on) return; setBusy(true); setM(null); try { setB(await api("/clinic/online-booking", { method: "PUT", body: { on } })); } catch (x) { setM({ text: errText(x), cls: "bad" }); } setBusy(false); };
  return <div data-testid="online-booking"><h3>Patients book visits themselves</h3>
    <span className="tray" role="group" aria-label="Patients book visits themselves">{([["On", true], ["Off", false]] as const).map(([t, x]) => <button key={t} type="button" aria-pressed={b?.on === x} disabled={busy || !b || x && !!b.missing} onClick={() => void set(x)}>{t}</button>)}</span><Msg m={m} />
    {b?.missing && <p className="warn sm">{b.missing}</p>}
    <p className="muted sm">Only free times inside the opening hours, with their own doctor. A return visit stays near the day the doctor wanted it, injections stay four weeks apart, and visits for an operation, a laser or a complaint are changed by phone. Who says that something is new or worse gets no booking: the doctors have it at once, and the page says to call.</p></div>;
}

// consent forms the patient signs on the tablet (app/consents): on or off, and the clinic's own approved wording in place of our examples
type FormText = { form: string; title: string; sheet: string; statement: string; example: boolean; approved_by: string | null };
function ConsentForms() {
  const [on, setOn] = useState<{ on: boolean; examples: number } | null>(null), [forms, setForms] = useState<FormText[]>([]), [lost, setLost] = useState(""), [busy, setBusy] = useState(false), [m, setM] = useState<{ text: string; cls: string } | null>(null);
  const [edit, setEdit] = useState<{ form: string; sheet: string; statement: string; approved_by: string } | null>(null), was = forms.find((f) => f.form === edit?.form), unsaved = !!edit && !!was && (edit.sheet !== was.sheet || edit.statement !== was.statement || !!edit.approved_by.trim());
  useSaved(unsaved, "The wording of the consent form is not saved yet. Leave without saving it?");
  const load = () => Promise.all([api("/clinic/consents"), api("/consent-forms")]).then(([a, b]) => { setOn(a); setForms(b); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const press = async (f: () => Promise<unknown>, done?: string) => { if (busy) return; setBusy(true); setM(null); try { await f(); await load(); if (done) setM({ text: done, cls: "ok" }); } catch (x) { setM({ text: errText(x), cls: "bad" }); } setBusy(false); };
  const open = (f: FormText) => { if (!unsaved || confirm("The wording you typed is not saved. Close it?")) setEdit(edit?.form === f.form ? null : { form: f.form, sheet: f.sheet, statement: f.statement, approved_by: "" }); };
  return <Setting id="consents" name="Consent forms on the tablet" says={on === null ? null : on.on ? "On: patients read and sign them on the tablet." : "Off"} warn={on?.on && on.examples > 0 && `${on.examples} of ${forms.length} are our example wording: not approved for real patients.`} unsaved={unsaved} lost={lost} again={load}>
    <span className="tray" role="group" aria-label="Consent forms on the tablet">{([["On", true], ["Off", false]] as const).map(([t, x]) => <button key={t} type="button" aria-pressed={on?.on === x} disabled={busy || on === null} onClick={() => void press(() => api("/clinic/consents", { method: "PUT", body: { on: x } }))}>{t}</button>)}</span>
    <p className="muted sm">Your doctor and your lawyer approve every wording before a real patient signs it. A line that begins with “## ” is a heading, one that begins with “- ” a point of a list.</p>
    {forms.map((f) => <details key={f.form} className="part" open={edit?.form === f.form}><summary onClick={(e) => { e.preventDefault(); open(f); }}>{f.title} <span className={f.example ? "warn sm" : "muted sm"}>{f.example ? "Example, not approved yet" : `Approved by ${f.approved_by}`}</span></summary>
      {edit?.form === f.form && <div className="fields"><label>Information for the patient<textarea rows={16} value={edit.sheet} onChange={(e) => setEdit({ ...edit, sheet: e.target.value })} /></label><label>What the patient signs<textarea rows={4} value={edit.statement} onChange={(e) => setEdit({ ...edit, statement: e.target.value })} /></label>
        <label>Who approved this wording?<input maxLength={200} value={edit.approved_by} onChange={(e) => setEdit({ ...edit, approved_by: e.target.value })} /></label>
        <button type="button" className="primary" disabled={busy || edit.approved_by.trim().length < 3} onClick={() => void press(async () => { await api(`/consent-forms/${f.form}`, { method: "PUT", body: { sheet: edit.sheet, statement: edit.statement, approved_by: edit.approved_by } }); setEdit(null); }, "Saved. Forms signed before keep the words they were signed with.")}>Save this wording</button></div>}</details>)}
    <Msg m={m} />
  </Setting>;
}

// the clinic operates in its own surgery center (app/surgery_day_routes): on or off. Off: nobody sees anything of it
function SurgeryCenter() {
  const [on, setOn] = useState<boolean | null>(null), [lost, setLost] = useState(""), [busy, setBusy] = useState(false), [m, setM] = useState<{ text: string; cls: string } | null>(null);
  const load = () => api("/clinic/surgery-center").then((x) => { setOn(x.on); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const set = async (to: boolean) => { if (busy || to === on) return; setBusy(true); setM(null); try { setOn((await api("/clinic/surgery-center", { method: "PUT", body: { on: to } })).on); } catch (x) { setM({ text: errText(x), cls: "bad" }); } setBusy(false); };
  return <Setting id="surgery-center" name="Own surgery center" says={on === null ? null : on ? "On: nurse and anesthesia write the day of each operation." : "Off"} lost={lost} again={load}>
    <span className="tray" role="group" aria-label="Own surgery center">{([["On", true], ["Off", false]] as const).map(([t, x]) => <button key={t} type="button" aria-pressed={on === x} disabled={busy || on === null} onClick={() => void set(x)}>{t}</button>)}</span><Msg m={m} />
    <p className="muted sm">For clinics that operate in their own rooms. On the day of an operation its row in the patient list leads to one page: arrival, anesthesia, time-out, in the room, going home. An anesthesiologist and a surgery center nurse should confirm the limits it warns at before it is used for real patients.</p>
  </Setting>;
}

const DETAILS = [["name", "Clinic name", 60], ["phone", "Phone", 40], ["address_line", "Street address", 55], ["city", "City", 30], ["state", "State (two letters)", 2], ["zip", "ZIP code", 10]] as const;

function ClinicDetails() {
  const [d, setD] = useState<any>(null);
  const [old, setOld] = useState<any>({});
  const [m, setM] = useState<{ text: string; cls: string } | null>(null);
  const [busy, setBusy] = useState(false), [lost, setLost] = useState("");
  const load = () => api("/clinic/details").then((x) => { setD(x); setOld(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const body = Object.fromEntries(DETAILS.map(([k]) => [k, d?.[k]]).filter(([k, v]) => (v ?? "") !== (old[k] ?? "")));      // only what was changed: another administrator may have corrected the rest
  const unsaved = Object.keys(body).length > 0;
  useSaved(unsaved, "The clinic's details are not saved yet. Leave without saving them?");
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setM(null);
    if (!unsaved) return setM({ text: "Nothing was changed.", cls: "ok" });
    setBusy(true);
    try { const x = await api("/clinic/details", { method: "PATCH", body }); setD(x); setOld(x); setM({ text: "Saved.", cls: "ok" }); } catch (x) { setM({ text: errText(x), cls: "bad" }); }
    setBusy(false);
  };
  const where = [old.address_line, old.city, [old.state, old.zip].filter(Boolean).join(" ")].filter(Boolean).join(", "), lacks = [!old.phone && "phone number", !(old.address_line && old.city && old.state && old.zip) && "complete address"].filter(Boolean).join(" and no ");
  return (
    <Setting id="clinic" name="Your clinic" says={d && [old.name, where, old.phone].filter(Boolean).join(" · ")} warn={d && lacks && `No ${lacks} on file: letters, statements and the page patients take home lack it.`} unsaved={unsaved} lost={lost} again={load}>
      {d && <form data-testid="clinic-details" onSubmit={save}>
        <p className="muted sm">Printed on the page patients take home and on letters. The name and address also go on insurance claims: write them as the insurers have them on file.</p>
        <div className="boxes2">{DETAILS.map(([k, label, max]) => <label key={k}>{label}<input required={!!old[k]} maxLength={max} value={d[k] ?? ""} onChange={(e) => { setM(null); setD({ ...d, [k]: e.target.value }); }} /></label>)}</div>
        <button className="primary" disabled={busy}>Save clinic</button><Msg m={m} />
      </form>}
    </Setting>
  );
}

function BillingRules() {
  const [r, setR] = useState<any>(null), [old, setOld] = useState<any>(null);
  const [m, setM] = useState<{ text: string; cls: string } | null>(null);
  const [busy, setBusy] = useState(false), [lost, setLost] = useState("");
  const load = () => api("/clinic/billing-rules").then((x) => { setR(x); setOld(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const unsaved = !!r && ["writeoff_limit", "self_pay_discount"].some((k) => r[k] === "" || Number(r[k]) !== Number(old[k]));
  useSaved(unsaved, "The billing rules are not saved yet. Leave without saving them?");
  const save = async (e: React.FormEvent) => {
    e.preventDefault(); setBusy(true); setM(null);
    try {      // only what was changed here: another administrator may have changed the other rule meanwhile
      const now = await api("/clinic/billing-rules"), pick = (k: string) => (Number(r[k]) !== Number(old[k]) ? r[k] : now[k]);
      const x = await api("/clinic/billing-rules", { method: "PUT", body: { writeoff_limit: pick("writeoff_limit"), self_pay_discount: Number(pick("self_pay_discount")) } }); setR(x); setOld(x); setM({ text: "Rules saved. Visits already billed keep their amount.", cls: "ok" }); }
    catch (x) { setM({ text: errText(x), cls: "bad" }); }
    setBusy(false);
  };
  return (
    <Setting id="rules" name="Billing rules" says={old && rulesInWords(old)} unsaved={unsaved} lost={lost} again={load}>
      {r && <form data-testid="billing-rules" onSubmit={save}>
        <div className="boxes2"><label>A biller may write off per patient in a year ($)<input type="number" required min="0" max="100000" step="0.01" value={r.writeoff_limit} onChange={(e) => { setM(null); setR({ ...r, writeoff_limit: e.target.value }); }} /></label>
          <label>Discount for patients without insurance (%)<input type="number" required min="0" max="90" step="1" value={r.self_pay_discount} onChange={(e) => { setM(null); setR({ ...r, self_pay_discount: e.target.value }); }} /></label></div>
        <button className="primary" disabled={busy}>Save rules</button><Msg m={m} />
      </form>}
    </Setting>
  );
}

// the price list and the accounts are long: they keep a page of their own, and here stands only how they are
function Prices() {
  const [rows, setRows] = useState<any[] | null>(null), [lost, setLost] = useState("");
  const load = async () => { if (!DEMO) await api<any[]>("/clinic/prices").then((x) => { setRows(x); setLost(""); }).catch((x) => setLost(errText(x))); };      // the demo would fetch its whole note maker for this line
  useEffect(() => void load(), []);
  const wait = (rows ?? []).filter((r) => r.waiting).length, own = (rows ?? []).filter((r) => r.source === "clinic" || r.next).length, sample = (rows ?? []).filter((r) => r.source === "sample" && !r.next).length;
  return <Setting id="prices" name="Prices" says={DEMO ? "What the clinic charges for each code." : rows && `${own ? `${many(own, "price", "prices")} of your own` : "None of your own yet"}${sample ? `, ${many(sample, "sample price", "sample prices")}` : ""}.`} warn={wait > 0 && `Claims wait for ${many(wait, "price", "prices")}.`} href="/claims/prices" lost={lost} again={load} />;
}
function People() {
  const [rows, setRows] = useState<any[] | null>(null), [lost, setLost] = useState("");
  const load = () => api<any[]>("/users").then((x) => { setRows(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => void load(), []);
  const all = (rows ?? []).filter((u) => !u.disabled_at), npi = all.filter((u) => u.role === "provider" && !u.npi).length, boss = all.filter((u) => u.role === "admin" && u.has_password).length;
  return <Setting id="staff" name="Staff" says={rows && `${many(all.length, "person", "people")} can sign in or wait for their code.`} warn={[npi > 0 && `${many(npi, "doctor has", "doctors have")} no NPI.`, rows && boss === 1 && "You are the only administrator."].filter(Boolean).join(" ")} href="/staff" lost={lost} again={load} />;
}
