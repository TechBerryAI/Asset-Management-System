-- Record whether a server-room asset is currently in use.
-- Existing server-room rows are marked In use only when the column is first added.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'assets'
          AND column_name = 'server_room_in_use'
    ) THEN
        ALTER TABLE assets
            ADD COLUMN server_room_in_use BOOLEAN NOT NULL DEFAULT FALSE;
        UPDATE assets
        SET server_room_in_use = TRUE
        WHERE in_server_room IS TRUE;
    END IF;
END
$$;
