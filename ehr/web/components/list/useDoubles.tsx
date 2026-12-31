"use client";
// Two charts that may be one person: allergies on one are not seen on the other (GET /chart-doubles, only for those who may join charts).
import { useEffect, useState } from "react";
import { api, errText, go } from "@/lib/api";
import { Who, type Patient } from "@/components/PatientPicker";
import { TryAgain } from "@/components/TryAgain";
import { nameOf, type Item, type Source } from "./Rows";

export function useDoubles(on: boolean): Source {
  const [pairs, setPairs] = useState<[Patient, Patient][] | null>(null), [lost, setLost] = useState("");   // lost: why they could not be loaded
  const load = () => api("/chart-doubles").then((x) => { setPairs(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => { if (on) void load(); }, []);
  return {
    // of two charts, so it is a row of its own, not one of either patient's. No day: it stands behind what has one
    items: (pairs ?? []).map(([a, b]): Item => ({ key: `charts ${a.patient_id} ${b.patient_id}`, pid: null, p: null, name: nameOf(a), testid: "doubles", group: "away", rank: 1, at: "", what: "two charts, one person?",
      line: <><span className="what">Two charts, one person? Allergies on one are not seen on the other.</span><span className="sub2"><Who p={a} /></span><span className="sub2"><Who p={b} /></span></>,
      act: { label: "Compare", aria: `Compare the two charts of ${nameOf(a)}`, run: () => go(`/join?a=${a.patient_id}&b=${b.patient_id}`) } })),
    busy: false, ready: !on || pairs !== null || !!lost, lost: !!lost, head: on && <TryAgain what="Could not check for patients with two charts." err={lost} again={load} /> };
}
