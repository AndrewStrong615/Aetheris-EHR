-- Operations: what is planned for one eye, and the operative note the surgeon signs (app/surgery.py). The visits after it are ordinary follow-ups (recalls), so they are booked, missed and overlooked
-- like every other return visit. Nothing here sends, bills or forbids anything.
CREATE TABLE surgeries (
  surgery_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL DEFAULT current_clinic(),
  patient_id   uuid NOT NULL,
  encounter_id uuid,                                                   -- the signed visit that ordered it (NULL: planned on the chart)
  task_id      uuid REFERENCES tasks (task_id),                        -- that visit's order: hidden from the staff's list while this is planned, closed with it
  eye          text NOT NULL CHECK (eye IN ('OD', 'OS')),
  kind         text NOT NULL CHECK (kind ~ '^[a-z_]{2,30}$'),
  name         text NOT NULL CHECK (imaging_text_ok(name, 3, 120)),
  wanted_by    date,                                                   -- the order's words said so ("today", "within a week")
  planned_on   date,                                                   -- NULL: to be booked
  place        text CHECK (imaging_text_ok(place, 2, 120)),
  anesthesia   text CHECK (anesthesia IN ('topical', 'block', 'sedation', 'general')),
  surgeon      uuid NOT NULL REFERENCES users (user_id),
  after_days   int[] NOT NULL DEFAULT '{}' CHECK (cardinality(after_days) <= 6),
  status       text NOT NULL DEFAULT 'planned' CHECK (status IN ('planned', 'done', 'off')),
  off_reason   text CHECK (imaging_text_ok(off_reason, 3, 300)),
  charts       text NOT NULL DEFAULT '',                               -- lens_plan.charts() when somebody last said whose it is
  rev          int NOT NULL DEFAULT 1,                                 -- a page that saw an older one changes nothing
  created_by   uuid NOT NULL DEFAULT current_app_user() REFERENCES users (user_id),
  created_at   timestamptz NOT NULL DEFAULT now(),
  changed_by   uuid NOT NULL DEFAULT current_app_user() REFERENCES users (user_id),
  changed_at   timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT surgery_off_says_why CHECK ((status = 'off') = (off_reason IS NOT NULL)),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);
CREATE INDEX surgeries_patient ON surgeries (patient_id);
CREATE INDEX surgeries_planned ON surgeries (planned_on) WHERE status = 'planned';
CREATE INDEX surgeries_task ON surgeries (task_id) WHERE task_id IS NOT NULL;

-- Every version of an operative note stays. The newest one counts; `withdrawn` = it was written by mistake, and the operation is only planned again.
CREATE TABLE operative_notes (
  op_note_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL DEFAULT current_clinic(),
  patient_id   uuid NOT NULL,
  encounter_id uuid,                                                   -- the operation's own, so that both go to the same person when charts are separated (048)
  surgery_id   uuid NOT NULL REFERENCES surgeries (surgery_id),
  version      int NOT NULL CHECK (version > 0),
  content      jsonb NOT NULL,
  reason       text CHECK (imaging_text_ok(reason, 3, 300)),           -- what was corrected, or why it was taken back
  withdrawn    boolean NOT NULL DEFAULT false,
  signed_by    uuid NOT NULL DEFAULT current_app_user() REFERENCES users (user_id),
  signed_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (surgery_id, version),
  CONSTRAINT op_note_says_why CHECK ((version > 1 OR NOT withdrawn) AND (NOT withdrawn OR reason IS NOT NULL)),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);
CREATE INDEX operative_notes_patient ON operative_notes (patient_id);

-- a follow-up that belongs to an operation: it moves with its day
ALTER TABLE recalls ADD COLUMN surgery_id uuid REFERENCES surgeries (surgery_id), ADD COLUMN after_days int CHECK (after_days BETWEEN 1 AND 730);
CREATE INDEX recalls_surgery ON recalls (surgery_id) WHERE surgery_id IS NOT NULL;
-- a task about one operation ends with it
ALTER TABLE tasks ADD COLUMN surgery_id uuid REFERENCES surgeries (surgery_id);
CREATE INDEX tasks_surgery ON tasks (surgery_id) WHERE surgery_id IS NOT NULL;
-- a treatment that an operative note put on the chart
ALTER TABLE treatments ADD COLUMN surgery_id uuid REFERENCES surgeries (surgery_id);

CREATE FUNCTION surgery_steps() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE standing boolean;
BEGIN
  IF chart_moving(to_jsonb(OLD), to_jsonb(NEW)) THEN RETURN NEW; END IF;   -- two charts of one person are joined (048)
  IF (NEW.patient_id, NEW.eye, NEW.kind, NEW.encounter_id, NEW.task_id, NEW.created_at, NEW.created_by) IS DISTINCT FROM (OLD.patient_id, OLD.eye, OLD.kind, OLD.encounter_id, OLD.task_id, OLD.created_at, OLD.created_by) THEN
    RAISE EXCEPTION 'the patient, the eye and the operation of a plan never change: call it off and plan the right one' USING ERRCODE = 'check_violation';
  END IF;
  SELECT NOT withdrawn INTO standing FROM operative_notes WHERE surgery_id = OLD.surgery_id ORDER BY version DESC LIMIT 1;
  IF OLD.status = 'off' OR OLD.status = 'done' AND NOT (NEW.status = 'planned' AND standing IS FALSE) AND NEW.status <> 'done' THEN
    RAISE EXCEPTION 'this operation is over: %', OLD.status USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = 'done' AND standing IS NOT TRUE THEN
    RAISE EXCEPTION 'an operation is done when its operative note is signed' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER steps BEFORE UPDATE ON surgeries FOR EACH ROW EXECUTE FUNCTION surgery_steps();

DO $$
DECLARE t text; k text;
BEGIN
  FOR t, k IN VALUES ('surgeries', 'surgery_id'), ('operative_notes', 'op_note_id') LOOP
    EXECUTE format('CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION chart_joined()', t);      -- what arrives for a joined chart lands on the kept one (048)
    EXECUTE format('CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION audit_write(%L)', t, k);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic())', t);
    EXECUTE format('GRANT SELECT, INSERT ON %I TO ehr_app', t);
  END LOOP;
END $$;
GRANT UPDATE (name, wanted_by, planned_on, place, anesthesia, surgeon, after_days, status, off_reason, charts, rev, changed_by, changed_at) ON surgeries TO ehr_app;

-- Charts joined by mistake and separated again (048): the operative note, the visits afterwards, the treatment and the tasks go where their operation goes, also of one that no visit ordered.
DO $do$
DECLARE def text := pg_get_functiondef('chart_separate(uuid, text)'::regprocedure); part text[];
        op text := 'x.surgery_id IN (SELECT surgery_id FROM surgeries WHERE encounter_id = ANY($4) OR surgery_id::text IN (SELECT jsonb_array_elements_text($6 -> ''''surgeries'''')))';
BEGIN
  FOREACH part SLICE 1 IN ARRAY ARRAY[
    ['WHEN ''tasks'' THEN ''', 'WHEN ''tasks'' THEN ''' || op || ' OR '],
    ['WHEN ''recalls'' THEN ''', 'WHEN ''recalls'' THEN ''' || op || ' OR '],
    ['SELECT recall_id FROM recalls WHERE encounter_id = ANY($4) OR ', 'SELECT x.recall_id FROM recalls x WHERE x.encounter_id = ANY($4) OR ' || op || ' OR x.'],
    ['ELSE CASE WHEN t.by_visit THEN', 'WHEN ''operative_notes'' THEN ''' || op || '''
                     WHEN ''treatments'' THEN ''x.encounter_id = ANY($4) OR ' || op || '''
                     ELSE CASE WHEN t.by_visit THEN']] LOOP
    IF strpos(def, part[1]) = 0 THEN RAISE EXCEPTION 'chart_separate has changed: look at migration 075 again'; END IF;
    def := replace(def, part[1], part[2]);
  END LOOP;
  EXECUTE def;
END $do$;
