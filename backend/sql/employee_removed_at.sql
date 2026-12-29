-- Keep history for an employee who is removed from the register after leaving.
ALTER TABLE employees
    ADD COLUMN IF NOT EXISTS removed_at TIMESTAMPTZ NULL;

COMMENT ON COLUMN employees.removed_at IS 'Set when an inactive employee with history is removed from the register. The row stays for history and reports.';
