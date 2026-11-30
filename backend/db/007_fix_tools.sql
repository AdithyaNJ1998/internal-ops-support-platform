-- Fix tools for internal ops (Reda, 13 and 27 Oct): merge two customer accounts, reactivate or
-- suspend an account. The change itself happens in Voushify (through its ops API); we keep a log of
-- every run: who, what, why, and the result. Safe to re-run.
CREATE TABLE IF NOT EXISTS fix_tool_runs (
    id          bigserial PRIMARY KEY,
    tool        text NOT NULL,                 -- merge_accounts, set_account_status
    staff_id    bigint REFERENCES staff(id) ON DELETE SET NULL,
    staff_email text NOT NULL,
    input       jsonb NOT NULL,
    result      jsonb,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS fix_tool_runs_created_idx ON fix_tool_runs (created_at DESC);

-- Super Admin always has every permission (useFixTools included); the CHECK list is in 005.
INSERT INTO role_permissions (role, permission) VALUES ('superadmin', 'useFixTools') ON CONFLICT DO NOTHING;
