"use client";
// What the drug stock asks the technician afterwards (GET /stock/open), on the patient's own row: which box a signed injection came from, and what became of a dose that is not in the signed note.
import { useEffect, useState } from "react";
import { api, errText, link } from "@/lib/api";
import { EYE } from "@/components/Shell";
import { TryAgain } from "@/components/TryAgain";
import { dateWords } from "@/lib/time";
import { nameOf, type Act, type Item, type Source, Say } from "./Rows";

export function useStock(on: boolean): Source & { foot: React.ReactNode } {
  const [all, setAll] = useState(""), [d, setD] = useState<{ boxes: any[]; unused: any[]; news: string[] } | null>(null), [lost, setLost] = useState(""), [busy, setBusy] = useState(false), [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const load = (background = false) => api("/stock/open", { background }).then((x) => { setD(x); setLost(""); }).catch((x) => { if (!background) setLost(errText(x)); });
  useEffect(() => { if (!on) return; void load(); const back = () => void load(true); addEventListener("focus", back); return () => removeEventListener("focus", back); }, []);
  const say = (label: string, path: string, body: object, text: string): Act => ({ label, off: busy, run: async () => {
    setBusy(true); setMsg(null);
    try { await api(path, { body }); setMsg({ text, cls: "ok" }); } catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    await load(); setBusy(false);
  } });
  return {
    items: [
      ...(d?.unused ?? []).map((u): Item => ({ key: `dose ${u.draw_id}`, pid: u.patient_id, p: u, testid: "dose-row", group: "away", rank: 0, at: u.taken_at, what: `${u.drug}: what became of it?`, hot: true,
        line: <><span className="what">{u.drug}, lot {u.lot} {EYE(u.eye)} was taken out. What became of it?</span><span className="sub2">{u.status === "cancelled" ? "The visit was cancelled" : ["signed", "billed"].includes(u.status) ? "It is not in the signed note" : "The patient left"} · {dateWords(u.date_of_service)}</span></>,
        menuText: "Answer", menu: [say("Back on the shelf", `/draws/${u.draw_id}/end`, { how: "back" }, `${nameOf(u)}: back on the shelf.`), say("Thrown away", `/draws/${u.draw_id}/end`, { how: "wasted" }, `${nameOf(u)}: counted as thrown away.`),
          ...(["queued", "in-progress"].includes(u.status) ? [] : [say("It was given", `/draws/${u.draw_id}/end`, { how: "given" }, `${nameOf(u)}: the doctor is asked to look at the note, as urgent.`)])] })),
      ...(d?.boxes ?? []).map((t): Item => ({ key: `box ${t.treatment_id}`, pid: t.patient_id, p: t, testid: "box-row", group: "away", rank: 2, at: t.done_on, what: "which box was used?",
        line: <><span className="what">{t.drug} {EYE(t.eye)}: which box was used?</span><span className="sub2">Injected {dateWords(t.done_on)}{t.lot && ` · the chart says lot ${t.lot}`}</span></>,
        menuText: "Answer", menu: [...t.lots.slice(0, all === t.treatment_id ? undefined : 6).map((l: any) => say(`Lot ${l.lot}${l.product === t.drug ? "" : `, ${l.product}`}${l.source === "sample" ? " (free sample)" : l.source === "pharmacy" ? " (sent for one patient)" : ""}${l.office && t.office_id && l.office_id !== t.office_id ? `, from ${l.office}` : ""}`, `/treatments/${t.treatment_id}/box`, { lot_id: l.lot_id }, `${nameOf(t)}: lot ${l.lot}.`)),
          ...(t.lots.length > 6 && all !== t.treatment_id ? [{ label: `${t.lots.length - 6} more lots`, run: () => setAll(t.treatment_id) }] : []),
          say("None of the lots here", `/treatments/${t.treatment_id}/box`, { lot_id: null }, `${nameOf(t)}: not from this stock.`)] })),
    ],
    busy: false, ready: !on || d !== null || !!lost, lost: !!lost,
    head: on && <><Say m={msg} /><TryAgain what="Could not check the injection drugs that were taken out." err={lost} again={() => load()} /></>,
    foot: on && !!d?.news.length && <p className="stocknews" data-testid="stock-news"><a href={link("/stock")}>Drug stock</a> <span className="warn">{d.news.slice(0, 2).join(" · ")}{d.news.length > 2 && ` · ${d.news.length - 2} more`}</span></p> };
}
