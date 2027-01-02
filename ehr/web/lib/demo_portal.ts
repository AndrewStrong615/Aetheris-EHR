// The demo's part of the patient's own page (backend/app/portal.py): it keeps who may sign in, what was released and what was answered at home. What the questions show and what an answer means is the server's own code
// (bridge.py). No message leaves the browser: the code stands on the page. The page after a visit is a made-up one for one patient, because the demo writes no take-home pages.
type Row = Record<string, any>;
type Db = { patients: Row[]; encounters: Row[]; appointments: Row[]; tasks: Row[]; scans?: Row[]; portal?: { off?: boolean; accounts: Row[]; releases: Row[]; forms: Row[]; pages: Row[] } };
const CLINIC = { name: "Aetheris Eye Clinic (demo)", phone: "(214) 555-0100", address_line: "1 Example Street", city: "Springfield", state: "IL", zip: "62701" }, SIGNED = ["signed", "billed"], KEY = "portal-demo", FORM_DAYS = 14;
const day = (t: string | number) => new Date(t).toLocaleDateString("sv"), words = (d: string) => new Date(d + "T12:00:00").toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric" });
const contact = (x?: string | null) => { const d = (x ?? "").replace(/\D/g, "").replace(/^1(?=\d{10}$)/, ""); return x?.includes("@") ? x.trim().toLowerCase() : d.length === 10 ? d : null; };
const WORRYING = "Call the patient now: written in the check-in questions at home", AT_HOME = "Answered at home before a visit that did not take place";
/** Answers older than this were given for another visit. */
const fresh = (f?: Row) => !!f?.saved_at && Date.now() - Date.parse(f.saved_at) < (FORM_DAYS + 1) * 864e5;
const DOCTOR = "Dr. Demo Provider", DESK = "Fran Frontdesk";

/** Ben signs in and has one result and one page; Omar signs in and has nothing yet: the doctor can release something for him. */
export function seedPortal(db: Db, uid: () => string, now: string): boolean {
  if (db.portal) return false;
  const last = (pid: string) => db.encounters.filter((e) => e.patient_id === pid && SIGNED.includes(e.status) && e.date_of_service < day(now)).sort((a, b) => a.created_at.localeCompare(b.created_at)).at(-1);
  const e = last("p1"), scan = db.scans?.find((s) => s.file === "ben-oct-os-2"), on = e?.date_of_service;
  db.portal = { accounts: ["p1", "p9"].flatMap((pid) => { const c = contact(db.patients.find((p) => p.patient_id === pid)?.phone); return c ? [{ account_id: uid(), patient_id: pid, contact: c, by: DESK, invited_at: now, last_in: null, ended_at: null }] : []; }),
    releases: scan ? [{ release_id: uid(), study_id: scan.study_id, words: "There is much less fluid than at your first visit. The injections are working for you, please keep coming.", released_at: e!.created_at, by: DOCTOR }] : [], forms: [],
    pages: e ? [{ encounter_id: e.encounter_id, patient_id: "p1", on, doctor: DOCTOR, made_at: e.created_at, content: { clinic: CLINIC.name, address: "1 Example Street, Springfield, IL 62701", phone: CLINIC.phone, visit: words(on), patient: "Ben Placeholder", dob: "November 2, 1949", physician: DOCTOR, interpreter: null, glasses: null, contacts: null, schedule: null,
      corrections: [], plan: "Aflibercept left eye today. Return in 6 weeks with OCT.", newer_visit: null, medicines: [], also_named: [], more_in_plan: [], other_medicines: ["Albuterol inhaler"], done: [{ name: "Injection into the left eye", drug: "aflibercept 2 mg" }], diagnoses: ["Wet macular degeneration, left eye"], follow_up: "6 weeks", visits: [], to_book: [], orders: [] } }] : [] };
  return true;
}
/** At check-in: what was answered at home is this visit's check-in (portal.brought). */
export function brought(db: Db, pid: string): Row | null { const f = db.portal?.forms.find((x) => x.patient_id === pid && !x.used_at && x.answers); if (!f) return null; f.used_at = new Date().toISOString(); return { ...f, good: !!f.sent_at && Date.now() - Date.parse(f.sent_at) < (FORM_DAYS + 1) * 864e5 }; }
/** A booking was cancelled or missed, and no other one is ahead: a technician hears what was answered at home for it (portal.not_come). */
export function notCome(db: Db, a: Row, uid: () => string) {
  const f = db.portal?.forms.find((x) => x.patient_id === a.patient_id && !x.used_at && x.answers);
  if (!f?.told?.length || db.appointments.some((x) => x.patient_id === a.patient_id && (x.status === "scheduled" && Date.parse(x.starts_at) > Date.now() - 36e5 || x.status === "checked-in" && day(x.starts_at) === day(Date.now()))) || db.tasks.some((x) => x.patient_id === a.patient_id && x.status === "open" && x.title === AT_HOME)) return;
  db.tasks.push({ task_id: uid(), patient_id: a.patient_id, encounter_id: null, kind: "clinical", title: AT_HOME, eye: null, role: "technician", due_on: null, status: "open", created_at: new Date().toISOString(), detail: `No visit came of it. Ask the patient and put onto the chart what is right: ${[...new Set(f.told)].join(" ")}`, urgent: false });
}

type Tools = { db: () => Db; save: () => void; p: string[]; path: string; query: URLSearchParams; method: string; body: any; role: string; need: (role: string, ...may: string[]) => void; fail: (text: string, status?: number) => never; uid: () => string; engine: (name: string, data: unknown, pid: string, form?: Row) => Promise<any>; picture: (s: Row) => { id: string; eye: string; src: string } };
export async function portalRoutes(t: Tools): Promise<any> {
  const { p, path, method, body, role, need, fail } = t, db = t.db(), all = db.portal!, now = new Date().toISOString();
  const alive = (a?: Row) => !!a && !all.off && !a.ended_at && [db.patients.find((x) => x.patient_id === a.patient_id)].some((x) => x && [contact(x.phone), contact(x.email)].includes(a.contact));
  const may = (pid: string) => (db.scans ?? []).filter((s) => s.patient_id === pid && s.interpretation && s.read_revision && SIGNED.includes(db.encounters.find((e) => e.encounter_id === s.encounter_id)?.status ?? "signed")).sort((a, b) => b.study_at.localeCompare(a.study_at));
  const given = (s: Row) => all.releases.find((r) => r.study_id === s.study_id), onDay = (s: Row) => day(s.study_at);

  if (path === "/clinic/portal") { need(role, "frontdesk", "technician", "provider", "admin"); if (method === "PUT") { need(role, "admin"); all.off = !body.on; t.save(); } return { on: !all.off, possible: true }; }
  if (p[0] === "patients") {
    need(role, "frontdesk", "technician", "provider", "admin");
    const who = db.patients.find((x) => x.patient_id === p[1]) ?? fail("patient not found", 404), to = { ...(contact(who.phone) && { phone: contact(who.phone)! }), ...(contact(who.email) && { email: contact(who.email)! }) } as Record<string, string>;
    const refused = new Date(who.dob + "T12:00:00").setFullYear(new Date(who.dob + "T12:00:00").getFullYear() + 18) > Date.now() ? "Only for patients of 18 or older: a parent's own access is not built yet." : !Object.keys(to).length ? "No mobile number with area code and no e-mail address on the chart. Add one under Edit details." : null;
    if (method === "POST") {
      if (p[3] === "end") all.accounts.forEach((a) => { if (a.patient_id === p[1]) a.ended_at ??= now; });
      else if (p[3] === "hide" || p[3] === "release") {
        need(role, "provider");
        const ids: string[] = p[3] === "hide" ? [body.study_id] : body.studies.map((x: Row) => x.study_id);
        const knew: Row[] = p[3] === "hide" ? [body] : body.studies;
        if (p[3] === "hide" && !all.releases.some((r) => r.study_id === body.study_id && r.release_id === body.release_id)) fail("This was hidden or released anew meanwhile. Look at it again.", 409);
        if (ids.some((i) => !may(p[1]).some((s) => s.study_id === i)) || knew.some((x) => (all.releases.find((r) => r.study_id === x.study_id)?.release_id ?? null) !== (x.release_id ?? null))) fail("One of these scans has changed meanwhile. Look at them again.", 409);
        all.releases = all.releases.filter((r) => !ids.includes(r.study_id));
        if (p[3] === "release") all.releases.push(...ids.map((study_id) => ({ release_id: t.uid(), study_id, words: body.words?.trim() || null, released_at: now, by: DOCTOR })));
      } else {
        if (refused) fail(refused, 409);
        if (to[body.to] !== body.contact) fail("The chart has another number or address by now. Look at it again.", 409);
        if (all.accounts.some((a) => a.patient_id !== p[1] && a.contact === body.contact && alive(a) && db.patients.find((x) => x.patient_id === a.patient_id)?.dob === who.dob)) fail("Another patient with this birthday signs in with the same number or address. Each of them needs an own one.", 409);
        all.accounts.forEach((a) => { if (a.patient_id === p[1]) a.ended_at ??= now; }); all.accounts.push({ account_id: t.uid(), patient_id: p[1], contact: body.contact, by: DESK, invited_at: now, last_in: null, ended_at: null });
      }
      t.save();
    }
    const a = all.accounts.filter((x) => x.patient_id === p[1]).at(-1), f = all.forms.find((x) => x.patient_id === p[1] && !x.used_at && x.answers);
    return { on: !all.off, refused, to, account: a ? { contact: a.contact, by: a.by, invited_at: a.invited_at, last_in: a.last_in, alive: alive(a), ended: !!a.ended_at && Object.values(to).includes(a.contact), often: false } : null, form: f ? { saved_on: day(f.saved_at), sent_on: f.sent_at ? day(f.sent_at) : null } : null,
      results: !all.off && role === "provider" ? may(p[1]).map((s) => ({ study_id: s.study_id, kind: s.kind, eye: s.eye, image_revision: 1, release_id: given(s)?.release_id ?? null, interpretation: s.interpretation, taken_on: onDay(s), words: given(s)?.words ?? null, released_on: given(s) ? day(given(s)!.released_at) : null, released_by: given(s)?.by ?? null, released: !!given(s) })) : null };
  }

  // ---------- the patient
  const enter = (a: Row) => { a.last_in = now; sessionStorage.setItem(KEY, a.account_id); t.save(); return { ok: true }; };
  if (p[1] === "ask") { const a = all.accounts.find((x) => alive(x) && x.contact === contact(body.contact) && db.patients.find((y) => y.patient_id === x.patient_id)!.dob === body.dob); return a ? { token: a.account_id, hint: "123456" } : { token: "none" }; }
  if (p[1] === "enter") { const a = all.accounts.find((x) => x.account_id === body.token && alive(x)); return a && body.code === "123456" ? enter(a) : fail("That code is not right. Please look again.", 403); }
  if (p[1] === "as") { const a = all.accounts.find((x) => x.patient_id === body.patient_id && alive(x)); return a ? enter(a) : fail("Please sign in again.", 401); }
  if (p[1] === "leave") { sessionStorage.removeItem(KEY); return { ok: true }; }
  const me = all.accounts.find((a) => a.account_id === sessionStorage.getItem(KEY) && alive(a)) ?? fail("Please sign in again.", 401), pid: string = me.patient_id, form = (d: Db) => d.portal!.forms.find((x) => x.patient_id === pid && !x.used_at);
  const ahead = db.appointments.filter((a) => a.patient_id === pid && a.status === "scheduled" && day(a.starts_at) >= day(now)).sort((a, b) => a.starts_at.localeCompare(b.starts_at)), asks = ahead.some((a) => Date.parse(a.starts_at) - Date.now() <= FORM_DAYS * 864e5);
  if (p[1] === "me") return { first_name: db.patients.find((x) => x.patient_id === pid)!.first_name, today: day(now), clinic: CLINIC, visits: ahead.map((a) => ({ at: a.starts_at, on: day(a.starts_at), time: new Date(a.starts_at).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" }), doctor: DOCTOR })),
    pages: all.pages.filter((x) => x.patient_id === pid).map(({ encounter_id, on, doctor }) => ({ encounter_id, on, doctor })), form: asks ? { begun: fresh(form(db)), sent_on: fresh(form(db)) && form(db)!.sent_at ? day(form(db)!.sent_at) : null } : null,
    results: may(pid).filter(given).map((s) => ({ study_id: s.study_id, kind: s.kind, eye: s.eye, taken_on: onDay(s), interpretation: s.interpretation, words: given(s)!.words, released_on: day(given(s)!.released_at), by: DOCTOR, pictures: [t.picture(s)] })) };
  if (p[1] === "summaries") { const s = all.pages.find((x) => x.encounter_id === p[2] && x.patient_id === pid) ?? fail("This page is not here.", 404); return { content: s.content, handed_on: day(s.made_at), out_of_date: false, newer_visit: null }; }
  if (p[1] !== "form") return fail("not found", 404);
  const f = form(db);
  // only the page that opened the questions last may write: an old tab would put back what was answered since somewhere else
  const mine = (x?: Row) => { if (!x) fail("You are checked in already. Please tell us at the clinic.", 409); if (x!.pen !== t.query.get("pen")) fail("These questions were opened again somewhere else. Please go on there, or sign out and in again here.", 409); return x!; };
  if (p[2] === "send") {
    const x = mine(f);
    if (!x.answers || !fresh(x)) fail("Nothing has been answered yet.", 409);
    x.sent_at = now; t.save(); return { urgent: !!x.urgent };
  }
  if (method === "PUT") {
    mine(f);
    const { strong, ...r } = await t.engine("portal-answers", { ...body, reason: "" }, pid, f), d = t.db(), at = mine(form(d));      // the note maker took its time: looked up anew
    if (JSON.stringify(r.answers) !== JSON.stringify(at.answers)) at.sent_at = null;
    Object.assign(at, { ...r, urgent: strong.length > 0, saved_at: now });
    const said = d.tasks.filter((x) => x.patient_id === pid && x.title === WORRYING && (x.status === "open" || x.created_at >= at.begun_at)).sort((a, b) => Number(b.status === "open") - Number(a.status === "open") || b.created_at.localeCompare(a.created_at))[0];
    const had: string[] = said?.detail?.split("\n") ?? [], more = (strong as string[]).map((w) => `\u201c${w}\u201d`).filter((w) => !had.includes(w));
    if (more.length && said?.status === "open") said.detail = [...had.filter((w) => !more.some((n) => n.startsWith(w.slice(0, -1)))), ...more].join("\n");
    else if (more.length) d.tasks.push({ task_id: t.uid(), patient_id: pid, encounter_id: null, kind: "call", title: WORRYING, eye: null, role: "frontdesk", due_on: day(now), status: "open", created_at: now, detail: more.join("\n"), urgent: true });
    t.save(); return { urgent: strong.length > 0 };
  }
  if (!asks) fail("There is nothing to answer right now.", 409);
  const stale = f?.answers && !fresh(f), { shown, ...known } = await t.engine("tablet-known", { t: { answers: f?.answers ?? null, shown: f?.shown ?? null, encounter_id: null } }, pid, f), d = t.db(), at = form(d), pen = t.uid();
  if (stale) Object.assign(known, { mine: false, answers: { ...f!.answers, insurance: null, history: { ...f!.answers.history, health: f!.answers.history.health.filter((k: string) => k !== "pregnant") } } });      // of weeks ago: asked once more
  if (at) Object.assign(at, { shown, pen, sent_at: stale ? null : at.sent_at }); else d.portal!.forms.push({ form_id: t.uid(), patient_id: pid, shown, pen, answers: null, contact: [], contact_state: null, urgent: null, begun_at: now, saved_at: null, sent_at: null, used_at: null });
  t.save(); return { ...known, pen };
}
