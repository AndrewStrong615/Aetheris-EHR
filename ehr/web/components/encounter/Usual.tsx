"use client";
// This doctor's own words while they write (backend/app/usual.py): a list at the box that has the cursor, like any search box has one. Nothing stands on the page before, nothing is
// chosen in advance (Enter does what it always does until the arrow keys have picked a line), and a press only writes the words, as if they had been typed.
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { usualChoices } from "@/lib/encounter/adapter";
import type { Offer, Usual } from "@/lib/encounter/usual";

/** Asked for once per page, when a box that can use it gets the cursor. Without an answer the boxes are what they were. */
export function useUsual() {
  const [usual, setUsual] = useState<Usual | null>(null), asked = useRef(false), here = useRef(true);
  useEffect(() => { here.current = true; return () => { here.current = false; }; }, []);
  const ask = () => { if (asked.current) return; asked.current = true; usualChoices().then((u) => { if (here.current) setUsual(u); }).catch(() => { asked.current = false; }); };
  return { usual, ask };
}

/** Whose words these are. In the public demo most of the notes behind them are made up (lib/demo_usual.ts), and the page says so. */
const DEMO = process.env.NEXT_PUBLIC_DEMO === "1";
export const OFTEN = DEMO ? "You often write (made-up notes)" : "You often write";
export const from = (n: number) => `In ${DEMO ? "made-up" : "your"} signed notes of ${n} patients in the last year`;

/** The list for one box. Spread `on` over the element around the box and put `menu` in it; `aria` goes on the box itself. `range`: which part of the text a line takes the place of.
 *  `empty`: the list also opens when the cursor comes into the box, before anything is typed. */
export function useSuggest(offers: Offer[], range: (text: string) => [number, number], ask: () => void, empty = false) {
  const id = useId(), list = useRef<HTMLDivElement>(null), [open, setOpen] = useState(false), [at, setAt] = useState(-1), [up, setUp] = useState(false), since = useRef(0);
  const what = offers.map((o) => o.say).join("\n"), shown = open && offers.length > 0;
  useEffect(() => { setAt(-1); since.current = Date.now(); }, [what, shown]);
  // below the box, or above it where the bar at the bottom of the page would lie over it
  useLayoutEffect(() => {
    const el = list.current, box = el?.parentElement?.querySelector("textarea"); if (!shown || !el || !box) return;
    const edge = Math.min(innerHeight, ...[...document.querySelectorAll<HTMLElement>(".actions, .askrow, .side")].map((x) => x.getBoundingClientRect()).filter((r) => r.height && r.top > innerHeight / 2).map((r) => r.top));
    const b = box.getBoundingClientRect(); setUp(b.bottom + el.offsetHeight + 12 > edge && b.top > el.offsetHeight + 80);
  }, [shown, what]);
  /** As typed: the cursor stands behind the words, and undo brings back what was there. */
  const take = (i: number) => {
    const box = list.current?.parentElement?.querySelector("textarea"); if (!box) return;
    const [a, b] = range(box.value); box.focus(); box.setSelectionRange(a, b); document.execCommand("insertText", false, offers[i].say); setOpen(false);
  };
  const stop = (e: React.KeyboardEvent) => { e.preventDefault(); e.stopPropagation(); };
  return {
    aria: { "aria-autocomplete": "list" as const, ...(shown && { "aria-controls": id, "aria-activedescendant": at >= 0 ? `${id}-${at}` : undefined }) },
    on: {
      onFocus: () => { ask(); if (empty) setOpen(true); }, onBlur: () => setOpen(false), onInput: () => { setOpen(true); setAt(-1); },
      onKeyDownCapture: (e: React.KeyboardEvent) => {
        if (!shown || e.nativeEvent.isComposing) return;
        if (e.key === "ArrowDown" || (e.key === "ArrowUp" && at >= 0)) { stop(e); setAt((n) => Math.min(offers.length - 1, n + (e.key === "ArrowDown" ? 1 : -1))); }
        else if (e.key === "Enter" && at >= 0) { stop(e); if (!e.repeat) take(at); }
        else if (e.key === "Escape") { stop(e); setOpen(false); }
        else if (/^(Arrow(Left|Right)|Home|End)$/.test(e.key)) setOpen(false);      // the cursor goes elsewhere
      },
    },
    menu: shown ? <div ref={list} className={"usual" + (up ? " up" : "")} role="listbox" id={id} aria-label={OFTEN} data-testid="usual">
      <div className="small muted" role="presentation">{OFTEN}</div>
      {offers.map((o, i) => <div key={o.say} id={`${id}-${i}`} role="option" aria-selected={i === at} className={i === at ? "on" : ""} title={from(o.patients)}
        onPointerDown={(e) => e.preventDefault() /* the cursor stays in the box */} onMouseDown={(e) => e.preventDefault()} onClick={() => { if (Date.now() - since.current > 400) take(i); }}>{o.say}</div>)}
    </div> : null,
  };
}
