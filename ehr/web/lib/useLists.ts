"use client";
// The menu (components/Shell.tsx) reads every list of the role again every 20 seconds, for its one number. The patient list hears the same answers instead of asking twice.
import { useEffect, useRef } from "react";
import { whenFree } from "@/lib/urgent";

const LISTS = "aetheris:lists";
export const tellLists = (list: string, rows: any) => dispatchEvent(new CustomEvent(LISTS, { detail: { list, rows } }));
/** `use` is called with every new answer about this list, once no finger is down. The function that comes back says "I have just read it myself": for 3 seconds an answer
 *  the menu asked for earlier must not bring back what was closed meanwhile. */
export function useLists(list: string, use: (rows: any[]) => void) {
  const now = useRef(use), own = useRef(0); now.current = use;
  useEffect(() => {
    const f = (e: Event) => { const x = (e as CustomEvent).detail; if (x.list === list && Date.now() - own.current > 3000) whenFree(() => now.current(x.rows)); };
    addEventListener(LISTS, f); return () => removeEventListener(LISTS, f);
  }, [list]);
  return () => { own.current = Date.now(); };
}
