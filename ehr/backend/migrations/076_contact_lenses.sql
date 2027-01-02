-- Contact lenses are fitted, tried and prescribed on the visit (app/contact_lenses.py). Like the glasses prescription, a row is never changed: whatever is corrected, made final or withdrawn is a new row,
-- and the newest one of a visit counts.
--   final: false = trial lenses (the fitting goes on, nothing to buy lenses with), true = the prescription; NULL = typed through the old route, nobody was asked which of the two it is.
--   replacement: how often a lens is thrown away. od / os: {"none": true} = no lens for this eye.
ALTER TABLE prescriptions ADD COLUMN final boolean, ADD COLUMN replacement text CHECK (replacement IN ('day', '2 weeks', 'month', 'quarter', 'year'));

CREATE FUNCTION contact_eye_ok(e jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT coalesce(e = '{"none": true}' OR jsonb_typeof(e -> 'sph') = 'number' AND jsonb_typeof(e -> 'bc') = 'number' AND jsonb_typeof(e -> 'dia') = 'number' AND length(btrim(e ->> 'brand')) >= 2
    AND (NOT e ? 'cyl' OR jsonb_typeof(e -> 'cyl') = 'number' AND (e ->> 'cyl')::numeric < 0 AND (e ->> 'axis')::int BETWEEN 1 AND 180) AND (e ? 'cyl' OR NOT e ? 'axis'), false) $$;

CREATE OR REPLACE FUNCTION prescription_locked() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    RAISE EXCEPTION 'a prescription is never changed, signed or not: a corrected one is a new row' USING ERRCODE = 'check_violation';
  END IF;
  IF EXISTS (SELECT 1 FROM encounters e WHERE e.status IN ('signed', 'billed') AND e.encounter_id = (CASE WHEN TG_OP = 'INSERT' THEN NEW.encounter_id ELSE OLD.encounter_id END))
     AND NOT (TG_OP = 'INSERT' AND (NEW.kind = 'glasses' OR NEW.final IS NOT NULL) AND length(btrim(coalesce(NEW.reason, ''))) >= 3) THEN
    RAISE EXCEPTION 'encounter is signed: % cannot be changed (the signing physician adds a corrected prescription with a reason)', TG_TABLE_NAME USING ERRCODE = 'check_violation';
  END IF;
  IF TG_OP = 'INSERT' AND (NEW.kind = 'glasses' OR NEW.final IS NOT NULL) THEN      -- nobody but the database says when it was written and after which version of the note: a later correction of the note holds it back
    NEW.created_at := clock_timestamp();
    SELECT max(version) INTO NEW.note_version FROM notes WHERE encounter_id = NEW.encounter_id AND EXISTS (SELECT 1 FROM notes s WHERE s.encounter_id = NEW.encounter_id AND s.kind = 'signed');      -- no signed note yet: nobody signed this
    IF NEW.kind = 'glasses' AND (NEW.final IS NOT NULL OR NOT EXISTS (SELECT 1 FROM encounters e WHERE e.encounter_id = NEW.encounter_id AND e.provider_id = current_app_user() AND e.provider_id = NEW.written_by AND NEW.expires_on <= e.date_of_service + 366)
       OR NOT glasses_eye_ok(NEW.od) OR NOT glasses_eye_ok(NEW.os)) THEN
      RAISE EXCEPTION 'a glasses prescription needs the physician of the visit, a power for each eye and at most a year' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.kind = 'contacts' AND (NOT EXISTS (SELECT 1 FROM encounters e WHERE e.encounter_id = NEW.encounter_id AND e.provider_id = current_app_user() AND e.provider_id = NEW.written_by AND e.status <> 'cancelled')
       OR NEW.expires_on > current_date + 366 OR NOT contact_eye_ok(NEW.od) OR NOT contact_eye_ok(NEW.os) OR NEW.od ? 'none' AND NEW.os ? 'none') THEN
      RAISE EXCEPTION 'contact lenses need the physician of the visit, a lens for at least one eye, every number of it, and at most a year' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  RETURN CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END;
END $$;
