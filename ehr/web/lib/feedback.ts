// "How was your visit?" in words, for the patient's page, the patient list and the report (backend/app/feedback.py). Pure.
export const RATING: Record<number, string> = { 5: "Very good", 4: "Good", 3: "Okay", 2: "Poor", 1: "Very poor" };
export const GROUP: Record<string, string> = { seen: "Everybody seen here in the last 3 years", doctor: "The patients of one doctor", away: "Not seen for over a year" };
/** What somebody answered, in one line: the words themselves stand beside it. */
export const answered = (x: { rating: number | null; worse: boolean | null }) => [x.rating && RATING[x.rating], x.worse && "eyes got worse since"].filter(Boolean).join(", ") || "No rating";
/** The text as it arrives (text_replies.json, "notice"). */
export const asText = (clinic: { name: string; phone: string | null }, words: string) => { const w = words.trim(); return `${clinic.name}: ${w}${/[.!?]$/.test(w) ? "" : "."} Questions: call ${clinic.phone ?? "(no phone on file)"}. Reply STOP for no more texts.`; };
