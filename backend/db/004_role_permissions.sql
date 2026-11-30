-- Which permissions each role has. Super Admin edits this on the Staff page.
-- 'manageRoles' means: manage staff and role permissions for roles strictly below your own rank.
-- Seeded with the defaults the app always had; re-running never overwrites edits.
CREATE TABLE IF NOT EXISTS role_permissions (
    role        text NOT NULL CHECK (role IN ('agent', 'manager', 'admin', 'superadmin')),
    permission  text NOT NULL CHECK (permission IN ('viewTickets', 'takeOwnership', 'reply', 'resolve', 'assign',
                                                    'managerOverview', 'viewHome', 'manageRoles', 'viewPrivateVouches')),
    updated_by  bigint,                   -- staff id; no FK so staff resets never wipe this table
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (role, permission)
);

CREATE TABLE IF NOT EXISTS role_permissions_seeded (id int PRIMARY KEY CHECK (id = 1));

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM role_permissions_seeded) THEN
        INSERT INTO role_permissions (role, permission) VALUES
            ('agent', 'viewTickets'), ('agent', 'takeOwnership'), ('agent', 'reply'), ('agent', 'resolve'),
            ('manager', 'viewTickets'), ('manager', 'takeOwnership'), ('manager', 'reply'), ('manager', 'resolve'),
            ('manager', 'assign'), ('manager', 'managerOverview'), ('manager', 'viewHome'), ('manager', 'manageRoles'),
            ('admin', 'viewTickets'), ('admin', 'managerOverview'), ('admin', 'manageRoles'), ('admin', 'viewHome'),
            ('superadmin', 'viewTickets'), ('superadmin', 'takeOwnership'), ('superadmin', 'reply'),
            ('superadmin', 'resolve'), ('superadmin', 'assign'), ('superadmin', 'managerOverview'),
            ('superadmin', 'viewHome'), ('superadmin', 'manageRoles'), ('superadmin', 'viewPrivateVouches')
        ON CONFLICT DO NOTHING;
        INSERT INTO role_permissions_seeded VALUES (1);
    END IF;
END $$;

-- Guardrail: Super Admin always keeps every permission.
INSERT INTO role_permissions (role, permission)
SELECT 'superadmin', p FROM unnest(ARRAY['viewTickets', 'takeOwnership', 'reply', 'resolve', 'assign',
    'managerOverview', 'viewHome', 'manageRoles', 'viewPrivateVouches']) AS p
ON CONFLICT DO NOTHING;
