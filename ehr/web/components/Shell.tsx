"use client";
// Frame for every signed-in page (2027-01-01; patterns from Mobbin: Linear, Mercury, Programa):
// - one floating bar with the role's areas only, each with a live count (patients ready, open tasks), who is next, the search and the
//   account, so the doctor sees "what is waiting for me" without opening anything and the page below has the whole width; on narrow
//   screens the bar becomes a dock at the bottom (iPad portrait / phone);
// - one search box (Ctrl K or "/" from anywhere): anybody by name, phone or birthday, on the list or not, today's visits, pages;
// - 2026-12-31: everybody is on ONE list, the page Patients (andrew: "too many lists of people"). The menu has one number for it, and away from it only who is next and
//   anything urgent. J / K still jump to the next / previous visit of the day.
import dynamic from "next/dynamic";
import { isValidElement, useEffect, useRef, useState } from "react";
import { KEY } from "@/lib/demo";
import { minsSince, span } from "@/lib/time";
import { api, BASE, claim as signedIn, DEMO, go, link, NAV, role, signOut, type Role } from "@/lib/api";
import { coverRestored } from "@/lib/cover";
import { mayLeave, shortcutBlocked } from "@/lib/keys";
import { born } from "@/lib/people";
import { people } from "@/lib/patientList";
import { surgeryWork, type OpenSurgeries } from "@/lib/surgery";
import { tellLists } from "@/lib/useLists";
import { ofWhom } from "@/lib/pictures";
import { leaveWith } from "@/lib/assistant/handover";
import { sitsHere } from "@/lib/offices";
import { nextUrgent, say, VISITS, waitsFirst, whenFree } from "@/lib/urgent";
import { ANSWER, CALLS, TASKS } from "@/components/Calls";
import { SaveNotice } from "@/components/SaveNotice";
import { Menu, MenuItem, MenuLink } from "@/components/encounter/Menu";
import type { Papers } from "@/lib/faxes";
import { ASSISTANT_ENABLED } from "@/lib/encounter/flag";

// The assistant on every page. Loaded behind the page, which never waits for it; a build without it holds nothing of it.
const AssistantBar = dynamic(() => import("@/components/assistant/AssistantBar").then((m) => m.AssistantBar), { ssr: false });

// Small line icons (24 px grid, stroke only), hand-drawn so there is no icon dependency.
const ICON: Record<string, string> = {
  "/patients": "M4 6h16M4 12h16M4 18h10",
  "/claims": "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6",
  "/balances": "M3 7h18v12H3zM3 11h18M7 15h4",
  "/stock": "M9 3h6M10 3v4l-3 4v9h10v-9l-3-4V3M7 15h10",
  "/reports": "M4 20V10M10 20V4M16 20v-7M22 20H2",
  "/settings": "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.5v5M9 14.5v5",
  "/staff": "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM2 20c0-3.5 3-5.5 7-5.5s7 2 7 5.5M16 4.5a3.5 3.5 0 0 1 0 6M19 14.8c2 .8 3 2.6 3 5.2",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM21 21l-5-5",
};
export const Icon = ({ d, size = 20 }: { d: string; size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={ICON[d] ?? d} /></svg>
);

// Mac keyboards say ⌘ where others say Ctrl (the shortcuts accept both everywhere).
export function useMod() {
  const [m, setM] = useState("Ctrl ");
  useEffect(() => { if (/Mac|iPhone|iPad/.test(navigator.platform)) setM("⌘"); }, []);
  return m;
}
export const ROLE_NAME: Record<Role, string> = { provider: "Provider", technician: "Technician", frontdesk: "Front desk", biller: "Biller", admin: "Admin" };
// "Dr. Demo Provider" -> "DP": first letters of the first two words after a title.
const initials = (n: string) => n.replace(/^(Dr|Mr|Ms|Mrs)\.?\s+/i, "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("");
const ready = (e: any) => !["signed", "billed"].includes(e.status) && !e.left_unseen && !!e.intake_done_at;
const waiting = (e: any) => !["signed", "billed"].includes(e.status) && !e.left_unseen && !e.intake_done_at;

// crumb: the quiet line above the page that says where one is ("Patients › Otto Beispiel"); only a name by itself is not repeated there, the page has a title. right: small status at its end.
export function Shell({ title, children, wide, crumb, right, own }: { /** this page has the assistant in a place of its own (the open visit) */ own?: boolean; title?: string; children: React.ReactNode; wide?: boolean; crumb?: React.ReactNode; right?: React.ReactNode }) {
  const [me, setMe] = useState<Role | null>(null);
  const MOD = useMod();
  const [name, setName] = useState("");
  const [uid, setUid] = useState<string | null>(null);
  const [here, setHere] = useState("");
  const [claims, setClaims] = useState(0), [lists, setLists] = useState<Record<string, any[]>>({});   // what waits for this role, list by list
  const [find, setFind] = useState(false);
  const [calls, setCalls] = useState<any[]>([]);   // patients on the phone: what no doctor has answered yet, and for the desk whom to call now
  const [encs, setEncs] = useState<any[]>([]);
  // "checking": asking the server; "down": the server could not say whether the session is valid (outage, network,
  // timeout): no page content is shown and nobody is signed out; "ok": the server confirmed it.
  const [state, setState] = useState<"checking" | "down" | "ok">("checking");
  const [before, setBefore] = useState<Role | null>(null);   // whom this tab was signed in as: the names of the menu stand there at once, as plain words, until the server has confirmed it
  const [trying, setTrying] = useState(false);
  // Every page load asks the server (/auth/me): a token in this tab only says who it was issued to, not whether the
  // session is still open or the role still the user's. api() handles the answers: 401 -> one refresh through the
  // refresh cookie (a new tab has no access token yet) -> retry; a refusal from the server sends the tab to sign-in
  // (that promise never settles); 503, network failure or no answer throws, which here means "down".
  const verify = async (): Promise<Role | null> => {
    try {
      const r = await api<{ user_id: string; role: Role; full_name?: string | null }>("/auth/me");
      setName(r.full_name ?? ""); setUid(r.user_id);
      return r.role;
    } catch {
      return null;
    }
  };
  const retry = async () => {
    if (trying) return;
    setTrying(true);
    const r = await verify();
    setTrying(false);
    if (r) location.reload();   // reload, so the page loads its data with the confirmed session
  };
  useEffect(() => {
    if (state !== "down") return;
    addEventListener("online", retry);
    return () => removeEventListener("online", retry);
  });
  useEffect(coverRestored, []);
  useEffect(() => {
    let t: ReturnType<typeof setInterval> | undefined, back: (() => void) | undefined, phone: (() => void) | undefined;
    setBefore(role()); setHere(location.pathname.replace(BASE, "").replace(/\/$/, ""));
    (async () => {
      const r = await verify();
      if (!r) return setState("down");
      setMe(r);
      setState("ok");
      // Counts on the sidebar: what is waiting for THIS role. Refreshed every 20 s, as background requests (a screen
      // left open does not keep the session alive).
      const has = (h: string) => NAV[r].some(([x]) => x === h), clinical = r === "provider" || r === "technician" || r === "admin", keep = (k: string) => (x: any[]) => { setLists((l) => ({ ...l, [k]: x })); tellLists(k, x); };
      const day = new Date().toLocaleDateString("en-CA");   // YYYY-MM-DD, local
      // Latest request wins, per list (PR 83 review round 4): the timer and focus refreshes can overlap, and an older
      // answer arriving last would put back a stale day (a signed patient as "Up next", J / K over old statuses). A failed
      // request keeps what is shown (it used to empty the day list and zero the counts).
      const seen: Record<string, number> = {}, sent: Record<string, number> = {};
      const one = (k: string, on: boolean, path: string, use: (x: any) => void) => {
        if (!on) return;
        const n = sent[k] = (sent[k] ?? 0) + 1;
        api<any>(path, { background: true }).then((x) => { if (n === sent[k] && n > (seen[k] ?? 0)) { seen[k] = n; use(x); } }).catch(() => {});
      };
      // the doctor: calls nobody has answered. The desk: the doctor has said "come today", or answered an urgent call, and the patient does not know it yet
      const desk = r === "frontdesk" || r === "admin", now = (t: any) => t.title.endsWith("come today");
      const tell = (x: any[]) => whenFree(() => { dispatchEvent(new CustomEvent(TASKS, { detail: x }));   // the patient list shows the same rows
        if (desk) setCalls(x.filter((t) => t.kind === "call" && t.urgent && !(t.due_on > day)).sort((a, b) => +now(b) - +now(a)).map((t) => ({ ...t, first: true, mine: true, say: t.title.replace(/^Call the patient: /, "") }))); });
      const ring = () => one("calls", r === "provider" && !DEMO, "/calls?brief=true", (x) => whenFree(() => { keep("calls")(x); setCalls(x.map((c: any) => ({ ...c, say: c.state === "told" ? `not told yet: ${ANSWER[c.answer]}` : `${c.answer === "again" ? "asked again: " : ""}${c.words.join(", ") || "eye problem"}` }))); }));
      phone = () => { ring(); one("tasks", true, "/tasks", tell); }; addEventListener(CALLS, phone);
      const load = () => {
        one("enc", clinical, "/encounters", (x) => { setEncs(x); dispatchEvent(new CustomEvent(VISITS, { detail: x })); });
        one("tasks", true, "/tasks", (x) => { keep("tasks")(x); tell(x); });
        ring();
        // all of these are rows of the patient list (components/list), which hears the answers too
        one("recalls", desk, "/recalls", keep("recalls"));
        one("past", desk, "/appointments?unresolved=true", keep("past"));
        one("appts", desk, `/appointments?day=${day}`, keep("appts"));
        one("unsigned", r === "provider", "/encounters/unsigned", keep("unsigned"));
        one("unread", r === "provider", "/imaging/unread", keep("unread"));
        one("overlooked", r === "provider", "/tasks/overlooked", keep("overlooked"));
        one("approvals", (desk || r === "biller") && !DEMO, "/approvals", keep("approvals"));
        one("surgeries", desk || r === "provider" || r === "technician", "/surgeries/open", (x: OpenSurgeries) => { setLists((l) => ({ ...l, surgeries: surgeryWork(x, r, signedIn("sub")).map((w) => w.s) })); tellLists("surgeries", x); });
        one("arrivals", (r === "technician" || r === "provider") && !DEMO, "/arrivals", (x) => keep("arrivals")(x.waiting));
        one("papers", desk, "/documents", (x: Papers) => { setLists((l) => ({ ...l, papers: x.papers.map((d) => d.patient ?? { task_id: d.document_id }) })); tellLists("papers", x); });
        one("claims", has("/claims"), "/claims/count", (x) => setClaims(x.attention));
      };
      load();
      t = setInterval(load, 20000);
      back = () => { if (document.visibilityState === "visible") load(); };   // back on this tab: refresh at once
      addEventListener("focus", back); document.addEventListener("visibilitychange", back);
    })();
    // Shortcuts follow lib/keys.ts: nothing fires while typing (except Ctrl/Cmd K), while any dialog is open (the sign
    // confirmation included), or while a signature is being sent; J / K ask first when the page has unsaved edits.
    const key = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey) {
        if (shortcutBlocked(e, { allowTyping: true, allowModifiers: true })) { if (!e.defaultPrevented) e.preventDefault(); return; }
        e.preventDefault(); setFind(true);
      } else if (e.key === "/" && !shortcutBlocked(e)) { e.preventDefault(); setFind(true); }
      else if ((e.key === "j" || e.key === "k") && !shortcutBlocked(e)) { e.preventDefault(); jump.current(e.key === "j" ? 1 : -1); }
    };
    addEventListener("keydown", key);
    return () => { if (t) clearInterval(t); if (back) { removeEventListener("focus", back); document.removeEventListener("visibilitychange", back); } if (phone) removeEventListener(CALLS, phone); removeEventListener("keydown", key); };
  }, []);

  // Today's visits for the sidebar, in check-in order. A technician opens the intake screen of an unsigned visit.
  const tech = me === "technician";
  const today = [...encs].sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)));
  const openId = typeof window === "undefined" ? "" : new URLSearchParams(location.search).get("id") ?? "";
  const pathOf = (e: any) => (tech && !["signed", "billed"].includes(e.status) ? "/intake?id=" : "/visit?id=") + e.encounter_id;
  const jump = useRef<(d: number) => void>(() => {});
  jump.current = (d) => {
    if (!today.length) return;
    const n = today.findIndex((e) => e.encounter_id === openId);
    const k = n < 0 ? (d > 0 ? 0 : today.length - 1) : n + d;
    if (k >= 0 && k < today.length && mayLeave()) go(pathOf(today[k]));
  };
  // the patient waiting for THIS role (provider: intake done; technician: intake not done), longest-checked-in first
  // (a physician's own urgent patient goes first, also while the technician still has them, and for the technician one who came with urgent words; not the one already open)
  const others = today.filter((e) => e.encounter_id !== openId && (!tech || waiting(e))), sits = today.filter((e) => sitsHere(e)), urgent = me === "provider" || tech ? nextUrgent(others.filter((e) => sits.includes(e)), uid, tech) ?? nextUrgent(others, uid, tech) : undefined;      // with several offices: who sits in this one, but an urgent patient is never passed over
  const at = here === "/staff" || here === "/bring" ? "/settings" : here;      // these stand behind it
  const ringing = here === "/patients" ? undefined : calls.find((c) => c.first);   // the server's order: whoever is on the phone, then patients who have come in or are booked for today
  const more = calls.filter((c) => c.first).length - 1;
  const next = urgent ?? (me === "provider" || me === "technician" ? sits.find(tech ? waiting : (e) => ready(e) && !(waitsFirst(e) && e.encounter_id !== openId)) : undefined);
  // one number beside "Patients": how many people need this role now, and red as soon as one of them must not wait
  const mine = me === "frontdesk" ? [] : today.filter((e) => (tech ? waiting(e) : ready(e) || waitsFirst(e))), { calls: phoned = [], appts = [], arrivals = [], ...rest } = lists;
  const n = (h: string) => (h === "/claims" ? claims : h === "/patients" ? people(me === "admin" ? [] : mine, phoned, appts.filter((a) => a.status === "scheduled"), arrivals.map((g) => ofWhom(g) ?? { task_id: g.id }), ...Object.values(rest)) : 0);
  const red = (href: string) => href === "/patients" && (!!urgent || calls.some((c) => c.first) || [lists.tasks, lists.overlooked, lists.unread].some((all) => (all ?? []).some((t) => t.urgent && !(t.due_on > new Date().toLocaleDateString("en-CA")))));
  const mins = (e: any) => { const t = tech ? e.created_at : e.intake_done_at ?? (e === urgent ? e.created_at : null); return t ? Math.max(0, Math.round((Date.now() - new Date(t).getTime()) / 60000)) : null; };

  const trail = isValidElement(crumb) && crumb.type === "b" ? null : crumb;
  return (
    <div className="app">
      <nav className="side" aria-label="Main">
        <b className="brand"><span className="logo" aria-hidden="true" />Aetheris</b>
        <span className="nav">
          {me ? NAV[me].map(([href, label]) => (
            <a key={href} href={link(href)} className={at === href ? "on" : ""} aria-current={at === href ? "page" : undefined}>
              <Icon d={href} size={18} /> <span>{label}</span>{n(href) || red(href) ? <em className={red(href) ? "urg" : ""} aria-label={`${n(href)} waiting${red(href) ? ", urgent" : ""}`}>{n(href) || "!"}</em> : null}
            </a>
          )) : before && state === "checking" && NAV[before].map(([href, label]) => <span key={href} className={here === href ? "on" : ""} aria-hidden="true"><Icon d={href} size={18} /> <span>{label}</span></span>)}
        </span>
        <span className="grow" />
        <div role="status">{ringing && <a className="upnext urg" href={link("/patients")} data-testid="side-call">
            <small>{me === "provider" ? "Patient called" : "Call the patient"}{ringing.taken_at && ` · ${span(minsSince(ringing.taken_at))} ago`}</small>
            <span className="whom"><b>{ringing.last_name}, {ringing.first_name}</b><span>{ringing.say}{more > 0 && ` · and ${more} more`}</span></span><i aria-hidden="true">→</i></a>}</div>
        {next && next.encounter_id !== openId && here !== "/patients" && (
          <a className={"upnext" + (next === urgent ? " urg" : "")} href={link(pathOf(next))} data-testid="side-next">
            <small>{next === urgent ? "Urgent" : tech ? "Next for intake" : "Up next"}{mins(next) != null && ` · waiting ${mins(next)} min`}</small>
            <span className="whom"><b>{next.last_name}, {next.first_name}</b><span>{next === urgent ? say(next.urgent) : next.chief_complaint || "visit"}</span></span><i aria-hidden="true">→</i>
          </a>)}
        <button className="find" onClick={() => setFind(true)}><Icon d="search" size={17} /> <span className="lg">Find a patient…</span><span className="nw">Search</span> <kbd>{MOD}K</kbd></button>
        {/* the account: also while the server cannot be reached, so that one can always sign out */}
        <Menu label="Your account" testId="me-menu" face={<span className="me"><span className="av" aria-hidden="true">{initials(name) || (me ?? before ?? "·").slice(0, 2).toUpperCase()}</span>
          <span className="nm1">{name || (me ? ROLE_NAME[me] : "Account")}</span>{name && me && <span className="sr"> · {ROLE_NAME[me]}</span>}</span>}>
          <span className="said">{name && <b>{name}</b>}{me ? ROLE_NAME[me] : "Signed in"}</span>
          {!DEMO && <MenuLink href={link("/sessions")}>Sessions</MenuLink>}
          {DEMO && <MenuItem onClick={resetDemo} hint="A fresh clinic day for today">Reset demo…</MenuItem>}
          <MenuItem onClick={() => signOut()}>Sign out</MenuItem>
          {today.length > 0 && <span className="said kh">Keys: <kbd>J</kbd> <kbd>K</kbd> next / previous patient</span>}
        </Menu>
      </nav>
      <div className="pane">
        {/* narrow screens have no room for it in the bar: the urgent patient stands above the page there */}
        {urgent && here !== "/patients" && <a className="urgbar" href={link(pathOf(urgent))} data-testid="urgent-bar"><b>Urgent: {urgent.last_name}, {urgent.first_name}</b> {say(urgent.urgent)}</a>}
        {ringing && <a className="urgbar" href={link("/patients")} data-testid="call-bar"><b>{me === "provider" ? "Patient called" : "Call the patient"}: {ringing.last_name}, {ringing.first_name}</b> {ringing.say}{more > 0 && ` · and ${more} more`}</a>}
        {(trail || right || !(crumb || title)) && <div className="topbar">{trail && <span className="crumb">{trail}</span>}{right && <span className="tr">{right}</span>}</div>}{/* empty while a page loads: nothing jumps when its name arrives */}
        <main className={wide ? "wide" : ""}>
          {state === "ok" ? <>{title && <h1>{title}</h1>}{children}</> : state === "checking" ? (
            <Loading what="Checking your session…" />
          ) : (
            <div className="msg bad" role="alert">
              <p><b>Cannot reach the server to check your session.</b> You are still signed in; nothing is shown until the
                session is confirmed. Check the connection and try again.</p>
              <button onClick={retry} disabled={trying}>{trying ? "Checking…" : "Try again"}</button>
            </div>
          )}
        </main>
        {ASSISTANT_ENABLED && state === "ok" && me && !own && <AssistantBar me={me} page={here} />}
      </div>
      <SaveNotice />
      {find && me && <Find me={me} close={() => setFind(false)} />}
    </div>
  );
}

// The Ctrl K box. Any part of a name, a phone number or a birthday (3/14/1950) finds patients; today's
// visits and the role's pages match by name. Arrow keys + Enter, Esc closes.
function Find({ me, close }: { me: Role; close: () => void }) {
  const [q, setQ] = useState("");
  const [encs, setEncs] = useState<any[]>([]);
  const [pts, setPts] = useState<{ q: string; rows: any[]; failed?: boolean }>({ q: "", rows: [] });   // which words these patients answer
  const [enter, setEnter] = useState(false);   // Enter was pressed before the answer came: it opens what is found, never what stood there for earlier words
  const newest = useRef(0);
  const [i, setI] = useState(0), chosen = useRef(false);   // chosen: with the arrows or the mouse
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => { box.current?.focus(); api<any[]>("/encounters").then(setEncs).catch(() => {}); }, []);
  useEffect(() => {
    const n = ++newest.current, got = (rows: any[], failed = false) => { if (n === newest.current) setPts({ q, rows, failed }); };
    if (!q.trim()) return got([]);
    const t = setTimeout(() => api<any[]>("/patients/search", { body: { q } }).then((r) => got(r)).catch(() => { got([], true); setEnter(false); }), 150);
    return () => clearTimeout(t);
  }, [q]);
  const s = q.trim().toLowerCase(), words = s.split(/[\s,]+/).filter(Boolean);
  const visitPath = (e: any) => (me === "technician" && !["signed", "billed"].includes(e.status) ? "/intake?id=" : "/visit?id=") + e.encounter_id;
  const items: { group: string; label: string; sub?: string; path: string; go?: () => unknown }[] = [
    ...encs.filter((e) => !["signed", "billed"].includes(e.status) && words.every((w) => `${e.last_name} ${e.first_name}`.toLowerCase().includes(w)))
      .slice(0, 6).map((e) => ({ group: "Today's visits", label: `${e.last_name}, ${e.first_name}`, sub: e.chief_complaint ?? "", path: visitPath(e) })),
    ...pts.rows.slice(0, 8).map((p) => ({ group: "Patients", label: `${p.last_name}, ${p.first_name}`, sub: `born ${born(p.dob)}${p.phone ? ` · ${p.phone}` : ""}${p.former_names?.length ? ` · formerly ${p.former_names.join(", ")}` : ""}`, path: `/patient?id=${p.patient_id}` })),
    ...[...NAV[me], ...(me === "admin" ? [...(DEMO ? [] : [["/staff", "Staff"]]), ["/claims/prices", "Prices"]] : [])].filter(([, l]) => !s || l.toLowerCase().includes(s)).map(([h, l]) => ({ group: "Go to", label: l, path: h })),
    ...(s && pts.q === q && !pts.failed && me !== "biller" ? [{ group: "Not found?", label: "Register a new patient", path: "/patients?show=find", go: () => leaveWith("/patients", { to: "register", text: q.trim() }) }] : []),
  ];
  const enters = () => (items[i]?.group === "Not found?" && !chosen.current ? -1 : i);   // Enter alone never registers a new patient: a name typed wrong, or a page's name, would open the form
  const pick = (n: number) => { const x = items[n]; if (x?.go) x.go(); else if (x && mayLeave()) go(x.path); };
  useEffect(() => { if (enter && pts.q === q) { setEnter(false); if (pts.rows.length < 2 && !pts.rows[0]?.loose) pick(enters()); } }, [enter, pts]);   // several people, or one who is not quite what was typed: nobody has seen yet who stands there
  return (
    <div className="scrim" onClick={close}>
      <div className="palette" role="dialog" aria-modal="true" aria-label="Search" onClick={(e) => e.stopPropagation()}>
        <div className="row"><Icon d="search" />
          <input ref={box} value={q} placeholder="Patient name, phone, birthday or page" aria-label="Search"
            onChange={(e) => { setQ(e.target.value); setI(0); chosen.current = false; setEnter(false); }}
            onKeyDown={(e) => {
              if (e.key === "Escape") { e.preventDefault(); close(); }
              if (e.key === "Tab") e.preventDefault();   // one field: focus stays in the search box
              if (e.key.startsWith("Arrow")) chosen.current = true;
              if (e.key === "ArrowDown") { e.preventDefault(); setI((i + 1) % Math.max(items.length, 1)); }
              if (e.key === "ArrowUp") { e.preventDefault(); setI((i - 1 + items.length) % Math.max(items.length, 1)); }
              if (e.key === "Enter") { if (s && pts.q !== q) setEnter(true); else pick(enters()); }
            }} /><kbd>esc</kbd>
        </div>
        <div className="results" role="listbox">
          {pts.failed && pts.q === q && <p className="bad" role="alert">The search for patients did not answer. Type again to retry.</p>}
          {items.length === 0 && !(pts.failed && pts.q === q) && <p className="muted">{!s ? "Type to search." : pts.q !== q ? "Searching…" : "No match. Patients are found by any part of the name, phone number or birthday."}</p>}
          {items.map((it, n) => (
            <div key={it.group + it.path}>
              {(n === 0 || items[n - 1].group !== it.group) && <h3>{it.group}</h3>}
              <button role="option" aria-selected={n === i} className={n === i ? "on" : ""} onMouseEnter={() => { setI(n); chosen.current = true; }} onClick={() => pick(n)}>
                {it.label.includes(", ") ? <span className="pav sm" aria-hidden="true">{it.label.split(", ").reverse().map((x) => x[0]).join("")}</span> : <span className="muted">→</span>}
                <span><b>{it.label}</b> {it.sub && <span className="muted sm">· {it.sub}</span>}</span>
                {n === i && <kbd className="go">↵ open</kbd>}
              </button>
            </div>
          ))}
        </div>
        <p className="muted hint"><span>↑↓ move</span><span>↵ open</span><span>esc close</span><span style={{ marginLeft: "auto" }}>birthday: 1/22/1960</span></p>
      </div>
    </div>
  );
}

// The demo keeps everything in this browser (lib/demo.ts). Reset deletes it after a plain confirmation; a fresh clinic
// day is then made for today. Shown in the account menu and under the worklist.
export function DemoReset({ className = "link demo-reset" }: { className?: string }) {
  if (!DEMO) return null;
  return <button className={className} onClick={resetDemo}>Reset demo…</button>;
}
function resetDemo() {
  if (!confirm("Reset the demo?\n\nThis deletes every patient, visit, note and claim created in this browser and starts a fresh clinic day. It cannot be undone.")) return;
  try { localStorage.removeItem(KEY); } catch { /* nothing stored */ }
  location.reload();
}

/** A page or a part of it is on its way: quiet grey shapes, and the words for a screen reader (and for the tests). */
export const Loading = ({ what = "Loading...", rows = 2 }: { what?: string; rows?: number }) => <div className="loading" role="status"><span className="sr">{what}</span><i aria-hidden="true" />{Array.from({ length: rows }, (_, k) => <i key={k} aria-hidden="true" />)}</div>;

export function Msg({ m }: { m: { text: string; cls: string } | null }) {
  return m ? <p className={"msg " + m.cls} role={m.cls === "bad" ? "alert" : "status"}>{m.text}</p> : null;
}

// said: the text beside it, which often names the eye already ("Refer to cornea OD")
export const EYE = (e?: string | null, said = "") => (e && e !== "NA" && !new RegExp(`\\b${e}\\b`).test(said) ? <span className={"eye " + e.toLowerCase()}>{e}</span> : null);
export const day = (s?: string | null) => (s ? String(s).slice(0, 10) : "");
