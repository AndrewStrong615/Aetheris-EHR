-- "How was your visit?" after a signed visit, and a short notice to a group of patients (app/feedback.py). There is only a TEST sender (080): nothing leaves the building.

-- 1. The switches, off until an administrator turns them on (Settings). survey_reviews: everybody who answers also sees the way to a public review.
ALTER TABLE clinics ADD COLUMN surveys boolean NOT NULL DEFAULT false, ADD COLUMN survey_reviews boolean NOT NULL DEFAULT false, ADD COLUMN feedback_ran timestamptz;
GRANT UPDATE (surveys, survey_reviews, feedback_ran) ON clinics TO ehr_app;

-- 2. One question per visit. The row is written before the text goes, so nobody is ever asked twice about a visit. What the patient answers stands in the same row.
CREATE TABLE patient_surveys (
  survey_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL DEFAULT current_clinic(),
  patient_id   uuid NOT NULL,
  encounter_id uuid NOT NULL UNIQUE,
  phone        text NOT NULL CHECK (phone ~ '^[2-9][0-9]{9}$'),
  key_hash     bytea NOT NULL UNIQUE CHECK (length(key_hash) = 32),      -- of the key in the link; the key itself is worked out anew from survey_id and stored nowhere
  asked_at     timestamptz NOT NULL DEFAULT now(),
  open_until   timestamptz NOT NULL,
  answered_at  timestamptz,
  rating       smallint CHECK (rating BETWEEN 1 AND 5),                  -- 5: very good
  worse        boolean,                                                  -- "have your eyes got worse since that visit?"
  words        text CHECK (imaging_text_ok(words, 1, 4000)),
  answers      smallint NOT NULL DEFAULT 0 CHECK (answers BETWEEN 0 AND 60),      -- how often something new was sent
  waits        boolean NOT NULL DEFAULT false,                           -- a person of ours has to read it
  call_id      uuid REFERENCES patient_calls,                            -- the doctors have it on their call list
  over_at      timestamptz,
  over_by      uuid REFERENCES users,
  CHECK ((answered_at IS NULL) = (answers = 0)),
  CHECK (answered_at IS NULL OR rating IS NOT NULL OR worse IS NOT NULL OR words IS NOT NULL),
  CHECK ((over_at IS NULL) = (over_by IS NULL)),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);
CREATE INDEX patient_surveys_patient ON patient_surveys (patient_id, asked_at DESC);
CREATE INDEX patient_surveys_waits ON patient_surveys (clinic_id) WHERE waits;
CREATE INDEX patient_surveys_answered ON patient_surveys (clinic_id, answered_at DESC) WHERE answered_at IS NOT NULL;
CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON patient_surveys FOR EACH ROW EXECUTE FUNCTION chart_joined();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON patient_surveys FOR EACH ROW EXECUTE FUNCTION audit_write('survey_id');
ALTER TABLE patient_surveys ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON patient_surveys USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE (answered_at, rating, worse, words, answers, waits, call_id, over_at, over_by) ON patient_surveys TO ehr_app;

-- Whose question is this key? Nobody is signed in on that page, so the clinic is not known before.
CREATE FUNCTION survey_of(p_key bytea) RETURNS TABLE (survey_id uuid, clinic_id uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT s.survey_id, s.clinic_id FROM patient_surveys s WHERE s.key_hash = p_key AND s.open_until > now()
    AND NOT EXISTS (SELECT 1 FROM text_stops x WHERE x.clinic_id = s.clinic_id AND x.phone = s.phone AND x.why = 'wrong' AND x.over_at IS NULL)      -- a stranger has that phone
$$;
REVOKE ALL ON FUNCTION survey_of(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION survey_of(bytea) TO ehr_app;

-- 3. "Yes, you may text me offers": signed by the patient on paper (federal rules want it in writing), for ONE number. Another number on the chart, and it counts no more.
CREATE TABLE offer_consents (
  offer_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id  uuid NOT NULL DEFAULT current_clinic(),
  patient_id uuid NOT NULL,
  phone      text NOT NULL CHECK (phone ~ '^[2-9][0-9]{9}$'),
  noted_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
  noted_by   uuid NOT NULL REFERENCES users,
  ended_at   timestamptz,
  ended_by   uuid REFERENCES users,
  CHECK (ended_by IS NULL OR ended_at IS NOT NULL),                      -- ended without a person: STOP, "wrong number", or another number on the chart
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX offer_consents_patient ON offer_consents (patient_id) WHERE ended_at IS NULL;
CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON offer_consents FOR EACH ROW EXECUTE FUNCTION chart_joined();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON offer_consents FOR EACH ROW EXECUTE FUNCTION audit_write('offer_id');
ALTER TABLE offer_consents ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON offer_consents USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE (ended_at, ended_by) ON offer_consents TO ehr_app;

-- STOP takes back everything that was signed for that number, and so does another number on the chart: START or the old number brings no offers back, a new signature does.
CREATE FUNCTION offers_end() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_TABLE_NAME = 'text_stops' THEN UPDATE offer_consents SET ended_at = now() WHERE clinic_id = NEW.clinic_id AND phone = NEW.phone AND ended_at IS NULL;
  ELSE UPDATE offer_consents SET ended_at = now() WHERE patient_id = NEW.patient_id AND ended_at IS NULL AND phone <> right(regexp_replace(coalesce(NEW.phone, ''), '\D', '', 'g'), 10); END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER offers_end AFTER INSERT ON text_stops FOR EACH ROW EXECUTE FUNCTION offers_end();
CREATE TRIGGER offers_end AFTER UPDATE OF phone ON patients FOR EACH ROW WHEN (OLD.phone IS DISTINCT FROM NEW.phone) EXECUTE FUNCTION offers_end();

-- 4. A notice: the same words to many. Its words never change; it goes out in passes and can be stopped.
CREATE TABLE notices (
  notice_id   uuid PRIMARY KEY,                       -- made by the page: the same press twice is one notice
  clinic_id   uuid NOT NULL DEFAULT current_clinic() REFERENCES clinics,
  kind        text NOT NULL CHECK (kind IN ('news', 'offer')),
  who         text NOT NULL CHECK (who IN ('seen', 'doctor', 'away')),
  provider_id uuid,
  words       text NOT NULL CHECK (imaging_text_ok(words, 10, 300)),
  planned     integer NOT NULL CHECK (planned > 0),   -- how many it was for when it was sent off
  made_by     uuid NOT NULL REFERENCES users,
  made_at     timestamptz NOT NULL DEFAULT now(),
  state       text NOT NULL DEFAULT 'going' CHECK (state IN ('going', 'done', 'stopped')),
  ended_at    timestamptz,
  ended_by    uuid REFERENCES users,                  -- NULL: everybody has it, its days were over, or the records were restored
  CHECK ((who = 'doctor') = (provider_id IS NOT NULL)),
  CHECK ((state = 'going') = (ended_at IS NULL)),
  FOREIGN KEY (provider_id, clinic_id) REFERENCES users (user_id, clinic_id)
);
CREATE INDEX notices_newest ON notices (clinic_id, made_at DESC);
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON notices FOR EACH ROW EXECUTE FUNCTION audit_write('notice_id');
ALTER TABLE notices ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON notices USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE (state, ended_at, ended_by) ON notices TO ehr_app;
CREATE FUNCTION notice_over_is_over() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'a notice that is over does not begin again' USING ERRCODE = 'check_violation';
END $$;
CREATE TRIGGER notice_over BEFORE UPDATE OF state ON notices FOR EACH ROW WHEN (OLD.state <> 'going') EXECUTE FUNCTION notice_over_is_over();

-- 5. Both are texts like the others (080). One number gets a notice once, however many patients share it.
ALTER TABLE patient_texts ADD COLUMN survey_id uuid REFERENCES patient_surveys, ADD COLUMN notice_id uuid REFERENCES notices,
  DROP CONSTRAINT patient_texts_sentence_check, ADD CONSTRAINT patient_texts_sentence_check CHECK (sentence IN ('yes', 'no', 'other', 'stop', 'start', 'wrong', 'survey', 'notice')),
  ADD CHECK ((sentence IS NOT DISTINCT FROM 'survey') = (survey_id IS NOT NULL)), ADD CHECK ((sentence IS NOT DISTINCT FROM 'notice') = (notice_id IS NOT NULL));
CREATE UNIQUE INDEX patient_texts_notice_once ON patient_texts (notice_id, phone) WHERE notice_id IS NOT NULL;
CREATE UNIQUE INDEX patient_texts_survey_once ON patient_texts (survey_id) WHERE survey_id IS NOT NULL;

-- 6. Words of an answer that the doctors have to see (calls.py says where they come from).
-- After two charts are separated such a call goes where the visit of its question goes, with its tasks (as in 051).
ALTER TABLE patient_calls ADD COLUMN survey_id uuid REFERENCES patient_surveys;
CREATE INDEX patient_calls_survey ON patient_calls (survey_id) WHERE survey_id IS NOT NULL;
DO $do$
DECLARE def text := pg_get_functiondef('chart_separate(uuid, text)'::regprocedure); old text := $old$WHEN 'patient_calls' THEN 'x.appointment_id IN (SELECT appointment_id FROM appointments WHERE patient_id = $1)'$old$;
BEGIN
  IF position(old IN def) = 0 THEN RAISE EXCEPTION 'chart_separate has changed: look at 088'; END IF;
  EXECUTE replace(def, old, $new$WHEN 'patient_calls' THEN 'x.appointment_id IN (SELECT appointment_id FROM appointments WHERE patient_id = $1) OR x.survey_id IN (SELECT survey_id FROM patient_surveys WHERE encounter_id = ANY($4))'$new$);
END $do$;

-- ids only, for the worker alone
CREATE FUNCTION feedback_due(every interval) RETURNS TABLE (clinic_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT c.clinic_id FROM clinics c WHERE (c.surveys OR EXISTS (SELECT 1 FROM notices n WHERE n.clinic_id = c.clinic_id AND n.state = 'going')) AND (c.feedback_ran IS NULL OR c.feedback_ran < now() - every) ORDER BY c.feedback_ran NULLS FIRST
$$;
REVOKE ALL ON FUNCTION feedback_due(interval) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION feedback_due(interval) TO ehr_worker;
