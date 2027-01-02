"use client";
// Pictures of the eye machines that wait for a person (GET /arrivals): one entry per patient named in the file and sitting. Where exactly one chart may be meant, it stands on that patient's row.
import { useEffect, useState } from "react";
import { api, DEMO, errText, type Role } from "@/lib/api";
import { ofWhom } from "@/lib/pictures";
import { useLists } from "@/lib/useLists";
import { ArrivalCard, AsideList, count, inFile, type Held, type Waiting } from "@/components/Arrivals";
import { TryAgain } from "@/components/TryAgain";
import { Say, type Item, type Source } from "./Rows";

export function usePictures(me: Role): Source & { foot: React.ReactNode } {
  const on = !DEMO && (me === "technician" || me === "provider");
  const [rows, setRows] = useState<Held[] | null>(null), [lost, setLost] = useState(""), [open, setOpen] = useState("");
  const [msg, setMsg] = useState<{ text: string; cls: string } | null>(null), [undo, setUndo] = useState<(() => Promise<unknown>) | null>(null);
  const [more, setMore] = useState({ older: 0, aside: 0 }), [aside, setAside] = useState(false);
  const load = () => api<Waiting>("/arrivals").then((x) => { setRows(x.waiting); setMore(x); setLost(""); }).catch((x) => setLost(errText(x)));
  useEffect(() => { if (on) void load(); }, []);
  const mine = useLists("arrivals", (x) => { setRows(x as Held[]); setLost(""); });
  const done = async (words: string, back?: () => Promise<unknown>, refused?: boolean) => { mine(); await load(); if (!refused) setOpen(""); setMsg({ text: words, cls: refused ? "warn" : "ok" }); setUndo(() => back ?? null); };
  return {
    items: (rows ?? []).map((g): Item => { const p = ofWhom(g), it = open === g.id, n = count(g.pictures.length);
      return { key: `pictures ${g.id}`, pid: p?.patient_id ?? null, p, name: g.family || g.given ? `“${inFile(g)}”` : "Pictures without a name", testid: "pictures-row", group: p ? "away" : "none", rank: 0, at: g.since, what: `${n} to check`,
        line: <><span className="what">{n} from {g.machine}: whose {g.pictures.length === 1 ? "is it" : "are they"}?</span>{!it && <span className="sub2">{g.why[0]}</span>}</>,
        act: { label: it ? "Close" : "Look", aria: `${it ? "Close" : "Look at"} the ${n} from ${g.machine}`, open: it, run: () => { setMsg(null); setOpen(it ? "" : g.id); } },
        form: it && <ArrivalCard g={g} done={done} /> }; }),
    busy: !!open && !!rows?.some((g) => g.id === open), ready: !on || rows !== null || !!lost, lost: !!lost,
    head: on && <><Say m={msg} />{msg && undo && <button className="link" onClick={() => void undo().then(() => { setMsg(null); setUndo(null); return load(); }).catch((x) => setMsg({ text: errText(x), cls: "bad" }))}>Undo</button>}
      {more.older > 0 && <p className="muted small">{count(more.older)} that came earlier {more.older === 1 ? "waits" : "wait"} behind these.</p>}
      <TryAgain what="Could not check for pictures that wait for somebody." err={lost} again={load} /></>,
    // what was put aside can be taken back for a month; it stands at the very end, folded
    foot: on && more.aside > 0 && <details className="fold" data-testid="pictures-aside" onToggle={(e) => setAside(e.currentTarget.open)}><summary>Pictures put aside: {more.aside}</summary>{aside && <AsideList done={(words) => done(words, undefined, true)} />}</details> };
}
