-- The patient's own page from home (app/portal.py): sign-in without a password, what a physician released, and the check-in questions answered before the visit.
-- It is the first page that is open to people outside the clinic. Three fences, one behind the other:
--   1. A patient's key names a session, and the session an account. No route of the page takes the number of a patient; whose it is follows from the key alone (portal_session).
--   2. Everything the page shows is read as the database role ehr_portal. That role may read a handful of tables, and of these only the rows of the one patient of this request: a query that
--      forgot its WHERE shows nothing of anybody else.
--   3. An account dies by itself when it may not be the same person's any more (portal_alive, portal_changed): another number or birthday on the chart, charts joined or separated, switched off.

ALTER TABLE clinics ADD COLUMN portal boolean NOT NULL DEFAULT false;
GRANT UPDATE (portal) ON clinics TO ehr_app;

-- A phone number or an e-mail address in one form, or NULL. Only whole ones: "555-0100 ext. 4" and "call the daughter" open nothing.
CREATE FUNCTION portal_contact(said text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN lower(btrim(said)) ~ '^[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+$' THEN lower(btrim(said))
              WHEN said ~ '^[-0-9 ().+/]+$' AND regexp_replace(said, '\D', '', 'g') ~ '^1?[2-9][0-9]{9}$' THEN right(regexp_replace(said, '\D', '', 'g'), 10) END
$$;
-- Every time this chart was joined with another or separated (the same mark as lens_plan.charts). Owner's rights: the portal's role does not see chart_joins.
CREATE FUNCTION chart_mark(pid uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT coalesce(md5(string_agg(join_id::text || (undone_at IS NOT NULL)::text, ',' ORDER BY join_id)), '') FROM chart_joins WHERE pid IN (kept, other) AND clinic_id = (SELECT clinic_id FROM patients WHERE patient_id = pid)
$$;

-- When this chart was last joined with another or separated. A page printed before that may speak of the other person.
CREATE FUNCTION chart_since(pid uuid) RETURNS timestamptz LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT coalesce(max(greatest(joined_at, undone_at)), '-infinity') FROM chart_joins WHERE pid IN (kept, other) AND clinic_id = (SELECT clinic_id FROM patients WHERE patient_id = pid)
$$;

-- 1. Who may sign in. Made by a person of the clinic who has the patient in front of them or on the phone; bound to the number or address that stood on the chart then.
CREATE TABLE portal_accounts (
  account_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id  uuid NOT NULL DEFAULT current_clinic(),
  patient_id uuid NOT NULL,
  contact    text NOT NULL CHECK (contact = portal_contact(contact)),
  dob        date NOT NULL DEFAULT '1900-01-01',         -- the birthday on the chart of that moment (written by the trigger)
  charts     text NOT NULL DEFAULT '',                   -- chart_mark of that moment
  invited_by uuid NOT NULL REFERENCES users DEFAULT current_app_user(),
  invited_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  first_in   timestamptz,
  last_in    timestamptz,
  ended_at   timestamptz,
  ended_by   uuid REFERENCES users,
  CHECK (ended_at IS NOT NULL OR ended_by IS NULL),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX portal_accounts_patient ON portal_accounts (patient_id, invited_at DESC);
CREATE INDEX portal_accounts_contact ON portal_accounts (contact) WHERE ended_at IS NULL;
CREATE FUNCTION portal_stamp() RETURNS trigger LANGUAGE plpgsql AS $$      -- the mark is the database's, never the caller's
BEGIN
  NEW.charts := chart_mark(NEW.patient_id);
  IF TG_TABLE_NAME = 'portal_accounts' THEN NEW.dob := (SELECT p.dob FROM patients p WHERE p.patient_id = NEW.patient_id); END IF;
  RETURN NEW;
END $$;

-- 2. The check-in questions, answered at home. Like a tablet's answers they never change the chart: at check-in they become a check-in that is done (portal.brought), and the technician looks at them as at any other.
CREATE TABLE portal_forms (
  form_id    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id  uuid NOT NULL DEFAULT current_clinic(),
  patient_id uuid NOT NULL,
  charts     text NOT NULL DEFAULT '',
  shown      jsonb NOT NULL,                             -- what stood in the boxes (tablet_checkins.shown)
  answers    jsonb CHECK (length(answers::text) < 60000),
  begun_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
  saved_at   timestamptz,
  sent_at    timestamptz,
  pen        uuid,                                       -- of the page that opened the questions last: an older one on another device writes nothing any more
  used_at    timestamptz,                                -- the patient came: from here on it is the check-in's
  checkin_id uuid REFERENCES tablet_checkins,
  CHECK (sent_at IS NULL OR answers IS NOT NULL),
  CHECK (used_at IS NOT NULL OR checkin_id IS NULL),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id)
);
CREATE INDEX portal_forms_patient ON portal_forms (patient_id, begun_at DESC);

-- 3. What a physician has released: one study with the pictures and the reading that stood there at that moment. It names the study, not the patient: whose it is follows from the study.
CREATE TABLE portal_releases (
  release_id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  clinic_id      uuid NOT NULL DEFAULT current_clinic(),
  study_id       uuid NOT NULL,
  image_revision integer NOT NULL,
  words          text CHECK (words = btrim(words) AND words <> '' AND length(words) <= 1000),
  charts         text NOT NULL DEFAULT '',
  released_by    uuid NOT NULL REFERENCES users DEFAULT current_app_user(),
  released_at    timestamptz NOT NULL DEFAULT clock_timestamp(),
  hidden_by      uuid REFERENCES users,
  hidden_at      timestamptz,
  CHECK (num_nonnulls(hidden_by, hidden_at) IN (0, 2)),
  FOREIGN KEY (study_id, clinic_id) REFERENCES imaging_studies (study_id, clinic_id)
);
CREATE UNIQUE INDEX portal_releases_one ON portal_releases (study_id) WHERE hidden_at IS NULL;
CREATE FUNCTION portal_release_stamp() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.charts := chart_mark((SELECT patient_id FROM imaging_studies WHERE study_id = NEW.study_id)); RETURN NEW; END $$;
CREATE TRIGGER stamp BEFORE INSERT ON portal_releases FOR EACH ROW EXECUTE FUNCTION portal_release_stamp();

DO $$
DECLARE t text; k text;
BEGIN
  FOREACH t IN ARRAY ARRAY['portal_accounts', 'portal_forms'] LOOP
    EXECUTE format('CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION chart_joined()', t);      -- migration 048
    EXECUTE format('CREATE TRIGGER stamp BEFORE INSERT ON %I FOR EACH ROW EXECUTE FUNCTION portal_stamp()', t);
  END LOOP;
  FOR t, k IN VALUES ('portal_accounts', 'account_id'), ('portal_forms', 'form_id'), ('portal_releases', 'release_id') LOOP
    EXECUTE format('CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION audit_write(%L)', t, k);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant ON %I USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic())', t);
  END LOOP;
END $$;
-- who and when are the caller and the moment. An account is ended, never changed; a release is hidden, never changed; answers that became a check-in are finished
GRANT SELECT, INSERT (patient_id, contact), UPDATE (ended_at, ended_by) ON portal_accounts TO ehr_app;
GRANT SELECT, INSERT (patient_id, shown, answers, saved_at, pen), UPDATE (shown, answers, saved_at, sent_at, pen, used_at, checkin_id) ON portal_forms TO ehr_app;
GRANT SELECT, INSERT (study_id, image_revision, words), UPDATE (hidden_by, hidden_at) ON portal_releases TO ehr_app;
CREATE FUNCTION portal_form_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF chart_moving(to_jsonb(OLD), to_jsonb(NEW)) THEN RETURN NEW; END IF;
  IF OLD.used_at IS NOT NULL THEN RAISE EXCEPTION 'these answers belong to a check-in now' USING ERRCODE = 'check_violation'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER portal_form_rules BEFORE UPDATE ON portal_forms FOR EACH ROW EXECUTE FUNCTION portal_form_rules();

-- 4. Signing in. Nobody reads these tables but the functions below (row level security without a policy, and no grant).
CREATE TABLE portal_codes (                                -- one row per "send me a code", also when nobody is found: the page is told the same
  token_hash bytea PRIMARY KEY,
  code_hash  bytea NOT NULL,
  account_id uuid REFERENCES portal_accounts,             -- NULL: nobody we know, and no code is right
  made_at    timestamptz NOT NULL DEFAULT clock_timestamp(),
  who        text NOT NULL,                               -- a hash of the address it was asked from
  wrong      int NOT NULL DEFAULT 0,
  used_at    timestamptz
);
CREATE INDEX portal_codes_account ON portal_codes (account_id, made_at);
CREATE TABLE portal_sessions (
  key_hash   bytea PRIMARY KEY,                            -- of the key in the patient's cookie
  account_id uuid NOT NULL REFERENCES portal_accounts,
  started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  seen_at    timestamptz NOT NULL DEFAULT clock_timestamp(),
  ended_at   timestamptz
);
CREATE INDEX portal_sessions_account ON portal_sessions (account_id) WHERE ended_at IS NULL;
CREATE TABLE portal_tries (who text NOT NULL, tried_at timestamptz NOT NULL DEFAULT clock_timestamp());      -- a hash of the address
CREATE INDEX portal_tries_who ON portal_tries (who, tried_at);
ALTER TABLE portal_codes ENABLE ROW LEVEL SECURITY;
ALTER TABLE portal_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE portal_tries ENABLE ROW LEVEL SECURITY;

-- Does this account still open anything? Asked at every step and every request, never remembered.
CREATE FUNCTION portal_alive(p_account uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM portal_accounts a JOIN patients p ON (p.patient_id, p.clinic_id) = (a.patient_id, a.clinic_id) JOIN clinics c ON c.clinic_id = a.clinic_id
    WHERE a.account_id = p_account AND a.ended_at IS NULL AND c.portal AND p.joined_into IS NULL AND a.contact IN (portal_contact(p.phone), portal_contact(p.email)) AND a.dob = p.dob AND a.charts = chart_mark(p.patient_id)
      AND p.dob <= (now() AT TIME ZONE c.time_zone)::date - interval '18 years'
      AND NOT EXISTS (SELECT 1 FROM portal_accounts n WHERE n.patient_id = a.patient_id AND n.ended_at IS NULL AND n.invited_at > a.invited_at))
$$;

-- Once over, always over: a number that is changed and changed back, or the switch off and on again, revives nobody.
CREATE FUNCTION portal_changed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  UPDATE portal_accounts SET ended_at = clock_timestamp(), ended_by = current_app_user() WHERE patient_id = NEW.patient_id AND ended_at IS NULL
    AND (dob <> NEW.dob OR contact IS DISTINCT FROM portal_contact(NEW.phone) AND contact IS DISTINCT FROM portal_contact(NEW.email));
  RETURN NULL;
END $$;
CREATE TRIGGER portal_changed AFTER UPDATE OF phone, email, dob ON patients FOR EACH ROW EXECUTE FUNCTION portal_changed();
CREATE FUNCTION portal_all_out() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  UPDATE portal_sessions s SET ended_at = clock_timestamp() FROM portal_accounts a WHERE a.account_id = s.account_id AND a.clinic_id = NEW.clinic_id AND s.ended_at IS NULL;
  UPDATE portal_codes k SET used_at = clock_timestamp() FROM portal_accounts a WHERE a.account_id = k.account_id AND a.clinic_id = NEW.clinic_id AND k.used_at IS NULL;
  RETURN NULL;
END $$;
CREATE TRIGGER portal_all_out AFTER UPDATE OF portal ON clinics FOR EACH ROW WHEN (OLD.portal AND NOT NEW.portal) EXECUTE FUNCTION portal_all_out();

-- "Send me a code". state: 'ok' (always, whoever it is) or 'wait' (too much from this address). send_to is for the server alone and NULL when there is nobody to send it to.
-- Two people with one number and one birthday (twins with a shared phone) get no code: the page could not know which one it is.
CREATE FUNCTION portal_ask(p_contact text, p_dob date, p_token bytea, p_code bytea, p_who text) RETURNS TABLE (state text, send_to text, clinic text) LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE one uuid; many int;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended('portal ' || p_who, 0));
  DELETE FROM portal_tries WHERE tried_at < clock_timestamp() - interval '15 minutes';
  DELETE FROM portal_codes WHERE made_at < clock_timestamp() - interval '2 days';
  DELETE FROM portal_sessions WHERE started_at < clock_timestamp() - interval '30 days';
  IF (SELECT count(*) FROM portal_tries WHERE who = p_who) >= 30 THEN RETURN QUERY SELECT 'wait', NULL, NULL; RETURN; END IF;
  INSERT INTO portal_tries (who) VALUES (p_who);
  SELECT count(*), min(a.account_id::text)::uuid INTO many, one FROM portal_accounts a JOIN patients p USING (patient_id) WHERE a.contact = portal_contact(p_contact) AND p.dob = p_dob AND portal_alive(a.account_id);
  IF many <> 1 THEN one := NULL; END IF;
  IF one IS NOT NULL THEN
    PERFORM pg_advisory_xact_lock(hashtextextended('portal ' || one, 0));
    -- first a limit for the address, so that somebody who knows number and birthday cannot use up the patient's own codes; then one for all together
    IF (SELECT count(*) FILTER (WHERE who = p_who AND made_at > clock_timestamp() - interval '1 hour') >= 5 OR count(*) FILTER (WHERE who = p_who) >= 10 OR count(*) FILTER (WHERE made_at > clock_timestamp() - interval '1 hour') >= 15 OR count(*) >= 30
          FROM portal_codes WHERE account_id = one AND made_at > clock_timestamp() - interval '1 day') THEN one := NULL; END IF;
  END IF;
  -- the newest three are good, each for its own page with its own five tries: a stranger's request must not spoil the code the patient is typing right now
  UPDATE portal_codes SET used_at = clock_timestamp() WHERE account_id = one AND used_at IS NULL AND token_hash NOT IN (SELECT token_hash FROM portal_codes WHERE account_id = one ORDER BY made_at DESC LIMIT 2);
  INSERT INTO portal_codes (token_hash, code_hash, account_id, who) VALUES (p_token, p_code, one, p_who);
  RETURN QUERY SELECT 'ok', a.contact, c.name FROM (SELECT one AS id) x LEFT JOIN portal_accounts a ON a.account_id = x.id LEFT JOIN clinics c ON c.clinic_id = a.clinic_id;
END $$;

-- The code. 'ok' (the key is good from now on), 'wrong', 'over' (ask for a new one), 'wait'. The same words for a number nobody knows.
CREATE FUNCTION portal_enter(p_token bytea, p_code bytea, p_key bytea, p_who text) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE c portal_codes; a portal_accounts;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended('portal ' || p_who, 0));
  IF (SELECT count(*) FROM portal_tries WHERE who = p_who AND tried_at > clock_timestamp() - interval '15 minutes') >= 30 THEN RETURN 'wait'; END IF;
  SELECT * INTO c FROM portal_codes WHERE token_hash = p_token FOR UPDATE;
  IF c.token_hash IS NULL OR c.used_at IS NOT NULL OR c.wrong >= 5 OR c.made_at < clock_timestamp() - interval '10 minutes' THEN RETURN 'over'; END IF;
  IF c.account_id IS NULL OR c.code_hash <> p_code OR NOT portal_alive(c.account_id) THEN
    UPDATE portal_codes SET wrong = wrong + 1 WHERE token_hash = p_token;
    INSERT INTO portal_tries (who) VALUES (p_who);
    RETURN CASE WHEN c.wrong >= 4 THEN 'over' ELSE 'wrong' END;
  END IF;
  UPDATE portal_codes SET used_at = clock_timestamp() WHERE account_id = c.account_id AND used_at IS NULL;
  UPDATE portal_accounts SET first_in = coalesce(first_in, clock_timestamp()), last_in = clock_timestamp() WHERE account_id = c.account_id RETURNING * INTO a;
  INSERT INTO portal_sessions (key_hash, account_id) VALUES (p_key, c.account_id);
  INSERT INTO audit_logs (clinic_id, user_id, action, table_name, record_id, detail) VALUES (a.clinic_id, NULL, 'AUTH', 'portal_accounts', a.account_id::text, '{"event": "patient signed in"}');
  RETURN 'ok';
END $$;

-- Whose key is this? Nothing for a key that is over: 20 minutes without a word, 8 hours in all, signed out, or an account that is not alive any more.
CREATE FUNCTION portal_session(p_key bytea) RETURNS TABLE (account_id uuid, clinic_id uuid, patient_id uuid) LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
#variable_conflict use_column
DECLARE s portal_sessions;
BEGIN
  SELECT * INTO s FROM portal_sessions WHERE key_hash = p_key AND ended_at IS NULL AND seen_at > clock_timestamp() - interval '20 minutes' AND started_at > clock_timestamp() - interval '8 hours';
  IF s.key_hash IS NULL OR NOT portal_alive(s.account_id) THEN RETURN; END IF;
  UPDATE portal_sessions SET seen_at = clock_timestamp() WHERE key_hash = p_key AND seen_at < clock_timestamp() - interval '30 seconds';
  RETURN QUERY SELECT a.account_id, a.clinic_id, a.patient_id FROM portal_accounts a WHERE a.account_id = s.account_id;
END $$;
CREATE FUNCTION portal_leave(p_key bytea) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  UPDATE portal_sessions SET ended_at = clock_timestamp() WHERE key_hash = p_key AND ended_at IS NULL $$;
-- How many codes were asked for within a day: the front desk is told when somebody else may be trying.
CREATE FUNCTION portal_asked(p_account uuid) RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT count(*) FROM portal_codes k JOIN portal_accounts a USING (account_id) WHERE k.account_id = p_account AND a.clinic_id = current_clinic() AND k.made_at > clock_timestamp() - interval '1 day' $$;
REVOKE ALL ON FUNCTION portal_changed(), portal_all_out(), portal_asked(uuid), chart_since(uuid), chart_mark(uuid), portal_alive(uuid), portal_ask(text, date, bytea, bytea, text), portal_enter(bytea, bytea, bytea, text), portal_session(bytea), portal_leave(bytea) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION portal_asked(uuid), chart_since(uuid), chart_mark(uuid), portal_alive(uuid), portal_ask(text, date, bytea, bytea, text), portal_enter(bytea, bytea, bytea, text), portal_session(bytea), portal_leave(bytea) TO ehr_app;

-- 5. The role everything on the patient's page is read with. Nobody signs in as it; the API steps into it for the length of one transaction (SET LOCAL ROLE) and has none of its narrow view otherwise (INHERIT FALSE).
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'ehr_portal') THEN CREATE ROLE ehr_portal NOLOGIN NOBYPASSRLS; END IF;
EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;
END $$;
GRANT ehr_portal TO ehr_app WITH INHERIT FALSE, SET TRUE;
GRANT USAGE ON SCHEMA public TO ehr_portal;
GRANT SELECT (patient_id, clinic_id, first_name, joined_into) ON patients TO ehr_portal;
GRANT SELECT (clinic_id, name, phone, address_line, city, state, zip, time_zone) ON clinics TO ehr_portal;
GRANT SELECT (user_id, clinic_id, full_name) ON users TO ehr_portal;
GRANT SELECT (appointment_id, clinic_id, patient_id, provider_id, starts_at, status) ON appointments TO ehr_portal;
GRANT SELECT (encounter_id, clinic_id, patient_id, provider_id, date_of_service, status, signed_at) ON encounters TO ehr_portal;
GRANT SELECT (summary_id, clinic_id, patient_id, encounter_id, kind, content, made_at) ON visit_summaries TO ehr_portal;
GRANT SELECT (study_id, clinic_id, patient_id, encounter_id, kind, eye, study_at, study_local, created_at, interpretation, reviewed_by, reviewed_at, image_revision) ON imaging_studies TO ehr_portal;
GRANT SELECT (instance_id, clinic_id, study_id, laterality, format, content_type, object_key, preview_key, status, identity_check, created_at) ON imaging_instances TO ehr_portal;
GRANT SELECT (release_id, clinic_id, study_id, words, released_at, hidden_at) ON portal_releases TO ehr_portal;
GRANT EXECUTE ON FUNCTION chart_mark(uuid), chart_since(uuid) TO ehr_portal;
GRANT SELECT (form_id, clinic_id, patient_id, charts, saved_at, sent_at, used_at, begun_at) ON portal_forms TO ehr_portal;
GRANT INSERT ON audit_logs TO ehr_portal;

CREATE FUNCTION portal_patient() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('app.portal_patient', true), '')::uuid $$;
-- Is this study the patient's, and released as it stands now? A new picture, a new reading, a visit that is not signed or charts that were joined since: it is not, until a physician releases it again.
CREATE FUNCTION portal_released(p_study uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM portal_releases r JOIN imaging_studies s USING (study_id, clinic_id) LEFT JOIN encounters e ON e.encounter_id = s.encounter_id
    WHERE r.study_id = p_study AND r.hidden_at IS NULL AND s.clinic_id = current_clinic() AND s.patient_id = portal_patient() AND r.charts = chart_mark(s.patient_id) AND s.kind <> 'outside_report'
      AND r.image_revision = s.image_revision AND s.read_revision = s.image_revision AND s.read_outdated_at IS NULL AND s.interpretation IS NOT NULL AND (e.encounter_id IS NULL OR e.status IN ('signed', 'billed')))
$$;
REVOKE ALL ON FUNCTION portal_released(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION portal_released(uuid) TO ehr_portal;
-- restrictive: on top of the clinic's own rule, for this role alone
CREATE POLICY portal ON patients AS RESTRICTIVE TO ehr_portal USING (clinic_id = current_clinic() AND patient_id = portal_patient() AND joined_into IS NULL);
CREATE POLICY portal ON appointments AS RESTRICTIVE TO ehr_portal USING (clinic_id = current_clinic() AND patient_id = portal_patient());
CREATE POLICY portal ON encounters AS RESTRICTIVE TO ehr_portal USING (clinic_id = current_clinic() AND patient_id = portal_patient());
CREATE POLICY portal ON visit_summaries AS RESTRICTIVE TO ehr_portal USING (clinic_id = current_clinic() AND patient_id = portal_patient() AND kind = 'printed' AND made_at > chart_since(patient_id));
CREATE POLICY portal ON portal_forms AS RESTRICTIVE TO ehr_portal USING (clinic_id = current_clinic() AND patient_id = portal_patient() AND charts = chart_mark(patient_id));
CREATE POLICY portal ON imaging_studies AS RESTRICTIVE TO ehr_portal USING (clinic_id = current_clinic() AND portal_released(study_id));
CREATE POLICY portal ON imaging_instances AS RESTRICTIVE TO ehr_portal USING (clinic_id = current_clinic() AND status = 'stored' AND identity_check <> 'mismatch_confirmed' AND portal_released(study_id));
CREATE POLICY portal ON portal_releases AS RESTRICTIVE TO ehr_portal USING (clinic_id = current_clinic() AND portal_released(study_id));
