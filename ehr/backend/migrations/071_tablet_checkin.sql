-- Patients check in on the clinic's tablet (app/tablet.py), and a place for the health, family and social history.

-- 1. One switch per clinic, off until an administrator turns it on (Settings).
ALTER TABLE clinics ADD COLUMN tablet_checkin boolean NOT NULL DEFAULT false;
GRANT UPDATE (tablet_checkin) ON clinics TO ehr_app;

-- 2. One row per code that was given out. What the patient types stands HERE and nowhere else until a technician or doctor has looked at it: a tablet never writes into the chart.
-- The tablet is not signed in. The code finds the row, the birthday opens it, and the key it gets then is for this one row: there is no way from it to another patient.
CREATE TABLE tablet_checkins (
  checkin_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL DEFAULT current_clinic(),
  patient_id   uuid NOT NULL,
  encounter_id uuid NOT NULL,
  code_hash    bytea NOT NULL,                          -- of the 8 digits, which the server works out anew from checkin_id when the front desk looks
  made_by      uuid REFERENCES users,
  made_at      timestamptz NOT NULL DEFAULT clock_timestamp(),
  code_until   timestamptz NOT NULL DEFAULT clock_timestamp() + interval '4 hours',
  token_hash   bytea,                                   -- of the tablet that typed the code; it opens nothing without the birthday
  key_hash     bytea,                                   -- of the tablet that gave the right birthday; only its page knows the key, so a reload asks again
  key_until    timestamptz,
  wrong        int NOT NULL DEFAULT 0 CHECK (wrong BETWEEN 0 AND 5),
  opened_at    timestamptz,
  shown        jsonb,                                   -- what stood on the tablet: the lines of the two lists ("that is everything" speaks of these), the contact details, and "from" = the earlier check-ins whose answers were in its boxes
  answers      jsonb,
  saved_at     timestamptz,
  done_at      timestamptz,
  closed_at    timestamptz,                             -- a new code took its place, too many wrong birthdays, or the staff went on without it
  reviewed_at  timestamptz,
  reviewed_by  uuid REFERENCES users,
  kept         jsonb,                                   -- what of it was put onto the chart
  contact_at   timestamptz,                             -- the front desk has taken over, or waved off, the new phone number or address
  contact_by   uuid REFERENCES users,
  CHECK (num_nonnulls(reviewed_at, reviewed_by, kept) IN (0, 3)),
  CHECK (num_nonnulls(contact_at, contact_by) IN (0, 2)),
  CHECK (num_nonnulls(key_hash, key_until) IN (0, 2)),
  CHECK (length(answers::text) < 60000),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);
CREATE UNIQUE INDEX tablet_checkins_code ON tablet_checkins (code_hash) WHERE done_at IS NULL AND closed_at IS NULL;
CREATE UNIQUE INDEX tablet_checkins_token ON tablet_checkins (token_hash) WHERE token_hash IS NOT NULL;
CREATE UNIQUE INDEX tablet_checkins_key ON tablet_checkins (key_hash) WHERE key_hash IS NOT NULL;
CREATE UNIQUE INDEX tablet_checkins_live ON tablet_checkins (encounter_id) WHERE done_at IS NULL AND closed_at IS NULL;      -- one code per visit
CREATE INDEX tablet_checkins_visit ON tablet_checkins (encounter_id, made_at DESC);
CREATE INDEX tablet_checkins_patient ON tablet_checkins (patient_id, made_at DESC);

CREATE FUNCTION tablet_checkin_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND chart_moving(to_jsonb(OLD), to_jsonb(NEW)) THEN RETURN NEW; END IF;
  IF (OLD.done_at IS NOT NULL OR OLD.closed_at IS NOT NULL OR OLD.reviewed_at IS NOT NULL) AND (NEW.answers, NEW.shown, NEW.done_at) IS DISTINCT FROM (OLD.answers, OLD.shown, OLD.done_at) THEN
    RAISE EXCEPTION 'this check-in is finished: what the patient answered cannot change any more' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.closed_at IS NOT NULL OR NEW.reviewed_at IS NOT NULL THEN      -- nothing can be read or written with it any more
    NEW.token_hash := NULL; NEW.key_hash := NULL; NEW.key_until := NULL;
  ELSIF NEW.done_at IS NOT NULL THEN      -- the key still answers "yes, you are done", for a tablet that did not hear it, and nothing else (tablet._row)
    NEW.token_hash := NULL; NEW.key_until := least(NEW.key_until, clock_timestamp() + interval '5 minutes');
  END IF;
  IF OLD.reviewed_at IS NOT NULL AND (NEW.reviewed_at, NEW.reviewed_by, NEW.kept) IS DISTINCT FROM (OLD.reviewed_at, OLD.reviewed_by, OLD.kept)
     OR (NEW.checkin_id, NEW.clinic_id, NEW.patient_id, NEW.encounter_id, NEW.code_hash, NEW.made_at) IS DISTINCT FROM (OLD.checkin_id, OLD.clinic_id, OLD.patient_id, OLD.encounter_id, OLD.code_hash, OLD.made_at) THEN
    RAISE EXCEPTION 'this check-in cannot be changed like that' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON tablet_checkins FOR EACH ROW EXECUTE FUNCTION chart_joined();      -- migration 048
CREATE TRIGGER tablet_checkin_rules BEFORE UPDATE ON tablet_checkins FOR EACH ROW EXECUTE FUNCTION tablet_checkin_rules();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON tablet_checkins FOR EACH ROW EXECUTE FUNCTION audit_write('checkin_id');
ALTER TABLE tablet_checkins ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON tablet_checkins USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE ON tablet_checkins TO ehr_app;

-- 3. A tablet has no clinic until its code is known. Wrong codes are counted per address, apart from the sign-in of the staff: a patient who mistypes must never lock the clinic out.
CREATE TABLE tablet_tries (
  who      text NOT NULL,                               -- a hash of the address
  tried_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX tablet_tries_who ON tablet_tries (who, tried_at);
ALTER TABLE tablet_tries ENABLE ROW LEVEL SECURITY;      -- and no policy: only the function below reads it

-- The code is right: the tablet gets a token (an earlier tablet with the same code is out). state: 'ok', 'unknown' (also used, over, closed), 'wait' (too many wrong ones).
CREATE FUNCTION tablet_start(p_code bytea, p_token bytea, p_who text) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended('tablet ' || p_who, 0));
  DELETE FROM tablet_tries WHERE tried_at < clock_timestamp() - interval '15 minutes';
  IF (SELECT count(*) FROM tablet_tries WHERE who = p_who) >= 20 THEN RETURN 'wait'; END IF;
  UPDATE tablet_checkins t SET token_hash = p_token, key_hash = NULL, key_until = NULL WHERE t.code_hash = p_code AND t.done_at IS NULL AND t.closed_at IS NULL AND t.reviewed_at IS NULL
    AND t.code_until > clock_timestamp() AND EXISTS (SELECT 1 FROM encounters e JOIN clinics c USING (clinic_id) WHERE e.encounter_id = t.encounter_id AND e.status IN ('queued', 'in-progress') AND c.tablet_checkin);
  IF FOUND THEN RETURN 'ok'; END IF;
  INSERT INTO tablet_tries (who) VALUES (p_who);
  RETURN 'unknown';
END $$;
-- Whose row is this? Only for a token (right code) or a key (right code and birthday).
CREATE FUNCTION tablet_row(p_hash bytea) RETURNS TABLE (checkin_id uuid, clinic_id uuid, opened boolean) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT t.checkin_id, t.clinic_id, t.key_hash IS NOT DISTINCT FROM p_hash FROM tablet_checkins t
  WHERE (t.token_hash = p_hash OR t.key_hash = p_hash AND t.key_until > clock_timestamp()) AND t.code_until > clock_timestamp() - interval '2 hours'
$$;
REVOKE ALL ON FUNCTION tablet_start(bytea, bytea, text), tablet_row(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION tablet_start(bytea, bytea, text), tablet_row(bytea) TO ehr_app;

-- 4. The health, family and social history. Never changed: a newer row takes the place of the one before, which stays on file. Diseases also stand on the problem list; here stands what has no list of its own.
CREATE TABLE patient_histories (
  history_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL DEFAULT current_clinic(),
  patient_id   uuid NOT NULL,
  encounter_id uuid,                                    -- the visit at which it was asked, if any
  checkin_id   uuid REFERENCES tablet_checkins,         -- the patient answered it on the tablet
  said         jsonb NOT NULL CHECK (jsonb_typeof(said) = 'object' AND length(said::text) < 20000),
  recorded_by  uuid NOT NULL REFERENCES users,          -- who wrote it down, or looked at the patient's answers
  recorded_at  timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id)
);
CREATE INDEX patient_histories_newest ON patient_histories (patient_id, recorded_at DESC);
CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON patient_histories FOR EACH ROW EXECUTE FUNCTION chart_joined();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON patient_histories FOR EACH ROW EXECUTE FUNCTION audit_write('history_id');
ALTER TABLE patient_histories ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON patient_histories USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT ON patient_histories TO ehr_app;
