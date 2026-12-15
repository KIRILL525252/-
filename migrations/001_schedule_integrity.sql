-- PostgreSQL migration for databases created before model constraints were added.
-- Back up the database first. Run once against the project database.
BEGIN;
DO $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_position_title_length') THEN
  ALTER TABLE positions ADD CONSTRAINT ck_position_title_length CHECK (length(trim(title)) BETWEEN 1 AND 100) NOT VALID;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_position_description_length') THEN
  ALTER TABLE positions ADD CONSTRAINT ck_position_description_length CHECK (length(description)<=500) NOT VALID;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_employee_name_length') THEN
  ALTER TABLE employees ADD CONSTRAINT ck_employee_name_length CHECK (length(trim(full_name)) BETWEEN 1 AND 150) NOT VALID;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_employee_email_length') THEN
  ALTER TABLE employees ADD CONSTRAINT ck_employee_email_length CHECK (email IS NULL OR length(email)<=254) NOT VALID;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_shift_positive_interval') THEN
  ALTER TABLE shifts ADD CONSTRAINT ck_shift_positive_interval CHECK (end_at>start_at) NOT VALID;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_shift_status') THEN
  ALTER TABLE shifts ADD CONSTRAINT ck_shift_status CHECK (status IN ('open','assigned')) NOT VALID;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_shift_assignment_state') THEN
  ALTER TABLE shifts ADD CONSTRAINT ck_shift_assignment_state CHECK (
   (status='open' AND employee_id IS NULL) OR (status='assigned' AND employee_id IS NOT NULL)
  ) NOT VALID;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_absence_date_range') THEN
  ALTER TABLE absences ADD CONSTRAINT ck_absence_date_range CHECK (end_date>=start_date) NOT VALID;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_absence_type') THEN
  ALTER TABLE absences ADD CONSTRAINT ck_absence_type CHECK (absence_type IN ('vacation','sick_leave','other')) NOT VALID;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_day_off_note_length') THEN
  ALTER TABLE days_off ADD CONSTRAINT ck_day_off_note_length CHECK (length(note)<=250) NOT VALID;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_work_limit_range') THEN
  ALTER TABLE work_limits ADD CONSTRAINT ck_work_limit_range CHECK (max_hours>0 AND max_hours<=168) NOT VALID;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_work_limit_period') THEN
  ALTER TABLE work_limits ADD CONSTRAINT ck_work_limit_period CHECK (period_type='week') NOT VALID;
 END IF;
END $$;
ALTER TABLE positions VALIDATE CONSTRAINT ck_position_title_length;
ALTER TABLE positions VALIDATE CONSTRAINT ck_position_description_length;
ALTER TABLE employees VALIDATE CONSTRAINT ck_employee_name_length;
ALTER TABLE employees VALIDATE CONSTRAINT ck_employee_email_length;
ALTER TABLE shifts VALIDATE CONSTRAINT ck_shift_positive_interval;
ALTER TABLE shifts VALIDATE CONSTRAINT ck_shift_status;
ALTER TABLE shifts VALIDATE CONSTRAINT ck_shift_assignment_state;
ALTER TABLE absences VALIDATE CONSTRAINT ck_absence_date_range;
ALTER TABLE absences VALIDATE CONSTRAINT ck_absence_type;
ALTER TABLE days_off VALIDATE CONSTRAINT ck_day_off_note_length;
ALTER TABLE work_limits VALIDATE CONSTRAINT ck_work_limit_range;
ALTER TABLE work_limits VALIDATE CONSTRAINT ck_work_limit_period;
COMMIT;
