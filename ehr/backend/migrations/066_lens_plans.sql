-- The lens a surgeon has chosen for a cataract operation, per eye, and every comparison of a lens box with it (app/lens_plan.py). Nothing here is calculated or read out of a note.
-- A BETWEEN has a CHECK of its own: joined to another condition PostgreSQL writes it with other brackets after a restore, and app/backup.py then refuses the copy.
-- Rows are never changed or deleted: the newest row of an eye counts, model NULL takes the plan away.
CREATE TABLE lens_plans (
  plan_id      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL DEFAULT current_clinic(),
  patient_id   uuid NOT NULL,
  eye          text NOT NULL CHECK (eye IN ('OD', 'OS')),
  model        text CHECK (length(btrim(model)) BETWEEN 2 AND 40),                  -- as it is printed on the box
  power        numeric(4,2) CHECK (power BETWEEN -20 AND 60) CHECK (power % 0.25 = 0),
  cylinder     numeric(4,2) CHECK (cylinder BETWEEN 0.25 AND 15) CHECK (cylinder % 0.25 = 0),   -- a toric lens: its strength and where it has to lie, always both
  axis         smallint CHECK (axis BETWEEN 1 AND 180),
  target       numeric(4,2) CHECK (target BETWEEN -10 AND 5),                       -- the glasses number the surgeon aims at
  backup_model text CHECK (length(btrim(backup_model)) BETWEEN 2 AND 40),
  backup_power numeric(4,2) CHECK (backup_power BETWEEN -20 AND 60) CHECK (backup_power % 0.25 = 0),
  charts       text NOT NULL DEFAULT '',                                            -- lens_plan.charts() when it was set: joined or separated since then, it does not count
  set_by       uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  set_at       timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (num_nonnulls(model, power, target) IN (0, 3)),
  CHECK (num_nonnulls(cylinder, axis) IN (0, 2)),
  CHECK (num_nonnulls(backup_model, backup_power) IN (0, 2)),
  CHECK (model IS NOT NULL OR num_nonnulls(cylinder, backup_model) = 0),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX lens_plans_patient ON lens_plans (patient_id, eye, set_at DESC);

-- What somebody typed from the lens box, and what came of comparing it. `plan_id` = the plan it was compared with: once there is a newer one, this comparison says nothing any more.
CREATE TABLE lens_checks (
  check_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id  uuid NOT NULL DEFAULT current_clinic(),
  patient_id uuid NOT NULL,
  eye        text NOT NULL CHECK (eye IN ('OD', 'OS')),
  model      text NOT NULL CHECK (length(model) <= 40),
  power      numeric(4,2) NOT NULL,
  cylinder   numeric(4,2),
  plan_id    uuid REFERENCES lens_plans,
  result     text NOT NULL CHECK (result IN ('same', 'backup', 'stop')),
  why        jsonb NOT NULL DEFAULT '[]',                                            -- the lines that stood on the screen
  checked_by uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  checked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (result = 'stop' OR plan_id IS NOT NULL),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX lens_checks_patient ON lens_checks (patient_id, checked_at DESC);

DO $$
DECLARE t text; k text;
BEGIN
  FOR t, k IN VALUES ('lens_plans', 'plan_id'), ('lens_checks', 'check_id') LOOP
    EXECUTE format('CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION chart_joined()', t);      -- what arrives for a joined chart lands on the kept one (migration 048)
    EXECUTE format('CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION audit_write(%L)', t, k);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic())', t);
    EXECUTE format('GRANT SELECT, INSERT ON %I TO ehr_app', t);
  END LOOP;
END $$;
