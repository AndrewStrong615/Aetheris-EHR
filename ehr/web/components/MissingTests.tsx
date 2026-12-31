"use client";
// Tests this patient has had none of for a long time (backend/app/missing_tests.py), told to the technician before the doctor comes in, so that one can still be done today.
// It says what is on file and never that a test is due: whether it is done today, the doctor decides. No button, nothing is ordered here.
import { useEffect, useRef, useState } from "react";
import { api, errText } from "@/lib/api";
import { whenFree } from "@/lib/urgent";
import { TryAgain } from "@/components/TryAgain";

export type Missing = { text: string; why: string };

/** On the intake page. `turn`: read again whenever it changes (something was saved, a scan was added). `drops`: dilating drops were given. */
export function MissingTests({ id, turn, drops }: { id: string; turn: number; drops: boolean }) {
  const [tests, setTests] = useState<Missing[]>([]), [lost, setLost] = useState(""), seq = useRef(0);
  const load = () => {
    const n = ++seq.current;      // the newest answer counts
    return api<{ tests: Missing[] }>(`/encounters/${id}/missing-tests`, { background: true })
      .then((r) => whenFree(() => { if (n === seq.current) { setTests(r.tests); setLost(""); } }))
      .catch((x) => whenFree(() => { if (n === seq.current) setLost(errText(x)); }));
  };
  useEffect(() => { void load(); return () => { seq.current++; }; }, [id, turn]);
  return <>
    {tests.length > 0 && <div className="callout" style={{ marginBottom: 14 }} data-testid="missing-tests">
      <b>No recent test here. Ask the doctor whether to do {tests.length > 1 ? "one of these" : "it"} today{drops ? "" : ", before dilating drops"}.</b>
      {tests.map((t) => <div key={t.why + t.text}>{t.text} <span className="src">{t.why}</span></div>)}
    </div>}
    <TryAgain what="Could not check for missing tests." err={lost} again={load} />
  </>;
}
