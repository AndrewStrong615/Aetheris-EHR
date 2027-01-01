-- Insurer approvals (prior authorizations) that run out (app/approvals.py). prior_auths held only what the pretend insurer answers at once; now somebody can type in what the insurer's
-- letter says: what was approved, from when until when, how many treatments, and which insurer gave it. How many are used is counted from the treatments, never stored.
ALTER TABLE prior_auths ALTER COLUMN cpt_code DROP NOT NULL;                 -- a letter names the drug, often no procedure code
ALTER TABLE prior_auths
  ADD COLUMN valid_from          date,
  ADD COLUMN treatments_allowed  integer CHECK (treatments_allowed BETWEEN 1 AND 99),   -- NULL = the letter names no number
  ADD COLUMN payer_id            text,                                       -- who gave it; NULL = from before this migration, nobody wrote it down
  ADD COLUMN member_id           text,
  ADD COLUMN entered_by          uuid REFERENCES users,
  ADD COLUMN asked_on            date,                                       -- the insurer was asked for a new one ...
  ADD COLUMN asked_by            uuid REFERENCES users,
  ADD COLUMN look_again_on       date,                                       -- ... and until this day nobody is reminded
  ADD COLUMN closed_at           timestamptz,                                -- "not needed any more": nobody is reminded; it still counts for the visits of its time
  ADD COLUMN closed_by           uuid REFERENCES users,
  ADD COLUMN removed_at          timestamptz,                                -- entered by mistake: it counts for nothing
  ADD COLUMN removed_by          uuid REFERENCES users,
  ADD COLUMN removed_reason      text,
  ADD CONSTRAINT prior_auth_for_something CHECK (cpt_code IS NOT NULL OR drug IS NOT NULL),
  ADD CONSTRAINT prior_auth_days          CHECK (valid_from <= valid_until),
  ADD CONSTRAINT prior_auth_asked_whole   CHECK (num_nonnulls(asked_on, asked_by, look_again_on) IN (0, 3)),
  ADD CONSTRAINT prior_auth_closed_whole  CHECK (num_nonnulls(closed_at, closed_by) IN (0, 2)),
  ADD CONSTRAINT prior_auth_removed_whole CHECK (num_nonnulls(removed_at, removed_by, removed_reason) IN (0, 3));
CREATE INDEX prior_auths_patient ON prior_auths (patient_id);
-- what the letter says is never changed: a wrong one is taken off with a reason and entered again
REVOKE UPDATE ON prior_auths FROM ehr_app;
GRANT UPDATE (asked_on, asked_by, look_again_on, closed_at, closed_by, removed_at, removed_by, removed_reason) ON prior_auths TO ehr_app;

-- As in migration 041, and the approval's number may now follow the chart as well while the claim waits for the biller and was never sent: the drug is often recorded, or the letter typed in,
-- after the visit was signed. On a corrected claim the number is what a person wrote, and stays fixed.
CREATE OR REPLACE FUNCTION claim_content_fixed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.superseded_at IS NOT NULL AND NOT (OLD.clearinghouse_status IN ('submitted', 'accepted', 'error', 'rejected')
      AND NEW.clearinghouse_status IN ('paid', 'denied') AND (NEW.superseded_at, NEW.submitted_at, NEW.clearinghouse_ref)
      IS NOT DISTINCT FROM (OLD.superseded_at, OLD.submitted_at, OLD.clearinghouse_ref)) THEN
    RAISE EXCEPTION 'this claim was replaced by a corrected one and cannot change' USING ERRCODE = 'check_violation';
  END IF;
  -- a claim on its way to the clearinghouse, or still with the payer, cannot be replaced
  IF OLD.superseded_at IS NULL AND NEW.superseded_at IS NOT NULL AND OLD.clearinghouse_status NOT IN ('review', 'rejected', 'error', 'denied', 'paid')
     AND NOT claim_late(OLD) THEN
    RAISE EXCEPTION 'a % claim cannot be replaced yet', OLD.clearinghouse_status USING ERRCODE = 'check_violation';
  END IF;
  IF (NEW.icd10_codes, NEW.encounter_id, NEW.clinic_id,
      NEW.environment, NEW.coding_version, NEW.review_reasons, NEW.replaces_claim_id, NEW.correction_reason,
      NEW.corrected_by, NEW.frequency_code, NEW.original_ref)
     IS DISTINCT FROM
     (OLD.icd10_codes, OLD.encounter_id, OLD.clinic_id,
      OLD.environment, OLD.coding_version, OLD.review_reasons, OLD.replaces_claim_id, OLD.correction_reason,
      OLD.corrected_by, OLD.frequency_code, OLD.original_ref)
     OR (NEW.prior_auth_number IS DISTINCT FROM OLD.prior_auth_number AND OLD.replaces_claim_id IS NOT NULL)
     OR ((NEW.cpt_codes, NEW.modifiers, NEW.total_charges, NEW.drugs_unbilled, NEW.to_do, NEW.prior_auth_number)
           IS DISTINCT FROM (OLD.cpt_codes, OLD.modifiers, OLD.total_charges, OLD.drugs_unbilled, OLD.to_do, OLD.prior_auth_number)
         AND (OLD.clearinghouse_status = 'review' AND NEW.clearinghouse_status = 'review' AND OLD.frequency_code <> '8'
                  AND OLD.superseded_at IS NULL AND NEW.superseded_at IS NULL AND OLD.closed_at IS NULL AND NEW.closed_at IS NULL
                  AND OLD.last_attempt_at IS NULL AND OLD.submitted_at IS NULL AND OLD.paid_amount IS NULL
                  AND claim_service_lines(NEW.cpt_codes) = claim_service_lines(OLD.cpt_codes)
                  AND NEW.total_charges = (SELECT coalesce(sum((l->>'charge')::numeric), 0) FROM jsonb_array_elements(NEW.cpt_codes) l)) IS NOT TRUE) THEN
    RAISE EXCEPTION 'claim codes and charges are fixed at signing; replace the claim with a corrected claim'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;

-- May the number on this claim go out to this insurer? 'removed': the letter it is from was taken off as a mistake; 'insurer': another insurer gave it; NULL: nothing against it (a number that is on no
-- letter here is a person's own). Asked at the approval and by the worker right before sending.
CREATE FUNCTION claim_approval_gone(c billing_claims, payer text) RETURNS text LANGUAGE sql STABLE AS $$
  SELECT CASE WHEN c.frequency_code = '8' OR c.prior_auth_number IS NULL OR count(*) = 0 OR bool_or(a.removed_at IS NULL AND (a.payer_id IS NULL OR payer IS NULL OR payer_key(a.payer_id) = payer_key(payer))) THEN NULL
              WHEN bool_and(a.removed_at IS NOT NULL) THEN 'removed' ELSE 'insurer' END
  FROM prior_auths a JOIN encounters e ON e.patient_id = a.patient_id AND e.encounter_id = c.encounter_id
  WHERE a.auth_number = c.prior_auth_number AND a.status = 'approved'
$$;
GRANT SELECT (auth_id, clinic_id, patient_id, status, auth_number, payer_id, removed_at) ON prior_auths TO ehr_worker;
