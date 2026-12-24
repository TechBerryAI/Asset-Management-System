-- Allow PHOTO_OVERRIDE history entries, written when an Admin or IT Admin
-- completes a photo-required step without photographs and records a reason.
-- A database whose history table never had this constraint is left without it.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_asset_history_action'
          AND pg_get_constraintdef(oid) NOT LIKE '%PHOTO_OVERRIDE%'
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
                'PHOTO_OVERRIDE'
            )
        );
    END IF;
END
$$;
