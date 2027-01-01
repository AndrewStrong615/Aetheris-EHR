// The Claims page in plain words (app/claims/page.tsx): what one claim needs, said in a sentence, and the ONE next step. Everything else stands in the row once it is open.
// Pure: no request, no page. The server decides again at every press; this only chooses what is offered first. Every warning the server gives about a claim is in `say` or `also`, never only in the opened row.
import { usd } from "@/components/Account";
import { dateWords } from "@/lib/time";

export type Act = "approve" | "separate" | "drug" | "price" | "prices" | "bill" | "edit" | "wait" | "resubmit" | "remit" | "chart" | "answer" | "note" | "history"      // a first insurer's claim
  | "send" | "close";                                                                                                                                                // a second insurer's
export type Look = { /** you: a person here acts; other: somebody else does; "": nobody has to */ who: "you" | "other" | ""; say: string; also: string[]; act?: Act; label?: string; menu: [Act, string][] };

// Why an insurer said no: the national reason codes (X12 CARC) that an eye clinic sees most. The code itself always stands behind the words.
const NO: Record<string, string> = {
  "4": "the modifier does not fit the code", "11": "the diagnosis does not fit what was done", "15": "the approval number is missing or wrong", "16": "something on the claim is missing or wrong",
  "18": "they have this claim already", "22": "another insurer has to pay first", "26": "the visit was before the insurance began", "27": "the insurance had ended before the visit", "29": "it came too late for them",
  "31": "they do not know this patient under this member number", "50": "they do not see why it was medically needed", "96": "they do not cover this", "97": "it is part of something they paid already",
  "109": "it belongs to another insurer", "119": "the yearly limit is used up", "151": "they think it was done too often", "197": "they wanted to approve it beforehand, and have no approval", "198": "it was more than they approved",
  "204": "this plan does not cover it", "252": "they want to see records first",
};
export const whyDenied = (code?: string | null) => { const why = NO[/(\d+)$/.exec(code ?? "")?.[1] ?? ""]; return !code ? "no reason given" : why ? `${why} (${code})` : `reason ${code}`; };

const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) + (/[.?!]$/.test(s) ? "" : ".") : "");
export const takenBack = (c: any) => c.frequency_code === "8" && c.clearinghouse_status === "paid";
export const CORRECTABLE = ["review", "rejected", "error", "denied", "paid"];
// The exam beside a procedure (backend scribe.EXAM_SEPARATE): the modifier it lacks, or "" once it is there.
export const separate = (r: any, x: string) => { const m = /add modifier (25|57)/.exec(x)?.[1] ?? ""; return (r.cpt_codes ?? []).some((c: any) => c.modifiers.includes(m)) ? "" : m; };
const over = (r: any, x: string) => (!r.no_insurer && x.startsWith("no insurance on file")) || (x.includes("add modifier") && !separate(r, x));
const MEMBER = /(^|:)164\b/;      // the code alone, as MEMBER in backend/app/bill_agent.py
const sum = (found?: string | null) => (found?.startsWith("sum: ") ? `The insurer's answer does not add up: ${found.slice(5)}. Nothing was recorded.` : "");

export const STATUS: Record<string, [string, string?]> = { review: ["not sent yet", "warn"], pending: ["going out"], queued: ["going out"], submitting: ["being sent"], submitted: ["with the insurer"], accepted: ["with the insurer"], forwarded: ["with the insurer"],
  paid: ["paid", "ok"], denied: ["denied", "bad"], rejected: ["not accepted", "bad"], error: ["not sure it arrived", "bad"], closed: ["closed"] };
export const pill = (r: any): [string, string?] => (r.self_pay_amount != null ? ["patient billed"] : r.closed_at && r.clearinghouse_status !== "paid" ? ["closed"] : takenBack(r) ? ["taken back"] : STATUS[r.clearinghouse_status ?? r.status] ?? [r.clearinghouse_status ?? r.status]);

/** A claim to the first insurer. `me`: biller, admin or provider. */
export function claimLook(r: any, me: string): Look {
  const s = r.clearinghouse_status, open = !r.closed_at, todo = (open && r.to_do) || [], waits = r.waiting_for_confirmation ?? [], also: string[] = [];
  const reasons = (r.review_reasons ?? []).filter((x: string) => !over(r, x)), mod = s === "review" && open ? reasons.map((x: string) => separate(r, x)).find(Boolean) : undefined;
  if (me === "provider") return { who: r.can_answer ? "you" : "", say: r.can_answer ? `Does the visit support ${waits.join(", ")}?` : said(r), also, act: r.can_answer ? "answer" : undefined, label: "Answer", menu: [["history", "History and codes"]] };

  const sent = ["submitted", "accepted"].includes(s), priced = !todo.some((x: any) => x.kind !== "approval"), none = r.no_insurer && ["review", "rejected", "error"].includes(s) && (r.frequency_code ?? "1") === "1" && open;
  const can: [Act, string][] = [];
  if (s === "review" && open && !waits.length && priced) can.push(["approve", "Approve and send"]);
  if (todo.some((x: any) => x.kind === "drug")) can.push(["drug", "Answer"]);
  if (todo.some((x: any) => x.kind === "price")) can.push(me === "admin" ? ["price", "Enter the price"] : ["prices", "See the price list"]);
  if (none) can.push(["bill", "Bill the patient…"]);
  if (sent) can.push(["remit", "Read the insurer's answer"]);
  if (["rejected", "error"].includes(s) && r.paid_amount == null && open) can.push(["resubmit", "Send again"]);
  if (r.late && open) can.push(["wait", "Still waiting…"]);
  if (r.late || CORRECTABLE.includes(s)) can.push(["edit", takenBack(r) ? "Bill again" : !open ? "Correct" : s === "paid" ? "Correct or take back" : "Correct or close"]);
  if (s === "review" && open && me === "admin") can.push(["note", "Open the visit"]);
  can.push(["history", "History and codes"]);

  const first = (who: "you" | "other", say: string, act?: Act, label?: string): Look => ({ who, say, also, act, label: label ?? can.find(([a]) => a === act)?.[1], menu: can.filter(([a]) => a !== act) });
  if (r.frequency_code === "8" && open && !takenBack(r)) also.push(`Takes a paid claim back: ${r.correction_reason}`);
  else if (r.correction_reason && open) also.push(`Corrected: ${r.correction_reason}`);
  if (r.attention && s !== "accepted" && s !== "submitted" && r.status_detail && s !== "denied") also.push(r.status_detail);
  const sentences = [...todo.map((x: any) => (x.kind === "price" ? `No price for ${x.code} (${x.words}).` : x.kind === "approval" ? cap(x.words) : `${x.given ? `How is ${x.given} billed?` : "Which drug was injected?"} ${cap(x.why.replace(/([?!])\./g, "$1"))}`)), ...reasons.map(cap)];
  const rest = (k: number) => also.unshift(...sentences.filter((_, i) => i !== k));

  if (!r.attention) return { who: "", say: said(r), also, menu: can };
  if (r.found?.startsWith("sum: ")) return first("you", `${sum(r.found)} Call them, or:`, "remit", "Record it as it is");
  if (s === "review") {
    const d = todo.findIndex((x: any) => x.kind === "drug"), wait = `Waiting for ${r.provider_name} to confirm ${waits.join(", ")}.`;
    if (waits.length && d < 0) { rest(-1); return first("other", wait); }
    if (waits.length) sentences.push(wait);      // a question for the biller can be answered meanwhile
    const p = todo.findIndex((x: any) => x.kind === "price");
    if (d >= 0) { rest(d); return first("you", sentences[d], "drug"); }
    if (p >= 0) { rest(p); return me === "admin" ? first("you", sentences[p], "price") : first("other", `${sentences[p]} Your administrator enters it.`); }
    const n = reasons.findIndex((x: string) => x.startsWith("no insurance on file"));
    if (none && n >= 0) { rest(todo.length + n); return first("you", sentences[todo.length + n], "bill"); }
    if (mod) { const k = todo.length + reasons.findIndex((x: string) => separate(r, x)); rest(k); return first("you", `${sentences[k]} Ask ${r.provider_name}.`, "separate", `It was separate: add ${mod}`); }
    if (sentences.length) { rest(0); return first("you", sentences[0], "approve"); }
    return first("you", "Complete now: check the codes and send it.", "approve");
  }
  if (r.stuck) return first("you", "Not sent for more than a day. Ask your administrator whether the billing worker is running.");
  if (s === "denied") return first("you", `Denied: ${whyDenied(r.denial_code)}.`, "edit");
  if (s === "rejected") {
    if (none) return first("you", "Not accepted, and the chart names no insurer now.", "bill");
    return MEMBER.test(r.ack_277ca ?? "") ? first("you", "The member number was not accepted. Correct it on the patient's chart, then send the claim again.", "chart", "Open the chart") : first("you", `Not accepted${r.ack_277ca ? `: ${r.ack_277ca}` : ""}.`, "edit");
  }
  if (s === "error") return first("you", `Not sure whether it arrived${r.last_error ? ` (${r.last_error})` : ""}. Ask the clearinghouse. If they do not have it, send it again.`, "resubmit");
  if (r.found === "unknown") return first("you", "The insurer says it has no such claim.", "edit");
  if (r.overdue) { if (r.check_on && r.status_detail) also.push(r.status_detail); return first("you", `No answer from the insurer${r.submitted_at ? ` since ${dateWords(r.submitted_at.slice(0, 10))}` : ""}: ask them.`, "wait"); }
  return { who: "you", say: said(r), also, menu: can };
}

/** How a claim stands that needs nobody. */
function said(r: any): string {
  const s = r.clearinghouse_status;
  if (r.closed_at && s !== "paid") return r.self_pay_amount != null ? `Billed to the patient, ${usd(r.self_pay_amount)}: ${r.closed_reason}` : `Closed: ${r.closed_reason}`;
  if (takenBack(r)) return "The insurer took its payment back.";
  if (s === "paid") return `Paid ${usd(r.paid_amount)}, ${r.second_status && r.second_status !== "closed" ? "left" : "patient owes"} ${usd(r.patient_responsibility)}${r.second_status === "paid" ? ", then the second insurer paid" : r.second_status && r.second_status !== "closed" ? " for the second insurer" : ""}.`;
  if (s === "denied") return `Denied: ${whyDenied(r.denial_code)}.`;
  if (["submitted", "accepted"].includes(s)) return r.check_on ? `The insurer is working on it. Looked at again on ${dateWords(r.check_on)}.` : `Sent${r.submitted_at ? ` ${dateWords(r.submitted_at.slice(0, 10))}` : ""}. No answer yet.`;
  if (["pending", "queued", "submitting"].includes(s)) return "Goes out by itself.";
  return s === "review" ? "Not sent yet." : s === "rejected" ? "Not accepted." : "Not sure whether it arrived.";
}

/** Also one whose first insurer's claim was corrected or taken back since, or that was sent again: nothing hangs on it any more. */
export const settled = (s: any) => ["paid", "closed"].includes(s.status) || !s.stands;

/** What the first insurer left, asked from the second one (backend/app/second_claims.py). */
export function secondLook(s: any): Look {
  const stuck = s.stands && (["review", "rejected", "error", "denied"].includes(s.status) || s.late), left = usd(s.first_left), also: string[] = s.status_detail && s.status !== "denied" ? [s.status_detail] : [], can: [Act, string][] = [];
  if (stuck) can.push(["send", s.status === "review" ? `Send to ${s.payer_id}` : "Send again"]);
  if (s.undecided && !["pending", "submitting"].includes(s.status)) can.push(["remit", "Read the insurer's answer"]);
  if (stuck || (s.stands && settled(s))) can.push(["close", stuck ? "Bill the patient…" : "Change what the patient owes…"]);
  if (s.stands && s.status === "closed") can.push(["send", "Send after all"]);
  const first = (who: Look["who"], say: string, act?: Act, label?: string): Look => ({ who, say, also, act, label: label ?? can.find(([a]) => a === act)?.[1], menu: can.filter(([a]) => a !== act) });
  const who = s.attention ? "you" : "", none: Look["who"] = "";
  if (!s.stands) return first(none, s.superseded_at ? "Sent again, or changed by hand, since." : "Outdated: the first insurer's claim was corrected or taken back since.");
  if (s.found) return first(who, `${sum(s.found)} Call them, or:`, "remit", "Record it as it is");
  if (s.stuck) return first(who, "Not sent for more than a day. Ask your administrator whether the billing worker is running.");
  if (s.status === "review") return first(who, `Look at it before ${s.payer_id} is asked for the ${left} the first insurer left.`, "send");
  if (s.status === "denied") return first(who, `${s.payer_id} denied the ${left} the first insurer left: ${whyDenied(s.denial_code)}.`, "close");
  if (s.status === "rejected") return first(who, `${s.payer_id} did not accept the claim for the ${left} the first insurer left.`, "send");
  if (s.status === "error") return first(who, `Not sure whether the claim reached ${s.payer_id}. Ask the clearinghouse. If they do not have it, send it again.`, "send");
  if (s.late) return first(who, `No answer from ${s.payer_id} for more than 30 days: ask them.`, "send");
  if (s.status === "paid") return first(none, `${s.payer_id} paid ${usd(s.paid_amount)}, patient owes ${usd(s.patient_responsibility)}.`);
  if (s.status === "closed") return first(none, `Closed: patient owes ${usd(s.patient_responsibility)}.`);
  return first(none, s.status === "forwarded" ? `The first insurer passed the rest (${left}) on to ${s.payer_id} itself. No answer yet.` : ["pending", "submitting"].includes(s.status) ? `The rest (${left}) goes to ${s.payer_id} by itself.` : `${s.payer_id} has been asked for the rest (${left}). No answer yet.`);
}
