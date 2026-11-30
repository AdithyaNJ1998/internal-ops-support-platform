-- Example staff, one per role (development/demo only). Passwords are set by scripts/setup_db.py.
INSERT INTO staff (email, name, role, password_hash) VALUES
  ('ava.agent@voushify.com',      'Ava Agent',       'agent',      'unset'),
  ('ben.agent@voushify.com',      'Ben Agent',       'agent',      'unset'),
  ('mia.manager@voushify.com',    'Mia Manager',     'manager',    'unset'),
  ('alex.admin@voushify.com',     'Alex Admin',      'admin',      'unset'),
  ('sam.superadmin@voushify.com', 'Sam Superadmin',  'superadmin', 'unset')
ON CONFLICT DO NOTHING;
