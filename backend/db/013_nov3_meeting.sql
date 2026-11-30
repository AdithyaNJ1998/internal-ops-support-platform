-- Nov 3 meeting changes. Safe to re-run: never overwrites edits made on the Staff page.

-- 1. Roles live in a table so admins can create new ones (predefined custom roles, not per-person
--    checkboxes). rank: you can only manage roles strictly below your own. handles_tickets: the role is
--    auto-assigned tickets (this replaces the old "Take ownership" permission, now that every ticket is
--    assigned automatically).
CREATE TABLE IF NOT EXISTS roles (
    key             text PRIMARY KEY CHECK (key ~ '^[a-z][a-z0-9_]{1,39}$'),
    label           text NOT NULL,
    description     text NOT NULL DEFAULT '',
    rank            integer NOT NULL CHECK (rank BETWEEN 1 AND 100),
    handles_tickets boolean NOT NULL DEFAULT false,
    is_builtin      boolean NOT NULL DEFAULT false,
    updated_by      bigint,                   -- staff id; no FK so staff resets never wipe this table
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS roles_label_lower_uq ON roles (lower(label));

INSERT INTO roles (key, label, description, rank, handles_tickets, is_builtin) VALUES
    ('agent', 'Agent', 'Works the tickets assigned to them.', 10, true, true),
    ('manager', 'Manager', 'Runs the team: assigns, reopens, approves sensitive actions.', 20, true, true),
    ('admin', 'Admin', 'Company figures, staff and roles, categories.', 30, false, true),
    ('superadmin', 'Super Admin', 'Everything.', 40, true, true)
ON CONFLICT (key) DO NOTHING;

-- Roles were limited by CHECKs; the roles table is the list now.
ALTER TABLE staff DROP CONSTRAINT IF EXISTS staff_role_check;
ALTER TABLE role_permissions DROP CONSTRAINT IF EXISTS role_permissions_role_check;
-- Permissions are defined in code (permissions.PERMISSIONS), so a new action needs no migration.
ALTER TABLE role_permissions DROP CONSTRAINT IF EXISTS role_permissions_permission_check;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'staff_role_fk') THEN
        ALTER TABLE staff ADD CONSTRAINT staff_role_fk FOREIGN KEY (role) REFERENCES roles(key) ON UPDATE CASCADE;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'role_permissions_role_fk') THEN
        ALTER TABLE role_permissions ADD CONSTRAINT role_permissions_role_fk
            FOREIGN KEY (role) REFERENCES roles(key) ON UPDATE CASCADE ON DELETE CASCADE;
    END IF;
END $$;

-- 2. New ticket statuses for the approval flow (sensitive fix tools):
--    request_sent (asked a manager), accepted / declined (the manager's answer), completed (the approved
--    change was carried out). They are all "not resolved", so the ticket stays in the queue.
ALTER TABLE tickets DROP CONSTRAINT IF EXISTS tickets_status_check;
ALTER TABLE tickets ADD CONSTRAINT tickets_status_check CHECK (status IN (
    'open', 'in_progress', 'waiting_on_user', 'request_sent', 'accepted', 'declined', 'completed', 'resolved'));

-- 3. Approval requests: an agent asks to suspend an account, refund or change a plan; a manager
--    approves or declines; the agent then carries it out. One open request per ticket at a time.
CREATE TABLE IF NOT EXISTS action_requests (
    id             bigserial PRIMARY KEY,
    ticket_id      bigint NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    tool           text NOT NULL,                 -- fix tool key (routes/ticket_fix_tools.py)
    tool_label     text NOT NULL,
    input          jsonb NOT NULL DEFAULT '{}',   -- the tool's form values
    reason         text NOT NULL,
    requested_by   bigint NOT NULL REFERENCES staff(id),
    status         text NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending', 'approved', 'declined', 'completed', 'cancelled')),
    decided_by     bigint REFERENCES staff(id),
    decision_note  text,
    decided_at     timestamptz,
    completed_by   bigint REFERENCES staff(id),
    result         text,
    completed_at   timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS action_requests_status_idx ON action_requests (status, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS action_requests_one_open
    ON action_requests (ticket_id) WHERE status IN ('pending', 'approved');

-- 4. Reported voushes become tickets automatically (not a separate tab). source tells where a ticket
--    came from; customers never see the auto-generated ones.
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'customer';
CREATE TABLE IF NOT EXISTS reported_voush_tickets (
    voush_id   text PRIMARY KEY,                  -- the Voushify voush id
    ticket_id  bigint NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- 5. Permission changes from the meeting, applied once (later edits on the Staff page win):
--    - "Take ownership" is gone (every ticket is auto-assigned).
--    - Reopening a ticket is a manager action, not an agent one.
--    - The company report on Home (users, revenue) is for Admin and Super Admin only.
--    - Staff and roles: Admin and Super Admin (managers may get it back later on the Staff page).
--    - Agents and managers can use the fix tools; billing, refunds, plan changes and suspending need a
--      manager's approval (approveActions) unless you have it yourself.
DELETE FROM role_permissions WHERE permission = 'takeOwnership';
CREATE TABLE IF NOT EXISTS nov3_seeded (id int PRIMARY KEY CHECK (id = 1));
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM nov3_seeded) THEN
        DELETE FROM role_permissions WHERE role = 'manager' AND permission = 'manageRoles';
        INSERT INTO role_permissions (role, permission) VALUES
            ('manager', 'reopenTickets'), ('manager', 'approveActions'),
            ('admin', 'viewBusinessReport'), ('admin', 'approveActions'),
            ('agent', 'useFixTools'), ('agent', 'manageBilling'), ('agent', 'suspendAccounts'), ('agent', 'moderateVoushes'),
            ('manager', 'useFixTools'), ('manager', 'manageBilling'), ('manager', 'suspendAccounts'), ('manager', 'moderateVoushes')
        ON CONFLICT DO NOTHING;

        -- Predefined custom roles (Reda, Oct 13: Finance, Senior developer). Edit or add more on the Staff page.
        INSERT INTO roles (key, label, description, rank, handles_tickets, is_builtin) VALUES
            ('finance', 'Finance', 'Billing questions, refunds and plan changes; sees the company report.', 20, false, false),
            ('senior_dev', 'Senior developer', 'Technical tickets and account fix tools.', 20, false, false)
        ON CONFLICT (key) DO NOTHING;
        INSERT INTO role_permissions (role, permission) VALUES
            ('finance', 'viewTickets'), ('finance', 'reply'), ('finance', 'manageBilling'), ('finance', 'approveActions'),
            ('finance', 'viewHome'), ('finance', 'viewBusinessReport'), ('finance', 'viewReports'), ('finance', 'exportReports'),
            ('senior_dev', 'viewTickets'), ('senior_dev', 'reply'), ('senior_dev', 'resolve'), ('senior_dev', 'useFixTools'),
            ('senior_dev', 'viewReports')
        ON CONFLICT DO NOTHING;
        INSERT INTO nov3_seeded VALUES (1);
    END IF;
END $$;
