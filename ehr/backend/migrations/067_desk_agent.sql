-- The front desk agent (app/desk.py): fixed rules that check insurance before the visit and put missed bookings back on the follow-up list. Every thing it did is one row here, shown
-- under the patient list ("What was done"), and what changed something can be taken back. One switch per clinic.
ALTER TABLE clinics ADD COLUMN desk_agent boolean NOT NULL DEFAULT true,
  ADD COLUMN desk_agent_ran timestamptz,             -- its last pass, whatever came of it
  ADD COLUMN desk_agent_trouble text;                -- why it stopped; NULL: it did all there was to do
GRANT UPDATE (desk_agent, desk_agent_ran, desk_agent_trouble) ON clinics TO ehr_app;

CREATE TABLE desk_actions (
  action_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id      uuid NOT NULL DEFAULT current_clinic(),
  patient_id     uuid NOT NULL,
  appointment_id uuid NOT NULL REFERENCES appointments,
  kind           text NOT NULL CHECK (kind IN ('insurance', 'missed')),
  result         text NOT NULL CHECK (result IN ('active', 'inactive', 'no-show')),
  made_recall    boolean NOT NULL DEFAULT false,      -- missed: the follow-up did not exist before, so taking this back ends it
  was_recall     uuid,                                -- missed: what the booking named before (one that had ended)
  done_at        timestamptz NOT NULL DEFAULT now(),
  over_at        timestamptz,                         -- a person: taken back (missed), or "the patient knows" (insurance)
  over_by        uuid REFERENCES users,
  CHECK ((over_at IS NULL) = (over_by IS NULL)),
  CHECK ((kind = 'missed') = (result = 'no-show')),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX desk_actions_day ON desk_actions (clinic_id, done_at DESC);
CREATE INDEX desk_actions_booking ON desk_actions (appointment_id);
CREATE INDEX desk_actions_patient ON desk_actions (patient_id);
CREATE UNIQUE INDEX desk_actions_missed_once ON desk_actions (appointment_id) WHERE kind = 'missed';   -- taken back by a person: never marked again

CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON desk_actions FOR EACH ROW EXECUTE FUNCTION chart_joined();      -- what arrives for a joined chart lands on the kept one (migration 048)
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON desk_actions FOR EACH ROW EXECUTE FUNCTION audit_write('action_id');
ALTER TABLE desk_actions ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON desk_actions USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE (over_at, over_by) ON desk_actions TO ehr_app;

-- as claim_jobs_due (008, 009): ids only, for the worker alone. What is done for a clinic is then done inside that clinic, as ehr_app.
CREATE FUNCTION desk_agent_due(every interval) RETURNS TABLE (clinic_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT c.clinic_id FROM clinics c WHERE c.desk_agent AND (c.desk_agent_ran IS NULL OR c.desk_agent_ran < now() - every) ORDER BY c.desk_agent_ran NULLS FIRST
$$;
REVOKE ALL ON FUNCTION desk_agent_due(interval) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION desk_agent_due(interval) TO ehr_worker;
