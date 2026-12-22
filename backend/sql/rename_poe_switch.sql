-- The stock list stored this type as pope switch / POPESW. Show it as PoE Switch.
-- Safe to run on every startup.

UPDATE asset_types
SET code = 'POESW',
    name = 'PoE Switch'
WHERE code = 'POPESW'
  AND NOT EXISTS (SELECT 1 FROM asset_types AS existing WHERE existing.code = 'POESW');

UPDATE assets
SET asset_type_id = keep.id
FROM asset_types AS keep, asset_types AS old
WHERE keep.code = 'POESW'
  AND old.code = 'POPESW'
  AND assets.asset_type_id = old.id;

UPDATE asset_types
SET is_active = FALSE
WHERE code = 'POPESW'
  AND EXISTS (SELECT 1 FROM asset_types AS keep WHERE keep.code = 'POESW');

UPDATE asset_types
SET name = 'PoE Switch'
WHERE code = 'POESW'
  AND lower(btrim(name)) IN ('pope switch', 'poe switch');
