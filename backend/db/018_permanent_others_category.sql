-- Replace the displayed Uncategorized label with Others.
-- Preserve the internal key to maintain existing ticket associations.

UPDATE ticket_categories
SET
    label = 'Others',
    description = 'For requests that do not fit any other support category.',
    is_active = true,
    visible_plans = ARRAY['basic', 'pro', 'premium', 'student']::text[],
    updated_at = now()
WHERE key = 'uncategorized';