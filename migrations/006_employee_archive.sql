-- Migration 006: employee archive timestamp
ALTER TABLE employees
    ADD COLUMN IF NOT EXISTS archived_at TIMESTAMP NULL;

CREATE INDEX IF NOT EXISTS ix_employees_archived_at
    ON employees (archived_at);
