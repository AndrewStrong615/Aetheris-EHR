// Who is offered which freed time (lib/waiting.ts) and what kind of visit a reason means (lib/visitTypes.ts). No browser: node --experimental-transform-types e2e/waiting_unit.mjs
// SEED=, N= : random lists against a second account of the rules.
const { offer, suits } = await import("../lib/waiting.ts"), { kindOf } = await import("../lib/visitTypes.ts");
let bad = 0; const is = (what, got, want) => { if (JSON.stringify(got) !== JSON.stringify(want)) { bad++; console.log(`FAILED: ${what} -> ${JSON.stringify(got)}, wanted ${JSON.stringify(want)}`); } };

const KINDS = { injection: ["Eylea, right eye", "intravitreal injection", "Avastin OS", "wet AMD, Vabysmo #3", "IVT OS", "shot in the eye", "Eylea OD, 4 weeks after cataract surgery", "post-op, Avastin left eye"], laser: ["SLT, right eye", "YAG capsulotomy OS", "laser for a retinal tear", "LPI both eyes"],
  "post-op": ["post op day 1", "post-op cataract", "after cataract surgery, one week", "1 week after surgery"], testing: ["visual field", "HVF 24-2 both eyes", "OCT of the nerve and visual field", "OCT only", "biometry"],
  glasses: ["glasses check", "refraction", "contact lens fitting", "new glasses"], new: ["new patient, cataract"],
  "follow-up": ["severe pain since Eylea yesterday", "vision worse after Eylea", "red painful eye after Avastin", "red eye, conjunctival injection, pain", "eye injection and discharge", "sore and blurry since Eylea yesterday", "flashes and floaters, needs glasses", "chemical splash, wearing contacts", "post-op, red and painful", "", "glaucoma follow-up", "pressure check", "visual field and pressure check", "eye pain", "pain since the injection", "red eye after laser", "redness, no injections", "ulcer, contacts overnight", "sudden loss of vision", "diabetic eye exam", "test drops for allergy", "cataract evaluation"] };
for (const [k, all] of Object.entries(KINDS)) for (const r of all) is(`kind of "${r}"`, kindOf(r), k);
is("registered a moment ago", kindOf("blurry vision", true), "new"); is("new, but after surgery elsewhere", kindOf("post op day 1", true), "post-op");

const seed = Number(process.env.SEED ?? 7), N = Number(process.env.N ?? 20000); let s = seed; const rnd = (n) => { s = (s * 1103515245 + 12345) % 2147483648; return Math.floor((s / 2147483648) * n); }, flip = () => rnd(2) === 0;
const day = (n) => `2027-03-${String(1 + n).padStart(2, "0")}`, at = (d, m) => `${day(d)}T${String(9 + Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}:00.000Z`;
let given = 0;
for (let i = 0; i < N; i++) {
  const free = Array.from({ length: rnd(6) }, (_, k) => { const d = rnd(10), m = rnd(24) * 10; return { freed_id: `f${k}`, provider_id: `d${rnd(2)}`, provider: "x", starts_at: at(d, m), day: day(d), room: [10, 15, 20, 40, 90][rnd(5)] }; });
  const waiting = Array.from({ length: rnd(7) }, (_, k) => { const d = rnd(14); return { appointment_id: `a${k}`, patient_id: `p${k}`, provider_id: `d${rnd(2)}`, starts_at: at(d, 0), day: day(d), minutes: [15, 20, 40][rnd(3)], sooner_since: at(0, rnd(5)), sooner_note: null, sooner_no: flip() ? [] : [`f${rnd(6)}`],
    not_before: flip() ? null : day(rnd(12)), late: rnd(4) === 0, other_days: flip() ? [] : [day(rnd(10))] }; });
  const got = offer(free, waiting), T = (x) => Date.parse(x.starts_at), of = (w) => got.find((o) => o.w === w), fits = (f, w) => f.provider_id === w.provider_id && new Date(f.day) < new Date(w.day) && f.room >= w.minutes && (!w.not_before || new Date(f.day) >= new Date(w.not_before)) && w.other_days.indexOf(f.day) < 0 && w.sooner_no.indexOf(f.freed_id) < 0;
  const before = (a, b) => (a.late !== b.late ? a.late : a.sooner_since !== b.sooner_since ? a.sooner_since < b.sooner_since : a.appointment_id < b.appointment_id);
  given += got.length;
  const say = (x) => { bad++; if (bad < 8) console.log(`FAILED: SEED=${seed} list ${i}: ${x}\n${JSON.stringify({ free, waiting, got: got.map((o) => [o.f.freed_id, o.w.appointment_id]) })}`); };
  for (const o of got) { if (!fits(o.f, o.w)) say(`${o.w.appointment_id} is offered a time that does not suit`); if (!suits(o.f, o.w)) say("suits() disagrees"); }
  if (new Set(got.map((o) => o.w.appointment_id)).size !== got.length || new Set(got.map((o) => o.f.freed_id)).size !== got.length) say("somebody, or a time, twice");
  for (const a of got) for (const b of got) if (a !== b && a.f.provider_id === b.f.provider_id && T(a.f) < T(b.f) + b.w.minutes * 6e4 && T(b.f) < T(a.f) + a.w.minutes * 6e4) say("two offers over the same minutes");
  const clear = (f, w, among) => !among.some((o) => o.f.provider_id === f.provider_id && T(f) < T(o.f) + o.w.minutes * 6e4 && T(o.f) < T(f) + w.minutes * 6e4);
  for (const w of waiting) if (!of(w)) for (const f of free) if (fits(f, w)) {      // nobody is passed over: that time went to somebody who comes first, or its minutes are promised
    const o = got.find((x) => x.f === f); if (o ? !before(o.w, w) && clear(f, w, got.filter((x) => x !== o && T(x.f) <= T(f))) : clear(f, w, got)) say(`${w.appointment_id} is passed over for ${f.freed_id}`); }
}
console.log(bad ? `${bad} FAILED` : `waiting list: ${N} random lists, ${given} offers, all right (SEED=${seed})`); process.exit(bad ? 1 : 0);
