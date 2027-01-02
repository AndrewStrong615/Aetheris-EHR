-- A patient books, moves or cancels their own visit on the patient's page (app/online_booking.py). No new table: an online booking is an ordinary booking.

-- 1. Switched on per clinic in Settings, beside the portal.
ALTER TABLE clinics ADD COLUMN online_booking boolean NOT NULL DEFAULT false;
GRANT UPDATE (online_booking) ON clinics TO ehr_app;

-- 2. What the patient did last to this booking, so that the front desk sees it. Somebody of the staff who moves the booking has looked at it: then it is theirs again (move_appointment).
ALTER TABLE appointments
  ADD COLUMN by_patient    text CHECK (by_patient IN ('booked', 'moved', 'cancelled')),
  ADD COLUMN by_patient_at timestamptz,
  ADD COLUMN patient_was   timestamptz,                    -- where it stood before the patient's first move: step by step a visit could wander off for months
  ADD COLUMN patient_moves smallint NOT NULL DEFAULT 0,
  ADD CONSTRAINT by_patient_whole CHECK ((by_patient IS NULL) = (by_patient_at IS NULL));
CREATE INDEX appointments_by_patient ON appointments (clinic_id, by_patient_at) WHERE by_patient IS NOT NULL;

-- 3. The patient's own follow-ups, for the page to find them by number (082: a grant for the columns and a rule for the rows). The reason is the staff's and is not among them.
GRANT SELECT (recall_id, clinic_id, patient_id, due_on, status) ON recalls TO ehr_portal;
CREATE POLICY portal ON recalls AS RESTRICTIVE TO ehr_portal USING (clinic_id = current_clinic() AND patient_id = portal_patient());
