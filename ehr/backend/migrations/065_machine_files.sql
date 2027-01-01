-- Where a pressure came from when it was read out of the tonometer's own file instead of being typed (app/machine_files.py):
-- machine_od / machine_os = one sentence per eye ("TOPCON CT-1P, 9:42 AM: 17, 19, 21, average 19"), machine_file_od / _os = the fingerprint of that file (a
-- machine may write one file per eye), so that one file is not used for two visits. The file itself is not kept: it may name its patient, and these words are all anybody needs.
ALTER TABLE clinical_findings ADD COLUMN machine_od text CHECK (length(machine_od) <= 600), ADD COLUMN machine_os text CHECK (length(machine_os) <= 600), 
  ADD COLUMN machine_file_od text, ADD COLUMN machine_file_os text;
CREATE INDEX clinical_findings_machine_od ON clinical_findings (clinic_id, machine_file_od) WHERE machine_file_od IS NOT NULL;
CREATE INDEX clinical_findings_machine_os ON clinical_findings (clinic_id, machine_file_os) WHERE machine_file_os IS NOT NULL;

-- A number that somebody changes is no longer the machine's, whoever writes it (technician, the signed note, a later route): its sentence goes with it.
-- And the file is free again: it may have been chosen for the wrong patient and belong to the next one.
CREATE FUNCTION iop_source_follows_the_number() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.iop_od IS DISTINCT FROM OLD.iop_od AND NEW.machine_od IS NOT DISTINCT FROM OLD.machine_od THEN NEW.machine_od := NULL; END IF;
  IF NEW.iop_os IS DISTINCT FROM OLD.iop_os AND NEW.machine_os IS NOT DISTINCT FROM OLD.machine_os THEN NEW.machine_os := NULL; END IF;
  IF NEW.machine_od IS NULL THEN NEW.machine_file_od := NULL; END IF;
  IF NEW.machine_os IS NULL THEN NEW.machine_file_os := NULL; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER iop_source BEFORE UPDATE ON clinical_findings FOR EACH ROW EXECUTE FUNCTION iop_source_follows_the_number();
