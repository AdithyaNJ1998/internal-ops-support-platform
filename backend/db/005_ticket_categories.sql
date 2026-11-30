-- Ticket categories (the "Topic" a customer picks). Admins edit them on the Categories page,
-- so they live in a table instead of being hard-coded. Seeded with the list Reda asked for on 27 Oct.
-- Keys are permanent (tickets store the key); labels, descriptions, groups and order can change.
-- Categories are never deleted, only hidden (is_active = false), so old tickets keep their label.
-- Safe to re-run: never overwrites edits.
CREATE TABLE IF NOT EXISTS ticket_categories (
    key          text PRIMARY KEY CHECK (key ~ '^[a-z][a-z0-9_]{1,39}$'),
    label        text NOT NULL,
    description  text NOT NULL DEFAULT '',
    group_label  text NOT NULL,
    sort_order   integer NOT NULL DEFAULT 0,
    is_active    boolean NOT NULL DEFAULT true,
    updated_by   bigint,                   -- staff id; no FK so staff resets never wipe this table
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

-- The six original keys stay (old tickets use them); they get new labels and a group.
INSERT INTO ticket_categories (key, label, description, group_label, sort_order, is_active) VALUES
    ('billing', 'Charge, refund or invoice', 'A payment you don''t recognise, a refund, or an invoice.', 'Payment and billing', 10, true),
    ('billing_plan', 'Plan or subscription', 'Changing, renewing or cancelling your plan.', 'Payment and billing', 20, true),
    ('account_login', 'Can''t log in or reset my password', 'Sign-in errors, password reset emails, locked account.', 'Technical issue', 30, true),
    ('verification', 'ID or student verification failing', 'The ID or student check does not accept your documents.', 'Technical issue', 40, true),
    ('tech_page_error', 'Page not loading or showing an error', 'A page is blank, slow, or shows an error message.', 'Technical issue', 50, true),
    ('tech_notifications', 'Emails or notifications not arriving', 'You are not getting our emails or app notifications.', 'Technical issue', 60, true),
    ('other', 'Other technical issue', 'Something else is not working.', 'Technical issue', 70, true),
    ('voush_requests', 'Voush requests', 'Problems sending, receiving or answering a voush request.', 'Voush operations', 80, true),
    ('sharing_reports', 'Sharing and reports', 'Sharing your profile, or reporting a voush.', 'Voush operations', 90, true),
    ('feedback_suggestion', 'Suggestion or feature request', 'Something you would like us to add or change.', 'Satisfaction and suggestions', 100, true),
    ('feedback_unhappy', 'Unhappy with an outcome', 'Something did not go the way you hoped, for example a discount you expected.', 'Satisfaction and suggestions', 110, true),
    ('referrals', 'Referral program', 'Placeholder until the referral program launches.', 'Referrals', 120, false)
ON CONFLICT (key) DO NOTHING;

-- Tickets used to be limited to the six original keys by a CHECK; the table is the list now.
ALTER TABLE tickets DROP CONSTRAINT IF EXISTS tickets_topic_check;

-- New permission 'manageCategories' (edit the list above). Allow it in role_permissions ...
ALTER TABLE role_permissions DROP CONSTRAINT IF EXISTS role_permissions_permission_check;
-- (005 used to re-add a CHECK with the permission list here. Since 013 permissions are defined in code,
-- permissions.PERMISSIONS, so there is no list in the database any more.)

-- ... and give it to Admin once (Super Admin always has everything). Later edits on the Staff page win.
CREATE TABLE IF NOT EXISTS ticket_categories_seeded (id int PRIMARY KEY CHECK (id = 1));
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM ticket_categories_seeded) THEN
        INSERT INTO role_permissions (role, permission) VALUES ('admin', 'manageCategories') ON CONFLICT DO NOTHING;
        INSERT INTO ticket_categories_seeded VALUES (1);
    END IF;
END $$;
INSERT INTO role_permissions (role, permission) VALUES ('superadmin', 'manageCategories') ON CONFLICT DO NOTHING;
