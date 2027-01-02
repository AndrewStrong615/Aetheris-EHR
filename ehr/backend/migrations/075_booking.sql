-- Booking (app/hours.py, app/waiting.py): what kind of visit it is and how long it takes, who would like to come sooner, and the times that became free again.

-- The kind as it was chosen in the booking form, and the minutes it was given then: a length the administrator changes later moves no booking that stands.
-- NULL: booked before this, or brought from an old system. Then it takes as long as any visit with that doctor.
ALTER TABLE appointments
  ADD COLUMN visit_type  text CHECK (visit_type IN ('new', 'follow-up', 'injection', 'laser', 'post-op', 'testing', 'glasses')),
  ADD COLUMN minutes     smallint CHECK (minutes BETWEEN 5 AND 240),
  -- The waiting list: nobody waits without a booking. The patient would like to come sooner, since when, and what they said about it ("mornings only").
  ADD COLUMN sooner_since timestamptz,
  ADD COLUMN sooner_note  text CHECK (length(sooner_note) BETWEEN 1 AND 120),
  ADD COLUMN sooner_no    uuid[] NOT NULL DEFAULT '{}',          -- the freed times (freed_times) they did not want
  ADD CONSTRAINT sooner_whole CHECK (sooner_note IS NULL OR sooner_since IS NOT NULL);
CREATE INDEX appointments_sooner ON appointments (clinic_id, starts_at) WHERE sooner_since IS NOT NULL AND status = 'scheduled';

-- A time that somebody had and gave back: cancelled, moved, or now with another doctor. No patient in it. Whether it is still free is worked out at every look.
CREATE TABLE freed_times (
  freed_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id   uuid NOT NULL DEFAULT current_clinic(),
  provider_id uuid NOT NULL REFERENCES users,
  starts_at   timestamptz NOT NULL,
  freed_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (clinic_id, provider_id, starts_at)
);
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON freed_times FOR EACH ROW EXECUTE FUNCTION audit_write('freed_id');
ALTER TABLE freed_times ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON freed_times USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE (freed_at) ON freed_times TO ehr_app;

-- In the database, so that no way of cancelling or moving can forget it.
CREATE FUNCTION appointment_frees_its_time() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO freed_times (clinic_id, provider_id, starts_at) VALUES (OLD.clinic_id, OLD.provider_id, OLD.starts_at)
    ON CONFLICT (clinic_id, provider_id, starts_at) DO UPDATE SET freed_at = now();
  RETURN NULL;
END $$;
CREATE TRIGGER frees_its_time AFTER UPDATE OF status, starts_at, provider_id ON appointments FOR EACH ROW
  WHEN (OLD.status = 'scheduled' AND OLD.starts_at > now() AND (NEW.status = 'cancelled' OR NEW.starts_at <> OLD.starts_at OR NEW.provider_id <> OLD.provider_id))
  EXECUTE FUNCTION appointment_frees_its_time();
