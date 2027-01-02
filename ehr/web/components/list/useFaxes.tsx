"use client";
// Faxes and scanned sheets that wait for the front desk (GET /documents): one entry per paper. A paper that surely belongs to somebody stands on that patient's row; every other one stands by itself, with the name in quotes.
import { useEffect, useRef, useState } from "react";
import { api, DEMO, errText } from "@/lib/api";
import { came, line, urgent, type Papers } from "@/lib/faxes";
import { useLists } from "@/lib/useLists";
import { dateWords } from "@/lib/time";
import { AsidePapers, PaperCard } from "@/components/IncomingPaper";
import { TryAgain } from "@/components/TryAgain";
import { Say, type Item, type Source } from "./Rows";

/** toBook: a referral was filed, its visit is to be booked now. filed: something else was; lists that may show it read themselves again. */
export function useFaxes(on: boolean, toBook: (recall_id: string) => unknown, filed: () => unknown): Source & { foot: React.ReactNode; turn: number } {
  const [all, setAll] = useState<Papers | null>(null), [lost, setLost] = useState(""), [open, setOpen] = useState(""), [aside, setAside] = useState(false), [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null), [undo, setUndo] = useState<(() => Promise<unknown>) | null>(null), file = useRef<HTMLInputElement>(null);
  const [turn, setTurn] = useState(0);      // somebody added a paper: the list is laid out anew although its card stands open at once
  const load = () => api<Papers>("/documents").then((x) => { mine(); setAll(x); setLost(""); }).catch((x) => setLost(errText(x)));
  const mine = useLists("papers", (x) => { if (on) { setAll(x as unknown as Papers); setLost(""); } });
  useEffect(() => { if (on) void load(); }, []);      // eslint-disable-line react-hooks/exhaustive-deps
  const done = async (words: string, x: { recall?: string | null; undo?: () => Promise<unknown>; refused?: boolean } = {}) => {
    await load(); if (!x.refused) setOpen(""); setMsg({ text: words, cls: x.refused ? "warn" : "ok" }); setUndo(() => x.undo ?? null);
    if (x.recall) toBook(x.recall); if (!x.refused) filed();
  };
  const add = async (f?: File) => {
    if (!f || busy) return;
    setBusy(true); setMsg({ text: `Reading ${f.name}…`, cls: "" }); setUndo(null);
    try { const r = await api<{ status: string; was?: string; document_id?: string }>("/documents", { raw: f, type: f.type || (/\.(xml|json|zip)$/i.test(f.name) ? "application/octet-stream" : "application/pdf") });
      await load(); if (r.document_id && r.was !== "filed") { setOpen(r.document_id); setTurn((n) => n + 1); }
      setMsg(r.status === "waiting" ? null : { text: r.was === "filed" ? "This very paper is on a chart already, so it was not added again." : "This very paper waits on the list already.", cls: "warn" }); }
    catch (x) { setMsg({ text: errText(x), cls: "bad" }); }
    setBusy(false); if (file.current) file.current.value = "";
  };
  const papers = all?.papers ?? [];
  return { turn,
    items: papers.map((d): Item => { const it = open === d.document_id, hot = urgent(d), who = d.patient ?? d.who;
      return { key: `paper ${d.document_id}`, pid: d.patient?.patient_id ?? null, p: d.patient, name: d.who ? `“${d.who.first_name} ${d.who.last_name}”` : "No patient’s name", testid: "paper-row", group: hot ? "first" : d.patient ? "away" : "none", rank: 0, at: d.received_at,
        what: d.kind === "referral" ? "referral to file" : d.kind === "outside" ? "record to file" : "paper to file", hot,
        line: <><span className="what">{line(d)}</span>{!it && <span className="sub2">{[hot && "sounds urgent", d.again ? `the same words were filed on ${dateWords(d.again)}` : d.rest ? "the rest of a paper" : d.note ? "taken off a chart" : came(d), !d.patient && d.kind !== "ad" && d.why].filter(Boolean).join(" · ")}</span>}</>,
        act: { label: it ? "Close" : "Look", aria: `${it ? "Close" : "Look at"} the paper ${who ? `about ${who.first_name} ${who.last_name}` : "without a name"}`, open: it, run: () => { setMsg(null); setUndo(null); setOpen(it ? "" : d.document_id); } },
        form: it && <PaperCard key={d.document_id} d={d} done={done} /> }; }),
    busy: busy || !!open && papers.some((d) => d.document_id === open), ready: !on || all !== null || !!lost, lost: !!lost,
    head: on && <><Say m={msg} />{msg && undo && <button className="link" onClick={() => void undo().then(() => { setMsg(null); setUndo(null); return load(); }).catch((x) => setMsg({ text: errText(x), cls: "bad" }))}>Undo</button>}
      {all?.more && <p className="muted small">More papers wait behind these.</p>}
      <TryAgain what="Could not check for papers that came in." err={lost} again={load} /></>,
    // one quiet line below the list; what was put aside can be taken back for a month
    foot: on && <div className="paperfoot one">
      {!DEMO && <label className="word"><input ref={file} type="file" accept="application/pdf,image/jpeg,image/png,.xml,.json,.zip" disabled={busy} data-testid="add-paper" onChange={(e) => void add(e.target.files?.[0])} />{busy ? "Reading it…" : "Add a scanned paper or a record"}</label>}
      {(all?.aside ?? 0) > 0 && <details data-testid="papers-aside" onToggle={(e) => setAside(e.currentTarget.open)}><summary>Papers put aside: {all!.aside}</summary>{aside && <AsidePapers done={(w) => done(w, { refused: true })} />}</details>}</div>,
  };
}
