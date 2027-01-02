-- What a visit will probably cost, told before it (app/estimates.py), and a balance that is paid in parts (app/payment_plans.py). Nothing here charges a card or sends anything.

-- what the insurer's answer says the patient pays of what is left after the deductible; NULL = it did not say, and then the estimate says so, too
ALTER TABLE eligibility_checks ADD COLUMN coinsurance int CHECK (coinsurance BETWEEN 0 AND 100);

-- One row per printed estimate, with every word of it: the patient holds that page, and a bill is compared with it. Never changed.
CREATE TABLE cost_estimates (
  estimate_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id      uuid NOT NULL DEFAULT current_clinic(),
  patient_id     uuid NOT NULL,
  appointment_id uuid REFERENCES appointments (appointment_id),       -- NULL: asked for without a booking
  total          numeric(10, 2) NOT NULL CHECK (total >= 0),
  part           numeric(10, 2) CHECK (part >= 0),                    -- what the patient was told to expect; NULL = nobody knew yet
  content        jsonb NOT NULL,
  given_by       uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  given_at       timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX cost_estimates_patient ON cost_estimates (patient_id, given_at DESC);
CREATE INDEX cost_estimates_booking ON cost_estimates (appointment_id) WHERE appointment_id IS NOT NULL;

-- What was agreed. What is paid, late or left is never stored: it is worked out from the account at every look. A change is a new plan, and the old one ends.
CREATE TABLE payment_plans (
  plan_id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id     uuid NOT NULL DEFAULT current_clinic(),
  patient_id    uuid NOT NULL,
  total         numeric(10, 2) NOT NULL CHECK (total > 0),            -- the balance on that day
  monthly       numeric(10, 2) NOT NULL CHECK (monthly > 0 AND monthly <= total),
  first_on      date NOT NULL,
  visits        uuid[] NOT NULL CHECK (cardinality(visits) > 0),      -- whose bills it is about: a later visit is not part of it
  agreed_by     uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  agreed_at     timestamptz NOT NULL DEFAULT clock_timestamp(),
  look_again_on date,                                                 -- a payment is late and somebody has spoken to the patient
  ended_at      timestamptz,
  ended_by      uuid REFERENCES users,
  end_reason    text CHECK (imaging_text_ok(end_reason, 3, 300)),
  CONSTRAINT plan_end_is_whole CHECK ((ended_at IS NULL) = (ended_by IS NULL) AND (ended_at IS NULL) = (end_reason IS NULL)),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX payment_plans_patient ON payment_plans (patient_id);
CREATE INDEX payment_plans_open ON payment_plans (clinic_id) WHERE ended_at IS NULL;

DO $$
DECLARE t text; k text;
BEGIN
  FOR t, k IN VALUES ('cost_estimates', 'estimate_id'), ('payment_plans', 'plan_id') LOOP
    EXECUTE format('CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION chart_joined()', t);
    EXECUTE format('CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION audit_write(%L)', t, k);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic())', t);
  END LOOP;
END $$;
-- who and when cannot be written: they are the caller and the moment. What was agreed cannot be changed, only ended
GRANT SELECT, INSERT (estimate_id, patient_id, appointment_id, total, part, content) ON cost_estimates TO ehr_app;
GRANT SELECT, INSERT (plan_id, patient_id, total, monthly, first_on, visits), UPDATE (look_again_on, ended_at, ended_by, end_reason) ON payment_plans TO ehr_app;
