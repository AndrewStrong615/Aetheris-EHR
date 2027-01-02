"use client";
// One line of the Settings page: its name, its answer, and behind "Change" the boxes; or "Open", when it has a page of its own. What is missing stands in the closed line.
import { useEffect, useRef } from "react";
import { link } from "@/lib/api";
import { askBeforeLeaving } from "@/lib/keys";
import { TryAgain } from "@/components/TryAgain";

type Of = { id: string; name: string; says?: string | null | false; warn?: string | null | false; unsaved?: boolean; href?: string; lost?: string; again?: () => unknown; children?: React.ReactNode };
export function Setting({ id, name, says, warn, unsaved, href, lost, again, children }: Of) {
  const box = useRef<HTMLDetailsElement>(null);
  useEffect(() => {      // "/settings#hours" opens this line
    const look = () => { const d = box.current; if (d && location.hash === `#${id}`) { d.classList.add("atonce"); d.open = true; d.scrollIntoView({ block: "start" }); } };
    look(); addEventListener("hashchange", look); return () => removeEventListener("hashchange", look);
  }, [id]);
  const what = <span className="what"><h2>{name}</h2><span>{says || (!lost && "Loading...")}</span>{warn && <span className="warn">{warn}</span>}{unsaved && <b data-testid="unsaved">Not saved yet.</b>}</span>;
  return <div className="part" data-testid={`set-${id}`}>
    {href ? <div id={id} className="line">{what}<a className="word" href={link(href)} aria-label={`Open ${name}`}>Open</a></div>
      : <details id={id} ref={box} className="extras"><summary className="line">{what}<span className="word">Change<i className="tri" aria-hidden="true" /></span></summary><div className="more">{children}</div></details>}
    {lost && again && <TryAgain what={`${name}: this could not be loaded.`} err={lost} again={again} />}</div>;
}
/** Leaving asks while something typed here is not saved. */
export const useSaved = (unsaved: boolean, question: string) => useEffect(() => askBeforeLeaving(() => (unsaved ? question : "")) as () => void, [unsaved, question]);
