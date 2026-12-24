-- Allow SERVER_ROOM_ASSIGNED and SERVER_ROOM_REMOVED history entries, written when
-- an asset is placed in or taken out of the server room.
-- A database whose history table never had this constraint is left without it.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_asset_history_action'
          AND pg_get_constraintdef(oid) NOT LIKE '%SERVER_ROOM_ASSIGNED%'
    ) THEN
        ALTER TABLE asset_history DROP CONSTRAINT ck_asset_history_action;
        ALTER TABLE asset_history ADD CONSTRAINT ck_asset_history_action CHECK (
            action IN (
                'PURCHASED',
                'RECEIVED',
                'ADDED_TO_INVENTORY',
                'ASSIGNED',
                'RETURNED',
                'REASSIGNED',
                'SENT_FOR_REPAIR',
                'RECEIVED_FROM_REPAIR',
                'REPAIR_CANCELLED',
                'DUMPED',
                'LOST',
                'FOUND',
                'UPDATED',
                'HEALTH_CHANGED',
                'PHOTO_OVERRIDE',
                'SERVER_ROOM_ASSIGNED',
                'SERVER_ROOM_REMOVED'
            )
        );
    END IF;
END
$$;
