-- Pictures that an eye machine sends by itself (app/machine_pictures.py, ehr/bridge). A picture goes onto a chart without a person only when name, birthday, visit, time, eye and kind are all
-- certain; every other one is HELD here until a technician or doctor says whose it is.

-- 1. Who may send: one key per clinic connection, made on the server by app/connect_machines.py. Only its hash is kept. The API role cannot read this table, it can only ask about one hash.
CREATE TABLE machine_keys (
  key_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL REFERENCES clinics,
  label        text NOT NULL CHECK (length(btrim(label)) BETWEEN 1 AND 80),
  key_hash     bytea NOT NULL UNIQUE,
  created_at   timestamptz NOT NULL DEFAULT now(),
  last_used_at timestamptz,
  disabled_at  timestamptz
);
ALTER TABLE machine_keys ENABLE ROW LEVEL SECURITY;      -- and no policy: nobody but the owner reads it
CREATE FUNCTION machine_key(p_hash bytea) RETURNS TABLE (key_id uuid, clinic_id uuid) LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = public AS $$
  UPDATE machine_keys k SET last_used_at = now() WHERE k.key_hash = p_hash AND k.disabled_at IS NULL RETURNING k.key_id, k.clinic_id
$$;
REVOKE ALL ON FUNCTION machine_key(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION machine_key(bytea) TO ehr_app;

-- 2. Every picture that arrived. 'arriving' = its file is on the way into the image store; a machine that was told "failed" sends it again and the same row goes on.
-- 'filed' = it is the image of the same number (imaging_instances.instance_id = arrival_id) and uses the same stored file, so nothing is copied and nothing can be lost in between.
-- There is no patient number here: until somebody decides, it belongs to nobody. What the file says about its patient is kept only as long as the picture is not filed.
CREATE TABLE imaging_arrivals (
  arrival_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id   uuid NOT NULL DEFAULT current_clinic(),
  status      text NOT NULL DEFAULT 'arriving' CHECK (status IN ('arriving', 'held', 'filed', 'aside')),
  machine     text NOT NULL CHECK (length(machine) BETWEEN 1 AND 80),
  sop_uid     text NOT NULL CHECK (length(sop_uid) <= 64),
  study_uid   text NOT NULL CHECK (length(study_uid) <= 64),
  sha256      text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  object_key  text NOT NULL UNIQUE,
  preview_key text UNIQUE,
  preview_note text,
  modality    text NOT NULL,
  eye         text NOT NULL CHECK (eye IN ('OD', 'OS', 'OU', 'unknown')),
  kind        text CHECK (kind IN ('oct_macula', 'oct_nerve', 'fundus_photo', 'visual_field')),      -- NULL: the file does not say it for certain
  taken_local timestamp,                                  -- the machine's clock
  said_family text, said_given text, said_dob date,       -- what the file says about its patient
  said_chart  uuid,                                       -- our own number in it (from the machine's worklist), if it has one
  said        jsonb,                                      -- the same as the file writes it, every spelling of the name (dicom.inspect's "identity"): what a person's choice is compared with
  info        jsonb NOT NULL,                             -- what the image's row will need; no patient in it (dicom.inspect's "metadata", size, type)
  named       uuid,                                       -- the chart the machine was set to (no key to patients on purpose: it says nothing about whose picture it is, and stays when the picture is filed elsewhere)
  why         text[] NOT NULL DEFAULT '{}',               -- why nobody but a person may file it (codes, machine_pictures.WHY)
  received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  decided_by  uuid REFERENCES users,                      -- who filed it or put it aside; NULL with 'filed': it was certain
  decided_at  timestamptz,
  reason      text CHECK (length(reason) <= 500),         -- why it was put aside
  CHECK ((status = 'aside') = (reason IS NOT NULL)),
  CHECK (status <> 'aside' OR decided_by IS NOT NULL),
  CHECK (status <> 'filed' OR num_nonnulls(said_family, said_given, said_dob, said_chart, said) = 0)
);
CREATE UNIQUE INDEX imaging_arrivals_one ON imaging_arrivals (clinic_id, sop_uid, sha256) WHERE status <> 'filed';
CREATE INDEX imaging_arrivals_held ON imaging_arrivals (clinic_id, received_at) WHERE status = 'held';
CREATE INDEX imaging_arrivals_day ON imaging_arrivals (clinic_id, machine, taken_local);
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON imaging_arrivals FOR EACH ROW EXECUTE FUNCTION audit_write('arrival_id');
ALTER TABLE imaging_arrivals ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON imaging_arrivals USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE ON imaging_arrivals TO ehr_app;

CREATE FUNCTION imaging_arrival_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status = 'filed' THEN
    RAISE EXCEPTION 'this picture is filed: it is an image of a chart now' USING ERRCODE = 'check_violation';
  END IF;
  IF (NEW.arrival_id, NEW.clinic_id, NEW.machine, NEW.sop_uid, NEW.study_uid, NEW.sha256, NEW.object_key, NEW.preview_key, NEW.eye, NEW.taken_local)
     IS DISTINCT FROM (OLD.arrival_id, OLD.clinic_id, OLD.machine, OLD.sop_uid, OLD.study_uid, OLD.sha256, OLD.object_key, OLD.preview_key, OLD.eye, OLD.taken_local) THEN
    RAISE EXCEPTION 'what a machine sent cannot be changed' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = 'filed' AND NOT EXISTS (SELECT 1 FROM imaging_instances i WHERE i.instance_id = NEW.arrival_id AND i.status = 'stored') THEN
    RAISE EXCEPTION 'a picture is filed only as the image of a chart' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER imaging_arrival_rules BEFORE UPDATE ON imaging_arrivals FOR EACH ROW EXECUTE FUNCTION imaging_arrival_rules();

-- 3. Images no person uploaded: the machine stands where the person would.
ALTER TABLE imaging_studies ADD COLUMN sent_by text CHECK (length(sent_by) <= 80);
ALTER TABLE imaging_instances ADD COLUMN sent_by text CHECK (length(sent_by) <= 80), ALTER COLUMN created_by DROP NOT NULL,
  ADD CONSTRAINT imaging_instances_from CHECK (created_by IS NOT NULL OR sent_by IS NOT NULL),
  DROP CONSTRAINT imaging_instances_identity_check_check,
  -- by_number: the file carries this chart's own number and birthday, and its name differs only in accents or added given names
  ADD CONSTRAINT imaging_instances_identity_check_check CHECK (identity_check IN ('match', 'by_number', 'incomplete', 'mismatch_confirmed', 'not_in_file', 'not_applicable'));

-- 4. One DICOM study holds both eyes, and an OCT both the macula and the nerve. Uploaded by hand it stays ONE study here, as before. What a machine sends is laid out by kind and eye, so that each
-- stands beside last time's: several studies may then carry the same number. Of TWO patients, or beside a study of this patient that was uploaded by hand, only when a person has said whose the pictures are
-- (imaging._record refuses it to a machine). A study uploaded by hand shares its number with no other patient, and takes none that is in use. An index cannot say that, so a trigger does, behind a lock on the number.
DROP INDEX imaging_studies_uid;
DROP INDEX imaging_series_uid;
CREATE INDEX imaging_studies_uid_look ON imaging_studies (clinic_id, study_instance_uid) WHERE study_instance_uid IS NOT NULL AND NOT released;
CREATE INDEX imaging_series_uid_look ON imaging_series (clinic_id, series_instance_uid) WHERE NOT released;
CREATE FUNCTION imaging_uid_place() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE bad boolean; uid text := to_jsonb(NEW) ->> TG_ARGV[0];
BEGIN
  IF uid IS NULL OR NEW.released THEN RETURN NULL; END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended(NEW.clinic_id || ' ' || uid, 0));      -- the query below begins after the lock: it sees what the one before has stored
  IF TG_TABLE_NAME = 'imaging_studies' THEN
    SELECT EXISTS (SELECT 1 FROM imaging_studies o JOIN imaging_studies n ON n.study_id = NEW.study_id WHERE o.clinic_id = NEW.clinic_id AND o.study_instance_uid = uid AND NOT o.released
      AND o.study_id <> n.study_id AND (n.sent_by IS NULL OR o.sent_by IS NULL AND o.patient_id <> n.patient_id)) INTO bad;
  ELSE
    SELECT EXISTS (SELECT 1 FROM imaging_series x JOIN imaging_studies o ON o.study_id = x.study_id JOIN imaging_studies n ON n.study_id = NEW.study_id
      WHERE x.clinic_id = NEW.clinic_id AND x.series_instance_uid = uid AND NOT x.released AND x.series_id <> NEW.series_id
      AND (o.study_id = n.study_id OR n.sent_by IS NULL OR o.sent_by IS NULL AND o.patient_id <> n.patient_id)) INTO bad;
  END IF;
  IF bad THEN
    RAISE EXCEPTION 'this DICOM number is already filed elsewhere' USING ERRCODE = 'unique_violation', CONSTRAINT = TG_ARGV[1];
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER imaging_uid_place AFTER INSERT OR UPDATE OF study_instance_uid, released ON imaging_studies FOR EACH ROW EXECUTE FUNCTION imaging_uid_place('study_instance_uid', 'imaging_studies_uid');
CREATE TRIGGER imaging_uid_place AFTER INSERT OR UPDATE OF released ON imaging_series FOR EACH ROW EXECUTE FUNCTION imaging_uid_place('series_instance_uid', 'imaging_series_uid');
