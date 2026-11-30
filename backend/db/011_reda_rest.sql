-- The rest of Reda's 27 Oct asks. Safe to re-run.

-- Thumbs up / down from the customer after a ticket is resolved (cleared when it is reopened).
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS rating smallint CHECK (rating IN (-1, 1));
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS rating_comment text;
ALTER TABLE tickets ADD COLUMN IF NOT EXISTS rated_at timestamptz;

-- Upgrade to Pro: the customer asks, a manager approves or declines. Only an approval changes the
-- plan in Voushify. We keep the Voushify user id and the plans, nothing else about the customer.
CREATE TABLE IF NOT EXISTS plan_change_requests (
    id               bigserial PRIMARY KEY,
    customer_user_id text NOT NULL,
    customer_email   text NOT NULL,
    customer_name    text NOT NULL DEFAULT '',
    from_plan        text,
    to_plan          text NOT NULL,
    note             text,
    status           text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'declined', 'cancelled')),
    decided_by       bigint REFERENCES staff(id) ON DELETE SET NULL,
    decision_note    text,
    decided_at       timestamptz,
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS plan_change_requests_status_idx ON plan_change_requests (status, created_at);
CREATE UNIQUE INDEX IF NOT EXISTS plan_change_requests_one_pending
    ON plan_change_requests (customer_user_id) WHERE status = 'pending';

-- New permissions (CHECK list is in 005): viewReports (everyone by default, Reda can switch it off per
-- role) and approvePlanChange (managers). Given once; later edits on the Staff page win.
CREATE TABLE IF NOT EXISTS reda_rest_seeded (id int PRIMARY KEY CHECK (id = 1));
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM reda_rest_seeded) THEN
        INSERT INTO role_permissions (role, permission) VALUES
            ('agent', 'viewReports'), ('manager', 'viewReports'), ('admin', 'viewReports'),
            ('manager', 'approvePlanChange')
        ON CONFLICT DO NOTHING;
        INSERT INTO reda_rest_seeded VALUES (1);
    END IF;
END $$;
INSERT INTO role_permissions (role, permission) VALUES ('superadmin', 'viewReports'), ('superadmin', 'approvePlanChange')
ON CONFLICT DO NOTHING;
