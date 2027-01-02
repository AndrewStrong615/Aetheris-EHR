-- More kinds of pictures (app/dicom.py MORE): autofluorescence, angiography, photos of the front of the eye, corneal topography, ultrasound of the eye.
-- Before, such a picture had to be filed as something it is not ("Fundus photo"), or waited for good when a machine sent it.
ALTER TABLE imaging_studies DROP CONSTRAINT imaging_studies_kind_check;
ALTER TABLE imaging_studies ADD CONSTRAINT imaging_studies_kind_check
  CHECK (kind IN ('oct_macula', 'oct_nerve', 'fundus_photo', 'visual_field', 'outside_report', 'autofluorescence', 'angiography', 'front_photo', 'topography', 'ultrasound'));
ALTER TABLE imaging_studies DROP CONSTRAINT imaging_studies_modality_check;
ALTER TABLE imaging_studies ADD CONSTRAINT imaging_studies_modality_check
  CHECK (modality IN ('OP', 'OPT', 'OPV', 'OPM', 'OT', 'SC', 'XC', 'US'));
