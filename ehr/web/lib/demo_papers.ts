// The demo's papers from outside (backend/app/documents.py, in short). The papers are made up, and what was read on them is what the real server reads out of the same words (demo_papers/make.py; a backend test compares).
// Nothing is received or scanned in the demo, and there are no phone calls: a refill request becomes a task of the doctors.
import PAPERS from "../demo_papers/papers.json" with { type: "json" };
import { near } from "./demo_patients";
type Row = Record<string, any>;
type Help = { uid: () => string; now: () => string; today: () => string; ago: (minutes: number) => string; task: (pid: string, kind: string, title: string, role: string, detail: string | null) => void };
const madeOf = (id: string): Row => (PAPERS as Row[]).find((p) => p.id === id)!;
const plain = (s: string) => s.normalize("NFD").replace(/[^\p{L}\p{N}]/gu, "").toLowerCase();
const us = (d: string) => `${d.slice(5, 7)}/${d.slice(8, 10)}/${d.slice(0, 4)}`;

/** Four papers that wait, once; and the referral that one of them answers. Also for a demo that was opened before. */
export function seedPapers(db: Row, h: Help): boolean {
  if (db.papers) return false;
  db.papers = (PAPERS as Row[]).map((p) => ({ document_id: h.uid(), paper: p.id, pages: p.pages.map((_: string, i: number) => i), status: "waiting", received_at: h.ago(p.minutes), rest: false }));
  if (db.patients.some((p: Row) => p.patient_id === "p4")) db.tasks.push({ task_id: h.uid(), patient_id: "p4", encounter_id: null, kind: "referral", title: "Refer to rheumatology: dry eyes, rule out Sjogren’s", eye: null, role: "frontdesk", due_on: new Date(Date.parse(h.today()) + 9 * 864e5).toISOString().slice(0, 10), status: "open", created_at: h.ago(12 * 1440), detail: "Sent, waiting for the report.", urgent: false });
  return true;
}

/** A page as a picture: the words of the paper, drawn like a fax. */
export function sheet(id: string, page: number): string {
  const p = madeOf(id), esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;"), lines: string[] = p.pages[page].split("\n"), head = lines[0];
  const body = lines.slice(1).map((s, i) => `<text x="90" y="${178 + i * 25}" font-size="17"${/^[A-Z][A-Z ]{6,}$/.test(s) ? ' font-weight="700" letter-spacing="1"' : ""} xml:space="preserve">${esc(s)}</text>`).join("");
  return "data:image/svg+xml," + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="850" height="1100" viewBox="0 0 850 1100" font-family="Helvetica, Arial, sans-serif" fill="#23262e"><rect width="850" height="1100" fill="#fdfdfb"/>`
    + `<g font-family="Courier New, monospace" font-size="13" fill="#6b6f7a"><text x="40" y="34">FAX  ${esc(p.sender)}</text><text x="810" y="34" text-anchor="end">PAGE ${page + 1} OF ${p.pages.length}</text></g>`
    + `<g transform="rotate(-.35 425 550)"><text x="90" y="142" font-size="27" font-weight="700" letter-spacing=".5">${esc(head)}</text><line x1="90" x2="760" y1="156" y2="156" stroke="#23262e" stroke-width="2"/>${body}</g>`
    + `<text x="425" y="1072" text-anchor="middle" font-size="13" fill="#9a5b00">Made-up paper for the demo. Nobody on it exists.</text></svg>`);
}

const readOf = (d: Row): Row => madeOf(d.paper).read;
const sameName = (n: string[], p: Row) => [p, ...(p.corrections ?? [])].some((x: Row) => plain(n[0]) === plain(x.first_name) && plain(n[1]) === plain(x.last_name));
function differs(d: Row, p: Row, pages: number[]): string[] {
  const r = readOf(d), born = [p.dob, ...(p.corrections ?? []).map((c: Row) => c.dob)];
  const all = pages.map((i) => ({ i, q: r.pages[d.pages[i]] as Row })), named = all.some((x) => x.q.names.length), silent = all.filter((x) => !x.q.names.length).map((x) => x.i + 1);
  return [...all.flatMap(({ i, q }) => [...q.names.filter((n: string[]) => !sameName(n, p)).map((n: string[]) => `Page ${i + 1} names ${n[0]} ${n[1]}.`), ...q.dobs.filter((x: string) => !born.includes(x)).map((x: string) => `Page ${i + 1} gives the birthday ${us(x)}.`), ...q.odd.map((x: string) => `Page ${i + 1}: ${x}.`)]),
    ...(!named ? ["No patient's name could be read on this paper."] : silent.length ? [`${silent.length > 1 ? "Pages" : "Page"} ${silent.join(" and ")}: no patient's name could be read there. Is it about the same patient?`] : []),
    ...(named && !all.some((x) => x.q.dobs.length) ? ["It gives no birthday."] : [])];
}
function shown(db: Row, d: Row): Row {
  const p = madeOf(d.paper), r = p.read, who = r.who, some = who?.dob ? near(db.patients, who) : [], exact = some.filter((x) => x.dob === who.dob && sameName([who.first_name, who.last_name], x));
  const chart = (x: Row) => ({ patient_id: x.patient_id, first_name: x.first_name, last_name: x.last_name, dob: x.dob, phone: x.phone ?? null, sex: x.sex ?? null, why: x.why });
  const one = exact.length === 1 && some.filter((x) => x.dob === who.dob).length === 1 && !r.doubts.length ? chart(exact[0]) : null;
  const { pages: _pages, readable: _readable, doubts, ...rest } = r;
  return { document_id: d.document_id, received_at: d.received_at, way: p.way, sender: p.sender, pages: d.pages.length, unread_pages: [], note: null, rest: !!d.rest, again: null, ...rest, patient: one, near: some.slice(0, 5).map(chart), leave: [],
    why: one ? null : doubts.join(" ") || (!who ? "No patient’s name could be read on it." : !who.dob ? "It gives no birthday." : some.length > 1 ? "More than one chart may be meant." : some.length ? "The chart is not exactly the same." : null) };
}

/** The answers of /documents. Anything it refuses is thrown by `fail`. */
export function papers(db: Row, p: string[], q: URLSearchParams, method: string, body: Row, h: Help & { fail: (why: string, status: number, detail?: any) => never }): any {
  const all: Row[] = db.papers, waits = all.filter((d) => d.status === "waiting").sort((a, b) => a.received_at.localeCompare(b.received_at));
  if (!p[1]) return method === "GET" ? { papers: waits.map((d) => shown(db, d)), more: false, aside: all.filter((d) => d.status === "aside").length } : h.fail("This demo cannot take papers: use the made-up ones.", 422);
  if (p[1] === "aside") return all.filter((d) => d.status === "aside").map((d) => ({ document_id: d.document_id, received_at: d.received_at, way: madeOf(d.paper).way, sender: madeOf(d.paper).sender, reason: d.reason, decided_at: d.decided_at, pages: d.pages.length, by: "Fran Frontdesk" }));
  const d = all.find((x) => x.document_id === p[1]) ?? h.fail("paper not found", 404);
  if (p[2] === "pages") return { src: sheet(d.paper, d.pages[Number(p[3]) - 1]) };
  if (p[2] === "aside") { if (d.status !== (body.reason ? "waiting" : "aside")) h.fail("Somebody has dealt with this paper meanwhile. Look at the list again.", 409); Object.assign(d, body.reason ? { status: "aside", reason: body.reason, decided_at: h.now() } : { status: "waiting", reason: null }); return { status: d.status }; }
  if (d.status !== "waiting") h.fail("Somebody has dealt with this paper meanwhile. Look at the list again.", 409);
  const pid = q.get("patient_id") ?? body?.patient_id, pt = db.patients.find((x: Row) => x.patient_id === pid) ?? h.fail("patient not found", 404);
  const open = db.tasks.filter((t: Row) => t.patient_id === pid && ["referral", "order"].includes(t.kind) && t.status === "open" && t.role !== "provider" && !t.report_study_id);
  if (p[2] === "fit") return { differs: differs(d, pt, q.get("pages")!.split(",").map(Number)), open: open.map((t: Row) => ({ task_id: t.task_id, kind: t.kind, title: t.title, eye: t.eye, on: t.created_at.slice(0, 10) })) };
  const which: number[] = [...new Set<number>(body.pages)].sort((a, b) => a - b), bad = differs(d, pt, which).filter((x) => !(body.looked ?? []).includes(x));
  if (!which.length) h.fail("choose at least one page of this paper", 422);
  if (bad.length) h.fail("This paper does not surely belong to this chart. Nothing was filed.", 409, { code: "differs", differs: bad, message: "This paper does not surely belong to this chart. Nothing was filed. " + bad.join(" ") });
  const about = (body.about ?? "").trim(), doctor = (body.doctor ?? "").trim(), answered = body.answers ? open.find((t: Row) => t.task_id === body.answers) ?? h.fail("That referral or order was closed meanwhile. Nothing was filed: look at the patient again.", 409) : null;
  const title = answered?.title ?? ({ referral: "Referral", report: "Report", refill: "Refill request", insurer: "Insurer's letter", records: "Request for records", other: "Paper" } as Row)[body.kind] + (doctor && ["referral", "report"].includes(body.kind) ? ` from ${doctor}` : "") + (about ? `: ${about}` : "");
  const study = h.uid(), said: string[] = [], rest = d.pages.filter((_: number, i: number) => !which.includes(i));
  db.scans.push({ study_id: study, instance_id: h.uid(), file: "", sheets: which.map((i) => ({ instance_id: h.uid(), paper: d.paper, page: d.pages[i] })), patient_id: pid, encounter_id: null, kind: "outside_report", eye: answered?.eye ?? "NA", description: title.slice(0, 200), paper: body.kind, study_at: h.now(), created_at: h.now(), interpretation: null, reviewed_at: null, read_revision: null });
  Object.assign(d, { status: "filed", study_id: study, pages: which.map((i) => d.pages[i]) });
  if (rest.length) all.push({ document_id: h.uid(), paper: d.paper, pages: rest, status: "waiting", received_at: d.received_at, rest: true });
  let recall: string | null = null;
  if (answered) { Object.assign(answered, { status: "done", done_at: h.now(), report_study_id: study, resolution: "Its report came by fax." }); said.push(`It answers “${answered.title}”, which is closed now. The doctors have it to read.`); }
  else if (body.kind === "referral") {
    const words = doctor ? `Referred by ${doctor}` : "Referral"; recall = h.uid();
    db.recalls.push({ recall_id: recall, patient_id: pid, encounter_id: null, due_on: h.today(), reason: (words + (about ? `: ${about}` : "")).slice(0, 300), status: "due", created_at: h.now() }); said.push("The visit is on your list to book.");
    if (doctor && !pt.referring_name) { pt.referring_name = doctor; said.push(`${doctor} is on file as the referring doctor.`); }
  } else if (body.kind === "refill") { h.task(pid, "rx", `The pharmacy asks by fax for a refill: ${about || "see the paper under Images"}`, "provider", null); said.push("The doctors have the request on their list."); }
  else if (body.kind === "records") { h.task(pid, "clinical", "Records asked for", "frontdesk", "Check that the patient has agreed in writing, then make the copy."); said.push("Sending the records is a task on your list."); }
  else if (body.kind === "insurer") { h.task(pid, "insurance", "Insurer's letter" + (about ? `: ${about}` : ""), "frontdesk", null); said.push("Entering it is a task on your list."); }
  else said.push("The doctors have it to read.");
  if (rest.length) said.push(`The other ${rest.length === 1 ? "page waits" : `${rest.length} pages wait`} on the list.`);
  return { study_id: study, recall_id: recall, rest: rest.length, said: said.join(" ") };
}
