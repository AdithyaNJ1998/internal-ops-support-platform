-- Team performance CSV export (permission 'exportReports', Super Admin by default). The CHECK list is in 005.
INSERT INTO role_permissions (role, permission) VALUES ('superadmin', 'exportReports') ON CONFLICT DO NOTHING;
