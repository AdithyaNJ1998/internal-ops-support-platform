-- Auto-assignment (Vishu, 3 Nov): new and reopened tickets go to someone automatically.
-- last_assigned_at breaks ties between people with the same number of open tickets (round robin).
ALTER TABLE staff ADD COLUMN IF NOT EXISTS last_assigned_at timestamptz;
