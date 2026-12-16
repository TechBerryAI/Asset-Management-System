-- Asset health: lifecycle tracking per type, lost details, and health history.
-- Safe to run on every startup. Each step checks what already exists.
-- Keep the consumable list in step with DEFAULT_UNTRACKED_TYPES in app/seed.py.

ALTER TABLE asset_types ADD COLUMN IF NOT EXISTS track_lifecycle BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE assets ADD COLUMN IF NOT EXISTS lost_at DATE NULL;
ALTER TABLE assets ADD COLUMN IF NOT EXISTS lost_reason TEXT NULL;
ALTER TABLE assets ADD COLUMN IF NOT EXISTS health_status VARCHAR(20) NULL;

COMMENT ON COLUMN asset_types.track_lifecycle IS
    'False for consumables: age, expected life and current value are not assessed.';
COMMENT ON COLUMN assets.lost_at IS 'Date the asset was marked lost. Set only while status is LOST.';
COMMENT ON COLUMN assets.lost_reason IS 'Why the asset was marked lost. Set only while status is LOST.';
COMMENT ON COLUMN assets.health_status IS
    'Last recorded health level. Used only to detect changes for the asset history.';

CREATE TABLE IF NOT EXISTS data_patches (
    name        VARCHAR(100) PRIMARY KEY,
    applied_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- One time: consumables start with lifecycle tracking switched off.
-- An admin's later change in Manage types is kept.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM data_patches WHERE name = 'consumables_untracked_v1') THEN
        UPDATE asset_types
        SET track_lifecycle = FALSE
        WHERE code IN (
            'PWRCABLE', 'HDMITV', 'R45', 'DLINKCAT', 'NETCABLE', 'VGA',
            'ADAPTER', 'CHARGE', 'PS2PIN', 'PS3PIN', 'PSUGEN', 'PSU',
            'MSOFFPP', 'WIN10PRO', 'DOORLOCK', 'CART2PK', 'TVFITBOX', 'POPESW'
        );

        INSERT INTO data_patches (name) VALUES ('consumables_untracked_v1');
    END IF;
END
$$;

-- Lost date and reason exist only while the asset is LOST.
-- Rows marked LOST before these columns existed get a recorded placeholder first.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_assets_lost_fields') THEN
        UPDATE assets
        SET lost_at = COALESCE(lost_at, updated_at::date, CURRENT_DATE),
            lost_reason = COALESCE(NULLIF(BTRIM(lost_reason), ''), 'Not recorded')
        WHERE status = 'LOST';

        UPDATE assets
        SET lost_at = NULL, lost_reason = NULL
        WHERE status <> 'LOST' AND (lost_at IS NOT NULL OR lost_reason IS NOT NULL);

        ALTER TABLE assets ADD CONSTRAINT ck_assets_lost_fields CHECK (
            (status = 'LOST' AND lost_at IS NOT NULL AND lost_reason IS NOT NULL)
            OR (status <> 'LOST' AND lost_at IS NULL AND lost_reason IS NULL)
        );
    END IF;
END
$$;

-- Allow FOUND and HEALTH_CHANGED history entries. A database whose history table
-- never had this constraint is left without it.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_asset_history_action'
          AND pg_get_constraintdef(oid) NOT LIKE '%HEALTH_CHANGED%'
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
