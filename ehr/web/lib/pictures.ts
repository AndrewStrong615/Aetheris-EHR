// Pictures of the eye machines that wait for a person (components/Arrivals.tsx). Pure.
/** Whose row an entry stands on. Two likely charts are nobody's: neither of them may look chosen. */
export const ofWhom = <T,>(g: { likely: T[] | null }): T | null => (g.likely?.length === 1 ? g.likely[0] : null);
/** What the server counts for a patient in /arrivals/news, out of the studies a page holds: another number there = the page is out of date. */
export const imagesOf = (studies: any[]) => studies.reduce((n, s) => n + 1 + (s.image_revision ?? 0), 0);
