-- The clinic's own glasses shop (app/glasses_shop.py): frames on the shelf, and every pair of glasses from the order to the pick-up. Nothing is sent to a lab: the order is printed.
-- A pair belongs to the visit whose signed prescription it is made from, so it moves with that visit when charts are joined or separated. The numbers are a copy of that prescription.
ALTER TABLE clinics ADD COLUMN glasses_shop boolean NOT NULL DEFAULT false;
GRANT UPDATE (glasses_shop) ON clinics TO ehr_app;

CREATE TABLE frames (
  frame_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id  uuid NOT NULL DEFAULT current_clinic(),
  brand      text NOT NULL CHECK (length(btrim(brand)) BETWEEN 1 AND 60),
  model      text NOT NULL CHECK (length(btrim(model)) BETWEEN 1 AND 60),
  colour     text NOT NULL DEFAULT '' CHECK (length(colour) <= 40),
  size       text NOT NULL DEFAULT '' CHECK (length(size) <= 20),                  -- as on the temple: 52-18-140
  barcode    text CHECK (length(barcode) BETWEEN 3 AND 40),
  price      numeric(8,2) CHECK (price >= 0),                                       -- what the patient pays for the frame; NULL: nobody has said
  added_by   uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  added_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (frame_id, clinic_id)
);
CREATE UNIQUE INDEX frames_once ON frames (clinic_id, lower(brand), lower(model), lower(colour), lower(size));
CREATE UNIQUE INDEX frames_barcode ON frames (clinic_id, barcode) WHERE barcode IS NOT NULL;

-- Every change of a count by hand: frames that came, a new count with its reason. How many are left is never stored: this, less the orders that took one.
CREATE TABLE frame_counts (
  count_id  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id uuid NOT NULL DEFAULT current_clinic(),
  frame_id  uuid NOT NULL,
  change    integer NOT NULL CHECK (change <> 0) CHECK (change BETWEEN -5000 AND 5000),
  reason    text,                                                                   -- NULL: frames that came
  done_by   uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  done_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (frame_id, clinic_id) REFERENCES frames (frame_id, clinic_id)
);
CREATE INDEX frame_counts_frame ON frame_counts (frame_id);

CREATE TABLE glasses_orders (
  order_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id    uuid NOT NULL DEFAULT current_clinic(),
  number       integer NOT NULL CHECK (number > 0),                                 -- stands on the tray and on the lab's sheet
  encounter_id uuid NOT NULL,
  rx_id        uuid NOT NULL REFERENCES prescriptions,
  od           jsonb NOT NULL,                                                      -- the prescription's numbers, as they were ordered
  os           jsonb NOT NULL,
  use          text NOT NULL CHECK (use IN ('distance', 'reading', 'bifocal', 'progressive')),
  material     text NOT NULL CHECK (material IN ('plastic', 'polycarbonate', 'trivex', 'high index')),
  extras       text[] NOT NULL DEFAULT '{}',
  pd_od        numeric(3,1) NOT NULL CHECK (pd_od BETWEEN 20 AND 40),                -- from the middle of the nose to the pupil, looking far, millimetres
  pd_os        numeric(3,1) NOT NULL CHECK (pd_os BETWEEN 20 AND 40),
  height_od    numeric(3,1) CHECK (height_od BETWEEN 8 AND 40),                      -- bifocal line or fitting cross above the lower edge of the lens
  height_os    numeric(3,1) CHECK (height_os BETWEEN 8 AND 40),
  frame_id     uuid,                                                                -- one of ours
  own_frame    text CHECK (length(btrim(own_frame)) BETWEEN 2 AND 120),             -- or the patient's own, or one the lab supplies
  note         text CHECK (length(note) <= 300),
  instead_of   uuid REFERENCES glasses_orders,                                      -- the order this one takes the place of
  state        text NOT NULL DEFAULT 'lab' CHECK (state IN ('lab', 'came', 'told', 'picked', 'cancelled')),      -- where the steps lead (glasses_shop.fold), written together with each step
  due          date NOT NULL,
  frame_back   boolean NOT NULL DEFAULT false,                                      -- cancelled, and our frame hangs on the shelf again
  ordered_by   uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  ordered_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (order_id, clinic_id),
  UNIQUE (clinic_id, number),
  CONSTRAINT order_one_frame CHECK ((frame_id IS NULL) <> (own_frame IS NULL)),
  CONSTRAINT order_heights CHECK ((use IN ('bifocal', 'progressive')) = (height_od IS NOT NULL AND height_os IS NOT NULL) AND (height_od IS NULL) = (height_os IS NULL)),
  CONSTRAINT order_frame_back CHECK (NOT frame_back OR state = 'cancelled' AND frame_id IS NOT NULL),
  FOREIGN KEY (encounter_id, clinic_id) REFERENCES encounters (encounter_id, clinic_id),
  FOREIGN KEY (frame_id, clinic_id) REFERENCES frames (frame_id, clinic_id)
);
CREATE INDEX glasses_orders_visit ON glasses_orders (encounter_id);
CREATE INDEX glasses_orders_frame ON glasses_orders (frame_id);
CREATE INDEX glasses_orders_instead ON glasses_orders (instead_of) WHERE instead_of IS NOT NULL;

-- What happened to a pair, one row per press, never changed. 'back' takes the newest one that counts back.
CREATE TABLE glasses_order_steps (
  step_id   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id uuid NOT NULL DEFAULT current_clinic(),
  order_id  uuid NOT NULL,
  n         integer NOT NULL CHECK (n > 0),
  kind      text NOT NULL CHECK (kind IN ('lab', 'later', 'came', 'again', 'told', 'picked', 'kept', 'cancelled', 'back')),
  due       date,
  reason    text CHECK (length(reason) <= 300),
  facts     jsonb NOT NULL DEFAULT '{}',                                            -- came: what the lensmeter read; kept: which change of the prescription was looked at; cancelled: frame_back
  done_by   uuid NOT NULL DEFAULT current_app_user() REFERENCES users,
  done_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (order_id, n),
  FOREIGN KEY (order_id, clinic_id) REFERENCES glasses_orders (order_id, clinic_id)
);

DO $$
DECLARE t text; k text;
BEGIN
  FOR t, k IN VALUES ('frames', 'frame_id'), ('frame_counts', 'count_id'), ('glasses_orders', 'order_id'), ('glasses_order_steps', 'step_id') LOOP
    EXECUTE format('CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION audit_write(%L)', t, k);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic())', t);
    EXECUTE format('GRANT SELECT, INSERT ON %I TO ehr_app', t);
  END LOOP;
END $$;
GRANT UPDATE (brand, model, colour, size, barcode, price) ON frames TO ehr_app;
GRANT UPDATE (state, due, frame_back) ON glasses_orders TO ehr_app;
