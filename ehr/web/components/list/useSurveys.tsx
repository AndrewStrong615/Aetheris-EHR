"use client";
// What patients answered after a visit (GET /surveys), when a person has to read it: a poor visit, or words that are not plain praise. One row until the front desk has dealt with it.
// Eyes that got worse and words that are known to be bad are on the doctors' call list by themselves (backend/app/feedback.py).
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText } from "@/lib/api";
import { answered } from "@/lib/feedback";
import { dateWords, minsSince, span } from "@/lib/time";
import { TryAgain } from "@/components/TryAgain";
import { type Act, type Item, type Source, Say } from "./Rows";

const LOOK = 60_000;
type Row = { survey_id: string; patient_id: string; first_name: string; last_name: string; dob: string; phone: string | null; answered_at: string; rating: number | null; worse: boolean | null; words: string | null; answers: number; doctors: boolean; sent_to: string; other_phone: boolean; date_of_service: string; provider: string };
const short = (s: string) => (s.length > 90 ? s.slice(0, 88) + "…" : s);

export function useSurveys(on: boolean): Source {
  const [rows, setRows] = useState<Row[] | null>(null), [lost, setLost] = useState(""), [saving, setSaving] = useState(false), [msg, setMsg] = useState<{ text: string; cls: string } | null>(null), turn = useRef(0);
  const load = (background = false) => { const n = ++turn.current; return api<Row[]>("/surveys", { background }).then((r) => { if (n === turn.current) { setRows(r); setLost(""); } }).catch((x) => { if (n === turn.current) setLost(errText(x)); }); };
  useEffect(() => {
    if (!on) return;
    void load(); const back = () => void load(true), t = setInterval(back, LOOK);
    addEventListener("focus", back); return () => { clearInterval(t); removeEventListener("focus", back); };
  }, [on]);
  const press = async (x: Row, what: "over" | "doctors", said: string) => {
    if (saving) return; setSaving(true); setMsg(null);
    try { await api(`/surveys/${x.survey_id}/${what}`, { body: { answers: x.answers } }); setMsg({ text: said, cls: "ok" }); } catch (e) { setMsg({ text: errText(e), cls: "bad" }); }
    await load(); setSaving(false);
  };
  return { items: (rows ?? []).map((x): Item => {
    const who = `${x.first_name} ${x.last_name}`, mins = minsSince(x.answered_at)!;
    const over: Act = { label: "Dealt with", aria: `The answer of ${who} is dealt with`, off: saving, run: () => press(x, "over", `${who}: done. The answer stays in the report.`) };
    return { key: `survey ${x.survey_id}`, pid: x.patient_id, p: x, testid: "survey-row", group: "away", rank: 1, at: x.answered_at, time: mins < 1440 ? span(mins) : `${Math.floor(mins / 1440)} d`, what: `about the visit: ${x.words ? `“${short(x.words)}”` : answered(x)}`,
      line: <><span className="what said">After the visit on {dateWords(x.date_of_service)} with {x.provider}: {answered(x)}{x.words && <>. “{x.words}”</>}</span>{x.doctors && <span className="sub2">The doctors have this, too.</span>}{x.other_phone && <span className="sub2">The link went to {x.sent_to.replace(/(...)(...)(....)/, "$1-$2-$3")}, another number than on the chart: ask who wrote.</span>}<span className="sub2">Call them: {x.phone ?? "no phone on file"}</span></>,
      act: over, menu: x.doctors || DEMO ? [] : [{ label: "Ask the doctors", aria: `Show the doctors what ${who} answered`, off: saving, run: () => press(x, "doctors", `The doctors see what ${who} answered. Tell one yourself as well if it cannot wait.`) }] };
  }), busy: saving, ready: !on || rows !== null || !!lost, lost: !!lost, head: on && <><Say m={msg} /><TryAgain what="Could not check what patients answered after their visits." err={lost} again={() => load()} /></> };
}
