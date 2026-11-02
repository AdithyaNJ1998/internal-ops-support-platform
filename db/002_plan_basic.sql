-- Adds the Basic plan to a database whose plan_tier enum was created without it.
-- A fresh database already has it (see 001_schema.sql), so this does nothing there.
-- It lives in its own file because a new enum value cannot be used in the same transaction.
ALTER TYPE plan_tier ADD VALUE IF NOT EXISTS 'basic' BEFORE 'pro';
