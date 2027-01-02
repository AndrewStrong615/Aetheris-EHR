-- Consent forms, read and signed by the patient on the clinic's tablet (app/consents.py, app/consent_forms.py). Built on the tablet check-in of migration 071.

-- 1. One switch per clinic, off until an administrator turns it on (Settings).
ALTER TABLE clinics ADD COLUMN consent_forms boolean NOT NULL DEFAULT false;
GRANT UPDATE (consent_forms) ON clinics TO ehr_app;

-- 2. The clinic's own wording. Ours (coding_data/consent_forms.json) are examples; a row here takes their place once somebody is named who approved it. Never changed: the newest row counts.
CREATE TABLE consent_texts (
  text_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id   uuid NOT NULL DEFAULT current_clinic() REFERENCES clinics,
  form        text NOT NULL,
  sheet       text NOT NULL CHECK (length(sheet) BETWEEN 50 AND 20000),
  statement   text NOT NULL CHECK (length(statement) BETWEEN 20 AND 3000),
  approved_by text NOT NULL CHECK (length(approved_by) BETWEEN 3 AND 200),
  saved_by    uuid NOT NULL REFERENCES users,
  saved_at    timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX consent_texts_newest ON consent_texts (clinic_id, form, saved_at DESC);
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON consent_texts FOR EACH ROW EXECUTE FUNCTION audit_write('text_id');
ALTER TABLE consent_texts ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON consent_texts USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT ON consent_texts TO ehr_app;

-- 3. One row per form one patient was asked to sign at one visit. It holds every word that stood on the tablet: a form that is changed later never changes what somebody has signed.
CREATE TABLE consents (
  consent_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL DEFAULT current_clinic(),
  patient_id   uuid NOT NULL,
  encounter_id uuid NOT NULL,
  form         text NOT NULL,
  eye          text NOT NULL CHECK (eye IN ('OD', 'OS', 'OU', 'NA')),
  title        text NOT NULL,
  sheet        text NOT NULL,
  statement    text NOT NULL,
  example      boolean NOT NULL,                        -- our example wording, which no doctor and no lawyer has approved
  doctor       text NOT NULL,                           -- as it stood on the form
  asked_by     uuid NOT NULL REFERENCES users,
  asked_at     timestamptz NOT NULL DEFAULT clock_timestamp(),
  question_at  timestamptz,                             -- "I want to ask something first": nobody has signed, and somebody of ours has to talk with the patient
  signed_at    timestamptz,
  signed_how   text CHECK (signed_how IN ('tablet', 'paper')),
  patient_name text,                                    -- the patient's name at that moment
  signer       text,                                    -- who signed
  signer_is    text CHECK (signer_is IN ('patient', 'representative')),
  relation     text,                                    -- of the representative
  interpreter  text,
  ink          jsonb,                                   -- the signature: strokes of points
  recorded_by  uuid REFERENCES users,                   -- paper: who of the staff has the signed sheet
  ended_at     timestamptz,
  ended_by     uuid REFERENCES users,
  ended_kind   text CHECK (ended_kind IN ('not needed', 'withdrawn', 'mistake')),
  ended_why    text,
  CHECK (num_nonnulls(signed_at, signed_how, patient_name) IN (0, 3)),
  CHECK (signed_how IS DISTINCT FROM 'tablet' OR num_nonnulls(signer, signer_is, ink) = 3 AND recorded_by IS NULL),
  CHECK (signed_how IS DISTINCT FROM 'paper' OR recorded_by IS NOT NULL AND ink IS NULL),
  CHECK (signer_is IS DISTINCT FROM 'representative' OR relation IS NOT NULL),
  CHECK (num_nonnulls(ended_at, ended_by, ended_kind) IN (0, 3)),
  CHECK (ended_kind IS NULL OR (ended_kind = 'not needed') = (signed_at IS NULL)),
  CHECK (ended_kind IS NULL OR ended_kind = 'not needed' OR ended_why IS NOT NULL),
  CHECK (length(ink::text) < 60000),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);
CREATE UNIQUE INDEX consents_waiting ON consents (encounter_id, form, eye) WHERE signed_at IS NULL AND ended_at IS NULL;      -- pressed twice, or in two windows: asked once
CREATE INDEX consents_patient ON consents (patient_id, asked_at DESC);

CREATE FUNCTION consent_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND chart_moving(to_jsonb(OLD), to_jsonb(NEW)) THEN RETURN NEW; END IF;
  IF OLD.ended_at IS NOT NULL OR (to_jsonb(NEW) - ARRAY['question_at', 'signed_at', 'signed_how', 'patient_name', 'signer', 'signer_is', 'relation', 'interpreter', 'ink', 'recorded_by', 'ended_at', 'ended_by', 'ended_kind', 'ended_why'])
       IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['question_at', 'signed_at', 'signed_how', 'patient_name', 'signer', 'signer_is', 'relation', 'interpreter', 'ink', 'recorded_by', 'ended_at', 'ended_by', 'ended_kind', 'ended_why']) THEN
    RAISE EXCEPTION 'what was asked on a consent form cannot change any more' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.signed_at IS NOT NULL AND (to_jsonb(NEW) - ARRAY['ended_at', 'ended_by', 'ended_kind', 'ended_why']) IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['ended_at', 'ended_by', 'ended_kind', 'ended_why']) THEN
    RAISE EXCEPTION 'a signed consent form cannot change any more' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON consents FOR EACH ROW EXECUTE FUNCTION chart_joined();      -- migration 048
CREATE TRIGGER consent_rules BEFORE UPDATE ON consents FOR EACH ROW EXECUTE FUNCTION consent_rules();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON consents FOR EACH ROW EXECUTE FUNCTION audit_write('consent_id');
ALTER TABLE consents ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON consents USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE ON consents TO ehr_app;

-- 4. A code that opens forms only: the questions are answered already, or the clinic does not ask them on the tablet. It also works after the visit was signed (the doctor signs, the desk books the laser
-- and has the form signed), for as long as the code is good.
ALTER TABLE tablet_checkins ADD COLUMN forms_only boolean NOT NULL DEFAULT false, ADD CHECK (NOT forms_only OR answers IS NULL);
CREATE OR REPLACE FUNCTION tablet_start(p_code bytea, p_token bytea, p_who text) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended('tablet ' || p_who, 0));
  DELETE FROM tablet_tries WHERE tried_at < clock_timestamp() - interval '15 minutes';
  IF (SELECT count(*) FROM tablet_tries WHERE who = p_who) >= 20 THEN RETURN 'wait'; END IF;
  UPDATE tablet_checkins t SET token_hash = p_token, key_hash = NULL, key_until = NULL WHERE t.code_hash = p_code AND t.done_at IS NULL AND t.closed_at IS NULL AND t.reviewed_at IS NULL
    AND t.code_until > clock_timestamp() AND EXISTS (SELECT 1 FROM encounters e JOIN clinics c USING (clinic_id) WHERE e.encounter_id = t.encounter_id
      AND CASE WHEN t.forms_only THEN e.status IN ('queued', 'in-progress', 'signed', 'billed') AND c.consent_forms ELSE e.status IN ('queued', 'in-progress') AND c.tablet_checkin END);
  IF FOUND THEN RETURN 'ok'; END IF;
  INSERT INTO tablet_tries (who) VALUES (p_who);
  RETURN 'unknown';
END $$;
