-- Fix tools on the ticket page: remember which ticket a fix tool run was for. Safe to re-run.
ALTER TABLE fix_tool_runs ADD COLUMN IF NOT EXISTS ticket_id bigint REFERENCES tickets(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS fix_tool_runs_ticket_idx ON fix_tool_runs (ticket_id) WHERE ticket_id IS NOT NULL;
