// Papers from outside (backend/app/documents.py): what the server says about each, and the words the front desk reads.
export type Kind = "referral" | "report" | "refill" | "insurer" | "records" | "other" | "outside";
export type Chart = { patient_id: string; first_name: string; last_name: string; dob: string; phone?: string | null; sex?: string | null; why?: string | null };
export type Paper = {
  document_id: string; received_at: string; way: "fax" | "scan"; sender: string | null; pages: number; /** pages nobody could read, counted from 0, like `leave` */ unread_pages: number[]; note: string | null;
  /** what is left of a paper whose other pages are filed */ rest: boolean; /** the same words were filed on that day */ again: string | null;
  who: { first_name: string; last_name: string; dob: string | null } | null; /** only when it is certain */ patient: Chart | null; near: Chart[]; why: string | null; /** pages that name somebody else */ leave: number[];
  kind: Kind | "ad" | null; urgent: boolean; doctor: string | null; reason: string | null; drug: string | null; from: string | null; phone: string | null; sex: string | null; member: string | null; insurance: string | null; words: string[] };
export type Papers = { papers: Paper[]; more: boolean; aside: number };
export type Aside = { document_id: string; received_at: string; way: "fax" | "scan"; sender: string | null; reason: string; decided_at: string; pages: number; by: string | null };

export const KINDS: Record<Kind, string> = { referral: "Referral", report: "Report or result", refill: "Refill request", insurer: "Insurer’s letter", records: "Request for records", other: "Something else", outside: "Record from another practice" };
export const pagesOf = (n: number) => `${n} page${n === 1 ? "" : "s"}`;
export const came = (d: { way: string; kind?: string | null; sender: string | null; pages: number }) => `${pagesOf(d.pages)} ${d.way === "fax" ? "by fax" : d.kind === "outside" ? "from a file" : "scanned"}${d.sender ? ` from ${d.sender}` : ""}`;
export const urgent = (d: Paper) => d.urgent || d.words.length > 0;
const cut = (s: string, n = 90) => (s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s);
/** One line of the list: what it is, who sent it, what it is about. */
export function line(d: Paper): string {
  if (d.kind === "ad") return "Looks like an advertisement";
  if (d.kind === "outside") return d.from ? `Record from ${cut(d.from, 60)}` : KINDS.outside;
  const who = d.kind === "referral" || d.kind === "report" ? d.doctor ?? d.from : d.from, about = d.kind === "refill" ? d.drug : d.kind === "referral" || d.kind === "report" ? d.reason : null;
  return `${d.kind ? KINDS[d.kind] : "A paper"}${who ? ` from ${who}` : ""}${about ? `: ${cut(about)}` : ""}`;
}
/** What the card's line about the content is filled with. */
export const aboutOf = (d: Paper, kind: Kind | "") => (kind === "refill" ? d.drug : kind === "referral" || kind === "report" ? d.reason : kind === "insurer" ? null : null) ?? "";
/** What the press does besides, said before it. */
export const THEN: Record<Kind, string> = { referral: "The visit goes on your list to book.", report: "The doctors get it to read.", refill: "The doctors get the request to answer.", insurer: "Entering it becomes a task on your list.",
  records: "Sending the records becomes a task on your list.", other: "The doctors get it to read.",
  outside: "Its allergies, medicines and diagnoses wait beside the patient’s own until the technician or the doctor has looked at them." };
/** "first, second and third" */
export const listed = (x: number[]) => x.map((n) => n + 1).join(", ").replace(/, (\d+)$/, " and $1");
