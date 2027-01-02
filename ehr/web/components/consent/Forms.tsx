"use client";
// The patient reads a consent form on the clinic's tablet and signs it (app/tablet). One form after the other, two pages each: the information, then the signature. Nothing is chosen in advance, and
// "I want to ask something first" is always there: nobody has to sign to get on. The server names a form by a mark of its words (backend/app/consents.py): what changed meanwhile cannot be signed.
import { useEffect, useRef, useState } from "react";
import "./consent.css";
import { Tray } from "@/components/checkin/parts";
import { Eye, Sheet, type Form } from "./Text";

export type Who = { minor: boolean; interpreter: boolean };
type Sent = { mark: string; signer_is: "patient" | "representative"; signer: string; relation: string; interpreter: string; ink: number[][][] };
const path = (ink: number[][][]) => ink.map((s) => "M" + s.map((p) => p.join(" ")).join(" L")).join(" ");
const long = (ink: number[][][]) => ink.reduce((n, s) => n + s.slice(1).reduce((m, p, i) => m + Math.abs(p[0] - s[i][0]) + Math.abs(p[1] - s[i][1]), 0), 0);

/** A field to sign in with a finger or a pen. The strokes are whole numbers on a field of 1000 x 400, so that they can be drawn again at any size. */
function Pad({ ink, set }: { ink: number[][][]; set: (f: (x: number[][][]) => number[][][]) => void }) {
  const box = useRef<SVGSVGElement>(null), pen = useRef<number | null>(null);
  const at = (e: React.PointerEvent): number[] => { const r = box.current!.getBoundingClientRect(), to = (v: number, max: number) => Math.round(Math.min(max, Math.max(0, v * max))); return [to((e.clientX - r.left) / r.width, 1000), to((e.clientY - r.top) / r.height, 400)]; };
  const end = () => { pen.current = null; };
  return <div className="cpad"><svg ref={box} className="cink" viewBox="0 0 1000 400" role="img" aria-label="Sign here" data-testid="pad"
    onPointerDown={(e) => { if (pen.current !== null || ink.length >= 90) return; e.preventDefault(); pen.current = e.pointerId; try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* the pen has left already */ } const p = at(e); set((x) => [...x, [p]]); }}
    onPointerMove={(e) => { if (pen.current !== e.pointerId) return; const p = at(e); set((x) => { const s = x[x.length - 1], q = s?.[s.length - 1]; return !q || Math.abs(q[0] - p[0]) + Math.abs(q[1] - p[1]) < 4 || x.reduce((n, y) => n + y.length, 0) >= 3900 ? x : [...x.slice(0, -1), [...s, p]]; }); }}
    onPointerUp={end} onPointerCancel={end} onLostPointerCapture={end}><line x1="60" y1="310" x2="940" y2="310" /><path d={path(ink)} /></svg>
    <p>{ink.length ? <button type="button" className="word" onClick={() => set(() => [])}>Clear it</button> : <span>Sign here with your finger</span>}</p></div>;
}

/** forms: what is still to be signed; the server's answers bring the rest. send: one request; it throws what the person should read, with .status. next: nothing is left, or the list has to be asked for anew. */
export function Forms({ forms, who, send, next, over }: { forms: Form[]; who: Who; send: (path: "/sign" | "/question", body: unknown) => Promise<{ forms: Form[] }>; next: () => Promise<void>; over: () => void }) {
  const [list, setList] = useState(forms), [page, setPage] = useState<"read" | "sign">("read"), [say, setSay] = useState(""), [busy, setBusy] = useState(false), [stale, setStale] = useState(false);
  const [is, setIs] = useState<"patient" | "representative" | null>(null), [name, setName] = useState(""), [relation, setRelation] = useState(""), [interpreter, setInterpreter] = useState(""), [ink, setInk] = useState<number[][][]>([]);
  const moved = useRef(Date.now()), count = useRef(forms.length), f = list[0];
  useEffect(() => { setList(forms); count.current = Math.max(count.current, forms.length); setStale(false); setBusy(false); setPage("read"); setInk([]); }, [forms]);
  useEffect(() => { scrollTo(0, 0); moved.current = Date.now(); }, [page, f?.mark]);
  if (!f) return null;
  const signs = who.minor ? "representative" : is, ready = !!signs && (signs === "patient" || (name.trim().length > 2 && relation.trim().length > 2)) && (!who.interpreter || interpreter.trim().length > 2) && long(ink) >= 100;
  const soon = () => Date.now() - moved.current < 500;      // the second tap of a double tap
  const go = async (path: "/sign" | "/question", body: unknown) => {
    if (busy || soon()) return; setBusy(true); setSay("");
    try { const r = await send(path, body); setInk([]); setPage("read"); setList(r.forms); if (!r.forms.length) return await next(); }
    catch (x: any) { if (x.status === 401) return over(); setSay(x.status ? x.message : path === "/sign" ? "No connection right now. We do not know yet whether your signature was saved: please press Sign again." : "No connection right now. Please try again, or tell the staff."); if (x.status === 409) setStale(true); }
    setBusy(false);
  };
  const sent: Sent = { mark: f.mark, signer_is: signs ?? "patient", signer: name.trim(), relation: relation.trim(), interpreter: interpreter.trim(), ink };
  const box = (label: string, value: string, set: (x: string) => void) => <label>{label}<input autoComplete="off" maxLength={100} value={value} onChange={(e) => set(e.target.value)} /></label>;
  return <section className="cform" data-testid="consent" data-page={page}>
    {page === "read" ? <><p className="small">{count.current > 1 ? `Page ${count.current - list.length + 1} of ${count.current} to read and sign` : "Please read this page, then sign it"}</p><h1>{f.title}</h1><Eye eye={f.eye} /><p className="small">Your doctor: {f.doctor}</p>
      {who.interpreter && <p className="small">This page is in English only. Somebody has to translate all of it for you before you sign.</p>}<Sheet text={f.sheet} />{f.example && <p className="small" data-testid="example">Example wording. A doctor and a lawyer have not approved it yet.</p>}</>
      : <><h1>Your signature</h1><p><b>{f.title}</b></p><Eye eye={f.eye} /><p>For <b>{f.name}</b></p><p className="cstate">{f.statement}</p>
        {who.minor ? <p>A parent or guardian signs for somebody under 18.</p> : <Tray label="Who signs?" of={[["patient", "I am the patient"], ["representative", "I sign for the patient"]]} is={is} set={setIs} />}
        {signs === "representative" && <>{box("Your own name", name, setName)}{box("Who are you to the patient? (mother, guardian, power of attorney)", relation, setRelation)}</>}
        {who.interpreter && box("Name of the person who translated this for you", interpreter, setInterpreter)}
        <Pad ink={ink} set={setInk} /></>}
    {say && <p className="wrong" role="alert">{say}</p>}
    <p>{!stale && <button type="button" className="word" disabled={busy} onClick={() => void go("/question", { mark: f.mark })}>I want to ask something first</button>}</p>
    <footer>{page === "sign" && !stale && <button type="button" disabled={busy} onClick={() => { if (!soon()) setPage("read"); }}>Back</button>}
      {stale ? <button type="button" className="primary" disabled={busy} onClick={() => { setBusy(true); void next().finally(() => setBusy(false)); }}>Go on</button>
        : page === "read" ? <button type="button" className="primary" onClick={() => { if (!soon()) setPage("sign"); }}>I have read it</button>
        : <button type="button" className="primary" disabled={!ready || busy} onClick={() => void go("/sign", sent)}>{busy ? "Saving..." : "Sign"}</button>}</footer>
  </section>;
}
