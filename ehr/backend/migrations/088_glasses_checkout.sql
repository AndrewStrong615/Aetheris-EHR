-- Glasses shop, checkout (app/glasses_money.py, glasses_shop_routes.py): what a pair costs, what the patient paid for it, and a pair that comes back. No card is charged, nothing is sent to a vision insurer.
-- The money stands in the clinic's one book (patient_payments) with the order it is for. It is a purse of its own beside the visits: a payment for glasses never pays a visit, a statement or a payment plan, and is no copay.
ALTER TABLE clinics ADD COLUMN glasses_prices jsonb;      -- what the clinic charges for lenses, materials and coatings, and its sales tax; NULL: nobody has entered any
GRANT UPDATE (glasses_prices) ON clinics TO ehr_app;

-- One pair that is ordered anew before it was picked up is still one sale: what was paid goes along. NULL: the order is a sale of its own.
ALTER TABLE glasses_orders ADD COLUMN bill_id uuid, ADD FOREIGN KEY (bill_id, clinic_id) REFERENCES glasses_orders (order_id, clinic_id);
CREATE INDEX glasses_orders_bill ON glasses_orders ((coalesce(bill_id, order_id)));

-- price: what was agreed (the newest one counts, it changes nothing about where the pair is); returned: picked up and brought back. facts.keeps of 'returned' and 'cancelled': what the clinic keeps of the money.
ALTER TABLE glasses_order_steps DROP CONSTRAINT glasses_order_steps_kind_check,
  ADD CONSTRAINT glasses_order_steps_kind_check CHECK (kind IN ('lab', 'later', 'came', 'again', 'told', 'picked', 'kept', 'cancelled', 'back', 'price', 'returned')),
  ADD CONSTRAINT step_price CHECK (kind <> 'price' OR coalesce(jsonb_typeof(facts -> 'pays') = 'string' AND facts ->> 'pays' ~ '^\d+\.\d\d$', false));

ALTER TABLE patient_payments ADD COLUMN for_order uuid, ADD FOREIGN KEY (for_order, clinic_id) REFERENCES glasses_orders (order_id, clinic_id),
  ADD CONSTRAINT payment_for_one_thing CHECK (for_order IS NULL OR (for_claim IS NULL AND method <> 'writeoff'));
CREATE INDEX payments_by_order ON patient_payments (for_order) WHERE for_order IS NOT NULL;

-- The bill of every sale, per patient, at the order that carries it: the one that is not over (there is never more than one, glasses_shop_routes.py), else the one that ended last.
-- due: its newest price (NULL: nobody has said one); when every order is over, what the clinic keeps of it, never more than came in.
CREATE VIEW glasses_bills WITH (security_invoker = true) AS
  SELECT h.order_id, h.patient_id, h.bill, h.live, m.paid, d.due, d.due - m.paid AS left_to_pay
  FROM (SELECT DISTINCT ON (coalesce(o.bill_id, o.order_id), e.patient_id) o.order_id, e.patient_id, coalesce(o.bill_id, o.order_id) AS bill, o.state <> 'cancelled' AS live, x.keeps
        FROM glasses_orders o JOIN encounters e USING (encounter_id)
        LEFT JOIN LATERAL (SELECT s.done_at, coalesce((s.facts ->> 'keeps')::numeric, 0) AS keeps FROM glasses_order_steps s WHERE o.state = 'cancelled' AND s.order_id = o.order_id AND s.kind IN ('cancelled', 'returned') ORDER BY s.n DESC LIMIT 1) x ON true
        ORDER BY coalesce(o.bill_id, o.order_id), e.patient_id, o.state = 'cancelled', x.done_at DESC, o.number DESC) h,
       LATERAL (SELECT coalesce(sum(y.amount), 0) AS paid FROM patient_payments y JOIN glasses_orders b ON b.order_id = y.for_order WHERE coalesce(b.bill_id, b.order_id) = h.bill AND y.patient_id = h.patient_id) m,
       LATERAL (SELECT CASE WHEN h.live THEN (SELECT (s.facts ->> 'pays')::numeric FROM glasses_order_steps s WHERE s.order_id = h.order_id AND s.kind = 'price' ORDER BY s.n DESC LIMIT 1)
                            ELSE greatest(0, least(m.paid, h.keeps)) END AS due) d;
GRANT SELECT ON glasses_bills TO ehr_app;

-- as in 053, without what was paid for glasses
CREATE OR REPLACE VIEW patient_balances WITH (security_invoker = true) AS
  SELECT p.patient_id, s.owed - r.received - s.written_off AS balance, s.owed, r.received,
         (SELECT min(posted_at)::date FROM (SELECT posted_at, sum(share - written_off) OVER (ORDER BY posted_at, encounter_id) AS so_far
            FROM visit_shares v WHERE v.patient_id = p.patient_id) o WHERE so_far > r.received) AS owed_since,
         s.written_off, s.waiting
  FROM patients p,
       LATERAL (SELECT coalesce(sum(share), 0) AS owed, coalesce(sum(written_off), 0) AS written_off, coalesce(sum(waiting), 0) AS waiting FROM visit_shares v WHERE v.patient_id = p.patient_id) s,
       LATERAL (SELECT coalesce(sum(amount), 0) AS received FROM patient_payments y WHERE y.patient_id = p.patient_id AND method <> 'writeoff' AND for_order IS NULL) r;

-- The rules of the book and the separation of two charts, as they are, with the glasses in them.
DO $do$
DECLARE def text; part text[];
BEGIN
  def := pg_get_functiondef('patient_payment_rules()'::regprocedure);
  FOREACH part SLICE 1 IN ARRAY ARRAY[
    -- a void takes the order along
    ['p.for_claim IS NOT DISTINCT FROM NEW.for_claim AND', 'p.for_claim IS NOT DISTINCT FROM NEW.for_claim AND p.for_order IS NOT DISTINCT FROM NEW.for_order AND'],
    -- each purse for itself: never more back than came in for this very sale
    ['IF NEW.amount < 0 AND NEW.amount +', $x$IF NEW.for_order IS NOT NULL THEN
    IF NOT EXISTS (SELECT 1 FROM glasses_orders o JOIN encounters e USING (encounter_id) WHERE o.order_id = NEW.for_order AND e.patient_id = NEW.patient_id) THEN
      RAISE EXCEPTION 'this glasses order is not on this patient''s chart' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.amount < 0 AND NEW.amount + (SELECT coalesce(sum(y.amount), 0) FROM patient_payments y JOIN glasses_orders o ON o.order_id = y.for_order JOIN glasses_orders n ON n.order_id = NEW.for_order
                                        WHERE y.patient_id = NEW.patient_id AND coalesce(o.bill_id, o.order_id) = coalesce(n.bill_id, n.order_id)) < 0 THEN
      RAISE EXCEPTION 'more would go back than was paid for these glasses' USING ERRCODE = 'check_violation';
    END IF;
  ELSIF NEW.amount < 0 AND NEW.amount +$x$],
    ['WHERE patient_id = NEW.patient_id AND (method =', 'WHERE patient_id = NEW.patient_id AND for_order IS NULL AND (method =']] LOOP
    IF strpos(def, part[1]) = 0 THEN RAISE EXCEPTION 'patient_payment_rules() has changed: look at migration 088 again'; END IF;
    def := replace(def, part[1], part[2]);
  END LOOP;
  EXECUTE def;
  def := pg_get_functiondef('chart_separate(uuid, text)'::regprocedure);
  IF strpos(def, 'WHEN ''patient_payments'' THEN ''') = 0 THEN RAISE EXCEPTION 'chart_separate has changed: look at migration 088 again'; END IF;
  def := replace(def, 'WHEN ''patient_payments'' THEN ''', 'WHEN ''patient_payments'' THEN ''x.for_order IN (SELECT order_id FROM glasses_orders WHERE encounter_id = ANY($4)) OR ');
  IF strpos(def, '  UPDATE chart_joins SET moving = NULL, undone_at') = 0 THEN RAISE EXCEPTION 'chart_separate has changed: look at migration 088 again'; END IF;
  EXECUTE replace(def, '  UPDATE chart_joins SET moving = NULL, undone_at', $x$  -- a sale of glasses whose orders belong to two people now is two sales, for good: joined once more, each still has its own money
  UPDATE glasses_orders o SET bill_id = nullif(g.first, o.order_id)
    FROM (SELECT x.order_id, first_value(x.order_id) OVER (PARTITION BY x.bill_id, e.patient_id ORDER BY x.number) AS first
          FROM glasses_orders x JOIN encounters e USING (encounter_id) JOIN glasses_orders r ON r.order_id = x.bill_id JOIN encounters v ON v.encounter_id = r.encounter_id
          WHERE e.patient_id IN (j.kept, j.other) AND v.patient_id <> e.patient_id) g WHERE o.order_id = g.order_id;
  UPDATE chart_joins SET moving = NULL, undone_at$x$);
END $do$;
