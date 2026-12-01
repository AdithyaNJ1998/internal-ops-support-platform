-- Voushify user ids are integers on the live API. This column stays text:
--   * 1001 (the live id) and u_1001 (older mock / demo rows) can share one column
--   * casting the column to bigint would fail on any u_ row, so we do not do that
-- If the column was changed to another type, convert it back to text without dropping rows.
-- Already-text columns are left untouched.

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'tickets'
          AND column_name = 'customer_user_id' AND data_type <> 'text'
    ) THEN
        ALTER TABLE tickets
            ALTER COLUMN customer_user_id TYPE text USING customer_user_id::text;
    END IF;
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'plan_change_requests'
          AND column_name = 'customer_user_id' AND data_type <> 'text'
    ) THEN
        ALTER TABLE plan_change_requests
            ALTER COLUMN customer_user_id TYPE text USING customer_user_id::text;
    END IF;
END $$;
