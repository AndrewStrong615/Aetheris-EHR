-- The billing agent (app/bill_agent.py): fixed rules that read the insurers' answers, ask about claims that got none, and send a refused claim once more when its cause was corrected on the chart.
-- Every thing it did is one row here, shown under the claims ("What was done"). One switch per clinic.
ALTER TABLE clinics ADD COLUMN bill_agent boolean NOT NULL DEFAULT true,
  ADD COLUMN bill_agent_ran timestamptz,             -- its last pass, whatever came of it
  ADD COLUMN bill_agent_trouble text;                -- why it stopped; NULL: it did all there was to do
GRANT UPDATE (bill_agent, bill_agent_ran, bill_agent_trouble) ON clinics TO ehr_app;

CREATE TABLE bill_actions (
  action_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id   uuid NOT NULL DEFAULT current_clinic(),
  patient_id  uuid NOT NULL,
  claim_id    uuid NOT NULL REFERENCES billing_claims,
  second_id   uuid REFERENCES second_claims (second_id),      -- the claim to the second insurer, when it was that one
  kind        text NOT NULL CHECK (kind IN ('answer', 'asked', 'resent', 'odd')),
  result      text NOT NULL CHECK (result IN ('paid', 'denied', 'taken back', 'open', 'unknown', 'sent', 'sum')),
  amount      numeric(10,2),                                  -- answer: what the insurer paid
  detail      text,                                           -- in words, for a person
  done_at     timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX bill_actions_day ON bill_actions (clinic_id, done_at DESC);
CREATE INDEX bill_actions_claim ON bill_actions (claim_id, done_at DESC);
CREATE INDEX bill_actions_patient ON bill_actions (patient_id);
CREATE UNIQUE INDEX bill_actions_resent_once ON bill_actions (claim_id) WHERE kind = 'resent';   -- once by itself; a second refusal is for a person

CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON bill_actions FOR EACH ROW EXECUTE FUNCTION chart_joined();      -- what arrives for a joined chart lands on the kept one (migration 048)
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON bill_actions FOR EACH ROW EXECUTE FUNCTION audit_write('action_id');
ALTER TABLE bill_actions ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON bill_actions USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT ON bill_actions TO ehr_app;

-- What the agent found out about a claim and a person has to decide, as long as it holds: an answer whose sums are wrong and that is not recorded ('sum: ...'), or a late claim whose
-- insurer said, when it was asked last, that it has no such claim ('unknown'). That counts only as long as nobody has put the claim off since: whoever did has talked to them.
CREATE FUNCTION claim_found(c billing_claims) RETURNS text LANGUAGE sql STABLE AS $$
  SELECT CASE WHEN c.clearinghouse_status NOT IN ('submitted', 'accepted') OR c.superseded_at IS NOT NULL THEN NULL ELSE coalesce(
    (SELECT 'sum: ' || a.detail FROM bill_actions a WHERE a.claim_id = c.claim_id AND a.second_id IS NULL AND a.kind = 'odd' AND a.done_at > coalesce(c.last_attempt_at, c.created_at) ORDER BY a.done_at DESC LIMIT 1),
    (SELECT 'unknown' FROM (SELECT result FROM bill_actions a WHERE a.claim_id = c.claim_id AND a.kind = 'asked' AND a.done_at > coalesce(c.last_attempt_at, c.created_at) AND a.done_at::date >= coalesce(c.check_on, '-infinity') ORDER BY a.done_at DESC LIMIT 1) x
      WHERE result = 'unknown' AND claim_overdue(c))) END
$$;

-- as desk_agent_due (067): ids only, for the worker alone. What is done for a clinic is then done inside that clinic, as ehr_app.
CREATE FUNCTION bill_agent_due(every interval) RETURNS TABLE (clinic_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT c.clinic_id FROM clinics c WHERE c.bill_agent AND (c.bill_agent_ran IS NULL OR c.bill_agent_ran < now() - every) ORDER BY c.bill_agent_ran NULLS FIRST
$$;
REVOKE ALL ON FUNCTION bill_agent_due(interval) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION bill_agent_due(interval) TO ehr_worker;
