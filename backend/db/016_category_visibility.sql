-- Category plan visibility and permanent fallback category.

ALTER TABLE ticket_categories
ADD COLUMN IF NOT EXISTS visible_plans text[] NOT NULL
DEFAULT ARRAY['basic', 'pro', 'premium', 'student']::text[];

-- Restrict visibility to supported customer plans.
ALTER TABLE ticket_categories
DROP CONSTRAINT IF EXISTS ticket_categories_visible_plans_check;

ALTER TABLE ticket_categories
ADD CONSTRAINT ticket_categories_visible_plans_check
CHECK (
    visible_plans <@
    ARRAY['basic', 'pro', 'premium', 'student']::text[]
);

-- Create the permanent fallback category.
INSERT INTO ticket_categories (
    key,
    label,
    description,
    group_label,
    sort_order,
    is_active,
    visible_plans
)
VALUES (
    'uncategorized',
    'Uncategorized',
    'Tickets reassigned from deleted categories.',
    'Other',
    9999,
    true,
    ARRAY['basic', 'pro', 'premium', 'student']::text[]
)
ON CONFLICT (key) DO NOTHING;