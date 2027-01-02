// The day of a message as people say it: "today 9:15 AM", "yesterday 4:02 PM", "Dec 28".
import { clock, dateWords } from "./time";

const day = (d: Date) => d.toLocaleDateString("en-CA");
export const ago = (at: string, now = new Date()) => {
  const on = day(new Date(at)), yesterday = day(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1));
  return on === day(now) ? `today ${clock(at)}` : on === yesterday ? `yesterday ${clock(at)}` : dateWords(on);
};
