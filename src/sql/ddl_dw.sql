-- Insurance Analytics Data Warehouse schema for DuckDB
-- Dimensions and fact table. Summary tables are created dynamically by dw_load.py.
-- person_id, source_id and source_claim_id are the source file's own IDs, kept for tracing.

CREATE TABLE IF NOT EXISTS dim_member (
    member_id   BIGINT PRIMARY KEY,
    person_id   VARCHAR(50),
    dob         DATE,
    gender      VARCHAR(10),
    region      VARCHAR(50),
    age_band    VARCHAR(10)
);

CREATE TABLE IF NOT EXISTS dim_provider (
    provider_id  BIGINT PRIMARY KEY,
    source_id    VARCHAR(50),
    specialty    VARCHAR(80),
    in_network   BOOLEAN,
    region       VARCHAR(50)
);

CREATE TABLE IF NOT EXISTS dim_date (
    date_key     DATE PRIMARY KEY,
    year         INTEGER,
    month_num    INTEGER,
    month_name   VARCHAR(12),
    quarter      INTEGER,
    day_of_week  VARCHAR(10)
);

CREATE TABLE IF NOT EXISTS fact_claims (
    claim_id          BIGINT PRIMARY KEY,
    source_claim_id   VARCHAR(50),
    member_id         BIGINT,
    provider_id       BIGINT,
    date_key          DATE,
    billed_amount     DECIMAL(12,2),
    allowed_amount    DECIMAL(12,2),
    paid_amount       DECIMAL(12,2),
    diagnosis_code    VARCHAR(8),
    procedure_code    VARCHAR(8),
    place_of_service  VARCHAR(20)
);

-- A warehouse file built before these columns existed gets them here.
ALTER TABLE dim_member ADD COLUMN IF NOT EXISTS person_id VARCHAR(50);
ALTER TABLE dim_provider ADD COLUMN IF NOT EXISTS source_id VARCHAR(50);
ALTER TABLE fact_claims ADD COLUMN IF NOT EXISTS source_claim_id VARCHAR(50);
