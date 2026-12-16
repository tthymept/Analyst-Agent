-- Run once in the Databricks SQL Editor (Phase 3 step 11c-4), after 01_create_schemas.sql.
-- The public demo's own schemas, next to the real ones: same code, separate tables.
USE CATALOG workspace;

CREATE SCHEMA IF NOT EXISTS demo_bronze COMMENT 'Demo (synthetic sheet): raw data exactly as received';
CREATE SCHEMA IF NOT EXISTS demo_silver COMMENT 'Demo (synthetic sheet): cleaned, typed, tested';
CREATE SCHEMA IF NOT EXISTS demo_gold   COMMENT 'Demo (synthetic sheet): facts and metrics for the public demo';

-- The ingest uploads the demo sheet's JSON snapshots here.
CREATE VOLUME IF NOT EXISTS demo_bronze.raw COMMENT 'Raw files: demo Google Sheet JSON snapshots';

SHOW SCHEMAS;
