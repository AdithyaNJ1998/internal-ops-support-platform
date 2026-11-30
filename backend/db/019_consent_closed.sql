-- Resolving a ticket closes consent requests that are still waiting.
-- 'closed' is distinct from 'expired' (the customer never answered) and 'declined'.
ALTER TABLE consent_requests DROP CONSTRAINT IF EXISTS consent_requests_status_check;
ALTER TABLE consent_requests ADD CONSTRAINT consent_requests_status_check
    CHECK (status IN ('pending', 'granted', 'declined', 'expired', 'closed'));
