"use client";
// "Go to her insurance": finds a part of the page by the heading that stands on it, opens what is folded around it, brings it into sight and marks it for a moment. It presses nothing.
import type { Part } from "./talk";

const text = (e: Element) => (e.getAttribute("aria-label") ?? e.textContent ?? "").replace(/\s+/g, " ").trim();
const shown = (e: Element) => { for (let d = e.parentElement; d; d = d.parentElement) if (d instanceof HTMLElement && getComputedStyle(d).display === "none") return false; return e.getClientRects().length > 0 || !!e.closest("details:not([open])"); };
/** On the patient list the first row about it. Else headings first, then the names of sections, then buttons ("Edit details"). */
function look(find: RegExp): HTMLElement | null {
  for (const e of document.querySelectorAll<HTMLElement>(".qlist.one .li")) if (find.test(e.dataset.what ?? "")) return e;
  for (const q of ["main h1, main h2, main h3, main h4, main summary", "main section[aria-label], main [role=region][aria-label]", ".topbar button, .topbar a"])
    for (const e of document.querySelectorAll<HTMLElement>(q)) if (!e.closest(".asstbar, .helper, .cmd, [aria-modal=true]") && shown(e) && find.test(text(e))) return e;
  return null;
}
/** The page may still be loading: it is looked for again for a few seconds. False: this page has no such part. */
export async function showPart(p: Part, ms = 8000): Promise<boolean> {
  const end = Date.now() + ms; let e = look(p.find);
  while (!e && Date.now() < end) { await new Promise((r) => setTimeout(r, 150)); e = look(p.find); }
  if (!e) return false;
  for (let d = e.closest("details"); d; d = d.parentElement?.closest("details") ?? null) { d.classList.add("atonce"); d.open = true; }      // at once, without the unfolding: what is still growing cannot be brought into sight
  await new Promise((r) => requestAnimationFrame(() => r(0)));
  const box = (e.matches(".li") ? e : e.tagName === "SUMMARY" ? e.parentElement! : e.closest<HTMLElement>("section, .box, details") ?? e), own = box === e || e.tagName === "SUMMARY" || box.querySelector("h1, h2, h3, h4, summary") === e, mark = !own || box.getBoundingClientRect().height > innerHeight * 1.5 ? e : box;      // "Closed days" stands inside the box "Opening hours": then its own heading is shown
  mark.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  mark.classList.add("hereitis"); setTimeout(() => mark.classList.remove("hereitis"), 2600);
  return true;
}
/** Presses what stands on the assistant's own card, never anything else of the page. n: which row; none: the main button. Gives back what is missing if it cannot be pressed yet. */
export function pressCard(n?: number): "done" | "none" | string {
  const card = document.querySelector("[data-testid=cmd]"); if (!card) return "none";
  const rows = [...card.querySelectorAll<HTMLButtonElement>(".people button")], b = n === undefined ? (rows.length ? (rows.length === 1 ? rows[0] : null) : card.querySelector<HTMLButtonElement>(".acts button.primary")) : rows.at(n < 0 ? n : n - 1) ?? null;
  if (!b) return "none"; if (b.disabled) return b.textContent?.trim() || "One moment, please."; b.click(); return "done";
}
export const pressEye = (eye: string) => { const all = [...document.querySelectorAll<HTMLButtonElement>(`[data-testid=cmd] [data-testid=cmd-eye-${eye}]`)]; if (all.length !== 1) return false; all[0].click(); return true; };
