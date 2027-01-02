"use client";
// The glasses shop in the patient list (GET /glasses-shop/open): a pair stands here only while somebody has to do something about it. Everything else is on the page behind the line at the bottom.
import { useEffect, useState } from "react";
import { api, errText, go, link } from "@/lib/api";
import { at, lensWords, type Pair } from "@/lib/glassesShop";
import { TryAgain } from "@/components/TryAgain";
import { nameOf, type Act, type Item, type Source, Say } from "./Rows";

const WHAT = { changed: "glasses: the prescription changed", apart: "glasses: the prescription changed", late: "glasses are late", tell: "glasses are ready", waiting: "glasses not picked up", give: "glasses: money to give back", owes: "glasses not paid" };
export function useGlasses(on: boolean): Source & { foot: React.ReactNode } {
  const [d, setD] = useState<{ on: boolean; rows: Pair[]; open: number } | null>(null), [lost, setLost] = useState(""), [busy, setBusy] = useState(false), [msg, setMsg] = useState<{ text: string; cls: string } | null>(null);
  const load = (background = false) => api("/glasses-shop/open", { background }).then((x) => { setD(x); setLost(""); }).catch((x) => { if (!background) setLost(errText(x)); });
  useEffect(() => { if (!on) return; void load(); const back = () => void load(true); addEventListener("focus", back); return () => removeEventListener("focus", back); }, []);
  const press = (o: Pair, kind: string, label: string, text: string): Act => ({ label, aria: `${label}: ${nameOf(o)}`, off: busy, run: async () => {
    setBusy(true); setMsg(null);
    try { await api(`/glasses-orders/${o.order_id}/steps`, { body: { kind, step: at(o) } }); setMsg({ text, cls: "ok" }); } catch (x: any) { if (x?.detail?.code === "unpaid") return go(`/glasses?order=${o.order_id}`); /* there it is paid, or handed out all the same */ setMsg({ text: errText(x), cls: "bad" }); }
    await load(); setBusy(false);
  } });
  const open = (o: Pair): Act => ({ label: "Open the order", aria: `Open the glasses order of ${nameOf(o)}`, run: () => go(`/glasses?order=${o.order_id}`) });
  return {
    items: (d?.rows ?? []).map((o): Item => { const t = o.todo!, tell = t.what === "tell" || t.what === "waiting";
      return { key: `glasses ${o.order_id}`, pid: o.patient_id, p: o, testid: "glasses-row", group: "away", rank: t.hot ? 0 : 2, at: o.since, what: WHAT[t.what], hot: t.hot,
        line: <><span className={"what" + (t.hot ? " bad" : "")}>{t.what === "changed" && o.state !== "picked" ? `Glasses, order ${o.number}: stop. ${t.says}` : `Glasses, order ${o.number}: ${t.says}`}</span><span className="sub2">{[lensWords(o), o.frame, tell && (o.phone || "no phone number on file")].filter(Boolean).join(" · ")}</span></>,
        act: tell ? press(o, "told", t.what === "tell" ? "Told them" : "Told them again", `${nameOf(o)} knows that the glasses are ready.`) : open(o),
        menu: tell ? [...((o.money.left ?? 0) > 0 ? [] : [press(o, "picked", "Picked up", `${nameOf(o)}: order ${o.number} picked up.`)]), open(o)] : undefined }; }),
    busy: false, ready: !on || d !== null || !!lost, lost: !!lost,
    head: on && <><Say m={msg} /><TryAgain what="Could not check the glasses that were ordered." err={lost} again={() => load()} /></>,
    foot: on && !!d?.on && <p className="stocknews" data-testid="glasses-foot"><a href={link("/glasses")}>Glasses shop</a> <span className="muted">{d.open ? `${d.open} ${d.open === 1 ? "pair" : "pairs"} on the way or ready` : "no open orders"}</span></p> };
}
