-- Measurements of the special exams that somebody typed into boxes before the note was made: how the eyes stand, the eyelids, the shape of the cornea, the numbers
-- before laser vision correction. Written by the page in whole sentences with the eye in them, one exam per line (web/lib/encounter/special.ts), so that every
-- reader of the chart understands them without the boxes. What is dictated stays in test_results, the physician's own words; neither ever overwrites the other.
ALTER TABLE clinical_findings ADD COLUMN special_tests text CHECK (length(special_tests) <= 2000);
