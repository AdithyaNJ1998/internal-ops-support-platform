-- DESTRUCTIVE. Local development only. Deletes every InternalOps support table and type.
-- Run by hand:  python scripts/setup_db.py --reset
-- Never run this against a database that holds real data.
DROP TABLE IF EXISTS admin_audit_log CASCADE;
DROP TABLE IF EXISTS role_permissions CASCADE;
DROP TABLE IF EXISTS endorsements CASCADE;
DROP TABLE IF EXISTS ticket_attachments CASCADE;
DROP TABLE IF EXISTS ticket_activity CASCADE;
DROP TABLE IF EXISTS ticket_messages CASCADE;
DROP TABLE IF EXISTS tickets CASCADE;
DROP TABLE IF EXISTS ticket_categories CASCADE;
DROP TABLE IF EXISTS internal_team_members CASCADE;
DROP TABLE IF EXISTS internal_roles CASCADE;
DROP TABLE IF EXISTS users CASCADE;
DROP TYPE IF EXISTS plan_tier CASCADE;
DROP TYPE IF EXISTS subscription_status CASCADE;
