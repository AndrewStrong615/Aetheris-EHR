-- Messages between a patient and the clinic on the patient's own page, and what the patient owes, to read there (app/portal_messages.py).

-- 1. One row = one message, never changed. sent_by NULL = the patient wrote it. Whether the patient may still see it: `charts` (082): written before a join or a separation it may be another person's.
CREATE TABLE portal_messages (
  message_id    uuid PRIMARY KEY,                          -- made by the page: sent again after a lost answer it is the same message
  clinic_id     uuid NOT NULL DEFAULT current_clinic(),
  patient_id    uuid NOT NULL,
  charts        text NOT NULL DEFAULT '',
  about         text NOT NULL DEFAULT '' CHECK (about IN ('', 'bill')),      -- bill: the billing sees it as well
  words         text NOT NULL CHECK (imaging_text_ok(words, 1, 1000)),
  eye           boolean,                                   -- of the patient: asked whether something is new or worse with the eye, this was the answer
  sent_by       uuid REFERENCES users DEFAULT current_app_user(),
  sent_at       timestamptz NOT NULL DEFAULT clock_timestamp(),
  call_id       uuid,                                      -- of the patient: on the doctors' call list with these words. Of the clinic: this is what a doctor answered to that call
  -- a message of the patient waits for somebody until it is settled
  settled       text CHECK (settled IN ('answered', 'nothing', 'told', 'doctors')),
  settled_at    timestamptz,
  settled_by    uuid REFERENCES users,
  settled_with  uuid REFERENCES portal_messages,           -- the answer: taken back, exactly this waits again
  -- a message of the clinic has reached the patient once it was read on the page, or said on the phone
  read_at       timestamptz,
  told_at       timestamptz,
  told_by       uuid REFERENCES users,
  taken_back_at timestamptz,
  taken_back_by uuid REFERENCES users,
  CHECK ((settled IS NULL) = (settled_at IS NULL)),
  CHECK (sent_by IS NULL OR settled IS NULL),
  CHECK (sent_by IS NOT NULL OR num_nonnulls(read_at, told_at, taken_back_at) = 0),
  FOREIGN KEY (patient_id, clinic_id) REFERENCES patients (patient_id, clinic_id),
  FOREIGN KEY (call_id, clinic_id) REFERENCES patient_calls (call_id, clinic_id)
);
CREATE INDEX portal_messages_patient ON portal_messages (patient_id, sent_at);
CREATE INDEX portal_messages_open ON portal_messages (clinic_id) WHERE sent_by IS NULL AND settled IS NULL OR sent_by IS NOT NULL AND read_at IS NULL AND told_at IS NULL AND taken_back_at IS NULL;
CREATE TRIGGER "00_chart_joined" BEFORE INSERT OR UPDATE ON portal_messages FOR EACH ROW EXECUTE FUNCTION chart_joined();      -- migration 048
CREATE TRIGGER stamp BEFORE INSERT ON portal_messages FOR EACH ROW EXECUTE FUNCTION portal_stamp();
CREATE TRIGGER audit AFTER INSERT OR UPDATE OR DELETE ON portal_messages FOR EACH ROW EXECUTE FUNCTION audit_write('message_id');
ALTER TABLE portal_messages ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON portal_messages USING (clinic_id = current_clinic()) WITH CHECK (clinic_id = current_clinic());
-- who and when are the caller and the moment; the words of a message that was sent are never changed
GRANT SELECT, INSERT (message_id, patient_id, about, words, call_id), UPDATE (eye, call_id, settled, settled_at, settled_by, settled_with, read_at, told_at, told_by, taken_back_at, taken_back_by) ON portal_messages TO ehr_app;

-- A call that began as a message. Kept on the call: a message can go to the doctors twice ("it is worse now"), and both calls were written by the patient.
ALTER TABLE patient_calls ADD COLUMN on_portal boolean NOT NULL DEFAULT false;

-- 2. What the patient sees of them (082: a grant for the columns and a rule for the rows)
GRANT SELECT (message_id, clinic_id, patient_id, charts, about, words, eye, sent_by, sent_at, call_id, read_at, taken_back_at) ON portal_messages TO ehr_portal;
CREATE POLICY portal ON portal_messages AS RESTRICTIVE TO ehr_portal USING (clinic_id = current_clinic() AND patient_id = portal_patient() AND charts = chart_mark(patient_id) AND taken_back_at IS NULL);

-- 3. What the patient owes is worked out by the very statement the paper is printed from (app/statements.py), so the page at home and the paper cannot disagree. It needs the claims, and those the role of the
-- patient's page must never read (codes, diagnoses, letters of insurers). So it runs as the API does, and this rule keeps it to one chart: while a patient is named, no other patient is there, whatever is asked.
CREATE POLICY portal_bill ON patients AS RESTRICTIVE TO ehr_app USING (clinic_id = current_clinic() AND ((SELECT portal_patient()) IS NULL OR patient_id = (SELECT portal_patient())));
