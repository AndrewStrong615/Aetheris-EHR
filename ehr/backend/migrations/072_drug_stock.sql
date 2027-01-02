-- The drugs for injections that lie in the clinic's refrigerator (app/stock.py): which lot, until when it may be used, who paid for it, and what became of every single one.
-- How many are left is never stored: it is what was counted in or out (drug_counts) less what was taken (drug_draws).
CREATE TABLE drug_lots (
  lot_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id   uuid NOT NULL DEFAULT current_clinic(),
  product     text NOT NULL CHECK (length(btrim(product)) BETWEEN 2 AND 120),
  lot         text NOT NULL CHECK (length(btrim(lot)) BETWEEN 1 AND 40),
  lot_key     text NOT NULL CHECK (lot_key <> ''),                                  -- letters and digits only, in capitals: how two spellings of a lot are compared (stock.key)
  expires_on  date NOT NULL,                                                        -- the last day it may be used
  source      text NOT NULL CHECK (source IN ('bought', 'sample', 'pharmacy')),     -- the clinic paid / a free sample / sent for one patient by a pharmacy: only the first is ever billed
  gtin        text CHECK (gtin ~ '^[0-9]{14}$'),                                    -- the product number in the barcode: the next scan knows the drug
  received_by uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (lot_id, clinic_id)
);
CREATE UNIQUE INDEX drug_lots_once ON drug_lots (clinic_id, lower(product), lot_key, source);

-- Every change of a count by hand: boxes that came, a new count with its reason. Never changed afterwards.
CREATE TABLE drug_counts (
  count_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id uuid NOT NULL DEFAULT current_clinic(),
  lot_id    uuid NOT NULL,
  change    integer NOT NULL CHECK (change <> 0) CHECK (change BETWEEN -1000 AND 1000),
  reason    text,                                                                   -- NULL: boxes that came
  done_by   uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  done_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (lot_id, clinic_id) REFERENCES drug_lots (lot_id, clinic_id)
);
CREATE INDEX drug_counts_lot ON drug_counts (lot_id);

-- One single dose, taken out for one eye at one visit, and what became of it. No patient number: the visit has one, and a visit that moves to another chart takes it along.
CREATE TABLE drug_draws (
  draw_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL DEFAULT current_clinic(),
  encounter_id uuid NOT NULL,
  eye          text NOT NULL CHECK (eye IN ('OD', 'OS', 'NA')),
  lot_id       uuid,                                                                -- NULL: somebody looked, it was from none of the lots here
  status       text NOT NULL CHECK (status IN ('out', 'given', 'back', 'wasted', 'elsewhere')),
  treatment_id uuid REFERENCES treatments,                                          -- the treatment of the signed note it was given as
  taken_by     uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  taken_at     timestamptz NOT NULL DEFAULT clock_timestamp(),
  another      boolean NOT NULL DEFAULT false,                                      -- the box is surely another product than the signed note says: the physician and the biller are asked
  ended_by     uuid REFERENCES users,
  ended_at     timestamptz,
  CONSTRAINT draw_ended_whole CHECK ((status = 'out') = (ended_at IS NULL) AND (ended_at IS NULL) = (ended_by IS NULL)),
  CONSTRAINT draw_of_a_lot CHECK ((status = 'elsewhere') = (lot_id IS NULL)),
  CONSTRAINT draw_of_a_treatment CHECK (treatment_id IS NULL OR status IN ('given', 'elsewhere')),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  FOREIGN KEY (lot_id, clinic_id) REFERENCES drug_lots (lot_id, clinic_id)
);
CREATE UNIQUE INDEX drug_draws_treatment ON drug_draws (treatment_id) WHERE treatment_id IS NOT NULL;
CREATE UNIQUE INDEX drug_draws_out ON drug_draws (encounter_id, eye, lot_id) WHERE status = 'out';
CREATE INDEX drug_draws_visit ON drug_draws (encounter_id);
CREATE INDEX drug_draws_lot ON drug_draws (lot_id);

DO $$
DECLARE t text; k text;
BEGIN
  FOR t, k IN VALUES ('drug_lots', 'lot_id'), ('drug_counts', 'count_id'), ('drug_draws', 'draw_id') LOOP
    EXECUTE format('CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION audit_write(%L)', t, k);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic())', t);
    EXECUTE format('GRANT SELECT, INSERT ON %I TO ehr_app', t);
  END LOOP;
END $$;
GRANT UPDATE (expires_on, source, gtin, product, lot, lot_key) ON drug_lots TO ehr_app;
GRANT UPDATE (status, eye, treatment_id, another, ended_by, ended_at) ON drug_draws TO ehr_app;
