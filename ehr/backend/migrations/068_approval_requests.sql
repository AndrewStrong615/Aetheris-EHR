-- Asking an insurer for an approval electronically (app/ask_insurer.py). One row = one request (X12 278) with its sheet of facts (papers, migration 061). What the insurer approves becomes an ordinary
-- row of prior_auths, as if somebody had typed in the letter: there is one place for approvals, and this is not it.
--   ready     the worker sends it at next_at              waiting     the insurer has it; looked at again at next_at
--   sending   on its way, until lease_until               approved    / not needed / denied / asks (wants more, or changed something: a person reads it) / refused (does not know the patient)
--   failed    could not be sent: the paper goes by hand   stopped     a person was quicker, or the paper is not wanted any more
CREATE TABLE approval_requests (
  request_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),     -- also the trace number the insurer's answer must carry
  clinic_id    uuid NOT NULL DEFAULT current_clinic(),
  patient_id   uuid NOT NULL,
  encounter_id uuid NOT NULL,                                  -- the signed visit whose facts go along
  paper_id     uuid NOT NULL REFERENCES papers,
  renews       uuid REFERENCES prior_auths,                    -- the approval that runs out
  drug         text NOT NULL,
  eye          text NOT NULL CHECK (eye IN ('OD', 'OS', 'OU')),
  codes        text[] NOT NULL CHECK (cardinality(codes) > 0), -- what is asked for: the procedure, and the injected drug's own code
  urgent       boolean NOT NULL DEFAULT false,
  payer_id     text NOT NULL,                                  -- the insurer and number on the chart when it was made; the worker refuses to send when they have changed
  member_id    text,
  status       text NOT NULL DEFAULT 'ready' CHECK (status IN ('ready', 'sending', 'waiting', 'approved', 'not needed', 'denied', 'asks', 'refused', 'failed', 'stopped')),
  status_detail text,                                          -- the insurer's own words, or why it was not sent
  attempts     integer NOT NULL DEFAULT 0,
  next_at      timestamptz NOT NULL DEFAULT now(),
  lease_until  timestamptz,
  sheet        jsonb,                                          -- the facts exactly as they were sent
  sent_at      timestamptz,
  answered_at  timestamptz,
  auth_id      uuid REFERENCES prior_auths,                    -- the approval that came of it
  task_id      uuid REFERENCES tasks,                          -- the task that stands for it now: the front desk's "Insurer's answer", or the physicians' after a refusal
  created_by   uuid DEFAULT current_app_user() REFERENCES users,     -- NULL = by itself, before an approval ran out
  created_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  CHECK ((status = 'sending') = (lease_until IS NOT NULL)),
  CHECK (status NOT IN ('waiting', 'approved', 'not needed', 'denied', 'asks', 'refused') OR sent_at IS NOT NULL AND sheet IS NOT NULL),
  CHECK ((status = 'approved') = (auth_id IS NOT NULL))
);
CREATE INDEX approval_requests_patient ON approval_requests (patient_id);
CREATE INDEX approval_requests_due ON approval_requests (next_at) WHERE status IN ('ready', 'sending', 'waiting');
-- two presses, or the worker and a person, at one moment: one request per paper is on its way
CREATE UNIQUE INDEX approval_requests_one ON approval_requests (paper_id) WHERE status IN ('ready', 'sending', 'waiting');

-- What was sent and what came of it does not change any more.
CREATE FUNCTION approval_request_locked() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF chart_moving(to_jsonb(OLD), to_jsonb(NEW)) THEN RETURN NEW; END IF;   -- two charts of one person are joined (048)
  IF OLD.status NOT IN ('ready', 'sending', 'waiting') THEN
    RAISE EXCEPTION 'this request has ended' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER locked BEFORE UPDATE ON approval_requests FOR EACH ROW EXECUTE FUNCTION approval_request_locked();
CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON approval_requests FOR EACH ROW EXECUTE FUNCTION chart_joined();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON approval_requests FOR EACH ROW EXECUTE FUNCTION audit_write('request_id');
ALTER TABLE approval_requests ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON approval_requests USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
GRANT SELECT, INSERT, UPDATE (status, status_detail, attempts, next_at, lease_until, sheet, sent_at, answered_at, auth_id, task_id) ON approval_requests TO ehr_app;

-- The sheet may now go by itself: then nobody "gave" it.
ALTER TABLE papers DROP CONSTRAINT papers_how_check;
ALTER TABLE papers ADD CONSTRAINT papers_how_check CHECK (how IN ('given to the patient', 'mailed', 'faxed', 'sent another way', 'sent electronically'));
DO $$
DECLARE c text;
BEGIN
  SELECT conname INTO STRICT c FROM pg_constraint WHERE conrelid = 'papers'::regclass AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%num_nonnulls(given_at, given_by, how, content)%';
  EXECUTE format('ALTER TABLE papers DROP CONSTRAINT %I', c);
END $$;
ALTER TABLE papers ADD CONSTRAINT papers_given_whole CHECK (num_nonnulls(given_at, how, content) IN (0, 3) AND (given_at IS NULL OR days IS NOT NULL OR eye IS NOT NULL)),
  ADD CONSTRAINT papers_given_by CHECK ((given_by IS NULL) = (how IS NULL OR how = 'sent electronically'));

-- For the worker, ids only: what is due, and the clinics that have approvals which may run out.
CREATE FUNCTION approval_jobs_due(max_rows integer) RETURNS TABLE (clinic_id uuid, request_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT r.clinic_id, r.request_id FROM approval_requests r
  WHERE (r.status IN ('ready', 'waiting') AND r.next_at <= now()) OR (r.status = 'sending' AND r.lease_until < now())
  ORDER BY r.next_at LIMIT max_rows
$$;
CREATE FUNCTION approval_clinics() RETURNS TABLE (clinic_id uuid) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT DISTINCT a.clinic_id FROM prior_auths a WHERE a.status = 'approved' AND a.removed_at IS NULL AND a.closed_at IS NULL AND a.valid_until IS NOT NULL
$$;
REVOKE ALL ON FUNCTION approval_jobs_due(integer), approval_clinics() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION approval_jobs_due(integer), approval_clinics() TO ehr_worker;
