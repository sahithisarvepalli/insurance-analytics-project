---
name: postgres-schema-expert
description: Use when changing or querying the PostgreSQL insurance schema (member, provider, claim) in insurance-analytics-project, such as adding a column, table or index, or fixing a load that breaks a constraint.
---

# PostgreSQL schema

The tables are defined once, in [ddl_create_tables.sql](../../../src/sql/ddl_create_tables.sql). Read it
instead of relying on a copy. The DuckDB warehouse has its own file,
[ddl_dw.sql](../../../src/sql/ddl_dw.sql).

## How a load works

`src/load.py` drops the `insurance` schema, recreates it from the DDL, then inserts members, providers
and claims, all in one transaction. So:

- Every successful load and `make db-reset` deletes all existing data. Never point them at a database you must keep.
- There are no migrations. Edit the DDL and reload.
- A failed load changes nothing. Fix the cause and reload.
- Text member and provider IDs become integer keys, and `person_id` keeps the source's member ID.
  PostgreSQL assigns `claim_id`; the source's claim ID is kept as `source_claim_id`.
- `claim.member_id`, `provider_id` and `paid_amount` are `NOT NULL`.
- DataFrame columns that are not in the table are dropped without an error.

## Add or change a column

1. Edit `src/sql/ddl_create_tables.sql`. Do not put a `;` inside a comment or string: `load.py` splits
   the file on it.
2. `src/load.py`: for a text column, add its width to `_WIDTHS`. A longer value
   is an error.
3. `src/file_contract.py`: add it to `REQUIRED` or `OPTIONAL`, or client files that contain it are
   rejected.
4. If a source lacks it, leave it empty. Never add a default value.
5. If the warehouse needs it, edit `src/sql/ddl_dw.sql` and the matching `load_*` function in
   `src/dw_load.py`. Delete old `.duckdb` files, because `CREATE TABLE IF NOT EXISTS` does not change
   them.
6. Add it to the sample rows in `.github/scripts/seed_test_db.py` if a test needs it.

## Rules

- Money is `NUMERIC(12,2)`, never a float type. Dates are `DATE`, never text.
- Every table goes in the `insurance` schema, not `public`.
- Codes are `VARCHAR(8)` and are never cut to fit.
- Add an index only for a query you have measured as slow.

## Query it

```bash
psql "$DATABASE_URL" -c "SELECT COUNT(*) FROM insurance.claim"
```

`psql` needs a `postgresql://` URL. If yours starts with `postgresql+psycopg2://`, use
`psql "${DATABASE_URL/+psycopg2/}"`. `make db-init` and `make db-reset` do not convert it.
