-- Username/password login. Renames the login column in place; no rows are removed.
-- Accounts created by the earlier email flow keep their password and use the
-- former email address as their username.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = 'custom_credentials'
          AND column_name = 'email_normalized'
    ) THEN
        ALTER TABLE custom_credentials
            RENAME COLUMN email_normalized TO username_normalized;
    END IF;
END $$;
