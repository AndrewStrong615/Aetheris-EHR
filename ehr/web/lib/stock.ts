// What a barcode on a drug box says (GS1: product number, last day, lot). A number that cannot be read for sure is left empty: a wrong lot or last day would be worse than typing it.
export type Lot = { lot_id: string; product: string; lot: string; lot_key: string; expires_on: string; source: Source; gtin: string | null; left: number; expired?: boolean; used?: boolean; office_id?: string | null; office?: string | null };
export type Source = "bought" | "sample" | "pharmacy";
export type Product = { product: string; office_id?: string | null; office?: string | null; left: number; lately: number; news: string[]; lots: Lot[] };
export type Drawn = { draw_id: string; eye: string; drug: string; lot: string; expires_on: string; source: Source; by: string; warn: string[] };
export const PAID: Record<Source, string> = { bought: "Bought", sample: "Free samples", pharmacy: "From a patient’s pharmacy" };

/** "Lot # ab-123" and "AB123" are one lot (backend app/stock.py key). */
export const lotKey = (s: string) => /[^\x00-\x7f]/.test(s) ? "" : s.replace(/^\s*lot\b(?:\s*(?:no|number)\b)?/i, "").toUpperCase().replace(/[^A-Z0-9]/g, "");

export type Scan = { gtin: string; lot: string | null; expires: string | null };
const GS = "\x1d", TYPED = /<GS>|\{GS\}|\^\]|\u241d|\|/gi /* how some scanners type the separator */, FIXED: Record<string, number> = { "01": 14, "17": 6, "11": 6, "13": 6, "15": 6 }, FREE = ["10", "21"];      // number behind each mark; lot and serial number end at a separator or at the end
const sum = (g: string) => [...g].reduce((n, c, i) => n + Number(c) * (i % 2 ? 1 : 3), 0) % 10 === 0;
function date(d: string): string | null {
  if (Number(d.slice(0, 2)) > 50) return null;      // 51 to 99 stand for 1951 to 1999
  const y = 2000 + Number(d.slice(0, 2)), m = Number(d.slice(2, 4)), last = new Date(Date.UTC(y, m, 0)).getUTCDate(), day = Number(d.slice(4)) || last;      // day 00 = the month's last day
  return m < 1 || m > 12 || day > last ? null : `${y}-${d.slice(2, 4)}-${String(day).padStart(2, "0")}`;
}
/** Null: this is no barcode of a drug box (a lot number that was typed, for example). */
export function readCode(raw: string): Scan | null {
  let s = raw.replace(TYPED, GS).replace(/^[ \t\r\n]+|[ \t\r\n]+$/g, "").replace(/^\](?:d2|C1|e0|Q3)/, "").replace(new RegExp(`${GS}+$`), "");      // one at the very end proves nothing
  const parts: [string, string][] = [], open = /^\(\d\d\)/.test(s);
  let sure = true;
  if (open) { s = s.replace(/\s/g, ""); for (const m of s.matchAll(/\((\d\d)\)([^(]*)/g)) parts.push([m[1], m[2]]); if (parts.map(([a, v]) => `(${a})${v}`).join("") !== s) return null; }
  else {
    s = s.replace(new RegExp(`^${GS}`), "");
    const marks = s.includes(GS);
    while (s) {
      const a = s.slice(0, 2), n = FIXED[a];
      if (n) { if (s.length < 2 + n) return null; parts.push([a, s.slice(2, 2 + n)]); s = s.slice(2 + n).replace(new RegExp(`^${GS}`), ""); continue; }
      if (!FREE.includes(a)) return null;
      const end = s.indexOf(GS), v = end < 0 ? s.slice(2) : s.slice(2, end);
      // many scanners swallow the separator: then nobody can tell where the lot ends, unless nothing in it looks like the beginning of another number (GS1's list: serial, count, prices, dates, ...)
      if (!marks && /.(?:(?:10|2[12]|235|24[0-3]|25[0-5]|4[0-2]\d|7[01]\d|7[1-3]\d|80\d\d|9\d)[^]|3[07]\d|3[1-6]\d{8}|39\d{3}|1[1-7]\d{6}|0[0-2]\d{14})/.test(v)) sure = false;
      parts.push([a, v]); s = end < 0 ? "" : s.slice(end + 1);
    }
  }
  const of = (a: string) => { const all = parts.filter(([x]) => x === a).map(([, v]) => v); return all.length === 1 ? all[0] : null; }, gtin = of("01");
  if (!gtin || !/^\d{14}$/.test(gtin) || !sum(gtin)) return null;      // the last digit checks the others
  const lot = sure ? of("10") : null, until = of("17");
  return { gtin, lot: lot && /^[A-Za-z0-9\/._-]{1,20}$/.test(lot) && lotKey(lot) ? lot : null, expires: until && /^\d{6}$/.test(until) ? date(until) : null };
}

/** The lot on the shelf that was scanned, or whose number was typed. Two that fit (bought, and the same lot as a sample) = none: a person chooses. */
export function findLot(text: string, lots: Lot[]): Lot | "several" | null {
  const c = readCode(text), k = lotKey(c ? c.lot ?? "" : text);
  if (!k) return null;
  const names = new Set(c ? lots.filter((l) => l.gtin === c.gtin).map((l) => l.product) : []);      // a box whose product number is known is never taken for another drug with the same lot number
  const fits = lots.filter((l) => l.lot_key === k && (!c || (names.size ? names.has(l.product) : !l.gtin)));
  return fits.length > 1 ? "several" : fits[0] ?? null;
}

const mg = (s: string) => Number(/(\d*\.?\d+)\s*mg\b/i.exec(s)?.[1] ?? 0);
const brand = (s: string) => (/\(([^)]+)\)/.exec(s)?.[1] ?? s).toLowerCase().trim();
/** Was this one written down as given? Only for the quiet line in the signing window: what was taken out and is not in the note. */
export const inNote = (d: Drawn, rows: { eye: string; drug: string | null }[]) => rows.some((r) => r.eye === d.eye && (!r.drug || brand(r.drug) === brand(d.drug)));
/** One name for one product in the drug question: "aflibercept (Eylea)" and "aflibercept 2 mg (Eylea)", never Lucentis 0.3 mg and 0.5 mg. */
export const sameDrug = (a: string, b: string) => brand(a) === brand(b) && !(mg(a) && mg(b) && mg(a) !== mg(b));
