-- The day of an operation in the clinic's own surgery center, from arrival to going home (app/surgery_day.py). Off until an administrator switches it on in Settings; then the operations of 077 get a record
-- of their day. What was written never changes: a correction or taking back is a new row that names the one it replaces. Nothing here sends, bills or forbids anything.
ALTER TABLE clinics ADD COLUMN surgery_center boolean NOT NULL DEFAULT false;
GRANT UPDATE (surgery_center) ON clinics TO ehr_app;

-- who gives the anesthesia, when it is not the surgeon: that physician's own list shows the patient
ALTER TABLE surgeries ADD COLUMN anesthetist uuid REFERENCES users (user_id);
GRANT UPDATE (anesthetist) ON surgeries TO ehr_app;

CREATE TABLE surgery_entries (
  entry_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL DEFAULT current_clinic(),
  patient_id   uuid NOT NULL,
  encounter_id uuid,                                                   -- the operation's own, so that both go to the same person when charts are separated (048)
  surgery_id   uuid NOT NULL REFERENCES surgeries (surgery_id),
  day          date NOT NULL,                                          -- the day the operation was planned for when this was written: put off, it is not about the new day
  part         text NOT NULL CHECK (part IN ('arrival', 'anesthesia', 'timeout', 'vitals', 'drug', 'moment', 'release', 'home')),
  content      jsonb NOT NULL,
  replaces     uuid UNIQUE REFERENCES surgery_entries (entry_id),      -- one correction per row, and then the correction is corrected
  reason       text CHECK (imaging_text_ok(reason, 3, 300)),
  withdrawn    boolean NOT NULL DEFAULT false,
  recorded_by  uuid NOT NULL DEFAULT current_app_user() REFERENCES users (user_id),
  recorded_at  timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT surgery_entry_says_why CHECK ((replaces IS NULL) = (reason IS NULL) AND (replaces IS NOT NULL OR NOT withdrawn)),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);
CREATE INDEX surgery_entries_patient ON surgery_entries (patient_id);
CREATE INDEX surgery_entries_surgery ON surgery_entries (surgery_id, day);

CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON surgery_entries FOR EACH ROW EXECUTE FUNCTION chart_joined();      -- what arrives for a joined chart lands on the kept one (048)
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON surgery_entries FOR EACH ROW EXECUTE FUNCTION audit_write('entry_id');
ALTER TABLE surgery_entries ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON surgery_entries USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT ON surgery_entries TO ehr_app;                    -- never changed, never deleted

-- Charts joined by mistake and separated again: the record of the day goes where its operation goes, as the operative note does (077).
DO $do$
DECLARE def text := pg_get_functiondef('chart_separate(uuid, text)'::regprocedure); note text := 'WHEN ''operative_notes'' THEN ';
BEGIN
  IF strpos(def, note) = 0 THEN RAISE EXCEPTION 'chart_separate has changed: look at migration 087 again'; END IF;
  EXECUTE replace(def, note, 'WHEN ''surgery_entries'' THEN ' || substr(def, strpos(def, note) + length(note), strpos(substr(def, strpos(def, note) + length(note)), 'WHEN ') - 1) || note);
END $do$;
