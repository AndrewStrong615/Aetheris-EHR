-- One practice, several offices (app/offices.py). A visit, a booking, a box of drugs and a closed day belong to an office; a patient has one chart across all of them.
-- A clinic without rows here has one office and sees nothing of this: every office_id stays NULL.
CREATE TABLE offices (
  office_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL DEFAULT current_clinic() REFERENCES clinics,
  name         text NOT NULL CHECK (name = btrim(name) AND length(name) BETWEEN 1 AND 40),      -- "Plano": as the staff and the patients call it
  address_line text CHECK (length(address_line) <= 120),
  city         text CHECK (length(city) <= 60),
  state        text CHECK (state ~ '^[A-Z]{2}$'),
  zip          text CHECK (zip ~ '^[0-9]{5}(-[0-9]{4})?$'),
  phone        text CHECK (length(phone) <= 40),
  hours        jsonb,                                                                            -- its own days and lunch break; NULL: the clinic's (clinics.hours)
  created_by   uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  created_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
  closed_by    uuid REFERENCES users,
  closed_at    timestamptz,                                                                      -- given up: what happened there keeps its name
  CONSTRAINT closed_whole CHECK ((closed_at IS NULL) = (closed_by IS NULL)),
  UNIQUE (office_id, clinic_id)
);
CREATE UNIQUE INDEX offices_name ON offices (clinic_id, lower(name)) WHERE closed_at IS NULL;
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON offices FOR EACH ROW EXECUTE FUNCTION audit_write('office_id');
ALTER TABLE offices ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON offices USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT (name, address_line, city, state, zip, phone, hours), UPDATE (name, address_line, city, state, zip, phone, hours, closed_by, closed_at) ON offices TO ehr_app;

-- Which doctor is at which office on which weekday: {"<user_id>": ["<office_id>" or null, ... Sunday first]}. null: sees nobody that day. A doctor who is not in it has no plan, and then the office is asked, never guessed.
ALTER TABLE clinics ADD COLUMN office_plan jsonb NOT NULL DEFAULT '{}';
GRANT UPDATE (office_plan) ON clinics TO ehr_app;

ALTER TABLE appointments ADD COLUMN office_id uuid, ADD FOREIGN KEY (office_id, clinic_id) REFERENCES offices (office_id, clinic_id);
ALTER TABLE encounters   ADD COLUMN office_id uuid, ADD FOREIGN KEY (office_id, clinic_id) REFERENCES offices (office_id, clinic_id);
ALTER TABLE freed_times  ADD COLUMN office_id uuid, ADD FOREIGN KEY (office_id, clinic_id) REFERENCES offices (office_id, clinic_id);
ALTER TABLE drug_lots    ADD COLUMN office_id uuid, ADD FOREIGN KEY (office_id, clinic_id) REFERENCES offices (office_id, clinic_id);
ALTER TABLE closures     ADD COLUMN office_id uuid, ADD FOREIGN KEY (office_id, clinic_id) REFERENCES offices (office_id, clinic_id),
  ADD CONSTRAINT closure_of_one CHECK (office_id IS NULL OR provider_id IS NULL);                -- an office is closed, or a doctor is away
GRANT UPDATE (office_id) ON freed_times, drug_lots TO ehr_app;

-- the same lot can lie in two refrigerators
DROP INDEX drug_lots_once;
CREATE UNIQUE INDEX drug_lots_once ON drug_lots (clinic_id, office_id, lower(product), lot_key, source) NULLS NOT DISTINCT;
DROP INDEX closures_once;
CREATE UNIQUE INDEX closures_once ON closures (clinic_id, provider_id, office_id, from_day, to_day) NULLS NOT DISTINCT WHERE removed_at IS NULL;

-- In the database, so that no way of booking, opening a visit or receiving a box can forget the office: the only one is filled in, with several the row is refused.
-- The clinic's row is held, so that nothing slips in without an office while the second one is being added (offices.add).
CREATE FUNCTION needs_office() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE n int; one uuid;
BEGIN
  IF TG_OP = 'UPDATE' AND chart_moving(to_jsonb(OLD), to_jsonb(NEW)) THEN RETURN NEW; END IF;      -- two charts are being joined (048)
  PERFORM 1 FROM clinics WHERE clinic_id = NEW.clinic_id FOR KEY SHARE;
  SELECT count(*), min(office_id::text)::uuid INTO n, one FROM offices WHERE clinic_id = NEW.clinic_id AND closed_at IS NULL;
  IF NEW.office_id IS NULL THEN
    IF n > 1 THEN RAISE EXCEPTION 'this clinic has several offices: say which one' USING ERRCODE = 'check_violation'; END IF;
    IF n = 1 THEN NEW.office_id := one; END IF;
  ELSIF NOT EXISTS (SELECT 1 FROM offices WHERE office_id = NEW.office_id AND clinic_id = NEW.clinic_id AND closed_at IS NULL) THEN
    RAISE EXCEPTION 'this office is closed' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER needs_office BEFORE INSERT ON appointments FOR EACH ROW EXECUTE FUNCTION needs_office();
CREATE TRIGGER needs_office BEFORE INSERT ON encounters   FOR EACH ROW EXECUTE FUNCTION needs_office();
CREATE TRIGGER needs_office BEFORE INSERT ON drug_lots    FOR EACH ROW EXECUTE FUNCTION needs_office();
-- ... and nothing is moved to an office that was closed a moment ago
CREATE TRIGGER moves_to_office BEFORE UPDATE OF office_id ON appointments FOR EACH ROW WHEN (NEW.office_id IS DISTINCT FROM OLD.office_id) EXECUTE FUNCTION needs_office();
CREATE TRIGGER moves_to_office BEFORE UPDATE OF office_id ON encounters   FOR EACH ROW WHEN (NEW.office_id IS DISTINCT FROM OLD.office_id) EXECUTE FUNCTION needs_office();

-- "I am coming" (080) was said of this office, too: a booking that goes to another one is told and confirmed anew.
DROP TRIGGER confirmed_no_more ON appointments;
CREATE TRIGGER confirmed_no_more BEFORE UPDATE OF starts_at, provider_id, office_id ON appointments FOR EACH ROW
  WHEN (OLD.confirmed_at IS NOT NULL AND (NEW.starts_at <> OLD.starts_at OR NEW.provider_id <> OLD.provider_id OR OLD.office_id <> NEW.office_id)) EXECUTE FUNCTION appointment_confirmed_no_more();

-- Boxes that went from one office to another: both rows are one delivery, so what was misread of the one was misread of the other (stock_routes.correct).
ALTER TABLE drug_counts ADD COLUMN other_lot_id uuid, ADD FOREIGN KEY (other_lot_id, clinic_id) REFERENCES drug_lots (lot_id, clinic_id);

-- A time that was given back is free at the office where it was booked (075).
CREATE OR REPLACE FUNCTION appointment_frees_its_time() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO freed_times (clinic_id, provider_id, starts_at, office_id) VALUES (OLD.clinic_id, OLD.provider_id, OLD.starts_at, OLD.office_id)
    ON CONFLICT (clinic_id, provider_id, starts_at) DO UPDATE SET freed_at = now(), office_id = excluded.office_id;
  RETURN NULL;
END $$;

-- The patient's page at home says where to come.
GRANT SELECT (office_id, clinic_id, name, address_line, city, state, zip, phone, closed_at) ON offices TO ehr_portal;
GRANT SELECT (office_id) ON appointments TO ehr_portal;
