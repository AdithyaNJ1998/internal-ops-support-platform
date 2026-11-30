-- Grant Managers permission to manage ticket categories.
-- Apply once so future permission changes made by Super Admin are preserved.

CREATE TABLE IF NOT EXISTS manager_category_permission_seeded (
    id int PRIMARY KEY CHECK (id = 1)
);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM manager_category_permission_seeded
    ) THEN
        INSERT INTO role_permissions (role, permission)
        VALUES ('manager', 'manageCategories')
        ON CONFLICT DO NOTHING;

        INSERT INTO manager_category_permission_seeded VALUES (1);
    END IF;
END $$;