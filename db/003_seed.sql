-- Reference data the app needs in every environment (not demo people or demo tickets).
-- Safe to run more than once: existing rows are left alone.

-- Internal roles.
INSERT INTO internal_roles (name, description) VALUES
    ('agent', 'Handles assigned customer support tickets'),
    ('manager', 'Manages agents, assignments and escalated tickets'),
    ('admin', 'Manages roles and operational settings'),
    ('superadmin', 'Has complete access to the internal dashboard')
ON CONFLICT (name) DO NOTHING;

-- Default permission matrix (mirrors the frontend). A role is seeded only while it has no
-- rows, so a Super Admin's later edits are never overwritten by re-running this file.
INSERT INTO role_permissions (role_id, permission)
SELECT r.id, p.permission
FROM internal_roles r
JOIN (VALUES
    ('agent', 'viewTickets'), ('agent', 'takeOwnership'), ('agent', 'reply'), ('agent', 'resolve'),
    ('agent', 'viewCustomers'),
    ('manager', 'viewTickets'), ('manager', 'takeOwnership'), ('manager', 'assign'), ('manager', 'reply'),
    ('manager', 'resolve'), ('manager', 'managerOverview'), ('manager', 'viewHome'), ('manager', 'viewCustomers'),
    ('manager', 'changePlans'), ('manager', 'mergeAccounts'),
    ('admin', 'viewTickets'), ('admin', 'managerOverview'), ('admin', 'manageRoles'), ('admin', 'viewHome'),
    ('admin', 'viewCustomers'), ('admin', 'changePlans'), ('admin', 'mergeAccounts'),
    ('superadmin', 'viewTickets'), ('superadmin', 'takeOwnership'), ('superadmin', 'assign'),
    ('superadmin', 'reply'), ('superadmin', 'resolve'), ('superadmin', 'managerOverview'),
    ('superadmin', 'manageRoles'), ('superadmin', 'managePermissions'), ('superadmin', 'viewPrivateEndorsements'),
    ('superadmin', 'viewHome'), ('superadmin', 'viewCustomers'), ('superadmin', 'changePlans'),
    ('superadmin', 'mergeAccounts')
) AS p(role_name, permission) ON p.role_name = r.name
WHERE NOT EXISTS (SELECT 1 FROM role_permissions rp WHERE rp.role_id = r.id);

-- The old generic categories are switched off, not deleted, because tickets may point at them.
UPDATE ticket_categories SET is_active = FALSE, updated_at = now()
WHERE slug IN ('account-profile', 'endorsement-verification', 'reports-share-links',
               'subscription-billing', 'technical-issue', 'other');

-- Ticket categories from the frontend. The two Basic ones are PLACEHOLDERS until the sponsor
-- (Reda) confirms what Basic customers may raise.
INSERT INTO ticket_categories (name, slug, description, sort_order, minimum_plan_tier, maximum_plan_tier, issue_types, is_placeholder) VALUES
    ('Endorsement / Trust Score', 'endorsement-trust-score', 'Endorsement requests, removed endorsements and Trust Score questions', 10, 'pro', NULL,
        ARRAY['Change', 'Update', 'Technical issue'], FALSE),
    ('Billing', 'billing', 'Charges, refunds, invoices and plan changes', 20, 'pro', NULL,
        ARRAY['Change', 'Update', 'Technical issue'], FALSE),
    ('Profile / Network', 'profile-network', 'Profile details, login email and your network', 30, 'pro', NULL,
        ARRAY['Change', 'Update', 'Technical issue'], FALSE),
    ('Platform availability', 'platform-availability', 'Placeholder for Basic plans until the sponsor confirms', 40, 'basic', 'basic',
        ARRAY[]::text[], TRUE),
    ('Basic technical issue', 'basic-technical-issue', 'Placeholder for Basic plans until the sponsor confirms', 50, 'basic', 'basic',
        ARRAY[]::text[], TRUE)
ON CONFLICT (slug) DO NOTHING;

-- The first new ticket is OPS-1046. Never moves the counter backwards.
DO $$
DECLARE
    seq text := pg_get_serial_sequence('tickets', 'id');
    current_max bigint;
    seq_last bigint;
BEGIN
    SELECT COALESCE(MAX(id), 0) INTO current_max FROM tickets;
    EXECUTE format('SELECT last_value FROM %s', seq) INTO seq_last;
    PERFORM setval(seq, GREATEST(1045, current_max, seq_last));
END $$;
