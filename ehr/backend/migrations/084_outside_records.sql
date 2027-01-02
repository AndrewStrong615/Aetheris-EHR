-- A record from another practice's computer (C-CDA or FHIR; app/record_reading.py), filed like any paper from outside. Its lists stand beside its pages until a technician or physician has compared
-- them with the chart (app/outside_records.py); until then the drug checks count them. Whose it is stands on the study alone, as for every paper: joined charts need nothing here.
ALTER TABLE incoming_documents
  ADD COLUMN record    jsonb CHECK (jsonb_typeof(record) = 'object'),      -- what was read out of the file; never changed afterwards
  ADD COLUMN looked_at timestamptz,
  ADD COLUMN looked_by uuid REFERENCES users,
  ADD COLUMN kept      jsonb CHECK (jsonb_typeof(kept) = 'array'),         -- what the press put on the chart: [{table, id, text}]
  ADD CONSTRAINT incoming_documents_looked CHECK ((looked_at IS NULL) = (looked_by IS NULL) AND (looked_at IS NULL) = (kept IS NULL) AND (looked_at IS NULL OR record IS NOT NULL AND status = 'filed'));
GRANT UPDATE (looked_at, looked_by, kept) ON incoming_documents TO ehr_app;

CREATE OR REPLACE FUNCTION incoming_document_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE n int;
BEGIN
  IF NEW.record IS DISTINCT FROM OLD.record THEN
    RAISE EXCEPTION 'what was read out of a record does not change' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.status = 'filed' THEN
    IF OLD.looked_at IS NULL AND NEW.looked_at IS NOT NULL AND to_jsonb(NEW) - '{looked_at,looked_by,kept}'::text[] = to_jsonb(OLD) - '{looked_at,looked_by,kept}'::text[] THEN
      RETURN NEW;      -- once, by the person who compared it with the chart
    END IF;
    RAISE EXCEPTION 'this paper is filed: its pages are on a chart now' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = 'filed' THEN      -- every page of it is on that chart, and none is lost on the way
    SELECT count(*) INTO n FROM imaging_instances i JOIN jsonb_array_elements(NEW.pages) p ON i.instance_id = (p ->> 'id')::uuid WHERE i.study_id = NEW.study_id AND i.status = 'stored';
    IF n <> jsonb_array_length(NEW.pages) THEN
      RAISE EXCEPTION 'a paper is filed only with all of its pages' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.record IS NOT NULL AND NEW.pages IS DISTINCT FROM OLD.pages THEN
      RAISE EXCEPTION 'a record is filed as a whole' USING ERRCODE = 'check_violation';
    END IF;
  ELSIF NEW.pages IS DISTINCT FROM OLD.pages THEN
    RAISE EXCEPTION 'the pages of a waiting paper do not change' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;

ALTER TABLE imaging_studies DROP CONSTRAINT imaging_studies_paper_check, ADD CONSTRAINT imaging_studies_paper_check CHECK (paper IN ('referral', 'report', 'refill', 'insurer', 'records', 'other', 'outside'));
