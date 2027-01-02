"use client";
// What a part of a page says when it could not be loaded, after api() has already asked again by itself: what is missing, why, and one button that
// loads this part only. For reads only: a save has rules of its own for a lost answer. A press only, never by itself: that would count as somebody
// working at a screen nobody looks at, and keep its session alive.
// One press asks for EVERYTHING on the page that did not load: when the wireless was gone, the patient list had sixteen of these, one press each.
// Keep it in the page also while there is nothing to say (err = ""): it then shows nothing.
import { useEffect, useRef, useState } from "react";

const failed = new Set<() => void>();      // the parts of this page that stand there as "did not load"

export function TryAgain({ what, err, again }: { what: string; err: string; again: () => unknown }) {
  const [busy, setBusy] = useState(false);
  const press = async () => { if (busy) return; setBusy(true); try { await again(); } finally { setBusy(false); } };
  const ask = useRef(press); ask.current = press;
  useEffect(() => { if (!err) return; const mine = () => void ask.current(); failed.add(mine); return () => { failed.delete(mine); }; }, [err]);
  // not disabled while it asks: a button that is switched off under the finger loses the keyboard's place
  return err ? <p className="bad" role="alert" data-testid="try-again">{what} {err} <button type="button" className="mini" onClick={() => [...failed].forEach((f) => f())}>{busy ? "Trying…" : "Try again"}</button></p> : null;
}
