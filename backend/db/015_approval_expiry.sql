-- Approval requests nobody answers expire (Nov 3: "there's a difference between you don't answer, it
-- kind of expires, and declined"). See routes/approvals.expire_stale and APPROVAL_EXPIRE_HOURS.
ALTER TABLE action_requests DROP CONSTRAINT IF EXISTS action_requests_status_check;
ALTER TABLE action_requests ADD CONSTRAINT action_requests_status_check
    CHECK (status IN ('pending', 'approved', 'declined', 'completed', 'cancelled', 'expired'));
