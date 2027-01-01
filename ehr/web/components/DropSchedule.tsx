// The large sheet "Your eye drops" behind the take-home page (backend/app/drop_schedule.py decides every word and every mark; nothing is worked out here).
// A mark stands only where the directions are certain. Everything else is the doctor's own words across the row, or "Ask us before you leave".
type Step = { when: string | null; times: number[] | null; how: string };
type Row = { name: string; eye: string; how: string; said: string[]; ask: string | null; since: string | null; steps: Step[] | null };
export type Schedule = { times: string[]; rows: Row[]; stop: string[]; elsewhere: string[]; last: string[] };

export function DropSchedule({ c }: { c: any }) {
  const s: Schedule = c.schedule;
  const course = s.rows.some((r) => r.steps?.some((x) => x.when)), wide = s.times.length + (course ? 1 : 0);      // the column "When" only where something changes after some days
  return <section className={course ? "drops course" : "drops"} data-testid="drop-schedule">
    <header><b>{c.clinic}</b>{c.phone && <b className="phone">{c.phone}</b>}</header>
    <h1>Your eye drops</h1>
    <p className="who">{c.patient}, born {c.dob}. From your visit on {c.visit}. Throw away older sheets.</p>
    <table><thead><tr><th>Bottle and eye</th>{course && <th className="whenever">When</th>}{s.times.map((t) => <th key={t} className="time">{t}</th>)}</tr></thead>
      {s.rows.map((r, i) => {
        const bottle = (n: number) => <th scope="rowgroup" rowSpan={n}><b className="bottle">{r.name}</b>{r.eye && <b className="side-of">{r.eye.toUpperCase()}</b>}
          {r.steps && <span className="how">{r.how}</span>}{r.since && <span className="how">{r.since}</span>}</th>;
        if (!r.steps) return <tbody key={i}><tr>{bottle(1)}<td colSpan={wide}>{r.how && <p>{r.how}</p>}{r.said.map((x) => <p key={x}>Your doctor also wrote: “{x}”</p>)}{r.ask && <p><b>{r.ask}.</b></p>}</td></tr></tbody>;
        return <tbody key={i}>{r.steps.map((x, k) => <tr key={k}>{k === 0 && bottle(r.steps!.length)}
          {course && <td colSpan={x.how ? 1 : wide}>{x.when ? <b>{x.when}</b> : "Every day"}{x.when && /\bfor /i.test(x.when) && <span className="dates">from <i /> to <i /></span>}</td>}
          {x.how && (x.times ? s.times.map((t, n) => <td key={t} className="mark">{x.times!.includes(n) && <svg viewBox="0 0 24 24" role="img" aria-label={`yes, ${t}`}><path d="M4 13l5 6L20 5" /></svg>}</td>)
            : <td colSpan={s.times.length}>{x.how}{/^(once|1 time|one time|daily|every day)/.test(x.how) && <span className="dates">always at the same time: <i /></span>}</td>)}</tr>)}</tbody>;
      })}</table>
    {s.stop.length > 0 && <p className="stopped"><b>Do not use any more: {s.stop.join("; ")}.</b></p>}
    {s.rows.length > 1 && <p>Wait at least 5 minutes between two different drops in the same eye.{s.last.length > 0 && ` Use ${s.last.join(" and ")} last, at least 10 minutes after the other drops.`}</p>}
    {s.elsewhere.length > 0 && <p>Not on this sheet: {s.elsewhere.join(", ")}. See the first page.</p>}
    <p>If this sheet and what your doctor told you are not the same, ask us before you leave{c.phone ? <>, or call <b className="phone">{c.phone}</b></> : ""}.</p>
  </section>;
}
