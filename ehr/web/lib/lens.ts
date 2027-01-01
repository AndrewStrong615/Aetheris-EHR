// What is typed about a cataract lens (components/LensPlan.tsx). A number is taken only in a form that cannot mean two things; the server checks everything again (backend/app/lens_plan.py).
const NUM = /^([+-])?(\d{1,2}|(?=[.,]))(?:[.,](\d{1,2}))?$/;
const plain = (s: string) => s.trim().replace(/[−–]/g, "-").replace(/\s*D$/i, "").replace(/^([+-])\s+/, "$1");

/** "21.5" -> 21.5, "+21,5" -> 21.5, "-2" -> -2; "" -> null; a string = what is wrong with it. */
export function power(s: string): number | null | string {
  const t = plain(s), m = NUM.exec(t);
  if (!t) return null;
  return m ? Number(`${m[1] ?? ""}${m[2] || 0}.${m[3] ?? 0}`) : "Write the power as it is on the box, for example 21.5.";
}
/** The target: a sign is needed, because +0.5 and -0.5 are the mix-up. "0" and "plano" are 0. */
export function target(s: string): number | null | string {
  if (/^(0|0[.,]00?|pl|plano)$/i.test(s.trim())) return 0;
  const n = power(s);
  return typeof n === "string" ? "Write the target with its sign, for example -0.25, or 0." : n !== null && !/^[+-]/.test(plain(s)) ? "Write + or - in front of the target." : n;
}
export const cylinder = (s: string): number | null | string => { const n = power(s); return typeof n === "string" || (n !== null && n <= 0) ? "Write the cylinder as it is on the box, for example 1.5." : n; };
export const axis = (s: string): number | null | string => (!s.trim() ? null : /^\d{1,3}$/.test(s.trim()) && Number(s) >= 1 && Number(s) <= 180 ? Number(s) : "The axis is a whole number from 1 to 180.");
/** As every lens number is written here: "+21.5", "-2.0", "0", "-0.25". The same rule as lens_plan.signed. */
export const signed = (n: number) => (n === 0 ? "0" : `${n > 0 ? "+" : "-"}${Number.isInteger(n) ? Math.abs(n).toFixed(1) : Math.abs(n)}`);
