-- Papers that come in from outside: faxes (only a test line so far) and sheets the front desk scans (app/documents.py). A paper belongs to nobody until a person files it, so there is no patient
-- number here: once it is filed, its pages are the images of a study (instance_id = the page's number, same stored file), and whose it is stands on that study alone. Joined charts need nothing here.
CREATE TABLE incoming_documents (
  document_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id   uuid NOT NULL DEFAULT current_clinic(),
  status      text NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'filed', 'aside')),
  way         text NOT NULL CHECK (way IN ('fax', 'scan')),
  sender      text CHECK (length(sender) BETWEEN 1 AND 80),            -- what the fax line says about who sent it; not checked by anybody
  sha256      text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),         -- of the file as it came
  pages       jsonb NOT NULL CHECK (jsonb_typeof(pages) = 'array' AND jsonb_array_length(pages) BETWEEN 1 AND 60),      -- [{id, sha256, size, text}]: each page is a picture of its own in the image store
  part_of     uuid REFERENCES incoming_documents,                      -- the rest of a paper whose other pages were filed
  note        text CHECK (length(note) <= 1000),                       -- what the front desk must know: why it waits again
  received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  study_id    uuid REFERENCES imaging_studies,
  decided_by  uuid REFERENCES users,
  decided_at  timestamptz,
  reason      text CHECK (length(reason) <= 300),                      -- why it was put aside
  CHECK ((status = 'filed') = (study_id IS NOT NULL)),
  CHECK ((status = 'aside') = (reason IS NOT NULL)),
  CHECK ((status = 'waiting') = (decided_by IS NULL))
);
CREATE UNIQUE INDEX incoming_documents_once ON incoming_documents (clinic_id, sha256) WHERE part_of IS NULL AND status <> 'filed';      -- the same file sent twice is one paper
CREATE INDEX incoming_documents_waiting ON incoming_documents (clinic_id, received_at) WHERE status = 'waiting';
CREATE INDEX incoming_documents_study ON incoming_documents (study_id) WHERE study_id IS NOT NULL;
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON incoming_documents FOR EACH ROW EXECUTE FUNCTION audit_write('document_id');
ALTER TABLE incoming_documents ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON incoming_documents USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT ON incoming_documents TO ehr_app;
GRANT UPDATE (status, pages, study_id, decided_by, decided_at, reason, received_at, note) ON incoming_documents TO ehr_app;

CREATE FUNCTION incoming_document_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE n int;
BEGIN
  IF OLD.status = 'filed' THEN
    RAISE EXCEPTION 'this paper is filed: its pages are on a chart now' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = 'filed' THEN      -- every page of it is on that chart, and none is lost on the way
    SELECT count(*) INTO n FROM imaging_instances i JOIN jsonb_array_elements(NEW.pages) p ON i.instance_id = (p ->> 'id')::uuid WHERE i.study_id = NEW.study_id AND i.status = 'stored';
    IF n <> jsonb_array_length(NEW.pages) THEN
      RAISE EXCEPTION 'a paper is filed only with all of its pages' USING ERRCODE = 'check_violation';
    END IF;
  ELSIF NEW.pages IS DISTINCT FROM OLD.pages THEN
    RAISE EXCEPTION 'the pages of a waiting paper do not change' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER incoming_document_rules BEFORE UPDATE ON incoming_documents FOR EACH ROW EXECUTE FUNCTION incoming_document_rules();

-- What a filed paper is. Only a report (or one that nobody could name) waits for a physician to read it; a referral is read at the visit, and an insurer's letter is the front desk's work.
ALTER TABLE imaging_studies ADD COLUMN paper text CHECK (paper IN ('referral', 'report', 'refill', 'insurer', 'records', 'other')), ADD CONSTRAINT imaging_studies_paper CHECK (paper IS NULL OR kind = 'outside_report');

-- A key is for ONE thing: the fax line's takes in papers and cannot ask who is here today, a machine's key sends pictures and no papers.
ALTER TABLE machine_keys ADD COLUMN opens text NOT NULL DEFAULT 'pictures' CHECK (opens IN ('pictures', 'fax'));
CREATE OR REPLACE FUNCTION machine_key(p_hash bytea) RETURNS TABLE (key_id uuid, clinic_id uuid) LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = public AS $$
  UPDATE machine_keys k SET last_used_at = now() WHERE k.key_hash = p_hash AND k.disabled_at IS NULL AND k.opens = 'pictures' RETURNING k.key_id, k.clinic_id
$$;
CREATE FUNCTION fax_key(p_hash bytea) RETURNS TABLE (key_id uuid, clinic_id uuid) LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = public AS $$
  UPDATE machine_keys k SET last_used_at = now() WHERE k.key_hash = p_hash AND k.disabled_at IS NULL AND k.opens = 'fax' RETURNING k.key_id, k.clinic_id
$$;
REVOKE ALL ON FUNCTION fax_key(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fax_key(bytea) TO ehr_app;
