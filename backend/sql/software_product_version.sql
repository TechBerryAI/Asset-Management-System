-- Store the software version of each product, such as Tally Prime 4.1.
ALTER TABLE software_products ADD COLUMN IF NOT EXISTS version VARCHAR(100) NULL;
