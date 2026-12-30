"use client";
// The reading model beside the assistant's box (lib/assistant/reader.ts): the offer to load it onto this device, how far that is, and how the last words were read.
import { MenuItem } from "../encounter/Menu";
import { readAs, settle, turnOff, turnOn, useReader } from "@/lib/assistant/useReader";

/** again: the words that were not understood, once more now that there is a model. */
export function ReaderLine({ again }: { again: (words: string) => void }) {
  const r = useReader();
  if (r.is === "loading") return <p className="muted small" role="status" data-testid="reader-loading">Loading the language model onto this device: {Math.round(r.progress)}% of {r.mb} MB, only this once. You can go on meanwhile.</p>;
  if (r.is === "failed") return <p className="warn small" role="status" data-testid="reader-failed">The language model could not be loaded on this device. Everything else works as before. <button className="mini" onClick={turnOn}>Try again</button> <button className="mini" onClick={turnOff}>Leave it off</button></p>;
  if (r.missed) return <p className="small" role="status" data-testid="reader-offer"><button className="mini" onClick={() => { const w = r.missed; turnOn(); again(w); }} data-testid="reader-on">Understand free wording</button> Loads our own small AI model onto this device once ({r.mb} MB). What you say stays on this device.</p>;
  if (r.offer) return <section className="cmd" data-testid="reader-offered"><p className="ans" role="status">Did you mean: “{r.offer.say}”?</p><p className="acts"><button onClick={() => settle(true)} data-testid="reader-yes">Yes</button><button onClick={() => settle(false)} data-testid="reader-no">No</button></p></section>;
  if (r.as) return <p className="small" role="status" data-testid="reader-as">Understood as: “{r.as.say}”</p>;
  return null;
}
/** In the assistant's menu. */
export const ReaderItem = () => { const r = useReader(); return r.device ? <MenuItem onClick={r.chosen ? () => { turnOff(); readAs(null); } : turnOn} hint={r.chosen ? "On. It runs on this device" : `Our own small AI, on this device (${r.mb} MB once)`} data-testid="reader-item">{r.chosen ? "Turn off free wording" : "Understand free wording"}</MenuItem> : null; };
