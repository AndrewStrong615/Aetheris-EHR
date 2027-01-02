"use client";
// What is typed and not saved on the surgery page: one place, so that leaving the page, opening another operation and closing a form all ask the same question.
import { useMemo } from "react";
import { askBeforeLeaving } from "@/lib/keys";

const open = new Map<string, string>();
if (typeof window !== "undefined") askBeforeLeaving(() => [...open.values()].find(Boolean) ?? "");
/** mark(part, question): "" = nothing to lose. ask(): true = nothing is typed, or it may be lost. */
export const useUnsaved = () => useMemo(() => ({
  mark: (part: string, question: string) => { if (question) open.set(part, question); else open.delete(part); },
  ask: () => { const q = [...open.values()].find(Boolean); if (!q || confirm(q)) { open.clear(); return true; } return false; },
}), []);
