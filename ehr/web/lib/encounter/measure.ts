// Zooming and measuring on a picture of an eye: the arithmetic alone, without a screen (e2e/measure_unit.mjs). components/PictureView.tsx draws it.
// A LENGTH IN MILLIMETRES STANDS ONLY WHERE THE FILE OF THE PICTURE STATES ITS SIZE (backend/app/dicom.py, _scale). Without it a photo can only be compared with itself ("0.6 of line 1"),
// and a picture whose pixels may be longer than they are high (an OCT, a map, an ultrasound) gets no number at all.
/** A place on the picture: 0 to 1 across and down, so that zoom, window and the size of the preview change nothing. */
export type Pt = { x: number; y: number };
export type Line = { a: Pt; b: Pt };
export type Size = { w: number; h: number };
/** mm of the whole picture, across and down. about: both worked out for an average eye (a photo of the retina); in an OCT only the size across is, its depth is measured. */
export type Scale = { across: number; down: number; about: boolean };

const PHOTOS = ["fundus_photo", "autofluorescence", "angiography", "front_photo"];
const num = (v: unknown) => typeof v === "number" && Number.isFinite(v) && v > 0 ? v : null;

/** shown = the preview as it was loaded: a smaller copy of the frame. One of another shape is not that frame, so nothing is measured on it. */
export function scaleOf(i: any, kind: string, shown: Size): Scale | null {
  const m = i?.metadata ?? {}, mm = m.PixelSpacingMm, rows = num(m.Rows), cols = num(m.Columns);
  if (i?.format !== "dicom" || !Array.isArray(mm) || mm.length !== 2 || !num(mm[0]) || !num(mm[1]) || !rows || !cols || !num(shown.w) || !num(shown.h)) return null;
  if (Math.abs(shown.w / shown.h / (cols / rows) - 1) > 0.01) return null;
  const about = !!m.PixelSpacingNominal;
  // the average eye speaks of the retina: on the front of the eye, on a map or an ultrasound that number means nothing
  if (about && !["fundus_photo", "autofluorescence", "angiography", "oct_macula", "oct_nerve"].includes(kind)) return null;
  if (m.Modality !== (about ? "OP" : "OPT")) return null;
  return { across: mm[1] * cols, down: mm[0] * rows, about };
}

/** May lines on it be compared with each other without a size? Only a photo: its pixels are as high as they are wide. */
export const comparable = (i: any, kind: string) => PHOTOS.includes(kind) && i?.metadata?.Modality !== "OPT" && !skewed(i);
const skewed = (i: any) => { if (i?.metadata?.PixelsNotSquare) return true; const mm = i?.metadata?.PixelSpacingMm; return Array.isArray(mm) && Math.abs(mm[0] / mm[1] - 1) > 0.01; };

export const mmOf = (l: Line, s: Scale) => Math.hypot((l.b.x - l.a.x) * s.across, (l.b.y - l.a.y) * s.down);
/** Is this length measured, not worked out for an average eye? Only the depth of an OCT is: a line that goes (nearly) straight down. */
export const sure = (l: Line, s: Scale) => !s.about && Math.abs(l.b.x - l.a.x) * s.across <= 0.2 * mmOf(l, s);
const pixels = (l: Line, s: Size) => Math.hypot((l.b.x - l.a.x) * s.w, (l.b.y - l.a.y) * s.h);

/** "291 µm", "1.42 mm", "about 1.7 mm" (an average eye: no more digits than that is worth). */
export const length = (mm: number, about: boolean) => about ? `about ${mm < 0.1 ? mm.toFixed(2) : mm.toFixed(1)} mm` : mm < 0.9995 ? `${Math.round(mm * 1000)} µm` : `${mm.toFixed(2)} mm`;

/** What stands at each line. "" = this picture cannot say how long it is. */
export function told(lines: Line[], i: any, kind: string, shown: Size): string[] {
  const s = scaleOf(i, kind, shown), part = comparable(i, kind) && lines.length ? pixels(lines[0], shown) : 0;
  return lines.map((l, n) => {
    const ratio = part > 0 && n ? `${(pixels(l, shown) / part).toFixed(2)} of line 1` : "";
    return s ? length(mmOf(l, s), !sure(l, s)) + (ratio && ` (${ratio})`) : ratio || (part > 0 && lines.length > 1 ? "counts as 1" : "");
  });
}

const EYE: Record<string, string> = { OD: ", right eye", OS: ", left eye", OU: ", both eyes" };
/** The same as one sentence for the read, in the physician's own box, with the eye of the picture: one scan may hold both. "" = nothing that could be said. */
export function sentence(lines: Line[], i: any, kind: string, shown: Size): string {
  const s = scaleOf(i, kind, shown), all = told(lines, i, kind, shown), on = `Measured by hand on the picture${EYE[i?.laterality] ?? ""}`;
  if (s && lines.length) return `${on}: ${all.map((t, n) => (all.length > 1 ? `line ${n + 1} ${t}` : t)).join(", ")}.`;
  const rest = all.slice(1).filter(Boolean);
  return rest.length ? `${on}, no size on file: ${rest.map((t, n) => `line ${n + 2} is ${t}`).join(", ")}.` : "";
}

export const MOST_WORDS = 2000;      // of a read (backend ReadIn)
/** One text behind another one, as a sentence of its own. */
export const behind = (a = "", b = "") => !a.trim() || !b ? a.trim() || b : `${a.trim()}${/[.!?;:,]$/.test(a.trim()) ? " " : ". "}${b}`;
/** Measured words into a text: in the place of what this view wrote before (old), if that still stands there, else behind it. null = no room: never a part of them, half a number is another number. */
export function into(text: string, words: string, old = ""): string | null {
  const all = old && text.includes(old) ? text.replace(old, () => words) : behind(text, words);
  return all.length > MOST_WORDS ? null : all;
}

/** A bar of a round length, 50 to 170 dots long on the screen. perMm = dots of the screen for one millimetre. */
export function bar(perMm: number): { mm: number; px: number } | null {
  const mm = [0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10].find((v) => v * perMm >= 50);
  return mm && mm * perMm <= 400 ? { mm, px: mm * perMm } : null;
}

// ---- the window on the picture ----
/** k = zoom, 1 = the whole picture; x, y = the place of the picture in the middle of the window. */
export type View = { k: number; x: number; y: number };
export const WHOLE: View = { k: 1, x: 0.5, y: 0.5 };
export const MOST = 16;
/** Dots of the screen for the whole picture at this zoom. */
export const drawn = (shown: Size, box: Size, k: number): Size => { const f = Math.min(box.w / shown.w, box.h / shown.h) * k; return { w: shown.w * f, h: shown.h * f }; };
const within = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
/** Never past the edge of the picture: what does not fill the window stays in its middle. */
export function hold(v: View, shown: Size, box: Size): View {
  const k = within(v.k, 1, MOST), d = drawn(shown, box, k), mx = Math.min(0.5, box.w / 2 / d.w), my = Math.min(0.5, box.h / 2 / d.h);
  return { k, x: within(v.x, mx, 1 - mx), y: within(v.y, my, 1 - my) };
}
/** The place of the picture under a dot of the window (not held inside 0 to 1). */
export const placeAt = (v: View, shown: Size, box: Size, px: number, py: number): Pt => { const d = drawn(shown, box, v.k); return { x: v.x + (px - box.w / 2) / d.w, y: v.y + (py - box.h / 2) / d.h }; };
export const dotOf = (v: View, shown: Size, box: Size, p: Pt) => { const d = drawn(shown, box, v.k); return { x: box.w / 2 + (p.x - v.x) * d.w, y: box.h / 2 + (p.y - v.y) * d.h }; };
/** Zoomed to k; what lies under the dot stays under it. */
export function zoomAt(v: View, shown: Size, box: Size, k: number, px: number, py: number): View {
  const p = placeAt(v, shown, box, px, py), d = drawn(shown, box, within(k, 1, MOST));
  return hold({ k, x: p.x - (px - box.w / 2) / d.w, y: p.y - (py - box.h / 2) / d.h }, shown, box);
}
/** What one picture was moved by, done to the other one as well: two pictures laid on each other by hand stay so. */
export const follow = (was: View, now: View, other: View): View => ({ k: other.k * now.k / was.k, x: other.x + now.x - was.x, y: other.y + now.y - was.y });
export const onPicture = (p: Pt): Pt => ({ x: within(p.x, 0, 1), y: within(p.y, 0, 1) });
