-- Reminders by text message before a visit, and what patients answer (app/reminders.py). There is only a TEST sender: a "sent" text is a row here, nothing leaves the building.

-- 1. One switch per clinic, off until an administrator turns it on (Settings).
ALTER TABLE clinics ADD COLUMN reminders boolean NOT NULL DEFAULT false, ADD COLUMN reminders_ran timestamptz;
GRANT UPDATE (reminders, reminders_ran) ON clinics TO ehr_app;

-- 2. "I am coming": of exactly this time with this doctor. In the database, so that no way of moving a booking can forget it.
ALTER TABLE appointments ADD COLUMN confirmed_at timestamptz, ADD COLUMN confirmed_by uuid REFERENCES users;      -- by NULL: the patient answered the reminder
CREATE FUNCTION appointment_confirmed_no_more() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF chart_moving(to_jsonb(OLD), to_jsonb(NEW)) THEN RETURN NEW; END IF;   -- two charts of one person are joined (048)
  NEW.confirmed_at := NULL; NEW.confirmed_by := NULL;
  RETURN NEW;
END $$;
CREATE TRIGGER confirmed_no_more BEFORE UPDATE OF starts_at, provider_id ON appointments FOR EACH ROW
  WHEN (OLD.confirmed_at IS NOT NULL AND (NEW.starts_at <> OLD.starts_at OR NEW.provider_id <> OLD.provider_id)) EXECUTE FUNCTION appointment_confirmed_no_more();

-- 3. Every text, out and in. The row of a reminder is written BEFORE it is sent, and there is one for each step of one time of a booking: whatever happens, nobody gets it twice.
CREATE TABLE patient_texts (
  text_id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id      uuid NOT NULL DEFAULT current_clinic(),
  patient_id     uuid NOT NULL,
  way            text NOT NULL CHECK (way IN ('out', 'in')),
  phone          text NOT NULL CHECK (phone ~ '^[2-9][0-9]{9}$'),
  body           text NOT NULL CHECK (length(body) BETWEEN 1 AND 1600),
  at             timestamptz NOT NULL DEFAULT clock_timestamp(),
  state          text NOT NULL CHECK (state IN ('sending', 'sent', 'failed', 'open', 'done')),      -- out: sending, sent, failed; in: open = the front desk has to do something
  appointment_id uuid REFERENCES appointments,      -- the booking it is about (in: the one the answer was taken for)
  starts_at      timestamptz,                       -- its time as the text named it
  named          uuid[] NOT NULL DEFAULT '{}',      -- all bookings of that day which the text named
  words          text,                              -- what it said about them: "Tuesday, Jan 5 at 10:00 AM with Dr. A". An answer counts only while this is still true
  step           smallint CHECK (step IN (1, 2)),   -- 1: up to three days before, 2: the day before; NULL: an answer of ours, or the patient's text
  sentence       text CHECK (sentence IN ('yes', 'no', 'other', 'stop', 'start', 'wrong')),         -- out: which of our fixed answers it is
  read_as        text CHECK (read_as IN ('yes', 'no', 'stop', 'start', 'wrong', 'thanks', 'other')),
  result         text CHECK (result IN ('confirmed', 'cancelled', 'none', 'desk')),                 -- in: what was done with it at once
  why            text,                              -- in: why a person has to look; out: why it did not go
  call_id        uuid REFERENCES patient_calls,     -- the words were worrying: the doctors have them as a call
  over_at        timestamptz,
  over_by        uuid REFERENCES users,
  over_how       text CHECK (over_how IN ('dealt', 'comes', 'cancel')),
  CHECK ((way = 'out') = (state IN ('sending', 'sent', 'failed'))),
  CHECK ((way = 'in') = (read_as IS NOT NULL AND result IS NOT NULL)),
  CHECK (step IS NULL OR way = 'out' AND appointment_id IS NOT NULL AND starts_at IS NOT NULL AND words IS NOT NULL AND cardinality(named) > 0),
  CHECK (num_nonnulls(over_at, over_by, over_how) IN (0, 3)),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX patient_texts_phone ON patient_texts (clinic_id, phone, at DESC);
CREATE INDEX patient_texts_patient ON patient_texts (patient_id, at DESC);
CREATE INDEX patient_texts_open ON patient_texts (clinic_id) WHERE state = 'open';
CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON patient_texts FOR EACH ROW EXECUTE FUNCTION chart_joined();      -- what arrives for a joined chart lands on the kept one (migration 048)
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON patient_texts FOR EACH ROW EXECUTE FUNCTION audit_write('text_id');
ALTER TABLE patient_texts ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON patient_texts USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE (state, why, call_id, over_at, over_by, over_how) ON patient_texts TO ehr_app;

-- 4. Numbers that get no more texts. Of the NUMBER, not of a patient: a family may share it, and a new number on the chart is another one.
CREATE TABLE text_stops (
  stop_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id uuid NOT NULL DEFAULT current_clinic() REFERENCES clinics,
  phone     text NOT NULL CHECK (phone ~ '^[2-9][0-9]{9}$'),
  why       text NOT NULL CHECK (why IN ('stop', 'wrong', 'staff')),      -- they texted STOP; "wrong number"; the staff were told
  since     timestamptz NOT NULL DEFAULT clock_timestamp(),
  by        uuid REFERENCES users,
  over_at   timestamptz                                                   -- they texted START, or the staff took their own entry back
);
CREATE UNIQUE INDEX text_stops_one ON text_stops (clinic_id, phone) WHERE over_at IS NULL;
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON text_stops FOR EACH ROW EXECUTE FUNCTION audit_write('stop_id');
ALTER TABLE text_stops ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON text_stops USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE (over_at, why) ON text_stops TO ehr_app;

-- 5. A call that nobody of ours wrote down: the patient's own text (calls.py shows "by text message").
-- A text may be longer than what the desk types, and its last sentence may be the one that matters.
ALTER TABLE patient_calls ALTER COLUMN taken_by DROP NOT NULL, DROP CONSTRAINT patient_calls_said_check, ADD CONSTRAINT patient_calls_said_check CHECK (imaging_text_ok(said, 3, 1610));

-- as desk_agent_due (067): ids only, for the worker alone
CREATE FUNCTION reminders_due(every interval) RETURNS TABLE (clinic_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT c.clinic_id FROM clinics c WHERE c.reminders AND (c.reminders_ran IS NULL OR c.reminders_ran < now() - every) ORDER BY c.reminders_ran NULLS FIRST
$$;
REVOKE ALL ON FUNCTION reminders_due(interval) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION reminders_due(interval) TO ehr_worker;
