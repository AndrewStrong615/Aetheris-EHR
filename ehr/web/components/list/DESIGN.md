# Calm rows: how a list and a short form look

2027-01-01, andrew: "I feel like your button maxing right now be creative dot juts make a bunch of buttons it makes the ehr look cluttered and not neat". Used by the patient list (`Rows.tsx`), the
Claims page (`../ClaimRows.tsx`) and check out (`../CheckOut.tsx`). Use it for every new list or short form. What is borrowed: rows without buttons and one black button
([folk](https://mobbin.com/screens/ca528168-c5e3-4324-a5af-3820842dd207)), rows that open at their arrow ([Expensify](https://mobbin.com/screens/e5cfcfaf-ecff-4acc-823e-9f042279be12)), a choice that is one
line of the slip ([Contra](https://mobbin.com/screens/4b8a9b02-0505-45d3-b7aa-83d8de510699)).

## Rules

1. **One real button on the page**, black, and it is the next thing to do. In the list that is the row that must not wait, else who stands at the desk to leave, else the next one (`solid` in
   `app/patients/page.tsx`). At most one more with an edge stands in the head of the page ("+ Book").
   A step that somebody must ask about first ("Record it as it is") is never the black one.
2. **Every other step is a word** (`Word`, class `word`): strong ink, no box, always at the right end of its row, grey under the mouse. It still does its thing with one press.
3. **The row opens, not a button in it.** A press anywhere on the row, or its arrow (`Arrow`) for the keyboard and a screen reader, unfolds it in place. There stands what is needed rarely, in words (`Choices`).
   No "Show", no dots, no menu over the page. A row of a visit goes to the visit; its arrow still opens it.
4. **A choice of two to four is one tray** (class `tray`): one control, the chosen one black. Nothing that is a fact (how somebody paid) is chosen in advance.
5. **A form is a line that says its answer**: "Next visit Thu, Apr 1, 9:00 AM", with "Change". The boxes stand behind that word, and open by themselves only when there is no answer yet.
6. **The button says all it will do**, from what is chosen right now: "Book, take $40 and print".
7. **A state is a dot and a word** (`.pill` inside `.one`), so that it never looks like something to press. Colours as everywhere: red and amber = how urgent.
8. What an agent did stands in one plain line below the list, never in a box.

## What must never be folded away

Urgent and late (red, amber) stand in the closed row. So does "Also: ..." with what waits inside, red when it must not wait. A warning about what is filled in (somebody else has that time, the clinic is
closed, later than the doctor asked) stays in sight when its boxes are closed. Wrong insurance, an open form, an error.

## Not to break

- The row's arrow is a real button with `aria-expanded` and the patient's name; words are buttons too, 44 px high on a tablet, at least 4.5 : 1.
- A row that is open belongs to ONE entry (`of` in `PatientRow`): when the list changes under it, it closes; its steps never become those of another booking.
- A press within 0.7 s after the list has moved does nothing; the second press of a double click does nothing (`Word`).
- Marking words in a row with the mouse does not open it (`onRow`).
- Words that act are allowed only in the places named in `PLACES` of `e2e/buttons_real.js`; anywhere else an action still looks like a button. A new list goes into that line.
- `e2e/desk_real.js` and `billing_real.js` count: at most one step on a row, one button that looks like one on the page.
