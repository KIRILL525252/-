-- PostgreSQL migration: add uniqueness for individual and global weekly limits.
-- Back up the database first. Resolve duplicate rows before applying if indexes already contain duplicates.
BEGIN;
CREATE UNIQUE INDEX IF NOT EXISTS uq_work_limit_employee_week
    ON work_limits (employee_id)
    WHERE employee_id IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_work_limit_default_week
    ON work_limits (period_type)
    WHERE employee_id IS NULL;
COMMIT;
